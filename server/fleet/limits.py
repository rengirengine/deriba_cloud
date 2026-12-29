"""Limits for one person, because anybody with an e-mail address can create an account."""

from django.db.models import F
from django.utils import timezone

from .models import User

MOST_COMPANIES = 50
MOST_MAILS_PER_DAY = 30


class TooManyError(Exception):
    """The person sees this text."""


def count_company(user: User) -> None:
    """Counts a new company of the person. The update locks the row, so simultaneous requests are
    counted one after the other."""
    User.objects.filter(id=user.id).update(created_companies=F("created_companies") + 1)
    number = User.objects.values_list("created_companies", flat=True).get(id=user.id)
    if number > MOST_COMPANIES:
        raise TooManyError(f"You have already created {MOST_COMPANIES} companies, which is the limit for one account.")


def count_mail(user: User) -> None:
    """Counts an e-mail to an address whose owner has not agreed to it."""
    today = timezone.now().date()
    User.objects.filter(id=user.id).exclude(mails_day=today).update(mails_day=today, mails_today=0)
    User.objects.filter(id=user.id).update(mails_today=F("mails_today") + 1)
    if User.objects.values_list("mails_today", flat=True).get(id=user.id) > MOST_MAILS_PER_DAY:
        raise TooManyError(
            f"You have reached the daily limit of {MOST_MAILS_PER_DAY} invitations and confirmation e-mails. "
            "Try again tomorrow."
        )
