"""Background jobs: messages, offline Macs and the deletion of old measurements.

Procrastinate stores the jobs in the database. A job that a request creates exists only if the transaction of
the request succeeds.
"""

import logging
import math
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from functools import partial
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from django.conf import settings
from django.contrib.auth import SESSION_KEY
from django.contrib.sessions.models import Session
from django.core.cache import cache
from django.db import connection, transaction
from django.db.models import Case, Count, Max, Q, Value, When
from django.db.models.functions import Concat
from django.utils import timezone
from procrastinate import JobContext, RetryStrategy
from procrastinate.contrib.django import app

from . import cards, messages, plans, roles, tasks, tenancy, words
from .models import (
    Card,
    CardMac,
    Command,
    Company,
    Figure,
    Invitation,
    LLMService,
    Mac,
    Message,
    Place,
    Problem,
    Repair,
    Rule,
    User,
)

logger = logging.getLogger(__name__)

KEPT_DAYS_OF_MINUTES = 30
# Also for the cards, the orders and the removed Macs.
KEPT_DAYS_OF_HOURS = 730
TIME_TO_SIGN_IN = timedelta(days=1)
# The jobs contain the names of people and Macs.
KEPT_HOURS_OF_JOBS = 72
# Problems that end within this time do not cause a message.
TIME_BEFORE_MESSAGE = timedelta(minutes=2)
SILENCE_OF_AN_OFFICE = timedelta(minutes=3)
SILENCE_OF_A_SERVER = timedelta(minutes=10)
# Macs that lose the same connection stop within this time, because each one reports every minute.
STOPPED_TOGETHER = timedelta(minutes=2)
# After an interruption of this server, all Macs have reported again in this time.
SECONDS_AFTER_AN_INTERRUPTION = 150
# look_for_silence runs every minute.
LONGEST_PAUSE_OF_THE_LOOKS = timedelta(seconds=150)
# If several companies are offline although this server is running, they receive a message after this time.
TIME_OF_DOUBT = timedelta(minutes=10)
MORNING_HOUR = 8
# In UTC.
HOUR_OF_THE_LONG_SUM = 2
NIGHT = (22, 7)
TRIES = RetryStrategy(max_attempts=6, exponential_wait=5)


class LaterError(Exception):
    """The language model is busy. The request was free, and another attempt can succeed."""


# The attempts continue for two weeks, because the customer has already paid. Each pause is five minutes longer
# than the previous one, and the longest one lasts less than eight hours.
TRIES_OF_A_PAYMENT = RetryStrategy(max_attempts=90, linear_wait=300)
TRIES_OF_AN_ADVICE = RetryStrategy(max_attempts=3, exponential_wait=10, retry_exceptions=[LaterError])


def local_time(company: Company, now: datetime) -> datetime:
    return now.astimezone(ZoneInfo(company.time_zone))


def is_night(company: Company, now: datetime) -> bool:
    hour = local_time(company, now).hour
    return hour >= NIGHT[0] or hour < NIGHT[1]


def announce(card: Card) -> None:
    """Sends a notification if the problem still exists after TIME_BEFORE_MESSAGE."""
    if card.repair:
        seconds = int(TIME_BEFORE_MESSAGE.total_seconds())
        _defer(send_card.configure(schedule_in={"seconds": seconds}), card, kind="open")
    else:
        # Nobody has to decide anything, so the morning summary is enough.
        _defer(advise.configure(schedule_in={"seconds": 60}), card)


def _defer(job: Any, card: Card, **arguments: str) -> None:
    """Waits for the commit. The jobs use another database connection, so a job could otherwise start
    before the card exists."""
    transaction.on_commit(partial(job.defer, company_id=card.company_id, card_id=str(card.id), **arguments))


@app.task(retry=TRIES_OF_AN_ADVICE)
def advise(company_id: int, card_id: str) -> None:
    """Asks Claude or ChatGPT once about a problem that no repair can solve."""
    from . import thinking

    thinking.advise(company_id, card_id)


@app.task(retry=TRIES, pass_context=False)
def send_card(company_id: int, card_id: str, kind: str) -> None:
    """Prepares one message per channel, so that one broken channel does not repeat the others."""
    now = timezone.now()
    with tenancy.of_companies([company_id]):
        card = Card.objects.select_related("company", "place", "answered_by").filter(id=card_id).first()
        if card is None:
            return
        if kind == "open" and (card.ended_at or card.state != Card.State.OPEN or cards.is_paused(card, now)):
            return
        view = cards.view(card, now, names_company=messages.names_company(card.company))
        for channel in messages.channels_of(card.company):
            # A channel without the first message does not need the result.
            if kind != "open" and not Message.objects.filter(card=card, kind="open", channel=channel).exists():
                continue
            _, is_new = Message.objects.get_or_create(
                card=card, kind=kind, channel=channel, defaults={"company_id": company_id}
            )
            if not is_new:
                continue
            text = view["text"]
            if kind == "answered":
                verb = "postponed" if card.state == Card.State.DECLINED else "approved"
                text = f"{view['answered_by']} {verb} the repair. {view['text']}"
            _queue_message(
                company_id=company_id, channel=channel, title=view["headline"], text=text,
                link=messages.link_of(card.id),
                button="Review repair" if kind == "open" and view["yes"] and view["kind"] == "problem" else "View details",
            )  # fmt: skip


@contextmanager
def _before_sending(company_id: int) -> Iterator[None]:
    """Reads the data for a message, then releases the database connection. A mail server can take 10
    seconds to respond."""
    with tenancy.of_companies([company_id]):
        yield
    connection.close()


@app.task(retry=TRIES)
def send_message(company_id: int, channel: str, title: str, text: str, link: str, button: str) -> None:
    with _before_sending(company_id):
        company = Company.objects.get(id=company_id)
        people = messages.people_of(company, channel)
    messages.send(company, channel, people, title, text, link, button)


def _queue_message(company_id: int, **message: str) -> None:
    """A company chooses its address at Teams, which can be slow on purpose. So only one message of a
    company runs at a time, and the other jobs have room."""
    send_message.configure(lock=f"messages of {company_id}", lock_mode="mutex").defer(company_id=company_id, **message)


@app.task(retry=TRIES)
def send_limit(company_id: int) -> None:
    """Tells the owners once a month that the company has reached its limit for Claude or ChatGPT."""
    with tenancy.of_companies([company_id]):
        company = Company.objects.get(id=company_id)
        name = company.name if messages.names_company(company) else "Your company"
        service = LLMService(company.llm_service).label
        text = (
            f"Deriba will not send questions to {service} until next month unless you raise the limit in Settings. "
            "It continues to detect and repair connection problems."
        )
        tell_owners(company, f"{name} has reached its monthly limit for {service}.", text)


def tell_owners(company: Company, title: str, text: str) -> None:
    """Sends an e-mail about costs. Only owners can see these."""
    link = f"{settings.PUBLIC_URL}/app/settings/?company={company.id}"
    _queue_message(company_id=company.id, channel="owners", title=title, text=text, link=link, button="Open Settings")


@app.task(retry=TRIES)
def send_invitation(company_id: int, invitation_id: int) -> None:
    with _before_sending(company_id):
        invitation = Invitation.objects.select_related("company").filter(id=invitation_id).first()
    if invitation:
        messages.invite(invitation)


@app.task(retry=TRIES)
def send_ticket_question(company_id: int, email: str, asker: str) -> None:
    with _before_sending(company_id):
        company = Company.objects.get(id=company_id)
    if company.asked_ticket_email == email:
        messages.ask_for_tickets(company, asker)


@app.task(retry=TRIES)
def delete_company(company_id: int) -> None:
    """Deletes all data of a company after team.close has locked everybody out."""
    with tenancy.of_companies([company_id]):
        tenancy.lock_cards(company_id)
        Company.objects.filter(id=company_id).delete()


@app.task(retry=TRIES_OF_A_PAYMENT)
def take_event(facts: dict[str, Any]) -> None:
    """Processes an event from Paddle."""
    from . import payment

    payment.take(facts)


@app.periodic(cron="* * * * *")
@app.task(queueing_lock="look_for_silence", priority=1, pass_context=False)
def look_for_silence(timestamp: int = 0) -> None:
    """Finds offline offices, offline servers and expired commands."""
    now = timezone.now()
    company_ids = tenancy.all_company_ids()
    last_look = cache.get("last_look")
    cache.set("last_look", now, None)
    if last_look is None or now - last_look > LONGEST_PAUSE_OF_THE_LOOKS:
        # This server or the database was interrupted, so the Macs may not have reached it.
        cache.set("server_was_away", True, SECONDS_AFTER_AN_INTERRUPTION)
    is_reachable = was_reachable(company_ids, now)
    for company_id in company_ids:
        with tenancy.of_companies([company_id]):
            tenancy.lock_cards(company_id)
            company = Company.objects.get(id=company_id)
            cards.expire(company_id, now)
            if not is_reachable:
                continue
            cards.let_sleeping_macs_leave(company_id, now)
            cards.move_offices(company_id, now)
            offline = find_offline_places(company, now)
            find_silent_servers(company, offline, now)
            announce_unheard_cards(company, now)


def announce_unheard_cards(company: Company, now: datetime) -> None:
    """Sends the open cards without a message: new ones, those of a pause that has ended, and those
    whose job was lost."""
    kinds = Q(kind=Card.Kind.OFFLINE) | Q(kind=Card.Kind.SILENT, details__at_night=False)
    kinds |= Q(kind=Card.Kind.PROBLEM, created_at__lte=now - TIME_BEFORE_MESSAGE) & ~Q(repair="")
    for card in Card.objects.filter(kinds, company=company, state=Card.State.OPEN, ended_at=None, message=None):
        # A pause can end at night.
        waits = card.kind == Card.Kind.SILENT and waits_for_the_morning(company, card.details["mac"], now)
        if not waits and not cards.is_paused(card, now):
            _defer(send_card, card, kind="open")


def was_reachable(company_ids: list[int], now: datetime) -> bool:
    """False if this server was interrupted and the offices were not."""
    lasts: list[tuple[datetime, int]] = []
    for company_id in company_ids:
        with tenancy.of_companies([company_id]):
            macs = Mac.objects.filter(removed_at=None).exclude(place=None)
            places = macs.values("place").annotate(last=Max("last_contact_at"))
            lasts += [(last, company_id) for last in places.values_list("last", flat=True)]
        if lasts and max(lasts)[0] > now - SILENCE_OF_AN_OFFICE:
            break
    else:
        if lasts and _is_away(lasts, now):
            # Otherwise, the first Macs that return would make the others look offline.
            cache.set("server_was_away", True, SECONDS_AFTER_AN_INTERRUPTION)
    return not cache.get("server_was_away")


def _is_away(lasts: list[tuple[datetime, int]], now: datetime) -> bool:
    """Handles a situation in which no Mac of any company reports. If several locations stopped at the same
    time, this server may be the cause. Two offices of one company can also share a provider."""
    latest, _ = max(lasts)
    together = [company_id for last, company_id in lasts if latest - last <= STOPPED_TOGETHER]
    if len(together) < 2:
        return False
    is_doubtful = len(set(together)) > 1 and latest > now - TIME_OF_DOUBT
    return is_doubtful or not answers_itself()


def answers_itself() -> bool:
    """Whether this server is reachable at its public address."""
    try:
        return httpx.get(f"{settings.PUBLIC_URL}/health", timeout=5).status_code == 200
    except httpx.HTTPError:
        return False


def find_offline_places(company: Company, now: datetime) -> set[int]:
    """An office is offline if all of its Macs stopped at almost the same time. Macs that go
    to sleep in the evening stop one after the other."""
    before = now - SILENCE_OF_AN_OFFICE - timedelta(minutes=12)
    # A Mac without a seat also proves that its office is online, so this query includes these Macs.
    places = (
        Place.objects.filter(company=company).exclude(kind=Place.Kind.HOME)
        .annotate(last=Max("mac__last_contact_at", filter=Q(mac__removed_at=None)))
        .filter(last__gt=before)
    )  # fmt: skip
    offline = set()
    for place in places:
        key = f"offline:{place.id}"
        open_card = Card.objects.filter(company=company, key=key, ended_at=None).first()
        if place.last > now - SILENCE_OF_AN_OFFICE:
            if open_card:
                _end_offline(open_card, now)
            continue
        macs = list(Mac.in_plan.filter(place=place, last_contact_at__gt=place.last - timedelta(minutes=10)))
        # Macs that said goodbye before they shut down did not lose their connection.
        together = [
            mac for mac in macs if mac.last_sign != "stop" and place.last - mac.last_contact_at <= STOPPED_TOGETHER
        ]
        if len(together) < cards.MACS_OF_AN_OFFICE or len(together) < 0.8 * len(macs):
            continue
        offline.add(place.id)
        if open_card is None:
            details = {
                "macs": len(together), "mac_ids": [mac.id for mac in together], "since": place.last.isoformat(),
            }  # fmt: skip
            cards.open_card(company.id, Card.Kind.OFFLINE, key, place=place, details=details)
    for card in Card.objects.filter(company=company, kind=Card.Kind.OFFLINE, ended_at=None).select_related("place"):
        its_macs = Mac.objects.filter(id__in=card.details.get("mac_ids", []), removed_at=None)
        on = Mac.objects.filter(removed_at=None, last_contact_at__gt=now - SILENCE_OF_AN_OFFICE)
        if on.filter(place=card.place).exists() or _is_together_again(
            card, on.filter(id__in=its_macs), its_macs.count()
        ):
            _end_offline(card, now)
        elif its_macs.count() < cards.MACS_OF_AN_OFFICE:
            # The office no longer exists, so nobody gets a message.
            card.ended_at, card.state = now, Card.State.DONE
            card.save(update_fields=["ended_at", "state"])
        else:
            offline.add(card.place_id)
    return offline


def _is_together_again(card: Card, on: Any, number: int) -> bool:
    """Whether the office is online at a new address, which is common after an outage. Several Macs at
    one new address are enough. If the place existed before the outage, the Macs can also be guests in
    another office or use a VPN, so nearly all of them must be there."""
    since = datetime.fromisoformat(card.details["since"])
    some = min(cards.MACS_OF_AN_OFFICE, max(2, math.ceil(number / 2)))
    elsewhere = (
        on.exclude(place__kind=Place.Kind.OFFICE).values("place", "place__created_at").annotate(macs=Count("id"))
    )
    return any(row["macs"] >= (some if row["place__created_at"] > since else max(2, 0.8 * number)) for row in elsewhere)


def _end_offline(card: Card, now: datetime) -> None:
    card.ended_at, card.state = now, Card.State.DONE
    card.save(update_fields=["ended_at", "state"])
    _defer(send_card, card, kind="back")


def waits_for_the_morning(company: Company, mac_id: int, now: datetime) -> bool:
    """Notifications about offline servers wait until morning, unless a rule says otherwise."""
    wakes = Rule.objects.filter(company=company, kind=Rule.Kind.WAKE, withdrawn_at=None, mac=mac_id)
    return is_night(company, now) and not wakes.exists()


def find_silent_servers(company: Company, offline_places: set[int], now: datetime) -> None:
    servers = Mac.in_plan.filter(company=company, is_server=True)
    # Somebody removed these Macs or no longer treats them as servers.
    Card.objects.filter(company=company, kind=Card.Kind.SILENT, ended_at=None).exclude(
        details__mac__in=list(servers.values_list("id", flat=True))
    ).update(ended_at=now, state=Card.State.DONE)
    for mac in servers:
        key = f"silent:{mac.id}"
        is_silent = mac.last_contact_at < now - SILENCE_OF_A_SERVER
        open_card = Card.objects.filter(company=company, key=key, ended_at=None).first()
        if not is_silent:
            if open_card:
                open_card.ended_at, open_card.state = now, Card.State.DONE
                open_card.save(update_fields=["ended_at", "state"])
            continue
        if open_card or mac.place_id in offline_places:
            continue
        details = {"mac": mac.id, "at_night": waits_for_the_morning(company, mac.id, now)}
        cards.open_card(company.id, Card.Kind.SILENT, key, place=mac.place, details=details)


@app.periodic(cron="*/10 * * * *")
@app.task(queueing_lock="say_good_morning", pass_context=False)
def say_good_morning(timestamp: int = 0) -> None:
    now = timezone.now()
    for company_id in tenancy.all_company_ids():
        with tenancy.of_companies([company_id]):
            company = Company.objects.select_for_update().get(id=company_id)
            here = local_time(company, now)
            if here.hour < MORNING_HOUR or company.last_morning == here.date():
                continue
            is_new_month = company.last_morning is not None and company.last_morning.month != here.month
            company.last_morning = here.date()
            company.save(update_fields=["last_morning"])
            text = morning_text(company, now)
            if is_new_month:
                text += month_text(company, here.date())
            if not text:
                continue
            greeting = f"Good morning, {company.name}." if messages.names_company(company) else "Good morning."
            for channel in messages.channels_of(company):
                _queue_message(
                    company_id=company_id, channel=channel, title=f"{greeting} {text[0]}", text="\n".join(text[1:]),
                    link=f"{settings.PUBLIC_URL}/app/", button="Open the dashboard",
                )  # fmt: skip


def morning_text(company: Company, now: datetime) -> list[str]:
    """The events since yesterday, without paused offices. Nobody gets a message if it is empty."""
    paused = set(cards.pauses(company.id, now).filter(mac=None).values_list("place_id", flat=True))
    if None in paused:
        # The pause is for all Macs.
        return []
    quiet = {str(card.id) for card in cards.shown_cards(now) if cards.is_paused(card, now)}
    since = now - timedelta(days=1)
    yesterday = local_time(company, now).date() - timedelta(days=1)
    lines = [view["headline"] for view in cards.views(now) if view["state"] == "open" and view["id"] not in quiet]
    # For a repair at home, Deriba knows only the day.
    recent = Q(is_private=False, at__gt=since, at__lte=now) | Q(is_private=True, at__date=yesterday)
    repaired = Repair.objects.filter(recent, company=company, state="done", origin="alone", mac__is_outside_plan=False)
    number = repaired.values("mac").distinct().count()
    if number:
        connections = "connection" if number == 1 else "connections"
        lines.append(
            f"Since yesterday, Deriba has automatically repaired the internet {connections} of {words.count_of(number)}."
        )
    # The first lines already contain these problems.
    present = {(card.place_id, card.cause) for card in cards.shown_cards(now) if card.ended_at is None}
    causes = (
        Problem.objects.filter(
            company=company, mac__is_outside_plan=False, started_at__gt=since, place__kind=Place.Kind.OFFICE, cause__in=words.OF_THE_OFFICE
        )
        .exclude(place__in=paused)
        .values("place", "place__name", "cause").annotate(macs=Count("mac", distinct=True)).filter(macs__gte=cards.MACS_OF_AN_OFFICE).order_by("-macs")
    )  # fmt: skip
    for row in [row for row in causes if (row["place"], row["cause"]) not in present][:3]:
        problem = words.in_past(words.cause_words(row["cause"]).many)
        lines.append(f"{row['place__name']}: {row['macs']} Macs {problem} in the last 24 hours.")
    return lines


def month_text(company: Company, today: date) -> list[str]:
    """A summary of the last month. It does not contain costs, because everybody receives it."""
    last = today.replace(day=1) - timedelta(days=1)
    first = last.replace(day=1)
    # The dashboard does not show the Macs without a seat either.
    of_month = {"company": company, "day__range": (first, last), "mac__is_outside_plan": False}
    problems = Problem.objects.filter(**of_month).exclude(cause="").count()
    day = cards.day_of_repair(ZoneInfo(company.time_zone))
    # The Macs do not count an opened sign-in page as a repair either.
    done = Repair.objects.alias(day=day).filter(**of_month, state="done").exclude(repair="open_sign_in_page")
    alone = done.filter(origin="alone").count()
    if not problems and not alone:
        return []
    detected = f"detected {_count(problems, 'problem')}"
    if not alone:
        text = f"In {first:%B}, Deriba {detected} but did not make any automatic repairs."
    else:
        made = f"made {_count(alone, 'automatic repair')}"
        text = f"In {first:%B}, Deriba {f'{detected} and {made}' if problems else made}."
    if approved := done.exclude(origin="alone").count():
        # The users approve repairs on their Macs, and the others in the dashboard.
        what = _count(approved, "other repair" if alone else "repair")
        text += f" Deriba made {what} after somebody had approved {'it' if approved == 1 else 'them'}."
    return [text]


def _count(number: int, what: str) -> str:
    return f"{number} {what}{'' if number == 1 else 's'}"


def store_figures(company_id: int, today: date) -> None:
    """Counts the last three days again, because a Mac without a connection reports its problems later."""
    start = today - timedelta(days=3)
    # The database contains only the last contact of a Mac, so the numbers of earlier days cannot be
    # calculated again.
    Figure.objects.filter(company_id=company_id, day__gte=start).exclude(kind=Figure.Kind.MACS, day__lt=today).delete()
    where = Case(
        When(mac__is_server=True, then=Value("server")),
        When(place__kind=Place.Kind.OFFICE, then=Value("office")),
        default=Value("home"),
    )
    problems = Problem.objects.filter(company_id=company_id, day__gte=start).exclude(cause="")
    zone = ZoneInfo(Company.objects.get(id=company_id).time_zone)
    repairs = Repair.objects.annotate(day=cards.day_of_repair(zone)).filter(company_id=company_id, day__gte=start)
    macs = Mac.objects.filter(company_id=company_id, removed_at=None, last_contact_at__date=today)
    result = Concat("origin", Value(" "), "state")
    found = {
        Figure.Kind.PROBLEM: problems.values_list("day", "cause", where),
        Figure.Kind.REPAIR: repairs.values_list("day", "repair", result),
        Figure.Kind.MACS: macs.values_list(Value(today), "os_version", Value("")),
    }
    for kind, rows in found.items():
        mac = "id" if kind == Figure.Kind.MACS else "mac"
        counted = rows.annotate(rows_of_day=Count("id"), macs_of_day=Count(mac, distinct=True)).order_by()
        Figure.objects.bulk_create(
            Figure(company_id=company_id, kind=kind, day=day, name=name, detail=detail, number=number, macs=macs)
            for day, name, detail, number, macs in counted
        )


@app.periodic(cron="*/5 * * * *")
@app.task(queueing_lock="look_after_jobs", pass_context=True)
async def look_after_jobs(context: JobContext, timestamp: int = 0) -> None:
    """Starts the jobs of a stopped worker again, and deletes the old ones."""
    jobs = context.app.job_manager
    for job in await jobs.get_stalled_jobs():
        await jobs.retry_job(job)
    await jobs.delete_old_jobs(KEPT_HOURS_OF_JOBS, include_failed=True, include_cancelled=True, include_aborted=True)


@app.periodic(cron="17 * * * *")
@app.task(queueing_lock="keep_measurements", pass_context=False)
def keep_measurements(timestamp: int = 0) -> None:
    """Adds up the hours, deletes what is too old, and compares the number of Macs with the seats."""
    now = timezone.now()
    # Macs send measurements later if they were offline, so the job repeats the last three days every night.
    repeated = timedelta(days=3) if now.hour == HOUR_OF_THE_LONG_SUM else timedelta(hours=3)
    with connection.cursor() as cursor:
        cursor.execute("SELECT fleet_keep_partitions(%s)", [KEPT_DAYS_OF_MINUTES])
    # These accounts exist because somebody entered an address and never used the code.
    User.objects.filter(last_login=None, is_staff=False, date_joined__lt=now - TIME_TO_SIGN_IN).delete()
    _delete_old_sessions(now)
    for company_id in tenancy.all_company_ids():
        with tenancy.of_companies([company_id]), connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO fleet_hour (company_id, mac_id, target, at, lost_percent, milliseconds)
                SELECT company_id, mac_id, target, date_trunc('hour', at, 'UTC') AS hour, avg(lost_percent),
                       percentile_cont(0.5) WITHIN GROUP (ORDER BY milliseconds)
                FROM fleet_minute WHERE company_id = %s AND at >= date_trunc('hour', %s, 'UTC') GROUP BY company_id, mac_id, target, hour
                ON CONFLICT (mac_id, target, at) DO UPDATE SET lost_percent = EXCLUDED.lost_percent, milliseconds = EXCLUDED.milliseconds
                """,
                [company_id, now - repeated],
            )
            old = now - timedelta(days=KEPT_DAYS_OF_HOURS)
            cursor.execute("DELETE FROM fleet_hour WHERE company_id = %s AND at < %s", [company_id, old])
            Problem.objects.filter(company_id=company_id, day__lt=old.date()).delete()
            Repair.objects.filter(company_id=company_id, at__lt=old).delete()
            store_figures(company_id, now.date())
            roles.forget_old(company_id, now)
            tasks.forget_old(company_id, now)
            forget_old(company_id, old)
            apply_plan(Company.objects.get(id=company_id), now)


def _delete_old_sessions(now: datetime) -> None:
    """Sessions contain an e-mail address, so they are deleted with the account, or after a day without a
    completed sign-in."""
    Session.objects.filter(expire_date__lt=now).delete()
    accounts = {str(account) for account in User.objects.values_list("id", flat=True)}
    # Each change moves the end of a session on.
    end_after_a_day = now + timedelta(seconds=settings.SESSION_COOKIE_AGE) - TIME_TO_SIGN_IN
    for session in Session.objects.iterator():
        account = session.get_decoded().get(SESSION_KEY)
        if account not in accounts if account else session.expire_date < end_after_a_day:
            session.delete()


def forget_old(company_id: int, old: datetime) -> None:
    """Deletes cards, orders and removed Macs that the dashboard no longer displays."""
    Card.objects.filter(company_id=company_id, ended_at__lt=old).delete()
    Command.objects.filter(company_id=company_id, created_at__lt=old).delete()
    Mac.objects.filter(company_id=company_id, removed_at__lt=old).delete()


def apply_plan(company: Company, now: datetime) -> None:
    if notice := plans.apply(company, now):
        transaction.on_commit(partial(tell_owners, company, f"{company.name} requires more seats", notice))


def end_card_without_macs(mac: Mac, now: datetime) -> None:
    """Removes the Mac from its cards, and ends cards that do not have another Mac."""
    left = list(Card.objects.filter(macs__mac=mac, ended_at=None))
    CardMac.objects.filter(mac=mac).delete()
    for card in left:
        cards.end_without_macs(card, now)
