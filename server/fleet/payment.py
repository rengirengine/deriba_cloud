"""Payments through Paddle, the reseller that charges customers and pays the taxes.

The number of seats changes only after a signed event from Paddle. Events can arrive twice, late or in the wrong
order. A payment event contains the last digits of the card, so the server keeps only the values that
facts_of selects.
"""

import hashlib
import hmac
import json
import logging
import re
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from django.conf import settings
from django.core import signing
from django.http import Http404, HttpRequest, HttpResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from . import jobs, licence, plans, tenancy, words
from .cards import NotPossibleError
from .models import Activity, Company, Membership, Subscription, User
from .plans import Standing

logger = logging.getLogger(__name__)

# Repeated events are harmless, so this limit only has to exceed the difference between two clocks.
AGE_OF_A_SIGNATURE = timedelta(minutes=5)
SECONDS_TO_WAIT = 20
# Appears as the person in the activity log for changes that Paddle made.
PADDLE = "Paddle"
# The code of the error after a change of the seats that the card does not pay.
DECLINED = "subscription_payment_declined"


# --- What an owner decides ---------------------------------------------------------------


def check_seats(standing: Standing, seats: int) -> None:
    """Raises an error if the company cannot choose this number of seats now."""
    if standing.state == "alpha":
        raise NotPossibleError(
            "Your company does not require seats yet, because Deriba is free for companies during the alpha."
        )
    if seats < standing.macs_used:
        number = words.count_of(standing.macs_used)
        raise NotPossibleError(
            f"Your company has {number}. Choose at least {plans.seats_in_words(standing.macs_used)}, or remove Macs "
            "from the company first."
        )


def check_change(standing: Standing, seats: int) -> Subscription:
    """Returns the subscription, or raises an error if it cannot change now. Paddle itself refuses
    changes of overdue and canceled subscriptions."""
    paid = standing.subscription
    if not standing.is_live or paid is None:
        raise NotPossibleError("Your company has not bought any seats yet.")
    if paid.seats == seats:
        raise NotPossibleError(f"Your company already has {plans.seats_in_words(seats)}. Choose another number.")
    if standing.state == "past_due":
        raise NotPossibleError(
            'The last payment for your seats failed. Click "Manage payment and invoices" to check the payment method '
            "before you change the number of seats."
        )
    if paid.ends_at:
        raise NotPossibleError(
            f"Your seats are canceled, but they remain active until {_day(paid.ends_at, paid.company)}. You can buy new "
            "seats afterwards."
        )
    return paid


def _day(moment: datetime, company: Company) -> str:
    return f"{moment.astimezone(ZoneInfo(company.time_zone)):%B %-d, %Y}"


def begin(company_id: int, user: User, seats: int) -> str:
    """Returns the address of the checkout. The seats are available after Paddle has confirmed the payment. All
    owners of a company get the same checkout, so that two of them cannot pay twice."""
    order, own = _order(company_id, user, seats), Company.objects.filter(id=company_id)
    with tenancy.of_companies([company_id]):
        known = own.values_list("open_payment", flat=True).get()
    status = _ask("GET", f"/transactions/{known}")["status"] if known else "canceled"
    if status in ("draft", "ready"):
        return _ask("PATCH", f"/transactions/{known}", order)["checkout"]["url"]
    if status != "canceled":
        raise NotPossibleError("Your company has already paid for the seats, which will be available in a few minutes.")
    payment = _ask("POST", "/transactions", order)
    with tenancy.of_companies([company_id]):
        is_first = own.filter(open_payment=known).update(open_payment=payment["id"])
    # If another owner was faster, both use the checkout of that owner.
    return payment["checkout"]["url"] if is_first else begin(company_id, user, seats)


def change(paid: Subscription, user: User, seats: int) -> None:
    """Paddle charges or credits the difference immediately. If the payment fails, the number of seats stays."""
    order = _order(paid.company_id, user, seats)
    _ask("PATCH", f"/subscriptions/{paid.paddle_id}", order | {"proration_billing_mode": "prorated_immediately"})


def portal(paid: Subscription) -> str:
    """Returns the address of the customer portal of Paddle. It signs the owner in, so do not store it."""
    session = _ask("POST", f"/customers/{paid.customer}/portal-sessions", {"subscription_ids": [paid.paddle_id]})
    return session["urls"]["general"]["overview"]


def _order(company_id: int, user: User, seats: int) -> dict[str, Any]:
    """The company id is signed, because anybody can open a checkout with invented data. Paddle copies
    custom_data to the subscription."""
    return {
        "items": [{"price_id": settings.PADDLE_PRICES["seat"], "quantity": seats}],
        "custom_data": {"company": signing.dumps([company_id, user.id], salt=PADDLE)},
    }


def is_sandbox() -> bool:
    return settings.PADDLE_TOKEN.startswith("test_")


def _ask(method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
    address = "https://sandbox-api.paddle.com" if is_sandbox() else "https://api.paddle.com"
    headers = {"Authorization": f"Bearer {settings.PADDLE_API_KEY}", "Paddle-Version": "1"}
    try:
        answer = httpx.request(method, address + path, json=body, headers=headers, timeout=SECONDS_TO_WAIT)
    except httpx.HTTPError as error:
        logger.warning("Paddle did not respond to %s %s: %s", method, path, type(error).__name__)
        raise NotPossibleError("Paddle, our payment service, is not responding. Try again in a minute.") from None
    if answer.status_code >= 300:
        logger.error("Paddle refused %s %s: %d %s", method, path, answer.status_code, answer.text[:300])
        if DECLINED in answer.text:
            raise NotPossibleError(
                "The number of seats has not changed, because your bank declined the payment. Click "
                '"Manage payment and invoices" to change the payment method.'
            )
        raise NotPossibleError(
            "Paddle, our payment service, rejected the request. Try again in a minute. If Paddle rejects the request "
            "again, contact support."
        )
    return answer.json()["data"]


# --- Events from Paddle -------------------------------------------------------------------


@csrf_exempt
@require_POST
def webhook(request: HttpRequest) -> HttpResponse:
    """Paddle expects an answer within 5 seconds, so a job processes the event."""
    if not settings.PADDLE_WEBHOOK_SECRET:
        raise Http404
    if not is_signed(request.body, request.headers.get("Paddle-Signature", ""), timezone.now()):
        return HttpResponse(status=403)
    if facts := facts_of(json.loads(request.body)):
        # The lock prevents two jobs for the same payment from running simultaneously.
        jobs.take_event.configure(lock=facts["id"], lock_mode="mutex").defer(facts=facts)
    return HttpResponse("ok", content_type="text/plain")


def is_signed(body: bytes, header: str, now: datetime) -> bool:
    """Whether the event is from Paddle. The header can contain several signatures."""
    parts = [part.strip().partition("=") for part in header.split(";")]
    at = next((value for name, _, value in parts if name == "ts"), "")
    if not re.fullmatch(r"[0-9]{1,12}", at) or abs(now.timestamp() - int(at)) > AGE_OF_A_SIGNATURE.total_seconds():
        return False
    wanted = hmac.new(settings.PADDLE_WEBHOOK_SECRET.encode(), at.encode() + b":" + body, hashlib.sha256).hexdigest()
    signatures = [value for name, _, value in parts if name == "h1"]
    return any(hmac.compare_digest(wanted.encode(), signature.encode()) for signature in signatures)


def facts_of(event: dict[str, Any]) -> dict[str, Any] | None:
    """The values that the job needs, or None if the event is irrelevant."""
    kind, data = event["event_type"], event["data"]
    if kind == "transaction.completed":
        quantities, known = _quantities_of(data), settings.PADDLE_PRICES
        if known["personal"] in quantities:
            return {"kind": "license", "id": data["id"], "customer": data["customer_id"]}
        if known["seat"] not in quantities:
            logger.error("unknown price in the payment %s: %s", data["id"], list(quantities))
    if kind.startswith("adjustment.") and data["subscription_id"] is None:
        is_back = data["action"] in ("refund", "chargeback") and data["status"] == "approved"
        if is_back and data["type"] != "partial":
            return {"kind": "refund", "id": data["transaction_id"]}
    if kind.startswith("subscription."):
        planned, quantities = data["scheduled_change"] or {}, _quantities_of(data)
        seats = quantities.get(settings.PADDLE_PRICES["seat"])
        if seats is None:
            logger.error("unknown price in the subscription %s: %s", data["id"], list(quantities))
        return {
            "kind": "subscription", "id": data["id"], "at": event["occurred_at"], "status": data["status"],
            "customer": data["customer_id"], "seats": seats, "company": (data["custom_data"] or {}).get("company"),
            "renews_at": data["next_billed_at"],
            "ends_at": data["canceled_at"] or (planned["effective_at"] if planned.get("action") == "cancel" else None),
        }  # fmt: skip
    return None


def take(facts: dict[str, Any]) -> None:
    {"subscription": take_subscription, "license": take_license, "refund": take_refund}[facts["kind"]](facts)


def take_license(facts: dict[str, Any]) -> None:
    """Requests the e-mail address, which the event does not contain."""
    if licence.is_open(facts["id"]):
        customer = _ask("GET", f"/customers/{facts['customer']}")
        licence.send(facts["id"], customer["email"])


def take_refund(facts: dict[str, Any]) -> None:
    licence.refund(facts["id"])


def _quantities_of(data: dict[str, Any]) -> dict[str, int]:
    """The quantity for the ID of each price."""
    return {item["price"]["id"]: item["quantity"] for item in data["items"]}


def take_subscription(facts: dict[str, Any]) -> None:
    """Updates the seats of the company according to the event."""
    now = timezone.now()
    with tenancy.of_proof(facts["id"]):
        known = Subscription.objects.filter(paddle_id=facts["id"]).first()
        company_id, user_id = _read_company(facts["company"])
        if known:
            # The signature in custom_data becomes invalid if DERIBA_SECRET_KEY changes.
            company_id = known.company_id
        if company_id is None:
            logger.error("the paid subscription %s does not belong to a known company", facts["id"])
            return
        tenancy.enter_companies([company_id])
        company = Company.objects.select_for_update(no_key=True).filter(id=company_id).first()
        # A company without members is closed, and a job deletes it soon (team.close).
        is_gone = company is None or not Membership.objects.filter(company=company).exists()
        if not is_gone:
            _store(company, known, user_id, facts, now)
    if is_gone and facts["status"] != "canceled":
        _end_without_company(facts["id"])


def _end_without_company(subscription: str) -> None:
    """Cancels the seats that somebody paid for while somebody else deleted the company. Paddle can report this
    payment more than once."""
    if _ask("GET", f"/subscriptions/{subscription}")["status"] != "canceled":
        _ask("POST", f"/subscriptions/{subscription}/cancel", {"effective_from": "immediately"})
        logger.error("the company of the subscription %s was deleted. Refund the payment", subscription)


def _store(
    company: Company, known: Subscription | None, user_id: int | None, facts: dict[str, Any], now: datetime
) -> None:
    at = datetime.fromisoformat(facts["at"])
    if known and at < known.told_at:
        return
    if known is None and facts["seats"] is None:
        return
    paid = known or Subscription(company=company, paddle_id=facts["id"], seats=facts["seats"])
    before = (paid.seats, paid.status in plans.LIVE, paid.ends_at)
    # An event about the end counts even if the price has changed.
    paid.seats = facts["seats"] or paid.seats
    paid.status, paid.customer, paid.told_at = facts["status"], facts["customer"], at
    paid.renews_at, paid.ends_at = _moment(facts["renews_at"]), _moment(facts["ends_at"])
    paid.save()
    _, was_live, _ = before
    if paid.status in plans.LIVE and not was_live:
        company.open_payment = ""
        company.save(update_fields=["open_payment"])
        _warn_of_a_second_payment(company)
    _note(paid, before, user_id)
    jobs.apply_plan(company, now)


def _warn_of_a_second_payment(company: Company) -> None:
    paid = Subscription.objects.filter(company=company, status__in=plans.LIVE).order_by("id")
    seats = [plans.seats_in_words(number) for number in paid.values_list("seats", flat=True)]
    if len(seats) < 2:
        return
    logger.error("the company %d pays for several subscriptions", company.id)
    jobs.tell_owners(
        company,
        f"{company.name} pays for its seats {'twice' if len(seats) == 2 else f'{len(seats)} times'}",
        f"{company.name} has active subscriptions for {words.list_of(seats)}. Deriba uses only the subscription with "
        "the most seats. Contact support on our website so that we can cancel the other "
        f"subscription{'' if len(seats) == 2 else 's'}.",
    )


def _read_company(signed: Any) -> tuple[int | None, int | None]:
    try:
        company_id, user_id = signing.loads(str(signed), salt=PADDLE)
    except signing.BadSignature:
        return None, None
    return company_id, user_id


def _moment(text: str | None) -> datetime | None:
    return datetime.fromisoformat(text) if text else None


def _note(paid: Subscription, before: tuple[int, bool, datetime | None], user_id: int | None) -> None:
    """Adds the change to the activity log. Paddle does not report who canceled the seats."""
    seats_before, was_live, ended_at = before
    seats, is_live = plans.seats_in_words(paid.seats), paid.status in plans.LIVE
    person = PADDLE
    if is_live and not was_live:
        text = f"Bought {seats}."
        person = User.objects.filter(id=user_id).values_list("email", flat=True).first() or PADDLE
    elif is_live and seats_before != paid.seats:
        text = f"Changed the number of seats from {seats_before} to {paid.seats}."
        person = User.objects.filter(id=user_id).values_list("email", flat=True).first() or PADDLE
    elif was_live and not is_live:
        text = f"Ended the payment for {seats}."
    elif is_live and paid.ends_at and paid.ends_at != ended_at:
        until = _day(paid.ends_at, paid.company)
        text = f"Canceled {seats}, which {'remains' if paid.seats == 1 else 'remain'} active until {until}."
    elif is_live and ended_at and not paid.ends_at:
        text = f"Resumed the payment for {seats}."
    else:
        return
    Activity.objects.create(company_id=paid.company_id, person=person, text=text)
