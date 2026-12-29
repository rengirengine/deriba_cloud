"""The deletion of companies, accounts and old data."""

from datetime import timedelta

import pytest
from django.apps import apps
from django.contrib.sessions.models import Session
from django.test import Client
from django.utils import timezone

from fleet import jobs
from fleet.models import (
    Card,
    CardMac,
    Command,
    Company,
    Hour,
    Invitation,
    Mac,
    Membership,
    Message,
    Minute,
    OfCompany,
    Rule,
    Subscription,
    Task,
    User,
)

from .company import InventedCompany
from .test_messages import run_jobs
from .test_roles import BROKEN_SERVER

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def company(no_jobs):
    company = InventedCompany()
    company.sign_in_again()
    return company


def delete(company, name="Example", person=None):
    answer = (person or company).post("/api/company/delete", {"company_id": company.id, "name": name})
    return answer.status_code, answer.json().get("detail")


def fill(company):
    """A company with rows in many tables."""
    (mac,) = company.add_macs(1)
    now = timezone.now()
    mac.contact(BROKEN_SERVER)
    path = f"/api/macs/{mac.row_id()}"
    card = company.get(path)["card"]["id"]
    assert company.post(f"/api/cards/{card}/answer", {"reply": "yes"}).status_code == 200
    with company.inside():
        row = mac.row()
        Minute.objects.create(company_id=company.id, mac=row, target="internet", at=now, lost_percent=0)
        Hour.objects.create(company_id=company.id, mac=row, target="internet", at=now, lost_percent=0)
        Task.objects.create(company_id=company.id, mac=row, agent="claude", asked_by=company.user)
        Rule.objects.create(company_id=company.id, kind="pause", created_by=company.user)
        Invitation.objects.create(company_id=company.id, email="new@example.com", role="viewer")
    return mac


def rows_of(company):
    """The tables that still contain rows of this company."""
    models = [model for model in apps.get_app_config("fleet").get_models() if issubclass(model, OfCompany)]
    with company.inside():
        left = {model.__name__ for model in models if model.objects.filter(company_id=company.id).exists()}
        return left | ({"Company"} if Company.objects.exists() else set())


def test_nothing_of_a_deleted_company_stays(company):
    mac, other = fill(company), InventedCompany("Other", "eve@example.com")
    fill(other)
    kept = rows_of(other)
    assert {"Card", "CardMac", "Command", "Hour", "Minute", "Task", "Activity"} <= rows_of(company)
    assert delete(company) == (200, None)
    # Users and Macs lose access immediately, before the job runs.
    assert company.get("/api/now")["companies"] == []
    refused = mac._post("/mac/contact", {"computer": mac.computer}, HTTP_AUTHORIZATION=f"Bearer {mac.token}")
    assert refused.status_code == 401
    body = {"code": company.code, "machine": "f" * 32, "computer": mac.computer}
    assert mac._post("/mac/join", body).status_code == 404
    run_jobs()
    assert rows_of(company) == set()
    assert rows_of(other) == kept
    assert User.objects.count() == 2


def test_only_an_owner_deletes_a_company_and_on_purpose(company):
    company.add_person("admin", "Mia")
    tom = company.add_person("owner", "Tom")
    assert delete(company, "example") == (409, 'Enter the name "Example" to confirm the deletion of this company.')
    assert delete(company, person=tom)[1] == (
        "This action requires a new sign-in with a code, which Deriba sends to your e-mail address."
    )
    with company.inside():
        Subscription.objects.create(company_id=company.id, paddle_id="sub_1", seats=5, told_at=timezone.now())
    for status in ("active", "past_due", "paused"):
        with company.inside():
            Subscription.objects.update(status=status)
        assert delete(company) == (
            409, "Cancel the seats of the company first. You can delete the company as soon as the paid month has ended.",
        )  # fmt: skip
    with company.inside():
        Subscription.objects.update(status="canceled")
    assert delete(company, " Example ") == (200, None)


def test_an_account_disappears_and_the_company_stays(company):
    """Includes companies that the user left earlier."""
    other = InventedCompany("Other", "eve@example.com")
    with other.inside():
        Membership.objects.create(company_id=other.id, user=company.user, role="helper")
        Rule.objects.create(company_id=other.id, kind="pause", created_by=company.user)
        Membership.objects.filter(user=company.user).delete()
    fill(company)
    refused = company.client.delete("/api/me")
    assert (refused.status_code, refused.json()["detail"]) == (
        409, "You are the last owner of Example. Make another member an owner, or delete the company before you delete your account.",
    )  # fmt: skip
    tom = company.add_person("owner", "Tom")
    with company.inside():
        Invitation.objects.create(
            company_id=company.id, email="x@example.com", role="viewer", inviter="lena@example.com"
        )
    assert company.client.delete("/api/me").status_code == 200
    assert company.client.get("/api/now").status_code == 401
    assert not User.objects.filter(email="lena@example.com").exists()
    page = tom.get("/api/team")
    assert [person["email"] for person in page["people"]] == ["tom@example.com"]
    # Former members cannot invite anyone.
    assert "x@example.com" not in [person["email"] for person in page["invited"]]
    assert (page["activity"][0]["person"], page["activity"][0]["text"]) == ("lena@example.com", "Left the company.")
    with company.inside():
        assert (Task.objects.get().asked_by, Card.objects.get().answered_by) == (None, None)
    with other.inside():
        assert Rule.objects.get().created_by is None


def test_a_stolen_session_deletes_no_account(company):
    tom = company.add_person("viewer", "Tom")
    assert "sign_in" in tom.client.delete("/api/me").json()
    assert User.objects.filter(name="Tom").exists()
    assert len(company.get("/api/team")["people"]) == 2


def test_an_account_without_a_sign_in_lives_for_a_day(company):
    now = timezone.now()
    for name, hours in (("old", 25), ("new", 23), ("boss", 25)):
        User.objects.create_user(
            f"{name}@example.com", date_joined=now - timedelta(hours=hours), is_staff=name == "boss"
        )
    User.objects.filter(email="lena@example.com").update(date_joined=now - timedelta(days=900))
    jobs.keep_measurements.func()
    assert set(User.objects.values_list("email", flat=True)) == {
        "lena@example.com",
        "new@example.com",
        "boss@example.com",
    }


def test_a_session_with_an_address_does_not_stay(company):
    def begin(age=timedelta(0), **values):
        client = Client()
        session = client.session
        session.update(values)
        session.save()
        Session.objects.filter(session_key=session.session_key).update(
            expire_date=timezone.now() - age + timedelta(days=30)
        )
        return session.session_key

    tom = company.add_person("viewer", "Tom")
    other_browser = begin(_auth_user_id=str(tom.user.id))
    company_session = company.client.session.session_key
    fresh, old = begin(typed="a@example.com"), begin(timedelta(hours=25), typed="b@example.com")
    expired = begin(timedelta(days=31), _auth_user_id=str(company.user.id))
    tom.sign_in_again()
    assert tom.client.delete("/api/me").status_code == 200
    jobs.keep_measurements.func()
    left = set(Session.objects.values_list("session_key", flat=True))
    assert {company_session, fresh} <= left
    assert not left & {other_browser, old, expired}


def test_cards_orders_and_removed_macs_stay_for_two_years(company):
    macs = company.add_macs(3)
    now = timezone.now()
    with company.inside():
        for mac, days in zip(macs, (731, 729, None), strict=True):
            row, end = mac.row(), days and now - timedelta(days=days)
            card = Card.objects.create(company_id=company.id, kind="problem", key=str(days), created_at=now - timedelta(days=800), ended_at=end)  # fmt: skip
            CardMac.objects.create(company_id=company.id, card=card, mac=row)
            Command.objects.create(company_id=company.id, mac=macs[2].row(), card=card, repair="x", created_at=end or now, expires_at=now)  # fmt: skip
            Hour.objects.create(company_id=company.id, mac=row, target="internet", at=now, lost_percent=0)
            Message.objects.create(company_id=company.id, card=card, kind="open", channel="mail")
            Mac.objects.filter(id=row.id).update(removed_at=end)
    jobs.keep_measurements.func()
    with company.inside():
        # Open cards are kept regardless of their age.
        assert set(Card.objects.filter(kind="problem").values_list("key", flat=True)) == {"729", "None"}
        assert (Command.objects.count(), Message.objects.count(), Mac.objects.count()) == (2, 2, 2)
