"""Answers the questions, complaints and orders that people enter in the dashboard.

This file handles fixed phrases without an LLM. thinking.py sends all other texts to Claude or ChatGPT.

People also paste complaints, and some of them begin like an order ("Don't know why my Wi-Fi is
slow"). Therefore, Deriba carries out an order only if it recognizes all of its words.
"""

import re
from collections import Counter, defaultdict
from collections.abc import Container, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from django.db.models import Min, Q
from django.utils import timezone

from . import cards, roles, words
from .jobs import KEPT_DAYS_OF_MINUTES, local_time
from .models import Card, Company, Mac, Minute, Place, Problem, Repair, Rule, User

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MOST_CHOICES = 8
# Calls fail at these values. All targets must reach them, because a single one can be faulty itself.
BAD_LOST_PERCENT, BAD_MILLISECONDS = 5, 300
# A Mac reports every minute.
SILENCE_OF_A_MAC = timedelta(minutes=2)


@dataclass
class Answer:
    text: str
    # A reply for the person who complained, or a report for the provider.
    copy: str = ""
    # Buttons that repeat the question for one Mac.
    choices: list[dict[str, Any]] = field(default_factory=list)
    card: dict[str, Any] | None = None
    # The rules that this order created. The dashboard displays an Undo button for them.
    rule_ids: list[int] = field(default_factory=list)

    def document(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "copy": self.copy,
            "choices": self.choices,
            "card": self.card,
            "rule_ids": self.rule_ids,
        }


def answer(company: Company, user: User, role: str, text: str, mac_id: int | None = None) -> Answer | None:
    """Returns None if the text does not contain a known phrase."""
    now = timezone.now()
    wanted = simple(text).strip(" .!?")
    if mac_id is not None:
        mac = Mac.objects.filter(id=mac_id, company=company, removed_at=None).select_related("place").first()
        return about(company, mac, moment_of(company, wanted, now), now) if mac else None
    order = wanted.removeprefix("please ").removesuffix("please").strip(" ,")
    if order == "undo":
        return _undo(company, now)
    if re.fullmatch(r"(what did i allow|what is allowed|rules)", order):
        return _allowed(company)
    if match := re.fullmatch(r"report\b(.*)", order):
        return _report(company, match[1], now)
    try:
        return _change_rules(company, user, role, order, now)
    except roles.RefusedError as refusal:
        return Answer(str(refusal))


def for_person(answer: Answer, role: str) -> dict[str, Any]:
    """The document of an answer without the buttons that this person cannot use. The language
    model can also suggest an order that makes a rule."""
    if answer.card:
        answer.card = roles.for_person(answer.card, role)
    if not roles.includes(role, "rules"):
        answer.choices = [choice for choice in answer.choices if choice["mac_id"] or not _is_rule(choice["text"])]
    return answer.document()


# --- Names and times ---------------------------------------------------------------------


def simple(text: str) -> str:
    """Small letters, single spaces, and one kind of apostrophe and dash."""
    signs = {"\u2018": "'", "\u2019": "'"} | dict.fromkeys("\u2010\u2011\u2013\u2014", "-")
    return " ".join(text.lower().translate(str.maketrans(signs)).split())


# These words can stand next to the names in an order, and they do not change its meaning.
SMALL_WORDS = {
    "in", "on", "at", "for", "from", "of", "the", "our", "and", "all", "any", "every", "everything", "everywhere", "now", "please",
    "alone", "deriba", "repairs", "repairing", "mac", "macs", "macbook", "macbooks", "computer", "computers",
}  # fmt: skip
WORDS_OF_TIME = {
    *WEEKDAYS, "until", "till", "today", "tonight", "tomorrow", "morning", "noon", "evening", "night", "minute", "minutes", "hour", "hours",
    "day", "days", "week", "weeks", "weekend", "a", "an", "half", "while", "next", "this", "forever",
}  # fmt: skip
# A Mac called "monday" must not get the pause of the whole company.
WORDS_OF_ORDERS = {
    *SMALL_WORDS, *WORDS_OF_TIME, "pause", "stop", "never", "again", "yesterday", "since", "around", "about", "am", "pm",
}  # fmt: skip


DASH = r"(?:-|\.{2,}|\u2026)"


@dataclass
class Named:
    """The offices and the Macs in a text, and all words that the orders do not know."""

    places: list[Place]
    macs: list[Mac]
    rest: list[str]


def names_in(company: Company, wanted: str) -> Named:
    """The longest name wins, as in Berlin and Berlin Mitte, or mini-1 and berlin-mini-1."""
    macs = list(Mac.objects.filter(company=company, removed_at=None).select_related("place"))
    known: dict[str, list[Place | Mac]] = defaultdict(list)
    offices = {_joined(simple(place.name)): place for place in Place.objects.filter(company=company).exclude(name="")}
    for mac in macs:
        person = simple(mac.person)
        for name in {simple(mac.name), person, person.split(" ")[0]}:
            if len(name) > 1 and not _is_an_order(_joined(name), offices):
                known[_joined(name)].append(mac)
    known |= {name: [place] for name, place in offices.items()}
    left = _joined(wanted)
    known |= _ranges(macs, left, known)
    found: dict[int, list[Place | Mac]] = {}
    for name in sorted(known, key=len, reverse=True):
        if name not in left:
            continue
        for match in re.finditer(rf"(?<!\w){re.escape(name)}(?:'s|s|')?(?!\w)", left):
            found[match.start()] = known[name]
            # The shorter names must not match here again.
            left = left[: match.start()] + "\0" * len(match[0]) + left[match.end() :]
    named_macs = [mac for start in sorted(found) for mac in found[start] if isinstance(mac, Mac)]
    places = [
        place
        for start in sorted(found)
        for place in found[start]
        # In "mini-1 in Berlin", the office is not a second target. It describes the location of the Mac.
        if isinstance(place, Place) and not (named_macs and re.search(r"\0-(?:in|at)-(?:the-)?$", left[:start]))
    ]
    unknown = "".join("\0" if sign == "\0" else original for sign, original in zip(left, wanted, strict=True))
    # A dash between two names means the Macs between them, so it is a word too.
    tokens = re.findall(r"\w[\w'.:/-]*", re.sub(rf"(?<=\0) ?{DASH} ?(?=\0)", " to ", unknown))
    small = SMALL_WORDS | {"office", "offices"} if found else SMALL_WORDS
    return Named(
        places=list(dict.fromkeys(places)),
        macs=list(dict.fromkeys(named_macs)),
        rest=[word for token in tokens if (word := token.rstrip("'.:/-")) not in small],
    )


def _is_an_order(name: str, offices: Iterable[str]) -> bool:
    """A Mac called "Berlin Office" or "all Macs" must not get the pause of the others."""
    for office in sorted(offices, key=len, reverse=True):
        name = re.sub(rf"(?<!\w){re.escape(office)}(?!\w)", "-", name)
    return all(word in WORDS_OF_ORDERS or word in ("office", "offices", "") for word in name.split("-"))


def _joined(text: str) -> str:
    """People also write "mini 1" for mini-1."""
    return re.sub(r"[ _]", "-", text)


def _ranges(macs: list[Mac], wanted: str, known: Container[str]) -> dict[str, list[Place | Mac]]:
    """The Macs from mini-1 to mini-8. Their names differ only in the number."""
    rows: dict[tuple[str, str], dict[int, list[Mac]]] = defaultdict(lambda: defaultdict(list))
    for mac in macs:
        if match := re.fullmatch(r"(.*\D)(\d{1,9})(\D*)", _joined(simple(mac.name))):
            rows[match[1], match[3]][int(match[2])].append(mac)
    ranges: dict[str, list[Place | Mac]] = {}
    for (start, end), numbers in rows.items():
        first, last = re.escape(start), f"(?:{re.escape(end)})?"
        pattern = rf"(?<!\w){first}(\d{{1,9}}){last}-?(?:to|through|thru|{DASH})-?(?:{first})?(\d{{1,9}}){last}(?![\w:]|-?[ap]m\b)"
        for match in re.finditer(pattern, wanted) if start in wanted else ():
            low, high = sorted((int(match[1]), int(match[2])))
            if match[0] not in known:
                ranges[match[0]] = [
                    mac for number in sorted(numbers) if low <= number <= high for mac in numbers[number]
                ]
    return {name: between for name, between in ranges.items() if between}


def unnamed_offices(macs: Iterable[Mac]) -> set[int]:
    """The places of these Macs that are offices, but nobody has given them a name yet. After a weekend
    without reports, they are still offices."""
    macs = [mac for mac in macs if mac.place and not mac.place.name and mac.place.kind != Place.Kind.HOME]
    counts = Counter(mac.place_id for mac in macs)
    return {
        mac.place_id
        for mac in macs
        if counts[mac.place_id] >= cards.MACS_OF_AN_OFFICE or mac.place.kind == Place.Kind.OFFICE
    }


def offline_places() -> dict[int, Card]:
    """The cards of the places without internet, for the companies of this transaction."""
    return {
        card.place_id: card
        for card in Card.objects.filter(kind=Card.Kind.OFFLINE, ended_at=None)
        .exclude(place=None)
        .select_related("company", "place", "answered_by")
    }


def is_offline(mac: Mac, card: Card) -> bool:
    """Whether the Mac was on when its office went offline, and has not reported since then."""
    since = datetime.fromisoformat(card.details["since"])
    return since - cards.RECENT < mac.last_contact_at <= since


NUMBERS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
LONGEST_PAUSE = timedelta(days=60)
_MONTHS = "jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec"
# "Until 5 January" does not mean five o'clock.
_NO_DATE = rf"(?![\w:/]|\.\d| ?(?:{_MONTHS}))"
END_OF_A_PAUSE = re.compile(
    rf"\bfor (?P<number>\d{{1,4}}|{'|'.join(NUMBERS)}) (?P<unit>minute|hour|day|week)s?\b"
    rf"|\b(?:until|till)(?: (?:next )?(?P<day>tomorrow|{'|'.join(WEEKDAYS)})\b(?: morning\b)?)?"
    rf"(?:,? (?:at )?(?P<hour>\d{{1,2}})(?::(?P<minute>[0-5]\d))? ?(?P<half>am|pm)?(?: o'clock)?{_NO_DATE})?"
)


def end_of_pause(company: Company, wanted: str, now: datetime) -> datetime | None:
    """Until Monday, until 18:00, until Friday at 18:00, for 2 hours, until tomorrow."""
    here = local_time(company, now)
    match = END_OF_A_PAUSE.search(wanted)
    if match is None:
        return None
    if match["number"]:
        number = NUMBERS.get(match["number"]) or int(match["number"])
        return now + min(timedelta(**{f"{match['unit']}s": number}), LONGEST_PAUSE) if number else None
    if not match["day"] and not match["hour"]:
        return None
    # A day without an hour ends at the start of the work.
    hour = int(match["hour"] or 7)
    if hour > 24:
        return None
    if match["half"]:
        hour = hour % 12 + (12 if match["half"] == "pm" else 0)
    end = here.replace(hour=hour % 24, minute=int(match["minute"] or 0), second=0, microsecond=0)
    if hour == 24 and match["day"]:
        end += timedelta(days=1)
    # "Until 5" is five in the afternoon, but 05:00 is a time in the morning.
    is_vague = 0 < hour < 7 and not match["half"] and match["hour"][0] != "0"
    if is_vague and (match["day"] or end <= here < end + timedelta(hours=12)):
        end += timedelta(hours=12)
    if match["day"] == "tomorrow":
        return end + timedelta(days=1)
    if match["day"]:
        end += timedelta(days=(WEEKDAYS.index(match["day"]) - here.weekday()) % 7)
        is_past = end <= here or (end.date() == here.date() and not match["hour"])
        return end + timedelta(days=7) if is_past else end
    return end if end > here else end + timedelta(days=1)


# "About 2 hours ago", "about 2 or 3 hours ago" and "about 5 Macs" do not contain a time of day.
_NO_NUMBER = (
    r"(?!(?:[.,]\d+|\s*(?:-|to|or)\s*\d+| and a half)?\s*(?:%|(?:secs?|seconds?|mins?|minutes?|hrs?|hours?|days?|weeks?|months?|times|percent|macs?|macbooks?|computers"
    r"|people|users|colleagues|of)\b))"
)
# The minutes, and am or pm. An address such as 10.0.0.1 is not a time.
_REST_OF_A_TIME = r"(?![.:]?\d)\s*(?:([ap])\.?m\b\.?)?(?!\w)"
CLOCK_TIME = re.compile(rf"\b(?:at|around|about|since) (\d{{1,2}}){_NO_NUMBER}(?:[:.]([0-5]\d))?{_REST_OF_A_TIME}")
BARE_TIME = re.compile(rf"(?<![\w.:])(\d{{1,2}}):([0-5]\d){_REST_OF_A_TIME}")
_PART = "(morning|afternoon|evening|tonight|night)"
PART_BEFORE = re.compile(rf"\b{_PART},? $")
PART_AFTER = re.compile(rf" (?:(?:in the|this|last|at|yesterday|(?:on )?(?:{'|'.join(WEEKDAYS)})) )?{_PART}\b")
DAYS_AGO = re.compile(rf"\b(\d{{1,2}}|{'|'.join(NUMBERS)}) (day|week)s? ago\b")
_MONTH = rf"(?:{_MONTHS})(?:uary|ruary|ch|il|e|y|ust|t|tember|ober|ember)?\b"
# "The call at 3 may have failed" does not contain a date.
A_DATE = re.compile(
    rf"(?<!at )\b\d{{1,2}}(?:st|nd|rd|th|\.)? (?:of )?{_MONTH}|\b{_MONTH}\.? \d{{1,2}}(?:st|nd|rd|th)?\b(?!:)"
)


def moment_of(company: Company, wanted: str, now: datetime) -> datetime | None:
    """The time of a complaint: at 3, at 15:10, yesterday at 3 pm, on Monday at 9, this morning at 6.30."""
    match = CLOCK_TIME.search(wanted) or BARE_TIME.search(wanted)
    if match is None or int(match[1]) > 23 or A_DATE.search(wanted):
        return None
    here = local_time(company, now)
    hour, minute = _hour_of(match), int(match[2] or 0)
    weekday = next((index for index, name in enumerate(WEEKDAYS) if re.search(rf"\b{name}\b", wanted)), None)
    if ago := DAYS_AGO.search(wanted):
        days = (NUMBERS.get(ago[1]) or int(ago[1])) * (7 if ago[2] == "week" else 1)
    elif "yesterday" in wanted:
        days = 2 if "day before yesterday" in wanted else 1
    elif weekday is not None:
        days = (here.weekday() - weekday) % 7
    else:
        # "Last night at 11" is yesterday, but "last night at 2" is today.
        days = 1 if "last night" in wanted and hour >= 12 else 0
    day = here - timedelta(days=days)
    moment = day.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return moment if moment <= here else moment - timedelta(days=1 if weekday is None else 7)


def _hour_of(match: re.Match[str]) -> int:
    """The hour from 0 to 23. The words around the time can state the part of the day."""
    hour = int(match[1])
    if match[3]:
        return hour % 12 + (12 if match[3] == "p" else 0)
    part = PART_BEFORE.search(match.string[: match.start()]) or PART_AFTER.match(match.string[match.end() :])
    if part is None:
        # Nobody complains about a call at 3 in the night, but 06:30 is a time in the morning.
        return hour + 12 if 0 < hour < 7 and match[1][0] != "0" else hour
    if part[1] == "morning" or hour > 12:
        return hour
    if part[1] == "night":
        # Midnight and the hours after it.
        return hour % 12 + (12 if 6 <= hour < 12 else 0)
    return hour % 12 + 12


def day_words(company: Company, moment: datetime, now: datetime) -> str:
    here, days = local_time(company, moment), _days_since(company, moment, now)
    # A week ago, the day of the week was the same as today.
    day = "" if days == 0 else "yesterday " if days == 1 else f"{here:%A} " if days < 7 else f"on {here:%B %-d} "
    return f"{day}at {here:%H:%M}"


def _days_since(company: Company, moment: datetime, now: datetime) -> int:
    return (local_time(company, now).date() - local_time(company, moment).date()).days


# --- Orders ------------------------------------------------------------------------------

PAUSE = re.compile(r"(?:pause|stop (?:repairing|repairs))\b(.*)")
CONTINUE = re.compile(r"(?:continue|resume)\b(.*)")
NEVER = re.compile(r"(?:never|do not|don't) (.+)")


def _is_rule(order: str) -> bool:
    return any(verb.fullmatch(simple(order)) for verb in (PAUSE, CONTINUE, NEVER))


def _change_rules(company: Company, user: User, role: str, order: str, now: datetime) -> Answer | None:
    """Each order asks for the role only after Deriba has understood it, because a complaint can
    begin with the same words."""
    if match := PAUSE.fullmatch(order):
        return _pause(company, user, role, match[1], now)
    if match := CONTINUE.fullmatch(order):
        return _continue(company, user, role, match[1], now)
    if match := NEVER.fullmatch(order):
        return _never(company, user, role, match[1])
    return None


def _undo(company: Company, now: datetime) -> Answer:
    """Returns the last card that can be undone. A Mac undoes only repairs that the company started, so the
    answer also mentions a later automatic repair."""
    done = Card.objects.filter(company=company, kind=Card.Kind.PROBLEM, state=Card.State.DONE, repair__gt="")
    found = ((card, cards.view(card, now)) for card in done.order_by("-ended_at")[:20])
    last, view = next(((card, view) for card, view in found if view["undo"]), (None, None))
    alone = Repair.objects.filter(
        company=company,
        origin="alone",
        state="done",
        at__gt=now - timedelta(days=7),
        repair__in=words.REPAIRS,
        has_ended=False,
        mac__removed_at=None,
        mac__is_outside_plan=False,
    ).exclude(repair="clear_name_cache")
    latest = alone.select_related("mac__place").order_by("-at").first()
    if latest is None or (last and last.ended_at and latest.at < last.ended_at):
        if view is None:
            return Answer("Deriba did not find a repair that it can undo.")
        return Answer("To undo the last repair that a member of your company started, click Undo below.", card=view)
    place = latest.mac.place
    number = alone.filter(repair=latest.repair, mac__place=place).values("mac").distinct().count()
    where = f" in {place.name}" if place and place.name else ""
    who = words.title_of(latest.mac) if number == 1 else f"{words.count_of(number)}{where}"
    text = (
        f"In the last repair, Deriba automatically {words.done_of(latest.repair)} on {who}. To restore the previous "
        f'settings, enter "deriba undo" in Terminal on {"this Mac" if number == 1 else "these Macs"}.'
    )
    if view:
        text += " Below, you can undo the last repair that a member of your company started."
    return Answer(text, card=view)


def _allowed(company: Company) -> Answer:
    sentences = [rule["sentence"] for rule in rules(company)]
    return Answer("\n".join([words.LEVELS[company.level]] + [f"{sentence}." for sentence in sentences]))


def rules(company: Company) -> list[dict[str, Any]]:
    """The rules that are in force, as sentences."""
    now = timezone.now()
    kept = Rule.objects.filter(company=company, withdrawn_at=None).filter(Q(until=None) | Q(until__gt=now))
    documents = []
    found = list(kept.select_related("company", "place", "mac", "created_by").order_by("-created_at"))
    never = {(rule.repair, rule.place_id, rule.mac_id) for rule in found if rule.kind == Rule.Kind.NEVER}
    for rule in found:
        forbidden = {(rule.repair, rule.place_id, rule.mac_id), (rule.repair, None, None)}
        if rule.kind == Rule.Kind.ALONE and forbidden & never:
            # The permission applies again when somebody deletes the other rule.
            continue
        by = rule.created_by.short_name if rule.created_by else ""
        documents.append({"id": rule.id, "sentence": cards.sentence_of(rule), "by": by})
    return documents


UNTIL_WHEN = 'Add the end of the pause to your instruction, for example "pause until Monday" or "pause for 2 hours".'


def _where(places: list[Place], macs: list[Mac]) -> str:
    parts = [f"in {words.list_of([place.name for place in places])}"] if places else []
    parts += [f"on {words.list_of([mac.name for mac in macs])}"] if macs else []
    return " and ".join(parts)


def _not_understood(named: Named, order: str, most_words: int = 1) -> Answer | None:
    """Nothing changes. A few unknown words are probably a wrong name, and more are a complaint."""
    if named.macs and set(named.rest) <= {"to", "through", "thru", "between"}:
        return Answer(
            "Deriba cannot determine which Macs are between these names. Enter the names of all Macs to which the "
            "instruction applies."
        )
    unknown = " ".join(named.rest)
    is_place = re.search(rf"\b(?:in|on) {re.escape(unknown)}$", order) is not None
    if len(named.rest) <= (3 if is_place else most_words):
        return Answer(f"Deriba did not find an office or a Mac with the name {unknown}.")
    return None


def _pause(company: Company, user: User, role: str, order: str, now: datetime) -> Answer | None:
    end = end_of_pause(company, order, now)
    if end is None:
        named = names_in(company, re.split(r"\b(?:until|till)\b", order)[0])
        if all(word in WORDS_OF_TIME or word.isdigit() for word in named.rest):
            roles.check(company.id, role, "rules")
            return Answer(UNTIL_WHEN)
        return _not_understood(named, order) if named.rest == names_in(company, order).rest else None
    order = END_OF_A_PAUSE.sub(" ", order, count=1).strip()
    named = names_in(company, order)
    if not all(word in WORDS_OF_TIME for word in named.rest):
        return _not_understood(named, order, most_words=3)
    roles.check(company.id, role, "rules")
    if named.rest:
        return Answer(UNTIL_WHEN)
    places, macs = named.places, named.macs
    fields: list[dict[str, Any]] = [{"place": place} for place in places] + [{"mac": mac} for mac in macs]
    made = [
        Rule.objects.create(company=company, kind=Rule.Kind.PAUSE, until=end, created_by=user, **target)
        for target in fields or [{}]
    ]
    where = _where(places, macs) or "on all Macs"
    # A day of the week is enough for the next six days.
    until = f"{local_time(company, end):{'%A, %H:%M' if end - now < timedelta(days=6) else '%A, %B %-d, %H:%M'}}"
    roles.note(company.id, user, f"Paused automatic repairs and notifications {where} until {until}.")
    text = f"Deriba has paused automatic repairs and notifications {where} until {until}."
    return Answer(text, rule_ids=[rule.id for rule in made])


def _continue(company: Company, user: User, role: str, order: str, now: datetime) -> Answer | None:
    named = names_in(company, order.replace(" again", ""))
    if named.rest:
        return _not_understood(named, order)
    roles.check(company.id, role, "rules")
    places, macs = named.places, named.macs
    pauses = Rule.objects.filter(company=company, kind=Rule.Kind.PAUSE, withdrawn_at=None, until__gt=now)
    ending = pauses.filter(Q(place__in=places) | Q(mac__in=macs)) if places or macs else pauses
    ended = ending.update(withdrawn_at=now)
    if ended:
        roles.note(company.id, user, f"Ended the pause {_where(places, macs) or 'on all Macs'}.")
    if pauses.filter(place=None, mac=None).exists():
        return Answer('The pause for all Macs is still active. Enter "continue" to end all pauses.')
    paused = [mac for mac in macs if mac.place and cards.rules_of(mac, now)["paused_until_unix_seconds"]]
    if offices := words.list_of(sorted({(mac.place.follows or mac.place).name for mac in paused} - {""})):
        who = words.list_of([words.title_of(mac) for mac in paused])
        return Answer(f"The pause for {offices} still applies to {who}. To end this pause, enter: continue {offices}")
    if ended == 1:
        return Answer("The pause of the automatic repairs has ended.")
    if ended:
        return Answer(f"The {ended} pauses of the automatic repairs have ended.")
    if pauses.exists():
        where = _where(places, macs)
        return Answer(f'Deriba did not find a separate pause {where}. Enter "continue" to end all pauses.')
    return Answer("Automatic repairs are not paused.")


def _forbidden(verbs: str, thing: str) -> str:
    """Disconnect the VPN, turn off the VPN, turn the VPN off, or only the VPN."""
    it = rf"(?:(?:the|a|an|any|our|stuck|broken) )*{thing}"
    return rf"(?:{verbs}|turn off|switch off) {it}|(?:turn|switch) {it} off|the {thing}"


# Every repair has its own verbs, because "I don't use the VPN" is not an order. The list also covers
# the sentences that Deriba itself uses for the rules (words.py).
FORBIDDEN = {
    "disconnect_vpn": _forbidden("disconnect|disconnect from|disable|stop|close|end|touch", "vpns?"),
    "restart_wifi": _forbidden("restart|reset|reconnect|disconnect|disable|touch", "wi-?fi"),
    "change_name_server": r"(?:change|switch|replace|touch) (?:(?:the|our) )?(?:(?:dns |name )?servers?|dns)"
    r"|(?:(?:switch|change) to|use) (?:another|a different) (?:dns |name )?server",
    "turn_off_proxy": _forbidden("disable|skip|bypass|change|touch", "proxy"),
    "turn_off_ipv6": _forbidden("disable|change|touch", "ipv6"),
}


def _never(company: Company, user: User, role: str, order: str) -> Answer | None:
    matches = ((repair, re.fullmatch(rf"(?:{forms})((?:[ ,].*)?)", order)) for repair, forms in FORBIDDEN.items())
    repair, match = next(((repair, match) for repair, match in matches if match), (None, None))
    # "Don't disconnect the VPN now" does not mean always.
    if repair is None or match is None or re.search(r"\bnow\b", match[1]):
        return None
    named = names_in(company, re.sub(r" (?:ever )?again\b", "", match[1]))
    if named.rest:
        return _not_understood(named, order, most_words=0)
    roles.check(company.id, role, "rules")
    places, macs = named.places, named.macs
    fields: list[dict[str, Any]] = [{"place": place} for place in places] + [{"mac": mac} for mac in macs]
    # An existing permission stays, so that Undo can restore it. The Mac gives priority to "never".
    made = [
        Rule.objects.create(company=company, kind=Rule.Kind.NEVER, repair=repair, created_by=user, **target)
        for target in fields or [{}]
    ]
    order = f"{words.order_of(repair)} {_where(places, macs) or 'on any Mac'}"
    roles.note(company.id, user, f'Created the rule "Never {order}".')
    text = f"Deriba must never {order}. Click Undo to remove this rule."
    return Answer(text, rule_ids=[rule.id for rule in made])


def _report(company: Company, order: str, now: datetime) -> Answer | None:
    named = names_in(company, re.sub(r"\b(?:a|an|to|about|last|latest|outage|(?:internet )?provider)\b", " ", order))
    if named.macs or named.rest:
        return None if named.macs else _not_understood(named, order)
    failures = Card.objects.filter(
        Q(kind=Card.Kind.OFFLINE) | Q(kind=Card.Kind.PROBLEM, cause="provider", repair=""),
        company=company, created_at__gt=now - timedelta(days=7),
    )  # fmt: skip
    if named.places:
        failures = failures.filter(place__in=named.places)
    last = failures.select_related("company", "place").order_by("-created_at").first()
    if last is None:
        where = words.list_of([place.name for place in named.places]) or "your offices"
        return Answer(f"In the last seven days, Deriba did not detect a failure of the internet connection in {where}.")
    text = "You can copy the report about the last failure of the internet connection and send it to your internet provider."
    return Answer(text, copy=cards.report_for_provider(last, now))


# --- Complaints --------------------------------------------------------------------------

# Two sentences of the replies, which an administrator sends to the person who complained.
NOT_YOUR_MAC = "Your Mac did not cause the problem."
TELL_US = "Tell us if the problem occurs again."


def is_plain(company: Company, text: str) -> bool:
    """Deriba can answer a complaint with a time and without an office itself, which costs nothing."""
    wanted = simple(text)
    return moment_of(company, wanted, timezone.now()) is not None and not names_in(company, wanted).places


def complaint(company: Company, text: str) -> Answer:
    """Treats the text as a complaint about one Mac."""
    now = timezone.now()
    wanted = simple(text)
    moment = moment_of(company, wanted, now)
    named = names_in(company, wanted)
    if len(named.macs) == 1:
        return about(company, named.macs[0], moment, now)
    if named.macs:
        return _ask_which(company, named.macs, moment, text)
    if moment is None and (answer := _open_problems(company, named.places, now)):
        return answer
    return ask_whose(company, moment, text)


def _open_problems(company: Company, offices: list[Place], now: datetime) -> Answer | None:
    """The open problems of these offices."""
    problems = Card.objects.filter(
        company=company, place__in=offices, kind__in=[Card.Kind.OFFLINE, Card.Kind.PROBLEM], ended_at=None
    )
    ids = {str(card) for card in problems.values_list("id", flat=True)}
    if not ids:
        return None
    first, *others = [view for view in cards.views(now) if view["id"] in ids]
    what = f"{len(ids)} problems" if others else "a problem"
    where = words.list_of([office.name for office in offices])
    return Answer(" ".join([f"Deriba detected {what} in {where}.", *(view["headline"] for view in others)]), card=first)


def ask_whose(company: Company, moment: datetime | None, question: str) -> Answer:
    """People who had a problem at that time come first."""
    macs = list(Mac.in_plan.filter(company=company, is_server=False).order_by("person", "name"))
    if not macs:
        has_hidden = Mac.objects.filter(company=company, removed_at=None, is_outside_plan=True).exists()
        return Answer(words.without_macs(can_add=False, has_hidden=has_hidden))
    return _ask_which(company, macs, moment, question)


def _ask_which(company: Company, macs: list[Mac], moment: datetime | None, question: str) -> Answer:
    """Lists people, because hardly anybody knows the names of the Macs."""
    if moment:
        with_problem = set(problems_at(company, moment).values_list("mac_id", flat=True))
        macs.sort(key=lambda mac: mac.id not in with_problem)
    persons = Counter(mac.person for mac in macs)
    text = "Which Mac has the problem?" if len(persons) == 1 else "Whose Mac has the problem?"
    if len(macs) > MOST_CHOICES:
        text += " If the list does not contain the Mac, add the name of the Mac or of its user to your text."
    choices = []
    for mac in macs[:MOST_CHOICES]:
        # A person can have two Macs.
        label = f"{mac.person} ({mac.name})" if mac.person and persons[mac.person] > 1 else mac.person or mac.name
        choices.append({"label": label, "mac_id": mac.id, "text": question})
    return Answer(text, choices=choices)


def problems_at(company: Company, moment: datetime) -> Any:
    """The problems within half an hour. For Macs at home, Deriba knows only the day."""
    margin = timedelta(minutes=30)
    timed = (
        Q(started_at__lte=moment + margin)
        & (Q(ended_at=None) | Q(ended_at__gte=moment - margin))
        & Q(started_at__gte=moment - timedelta(days=1))
    )
    untimed = Q(started_at=None, day=local_time(company, moment).date())
    return Problem.objects.filter(timed | untimed, company=company).exclude(cause="").select_related("mac", "place")


def about(company: Company, mac: Mac, moment: datetime | None, now: datetime) -> Answer:
    """Finds out whether the office or the person's own connection caused a problem."""
    if mac.is_outside_plan:
        return Answer(
            f"The data of {words.title_of(mac)} is hidden because the Mac does not have a seat. An owner can add seats in "
            "Settings."
        )
    is_now, moment = moment is None, moment or now
    when = day_words(company, moment, now)
    person = mac.person.split(" ")[0] if mac.person else mac.name
    present = cards.recent_macs(company.id, now).exclude(cause="") if is_now else Mac.objects.none()
    offline = offline_places().get(mac.place_id)
    if is_now and offline and is_offline(mac, offline):
        return Answer(
            f"{words.title_of(mac)} did not cause the problem, because the whole office is offline.",
            copy=f"The internet connection of the office has failed, which affects {words.count_of(offline.details['macs'])}. {NOT_YOUR_MAC}",
            card=cards.view(offline, now),
        )
    found = problems_at(company, moment).filter(mac=mac).order_by("started_at")
    has_problem_now = present.filter(id=mac.id).exists()
    if has_problem_now:
        # The current problem takes precedence over one that ended in the last half hour. A problem at home does
        # not have times, so it cannot be the current problem of a Mac in an office.
        is_present = Q(ended_at__gt=now - cards.TIME_OF_A_REPORTED_END) | Q(ended_at=None)
        found = found.filter(is_present, cause=mac.cause)
        if cards.has_details(mac, mac.place):
            found = found.exclude(started_at=None)
    problem = found.first()
    if problem is None and not has_problem_now:
        return _without_problem(company, mac, words.possessive(person), None if is_now else moment, now)
    cause, place = (problem.cause, problem.place) if problem else (mac.cause, mac.place)
    card = cards.shown_cards(now).filter(
        kind=Card.Kind.PROBLEM, ended_at=None, macs__mac=mac, macs__state__in=["has", "working"]
    )
    view = cards.view(card[0], now) if is_now and card else None
    if place and place.kind == Place.Kind.OFFICE and cause in words.OF_THE_OFFICE:
        same = problems_at(company, moment).filter(place=place, cause=cause)
        present = present.filter(place=place, cause=cause)
        others = {*same.values_list("mac_id", flat=True), *present.values_list("id", flat=True)}
        if len(others) > 1:
            office = place.name or "this office"
            number = words.count_of(len(others))
            still_exists = present.exists() or same.filter(started_at__isnull=False, ended_at=None).exists()
            if is_now and still_exists:
                text = f"{number} in {office} {words.cause_words(cause).many}."
                reply = f"A problem in the office network affects {number} at the moment. {NOT_YOUR_MAC}"
            else:
                if is_now:
                    # The problem has just ended.
                    when = day_words(company, problem.started_at, now) if problem.started_at else "today"
                text = f"{words.failure_in(cause, office)} {when}. The problem affected {number}."
                reply = f"A problem in the office network affected {number} {when}. {NOT_YOUR_MAC}"
            return Answer(text, copy=reply, card=view)
    if problem is None and (mac.is_server or cards.is_office(place)):
        # It is not clear yet whether the office network is the cause.
        what = words.problem_words(mac.offered_repair, cause).one
        return Answer(f"At the moment, {words.title_of(mac)} {what}.", card=view)
    # The answer does not contain a time, which would reveal when somebody was at home.
    return Answer(
        f"{words.failure_of(cause, person)}. The office network did not cause the problem.",
        copy=_reply_about_home(cause),
        card=view,
    )


def _without_problem(company: Company, mac: Mac, owner: str, moment: datetime | None, now: datetime) -> Answer:
    """The internet worked, or the Mac was off and did not measure anything."""
    title, last = words.title_of(mac), mac.last_contact_at
    if last <= min(moment or now, now - SILENCE_OF_A_MAC):
        is_long_ago = _days_since(company, last, now) > 6
        since = (
            f"{local_time(company, last):%B %-d}" if is_long_ago else day_words(company, last, now).removeprefix("at ")
        )
        return Answer(
            f"Deriba has not received any data from {title} since {since}. The Mac is turned off, asleep or offline."
        )
    if answer := _unreliable(company, mac, owner, moment, now):
        return answer
    probably = "The app or the website itself probably had a problem."
    checked = "We checked your internet connection"
    if moment is None:
        fine, checked = f"{owner} internet connection is working.", f"{checked}, which is working."
    else:
        when = day_words(company, moment, now)
        measured = Minute.objects.filter(
            mac_id=mac.id, company_id=company.id, at__range=(moment - cards.RECENT, moment + cards.RECENT)
        )
        if measured.exists():
            fine, checked = f"{owner} internet connection worked {when}.", f"{checked}, which worked {when}."
        elif mac.joined_at < moment < now - timedelta(days=KEPT_DAYS_OF_MINUTES) and cards.has_details(mac, mac.place):
            return Answer(
                f"Deriba did not detect a problem on {title} {when}. However, it can no longer determine whether the "
                "connection was briefly interrupted, because it deletes the measurements per minute after "
                f"{KEPT_DAYS_OF_MINUTES} days."
            )
        elif mac.joined_at > moment or cards.has_details(mac, mac.place):
            return Answer(
                f"Deriba did not receive any data from {title} {when}, probably because the Mac was turned off, asleep, "
                "outside the office or not connected to your company yet."
            )
        else:
            # Deriba knows only the day for Macs at home.
            day = when.rpartition("at ")[0].strip() or "today"
            fine = f"Deriba did not detect a problem on {title} {day}."
            checked += f". Deriba did not detect a problem on your Mac {day}."
    return Answer(f"{fine} {probably}", copy=f"{checked} {probably} {TELL_US}")


def _unreliable(company: Company, mac: Mac, owner: str, moment: datetime | None, now: datetime) -> Answer | None:
    """Finds short interruptions, which the Mac does not report as a problem."""
    center = moment or now
    minutes = Minute.objects.filter(company_id=company.id, at__range=(center - cards.RECENT, center + cards.RECENT))
    if mac.place and mac.place.kind == Place.Kind.OFFICE:
        minutes = minutes.filter(mac_id__in=list(Mac.objects.filter(place=mac.place).values_list("id", flat=True)))
    else:
        minutes = minutes.filter(mac_id=mac.id)
    # The router also responds without an internet connection.
    rows = minutes.exclude(target="Router").values("mac_id", "at")
    measured, bad = set(), set()
    for row in rows.annotate(lost=Min("lost_percent"), fastest=Min("milliseconds")):
        measured.add(row["mac_id"])
        if row["lost"] >= BAD_LOST_PERCENT or (row["fastest"] or 0) >= BAD_MILLISECONDS:
            bad.add(row["mac_id"])
    if mac.id not in bad:
        return None
    when = day_words(company, moment, now) if moment else "in the last 10 minutes"
    others = len(measured) - 1
    if others and (len(bad) - 1) * 2 >= others:
        affected = f"was unstable {when}, which affected {words.count_of(len(bad))}."
        return Answer(
            f"The internet connection in {mac.place.name or 'this office'} {affected}",
            copy=f"The internet connection of the office {affected} {NOT_YOUR_MAC}",
        )
    if len(bad) > 1:
        fine, others_bad = len(measured) - len(bad), len(bad) - 1
        return Answer(
            f"{words.title_of(mac)} had an unstable internet connection {when}. {others_bad} other "
            f"Mac{'' if others_bad == 1 else 's'} in {mac.place.name or 'this office'} had the same problem, while the "
            f"connections of the remaining {words.count_of(fine)} were stable.",
            copy=f"Your internet connection was unstable {when}. The problem also affected other Macs in the office. {TELL_US}",
        )
    if others:
        stable = f"was unstable {when}, while the connections of the other Macs in the office were stable."
        return Answer(f"{owner} internet connection {stable}", copy=f"Your internet connection {stable} {TELL_US}")
    return Answer(
        f"{owner} internet connection was unstable {when}, but Deriba could not determine the cause.",
        copy=f"Your internet connection was unstable {when}. {TELL_US}",
    )


def _reply_about_home(cause: str) -> str:
    restart = "Restart your router by unplugging its power cable for 10 seconds."
    advice = {
        "wifi_signal": "Your Wi-Fi signal was too weak for a stable connection. Move your Mac closer to your router, or connect it to the router with an Ethernet cable.",
        "wifi": "Your Wi-Fi connection was unstable. Move your Mac closer to your router. If the connection remains unstable, restart the router.",
        "router": f"Your router did not respond. {restart}",
        "first_hop": f"The connection to your router was unstable. {restart}",
        "provider": "Your internet provider had a problem. Call the provider if the problem occurs again.",
        "traffic": "Your internet connection was slow because your Mac transferred large amounts of data. Pause large downloads, uploads and backups if the problem occurs again.",
        "slow_vpn": "Your VPN connection was slow. Disconnect the VPN, or select another server in the VPN app.",
        "target": "Your internet connection was working, but one website did not respond. The operator of the website has to solve this problem.",
    }  # fmt: skip
    return advice.get(cause, f"Your internet connection was slow or interrupted. {restart} {TELL_US}")
