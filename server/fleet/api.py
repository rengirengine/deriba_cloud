"""The requests of the dashboard and the card page. They require a sign-in."""

import csv
import io
import time
from collections import Counter
from collections.abc import Collection, Iterable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo, available_timezones

from allauth.account.internal.flows.login import get_authentication_records
from allauth.account.models import EmailAddress
from django.conf import settings
from django.contrib.auth import logout
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import connection
from django.db.models import Avg, Count, F, Q, QuerySet, Sum
from django.db.models.functions import TruncHour
from django.http import HttpRequest, HttpResponse
from django.utils import timezone
from ninja import NinjaAPI, Schema
from ninja.errors import HttpError
from ninja.security import django_auth
from pydantic import Field

from . import (
    box,
    cards,
    jobs,
    limits,
    llm,
    messages,
    payment,
    plans,
    profile,
    roles,
    tasks,
    team,
    tenancy,
    thinking,
    words,
)
from .models import (
    AgentTasks,
    Card,
    Company,
    Cost,
    Hour,
    Invitation,
    JoinCode,
    Level,
    LLMService,
    Mac,
    Median,
    Membership,
    Minute,
    Place,
    Problem,
    Repair,
    Role,
    Rule,
    Task,
    User,
)
from .plain import plain
from .secret_text import digest, encrypt

api = NinjaAPI(title="Deriba", urls_namespace="dashboard", auth=django_auth, docs_url=None, openapi_url=None)


@api.exception_handler(cards.NeedsFreshSignInError)
def ask_to_sign_in(request: HttpRequest, _: cards.NeedsFreshSignInError) -> HttpResponse:
    """Returns a status that makes the dashboard ask for a new sign-in and then repeat the action."""
    return api.create_response(
        request,
        {
            "detail": "This action requires a new sign-in with a code, which Deriba sends to your e-mail address.",
            "sign_in": "/accounts/reauthenticate/code/",
        },
        status=403,
    )


@api.exception_handler(roles.RefusedError)
def name_the_others(request: HttpRequest, refusal: roles.RefusedError) -> HttpResponse:
    return api.create_response(request, {"detail": str(refusal)}, status=403)


@api.exception_handler(cards.NotPossibleError)
def explain(request: HttpRequest, problem: cards.NotPossibleError) -> HttpResponse:
    return api.create_response(request, {"detail": str(problem)}, status=409)


@api.exception_handler(limits.TooManyError)
def refuse(request: HttpRequest, problem: limits.TooManyError) -> HttpResponse:
    return api.create_response(request, {"detail": str(problem)}, status=429)


def has_typed_a_code_now(request: HttpRequest) -> bool:
    """A sign-in with a code counts as a recent confirmation, so a second code is not necessary."""
    codes = [record["at"] for record in get_authentication_records(request, request.user) if record["method"] == "code"]
    return bool(codes) and time.time() - codes[-1] < settings.ACCOUNT_REAUTHENTICATION_TIMEOUT


@contextmanager
def scope(request: HttpRequest, company_id: int | None, permission: str | None) -> Iterator[tuple[Company, str]]:
    """Opens the transaction for one company of the person and checks the permission. People with several
    companies must specify one, because the settings contain the link that adds Macs.

    The permission None allows all members.
    """
    with tenancy.of_user(request.user.id) as mine:
        if not mine:
            raise HttpError(
                409,
                "You do not belong to a company yet. Create a company, or ask an administrator of your company to invite "
                "you.",
            )
        if company_id is None and len(mine) > 1:
            raise HttpError(409, "Select a company first, because you belong to more than one.")
        if company_id is not None and company_id not in mine:
            raise HttpError(404, "This company does not exist, or you are not a member of it.")
        company = Company.objects.get(id=company_id or next(iter(mine)))
        if permission:
            roles.check(company.id, mine[company.id], permission)
        yield company, mine[company.id]


# --- Invitations -------------------------------------------------------------------------


def proven_address(user: User) -> str | None:
    """Some providers accept unconfirmed addresses, so this returns only confirmed ones."""
    email = user.email.lower()
    is_proven = EmailAddress.objects.filter(user=user, email__iexact=email, verified=True).exists()
    return email if is_proven else None


def invitations_of(user: User) -> list[dict[str, Any]]:
    """The open invitations with the address of the inviter. Anybody can create a company with a familiar
    name, so the invited person needs this address to decide."""
    email = proven_address(user)
    if email is None:
        return []
    with tenancy.of_proof(email):
        found = list(Invitation.objects.filter(email=email).order_by("id"))
        tenancy.enter_companies([invitation.company_id for invitation in found])
        names = dict(Company.objects.values_list("id", "name"))
    return [
        {"id": invitation.id, "company": names[invitation.company_id], "inviter": invitation.inviter}
        for invitation in found
    ]


class InvitationBody(Schema):
    reply: Literal["yes", "no"]


@api.post("/invitations/{int:invitation_id}/answer")
def answer_invitation(request: HttpRequest, invitation_id: int, body: InvitationBody) -> dict[str, bool]:
    email = proven_address(request.user)
    with tenancy.of_proof(email or ""):
        found = Invitation.objects.filter(id=invitation_id, email=email or "")
        if invitation := found.first():
            tenancy.enter_companies([invitation.company_id])
            team.lock(invitation.company_id)
        # The invitation can change before this transaction has the lock.
        invitation = found.first()
        if invitation is None:
            raise HttpError(
                404, "This invitation is no longer valid. Ask the person who invited you for a new invitation."
            )
        if body.reply == "yes":
            team.join(invitation, request.user)
        else:
            invitation.delete()
    return {"ok": True}


# --- Now ---------------------------------------------------------------------------------


@api.get("/now")
def now_page(request: HttpRequest) -> dict[str, Any]:
    invitations = invitations_of(request.user)
    now = timezone.now()
    with tenancy.of_user(request.user.id) as mine:
        companies = list(Company.objects.order_by("name"))
        has_several = len(companies) > 1
        views = [
            roles.for_person(view, mine[view["company_id"]]) for view in cards.views(now, names_company=has_several)
        ]
        later = [
            roles.for_person(view, mine[view["company_id"]]) for view in cards.later(now, names_company=has_several)
        ]
        total = Mac.in_plan.count()
        hidden = Mac.objects.filter(removed_at=None, is_outside_plan=True).count()
        found: dict[int, tuple[str, str]] = {}
        repaired: list[dict[str, Any]] = []
        on = 0
        for company in companies:
            on += cards.recent_macs(company.id, now).filter(is_outside_plan=False).count()
            found |= cards.present_problems(company.id, now)
            repaired += cards.repaired(company, now, names_company=has_several)
        offline = box.offline_places()
        recent = Mac.in_plan.filter(last_contact_at__gt=now - cards.RECENT, place__in=list(offline))
        on -= sum(box.is_offline(mac, offline[mac.place_id]) for mac in recent)
        problems = Counter(found.values())
        on_cards = {mac_id for view in _open_problems(views) for mac_id in view["mac_ids"]}
        can_add = any(roles.includes(role, "macs") for role in mine.values())
        return {
            "companies": [
                {"id": company.id, "name": company.name, "zone": company.time_zone,
                 "may": roles.permissions_of(mine[company.id]),
                 "plan": plans.document(company, plans.standing_of(company, now), mine[company.id], now)}
                for company in companies
            ],
            "invitations": invitations,
            "headline": headline(views, on, problems, hidden) if total else words.without_macs(can_add=can_add, has_hidden=bool(hidden)),
            "note": note(total, on, hidden),
            "cards": views,
            "later": later,
            "repaired": sorted(repaired, key=lambda line: line["at"] or line["day"], reverse=True),
            "mac_count": total,
            "offices": offices(found, offline, now, names_company=has_several),
            "macs_without_card": [mac_id for mac_id in found if mac_id not in on_cards],
        }  # fmt: skip


def offices(
    found: Collection[int], offline: dict[int, Card], now: datetime, *, names_company: bool
) -> list[dict[str, Any]]:
    """The offices with a name, sorted by the number of problems."""
    macs = Mac.in_plan.filter(place__kind=Place.Kind.OFFICE).exclude(place__name="")
    rows = macs.values("place", "place__name", "company__name").annotate(
        macs=Count("id"),
        online=Count("id", filter=Q(last_contact_at__gt=now - cards.RECENT)),
        problems=Count("id", filter=Q(id__in=list(found))),
    )
    documents = [
        {
            "id": row["place"],
            "name": f"{row['company__name']}, {row['place__name']}" if names_company else row["place__name"],
            "macs": row["macs"],
            "online": 0 if row["place"] in offline else row["online"],
            "problems": 0 if row["place"] in offline else row["problems"],
            "is_offline": row["place"] in offline,
        }
        for row in rows
    ]
    return sorted(documents, key=lambda office: (not office["is_offline"], -office["problems"], office["name"].lower()))


def _open_problems(views: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        view
        for view in views
        if view["state"] in ("open", "working") and view["kind"] in ("problem", "offline", "silent")
    ]


def headline(views: list[dict[str, Any]], on: int, problems: dict[tuple[str, str], int], hidden: int) -> str:
    """Describes the worst problem, or says that there are none."""
    if open_problems := _open_problems(views):
        return open_problems[0]["headline"]
    if problems:
        number = sum(problems.values())
        if len(problems) == 1:
            what = words.problem_words(*next(iter(problems)))
            return f"{words.count_of(number)} {what.one if number == 1 else what.many}."
        return f"{words.count_of(number)} have different problems."
    macs = "Macs with a seat" if hidden else "Macs"
    if not on:
        return f"All {macs} are asleep, turned off or offline."
    return f"Deriba did not detect any problems{f' on the {macs}' if hidden else ''}."


def note(total: int, on: int, hidden: int) -> str:
    if not total:
        return ""
    text = f"{on} of {words.count_of(total)} {'is' if total == 1 else 'are'} online."
    if hidden:
        more = words.count_of(hidden).replace(" ", " more ")
        why = "this Mac does" if hidden == 1 else "these Macs do"
        text += f" The problems of {more} are hidden because {why} not have a seat."
    return text


class AnswerBody(Schema):
    reply: Literal["yes", "no", "undo"]
    text: Annotated[str, Field(max_length=100)] = ""


def _card(card_id: str) -> Card:
    card = Card.objects.select_related("company", "place", "answered_by").filter(id=card_id).first()
    if card is None:
        raise HttpError(404, "This problem or question does not exist any more, or it belongs to another company.")
    return card


def _view(mine: dict[int, str], card: Card) -> dict[str, Any]:
    return roles.for_person(cards.view(card, timezone.now(), names_company=len(mine) > 1), mine[card.company_id])


@api.get("/cards/{uuid:card_id}")
def one_card(request: HttpRequest, card_id: str) -> dict[str, Any]:
    with tenancy.of_user(request.user.id) as mine:
        return _view(mine, _card(card_id))


@api.post("/cards/{uuid:card_id}/answer")
def answer_card(request: HttpRequest, card_id: str, body: AnswerBody) -> dict[str, Any]:
    with tenancy.of_user(request.user.id) as mine:
        tenancy.lock_cards(_card(card_id).company_id)
        card = _card(card_id)
        roles.check(card.company_id, mine[card.company_id], roles.OF_CARDS[card.kind])
        cards.answer(card, request.user, body.reply, has_signed_in_now=has_typed_a_code_now(request), text=body.text)
        if card.kind == Card.Kind.PROBLEM and body.reply != "undo":
            jobs.send_card.defer(company_id=card.company_id, card_id=str(card.id), kind="answered")
        return _view(mine, card)


# --- The box -----------------------------------------------------------------------------


class AskBody(Schema):
    text: Annotated[str, Field(min_length=1, max_length=2000)]
    mac_id: int | None = None
    company_id: int | None = None


@api.post("/ask")
def ask(request: HttpRequest, body: AskBody) -> dict[str, Any]:
    """Tries the fixed phrases first and the language model second. Without its answer, it treats the text
    as a complaint."""
    with scope(request, body.company_id, "ask") as (company, role):
        answer = box.answer(company, request.user, role, body.text, body.mac_id)
        if answer is None and box.is_plain(company, body.text):
            answer = box.complaint(company, body.text)
    if answer is None:
        answer = thinking.think(company.id, body.text)
    with tenancy.of_companies([company.id]):
        if answer is None:
            answer = box.complaint(company, body.text)
            if answer.choices and llm.has_payer(company):
                service = LLMService(company.llm_service).label
                answer.text = (
                    f"{service} did not answer, but Deriba can examine the measurements of one Mac. {answer.text}"
                )
        return box.for_person(answer, role) | {"company_id": company.id}


# --- Macs --------------------------------------------------------------------------------

# The state "gone" means that the problem ended without an answer.
STATES_ON_A_CARD = ["has", "working", "done", "not_needed", "not_done", "refused", "no_answer", "undone", "kept"]


def _mac_row(mac: Mac, now: datetime, offline: dict[int, Card], is_unnamed_office: bool) -> dict[str, Any]:
    is_offline = mac.place_id in offline and box.is_offline(mac, offline[mac.place_id])
    is_on = not is_offline and mac.last_contact_at > now - cards.RECENT
    if is_offline:
        state = "Offline because the office is offline"
    elif not is_on:
        state = "Asleep, turned off or offline"
    else:
        state = words.problem_words(mac.offered_repair, mac.cause).one if mac.cause else "Connection is working"
    place = mac.place.name if mac.place else ""
    if is_unnamed_office:
        place = "Unnamed office"
    elif mac.place and not place and not mac.is_server:
        place = "Home"
    if mac.is_outside_plan:
        state, is_on, is_offline = "Does not have a seat", False, False
    return {
        "id": mac.id, "name": mac.name, "person": mac.person, "company": mac.company.name, "place": place,
        "state": state[0].upper() + state[1:], "is_on": is_on, "has_problem": is_offline or (is_on and bool(mac.cause)), "model": mac.model, "os_version": mac.os_version,
        "deriba_version": mac.deriba_version, "is_server": mac.is_server, "is_portable": mac.is_portable, "last_contact_at": mac.last_contact_at.isoformat(),
        "is_outside_plan": mac.is_outside_plan,
    }  # fmt: skip


@api.get("/macs")
def macs(request: HttpRequest) -> list[dict[str, Any]]:
    """All Macs in all companies of the person."""
    now = timezone.now()
    with tenancy.of_user(request.user.id):
        found = list(Mac.objects.filter(removed_at=None).select_related("place", "company"))
        offline, unnamed = box.offline_places(), box.unnamed_offices(found)
        rows = [_mac_row(mac, now, offline, mac.place_id in unnamed) for mac in found]
        return sorted(rows, key=lambda row: (not row["has_problem"], not row["is_on"], row["name"].lower()))


def _mac(mine: dict[int, str], mac_id: int, permission: str | None) -> Mac:
    """The permission None allows all members."""
    mac = Mac.objects.select_related("place", "company").filter(id=mac_id, removed_at=None).first()
    if mac is None:
        raise HttpError(404, "This Mac does not exist, or somebody has removed it from the company.")
    if permission:
        roles.check(mac.company_id, mine[mac.company_id], permission)
    if mac.is_outside_plan and permission in ("repair", "tasks"):
        raise cards.NotPossibleError("This Mac does not have a seat. An owner can add seats in Settings.")
    return mac


def _measurements(mac: Mac, hours: int, now: datetime) -> list[dict[str, Any]]:
    """Minutes for periods up to two days, otherwise hours."""
    since = now - timedelta(hours=hours)
    fields = ["target", "at", "lost_percent", "milliseconds"]
    minutes = Minute.objects.filter(mac_id=mac.id, company_id=mac.company_id, at__gt=since)
    if hours <= 48:
        rows = list(minutes.values_list(*fields))
    else:
        # The table of the hours is complete only until here (jobs.keep_measurements).
        present = now.replace(minute=0, second=0, microsecond=0) - timedelta(hours=1)
        old = Hour.objects.filter(mac_id=mac.id, company_id=mac.company_id, at__gt=since, at__lt=present)
        new = minutes.filter(at__gte=present).values("target", hour=TruncHour("at"))
        present_hours = new.values_list("target", "hour", Avg("lost_percent"), Median("milliseconds"))
        rows = [*old.values_list(*fields), *present_hours]
    lines: dict[str, dict[str, Any]] = {}
    for target, at, lost, milliseconds in sorted(rows, key=lambda row: row[:2]):
        line = lines.setdefault(target, {"target": target, "at": [], "lost": [], "milliseconds": []})
        line["at"].append(int(at.timestamp()))
        line["lost"].append(round(lost, 1))
        line["milliseconds"].append(None if milliseconds is None else round(milliseconds, 1))
    return list(lines.values())


@api.get("/macs/{int:mac_id}")
def one_mac(request: HttpRequest, mac_id: int, hours: Annotated[int, Field(ge=1, le=17520)] = 24) -> dict[str, Any]:
    now = timezone.now()
    with tenancy.of_user(request.user.id) as mine:
        mac = _mac(mine, mac_id, None)
        role = mine[mac.company_id]
        if mac.is_outside_plan:
            # The page of a hidden Mac still exists, because administrators can remove the Mac there.
            return _mac_row(mac, now, {}, is_unnamed_office=False) | {
                "zone": mac.company.time_zone, "may": roles.permissions_of(role), "is_private": False,
                "lines": [], "log": [], "card": None, "fix": None, "fix_risk": None, "agents": None, "tasks": [],
            }  # fmt: skip
        zone = ZoneInfo(mac.company.time_zone)
        is_private = not cards.has_details(mac, mac.place)
        problems = Problem.objects.filter(mac=mac, day__gt=(now - timedelta(days=30)).date()).order_by(
            "-day", "-started_at"
        )[:100]
        present = _present_problem(mac, problems, now)
        repairs = Repair.objects.filter(mac=mac).annotate(day=cards.day_of_repair(zone)).order_by("-at")[:100]
        log = [
            {
                "at": problem.started_at.isoformat() if problem.started_at else None, "day": problem.day.isoformat(),
                "until": problem.ended_at.isoformat() if problem.ended_at and problem != present else None,
                "text": _problem_line(mac, problem, still_exists=problem == present),
            }
            for problem in problems
        ] + [
            {"at": cards.time_of(repair), "day": repair.day.isoformat(), "until": None, "text": _repair_line(mac, repair)}
            for repair in repairs
        ]  # fmt: skip
        log.sort(key=lambda line: line["at"] or line["day"], reverse=True)
        # Finished cards stay visible for a while, so that people can see the result and undo the repair.
        card = (
            cards.shown_cards(now)
            .filter(kind=Card.Kind.PROBLEM, macs__mac=mac, macs__state__in=STATES_ON_A_CARD)
            # An open card has priority over a finished one, even if the finished one is newer.
            .order_by(F("ended_at").desc(nulls_first=True), "-created_at")
            .first()
        )
        view = cards.view(card, now) if card else None
        is_asked = view is not None and view["yes"] is not None
        fix = None if is_asked or not roles.includes(role, "repair") else cards.offered_repair(mac, now)
        neighbors = Mac.objects.filter(place=mac.place, removed_at=None).select_related("place") if mac.place else []
        return _mac_row(mac, now, box.offline_places(), bool(box.unnamed_offices(neighbors))) | {
            "zone": mac.company.time_zone, "may": roles.permissions_of(role),
            "is_private": is_private, "lines": [] if is_private else _measurements(mac, hours, now), "log": log[:100],
            "card": roles.for_person(view, role) if view else None,
            "fix": fix, "fix_risk": words.REPAIRS[mac.offered_repair].risk if fix else None,
            "agents": tasks.agents_of(mac, now), "tasks": tasks.documents(mac, role, now),
        }  # fmt: skip


@api.post("/macs/{int:mac_id}/fix")
def fix_mac(request: HttpRequest, mac_id: int) -> dict[str, Any]:
    """Orders the repair that the Mac currently offers, even after "Not now" or during a pause."""
    with tenancy.of_user(request.user.id) as mine:
        tenancy.lock_cards(_mac(mine, mac_id, "repair").company_id)
        mac = _mac(mine, mac_id, "repair")
        card = cards.fix_mac(mac, request.user, timezone.now(), has_signed_in_now=has_typed_a_code_now(request))
        jobs.send_card.defer(company_id=card.company_id, card_id=str(card.id), kind="answered")
        return {"card": _view(mine, card)}


def _present_problem(mac: Mac, problems: Iterable[Problem], now: datetime) -> Problem | None:
    """The latest of these problems if it still exists. Each report about it contains an end, which is the
    time of the last contact before the report."""
    if not mac.cause or mac.last_contact_at <= now - cards.RECENT:
        return None
    same = (problem for problem in problems if problem.cause == mac.cause and problem.ended_at)
    latest = next(same, None)
    return latest if latest and latest.ended_at > now - cards.TIME_OF_A_REPORTED_END else None


def _problem_line(mac: Mac, problem: Problem, *, still_exists: bool) -> str:
    """Tom's Mac had a weak Wi-Fi signal."""
    cause = words.cause_words(problem.cause).one
    # The server does not learn when a problem at home ended.
    is_over = not still_exists and (problem.ended_at or problem.started_at is None)
    return f"{words.title_of(mac)} {words.in_past(cause) if is_over else cause}."


def _repair_line(mac: Mac, repair: Repair) -> str:
    if repair.state == "done":
        return words.repaired_line(mac, repair.repair, repair.seconds)
    if repair.state == "not_done":
        return f"Deriba tried to {words.order_of(repair.repair)}, but the repair did not solve the problem."
    return f"Deriba {words.done_of(repair.repair)} on {words.title_of(mac)} and later undid the repair."


@api.get("/macs/{int:mac_id}/export")
def export(request: HttpRequest, mac_id: int, hours: Annotated[int, Field(ge=1, le=17520)] = 24) -> HttpResponse:
    now = timezone.now()
    with tenancy.of_user(request.user.id) as mine:
        mac = _mac(mine, mac_id, None)
        is_shown = cards.has_details(mac, mac.place) and not mac.is_outside_plan
        lines = _measurements(mac, hours, now) if is_shown else []
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["time_utc", "target", "lost_percent", "milliseconds"])
    for line in lines:
        for at, lost, milliseconds in zip(line["at"], line["lost"], line["milliseconds"], strict=True):
            writer.writerow(
                [f"{datetime.fromtimestamp(at, tz=now.tzinfo):%Y-%m-%d %H:%M}", line["target"], lost, milliseconds]
            )
    return HttpResponse(
        buffer.getvalue(),
        content_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="mac-{mac_id}.csv"'},
    )


class MacBody(Schema):
    is_server: bool


@api.patch("/macs/{int:mac_id}")
def change_mac(request: HttpRequest, mac_id: int, body: MacBody) -> dict[str, bool]:
    """Deriba notifies the company when a server is offline."""
    with tenancy.of_user(request.user.id) as mine:
        mac = _mac(mine, mac_id, "macs")
        if body.is_server and mac.is_portable:
            raise HttpError(422, "Deriba cannot monitor a MacBook as a server, because MacBooks also leave the office.")
        if body.is_server != mac.is_server:
            mac.is_server = body.is_server
            mac.save(update_fields=["is_server"])
            what = "a server" if mac.is_server else "a personal Mac"
            roles.note(mac.company_id, request.user, f"Marked {mac.name} as {what}.")
    return {"ok": True}


@api.delete("/macs/{int:mac_id}")
def remove_mac(request: HttpRequest, mac_id: int) -> dict[str, bool]:
    """A removed Mac needs a new link to return. Many removals therefore require a new sign-in."""
    now = timezone.now()
    with tenancy.of_user(request.user.id) as mine:
        mac = _mac(mine, mac_id, "macs")
        # contact.py acquires these two locks in the same order. A different order could cause a deadlock.
        Mac.objects.select_for_update(no_key=True).get(id=mac.id)
        tenancy.lock_cards(mac.company_id)
        mac = _mac(mine, mac_id, "macs")
        just_removed = Mac.objects.filter(
            company_id=mac.company_id, removed_at__gt=now - cards.TIME_OF_MANY_ORDERS
        ).count()
        if just_removed >= cards.MOST_WITHOUT_SIGN_IN and not has_typed_a_code_now(request):
            raise cards.NeedsFreshSignInError
        mac.removed_at, mac.is_outside_plan = now, False
        mac.save(update_fields=["removed_at", "is_outside_plan"])
        jobs.end_card_without_macs(mac, now)
        # Another Mac can now have the seat.
        jobs.apply_plan(mac.company, now)
        roles.note(mac.company_id, request.user, f"Removed the Mac {mac.name}.")
    return {"ok": True}


# --- Tasks for Claude Code and Codex -----------------------------------------------------


class TaskBody(Schema):
    agent: Task.Agent
    text: Annotated[str, Field(min_length=1, max_length=tasks.MOST_LETTERS)]


@api.post("/macs/{int:mac_id}/tasks")
def order_task(request: HttpRequest, mac_id: int, body: TaskBody) -> dict[str, Any]:
    now = timezone.now()
    with tenancy.of_user(request.user.id) as mine:
        mac = _mac(mine, mac_id, "tasks")
        fresh = has_typed_a_code_now(request)
        task = tasks.order(mac, request.user, body.agent, body.text, now, has_signed_in_now=fresh)
        return tasks.document(task, mine[mac.company_id], now)


def _task(mine: dict[int, str], task_id: str) -> Task:
    task = Task.objects.select_related("mac", "of", "asked_by").filter(id=task_id, mac__removed_at=None).first()
    if task is None:
        raise HttpError(404, "This task does not exist, or it belongs to another company.")
    roles.check(task.company_id, mine[task.company_id], "tasks")
    return task


@api.post("/tasks/{uuid:task_id}/approve")
def approve_task(request: HttpRequest, task_id: str) -> dict[str, Any]:
    now = timezone.now()
    with tenancy.of_user(request.user.id) as mine:
        look = _task(mine, task_id)
        task = tasks.approve(look, request.user, now, has_signed_in_now=has_typed_a_code_now(request))
        return tasks.document(task, mine[task.company_id], now)


@api.post("/tasks/{uuid:task_id}/stop")
def stop_task(request: HttpRequest, task_id: str) -> dict[str, Any]:
    now = timezone.now()
    with tenancy.of_user(request.user.id) as mine:
        task = _task(mine, task_id)
        tasks.stop(task, request.user, now)
        return tasks.document(task, mine[task.company_id], now)


# --- The team ----------------------------------------------------------------------------


@api.get("/team")
def team_page(request: HttpRequest, company_id: int | None = None) -> dict[str, Any]:
    with scope(request, company_id, None) as (company, role):
        return team.page(company, request.user, role)


class Person(Schema):
    company_id: int
    email: Annotated[str, Field(max_length=254)]


class PersonWithRole(Person):
    role: Role


@api.post("/team/invite")
def invite_person(request: HttpRequest, body: PersonWithRole) -> dict[str, bool]:
    with scope(request, body.company_id, "invite") as (company, _):
        fresh = has_typed_a_code_now(request)
        team.invite(company, request.user, _email(body.email), body.role, has_signed_in_now=fresh)
    return {"ok": True}


@api.post("/team/role")
def change_role(request: HttpRequest, body: PersonWithRole) -> dict[str, bool]:
    with scope(request, body.company_id, "invite") as (company, _):
        fresh = has_typed_a_code_now(request)
        team.change_role(company, request.user, _email(body.email), body.role, has_signed_in_now=fresh)
    return {"ok": True}


@api.post("/team/remove")
def remove_person(request: HttpRequest, body: Person) -> dict[str, bool]:
    """All members can leave. team.py checks the role before it removes other people."""
    with scope(request, body.company_id, None) as (company, _):
        team.remove(company, request.user, _email(body.email), has_signed_in_now=has_typed_a_code_now(request))
    return {"ok": True}


class OfCompany(Schema):
    company_id: int


class Deletion(OfCompany):
    name: str


@api.post("/company/delete")
def delete_company(request: HttpRequest, body: Deletion) -> dict[str, bool]:
    fresh = has_typed_a_code_now(request)
    with scope(request, body.company_id, "company") as (company, _):
        team.close(company, request.user, body.name, timezone.now(), has_signed_in_now=fresh)
    return {"ok": True}


@api.delete("/me")
def delete_account(request: HttpRequest) -> dict[str, bool]:
    """Deletes the account. The activity logs of the companies keep the e-mail address for a year."""
    # The person may have answered cards in companies that they have left, so this needs all companies.
    with tenancy.of_companies(tenancy.all_company_ids()):
        team.leave_all(request.user)
        _need_a_code(request)
        User.objects.get(id=request.user.id).delete()
    logout(request)
    return {"ok": True}


# --- Payments ----------------------------------------------------------------------------


@api.get("/shop", auth=None)
def shop(request: HttpRequest, response: HttpResponse) -> dict[str, Any]:
    """The settings of Paddle for the payment page, or None if nobody can buy anything yet."""
    response["Cache-Control"] = "public, max-age=60"
    paddle = {
        "token": settings.PADDLE_TOKEN,
        "environment": "sandbox" if payment.is_sandbox() else "production",
        "personal_price": settings.PADDLE_PRICES["personal"],
    }
    return {"paddle": paddle if settings.IS_BILLING_ON else None}


class Seats(OfCompany):
    seats: Annotated[int, Field(ge=1, le=10_000)]


@api.post("/plan/checkout")
def buy_seats(request: HttpRequest, body: Seats) -> dict[str, str]:
    with scope(request, body.company_id, "company") as (company, _):
        standing = plans.standing_of(company, timezone.now())
        if standing.is_live:
            raise cards.NotPossibleError(
                "Your company already has seats. You can change the number of seats in Settings."
            )
        payment.check_seats(standing, body.seats)
        _need_a_code(request)
    return {"address": payment.begin(company.id, request.user, body.seats)}


@api.post("/plan/change")
def change_seats(request: HttpRequest, body: Seats) -> dict[str, Any]:
    """The response still contains the old number. The change arrives later as an event from Paddle."""
    now = timezone.now()
    with scope(request, body.company_id, "company") as (company, role):
        standing = plans.standing_of(company, now)
        payment.check_seats(standing, body.seats)
        paid = payment.check_change(standing, body.seats)
        _need_a_code(request)
        document = plans.document_for_settings(company, role, now)
    payment.change(paid, request.user, body.seats)
    return document


@api.post("/plan/portal")
def open_portal(request: HttpRequest, body: OfCompany) -> dict[str, str]:
    """Owners need their invoices even after the subscription has ended."""
    with scope(request, body.company_id, "company") as (company, _):
        paid = plans.standing_of(company, timezone.now()).subscription
        if paid is None:
            raise cards.NotPossibleError("Your company has not bought any seats yet.")
        _need_a_code(request)
    return {"address": payment.portal(paid)}


def _need_a_code(request: HttpRequest) -> None:
    if not has_typed_a_code_now(request):
        raise cards.NeedsFreshSignInError


# --- Settings ----------------------------------------------------------------------------

# A second click or a repeated request within this time does not create another company.
TIME_OF_A_REPETITION = timedelta(minutes=1)


@api.post("/companies")
def create_company(
    request: HttpRequest, name: Annotated[str, Field(min_length=1, max_length=100)], time_zone: str = "UTC"
) -> dict[str, int]:
    now = timezone.now()
    with tenancy.of_user(request.user.id):
        # A repeated request waits here and then finds the company of the first one.
        User.objects.select_for_update().get(id=request.user.id)
        mine = Membership.objects.filter(user=request.user).values_list("company_id", flat=True)
        tenancy.enter_companies(mine)
        same = Company.objects.filter(id__in=mine, name=_name(name), created_at__gt=now - TIME_OF_A_REPETITION).first()
        if same:
            return {"id": same.id}
        limits.count_company(request.user)
        with connection.cursor() as cursor:
            cursor.execute("SELECT nextval(pg_get_serial_sequence('fleet_company', 'id'))")
            (company_id,) = cursor.fetchone()
        tenancy.enter_companies([*mine, company_id])
        zone = time_zone if time_zone in available_timezones() else "UTC"
        company = Company.objects.create(
            id=company_id, name=_name(name), time_zone=zone,
            # The first morning summary is sent on the next day.
            last_morning=now.astimezone(ZoneInfo(zone)).date(),
        )  # fmt: skip
        Membership.objects.create(company=company, user=request.user, role=Role.OWNER)
        new_join_code(company)
    return {"id": company_id}


def _name(text: str) -> str:
    name = plain(text)
    if not name:
        raise HttpError(422, "The name of the company must contain a letter or a number.")
    return name


def new_join_code(company: Company) -> JoinCode:
    code = JoinCode(company=company)
    code.digest = digest(code.code)
    code.save()
    return code


def _join_link(company: Company) -> str:
    codes = JoinCode.objects.filter(company=company, withdrawn_at=None)
    code = codes.order_by("-id").first() or new_join_code(company)
    return f"{settings.PUBLIC_URL}/join/{code.code}"


@api.get("/settings")
def settings_page(request: HttpRequest, company_id: int | None = None) -> dict[str, Any]:
    with scope(request, company_id, "rules") as (company, role):
        link = _join_link(company)
        return {
            "company": {"id": company.id, "name": company.name, "level": company.level, "time_zone": company.time_zone},
            "rules": box.rules(company),
            "messages": {"slack": bool(company.slack_webhook), "teams": bool(company.teams_webhook), "ticket_email": company.ticket_email, "asked_ticket_email": company.asked_ticket_email},
            "has_package": profile.has_package(),
            "join": {"link": link, "command": f"sudo deriba connect {link}"},
            "agent_tasks": company.agent_tasks,
            "agent_folder": company.agent_folder,
            "llm": _llm(company) if roles.includes(role, "llm") else None,
            "plan": plans.document_for_settings(company, role, timezone.now()) if roles.includes(role, "company") else None,
        }  # fmt: skip


def _llm(company: Company) -> dict[str, Any]:
    this_month = Cost.objects.filter(company=company, month=timezone.now().date().replace(day=1))
    # The reservations of running questions are not costs yet.
    used = this_month.aggregate(sum=Sum(F("microdollars") - F("reserved_microdollars")))["sum"] or 0
    return {
        # An empty text means that the company does not have a key.
        "service": company.llm_service if company.llm_key else "",
        "monthly_limit_dollars": company.monthly_limit_cents / 100,
        "used_dollars": round(used / 1_000_000, 2),
    }


@api.get("/profile")
def download_profile(request: HttpRequest, company_id: int | None = None) -> HttpResponse:
    """The configuration profile, which contains the code of the company."""
    with scope(request, company_id, "macs") as (company, _):
        content = profile.make(company, _join_link(company))
    return HttpResponse(
        content,
        content_type="application/x-apple-aspen-config",
        headers={"Content-Disposition": 'attachment; filename="Deriba.mobileconfig"'},
    )


class Change(Schema):
    """One change of the settings. The page sends only the changed field. roles.OF_SETTINGS contains the
    permission for each field."""

    company_id: int | None = None
    name: Annotated[str, Field(min_length=1, max_length=100)] | None = None
    level: Level | None = None
    time_zone: str | None = None
    slack_webhook: Annotated[str, Field(max_length=2000)] | None = None
    teams_webhook: Annotated[str, Field(max_length=2000)] | None = None
    ticket_email: Annotated[str, Field(max_length=254)] | None = None
    llm_key: Annotated[str, Field(max_length=300)] | None = None
    monthly_limit_dollars: Annotated[float, Field(ge=0, le=100_000)] | None = None
    agent_tasks: AgentTasks | None = None
    agent_folder: Annotated[str, Field(max_length=200)] | None = None
    withdraw_rule: int | None = None
    # An order for several Macs creates several rules. Undo withdraws all of them.
    withdraw_rules: Annotated[list[int], Field(max_length=10_000)] = []
    replace_code: bool = False


@api.post("/settings")
def change_settings(request: HttpRequest, body: Change) -> dict[str, bool]:
    now = timezone.now()
    with scope(request, body.company_id, None) as (found, role):
        for field in body.model_fields_set - {"company_id"}:
            roles.check(found.id, role, roles.OF_SETTINGS[field])
        company = Company.objects.select_for_update().get(id=found.id)
        if _is_important(company, body, now) and not has_typed_a_code_now(request):
            raise cards.NeedsFreshSignInError
        changes = _change(company, body, request.user, now)
        company.save()
        for sentence in changes:
            roles.note(company.id, request.user, sentence)
    return {"ok": True}


def _change(company: Company, body: Change, user: User, now: datetime) -> list[str]:
    """Applies the change and returns the entries for the activity log. They never contain secrets."""
    said = []
    if body.name is not None and (name := _name(body.name)) != company.name:
        company.name = name
        said.append(f"Changed the name of the company to {name}.")
    if body.time_zone is not None and body.time_zone != company.time_zone:
        if body.time_zone not in available_timezones():
            raise HttpError(422, "Deriba does not know this time zone. Select a time zone from the list.")
        company.time_zone = body.time_zone
        said.append(f"Changed the time zone to {body.time_zone}.")
    if body.level is not None and body.level != company.level:
        company.level = body.level
        said.append(f"Changed the permissions for repairs. {words.LEVELS[body.level]}")
        if company.level != Level.ALONE:
            # These questions offer an automatic repair, which the new level does not allow.
            Card.objects.filter(company=company, kind=Card.Kind.ALONE, ended_at=None).delete()
    if body.slack_webhook is not None:
        if body.slack_webhook and not messages.is_slack(body.slack_webhook):
            raise HttpError(422, "Enter the webhook URL from Slack, which begins with https://hooks.slack.com/.")
        company.slack_webhook = encrypt(body.slack_webhook)
        said.append("Connected Slack." if body.slack_webhook else "Disconnected Slack.")
    if body.teams_webhook is not None:
        if body.teams_webhook and not messages.is_teams(body.teams_webhook):
            raise HttpError(
                422,
                "Deriba does not recognize this URL as a workflow of Microsoft Teams. Copy the complete URL from the workflow.",
            )
        company.teams_webhook = encrypt(body.teams_webhook)
        said.append("Connected Microsoft Teams." if body.teams_webhook else "Disconnected Microsoft Teams.")
    if body.ticket_email is not None:
        said += _ask_for_tickets(company, user, _email(body.ticket_email) if body.ticket_email else "")
    if body.llm_key is not None:
        said += _change_key(company, body.llm_key)
    if body.monthly_limit_dollars is not None:
        company.monthly_limit_cents = round(body.monthly_limit_dollars * 100)
        said.append(f"Changed the monthly limit for Claude or ChatGPT to ${body.monthly_limit_dollars:.2f}.")
    if body.llm_key is not None or body.monthly_limit_dollars is not None:
        # The company receives another notification when it reaches the new limit.
        Cost.objects.filter(company=company).update(limit_told_at=None)
    said += _change_agents(company, body)
    withdrawn = list(_rules_to_withdraw(company, body).select_related("company", "place", "mac"))
    if withdrawn:
        _rules_to_withdraw(company, body).update(withdrawn_at=now)
        rules = words.list_of([f'"{cards.sentence_of(rule)}"' for rule in withdrawn])
        said.append(f"Removed the {'rule' if len(withdrawn) == 1 else 'rules'} {rules}.")
    if body.replace_code:
        JoinCode.objects.filter(company=company, withdrawn_at=None).update(withdrawn_at=now)
        new_join_code(company)
        said.append("Replaced the link that adds Macs to the company.")
    return said


def _change_key(company: Company, text: str) -> list[str]:
    """The beginning of the key shows whether it belongs to Claude or ChatGPT. A company has only one key."""
    key = text.strip()
    if not text:
        had_key, company.llm_key = bool(company.llm_key), ""
        return [f"Deleted the API key for {LLMService(company.llm_service).label}."] if had_key else []
    service = llm.service_of(key)
    if service is None:
        raise HttpError(
            422, "Enter an API key from Anthropic, which begins with sk-ant-, or from OpenAI, which begins with sk-."
        )
    if not key.isascii() or not key.isprintable() or " " in key:
        raise HttpError(422, "The API key contains a space or another invalid character. Copy the complete key again.")
    company.llm_key, company.llm_service = encrypt(key), service
    return [f"Saved an API key for {service.label}."]


def _change_agents(company: Company, body: Change) -> list[str]:
    """Changes the profile only. The Macs receive the change after an administrator uploads the new
    profile."""
    before = company.agent_tasks, company.agent_folder
    if body.agent_tasks is not None:
        company.agent_tasks = body.agent_tasks
    if body.agent_folder is not None:
        folder = body.agent_folder.strip()
        if folder and (not folder.startswith(("~/", "/")) or not folder.isprintable()):
            raise HttpError(422, "The path of the folder must begin with ~/ or /, for example ~/Projects.")
        company.agent_folder = folder
    if (company.agent_tasks, company.agent_folder) == before:
        return []
    return [f"Changed the configuration profile. {words.agent_tasks(company.agent_tasks, company.agent_folder)}"]


LEVELS = [Level.ADVISE, Level.ASK, Level.ALONE]
# People can undo a rule within this time without a new sign-in.
TIME_OF_A_MISTAKE = timedelta(minutes=10)


def _rules_to_withdraw(company: Company, body: Change) -> QuerySet[Rule]:
    return Rule.objects.filter(company=company, id__in=[*body.withdraw_rules, body.withdraw_rule], withdrawn_at=None)


def _is_important(company: Company, body: Change, now: datetime) -> bool:
    """Changes that allow somebody to read messages, spend money or give Deriba more permissions require a
    new sign-in."""
    gives_more = body.level is not None and LEVELS.index(body.level) > LEVELS.index(Level(company.level))
    # Macs with the profile do not ask their users for permission, and a new folder can contain other files.
    allows_tasks = body.agent_tasks not in (None, AgentTasks.NEVER, company.agent_tasks) or bool(body.agent_folder)
    spends_more = (body.monthly_limit_dollars or 0) * 100 > company.monthly_limit_cents
    old_limits = _rules_to_withdraw(company, body).filter(kind=Rule.Kind.NEVER, created_at__lt=now - TIME_OF_A_MISTAKE)
    return bool(
        gives_more
        or allows_tasks
        or spends_more
        or old_limits.exists()
        or body.llm_key is not None
        or body.slack_webhook
        or body.teams_webhook
        or body.ticket_email
    )


def _ask_for_tickets(company: Company, user: User, email: str) -> list[str]:
    """Sends a confirmation request. Deriba sends tickets to the address only after somebody has confirmed
    it."""
    if email == company.ticket_email:
        company.asked_ticket_email = ""
        return []
    if not email:
        company.ticket_email = company.asked_ticket_email = ""
        return ["Removed the e-mail address for tickets."]
    limits.count_mail(user)
    company.asked_ticket_email = email
    jobs.send_ticket_question.defer(company_id=company.id, email=email, asker=user.email)
    return [f"Asked {email} to confirm that Deriba may send tickets to this address."]


def _email(text: str) -> str:
    email = text.strip().lower()
    try:
        validate_email(email)
    except ValidationError:
        raise HttpError(422, "Enter a complete e-mail address, for example name@example.com.") from None
    return email
