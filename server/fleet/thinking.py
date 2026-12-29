"""Lets Claude or ChatGPT answer questions about the Macs of a company.

The model receives the question and the current problems and can request data through five fixed queries, which
are limited to the company. An answer never changes anything. If it contains an order, the dashboard shows a
button, which sends the order through the same code as typed text.
"""

import json
import logging
import re
import time
from collections.abc import Callable, Iterable
from datetime import datetime, timedelta
from itertools import groupby
from typing import Any
from zoneinfo import ZoneInfo

from django.db.models import Avg, Count, F, Q, QuerySet
from django.db.models.functions import ExtractHour, TruncHour
from django.utils import timezone

from . import box, cards, conversations, llm, tenancy, words
from .conversations import Conversation, Query, Reply
from .hidden_names import HOME, REMOVED, UNNAMED, HiddenNames
from .jobs import local_time
from .models import Card, Company, Hour, Mac, Median, Minute, Place, Problem, Repair

logger = logging.getLogger(__name__)

MOST_REQUESTS = 5
SECONDS_FOR_A_PERSON = 45
# Leaves enough time for the regular check of the offices if all jobs of the worker wait for an answer.
SECONDS_FOR_A_CARD = 120
# Answers usually take less time.
SECONDS_OF_AN_ANSWER = 12
# A problem that returns within this time keeps the earlier advice.
TIME_OF_AN_ADVICE = timedelta(hours=24)
TIME_AFTER_A_FAILURE = timedelta(hours=1)
MOST_ROWS = 25
MOST_DAYS = 60
ORDER = re.compile(
    r"undo|never disconnect the vpn|report \[office \d+\]|continue \[office \d+\]|"
    r"pause \[office \d+\] (?:until (?:tomorrow|monday|tuesday|wednesday|thursday|friday|saturday|sunday|\d{1,2}:\d\d)|for \d{1,2} (?:hours?|days?))",
    re.I,
)

Reader = Callable[["Desk", dict[str, Any]], Any]


class UnknownNameError(Exception):
    """An invalid query. The model reads the text."""


class Desk:
    """The state that all queries of a question share."""

    def __init__(self, company: Company, now: datetime) -> None:
        self.company, self.now, self.names = company, now, HiddenNames(company)
        self.cards = [card for card in cards.shown_cards(now).filter(company=company) if card.state == Card.State.OPEN]

    def narrowed(self, rows: QuerySet, asked: dict[str, Any], place: str = "place", mac: str = "") -> QuerySet:
        """Limits the rows to Macs with a seat and to the requested office and Mac."""
        rows = rows.filter(**{f"{mac}__is_outside_plan" if mac else "is_outside_plan": False})
        if text := asked.get("office"):
            rows = rows.filter(self._in_office(text, place))
        if text := asked.get("mac"):
            found = self.names.find(text)
            if not isinstance(found, Mac):
                raise UnknownNameError(f"There is no {text}. The Macs are [Mac 1] to [Mac {len(self.names.macs)}].")
            if found.is_outside_plan:
                raise UnknownNameError(f"{text} does not have a seat, so its data is hidden.")
            rows = rows.filter(**{mac: found})
        return rows

    def _in_office(self, text: str, place: str) -> Q:
        """Raises an error for an unknown name. An empty result would suggest that the office does not have
        problems."""
        named = [office.id for office in self.names.offices]
        if text == HOME:
            return ~Q(**{f"{place}__in": [*named, *self.names.unnamed_offices]})
        if text == UNNAMED:
            return Q(**{f"{place}__in": self.names.unnamed_offices})
        office = self.names.find(text)
        if not isinstance(office, Place):
            known = ", ".join([*map(self.names.office, named), UNNAMED, HOME])
            raise UnknownNameError(f"There is no office with the name {text}. These exist: {known}.")
        return Q(**{place: office})

    def since(self, asked: dict[str, Any]) -> datetime:
        return self.now - timedelta(days=min(max(int(asked["days"]), 1), 365))

    def label(self, group: str, value: Any) -> str:
        if group == "office":
            return self.names.office(value)
        if group == "mac":
            return next((self.names.mac(mac) for mac in self.names.macs if mac.id == value), REMOVED)
        return str(value) if value not in (None, "") else "unknown"


def _state_of(mac: Mac, now: datetime) -> str:
    if mac.last_contact_at <= now - cards.RECENT:
        return "asleep"
    return mac.cause or "works"


def _count_macs(desk: Desk, asked: dict[str, Any]) -> Any:
    group = asked["by"]
    counts: dict[str, int] = {}
    for mac in desk.narrowed(Mac.objects.filter(company=desk.company, removed_at=None).select_related("place"), asked):
        value = {
            "office": desk.names.office(mac.place_id), "state": _state_of(mac, desk.now), "macos": mac.os_version,
            "deriba": mac.deriba_version, "model": mac.model,
        }[group] or "unknown"  # fmt: skip
        counts[value] = counts.get(value, 0) + 1
    return dict(sorted(counts.items(), key=lambda entry: -entry[1])[:MOST_ROWS])


def _list_macs(desk: Desk, asked: dict[str, Any]) -> Any:
    rows = []
    for mac in desk.narrowed(Mac.objects.filter(company=desk.company, removed_at=None).select_related("place"), asked):
        state = _state_of(mac, desk.now)
        kind = state if state in ("works", "asleep") else "problem"
        if asked["state"] in ("any", kind):
            minutes = round((desk.now - mac.last_contact_at).total_seconds() / 60)
            rows.append(
                {"mac": desk.names.mac(mac), "office": desk.names.office(mac.place_id), "state": state, "macos": mac.os_version, "last_report": f"{minutes} minutes ago"}
            )  # fmt: skip
    rows.sort(key=lambda row: row["state"] in ("works", "asleep"))
    return {"macs": len(rows), "rows": rows[:MOST_ROWS]}


def _first_rows(found: QuerySet, group: str, most_first: str) -> list[dict[str, Any]]:
    """Keeps the latest days or the largest groups."""
    if group == "day":
        return list(found.order_by("-value")[:MOST_DAYS])[::-1]
    return list(found.order_by("value" if group == "hour" else most_first)[:MOST_ROWS])


def _count_problems(desk: Desk, asked: dict[str, Any]) -> Any:
    group = asked["by"]
    rows = Problem.objects.filter(company=desk.company, day__gte=local_time(desk.company, desk.since(asked)).date())
    rows = rows.exclude(cause="")
    rows = desk.narrowed(rows, asked, mac="mac")
    if group == "hour":
        zone = local_time(desk.company, desk.now).tzinfo
        rows = rows.exclude(started_at=None).annotate(hour=ExtractHour("started_at", tzinfo=zone))
    column = {"office": "place"}.get(group, group)
    found = rows.values(value=F(column)).annotate(problems=Count("id"), macs=Count("mac", distinct=True))
    return [
        {group: desk.label(group, row["value"]), "problems": row["problems"], "macs": row["macs"]}
        for row in _first_rows(found, group, "-problems")
    ]


def _count_repairs(desk: Desk, asked: dict[str, Any]) -> Any:
    group = asked["by"]
    day = cards.day_of_repair(ZoneInfo(desk.company.time_zone))
    rows = Repair.objects.filter(company=desk.company, at__gte=desk.since(asked)).annotate(day=day)
    rows = desk.narrowed(rows, asked, place="mac__place", mac="mac")
    column = {"office": "mac__place", "starter": "origin", "result": "state"}.get(group, group)
    found = rows.values(value=F(column)).annotate(repairs=Count("id"), macs=Count("mac", distinct=True))
    return [
        {group: desk.label(group, row["value"]), "repairs": row["repairs"], "macs": row["macs"]}
        for row in _first_rows(found, group, "-repairs")
    ]


def _mean(values: Iterable[float | None]) -> float | None:
    known = [value for value in values if value is not None]
    return sum(known) / len(known) if known else None


def _measure(desk: Desk, asked: dict[str, Any]) -> Any:
    hours = min(max(int(asked["hours"]), 1), 720)
    since = desk.now - timedelta(hours=hours)
    # The table with the hours is complete up to this time (jobs.keep_measurements).
    present = desk.now.replace(minute=0, second=0, microsecond=0) - timedelta(hours=1)
    at_work = Q(mac__is_server=True) | Q(mac__place__kind=Place.Kind.OFFICE)
    # The index of the minutes begins with the Mac. Without this filter, the query would read all companies.
    macs = Mac.objects.filter(company=desk.company)
    old, new = (
        desk.narrowed(rows.filter(at_work, company=desk.company), asked, place="mac__place", mac="mac")
        for rows in (
            Hour.objects.filter(at__gt=since - timedelta(hours=1), at__lt=present),
            Minute.objects.filter(at__gte=max(since, present), mac__in=macs),
        )
    )
    found = list(
        old.values("target", hour=F("at"))
        .annotate(lost=Avg("lost_percent"), ms=Avg("milliseconds"), macs=Count("mac", distinct=True))
        .order_by("target", "hour")
    )
    # Like the table with the hours, this calculates one value for each Mac first.
    of_macs = (
        new.values("mac", "target", hour=TruncHour("at"))
        .annotate(lost=Avg("lost_percent"), ms=Median("milliseconds"))
        .order_by("target", "hour")
    )
    for (target, hour), group in groupby(of_macs, key=lambda row: (row["target"], row["hour"])):
        rows = list(group)
        lost, ms = _mean(row["lost"] for row in rows), _mean(row["ms"] for row in rows)
        found.append({"target": target, "hour": hour, "lost": lost, "ms": ms, "macs": len(rows)})
    zone = local_time(desk.company, desk.now).tzinfo
    targets: dict[str, dict[str, Any]] = {}
    # Periods up to two days use hours, and longer periods use days.
    pattern = "%a %H:00" if hours <= 48 else "%Y-%m-%d"
    sums: dict[tuple[str, str], list[tuple[float, float | None]]] = {}
    for row in found:
        time_of_row = f"{row['hour'].astimezone(zone):{pattern}}"
        sums.setdefault((row["target"], time_of_row), []).append((row["lost"], row["ms"]))
        targets.setdefault(row["target"], {"macs": 0, "times": {}})
        targets[row["target"]]["macs"] = max(targets[row["target"]]["macs"], row["macs"])
    for (target, time_of_row), values in sums.items():
        lost, ms = (_mean(column) for column in zip(*values, strict=True))
        targets[target]["times"][time_of_row] = {
            "lost_percent": round(lost, 1),
            "milliseconds": None if ms is None else round(ms, 1),
        }
    return targets or "There are no measurements in this time."


READERS: dict[str, Reader] = {
    "count_macs": _count_macs, "list_macs": _list_macs, "count_problems": _count_problems,
    "count_repairs": _count_repairs, "measure": _measure,
}  # fmt: skip


def _facts(desk: Desk, question: str) -> str:
    here = local_time(desk.company, desk.now)
    present: dict[tuple[str, str], int] = {}
    on: dict[str, list[int]] = {}
    for mac in desk.names.macs:
        if mac.is_outside_plan:
            continue
        office = desk.names.office(mac.place_id)
        counts = on.setdefault(office, [0, 0])
        counts[0] += 1
        state = _state_of(mac, desk.now)
        counts[1] += state != "asleep"
        if state not in ("asleep", "works"):
            present[office, state] = present.get((office, state), 0) + 1
    facts = {
        "text": desk.names.cover(question),
        "now": f"{here:%A, %Y-%m-%d %H:%M}",
        "macs": [{"office": office, "macs": total, "on_now": awake} for office, (total, awake) in on.items()],
        "problems_now": [{"office": office, "cause": cause, "macs": number} for (office, cause), number in present.items()],
        "open_cards": [
            {"card": number, "question": desk.names.cover(cards.view(card, desk.now)["headline"])}
            for number, card in enumerate(desk.cards, 1)
        ],
        "rules": [desk.names.cover(rule["sentence"]) for rule in box.rules(desk.company)],
        "causes": {name: f"The Macs {cause.many}. {cause.advice}".strip() for name, cause in words.CAUSES.items()},
    }  # fmt: skip
    return json.dumps(facts, ensure_ascii=False)


def _results(desk: Desk, queries: list[Query]) -> list[tuple[Query, str, bool]]:
    """Returns the text for each query, and whether it is an error."""
    results = []
    for query in queries:
        try:
            found = READERS[query.name](desk, query.values)
            results.append((query, json.dumps(found, ensure_ascii=False), False))
        except UnknownNameError as error:
            results.append((query, str(error), True))
    return results


def think(company_id: int, question: str) -> box.Answer | None:
    """Answers a question from the dashboard. None means that no model is available. Do not call this
    in a transaction."""
    try:
        return _ask(company_id, question, SECONDS_FOR_A_PERSON)
    except llm.BusyError:
        return None


def _ask(company_id: int, question: str, seconds: int) -> box.Answer | None:
    """Raises only BusyError, after which the question can be repeated."""
    end = time.monotonic() + seconds
    with tenancy.of_companies([company_id]):
        company = Company.objects.get(id=company_id)
        try:
            payer = llm.payer_of(company)
        except llm.NoAnswerError:
            return None
        desk = Desk(company, timezone.now())
        conversation = conversations.begin(payer.service, _facts(desk, question))
    is_second_try = False
    try:
        for number in range(1, MOST_REQUESTS + 1):
            left = end - time.monotonic()
            if left < SECONDS_OF_AN_ANSWER:
                break
            is_last = number == MOST_REQUESTS or left < 2 * SECONDS_OF_AN_ANSWER
            reply = _request(payer, conversation, is_last, left)
            if reply.queries:
                with tenancy.of_companies([company_id]):
                    results = _results(desk, reply.queries)
                conversation.add_results(results)
            elif reply.can_succeed_later and not is_second_try:
                is_second_try = True
            else:
                return _answer(desk, reply.answer) if reply.answer else None
    except llm.BusyError:
        raise
    except (llm.NoAnswerError, LookupError, TypeError, ValueError) as problem:
        logger.warning("No answer from %s: %s", payer.service.label, type(problem).__name__)
    return None


def _request(payer: llm.Payer, conversation: Conversation, is_last: bool, seconds: float) -> Reply:
    response = llm.ask(payer, conversation.path, conversation.body() | {"is_last": is_last}, seconds)
    status = response.status_code
    if status == 200:
        return conversation.read(response.json())
    logger.warning("%s responded with status %s", payer.service.label, status)
    is_free = "X-Cost-Unknown" not in response.headers
    is_temporary = status >= 500 or (status == 429 and not llm.is_about_account(response))
    error = llm.BusyError if is_free and is_temporary else llm.NoAnswerError
    raise error(status, "api_error", f"{payer.service.label} did not answer.")


def _answer(desk: Desk, text: str) -> box.Answer | None:
    said = json.loads(text)
    sentence = desk.names.restore(" ".join(said["answer"].split()))
    if not sentence:
        return None
    answer = box.Answer(sentence)
    order = " ".join(said["order"].split())
    if ORDER.fullmatch(order):
        order = desk.names.restore(order)
        answer.choices = [{"label": order[0].upper() + order[1:], "mac_id": None, "text": order}]
    if 1 <= said["card"] <= len(desk.cards):
        with tenancy.of_companies([desk.company.id]):
            card = (
                Card.objects.select_related("company", "place", "answered_by")
                .filter(id=desk.cards[said["card"] - 1].id)
                .first()
            )
            answer.card = cards.view(card, timezone.now()) if card else None
    return answer


def advise(company_id: int, card_id: str) -> None:
    """Adds the advice of the model to a card without a repair."""
    now = timezone.now()
    with tenancy.of_companies([company_id]):
        card = Card.objects.select_related("company", "place").filter(id=card_id).first()
        if card is None or "advice" in card.details or (card.ended_at and card.state != Card.State.NOT_DONE):
            return
        if known := _known_advice(card, now):
            _note_advice(card, **known)
            return
        view = cards.view(card, now)
        has_tried = card.macs.filter(state="not_done").exists()
        tried = f" Deriba tried to {words.order_of(card.repair)}, and it did not help." if has_tried else ""
    question = f"{view['headline']}{tried} {' '.join(view['why'])} What is the cause, and what should I do first?"
    answer = _ask(company_id, question, SECONDS_FOR_A_CARD)
    with tenancy.of_companies([company_id]):
        _note_advice(card, advice=answer.text if answer else "", advised_at=now.isoformat())


def _known_advice(card: Card, now: datetime) -> dict[str, str] | None:
    """The advice for an earlier card about the same problem. It is empty if the model did not answer."""
    same = Card.objects.filter(company_id=card.company_id, key=card.key, created_at__gt=now - TIME_OF_AN_ADVICE)
    latest = same.filter(details__has_key="advised_at").order_by("-created_at").first()
    if latest is None:
        return None
    known = {name: latest.details[name] for name in ("advice", "advised_at")}
    age = now - datetime.fromisoformat(known["advised_at"])
    return known if age < (TIME_OF_AN_ADVICE if known["advice"] else TIME_AFTER_A_FAILURE) else None


def _note_advice(card: Card, **advice: str) -> None:
    tenancy.lock_cards(card.company_id)
    card.refresh_from_db(fields=["details"])
    card.details |= advice
    card.save(update_fields=["details"])
