"""Shows the license of a customer, or creates one without a payment.

uv run python manage.py license anna@example.com
uv run python manage.py license friend@example.com --new
"""

import uuid
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.utils import timezone

from fleet import licence, tenancy
from fleet.models import License


class Command(BaseCommand):
    help = "Shows the license of a customer, or creates one without a payment"

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("email")
        parser.add_argument("--new", action="store_true", help="create a license without a payment")

    def handle(self, *_: Any, email: str, new: bool, **__: Any) -> None:
        if not settings.LICENSE_PRIVATE_KEY:
            raise CommandError("Set DERIBA_BILLING=on and DERIBA_LICENSE_PRIVATE_KEY first.")
        email = email.strip().lower()
        with tenancy.of_proof(email):
            known = License.objects.filter(email=email).order_by("issued", "payment")
            found = list(known.filter(refunded_at=None))
            is_refunded = not found and known.exists()
            if not found and new:
                today = timezone.now().date()
                found = [License.objects.create(payment=f"by hand {uuid.uuid4()}", email=email, issued=today)]
                self.stdout.write("Created a new license without a payment.")
        if is_refunded and not new:
            raise CommandError(
                f"Deriba does not display the license of {email}, because the payment was refunded. Use --new to create a "
                "license without a payment."
            )
        if not found:
            raise CommandError(
                f"Deriba did not find a license for {email}. Check the address, or use --new to create a license without a "
                "payment."
            )
        for license in found:
            self.stdout.write(f"License of {email}, issued on {license.issued}:")
            self.stdout.write(licence.key_of(license))
