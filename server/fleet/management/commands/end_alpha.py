"""Ends the alpha in 30 days and informs the owners of all companies by e-mail. The trials of the
companies begin at that time (docs/RUNNING.md).

    uv run python manage.py end_alpha

With the sandbox of Paddle, --now ends the alpha immediately and does not send e-mails.
"""

from typing import Any
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.utils import timezone

from fleet import jobs, payment, plans, tenancy
from fleet.models import AlphaEnd, Company


class Command(BaseCommand):
    help = "Ends the alpha in 30 days and informs the owners of all companies by e-mail"

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--now",
            action="store_true",
            help="end the alpha immediately, without e-mails (only with the sandbox of Paddle)",
        )

    def handle(self, *_: Any, now: bool, **__: Any) -> None:
        if not settings.IS_BILLING_ON:
            raise CommandError(
                "Set DERIBA_BILLING=on before you end the alpha, because companies cannot buy seats without it."
            )
        if now:
            if not payment.is_sandbox():
                raise CommandError(
                    "You can use --now only with the sandbox of Paddle, because the owners of real companies must receive "
                    f"an e-mail {plans.TIME_OF_NOTICE.days} days before the alpha ends."
                )
            AlphaEnd.objects.update_or_create(id=1, defaults={"at": timezone.now()})
            self.stdout.write("The alpha has ended. The trials of all companies have begun.")
            return
        with tenancy.of_companies(tenancy.all_company_ids()):
            if end := plans.alpha_end():
                raise CommandError(
                    f"The owners have already received an e-mail that the alpha ends on {end:%B %-d, %Y}."
                )
            end = timezone.now() + plans.TIME_OF_NOTICE
            # If the command runs twice simultaneously, the second one fails here.
            AlphaEnd.objects.create(id=1, at=end)
            companies = list(Company.objects.all())
            for company in companies:
                last, end_of_trial = (
                    moment.astimezone(ZoneInfo(company.time_zone)) for moment in (end, end + plans.TIME_OF_TRIAL)
                )
                jobs.tell_owners(
                    company,
                    f"The free alpha of Deriba ends on {last:%B %-d, %Y}",
                    f"After the alpha, {company.name} can use Deriba for another {plans.TIME_OF_TRIAL.days} days without "
                    f"paying, until {end_of_trial:%B %-d, %Y}. If you want to keep your Macs in the dashboard after this "
                    "trial, you can buy seats in Settings as soon as the alpha has ended. Your company does not have to pay "
                    "anything unless an owner buys seats.",
                )
        self.stdout.write(
            f"The alpha ends on {end:%B %-d, %Y}. The owners of {len(companies)} companies will receive an e-mail."
        )
