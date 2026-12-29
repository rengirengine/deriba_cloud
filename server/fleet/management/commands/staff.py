"""Gives an existing account access to the admin pages at /admin/.

uv run python manage.py staff you@example.com
"""

from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser

from fleet.models import User


class Command(BaseCommand):
    help = "Gives an account access to /admin/, or withdraws the access with --close"

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("email")
        parser.add_argument("--close", action="store_true")

    def handle(self, *_: Any, email: str, close: bool, **__: Any) -> None:
        if not User.objects.filter(email=email.lower()).update(is_staff=not close, is_superuser=not close):
            raise CommandError(f"{email} does not have an account. Sign in once to create it.")
        self.stdout.write(f"{email} can {'no longer' if close else 'now'} open /admin/.")
