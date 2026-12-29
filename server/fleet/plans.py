"""The plan of a company, which is the number of seats that it pays for.

One seat covers one Mac and includes all features. The alpha and the trial do not limit the number of
Macs. If a company has more Macs than seats afterwards, it can add seats within TIME_TO_CHOOSE. The
dashboard then hides the Macs that joined last. Hidden Macs still repair themselves, and their data is
kept. The price is in web/src/prices.ts.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db.models import Q

from . import roles, words
from .models import AlphaEnd, Card, Company, Mac, Subscription

TIME_OF_NOTICE = timedelta(days=30)
TIME_OF_TRIAL = timedelta(days=30)
TIME_TO_CHOOSE = timedelta(days=14)
# Paddle still charges subscriptions with these states.
LIVE = ("active", "trialing", "past_due")


@dataclass(frozen=True)
class Standing:
    # alpha, trial, none, active, past_due or ended.
    state: str
    macs_used: int
    # None during the alpha and the trial.
    seats: int | None = None
    trial_ends: datetime | None = None
    # The current subscription, or the last one that ended.
    subscription: Subscription | None = None
    # The last day to add seats, if the company has too many Macs.
    choose_until: datetime | None = None

    @property
    def is_live(self) -> bool:
        return self.state in ("active", "past_due")


def alpha_end() -> datetime | None:
    """None if the end is not announced, or if payments are turned off."""
    return AlphaEnd.objects.values_list("at", flat=True).first() if settings.IS_BILLING_ON else None


def standing_of(company: Company, now: datetime) -> Standing:
    used = Mac.objects.filter(company=company, removed_at=None).count()
    end = alpha_end()
    if end is None or end > now:
        return Standing("alpha", used)
    known = list(Subscription.objects.filter(company=company).order_by("-told_at"))
    # Two subscriptions at a time are a fault. Then the larger one counts.
    live = max((each for each in known if each.status in LIVE), key=lambda each: each.seats, default=None)
    last = live or next(iter(known), None)
    trial_ends = max(company.created_at, end) + TIME_OF_TRIAL
    if live is None and now < trial_ends:
        return Standing("trial", used, trial_ends=trial_ends, subscription=last)
    if live:
        state, seats = "past_due" if live.status == "past_due" else "active", live.seats
    else:
        state, seats = "ended" if known else "none", 0
    choose_until = (company.above_plan_since or now) + TIME_TO_CHOOSE if used > seats else None
    return Standing(state, used, seats, subscription=last, choose_until=choose_until)


def has_room(company: Company, now: datetime) -> bool:
    """Whether another Mac can join. A company that pays can exceed its seats until choose_until."""
    standing = standing_of(company, now)
    if standing.seats is None or standing.macs_used < standing.seats:
        return True
    return standing.is_live and (standing.choose_until is None or now < standing.choose_until)


def apply(company: Company, now: datetime) -> str | None:
    """Stores since when the company has too many Macs, and hides the last ones after the time to
    choose. Returns the message for the owners once, at the beginning of this time."""
    standing = standing_of(company, now)
    # The owners cannot add seats while a payment is late, so the time to choose begins afterwards.
    is_late = standing.state == "past_due"
    is_new = standing.choose_until is not None and company.above_plan_since is None and not is_late
    if is_new or (standing.choose_until is None and company.above_plan_since):
        company.above_plan_since = now if is_new else None
        company.save(update_fields=["above_plan_since"])
    macs = Mac.objects.filter(company=company, removed_at=None)
    outside: set[int] = set()
    if standing.choose_until and standing.choose_until <= now:
        in_order = macs.order_by("joined_at", "id").values_list("id", flat=True)
        outside = set(in_order[standing.seats :]) - _in_trouble(company)
    macs.filter(is_outside_plan=True).exclude(id__in=outside).update(is_outside_plan=False)
    macs.filter(is_outside_plan=False, id__in=outside).update(is_outside_plan=True)
    return notice_of(company, standing, now) if is_new else None


def _in_trouble(company: Company) -> set[int]:
    """The visible Macs with an open problem and the other visible Macs of their offices. The dashboard
    hides them after the problem has ended."""
    kinds = [Card.Kind.PROBLEM, Card.Kind.OFFLINE, Card.Kind.SILENT]
    problems = Card.objects.filter(company=company, kind__in=kinds, ended_at=None)
    is_affected = Q(place__in=problems.values("place")) | Q(
        cardmac__card__in=problems, cardmac__state__in=["has", "working"]
    )
    return set(Mac.in_plan.filter(is_affected, company=company).values_list("id", flat=True))


# --- What the pages show -----------------------------------------------------------------


def notice_of(company: Company, standing: Standing, now: datetime, where: str = "in Settings") -> str | None:
    """The decision that an owner has to make now, or None."""

    def day(moment: datetime) -> str:
        return f"{moment.astimezone(ZoneInfo(company.time_zone)):%B %-d}"

    name, seats = company.name, standing.seats
    choose = f"{'Add' if standing.is_live else 'Buy'} seats {where}"
    if standing.state == "past_due":
        return f"The last payment for the seats of {name} failed. Check the payment method {where}."
    if standing.trial_ends:
        if now < standing.trial_ends - TIME_TO_CHOOSE:
            return None
        return f"The trial of {name} ends on {day(standing.trial_ends)}. {choose} to keep your Macs in the dashboard."
    if seats == 0 and not standing.macs_used:
        return f"{name} does not have any seats. {choose} before you add Macs."
    if seats is None or standing.choose_until is None:
        return None
    ends_at = standing.subscription.ends_at if standing.is_live and standing.subscription else None
    after_end = (
        f"You can buy new seats after {day(ends_at)}, because the current seats are canceled." if ends_at else ""
    )
    if now < standing.choose_until:
        state = (
            f"has {words.count_of(standing.macs_used)}, but only {seats_in_words(seats)}"
            if seats
            else "does not have any seats"
        )
        if after_end:
            return (
                f"{name} {state}. You can see all Macs in the dashboard until {day(standing.choose_until)}. {after_end}"
            )
        return f"{name} {state}. {choose} by {day(standing.choose_until)} to keep all Macs in the dashboard."
    if seats == 0:
        return (
            f"The Macs of {name} are hidden in the dashboard because the company does not have any seats. Deriba "
            "continues to repair the connections of these Macs and to store their measurements. "
            f"{choose} to see the Macs again."
        )
    number = standing.macs_used - seats
    hidden, what = f"The {number} Macs without a seat are", "their connections and to store their measurements"
    if number == 1:
        hidden, what = "The Mac without a seat is", "its connection and to store its measurements"
    return (
        f"{name} has {seats_in_words(seats)} for {words.count_of(standing.macs_used)}. {hidden} hidden in the "
        f"dashboard, but Deriba continues to repair {what}. {after_end or f'{choose} to see all Macs again.'}"
    )


def seats_in_words(seats: int) -> str:
    return "1 seat" if seats == 1 else f"{seats} seats"


def document(company: Company, standing: Standing, role: str, now: datetime) -> dict[str, Any]:
    return {
        "macs_used": standing.macs_used, "seats": standing.seats,
        "notice": notice_of(company, standing, now) if roles.includes(role, "company") else None,
    }  # fmt: skip


def document_for_settings(company: Company, role: str, now: datetime) -> dict[str, Any]:
    standing = standing_of(company, now)
    paid = standing.subscription if standing.state != "trial" else None
    return document(company, standing, role, now) | {
        # The buttons are below this sentence.
        "notice": notice_of(company, standing, now, "below") if roles.includes(role, "company") else None,
        "alpha_ends": _iso(alpha_end()) if standing.state == "alpha" else None,
        "state": standing.state, "trial_ends": _iso(standing.trial_ends),
        "renews": _iso(paid.renews_at) if paid else None, "ends": _iso(paid.ends_at) if paid else None,
        "has_invoices": standing.subscription is not None,
    }  # fmt: skip


def _iso(moment: datetime | None) -> str | None:
    return moment.isoformat() if moment else None
