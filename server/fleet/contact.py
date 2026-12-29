"""The API for the Macs (docs/PROTOCOL.md).

A Mac joins with the code of its company and receives a token. It then reports every minute, and every 10
seconds during a problem. The reply contains the commands for the Mac, because the server cannot open
connections into the network of a company.
"""

import ipaddress
import secrets
import uuid
from datetime import UTC, datetime, time, timedelta
from typing import Annotated, Any, Literal

from django.conf import settings
from django.db import connection
from django.db.models import Q
from django.http import HttpRequest
from django.utils import timezone
from ninja import NinjaAPI, Schema
from ninja.errors import HttpError
from ninja.security import HttpBearer
from pydantic import AfterValidator, Field

from . import cards, jobs, plans, tasks, tenancy
from .models import Card, CardMac, Command, JoinCode, Mac, Minute, Place, Problem, Repair, Task
from .plain import plain, word
from .secret_text import digest, network_digest

SECONDS_BETWEEN_CONTACTS = 60
SECONDS_DURING_A_PROBLEM = 10
# A shorter interval would overload the server if a problem affects an office with 500 Macs for a long time.
SECONDS_DURING_AN_OLD_PROBLEM = 30
TIME_OF_A_NEW_PROBLEM = timedelta(minutes=10)
# While a Mac reports, no other computer can join with its hardware ID and take its place.
TIME_OF_A_PRESENT_MAC = timedelta(minutes=10)
# If other computers join repeatedly with the ID of an offline Mac, its original token stays valid for this
# time.
TIME_OF_AN_EARLIER_TOKEN = timedelta(days=30)
# A Mac with 10 targets sends 15,000 minutes per day, or twice as many after it was offline.
MOST_ROWS_PER_DAY = 50_000
# A Mac cannot move from an office to another location in less time.
SHORTEST_TRIP = timedelta(minutes=5)
# These reasons mean that a temporary repair was successful and is no longer necessary.
ENDS_OF_A_GOOD_REPAIR = {"old_way_works", "other_network"}

# Anybody with the code can choose these texts, which appear in messages and tables.
Name = Annotated[str, Field(max_length=100), AfterValidator(plain)]
Version = Annotated[str, Field(max_length=60), AfterValidator(word)]
Word = Annotated[str, Field(max_length=40, pattern=r"^[a-z0-9_]*$")]
Key = Annotated[str, Field(max_length=80)]
Seconds = Annotated[int, Field(ge=0, le=4_102_444_800)]
# Temporary repairs can last a weekend, and clocks can be wrong. Such values must not block the report.
Duration = Annotated[int, AfterValidator(lambda seconds: min(max(seconds, 0), 86_400))]


class Computer(Schema):
    name: Name
    person: Name = ""
    model: Version = ""
    os_version: Version = ""
    deriba_version: Version = ""
    # Used only at the first contact. Administrators can change it later. A virtual Mac never counts as a
    # server automatically.
    is_server: bool = False
    is_portable: bool = False
    is_virtual: bool = False


class JoinRequest(Schema):
    code: Annotated[str, Field(max_length=40)]
    machine: Annotated[str, Field(min_length=16, max_length=64, pattern=r"^[0-9a-f]+$")]
    computer: Computer
    # The previous token of this Mac, which proves its identity.
    token: Annotated[str, Field(max_length=100)] = ""


class PresentProblem(Schema):
    cause: Word
    # The repair that an administrator can order now, or an empty text.
    repair: Word = ""


class ReportedProblem(Schema):
    key: Key
    cause: Word
    started_unix_seconds: Seconds
    ended_unix_seconds: Seconds = 0
    # Problems at home start at noon, so that the server does not learn the time.
    is_private: bool = False


class ReportedRepair(Schema):
    record: Key
    repair: Word
    origin: Literal["alone", "asked", "company"]
    state: Literal["done", "not_done", "undone"]
    # The reason for the end of the repair, such as old_way_works.
    reason: Word = ""
    at_unix_seconds: Seconds
    seconds: Duration = 0
    is_private: bool = False


class ReportedMinute(Schema):
    target: Annotated[str, Field(max_length=40), AfterValidator(plain)]
    minute: Annotated[int, Field(ge=0, le=70_000_000)]
    lost_percent: Annotated[float, Field(ge=0, le=100)]
    milliseconds: Annotated[float, Field(ge=0, le=60_000)] | None = None


class Result(Schema):
    command: uuid.UUID
    state: Literal["done", "not_done", "undone", "refused"]
    reason: Annotated[str, Field(max_length=200)] = ""
    record: Key = ""


class Report(Schema):
    computer: Computer
    problem: PresentProblem | None = None
    problems: Annotated[list[ReportedProblem], Field(max_length=500)] = []
    repairs: Annotated[list[ReportedRepair], Field(max_length=200)] = []
    minutes: Annotated[list[ReportedMinute], Field(max_length=10_000)] = []
    results: Annotated[list[Result], Field(max_length=50)] = []
    # "stop" if the recorder is about to end.
    sign: Word = ""


class Order(Schema):
    id: str
    kind: str
    repair: str
    record: str


class Reply(Schema):
    company: str
    next_contact_seconds: int
    # False at home. The Mac then does not send times and measurements.
    wants_details: bool
    level: str
    alone: list[str]
    never: list[str]
    paused_until_unix_seconds: int
    commands: list[Order]
    # The service that answers questions with the API key of the company, or an empty text.
    service: str


class Token(HttpBearer):
    """Finds the Mac that has this token and opens the transaction of its company."""

    def authenticate(self, request: HttpRequest, token: str) -> tuple[int, int, str] | None:
        """Returns the company, the Mac and the digest of the token."""
        proof = digest(token)
        with tenancy.of_proof(proof):
            known = Mac.objects.filter(removed_at=None)
            row = known.filter(token_digest=proof).values_list("company_id", "id").first()
            if row is None:
                earlier = known.filter(earlier_token_digest=proof)
                row = earlier.values_list("company_id", "id").first()
                if row:
                    # If token_replaced_at is set, the original Mac was offline, and another computer had joined
                    # with its ID. Otherwise, the Mac itself has joined again and does not use its new token yet.
                    tenancy.enter_companies([row[0]])
                    earlier.filter(id=row[1]).exclude(token_replaced_at=None).update(
                        token_digest=proof, earlier_token_digest="", token_replaced_at=None
                    )
        return (*row, proof) if row else None


api = NinjaAPI(title="Deriba for Macs", urls_namespace="macs", docs_url=None, openapi_url=None)


def address_of(request: HttpRequest) -> str:
    """The public IP address of the sender. Only our own proxies can append to the header."""
    forwarded = [part.strip() for part in request.headers.get("X-Forwarded-For", "").split(",") if part.strip()]
    if settings.TRUSTED_PROXIES and len(forwarded) >= settings.TRUSTED_PROXIES:
        # Azure includes the port, and an IPv6 address then has brackets.
        address = forwarded[-settings.TRUSTED_PROXIES]
        if address.startswith("["):
            return address[1:].partition("]")[0]
        return address.rsplit(":", 1)[0] if address.count(":") == 1 else address
    return request.META["REMOTE_ADDR"]


def network_of(address: str) -> str:
    """The part of the address that all computers of a network share. For IPv6, this is the first half."""
    if ":" not in address:
        return address
    full = ipaddress.IPv6Address(address)
    if full.ipv4_mapped:
        # A server that accepts both versions receives IPv4 addresses in this form.
        return str(full.ipv4_mapped)
    return str(ipaddress.IPv6Network((int(full), 64), strict=False).network_address)


def _facts(computer: Computer) -> dict[str, Any]:
    facts = computer.dict(exclude={"is_server"})
    return facts | {"name": facts["name"] or "Mac"}


def _tokens_after(known: Mac | None, is_proven: bool, proof: str, now: datetime) -> dict[str, Any]:
    """Decides how long the previous token stays valid when a Mac joins again."""
    if known is None or known.removed_at:
        return {"earlier_token_digest": "", "token_replaced_at": None}
    replaced = known.token_replaced_at
    if is_proven:
        if replaced and replaced > now - TIME_OF_AN_EARLIER_TOKEN and proof == known.token_digest:
            # The sender may not be the real Mac, whose token therefore stays valid.
            return {}
        # The reply can get lost, so the old token stays valid until the Mac uses the new one.
        return {"earlier_token_digest": proof, "token_replaced_at": None}
    if known.earlier_token_digest and (replaced is None or replaced > now - TIME_OF_AN_EARLIER_TOKEN):
        return {"token_replaced_at": replaced or now}
    return {"earlier_token_digest": known.token_digest, "token_replaced_at": now}


def _refuse_a_stranger(known: Mac, code: JoinCode, now: datetime) -> None:
    """Hardware IDs are not secret, so an ID alone must not replace the token of a Mac."""
    if known.removed_at and code.created_at < known.removed_at:
        raise HttpError(
            403,
            "An administrator removed this Mac from your company after this link had been created. Ask for a new link "
            "to connect the Mac again.",
        )
    is_present = (
        not known.removed_at and known.last_sign != "stop" and known.last_contact_at > now - TIME_OF_A_PRESENT_MAC
    )
    if is_present:
        raise HttpError(
            409,
            "This Mac is already connected to your company. If you have reinstalled macOS or Deriba, wait 10 minutes "
            "and try again.",
        )


@api.post("/join")
def join(request: HttpRequest, body: JoinRequest) -> dict[str, str]:
    code = digest(body.code.strip().upper())
    with tenancy.of_proof(code):
        found = JoinCode.objects.filter(digest=code, withdrawn_at=None).first()
        if found is None:
            raise HttpError(
                404,
                "This link is incomplete, or an administrator has replaced it. Copy the complete link again, or ask "
                "your administrator for a new link.",
            )
        tenancy.enter_companies([found.company_id])
        now = timezone.now()
        known = Mac.objects.select_for_update().filter(company_id=found.company_id, machine=body.machine).first()
        proof = digest(body.token) if body.token else ""
        is_proven = bool(known and proof and not known.removed_at) and proof in (
            known.token_digest,
            known.earlier_token_digest,
        )
        if known and not is_proven:
            _refuse_a_stranger(known, found, now)
        company = found.company
        if (known is None or known.removed_at) and not plans.has_room(company, now):
            raise HttpError(
                403,
                "Your company does not have a free seat for this Mac. The owners of the company can buy another seat in the dashboard, under Settings, Seats.",
            )
        token = secrets.token_urlsafe(32)
        computer = body.computer
        fields = _facts(computer) | {"token_digest": digest(token), "removed_at": None, "last_contact_at": now}
        fields |= _tokens_after(known, is_proven, proof, now)
        if known and known.removed_at:
            # The Macs that joined last lose their seat first.
            fields["joined_at"] = now
        guess = {"is_server": computer.is_server and not computer.is_portable and not computer.is_virtual}
        mac, _ = Mac.objects.update_or_create(
            company_id=found.company_id, machine=body.machine, defaults=fields, create_defaults=fields | guess
        )
        if not is_proven and now - company.created_at > timedelta(days=1):
            # Administrators expect new Macs on the first day of a company. Later, an unknown computer may
            # have used the code or the ID of a known Mac.
            day = now.date().isoformat()
            card, _ = cards.open_card(company.id, Card.Kind.NEW_MACS, f"new:{day}")
            CardMac.objects.get_or_create(company_id=company.id, card=card, mac=mac)
        return {"token": token, "company": company.name}


@api.post("/contact", auth=Token(), response=Reply)
def contact(request: HttpRequest, body: Report) -> dict[str, Any]:
    company_id, mac_id, proof = request.auth  # type: ignore[attr-defined]
    now = timezone.now()
    with tenancy.of_companies([company_id]):
        if not tenancy.is_only_contact(mac_id):
            raise HttpError(
                429, "The server is still processing the previous report of this Mac. Try again in a minute."
            )
        # no_key allows other transactions to insert rows that refer to this Mac.
        rows = Mac.objects.select_for_update(of=("self",), no_key=True).select_related("company", "place")
        mac = rows.filter(id=mac_id, removed_at=None).first()
        if mac is None:
            # Somebody removed the Mac after the check of its token.
            raise HttpError(401, "This Mac is not connected to a company.")
        # The report covers the time since the last contact, so it belongs to the previous location.
        earlier = mac.place
        had_details = cards.has_details(mac, earlier)
        network = network_digest(mac.company.network_secret, network_of(address_of(request)))
        if mac.place is None or mac.place.network != network:
            mac.place = _place_with(network, mac, now)
        for name, value in _facts(body.computer).items():
            setattr(mac, name, value)
        had_problem = bool(mac.cause)
        mac.cause = body.problem.cause if body.problem else ""
        mac.offered_repair = body.problem.repair if body.problem else ""
        mac.problem_since = (mac.problem_since if had_problem else now) if body.problem else None
        if mac.place.kind == Place.Kind.OFFICE:
            mac.last_office = mac.place
        mac.last_contact_at, mac.last_sign = now, body.sign
        if mac.token_replaced_at is None and mac.token_digest == proof:
            # The Mac has received its new token.
            mac.earlier_token_digest = ""
        is_stored = _count_rows(mac, body, now)
        mac.save()
        rules = cards.rules_of(mac, now)
        # The dashboard hides Macs without a seat.
        has_news = not mac.is_outside_plan and not cards.is_settled(mac, rules)
        changes_cards = bool(body.results) or has_news
        if changes_cards:
            tenancy.lock_cards(company_id)
        _store_results(mac, body.results, now)
        if is_stored:
            _store_repairs(mac, body.repairs, now, had_details)
            _store_problems(mac, body.problems, now, earlier or mac.place, had_details)
        if is_stored and had_details:
            _store_minutes(mac, body.minutes, now)
        new_card = cards.note_problem(mac, rules, now) if changes_cards and not mac.is_outside_plan else None
        if new_card:
            jobs.announce(new_card)
        cards.ask_for_name(mac.place, now)
        if CardMac.objects.filter(mac=mac, state="working").exists():
            seconds = SECONDS_DURING_A_PROBLEM
        elif mac.problem_since:
            is_new = mac.problem_since > now - TIME_OF_A_NEW_PROBLEM
            seconds = SECONDS_DURING_A_PROBLEM if is_new else SECONDS_DURING_AN_OLD_PROBLEM
        else:
            seconds = SECONDS_BETWEEN_CONTACTS
        return {
            "company": mac.company.name,
            "next_contact_seconds": seconds,
            "wants_details": cards.has_details(mac, mac.place),
            "service": mac.company.llm_service if mac.company.llm_key else "",
            # A Mac that is about to stop does not read the reply. It receives the commands after its next
            # start.
            "commands": [] if body.sign else _take_commands(mac, now),
            **rules,
        }


def _count_rows(mac: Mac, report: Report, now: datetime) -> bool:
    """Counts the rows of this day. Returns False if there are more than a real Mac sends."""
    if mac.rows_day != now.date():
        mac.rows_day, mac.rows_today = now.date(), 0
    rows = mac.rows_today + len(report.minutes) + len(report.problems) + len(report.repairs)
    mac.rows_today = min(rows, MOST_ROWS_PER_DAY + 1)
    return rows <= MOST_ROWS_PER_DAY


def _place_with(network: str, mac: Mac, now: datetime) -> Place:
    """Returns the location that belongs to the current public address of the Mac.

    An office can receive a new address from its provider. Only desktop Macs can show this, because MacBooks
    also use phones and hotels as their connection.
    """
    office = mac.place.follows if mac.place and mac.place.follows else mac.place
    place, _ = Place.objects.get_or_create(company_id=mac.company_id, network=network)
    was_just_there = office and office.kind == Place.Kind.OFFICE and mac.last_contact_at > now - SHORTEST_TRIP
    is_new = place.follows is None and place.created_at > now - SHORTEST_TRIP
    if was_just_there and is_new and not mac.is_portable and not mac.is_virtual:
        # Always lock the cards before a location to prevent a deadlock.
        tenancy.lock_cards(mac.company_id)
        # An administrator may already have named this location or marked it as not an office.
        if Place.objects.filter(id=place.id, kind=Place.Kind.UNKNOWN).update(follows=office):
            place.follows = office
    return place


def _time(unix_seconds: int, now: datetime) -> datetime:
    """Limits the time to the present, because the clock of a Mac can be wrong."""
    return min(datetime.fromtimestamp(unix_seconds, UTC), now)


def _store_results(mac: Mac, results: list[Result], now: datetime) -> None:
    # The Mac may sleep between the repair and its report, so expired commands can still receive a result.
    is_waiting = Q(state="taken") | Q(state="expired", taken_at__isnull=False)
    for result in results:
        command = Command.objects.select_related("card").filter(is_waiting, id=result.command, mac=mac).first()
        if command is None:
            continue
        command.record = result.record or command.record
        cards.note_result(command, result.state, result.reason, now)
        if command.card and command.card.state == Card.State.NOT_DONE:
            jobs.advise.defer(company_id=mac.company_id, card_id=str(command.card.id))


def _finish_a_lost_command(mac: Mac, repair: ReportedRepair, has_helped: bool, now: datetime) -> None:
    """Finishes a command without a result. The recorder can stop after a repair and before it sends the
    result. The report of the repair then replaces it."""
    open_commands = Command.objects.select_related("card").filter(
        Q(state="taken") | Q(state="expired", taken_at__isnull=False), mac=mac
    )
    if repair.state == "undone" and not has_helped:
        command = open_commands.filter(kind="undo", record=repair.record).first()
        if command:
            cards.note_result(command, "undone", repair.reason, now)
        return
    if Command.objects.filter(mac=mac, record=repair.record).exists():
        return
    began = datetime.fromtimestamp(repair.at_unix_seconds, UTC)
    close = (began - cards.COMMAND_TIME, began + cards.COMMAND_TIME)
    command = open_commands.filter(kind="repair", repair=repair.repair, record="", taken_at__range=close).first()
    if command:
        command.record = repair.record
        cards.note_result(
            command, "not_done" if has_helped else repair.state, "not_needed" if has_helped else repair.reason, now
        )


def _store_repairs(mac: Mac, repairs: list[ReportedRepair], now: datetime, had_details: bool) -> None:
    noon_of_today = datetime.combine(jobs.local_time(mac.company, now).date(), time(12), UTC)
    for repair in repairs:
        at = _time(repair.at_unix_seconds, now)
        is_private = repair.is_private or (not had_details and repair.origin != "company")
        if repair.is_private:
            # Noon of the current day can be in the future, but later days are wrong.
            at = min(datetime.fromtimestamp(repair.at_unix_seconds, UTC), noon_of_today)
        elif is_private:
            at = datetime.combine(jobs.local_time(mac.company, at).date(), time(12), UTC)
        has_helped = repair.state == "undone" and repair.reason in ENDS_OF_A_GOOD_REPAIR
        # macOS refused to restore the old setting, so the repair is still active.
        is_stuck = repair.state == "undone" and repair.reason == "not_restored"
        # Wi-Fi is on again, but the internet connection does not work yet.
        only_stays = repair.state == "done" and repair.reason == "stays"
        fields = {
            "repair": repair.repair, "origin": repair.origin, "seconds": repair.seconds,
            "state": "done" if has_helped or is_stuck else "not_done" if only_stays else repair.state,
            "has_ended": has_helped or is_stuck,
        }  # fmt: skip
        if repair.origin == "company":
            _finish_a_lost_command(mac, repair, has_helped, now)
        # The Mac can report the same repair again from another location. The first report determines the
        # time.
        first = fields | {"company_id": mac.company_id, "at": at, "is_private": is_private}
        if is_private and Repair.objects.filter(mac=mac, record=repair.record, is_private=False).exists():
            # The repair began in the office and ended at home. Its duration would reveal the time of the
            # end.
            del fields["seconds"]
        Repair.objects.update_or_create(mac=mac, record=repair.record, defaults=fields, create_defaults=first)


def _store_problems(mac: Mac, problems: list[ReportedProblem], now: datetime, place: Place, had_details: bool) -> None:
    today = jobs.local_time(mac.company, now).date()
    for problem in problems:
        started = datetime.fromtimestamp(problem.started_unix_seconds, UTC)
        fields = {"cause": problem.cause}
        # The start of a private problem is noon in UTC, so the time zone does not matter.
        day = started if problem.is_private else jobs.local_time(mac.company, started)
        first = {"company_id": mac.company_id, "day": min(day.date(), today)}
        if not problem.is_private:
            # The Mac can report the same problem again from another location. The first report determines
            # the office.
            first["place"] = place
            if had_details:
                ended = _time(problem.ended_unix_seconds, now) if problem.ended_unix_seconds else None
                fields |= {"started_at": min(started, now), "ended_at": ended}
        Problem.objects.update_or_create(mac=mac, key=problem.key, defaults=fields, create_defaults=fields | first)


def _store_minutes(mac: Mac, minutes: list[ReportedMinute], now: datetime) -> None:
    oldest = now - timedelta(days=jobs.KEPT_DAYS_OF_MINUTES - 1)
    newest = now + timedelta(days=1)
    rows = {}
    for minute in minutes:
        at = datetime.fromtimestamp(minute.minute * 60, UTC)
        if oldest < at < newest:
            rows[minute.target, at] = (
                mac.company_id,
                mac.id,
                minute.target,
                at,
                minute.lost_percent,
                minute.milliseconds,
            )
    if not rows:
        return
    with connection.cursor() as cursor:
        cursor.executemany(
            f"INSERT INTO {Minute._meta.db_table} (company_id, mac_id, target, at, lost_percent, milliseconds) "  # noqa: S608
            "VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (mac_id, target, at) DO UPDATE "
            "SET lost_percent = EXCLUDED.lost_percent, milliseconds = EXCLUDED.milliseconds",
            list(rows.values()),
        )


def _take_commands(mac: Mac, now: datetime) -> list[dict[str, str]]:
    waiting = list(Command.objects.select_for_update().filter(mac=mac, state="waiting", expires_at__gt=now))
    for command in waiting:
        command.state, command.taken_at = "taken", now
        command.save(update_fields=["state", "taken_at"])
    return [
        {"id": str(command.id), "kind": command.kind, "repair": command.repair, "record": command.record}
        for command in waiting
    ]


class TaskQuestion(Schema):
    # The user of the Mac who sends this request. Several users can be signed in.
    user: Annotated[str, Field(max_length=100, pattern=r"^[^\x00-\x1f]*$")]
    agents: Annotated[list[Task.Agent], Field(max_length=2)]
    level: Literal["look", "change"]
    # The ID of the running task, or an empty text.
    running: uuid.UUID | Literal[""] = ""


@api.post("/tasks/next", auth=Token())
def next_task(request: HttpRequest, body: TaskQuestion) -> dict[str, Any]:
    company_id, mac_id, _ = request.auth  # type: ignore[attr-defined]
    with tenancy.of_companies([company_id]):
        return tasks.next_for(mac_id, body.user, body.agents, body.level, body.running or None, timezone.now())


class TaskResult(Schema):
    state: Literal["done", "failed", "refused", "stopped"]
    answer: Annotated[str, Field(max_length=tasks.MOST_LETTERS_OF_AN_ANSWER)] = ""
    proposal: Annotated[str, Field(max_length=tasks.MOST_LETTERS_OF_A_PROPOSAL)] = ""
    reason: Word = ""


@api.post("/tasks/{uuid:task_id}/result", auth=Token())
def finish_task(request: HttpRequest, task_id: uuid.UUID, body: TaskResult) -> dict[str, bool]:
    company_id, mac_id, _ = request.auth  # type: ignore[attr-defined]
    with tenancy.of_companies([company_id]):
        if not tasks.note_result(mac_id, task_id, body.state, body.answer, body.proposal, body.reason, timezone.now()):
            raise HttpError(404, "The task does not exist any more, or it belongs to another Mac.")
    return {"ok": True}
