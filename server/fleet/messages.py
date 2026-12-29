"""Sends messages to Slack, Teams and e-mail addresses. The links in them do not change anything."""

import logging
import re
from datetime import timedelta

import httpx
from django.conf import settings
from django.core import signing
from django.core.mail import send_mail

from . import tenancy
from .models import Company, Invitation, Membership, Role
from .secret_text import decrypt

logger = logging.getLogger(__name__)

# Other addresses would let a stolen session send requests into the network of the server.
SLACK = "https://hooks.slack.com/"
TEAMS_HOSTS = (".logic.azure.com", ".webhook.office.com", ".environment.api.powerplatform.com")


def is_slack(address: str) -> bool:
    return address.startswith(SLACK)


def is_teams(address: str) -> bool:
    try:
        url = httpx.URL(address)
    except httpx.InvalidURL:
        return False
    return url.scheme == "https" and url.host.endswith(TEAMS_HOSTS) and url.port in (None, 443)


def link_of(card_id: object) -> str:
    return f"{settings.PUBLIC_URL}/card/{card_id}"


def channels_of(company: Company) -> list[str]:
    """The channels of a company. By default, everybody in the company gets an e-mail."""
    chosen = [name for name in ("slack", "teams") if getattr(company, f"{name}_webhook")]
    if company.ticket_email:
        chosen.append("ticket")
    return chosen or ["email"]


def names_company(company: Company) -> bool:
    """Whether messages must name the company, because somebody belongs to several."""
    return tenancy.somebody_has_several(Membership.objects.filter(company=company).values_list("user_id", flat=True))


def people_of(company: Company, channel: str) -> list[str]:
    """The addresses that get a message by e-mail."""
    if channel == "ticket":
        return [company.ticket_email]
    people = Membership.objects.filter(company=company, user__is_active=True)
    if channel == "owners":
        # Only owners can see costs.
        people = people.filter(role=Role.OWNER)
    return list(people.values_list("user__email", flat=True))


# Slack refuses a block with more than 3,000 characters.
MOST_LETTERS_FOR_SLACK = 2900


def _for_slack(title: str, text: str) -> str:
    whole = f"*{_plain(title)}*\n{_plain(text)}"
    if len(whole) <= MOST_LETTERS_FOR_SLACK:
        return whole
    shown = whole[: whole.rfind("\n", 0, MOST_LETTERS_FOR_SLACK)]
    return f"{shown}\nThis message is too long for Slack. Open the dashboard to see the remaining entries."


def send(company: Company, channel: str, people: list[str], title: str, text: str, link: str, button: str) -> None:
    """Sends a message without using the database. The job tries again after a network error."""
    if channel == "slack":
        blocks = [
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": _for_slack(title, text), "verbatim": True},
            },
            {
                "type": "actions",
                "elements": [{"type": "button", "text": {"type": "plain_text", "text": button}, "url": link}],
            },
        ]
        _post(decrypt(company.slack_webhook), {"text": title, "blocks": blocks})
    elif channel == "teams":
        body = [
            {"type": "TextBlock", "text": _without_links(title), "weight": "Bolder", "wrap": True},
            {"type": "TextBlock", "text": _without_links(text), "wrap": True},
        ]
        card = {
            "$schema": "http://adaptivecards.io/schemas/adaptive-card.json", "type": "AdaptiveCard", "version": "1.4",
            "body": body, "actions": [{"type": "Action.OpenUrl", "title": button, "url": link}],
        }  # fmt: skip
        _post(
            decrypt(company.teams_webhook),
            {
                "type": "message",
                "attachments": [{"contentType": "application/vnd.microsoft.card.adaptive", "content": card}],
            },
        )
    elif people:
        send_mail(" ".join(_in_mail(title).split()), f"{_in_mail(text)}\n\n{button}: {link}\n".lstrip(), None, people)


def _plain(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _without_links(text: str) -> str:
    """Teams would turn [text](address) into a link."""
    return text.replace("[", "(").replace("]", ")")


class NotSentError(Exception):
    """Replaces the original error, which contains the secret address of the channel."""


def _post(address: str, body: dict) -> None:
    if not (is_slack(address) or is_teams(address)):
        logger.error("a stored address for messages is not allowed any more")
        return
    try:
        status = httpx.post(address, json=body, timeout=5, follow_redirects=False).status_code
    except httpx.HTTPError as error:
        raise NotSentError(type(error).__name__) from None
    if status >= 300:
        raise NotSentError(f"status {status}")


def _in_mail(text: str) -> str:
    """Removes dots inside names, because mail programs would turn a name such as evil.com into a link.
    Anybody can choose the name of a Mac or a company. The dot at the end of a sentence stays."""
    return re.sub(r"\.(?=[^\W\d_])", " ", text)


def invite(invitation: Invitation) -> None:
    send_mail(
        f"{invitation.inviter} invites you to Deriba",
        f'{invitation.inviter} invites you to join the company "{_in_mail(invitation.company.name)}" on Deriba, '
        "which monitors and repairs the internet connections of Macs.\n\n"
        "To accept or decline the invitation, open the following page and sign in with the address that received this "
        f"e-mail.\n\n{settings.PUBLIC_URL}/app/\n\n"
        "If you do not know the person who invited you, ignore this e-mail.\n",
        None,
        [invitation.email],
    )


# --- The address for tickets -------------------------------------------------------------

DAYS_FOR_AN_ANSWER = 14


def ask_for_tickets(company: Company, asker: str) -> None:
    question = signing.dumps([company.id, company.asked_ticket_email], salt="tickets")
    send_mail(
        "Confirm this address for tickets from Deriba",
        f'{asker} asked Deriba to send tickets from the company "{_in_mail(company.name)}" to this address. '
        "Deriba monitors and repairs the internet connections of the Macs in this company. The tickets contain all "
        "notifications about connection problems and the daily summary.\n\n"
        f"To confirm the address, open the following page within {DAYS_FOR_AN_ANSWER} days.\n\n"
        f"{settings.PUBLIC_URL}/tickets/{question}\n\n"
        "Without a confirmation, Deriba will not send any tickets to this address.\n",
        None,
        [company.asked_ticket_email],
    )


def read_question(question: str) -> tuple[int, str] | None:
    """The company and the address in a link, or None if the link is invalid."""
    try:
        company_id, email = signing.loads(question, salt="tickets", max_age=timedelta(days=DAYS_FOR_AN_ANSWER))
    except signing.BadSignature:
        return None
    return company_id, email
