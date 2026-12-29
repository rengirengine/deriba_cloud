"""Creates cards from the reports of the Macs and carries out the answers.

A card describes one problem and all Macs that have it. The dashboard, Slack, Teams and e-mails show the same
document, which view() creates. Repairs require an answer or a rule.
"""

from collections import defaultdict
from datetime import UTC, datetime, timedelta, tzinfo
from typing import Any
from zoneinfo import ZoneInfo

from django.db.models import Avg, Case, Count, Q, When
from django.db.models.functions import TruncDate
from django.utils import timezone

from . import roles, words
from .models import Card, CardMac, Command, Company, Level, Mac, Message, Minute, Place, Problem, Repair, Rule, User
from .plain import plain

# Macs that have reported within this time are online.
RECENT = timedelta(minutes=10)
# A Mac reports a problem that still exists again every five minutes. Each report contains an end, which is the
# time of the last contact before the report.
TIME_OF_A_REPORTED_END = timedelta(minutes=7)
# This number of Macs behind one address shares one card, and Deriba asks whether the location is an office.
MACS_OF_AN_OFFICE = 3
# Macs ignore older commands.
COMMAND_TIME = timedelta(minutes=10)
# Finished cards stay visible for this time.
SHOWN_AFTER_END = timedelta(minutes=30)
# After "Not now", Deriba does not repeat the question within this time.
QUIET_AFTER_NO = timedelta(hours=24)
QUIET_AFTER_FAILURE = timedelta(hours=1)
POSTPONED = (Card.State.DECLINED, Card.State.UNDONE)
# The states of a Mac after a repair that did not help or that the Mac did not start.
NOT_REPAIRED = ("not_done", "refused")
# With these reasons, the Mac has not changed anything (company_contact.go in deriba_cli).
REASONS_OF_A_REFUSAL = {"busy", "no_permission", "of_company", "too_many", "forbidden"}
# A sleeping MacBook wakes up briefly from time to time. Its problem counts as the same one within this
# time.
TIME_OF_SLEEP = timedelta(hours=24)
# Repairs on more Macs require a new sign-in, because somebody could have stolen the session.
MOST_WITHOUT_SIGN_IN = 10
TIME_OF_MANY_ORDERS = timedelta(minutes=10)
YES_BEFORE_QUESTION = 3


class NeedsFreshSignInError(Exception):
    """The action requires a new sign-in."""


class NotPossibleError(Exception):
    """The action is not possible. The dashboard displays the text."""


def recent_macs(company_id: int, now: datetime | None = None) -> Any:
    now = now or timezone.now()
    return Mac.objects.filter(company_id=company_id, removed_at=None, last_contact_at__gt=now - RECENT)


def is_office(place: Place | None) -> bool:
    if place is None or place.kind == Place.Kind.HOME:
        return False
    if place.kind == Place.Kind.OFFICE:
        return True
    known = Mac.objects.filter(place=place, removed_at=None, last_contact_at__gt=timezone.now() - timedelta(days=1))
    return known.count() >= MACS_OF_AN_OFFICE


def has_details(mac: Mac, place: Place | None) -> bool:
    """Whether the company sees times and measurements. A place counts as a home until somebody names it, also
    if several Macs are there, because they can share a flat or a hotel."""
    return mac.is_server or (place is not None and place.kind == Place.Kind.OFFICE)


def _possible_office(mac: Mac, now: datetime) -> int | None:
    """The office that this new address may belong to. Without a desktop Mac, this is the last office of
    several MacBooks if no other Mac is there now."""
    if mac.place is None or mac.place.follows_id:
        return mac.place.follows_id if mac.place else None
    if mac.place.kind != Place.Kind.UNKNOWN or mac.last_office_id is None or not is_office(mac.place):
        return None
    is_empty = not recent_macs(mac.company_id, now).filter(place=mac.last_office_id).exists()
    return mac.last_office_id if is_empty else None


def rules_of(mac: Mac, now: datetime) -> dict[str, Any]:
    """The rules for this Mac: permitted and forbidden automatic repairs."""
    scope = Q(place=None, mac=None) | Q(mac=mac)
    if mac.place:
        scope |= Q(place_id=mac.place_id, mac=None)
        if office_id := _possible_office(mac, now):
            # Until the office is certain, apply its restrictions but not its permissions.
            scope |= Q(place_id=office_id, mac=None, kind__in=[Rule.Kind.NEVER, Rule.Kind.PAUSE])
    rules = list(Rule.objects.filter(scope, company_id=mac.company_id, withdrawn_at=None))
    pauses = [rule.until for rule in rules if rule.kind == Rule.Kind.PAUSE and rule.until and rule.until > now]
    return {
        "level": mac.company.level,
        "alone": sorted({rule.repair for rule in rules if rule.kind == Rule.Kind.ALONE}),
        "never": sorted({rule.repair for rule in rules if rule.kind == Rule.Kind.NEVER}),
        "paused_until_unix_seconds": int(max(pauses).timestamp()) if pauses else 0,
    }


def pauses(company_id: int, now: datetime) -> Any:
    return Rule.objects.filter(company_id=company_id, kind=Rule.Kind.PAUSE, withdrawn_at=None, until__gt=now)


def is_paused(card: Card, now: datetime) -> bool:
    """Whether a rule pauses notifications about this location or server."""
    scope = Q(place=None, mac=None) | Q(place=card.place_id, mac=None)
    if "mac" in card.details:
        scope |= Q(mac=card.details["mac"])
    return pauses(card.company_id, now).filter(scope).exists()


# --- From the reports of the Macs to the cards -------------------------------------------


def _own_key(mac: Mac, repair: str) -> str:
    return f"mac:{mac.id}:{repair}"


# One card covers all Macs outside the offices with the same VPN problem.
KEY_OF_THE_VPN = "homes:disconnect_vpn"


def _shares_a_broken_vpn(mac: Mac) -> bool:
    """Whether enough people outside the offices have a VPN problem to combine them in one card."""
    if Card.objects.filter(company_id=mac.company_id, key=KEY_OF_THE_VPN, ended_at=None).exists():
        return True
    # The same check as is_office for all of these Macs in one query.
    since = timezone.now() - timedelta(days=1)
    known = Mac.objects.filter(company_id=mac.company_id, removed_at=None, last_contact_at__gt=since)
    busy = known.values("place").annotate(macs=Count("id")).filter(macs__gte=MACS_OF_AN_OFFICE).values("place")
    outside = (
        recent_macs(mac.company_id)
        .filter(offered_repair="disconnect_vpn", is_outside_plan=False)
        .exclude(place__kind=Place.Kind.OFFICE)
        .exclude(place__kind=Place.Kind.UNKNOWN, place__in=busy)
    )
    return outside.count() >= MACS_OF_AN_OFFICE


def _is_quiet(mac: Mac, key: str, repair: str, now: datetime) -> bool:
    """Whether somebody declined this repair recently, or it has recently failed."""
    keys = [key, _own_key(mac, repair)]
    if repair == "disconnect_vpn" and not key.startswith("place:"):
        keys.append(KEY_OF_THE_VPN)
    recent = Card.objects.filter(company_id=mac.company_id, key__in=keys)
    said_no = Q(state__in=POSTPONED, ended_at__gt=now - QUIET_AFTER_NO)
    # The repair did not fail if the Macs did not respond.
    failed = Q(state=Card.State.NOT_DONE, macs__state__in=NOT_REPAIRED, ended_at__gt=now - QUIET_AFTER_FAILURE)
    # The result on this Mac can differ from the results on the others.
    failed_here = Q(macs__mac=mac, macs__state__in=NOT_REPAIRED, ended_at__gt=now - QUIET_AFTER_FAILURE)
    undone_here = Q(macs__mac=mac, macs__state="undone", ended_at__gt=now - QUIET_AFTER_NO)
    return recent.filter(said_no | failed | failed_here | undone_here).exists()


def open_card(company_id: int, kind: str, key: str, **fields: Any) -> tuple[Card, bool]:
    """Returns the open card with this key and whether it is new."""
    asleep = Card.objects.filter(
        company_id=company_id, key=key, state=Card.State.OPEN, ended_at__gt=timezone.now() - TIME_OF_SLEEP,
        details__is_asleep=True,
    )  # fmt: skip
    if not Card.objects.filter(company_id=company_id, key=key, ended_at=None).exists() and (card := asleep.first()):
        # The Macs were asleep, so this is the same problem. It counts as new if no message was sent.
        card.ended_at = None
        del card.details["is_asleep"]
        card.save(update_fields=["ended_at", "details"])
        return card, not Message.objects.filter(card=card).exists()
    return Card.objects.get_or_create(company_id=company_id, key=key, ended_at=None, defaults={"kind": kind, **fields})


def _allowed_repair(mac: Mac, rules: dict[str, Any]) -> str:
    """The repair that an administrator can order for the current problem, or an empty text."""
    repair = mac.offered_repair if mac.offered_repair in words.REPAIRS else ""
    return "" if repair in rules["never"] or rules["level"] == "advise" else repair


def _card_for(mac: Mac, rules: dict[str, Any]) -> tuple[str, str]:
    """The key and the repair of the card for the current problem."""
    repair = _allowed_repair(mac, rules)
    office = is_office(mac.place)
    if repair == "disconnect_vpn" and not office and _shares_a_broken_vpn(mac):
        return KEY_OF_THE_VPN, repair
    if repair:
        return f"place:{mac.place_id}:{repair}" if office else _own_key(mac, repair), repair
    return f"place:{mac.place_id}:{mac.cause}" if office and mac.cause in words.OF_THE_OFFICE else "", ""


def is_settled(mac: Mac, rules: dict[str, Any]) -> bool:
    """Whether the cards already contain the current problem. This avoids the lock, so that hundreds of
    Macs with the same problem do not wait for each other."""
    key, _ = _card_for(mac, rules)
    entries = CardMac.objects.filter(mac=mac, state="has", card__kind=Card.Kind.PROBLEM, card__ended_at=None)
    return list(entries.values_list("card__key", flat=True)) == ([key] if key else [])


def note_problem(mac: Mac, rules: dict[str, Any], now: datetime) -> Card | None:
    """Adds the Mac to the card of its current problem. Returns the card if it is new."""
    key, repair = _card_for(mac, rules)
    office = is_office(mac.place)
    fellows = [mac]
    if key and not repair:
        same = {"place": mac.place, "cause": mac.cause, "offered_repair": "", "is_outside_plan": False}
        fellows = list(recent_macs(mac.company_id, now).filter(**same))
        if len(fellows) < MACS_OF_AN_OFFICE:
            # A single Mac does not prove that the office has a problem.
            key = ""
    _leave_other_cards(mac, key, now)
    if not key or _is_quiet(mac, key, repair, now) or (repair and rules["paused_until_unix_seconds"]):
        return None
    if repair and CardMac.objects.filter(mac=mac, state="working", card__repair=repair).exists():
        # Somebody has already ordered this repair, perhaps for this Mac alone.
        return None
    card, is_new = open_card(
        mac.company_id, Card.Kind.PROBLEM, key, place=mac.place if office else None, cause=mac.cause, repair=repair
    )
    if card.state == Card.State.OPEN:
        for fellow in fellows if is_new else [mac]:
            CardMac.objects.update_or_create(
                card=card, mac=fellow, defaults={"company_id": mac.company_id, "state": "has"}
            )
    return card if is_new else None


def _leave_other_cards(mac: Mac, key: str, now: datetime) -> None:
    entries = CardMac.objects.filter(mac=mac, state="has", card__kind=Card.Kind.PROBLEM, card__ended_at=None)
    for entry in entries.exclude(card__key=key).select_related("card"):
        entry.state = "gone"
        entry.save(update_fields=["state"])
        end_without_macs(entry.card, now)


def let_sleeping_macs_leave(company_id: int, now: datetime) -> None:
    """Removes sleeping Macs from open cards. A Mac that still has the problem at its next contact receives
    a card again."""
    for card in Card.objects.filter(
        company_id=company_id, kind=Card.Kind.PROBLEM, state=Card.State.OPEN, ended_at=None
    ):
        if card.macs.filter(state="has", mac__last_contact_at__lte=now - RECENT).update(state="gone"):
            end_without_macs(card, now, is_asleep=True)


def end_without_macs(card: Card, now: datetime, *, is_asleep: bool = False) -> None:
    """Closes an open card after its last Mac has left it."""
    is_about_office = card.kind == Card.Kind.PROBLEM and not card.repair
    left = card.macs.filter(state="has")
    if card.state == Card.State.OPEN and left.count() < (MACS_OF_AN_OFFICE if is_about_office else 1):
        left.update(state="gone")
        card.ended_at = now
        if is_asleep:
            card.details["is_asleep"] = True
        card.save(update_fields=["ended_at", "details"])


def move_offices(company_id: int, now: datetime) -> None:
    """Moves an office to the new address that its provider assigned. The office keeps its name, pauses and
    rules.

    A home or a hotel must never become the office. Therefore, a desktop Mac must have changed to the new
    address too quickly for a trip (Place.follows), most Macs of the office must be there now, and none may
    have reported from the old address since then. In all other cases, an administrator decides.
    """
    for place in Place.objects.filter(company_id=company_id, kind=Place.Kind.UNKNOWN).exclude(follows=None):
        left = Mac.objects.filter(place=place.follows_id, removed_at=None)
        if left.filter(last_contact_at__gt=place.created_at).exists():
            Place.objects.filter(id=place.id).update(follows=None)
            continue
        number = recent_macs(company_id, now).filter(place=place).count()
        if number >= MACS_OF_AN_OFFICE and number > left.filter(last_contact_at__gt=now - timedelta(days=1)).count():
            _give_address(place.follows, place)


def _give_address(office: Place, place: Place) -> bool:
    """Transfers the address and the history of a new location to an office. The Macs belong to the office
    from their next contact."""
    Problem.objects.filter(place=place).update(place=office)
    if len(Place.objects.select_for_update(skip_locked=True).filter(id__in=[office.id, place.id])) < 2:
        # A contact is using these rows and may be waiting for the lock of the cards.
        return False
    # The address must be unique, so this location gives it up first.
    Place.objects.filter(id=place.id).update(network=f"moved:{place.id}", follows=None)
    Place.objects.filter(id=office.id).update(network=place.network)
    Rule.objects.filter(place=place).update(place=office)
    old, new = f"place:{place.id}:", f"place:{office.id}:"
    is_open = Card.objects.filter(company_id=office.company_id, ended_at=None)
    for card in Card.objects.filter(place=place, key__startswith=old):
        # Keep the question open, so that nobody receives a second message about it.
        key = card.key.replace(old, new)
        if card.ended_at or not is_open.filter(key=key).exists():
            Card.objects.filter(id=card.id).update(key=key)
    is_open.filter(key=f"name:{place.id}").update(ended_at=timezone.now())
    Card.objects.filter(place=place).update(place=office)
    return True


def ask_for_name(place: Place, now: datetime) -> None:
    """Asks once whether a location with several Macs is an office."""
    key = f"name:{place.id}"
    if (
        place.kind != Place.Kind.UNKNOWN
        or place.follows_id
        or Card.objects.filter(company_id=place.company_id, key=key).exists()
    ):
        return
    if recent_macs(place.company_id, now).filter(place=place, is_server=False).count() < MACS_OF_AN_OFFICE:
        return
    open_card(place.company_id, Card.Kind.NAME_PLACE, key, place=place)


def _state_after(kind: str, state: str, reason: str) -> str:
    """The state of a Mac on its card after a command."""
    if kind == "undo":
        # A repair that ended automatically counts as undone.
        is_undone = state == "undone" and reason != "not_restored"
        return "undone" if is_undone or reason in ("nothing_to_undo", "not_needed") else "kept"
    # The problem ended before the repair, so there is nothing to undo.
    if state == "done" or reason == "not_needed":
        return "done" if state == "done" else "not_needed"
    if state == "refused" or reason in REASONS_OF_A_REFUSAL:
        return "refused"
    return "no_answer" if state == "expired" else "not_done"


def note_result(command: Command, state: str, reason: str, now: datetime) -> None:
    """Stores the result of a command and closes the card after the last one. A late result updates a
    closed card."""
    command.state, command.ended_at = state, now
    command.save(update_fields=["state", "ended_at", "record"])
    card = command.card
    if card is None:
        return
    CardMac.objects.filter(card=card, mac_id=command.mac_id).update(state=_state_after(command.kind, state, reason))
    states = set(card.macs.values_list("state", flat=True))
    if "working" in states:
        return
    if states & {"done", "kept"}:
        # The repair can be undone while it is active on at least one Mac.
        card.state = Card.State.DONE
    elif "undone" in states:
        card.state = Card.State.UNDONE
    else:
        card.state = Card.State.DONE if "not_needed" in states else Card.State.NOT_DONE
    card.ended_at = now
    card.save(update_fields=["state", "ended_at"])
    if card.state == Card.State.DONE and command.kind == "repair":
        _ask_for_habit(card)


def _ask_for_habit(card: Card) -> None:
    """After three approvals of the same repair, offers to make it automatically."""
    where = Q(place=card.place)
    said_yes = Card.objects.filter(
        where, company_id=card.company_id, kind=Card.Kind.PROBLEM, repair=card.repair, state=Card.State.DONE
    )
    key = f"alone:{card.place_id or ''}:{card.repair}"
    has_rule = Rule.objects.filter(
        where | Q(place=None), company_id=card.company_id, kind=Rule.Kind.ALONE, repair=card.repair, withdrawn_at=None
    )
    # A VPN should not be disconnected without somebody there, and other levels ignore this permission.
    is_allowed = card.repair != "disconnect_vpn" and card.company.level == Level.ALONE
    was_asked = Card.objects.filter(company_id=card.company_id, key=key).exists()
    if is_allowed and not was_asked and said_yes.count() >= YES_BEFORE_QUESTION and not has_rule.exists():
        open_card(card.company_id, Card.Kind.ALONE, key, place=card.place, repair=card.repair)


def expire(company_id: int, now: datetime) -> None:
    for command in Command.objects.filter(
        company_id=company_id, state__in=["waiting", "taken"], expires_at__lt=now
    ).select_related("card"):
        note_result(command, "expired", "", now)


# --- The answers -------------------------------------------------------------------------


def _order(
    card: Card, macs: list[Mac], kind: str, user: User, now: datetime, records: dict[int, str] | None = None
) -> None:
    for mac in macs:
        Command.objects.create(
            company_id=card.company_id, mac=mac, card=card, kind=kind, repair=card.repair,
            record=(records or {}).get(mac.id, ""), asked_by=user, expires_at=now + COMMAND_TIME,
        )  # fmt: skip
    CardMac.objects.filter(card=card, mac__in=macs).update(state="working")
    card.state, card.answered_by, card.answered_at, card.ended_at = Card.State.WORKING, user, now, None
    card.save(update_fields=["state", "answered_by", "answered_at", "ended_at"])
    what = "Undid" if kind == "undo" else "Started"
    roles.note(card.company_id, user, f'{what} the repair "{words.label_of(card.repair)}" on {words.titles_of(macs)}.')


def _just_ordered(user: User, macs: list[Mac], now: datetime) -> int:
    """The number of other Macs that this person has repaired recently. The limit prevents repairs of all
    Macs one after the other with a stolen session."""
    orders = Command.objects.filter(asked_by=user, kind="repair", created_at__gt=now - TIME_OF_MANY_ORDERS)
    return orders.exclude(mac__in=macs).values("mac").distinct().count()


def answer(card: Card, user: User, reply: str, *, has_signed_in_now: bool, text: str = "") -> None:
    """Carries out an answer: yes, no or undo. The caller must hold the lock of the cards."""
    now = timezone.now()
    if reply == "undo":
        _undo(card, user, now, has_signed_in_now)
        return
    if reply == "yes" and (macs := macs_after_a_no(card, now)):
        card.macs.exclude(mac__in=macs).update(state="gone")
        for mac in macs:
            CardMac.objects.update_or_create(
                card=card, mac=mac, defaults={"company_id": card.company_id, "state": "has"}
            )
        # People who were informed about "Not now" also receive the new answer.
        Message.objects.filter(card=card, kind="answered").delete()
        _repair(card, macs, user, now, has_signed_in_now)
        return
    if card.state != Card.State.OPEN or card.ended_at is not None or card.answered_at is not None:
        raise NotPossibleError(
            f"{card.answered_by.short_name} has already answered this question."
            if card.answered_by
            else "This question is no longer open. The problem has probably ended, or the affected Macs are offline."
        )
    if card.kind == Card.Kind.SILENT:
        if reply == "yes":
            _make_rule(card, user, Rule.Kind.WAKE, mac_id=card.details["mac"])
        # The server is still offline, so the card stays without its buttons.
        card.answered_by, card.answered_at = user, now
        card.save(update_fields=["answered_by", "answered_at"])
        return
    if reply == "no":
        card.state, card.answered_by, card.answered_at, card.ended_at = Card.State.DECLINED, user, now, now
        card.save(update_fields=["state", "answered_by", "answered_at", "ended_at"])
        if card.kind == Card.Kind.NAME_PLACE and card.place:
            Place.objects.filter(id=card.place_id).update(kind=Place.Kind.HOME, follows=None)
            roles.note(card.company_id, user, "Answered that an unnamed network does not belong to an office.")
        return
    if card.kind == Card.Kind.PROBLEM and card.repair:
        macs = [entry.mac for entry in card.macs.filter(state="has").select_related("mac")]
        if not macs:
            raise NotPossibleError("The repair is no longer necessary, because the problem has ended.")
        _repair(card, macs, user, now, has_signed_in_now)
        return
    if card.kind == Card.Kind.NAME_PLACE and card.place:
        name = plain(text)[:60]
        if not name:
            raise NotPossibleError("Enter a name for the office.")
        office = _empty_offices(card.company_id, now).filter(name__iexact=name).first()
        previous = card.place.follows
        if office is None and previous and previous.name.lower() == name.lower():
            # A second office with the same name would lose the rules of the first one.
            raise NotPossibleError(
                f"Deriba cannot assign this network to {previous.name} yet, because a Mac used the previous internet "
                "connection of the office within the last 10 minutes. Try again in 10 minutes, or enter another name."
            )
        if office is None:
            Place.objects.filter(id=card.place_id).update(name=name, kind=Place.Kind.OFFICE, follows=None)
        elif not _give_address(office, card.place):
            raise NotPossibleError(
                "Deriba could not save the name, because a Mac in this network was sending a report at the same time. "
                "Try again in a minute."
            )
        roles.note(card.company_id, user, f"Gave an office the name {name}.")
    elif card.kind == Card.Kind.ALONE:
        if not has_signed_in_now:
            raise NeedsFreshSignInError
        _make_rule(card, user, Rule.Kind.ALONE, repair=card.repair, place=card.place)
    elif card.kind == Card.Kind.NEW_MACS:
        macs = [entry.mac for entry in card.macs.select_related("mac")]
        verb = "belongs" if len(macs) == 1 else "belong"
        names = words.list_of([mac.name for mac in macs])
        roles.note(card.company_id, user, f"Confirmed that {names} {verb} to the company.")
    card.state, card.answered_by, card.answered_at, card.ended_at = Card.State.DONE, user, now, now
    card.save(update_fields=["state", "answered_by", "answered_at", "ended_at"])


def _make_rule(card: Card, user: User, kind: Rule.Kind, **target: Any) -> None:
    rule = Rule.objects.create(company_id=card.company_id, kind=kind, created_by=user, **target)
    roles.note(card.company_id, user, f'Created the rule "{sentence_of(rule)}".')


def sentence_of(rule: Rule) -> str:
    """The text of a rule, such as "Change the DNS server automatically in Berlin"."""
    place = (rule.place.name or "an unnamed network") if rule.place else ""
    where = rule.mac.name if rule.mac else place
    zone = ZoneInfo(rule.company.time_zone)
    until = f"{rule.until.astimezone(zone):%A, %B %-d, %H:%M}" if rule.until else ""
    return words.rule_sentence(rule.kind, rule.repair, where, until, rule.mac is not None)


def _repair(card: Card, macs: list[Mac], user: User, now: datetime, has_signed_in_now: bool) -> None:
    if len(macs) + _just_ordered(user, macs, now) > MOST_WITHOUT_SIGN_IN and not has_signed_in_now:
        raise NeedsFreshSignInError
    _order(card, macs, "repair", user, now)


def macs_after_a_no(card: Card, now: datetime) -> list[Mac]:
    """The Macs that still have the problem of a declined or undone card. The dashboard offers the
    repair again."""
    if card.state not in POSTPONED or not card.repair or card.ended_at <= now - QUIET_AFTER_NO:
        return []
    same = Card.objects.filter(company_id=card.company_id, key=card.key, created_at__gt=card.created_at)
    never = Rule.objects.filter(company_id=card.company_id, kind=Rule.Kind.NEVER, repair=card.repair, withdrawn_at=None)
    is_forbidden = never.filter(Q(place=None) | Q(place=card.place_id), mac=None).exists()
    if is_forbidden or card.company.level == Level.ADVISE or same.exists():
        return []
    macs = recent_macs(card.company_id, now).filter(offered_repair=card.repair, is_outside_plan=False)
    # The office can have more affected Macs than at the time of the answer.
    macs = macs.filter(place=card.place_id) if card.place_id else macs.filter(cardmac__card=card)
    working = CardMac.objects.filter(company_id=card.company_id, state="working")
    macs = macs.exclude(id__in=never.exclude(mac=None).values("mac")).exclude(id__in=working.values("mac"))
    return list(macs.order_by("name"))


def offered_repair(mac: Mac, now: datetime) -> str | None:
    """The repair button on the page of a Mac. It ignores earlier answers and pauses. None means that the
    Mac is offline, has an open order, or has no permitted repair."""
    repair = _allowed_repair(mac, rules_of(mac, now))
    is_on = mac.last_contact_at > now - RECENT
    if not repair or not is_on or CardMac.objects.filter(mac=mac, state="working").exists():
        return None
    return words.button(repair, [mac])


def _why_not(mac: Mac, now: datetime) -> str:
    """The reason why offered_repair does not return a button."""
    name = words.title_of(mac)
    if mac.last_contact_at <= now - RECENT:
        return (
            f"Deriba cannot start this repair, because it has not received any data from {name} in the last 10 minutes. "
            "Try again when the Mac is online."
        )
    if CardMac.objects.filter(mac=mac, state="working").exists():
        return f"Deriba cannot start this repair on {name} before the current repair is complete."
    if mac.offered_repair in words.REPAIRS:
        return f"Deriba cannot start this repair on {name}, because your company does not allow it."
    # The Mac withdraws its offer without a reason.
    return (
        f"Deriba no longer offers this repair on {name}. The problem has ended or changed, or the user of the Mac has "
        "already answered the question about the repair."
    )


def fix_mac(mac: Mac, user: User, now: datetime, *, has_signed_in_now: bool) -> Card:
    """Orders the repair for one Mac. The caller must hold the lock of the cards."""
    if offered_repair(mac, now) is None:
        raise NotPossibleError(_why_not(mac, now))
    repair = mac.offered_repair
    entry = CardMac.objects.filter(mac=mac, state="has", card__repair=repair, card__ended_at=None).first()
    if entry and entry.card.macs.filter(state="has").count() == 1:
        card = entry.card
    else:
        # The question stays open for the other Macs of the office.
        key = _own_key(mac, repair)
        _leave_other_cards(mac, key, now)
        card, _ = open_card(mac.company_id, Card.Kind.PROBLEM, key, cause=mac.cause, repair=repair)
        CardMac.objects.update_or_create(card=card, mac=mac, defaults={"company_id": mac.company_id, "state": "has"})
    answer(card, user, "yes", has_signed_in_now=has_signed_in_now)
    return card


def _undo(card: Card, user: User, now: datetime, has_signed_in_now: bool) -> None:
    if card.kind != Card.Kind.PROBLEM or card.state != Card.State.DONE:
        raise NotPossibleError("Deriba did not find a repair that it can undo.")
    with_repair = card.macs.filter(state__in=["done", "kept"]).values("mac")
    commands = (
        Command.objects.filter(card=card, kind="repair", state="done", mac__in=with_repair)
        .exclude(record="")
        .select_related("mac")
        # After an undo, somebody can order the repair again, and only the last one counts.
        .order_by("created_at")
    )
    last = {command.mac_id: command for command in commands}
    if not last:
        raise NotPossibleError("Deriba did not find a repair that it can undo.")
    if len(last) > MOST_WITHOUT_SIGN_IN and not has_signed_in_now:
        raise NeedsFreshSignInError
    if Card.objects.filter(company_id=card.company_id, key=card.key, ended_at=None).exclude(id=card.id).exists():
        raise NotPossibleError(
            "The problem has returned since this repair. Answer the new question about the problem before you undo the "
            "repair."
        )
    records = {mac_id: command.record for mac_id, command in last.items()}
    _order(card, [command.mac for command in last.values()], "undo", user, now, records)


# --- What everybody sees -----------------------------------------------------------------


def shown_cards(now: datetime) -> Any:
    """The open and recently closed cards of the companies in this transaction."""
    ended = Q(ended_at__gt=now - SHOWN_AFTER_END, state__in=[Card.State.DONE, Card.State.NOT_DONE, Card.State.UNDONE])
    is_problem = Q(kind=Card.Kind.PROBLEM)
    return Card.objects.filter(Q(ended_at=None) | (ended & is_problem)).select_related(
        "company", "place", "answered_by"
    )


def _order_of(shown: tuple[Card, dict[str, Any]]) -> tuple:
    """Sorts open problems by severity and then by age, followed by the latest results."""
    card, view = shown
    kinds = [
        Card.Kind.OFFLINE,
        Card.Kind.PROBLEM,
        Card.Kind.SILENT,
        Card.Kind.ALONE,
        Card.Kind.NAME_PLACE,
        Card.Kind.NEW_MACS,
    ]
    if view["state"] not in ("open", "working"):
        return (True, -(card.ended_at or card.created_at).timestamp())
    return (False, kinds.index(card.kind), -view["mac_count"], card.created_at)


def views(now: datetime, *, names_company: bool = False) -> list[dict[str, Any]]:
    shown = [(card, view(card, now, names_company=names_company)) for card in shown_cards(now)]
    return [document for _, document in sorted(shown, key=_order_of)]


def view(card: Card, now: datetime, *, names_company: bool = False) -> dict[str, Any]:
    """The document that the dashboard, Slack, Teams and e-mails show."""
    entries = list(card.macs.exclude(state="gone").select_related("mac").order_by("mac__name"))
    macs = [entry.mac for entry in entries]
    document: dict[str, Any] = {
        "id": str(card.id), "company_id": card.company_id, "kind": card.kind, "state": card.state,
        "headline": "", "text": "", "yes": None, "no": None, "undo": None, "risk": None, "ask_whom": None, "asks_name": False, "copy": None, "why": [], "mac_count": len(macs),
        "mac_ids": [mac.id for mac in macs], "answered_by": card.answered_by.short_name if card.answered_by else None,
    }  # fmt: skip
    {
        Card.Kind.PROBLEM: _view_problem, Card.Kind.OFFLINE: _view_offline, Card.Kind.SILENT: _view_silent,
        Card.Kind.NAME_PLACE: _view_name, Card.Kind.ALONE: _view_alone, Card.Kind.NEW_MACS: _view_new,
    }[card.kind](card, entries, document, now)  # fmt: skip
    if card.state != Card.State.OPEN or card.ended_at:
        document["yes"] = document["no"] = None
        if macs := macs_after_a_no(card, now):
            _offer_again(card, macs, document, now)
    if names_company:
        document["headline"] = _with_company(card, document["headline"])
    return document


def _offer_again(card: Card, macs: list[Mac], document: dict[str, Any], now: datetime) -> None:
    later = _clock(card.company, card.ended_at + QUIET_AFTER_NO, now)
    postponed = f"If the problem still exists after {later}, Deriba will ask about this repair again."
    is_no = card.state == Card.State.DECLINED
    document |= {
        "headline": _headline(card, macs, now),
        "text": postponed if is_no else f"{document['text']} {postponed}",
        "yes": words.button(card.repair, macs), "risk": words.REPAIRS[card.repair].risk,
        "why": _reasons(card, macs), "mac_count": len(macs), "mac_ids": [mac.id for mac in macs],
    }  # fmt: skip


def _with_company(card: Card, headline: str) -> str:
    """Adds the name of the company to the headline if the reader belongs to several companies."""
    name = card.place.name if card.place else ""
    return f"{card.company.name}{',' if name and headline.startswith(name) else ':'} {headline}"


def _headline(card: Card, macs: list[Mac], now: datetime, *, is_over: bool = False) -> str:
    others = recent_macs(card.company_id, now).filter(place=card.place, is_outside_plan=False)
    others = others.exclude(id__in=[mac.id for mac in macs])
    number = others.count() if card.place else 0
    return words.headline(card.place, macs, len(macs) + number, card.repair, card.cause, is_over=is_over)


def _view_problem(card: Card, entries: list[CardMac], document: dict[str, Any], now: datetime) -> None:
    macs = [entry.mac for entry in entries]
    if not macs:
        document["headline"] = "The problem has ended."
        return
    document["headline"] = _headline(card, macs, now, is_over=card.state == Card.State.DONE)
    by_state: dict[str, list[Mac]] = defaultdict(list)
    for entry in entries:
        by_state[entry.state].append(entry.mac)
    with_repair = by_state["done"] + by_state["kept"]
    if card.state == Card.State.OPEN:
        document["text"] = words.REPAIRS[card.repair].risk if card.repair else words.cause_words(card.cause).advice
        if card.repair:
            document["yes"], document["no"] = words.button(card.repair, macs), "Not now"
    elif card.state in POSTPONED:
        is_no = card.state == Card.State.DECLINED
        document["text"] = "Deriba will not make this repair." if is_no else "Deriba restored the previous settings."
        where = f" in {card.place.name}" if card.place and card.place.name else ""
        document["tip"] = (
            f"To stop all questions, automatic repairs and notifications{where} until Monday, enter this instruction on "
            f"the Overview page: pause{where} until Monday"
        )
    elif card.state == Card.State.DONE and (by_state["kept"] or by_state["undone"]):
        document["text"] = words.partly_undone(len(by_state["undone"]), with_repair)
    elif card.state == Card.State.WORKING and _is_undoing(card):
        document["text"] = "Deriba is restoring the previous settings."
    else:
        document["text"] = words.result(
            with_repair + by_state["undone"] + by_state["not_needed"],
            by_state["not_done"],
            len(by_state["working"]),
            by_state["no_answer"],
            by_state["refused"],
        )
    # The advice of Claude or ChatGPT, which is based on the measurements of this problem.
    advice = card.details.get("advice")
    if card.state == Card.State.OPEN:
        document["text"] = advice or document["text"]
    elif advice or (card.state == Card.State.NOT_DONE and (by_state["not_done"] or by_state["refused"])):
        document["text"] += f" {advice or words.cause_words(card.cause).advice}"
    if card.state == Card.State.DONE and with_repair and card.repair != "clear_name_cache":
        document["undo"] = "Undo"
    document["why"] = _reasons(card, macs)


def _is_undoing(card: Card) -> bool:
    latest = Command.objects.filter(card=card).order_by("-created_at").first()
    return latest is not None and latest.kind == "undo"


def _reasons(card: Card, macs: list[Mac]) -> list[str]:
    technical = {
        "change_name_server": "The DNS server of the network is not responding, but the DNS server of Cloudflare (1.1.1.1) or Quad9 (9.9.9.9) responds.",
        "turn_off_proxy": "The proxy server does not accept connections, while servers on the internet respond without the proxy.",
        "turn_off_ipv6": "Servers on the internet respond over IPv4 but not over IPv6.",
        "clear_name_cache": "The DNS server responds, but macOS cannot translate the names of websites into IP addresses.",
        "disconnect_vpn": "Servers on the internet respond without the VPN, but not through it.",
        "provider": "The router responds to pings normally, while pings to servers on the internet are delayed or lost.",
        "router": "The router is not responding to pings.",
        "name_server": "Servers on the internet respond, but the DNS server of the network is not responding.",
    }  # fmt: skip
    reason = technical.get(card.repair) or technical.get(card.cause)
    *names, last = [mac.name for mac in macs]
    affected = f"The affected Macs are {', '.join(names)} and {last}." if names else f"The affected Mac is {last}."
    return ([reason] if reason else []) + [affected]


def _view_offline(card: Card, entries: list[CardMac], document: dict[str, Any], now: datetime) -> None:
    number = card.details["macs"]
    end = card.ended_at or now
    minutes = max(1, round((end - datetime.fromisoformat(card.details["since"])).total_seconds() / 60))
    where = words.name_of(card.place)
    last = _clock(card.company, datetime.fromisoformat(card.details["since"]), now)
    document["mac_count"], document["mac_ids"] = number, card.details.get("mac_ids", [])
    if card.ended_at is None:
        document["headline"] = f"{where} is offline, which affects {words.count_of(number)}."
        document["text"] = (
            f"Deriba has not received any data from the affected Macs since {last}, probably because the router or the "
            f"internet provider has failed. {words.UNKNOWN_CAUSE.advice}"
        )
    else:
        document["headline"] = f"{where} is online again after an outage of {_duration(minutes)}."
    day, _, time = last.rpartition(", ")
    at = f"on {day} at {time}" if day else f"at {time}"
    document["why"] = [
        f"Deriba lost contact with {words.count_of(number)} within two minutes and received the last data {at}."
    ]
    document["copy"] = {"label": "Copy report for the provider", "text": report_for_provider(card, now)}


def _duration(minutes: int) -> str:
    """35 minutes, 1 hour, or 26 hours and 5 minutes."""
    hours, minutes = divmod(minutes, 60)
    parts = [(hours, "hour"), (minutes, "minute")]
    return " and ".join(f"{number} {unit}{'' if number == 1 else 's'}" for number, unit in parts if number)


def report_for_provider(card: Card, now: datetime) -> str:
    """The report about an office with a failed or bad connection. It does not contain names or
    addresses of Macs."""
    if card.kind == Card.Kind.OFFLINE:
        since, was, has_been = datetime.fromisoformat(card.details["since"]), "was offline", "has been offline"
        measured = f"{card.details['macs']} computers lost their internet connection within the same two minutes."
    else:
        since, bad = _start_of(card), "a slow or interrupted internet connection"
        was, has_been = f"had {bad}", f"has had {bad}"
        measured = _measured_behind_the_router(card, since, now)
    zone = ZoneInfo(card.company.time_zone)
    office = f"Our office{f' {card.place.name}' if card.place and card.place.name else ''}"
    start = f"{since.astimezone(zone):%Y-%m-%d %H:%M}"
    if card.ended_at:
        time = f"{was} from {start} until {card.ended_at.astimezone(zone):%Y-%m-%d %H:%M}"
        request = "We ask you to determine the cause and to inform us about it."
    else:
        time = f"{has_been} since {start}"
        request = "We ask you to check the line and to inform us about the cause and the expected time of the repair."
    return f"{office} {time} (time zone {card.company.time_zone}). {measured} {request}"


def _start_of(card: Card) -> datetime:
    """The first Mac measured the problem before there were enough of them for a card."""
    same = Problem.objects.filter(mac__cardmac__card=card, cause=card.cause, started_at__lt=card.created_at)
    lasting = same.filter(Q(ended_at=None) | Q(ended_at__gte=card.created_at))
    return min([card.created_at, *lasting.values_list("started_at", flat=True)])


def _measured_behind_the_router(card: Card, since: datetime, now: datetime) -> str:
    macs = list(card.macs.values_list("mac_id", flat=True))
    text = f"{len(macs)} computers could reach our router, but their pings to servers on the internet were delayed or lost."
    minutes = Minute.objects.filter(
        company_id=card.company_id, mac_id__in=macs, at__range=(since, card.ended_at or now)
    ).exclude(target="Router")
    lost = minutes.aggregate(lost=Avg("lost_percent"))["lost"]
    return f"{text} On average, {lost:.0f}% of these pings were lost." if lost else text


def _clock(company: Company, moment: datetime, now: datetime) -> str:
    """The start of a problem, such as 09:12 or December 26, 09:12. A duration would change constantly."""
    zone = ZoneInfo(company.time_zone)
    here = moment.astimezone(zone)
    return f"{here:%H:%M}" if here.date() == now.astimezone(zone).date() else f"{here:%B %-d, %H:%M}"


def _view_silent(card: Card, entries: list[CardMac], document: dict[str, Any], now: datetime) -> None:
    mac = Mac.objects.get(id=card.details["mac"])
    document["mac_count"], document["mac_ids"] = 1, [mac.id]
    if card.ended_at is None:
        document["headline"] = f"{mac.name} has not responded since {_clock(card.company, mac.last_contact_at, now)}."
        document["text"] = (
            "Somebody shut down or restarted the server, or stopped Deriba on it."
            if mac.last_sign == "stop"
            else "The server has probably lost power or its network connection, since Deriba did not receive a notice of a "
            "shutdown or restart. Check the power supply and the network cable."
        )
    elif mac.is_server and mac.removed_at is None and not mac.is_outside_plan:
        document["headline"] = f"{mac.name} is online again."
    else:
        document["headline"] = f"Deriba no longer monitors {mac.name}."
    if card.details.get("at_night") and card.answered_at is None and card.ended_at is None:
        # The hours are those of jobs.NIGHT.
        document["text"] += (
            " Between 22:00 and 07:00, Deriba sends notifications about this server only if you allow them."
        )
        document["yes"], document["no"] = "Send notifications at night", "Wait until morning"


def _empty_offices(company_id: int, now: datetime) -> Any:
    """The offices without a recent report."""
    return Place.objects.filter(company_id=company_id, kind=Place.Kind.OFFICE).exclude(
        id__in=recent_macs(company_id, now).exclude(place=None).values("place")
    )


def _view_name(card: Card, entries: list[CardMac], document: dict[str, Any], now: datetime) -> None:
    number = recent_macs(card.company_id, now).filter(place=card.place).count()
    macs = words.count_of(max(number, MACS_OF_AN_OFFICE))
    document["headline"] = f"{macs} use the same network. Does this network belong to an office?"
    document["text"] = (
        "Deriba uses the name of an office in all messages about its network. After you have saved the name, your company "
        "can also see the times of the problems and repairs in this office, the packet loss and the round-trip time per "
        "minute."
    )
    if _empty_offices(card.company_id, now).exists():
        document["text"] += (
            " If an existing office has a new internet connection, enter its previous name to keep its rules."
        )
    document["yes"], document["no"], document["asks_name"] = "Save name", "Not an office", True


def _view_alone(card: Card, entries: list[CardMac], document: dict[str, Any], now: datetime) -> None:
    where = f"in {card.place.name or 'an unnamed network'}" if card.place else "on all Macs"
    document["headline"] = f"May Deriba {words.order_of(card.repair)} {where} automatically in the future?"
    document["text"] = (
        "Your company has approved this repair at least three times. If you agree, Deriba will add a rule and make the "
        "repair without asking until somebody removes the rule in Settings."
    )
    document["yes"], document["no"] = "Repair automatically", "Keep asking"


def _view_new(card: Card, entries: list[CardMac], document: dict[str, Any], now: datetime) -> None:
    names = [entry.mac.name for entry in entries]
    is_one = len(names) == 1
    document["headline"] = (
        f"The {'Mac' if is_one else 'Macs'} {words.list_of(names)} {'has' if is_one else 'have'} joined your company."
    )
    document["text"] = (
        f"If {'this Mac' if is_one else 'one of these Macs'} does not belong to your company, open its page and remove it."
    )
    document["yes"], document["no"] = f"Confirm {'this Mac' if is_one else 'these Macs'}", None


def day_of_repair(zone: tzinfo) -> Case:
    """The day of a repair as a database expression. Private repairs are stored at noon in UTC."""
    return Case(When(is_private=True, then=TruncDate("at", tzinfo=UTC)), default=TruncDate("at", tzinfo=zone))


def time_of(repair: Repair) -> str | None:
    """Returns None for repairs at home, because only their day is known."""
    return None if repair.is_private else repair.at.isoformat()


def later(now: datetime, *, names_company: bool = False) -> list[dict[str, Any]]:
    """The declined and undone cards whose problem still exists, without the results that views shows."""
    postponed = (
        Card.objects.filter(kind=Card.Kind.PROBLEM, state__in=POSTPONED, ended_at__gt=now - QUIET_AFTER_NO)
        .exclude(repair="")
        .exclude(id__in=shown_cards(now).values("id"))
        .select_related("company", "place", "answered_by")
    )
    documents = [view(card, now, names_company=names_company) for card in postponed.order_by("-ended_at")]
    # The person has already read the tip after declining.
    return [document | {"tip": None} for document in documents if document["yes"]]


def repaired(company: Company, now: datetime, *, names_company: bool = False) -> list[dict[str, Any]]:
    """The automatic repairs of today, latest first."""
    zone = ZoneInfo(company.time_zone)
    today = now.astimezone(zone).date()
    repairs = Repair.objects.annotate(day=day_of_repair(zone)).filter(
        company=company, day=today, state="done", origin="alone", mac__removed_at=None, mac__is_outside_plan=False
    )
    return [
        {
            "company_id": company.id,
            "at": time_of(repair),
            "day": today.isoformat(),
            "text": (f"{company.name}: " if names_company else "")
            + words.repaired_line(repair.mac, repair.repair, repair.seconds),
        }
        for repair in repairs.select_related("mac").order_by("-at")[:50]
    ]


def present_problems(company_id: int, now: datetime) -> dict[int, tuple[str, str]]:
    """The offered repair and the cause of each affected Mac."""
    macs = recent_macs(company_id, now).filter(is_outside_plan=False).exclude(cause="")
    return {mac.id: (mac.offered_repair, mac.cause) for mac in macs.order_by("id")}
