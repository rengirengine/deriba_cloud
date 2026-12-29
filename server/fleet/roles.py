"""Roles, permissions and the activity log of a company.

All endpoints and orders check their permissions here. The dashboard hides unavailable buttons, but it
does not enforce anything. tests/test_roles.py checks all endpoints.
"""

from datetime import datetime, timedelta
from typing import Any

from .models import Activity, Card, Membership, Role, User

SUMMARIES = {
    Role.VIEWER: "Viewers can view all pages except the settings of the company.",
    Role.HELPER: "The help desk can also ask questions, start repairs and undo repairs.",
    Role.ADMIN: "Administrators can also add and remove Macs, invite viewers and members of the help desk, change the rules and the notifications, and give tasks to Claude Code and Codex.",
    Role.OWNER: "Owners can also manage the administrators, the other owners, the API key, the seats and the company itself.",
}
# From the lowest role to the highest. Each one includes the permissions of the ones before it.
RANKS = list(Role)

# The lowest role for each permission.
PERMISSIONS = {
    "repair": Role.HELPER,
    # The answers of Claude and ChatGPT cost money.
    "ask": Role.HELPER,
    "rules": Role.ADMIN,
    "macs": Role.ADMIN,
    "messages": Role.ADMIN,
    "tasks": Role.ADMIN,
    "invite": Role.ADMIN,
    "roles": Role.OWNER,
    "llm": Role.OWNER,
    "company": Role.OWNER,
}
OF_CARDS = {
    Card.Kind.PROBLEM: "repair",
    Card.Kind.OFFLINE: "repair",
    Card.Kind.SILENT: "rules",
    Card.Kind.ALONE: "rules",
    Card.Kind.NAME_PLACE: "macs",
    Card.Kind.NEW_MACS: "macs",
}
OF_SETTINGS = {
    "name": "company",
    "time_zone": "company",
    "level": "rules",
    "withdraw_rule": "rules",
    "withdraw_rules": "rules",
    "slack_webhook": "messages",
    "teams_webhook": "messages",
    "ticket_email": "messages",
    "llm_key": "llm",
    "monthly_limit_dollars": "llm",
    "replace_code": "macs",
    # These two are part of the configuration profile for the Macs.
    "agent_tasks": "macs",
    "agent_folder": "macs",
}
# Two parts of a refusal: "Only administrators and owners" "can change the notifications."
WHO = {
    Role.HELPER: "the help desk, administrators and owners",
    Role.ADMIN: "administrators and owners",
    Role.OWNER: "owners",
}
DEEDS = {
    "repair": "start or undo repairs",
    "ask": "ask Deriba questions",
    "rules": "change the rules of the company",
    "macs": "manage the Macs and the offices",
    "messages": "change the notifications",
    "tasks": "give tasks to Claude Code and Codex",
    "invite": "manage the members of the company",
    "roles": "manage administrators and owners",
    "llm": "change the API key and its monthly limit",
    "company": "manage the company and its seats",
}
MOST_NAMES = 2
KEPT_DAYS = 365


class RefusedError(Exception):
    """The person does not have the permission. The dashboard displays the text."""


def is_more(role: str, than: str) -> bool:
    return RANKS.index(role) > RANKS.index(than)


def includes(role: str, permission: str) -> bool:
    return not is_more(PERMISSIONS[permission], than=role)


def permissions_of(role: str) -> list[str]:
    return [permission for permission in PERMISSIONS if includes(role, permission)]


def may_give(role: str) -> list[Role]:
    """The roles that a person can assign and remove."""
    if includes(role, "roles"):
        return RANKS
    return [Role.VIEWER, Role.HELPER] if includes(role, "invite") else []


def whom_to_ask(company_id: int, permission: str) -> str:
    """Only administrators and owners can change the notifications. Ask Mia or Tom. Names owners only if nobody
    else can do it."""
    people = Membership.objects.filter(company_id=company_id, user__is_active=True).select_related("user")
    able = [member for member in people.order_by("created_at", "id") if includes(member.role, permission)]
    able.sort(key=lambda member: RANKS.index(member.role))
    chosen = [member for member in able if member.role != Role.OWNER] or able
    names = list(dict.fromkeys(member.user.short_name for member in chosen))[:MOST_NAMES]
    refusal = f"Only {WHO[PERMISSIONS[permission]]} can {DEEDS[permission]}."
    return f"{refusal} Ask {' or '.join(names)}." if names else refusal


def check(company_id: int, role: str, permission: str) -> None:
    if not includes(role, permission):
        raise RefusedError(whom_to_ask(company_id, permission))


def for_person(card: dict[str, Any], role: str) -> dict[str, Any]:
    """The document of a card without the buttons that this person cannot use."""
    permission = OF_CARDS[card["kind"]]
    buttons = [name for name in ("yes", "no", "undo") if card.get(name)]
    if buttons and not includes(role, permission):
        card |= dict.fromkeys(buttons) | {"ask_whom": whom_to_ask(card["company_id"], permission)}
    if not includes(role, "rules"):
        # The tip explains an order that creates a rule.
        card.pop("tip", None)
    return card


def note(company_id: int, user: User, text: str) -> None:
    Activity.objects.create(company_id=company_id, person=user.email, text=text)


def forget_old(company_id: int, now: datetime) -> None:
    Activity.objects.filter(company_id=company_id, at__lt=now - timedelta(days=KEPT_DAYS)).delete()
