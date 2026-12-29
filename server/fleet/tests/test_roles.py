"""The permissions of each role. The tables contain all addresses, settings, card types and instructions, so
that a new one requires a decision."""

import json
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from django.db import connection
from django.utils import timezone

from fleet import box, roles, team, tenancy, thinking
from fleet.api import Change, api
from fleet.contact import api as for_macs
from fleet.models import Activity, Card, Company, Invitation, Mac, Membership, Rule, Subscription, Task, User

from .company import InventedCompany, InventedPerson
from .paddle import InventedPaddle

pytestmark = pytest.mark.django_db(transaction=True)
BROKEN_SERVER = ("name_server", "change_name_server")
ROLES = ["viewer", "helper", "admin", "owner"]
ONLY_ADMINS = "Only administrators and owners can change the rules of the company."


@pytest.fixture
def company(no_jobs):
    """Lena is the owner, and Mia is the only administrator."""
    company = InventedCompany()
    company.add_person("admin", "Mia")
    return company


def test_each_role_can_do_what_the_page_says():
    viewer, helper = [], ["repair", "ask"]
    admin = [*helper, "rules", "macs", "messages", "tasks", "invite"]
    assert [roles.permissions_of(role) for role in ROLES] == [
        viewer,
        helper,
        admin,
        [*admin, "roles", "llm", "company"],
    ]
    assert [roles.may_give(role) for role in ROLES] == [[], [], ["viewer", "helper"], ROLES]


# --- Each address ------------------------------------------------------------------------

# The lowest role for each address of the dashboard. The order matters, because the last addresses delete
# data.
ADDRESSES = {
    "GET /now": "viewer",
    "GET /macs": "viewer",
    "GET /macs/{mac_id}": "viewer",
    "GET /macs/{mac_id}/export": "viewer",
    "GET /cards/{card_id}": "viewer",
    "GET /team": "viewer",
    "GET /settings": "admin",
    "GET /profile": "admin",
    "POST /ask": "helper",
    "POST /cards/{card_id}/answer": "helper",
    "POST /macs/{mac_id}/fix": "helper",
    "PATCH /macs/{mac_id}": "admin",
    "POST /macs/{mac_id}/tasks": "admin",
    "POST /tasks/{task_id}/stop": "admin",
    "POST /tasks/{task_id}/approve": "admin",
    # Each setting has its own permission.
    "POST /settings": "admin",
    "GET /shop": "viewer",
    "POST /plan/checkout": "owner",
    "POST /plan/change": "owner",
    "POST /plan/portal": "owner",
    "POST /team/invite": "admin",
    "POST /team/role": "admin",
    "DELETE /macs/{mac_id}": "admin",
    # These two concern the user, not the company.
    "POST /invitations/{invitation_id}/answer": "viewer",
    "POST /companies": "viewer",
    # All members can leave the company.
    "POST /team/remove": "viewer",
    "POST /company/delete": "owner",
    "DELETE /me": "viewer",
}


def prepare(company, person):
    """The IDs in the addresses and the values that the user sends."""
    company.add_macs(1)[0].contact(BROKEN_SERVER)
    other = InventedCompany("Other", "eve@example.com")
    now = timezone.now()
    with company.inside():
        mac = Mac.objects.get()
        Mac.objects.update(agents="claude", agent_level="change", agents_seen_at=now)
        waiting = Task.objects.create(company_id=company.id, mac=mac, agent="claude", text="Look.")
    with other.inside():
        invitation = Invitation.objects.create(
            company_id=other.id, email=person.user.email, role="viewer", inviter="eve@example.com"
        )
    names = {
        "mac_id": mac.id,
        "card_id": company.get("/api/now")["cards"][0]["id"],
        "task_id": waiting.id,
        "invitation_id": invitation.id,
    }
    here = {"company_id": company.id}
    bodies = {
        "POST /ask": here | {"text": "rules"},
        "POST /cards/{card_id}/answer": {"reply": "no"},
        "PATCH /macs/{mac_id}": {"is_server": True},
        "POST /macs/{mac_id}/tasks": {"agent": "claude", "text": "Look."},
        "POST /settings": here | {"level": "ask"},
        "POST /plan/checkout": here | {"seats": 25},
        "POST /plan/change": here | {"seats": 30},
        "POST /plan/portal": here,
        "POST /team/invite": here | {"email": "new@example.com", "role": "viewer"},
        "POST /team/role": here | {"email": "new@example.com", "role": "helper"},
        "POST /invitations/{invitation_id}/answer": {"reply": "no"},
        "POST /team/remove": here | {"email": person.user.email},
        "POST /company/delete": here | {"name": "Example"},
    }
    return names, bodies


def test_each_address_has_a_lowest_role():
    known = {
        f"{method.upper()} {path}"
        for path, methods in api.get_openapi_schema(path_prefix="")["paths"].items()
        for method in methods
    }
    assert known == set(ADDRESSES)


@pytest.mark.parametrize("role", ROLES)
def test_each_address_asks_for_the_role(company, role, settings, monkeypatch):
    InventedPaddle(settings, monkeypatch)
    person = company.add_person(role, "Paul")
    person.sign_in_again()
    names, bodies = prepare(company, person)
    for address, lowest in ADDRESSES.items():
        method, path = address.split(" ")
        if address == "POST /macs/{mac_id}/tasks":
            # A Mac accepts only one task at a time.
            with company.inside():
                Task.objects.update(state="stopped")
        if address == "POST /tasks/{task_id}/stop":
            with company.inside():
                Task.objects.exclude(id=names["task_id"]).delete()
                Task.objects.update(state="waiting", asked_at=timezone.now())
        if address == "POST /tasks/{task_id}/approve":
            with company.inside():
                Task.objects.update(state="done", proposal="Change a file.", ended_at=timezone.now())
        if address == "POST /plan/change":
            with company.inside():
                Subscription.objects.create(
                    company_id=company.id, paddle_id="sub_1", customer="ctm_1", seats=25,
                    status="active", told_at=timezone.now(),
                )  # fmt: skip
        if address == "POST /company/delete":
            # The user has left the company through the previous address, and the subscription has ended.
            with company.inside():
                Subscription.objects.update(status="canceled")
                Membership.objects.create(company_id=company.id, user=person.user, role=role)
        if address == "DELETE /me":
            # The user is the only owner of the company that they have just created.
            with tenancy.of_user(person.user.id):
                Membership.objects.filter(user=person.user, role="owner").delete()
        query = "?name=Paul's" if address == "POST /companies" else f"?company_id={company.id}"
        answer = person.client.generic(
            method, "/api" + path.format(**names) + query, json.dumps(bodies.get(address, {})), "application/json"
        )
        may = ROLES.index(role) >= ROLES.index(lowest)
        assert answer.status_code == (200 if may else 403), (address, answer.content)
        if not may:
            assert answer.json()["detail"].startswith("Only "), address


@pytest.mark.parametrize(
    "address", [address for address in ADDRESSES if address not in ("POST /companies", "DELETE /me")]
)
def test_nobody_reaches_another_company(company, address):
    person = InventedPerson("tom@example.com", "Tom")
    person.sign_in_again()
    own = person.post("/api/companies?name=Own").json()["id"]
    names, bodies = prepare(company, company)
    method, path = address.split(" ")
    answer = person.client.generic(
        method,
        "/api" + path.format(**names) + f"?company_id={company.id}",
        json.dumps(bodies.get(address, {})),
        "application/json",
    )
    if address in ("GET /now", "GET /macs", "GET /shop"):
        # These return all companies of the user, or none.
        assert b"Example" not in answer.content
        assert b"Mac 1" not in answer.content
    else:
        assert (answer.status_code, own != company.id) == (404, True), answer.content


# --- Each setting, card and order --------------------------------------------------------

SETTINGS = {
    "name": ("Miller", "owner"),
    "time_zone": ("Asia/Tokyo", "owner"),
    "level": ("advise", "admin"),
    "slack_webhook": ("", "admin"),
    "teams_webhook": ("", "admin"),
    "ticket_email": ("", "admin"),
    "withdraw_rule": (1, "admin"),
    "withdraw_rules": ([1], "admin"),
    "replace_code": (True, "admin"),
    "agent_tasks": ("look", "admin"),
    "agent_folder": ("~/Projects", "admin"),
    "llm_key": ("", "owner"),
    "monthly_limit_dollars": (5, "owner"),
}


def test_each_setting_has_a_permission():
    assert set(Change.model_fields) - {"company_id"} == set(SETTINGS) == set(roles.OF_SETTINGS)


@pytest.mark.parametrize("role", ROLES)
def test_each_setting_asks_for_the_role(company, role):
    person = company.add_person(role, "Paul")
    person.sign_in_again()
    for name, (value, lowest) in SETTINGS.items():
        answer = person.post("/api/settings", {name: value})
        assert answer.status_code == (200 if ROLES.index(role) >= ROLES.index(lowest) else 403), name
    # Permission for one change does not include the others.
    if role == "admin":
        assert person.post("/api/settings", {"level": "ask", "llm_key": ""}).status_code == 403
        with company.inside():
            assert Company.objects.get().level == "advise"


def test_an_administrator_does_not_see_the_costs(company):
    paul = company.add_person("admin", "Paul")
    assert paul.get("/api/settings")["llm"] is None
    assert company.get("/api/settings")["llm"]["monthly_limit_dollars"] == 20


CARDS = {
    "problem": "helper", "offline": "helper", "silent": "admin", "alone": "admin", "name_place": "admin", "new_macs": "admin",
}  # fmt: skip


def make_card(company, kind):
    (mac,) = company.add_macs(1)
    with company.inside():
        row, now = mac.row(), timezone.now()
        details = {"mac": row.id, "at_night": True, "macs": 1, "since": now.isoformat()}
        card = Card.objects.create(
            company_id=company.id, kind=kind, key="k", repair="change_name_server", place=row.place, details=details
        )
        card.macs.create(company_id=company.id, mac=row)
    return f"/api/cards/{card.id}"


@pytest.mark.parametrize("kind", Card.Kind.values)
def test_each_card_asks_for_the_role(company, kind):
    path = make_card(company, kind)
    buttons = company.get(path)["yes"], company.get(path)["no"]
    for role in ROLES:
        person = company.add_person(role, role)
        page = person.get(path)
        may = ROLES.index(role) >= ROLES.index(CARDS[kind])
        assert (page["yes"], page["no"]) == (buttons if may else (None, None))
        # The card of an offline office does not contain a question for administrators.
        assert bool(page["ask_whom"]) == (any(buttons) and not may)
        assert person.get("/api/now")["cards"][0]["ask_whom"] == page["ask_whom"]
        if not may:
            for reply in ("yes", "no", "undo"):
                refused = person.post(f"{path}/answer", {"reply": reply, "text": "Berlin"})
                assert (refused.status_code, "sign_in" in refused.json()) == (403, False)
    with company.inside():
        assert not Rule.objects.exists()
        assert Card.objects.get().state == "open"


@pytest.mark.parametrize(
    "order", ["pause Berlin until monday", "pause", "continue", "never disconnect the vpn", "don't touch the proxy"]
)
def test_an_order_in_the_box_asks_for_the_role(company, order):
    company.add_macs(3)
    company.name_berlin()
    company.ask("pause everything until friday")
    helper = company.add_person("helper", "Paul")
    answer = helper.ask(order)
    assert (answer["text"], answer["rule_ids"]) == (f"{ONLY_ADMINS} Ask Mia.", [])
    with company.inside():
        assert Rule.objects.filter(withdrawn_at=None).count() == 1
    assert not company.ask(order)["text"].startswith("Only ")
    # Descriptions of problems can begin like an instruction.
    assert "Only" not in helper.ask("Don't know why my Wi-Fi is slow")["text"]


def test_claude_suggests_only_what_the_person_may_do(company, monkeypatch):
    company.add_macs(1)
    helper = company.add_person("helper", "Paul")

    def suggest(order):
        choice = {"label": order, "mac_id": None, "text": order}
        monkeypatch.setattr(thinking, "think", lambda *_: box.Answer("Try this.", choices=[choice]))
        return [len(person.ask("What now?")["choices"]) for person in (helper, company)]

    assert suggest("pause Berlin until monday") == [0, 1]
    assert suggest("Never disconnect the VPN") == [0, 1]
    assert suggest("report Berlin") == [1, 1]
    # The buttons with names of users are not instructions.
    monkeypatch.setattr(thinking, "think", lambda *_: None)
    assert len(helper.ask("don't know, it is slow")["choices"]) == 1


def test_whoever_cannot_answer_sees_no_repair_on_the_page_of_a_mac(company):
    (mac,) = company.add_macs(1)
    mac.contact(BROKEN_SERVER)
    viewer, helper = company.add_person("viewer", "Paul"), company.add_person("helper", "Nora")
    path = f"/api/macs/{mac.row_id()}"
    page = viewer.get(path)
    assert (page["card"]["yes"], page["fix"], page["may"]) == (None, None, [])
    assert page["card"]["ask_whom"] == (
        "Only the help desk, administrators and owners can start or undo repairs. Ask Nora or Mia."
    )
    helper.post(f"/api/cards/{page['card']['id']}/answer", {"reply": "no"})
    assert (viewer.get(path)["fix"], helper.get(path)["fix"]) == (None, "Change the DNS server on Person1's Mac")
    (viewers,), (helpers,) = viewer.get("/api/now")["later"], helper.get("/api/now")["later"]
    assert (viewers["yes"], helpers["ask_whom"]) == (None, None)
    assert (viewers["ask_whom"], helpers["yes"]) == (page["card"]["ask_whom"], "Change the DNS server on Person1's Mac")


def test_a_refusal_names_people_who_can_do_it(company):
    helper = company.add_person("helper", "Paul")

    def refusal(change):
        return helper.post("/api/settings", change).json()["detail"]

    assert refusal({"level": "ask"}) == f"{ONLY_ADMINS} Ask Mia."
    company.add_person("admin", "Tom")
    company.add_person("admin", "Sara")
    assert refusal({"level": "ask"}) == f"{ONLY_ADMINS} Ask Mia or Tom."
    assert refusal({"slack_webhook": ""}) == (
        "Only administrators and owners can change the notifications. Ask Mia or Tom."
    )
    assert refusal({"llm_key": ""}) == "Only owners can change the API key and its monthly limit. Ask Lena."
    # The owner is named only if the company does not have administrators.
    User.objects.filter(name__in=["Mia", "Tom", "Sara"]).update(is_active=False)
    assert refusal({"level": "ask"}) == f"{ONLY_ADMINS} Ask Lena."


def test_a_person_has_a_role_in_each_company(company):
    """The owner of one company is a viewer in the other one."""
    other = InventedCompany("Other", "eve@example.com")
    (mac,) = company.add_macs(1)
    with company.inside():
        Membership.objects.create(company_id=company.id, user=other.user, role="viewer")
    entries = other.get("/api/now")["companies"]
    assert [(entry["name"], "company" in entry["may"], "macs" in entry["may"]) for entry in entries] == [
        ("Example", False, False), ("Other", True, True),
    ]  # fmt: skip
    assert other.post(f"/api/macs/{mac.row_id()}/fix").status_code == 403
    assert other.post("/api/settings", {"company_id": company.id, "level": "ask"}).status_code == 403
    assert other.post("/api/settings", {"company_id": other.id, "level": "ask"}).status_code == 200


# --- The team ----------------------------------------------------------------------------


def change(person, company, action, email, **values):
    answer = person.post(f"/api/team/{action}", {"company_id": company.id, "email": email, **values})
    return answer.status_code, answer.json().get("detail", "")


def role_of(company, email):
    people = company.get(f"/api/team?company_id={company.id}")["people"]
    return next((person["role"] for person in people if person["email"] == email), None)


def test_everybody_sees_whom_to_ask(company):
    page = company.add_person("viewer", "Paul").get("/api/team")
    assert page["company"] == {"id": company.id, "name": "Example"}
    assert page["you"] == {"role": "viewer"}
    assert page["people"][1] == {"email": "mia@example.com", "name": "Mia", "role": "admin", "is_you": False}
    assert [role["name"] for role in page["roles"]] == ["Viewer", "Help desk", "Administrator", "Owner"]
    assert page["roles"][0]["summary"] == "Viewers can view all pages except the settings of the company."
    assert (page["may_give"], page["invited"], page["activity"]) == ([], [], [])


def test_an_administrator_decides_only_about_the_smaller_roles(company):
    admin = company.add_person("admin", "Tom")
    admin.sign_in_again()
    company.add_person("helper", "Paul")
    refused = (403, "Only owners can manage administrators and owners. Ask Lena.")
    assert admin.get("/api/team")["may_give"] == ["viewer", "helper"]
    assert change(admin, company, "invite", "new@example.com", role="admin") == refused
    assert change(admin, company, "invite", "new@example.com", role="viewer") == (200, "")
    assert change(admin, company, "role", "new@example.com", role="owner") == refused
    assert change(admin, company, "role", "paul@example.com", role="admin") == refused
    for email in ("mia@example.com", "lena@example.com"):
        assert change(admin, company, "role", email, role="viewer") == refused
        assert change(admin, company, "remove", email) == refused
    # Users cannot change their own role, but they can leave.
    assert change(admin, company, "role", "tom@example.com", role="owner") == refused
    assert change(admin, company, "remove", "paul@example.com") == (200, "")
    assert change(admin, company, "remove", "tom@example.com") == (200, "")
    assert admin.client.get("/api/team").status_code == 409


def test_a_helper_cannot_change_the_team(company):
    helper = company.add_person("helper", "Paul")
    helper.sign_in_again()
    refused = (403, "Only administrators and owners can manage the members of the company. Ask Mia.")
    assert change(helper, company, "invite", "new@example.com", role="viewer") == refused
    assert change(helper, company, "role", "paul@example.com", role="viewer") == refused
    assert change(helper, company, "remove", "mia@example.com") == refused


def test_a_company_always_has_an_owner(company):
    company.sign_in_again()
    assert change(company, company, "role", "lena@example.com", role="admin")[0] == 409
    assert change(company, company, "remove", "lena@example.com") == (
        409, "Your company requires at least one owner. Make another member an owner first.",
    )  # fmt: skip
    # Users with a closed account cannot help the company.
    company.add_person("owner", "Tom")
    User.objects.filter(name="Tom").update(is_active=False)
    assert change(company, company, "remove", "lena@example.com")[0] == 409
    User.objects.filter(name="Tom").update(is_active=True)
    assert change(company, company, "role", "lena@example.com", role="viewer") == (200, "")
    assert role_of(company, "tom@example.com") == "owner"


def test_more_rights_need_a_new_code(company):
    company.add_person("viewer", "Paul")

    def needs_a_code(action, **values):
        answer = company.post(f"/api/team/{action}", {"company_id": company.id, "email": "paul@example.com"} | values)
        return "sign_in" in answer.json()

    assert needs_a_code("role", role="helper")
    assert needs_a_code("remove")
    assert needs_a_code("invite", email="new@example.com", role="viewer")
    company.sign_in_again()
    assert not needs_a_code("role", role="admin")
    session = company.client.session
    session["account_authentication_methods"][0]["at"] = time.time() - 11 * 60
    session.save()
    # An old session can remove permissions, but not restore them.
    assert not needs_a_code("role", role="viewer")
    assert role_of(company, "paul@example.com") == "viewer"
    assert needs_a_code("role", role="helper")


def test_two_owners_cannot_remove_each_other(company):
    tom = company.add_person("owner", "Tom")
    for owner in (company, tom):
        owner.sign_in_again()

    def remove_lena():
        try:
            return change(tom, company, "remove", "lena@example.com")
        finally:
            connection.close()

    with ThreadPoolExecutor(1) as pool:
        with tenancy.of_user(company.user.id):
            team.remove(Company.objects.get(), company.user, "tom@example.com", has_signed_in_now=True)
            second = pool.submit(remove_lena)
            time.sleep(0.5)
            # Tom's request waits for the end of this one.
            assert not second.done()
        assert second.result(timeout=20) == (409, "You are no longer a member of this company.")
    assert [person["email"] for person in company.get("/api/team")["people"]] == ["lena@example.com", "mia@example.com"]


def invitation_of(person):
    (invitation,) = person.get("/api/now")["invitations"]
    return f"/api/invitations/{invitation['id']}/answer"


def test_an_invitation_carries_a_role(company):
    company.sign_in_again()
    change(company, company, "invite", "Tom@example.com", role="helper")
    # A second invitation replaces the role of the first one.
    assert change(company, company, "invite", "tom@example.com", role="admin") == (200, "")
    assert company.get("/api/team")["invited"] == [{"email": "tom@example.com", "role": "admin"}]
    tom = InventedPerson("tom@example.com", "Tom")
    assert tom.post(invitation_of(tom), {"reply": "yes"}).status_code == 200
    assert role_of(company, "tom@example.com") == "admin"
    assert change(company, company, "invite", "tom@example.com", role="viewer") == (
        409,
        "tom@example.com is already a member of your company.",
    )


def test_an_invitation_ends_with_the_right_to_give_it(company):
    """Mia invites Tom, who accepts after she has lost the permission to invite."""
    mia = InventedPerson("mia2@example.com", "Mia")
    with company.inside():
        Membership.objects.create(company_id=company.id, user=mia.user, role="admin")
    for owner in (company, mia):
        owner.sign_in_again()
    change(mia, company, "invite", "tom@example.com", role="helper")
    change(mia, company, "invite", "sara@example.com", role="helper")
    # The owner confirmed Sara's invitation, so it no longer depends on Mia.
    change(company, company, "role", "sara@example.com", role="viewer")
    tom = InventedPerson("tom@example.com", "Tom")
    path = invitation_of(tom)
    change(company, company, "role", "mia2@example.com", role="helper")
    assert tom.post(path, {"reply": "yes"}).status_code == 404
    assert company.get("/api/team")["invited"] == [{"email": "sara@example.com", "role": "viewer"}]


@pytest.mark.parametrize("action", [("remove", {}), ("role", {"role": "viewer"})])
def test_an_invitation_also_ends_if_the_address_of_the_inviter_has_capitals(company, action):
    """Google and Microsoft return the address in the spelling of the user."""
    tom = InventedPerson("tom@example.com", "Tom")
    User.objects.filter(id=tom.user.id).update(email="Tom@Example.com")
    with company.inside():
        Membership.objects.create(company_id=company.id, user=tom.user, role="owner")
    for owner in (company, tom):
        owner.sign_in_again()
    change(tom, company, "invite", "tom2@example.com", role="owner")
    change_of_tom, body = action
    assert change(company, company, change_of_tom, "tom@example.com", **body) == (200, "")
    assert company.get("/api/team")["invited"] == []


def test_a_member_keeps_the_role_after_an_old_invitation(company):
    paul = company.add_person("viewer", "Paul")
    with company.inside():
        Invitation.objects.create(
            company_id=company.id, email="paul@example.com", role="owner", inviter="x@example.com"
        )
    assert paul.post(invitation_of(paul), {"reply": "yes"}).status_code == 200
    assert role_of(company, "paul@example.com") == "viewer"


def test_a_session_from_before_has_the_present_role(company):
    company.sign_in_again()
    paul = company.add_person("admin", "Paul")
    assert paul.client.get("/api/settings").status_code == 200
    change(company, company, "role", "paul@example.com", role="viewer")
    assert paul.client.get("/api/settings").status_code == 403
    change(company, company, "remove", "paul@example.com")
    assert paul.client.get("/api/team").status_code == 409
    assert paul.get("/api/now")["companies"] == []


# --- Activity log ------------------------------------------------------------------------


def activity(company):
    return [entry["text"] for entry in company.get("/api/team")["activity"]][::-1]


def test_the_list_says_who_did_what(company):
    company.sign_in_again()
    macs = company.add_macs(3)
    company.name_berlin()
    for mac in macs[:2]:
        mac.contact(BROKEN_SERVER)
    helper = company.add_person("helper", "Paul")
    card = helper.get("/api/now")["cards"][0]["id"]
    helper.post(f"/api/cards/{card}/answer", {"reply": "yes"})
    company.ask("pause Berlin until monday at 9")
    rule = company.ask("never disconnect the vpn on mac 1")["rule_ids"][0]
    company.post("/api/settings", {"withdraw_rule": rule})
    company.ask("continue")
    company.post("/api/settings", {"level": "advise"})
    # Setting the same value again is not a change.
    company.post("/api/settings", {"level": "advise", "name": "Example"})
    company.post("/api/settings", {"llm_key": "sk-ant-secret"})
    company.post("/api/settings", {"slack_webhook": "https://hooks.slack.com/services/secret"})
    company.post("/api/settings", {"replace_code": True})
    company.client.delete(f"/api/macs/{macs[2].row_id()}")
    change(company, company, "invite", "tom@example.com", role="viewer")
    change(company, company, "role", "tom@example.com", role="admin")
    change(company, company, "remove", "tom@example.com")
    said = activity(company)
    assert said[2].startswith("Paused automatic repairs and notifications in Berlin until Monday")
    del said[2]
    assert said == [
        "Gave an office the name Berlin.",
        "Started the repair \"Change the DNS server\" on Person1's Mac and Person2's Mac.",
        'Created the rule "Never disconnect the VPN on Mac 1".',
        'Removed the rule "Never disconnect the VPN on Mac 1".',
        "Ended the pause on all Macs.",
        "Changed the permissions for repairs. Instead of making repairs, Deriba explains how the users and administrators can solve the problems.",
        "Saved an API key for Claude.",
        "Connected Slack.",
        "Replaced the link that adds Macs to the company.",
        "Removed the Mac Mac 3.",
        "Invited tom@example.com with the role Viewer.",
        "Changed the role of tom@example.com to Administrator.",
        "Withdrew the invitation to tom@example.com.",
    ]
    people = {entry["person"] for entry in company.get("/api/team")["activity"]}
    assert people == {"lena@example.com", "paul@example.com"}
    with company.inside():
        assert "secret" not in "".join(Activity.objects.values_list("text", flat=True))


def test_a_complaint_never_stands_in_the_list(company):
    company.add_macs(1)
    company.ask("Zoom was bad for Anna at 3")
    company.ask("Don't know why my Wi-Fi is slow")
    assert activity(company) == []


def test_the_list_ends_after_a_year(company):
    now = timezone.now()
    with company.inside():
        for days in (366, 364):
            Activity.objects.create(
                company_id=company.id, person="x@example.com", text=str(days), at=now - timedelta(days=days)
            )
        roles.forget_old(company.id, now)
    assert activity(company) == ["364"]


# --- The addresses for the Macs ----------------------------------------------------------


def test_a_mac_needs_its_token_for_everything_but_the_join(company):
    known = {
        path.format(task_id=uuid.uuid4())
        for path, methods in for_macs.get_openapi_schema(path_prefix="")["paths"].items()
        if path != "/join" and list(methods) == ["post"]
    }
    assert len(known) == len(for_macs.get_openapi_schema(path_prefix="")["paths"]) - 1 == 3
    for path in known:
        # The session of a user is not a token.
        assert company.post(f"/mac{path}").status_code == 401, path
