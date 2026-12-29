"""Payments through Paddle. Only signed events change the seats of a company."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from django.core import mail
from django.test import Client
from django.utils import timezone
from procrastinate.contrib.django.models import ProcrastinateJob

from fleet import jobs, payment
from fleet.models import Company, Subscription

from .company import InventedCompany
from .paddle import InventedPaddle, of_subscription, send
from .test_messages import run_jobs
from .test_roles import activity

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def paddle(no_jobs, settings, monkeypatch):
    return InventedPaddle(settings, monkeypatch)


@pytest.fixture
def company(paddle):
    company = InventedCompany()
    company.sign_in_again()
    return company


def order(company, action, **values):
    answer = company.post(f"/api/plan/{action}", {"company_id": company.id} | values)
    return answer.status_code, answer.json()


def signed(company, paddle):
    """The reference that connects a company with its subscription at Paddle."""
    order(company, "checkout", seats=25)
    return paddle.asked.pop()[2]["custom_data"]["company"]


def tell(event):
    assert send(event) == 200
    run_jobs()


def plan_of(company):
    page = company.get(f"/api/settings?company_id={company.id}")["plan"]
    return page["seats"], page["state"]


def test_a_payment_gives_the_seats(company, paddle):
    assert order(company, "checkout", seats=40) == (200, {"address": "https://deriba.example/buy/?_ptxn=txn_1"})
    ((method, path, body),) = paddle.asked
    assert (method, path, body["items"]) == ("POST", "/transactions", [{"price_id": "pri_seat", "quantity": 40}])
    # The browser can claim a payment, but the server accepts only events from Paddle.
    assert plan_of(company)[1] == "trial"
    tell(of_subscription(body["custom_data"]["company"], seats=40))
    page = company.get("/api/settings")["plan"]
    assert (page["seats"], page["state"], page["ends"]) == (40, "active", None)
    assert page["renews"] == "2027-02-01T10:18:47.635628+00:00"
    assert activity(company) == ["Bought 40 seats."]
    assert company.get("/api/team")["activity"][0]["person"] == "lena@example.com"
    assert order(company, "checkout", seats=25) == (
        409, {"detail": "Your company already has seats. You can change the number of seats in Settings."},
    )  # fmt: skip


@pytest.mark.parametrize(
    ("header", "values", "status"),
    [
        ("", {}, 200),
        # According to Paddle, the header can contain several signatures.
        ("ts={at};h1=0000;h1={signature}", {}, 200),
        ("ts={at};h1={signature}", {"secret": "pdl_ntfset_stranger"}, 403),
        ("ts={at};h1={signature}", {"age": 10 * 60}, 403),
        ("ts={at};h1={signature}", {"age": -10 * 60}, 403),
        ("h1={signature}", {}, 403),
        ("ts={at}", {}, 403),
        ("ts=1.5;h1={signature}", {}, 403),
        ("ts=²;h1=é", {}, 403),
        ("nothing", {}, 403),
    ],
)
def test_only_a_fresh_signature_of_paddle_counts(company, paddle, header, values, status):
    event = of_subscription(signed(company, paddle))
    assert send(event, header=header, **values) == status
    run_jobs()
    assert plan_of(company)[1] == ("active" if status == 200 else "trial")


def test_without_billing_nobody_listens(company, settings):
    settings.PADDLE_WEBHOOK_SECRET = ""
    assert send(of_subscription("x"), secret="") == 404


def test_a_change_of_the_body_breaks_the_signature(company, paddle, settings):
    event = of_subscription(signed(company, paddle))
    settings.PADDLE_WEBHOOK_SECRET = "another"
    assert send(event) == 403
    assert not ProcrastinateJob.objects.exists()


def test_the_events_come_twice_and_in_the_wrong_order(company, paddle):
    company_text, now = signed(company, paddle), timezone.now()
    first = of_subscription(company_text, now)
    second = of_subscription(company_text, now + timedelta(seconds=5), seats=40)
    end = of_subscription(company_text, now + timedelta(days=9), seats=40, status="canceled", canceled_at=(now + timedelta(days=9)).isoformat())  # fmt: skip
    tell(second)
    tell(first)
    tell(second)
    assert plan_of(company) == (40, "active")
    tell(end)
    tell(second)
    tell(end)
    assert plan_of(company) == (None, "trial")
    with company.inside():
        assert Subscription.objects.get().status == "canceled"
        Company.objects.update(created_at=now - timedelta(days=40))
    assert plan_of(company) == (0, "ended")
    assert activity(company) == ["Bought 40 seats.", "Ended the payment for 40 seats."]


def test_the_seats_can_end_later_or_continue(company, paddle):
    company_text, now = signed(company, paddle), timezone.now()
    tell(of_subscription(company_text, now))
    cancel = {"action": "cancel", "effective_at": "2027-02-01T10:00:00Z", "resume_at": None}
    tell(of_subscription(company_text, now + timedelta(seconds=1), scheduled_change=cancel, next_billed_at=None))
    page = company.get("/api/settings")["plan"]
    assert (page["state"], page["renews"], page["ends"]) == ("active", None, "2027-02-01T10:00:00+00:00")
    assert order(company, "change", seats=30) == (
        409, {"detail": "Your seats are canceled, but they remain active until February 1, 2027. You can buy new seats afterwards."},
    )  # fmt: skip
    tell(of_subscription(company_text, now + timedelta(seconds=2)))
    assert company.get("/api/settings")["plan"]["ends"] is None
    assert activity(company)[1:] == [
        "Canceled 25 seats, which remain active until February 1, 2027.",
        "Resumed the payment for 25 seats.",
    ]
    assert company.get("/api/team")["activity"][0]["person"] == "Paddle"


@pytest.mark.parametrize("price", ["pri_unknown", "pri_personal"])
def test_a_price_that_nobody_knows_gives_no_seats(company, paddle, caplog, price):
    company_text, now = signed(company, paddle), timezone.now()
    tell(of_subscription(company_text, now, price=price))
    assert plan_of(company)[1] == "trial"
    assert "unknown price in the subscription sub_1" in caplog.text
    # The event about the end of the seats must still count after a price change.
    tell(of_subscription(company_text, now))
    assert plan_of(company)[1] == "active"
    tell(of_subscription(company_text, now + timedelta(days=1), price=price, status="canceled"))
    assert plan_of(company)[1] == "trial"


def test_nobody_pays_for_an_invented_company(company, paddle, caplog):
    """Anyone can open our payment form with their own data."""
    for text in (None, str(company.id), 7, f"[{company.id}, 1]:abc:def"):
        tell(of_subscription(text))
    tell(of_subscription("x", custom_data=None))
    assert plan_of(company)[1] == "trial"
    assert caplog.text.count("the paid subscription sub_1 does not belong") == 5


def test_another_secret_key_does_not_stop_the_events(company, paddle, settings):
    company_text, now = signed(company, paddle), timezone.now()
    tell(of_subscription(company_text, now))
    settings.SECRET_KEY = "another"
    tell(of_subscription(company_text, now + timedelta(days=1), status="past_due"))
    with company.inside():
        assert Subscription.objects.get().status == "past_due"


@pytest.mark.parametrize("is_deleted", [False, True])
def test_nobody_pays_for_a_company_that_somebody_deletes(company, paddle, caplog, is_deleted):
    event = of_subscription(signed(company, paddle))
    assert company.post("/api/company/delete", {"company_id": company.id, "name": "Example"}).status_code == 200
    if is_deleted:
        run_jobs()
    # Paddle sends several events about a new subscription.
    for _ in range(2):
        tell(event)
    assert paddle.asked == [
        ("GET", "/subscriptions/sub_1", None),
        ("POST", "/subscriptions/sub_1/cancel", {"effective_from": "immediately"}),
        ("GET", "/subscriptions/sub_1", None),
    ]
    assert caplog.text.count("the company of the subscription sub_1 was deleted. Refund the payment") == 1
    tell(of_subscription(event["data"]["custom_data"]["company"], status="canceled"))
    assert len(paddle.asked) == 3
    assert mail.outbox == []


def test_two_owners_cannot_pay_twice(company, paddle):
    tom = company.add_person("owner", "Tom")
    tom.sign_in_again()
    address = {"address": "https://deriba.example/buy/?_ptxn=txn_1"}
    assert order_of(company, company, "checkout", seats=25) == address
    assert order_of(tom, company, "checkout", seats=40) == address
    assert [(method, path) for method, path, _ in paddle.asked] == [
        ("POST", "/transactions"), ("GET", "/transactions/txn_1"), ("PATCH", "/transactions/txn_1"),
    ]  # fmt: skip
    body = paddle.asked[-1][2]
    assert body["items"] == [{"price_id": "pri_seat", "quantity": 40}]
    # The event about a payment can arrive late.
    paddle.payments["txn_1"] = "completed"
    wait = {"detail": "Your company has already paid for the seats, which will be available in a few minutes."}
    assert order_of(tom, company, "checkout", seats=25) == wait
    tell(of_subscription(body["custom_data"]["company"], seats=40))
    assert plan_of(company) == (40, "active")
    # The company can pay again after the seats have ended.
    tell(of_subscription(body["custom_data"]["company"], seats=40, status="canceled"))
    assert order_of(tom, company, "checkout", seats=25) == {"address": "https://deriba.example/buy/?_ptxn=txn_2"}


def test_two_owners_who_pay_at_the_same_moment_get_the_same_payment(company, paddle, monkeypatch):
    """Tom clicks while Paddle processes Lena's payment."""
    tom = company.add_person("owner", "Tom")
    tom.sign_in_again()
    ask, addresses = payment._ask, []

    def slow_ask(*question):
        if question[0] == "POST" and not addresses:
            addresses.append("")
            addresses.append(order_of(tom, company, "checkout", seats=25))
        return ask(*question)

    monkeypatch.setattr(payment, "_ask", slow_ask)
    assert order_of(company, company, "checkout", seats=25) == addresses[1]


def test_a_canceled_payment_makes_room_for_another_one(company, paddle):
    order(company, "checkout", seats=25)
    paddle.payments["txn_1"] = "canceled"
    assert order(company, "checkout", seats=25)[1] == {"address": "https://deriba.example/buy/?_ptxn=txn_2"}


def test_two_payments_of_one_company_are_a_fault(company, paddle, caplog):
    company_text = signed(company, paddle)
    tell(of_subscription(company_text))
    for _ in range(2):
        tell(of_subscription(company_text, id="sub_2", seats=40))
    assert caplog.text.count(f"the company {company.id} pays for several subscriptions") == 1
    (sent,) = mail.outbox
    assert (sent.to, sent.subject) == (["lena@example.com"], "Example pays for its seats twice")
    assert (
        "Example has active subscriptions for 25 seats and 40 seats. Deriba uses only the subscription with the most "
        "seats. Contact support on our website so that we can cancel the other subscription."
    ) in sent.body


def test_the_larger_one_of_two_subscriptions_counts(company, paddle):
    company_text, now = signed(company, paddle), timezone.now()
    tell(of_subscription(company_text, now, id="sub_2", seats=40))
    tell(of_subscription(company_text, now + timedelta(days=1)))
    assert plan_of(company) == (40, "active")


def test_the_database_never_gets_the_card(company, paddle):
    """Payments contain the last digits and the owner of the card."""
    card = {"last4": "4242", "cardholder_name": "Lena Admin", "expiry_year": 2030}
    data = {"payments": [{"method_details": {"type": "card", "card": card}}], "billing_details": {"address": "Berlin"}}
    event = of_subscription(signed(company, paddle))
    event["data"] |= data
    assert send(event) == 200
    stored = json.dumps([job.args for job in ProcrastinateJob.objects.all()])
    assert "sub_1" in stored
    assert not [word for word in ("4242", "Lena", "2030", "Berlin") if word in stored]


def test_an_owner_changes_the_number_of_seats(company, paddle):
    company_text = signed(company, paddle)
    assert order(company, "change", seats=25) == (409, {"detail": "Your company has not bought any seats yet."})
    tell(of_subscription(company_text))
    same = {"detail": "Your company already has 25 seats. Choose another number."}
    assert order(company, "change", seats=25) == (409, same)
    status, page = order(company, "change", seats=40)
    # Paddle must confirm the payment first.
    assert (status, page["seats"]) == (200, 25)
    ((method, path, body),) = paddle.asked
    assert (method, path, body["proration_billing_mode"]) == ("PATCH", "/subscriptions/sub_1", "prorated_immediately")
    assert body["items"] == [{"price_id": "pri_seat", "quantity": 40}]
    tell(of_subscription(body["custom_data"]["company"], seats=40))
    assert plan_of(company) == (40, "active")
    assert activity(company)[-1] == "Changed the number of seats from 25 to 40."
    tell(of_subscription(company_text, status="past_due", seats=40))
    assert order(company, "change", seats=25) == (
        409, {"detail": 'The last payment for your seats failed. Click "Manage payment and invoices" to check the payment method before you change the number of seats.'},
    )  # fmt: skip


def test_each_mac_needs_a_seat(company, paddle):
    company.add_macs(3)
    text = "Your company has 3 Macs. Choose at least 3 seats, or remove Macs from the company first."
    refused = (409, {"detail": text})
    assert order(company, "checkout", seats=2) == refused
    assert order(company, "change", seats=2) == refused
    for seats in (0, -1, 1.5, 10_001):
        assert order(company, "checkout", seats=seats)[0] == 422
    assert paddle.asked == []


def test_nobody_pays_during_the_alpha(company, paddle, settings):
    settings.IS_BILLING_ON = False
    text = "Your company does not require seats yet, because Deriba is free for companies during the alpha."
    refused = (409, {"detail": text})
    assert order(company, "checkout", seats=25) == refused
    assert order(company, "change", seats=25) == refused
    assert paddle.asked == []


def test_the_invoices_are_at_paddle(company, paddle):
    company_text = signed(company, paddle)
    assert order(company, "portal") == (409, {"detail": "Your company has not bought any seats yet."})
    # Also after the end of the seats, because companies need their invoices for years.
    tell(of_subscription(company_text, status="canceled"))
    assert order(company, "portal") == (200, {"address": "https://customer-portal.paddle.com/cpl_1"})
    assert paddle.asked == [("POST", "/customers/ctm_1/portal-sessions", {"subscription_ids": ["sub_1"]})]


def test_money_needs_a_new_code(company, paddle):
    tom = company.add_person("owner", "Tom")
    assert "sign_in" in order_of(tom, company, "checkout", seats=25)
    tell(of_subscription(signed(company, paddle)))
    assert "sign_in" in order_of(tom, company, "change", seats=40)
    assert "sign_in" in order_of(tom, company, "portal")
    assert paddle.asked == []


def order_of(person, company, action, **values):
    return person.post(f"/api/plan/{action}", {"company_id": company.id} | values).json()


@pytest.mark.parametrize(
    ("status", "text"),
    [(0, "Paddle, our payment service, is not responding. Try again in a minute."),
     (403, "Paddle, our payment service, rejected the request. Try again in a minute. If Paddle rejects the request again, contact support.")],
)  # fmt: skip
def test_a_problem_at_paddle_is_a_sentence(company, paddle, status, text):
    paddle.status = status
    assert order(company, "checkout", seats=25) == (409, {"detail": text})


def test_a_declined_card_has_its_own_sentence(company, paddle):
    tell(of_subscription(signed(company, paddle)))
    paddle.status, paddle.error = 400, "subscription_payment_declined"
    status, answer = order(company, "change", seats=40)
    assert (status, answer["detail"]) == (
        409,
        "The number of seats has not changed, because your bank declined the payment. Click "
        '"Manage payment and invoices" to change the payment method.',
    )
    assert plan_of(company) == (25, "active")


def test_new_seats_show_all_macs_at_once(company, paddle):
    company_text = signed(company, paddle)
    company.add_macs(7)
    with company.inside():
        long_ago = datetime(2026, 1, 1, tzinfo=UTC)
        Company.objects.update(created_at=long_ago, above_plan_since=long_ago)
    jobs.keep_measurements.func()
    assert company.get("/api/now")["mac_count"] == 0
    tell(of_subscription(company_text))
    assert company.get("/api/now")["mac_count"] == 7


def test_the_payment_page_learns_the_settings_of_paddle(paddle, settings):
    answer = Client().get("/api/shop")
    assert answer["Cache-Control"] == "public, max-age=60"
    assert answer.json() == {
        "paddle": {"token": "test_invented", "environment": "sandbox", "personal_price": "pri_personal"}
    }
    settings.PADDLE_TOKEN = "live_invented"
    assert Client().get("/api/shop").json()["paddle"]["environment"] == "production"
    settings.IS_BILLING_ON = False
    assert Client().get("/api/shop").json() == {"paddle": None}
