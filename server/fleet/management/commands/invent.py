"""Fills a local database with an invented company and simulates its Macs until Ctrl-C.

    uv run python manage.py invent --email you@example.com

The simulated Macs send reports and respond to the repairs that you order in the dashboard.
"""

import math
import random
import time
from datetime import datetime, timedelta
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.utils import timezone

from fleet.models import User

PEOPLE = ["Anna", "Tom", "Lena", "Omar", "Mia", "Jonas", "Aylin", "Paul", "Nora", "Emil", "Sara", "Felix"]
FAMILIES = ["Weber", "Yilmaz", "Novak", "Rossi", "Lindqvist", "Okafor", "Brandt", "Dubois"]
BROKEN_SERVER = ("name_server", "change_name_server")


class Command(BaseCommand):
    help = "Simulates an invented company with many Macs in a local database"

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--email", default="lena@example.com", help="the owner of the invented company")
        parser.add_argument("--macs", type=int, default=84)

    def handle(self, *args: Any, email: str, macs: int, **options: Any) -> None:
        if not settings.IS_LOCAL:
            raise CommandError("This command requires a local database.")
        # The tests use the same invented Macs.
        from fleet.tests.company import HOME, InventedCompany, InventedMac

        random.seed(7)
        if User.objects.filter(email=email).exists():
            raise CommandError(f"{email} already exists. Use another address or an empty database.")
        company = InventedCompany(name="Example", email=email)
        invented: list[tuple[InventedMac, float]] = []
        for number in range(1, macs + 1):
            person = f"{random.choice(PEOPLE)} {random.choice(FAMILIES)}"
            is_server = number > macs - 4
            mac = InventedMac(
                company, number, name=f"build-{number}" if is_server else f"{person.split()[0]}s-MacBook-{number}",
                person="" if is_server else person, is_server=is_server, is_portable=not is_server,
                model="Mac16,10" if is_server else "Mac15,12", os_version=random.choice(["26.2", "26.2", "26.1", "15.7"]), deriba_version="1.0.0",
            )  # fmt: skip
            mac.address = HOME if number % 9 == 0 else "203.0.113.7"
            mac.contact()
            invented.append((mac, random.uniform(8, 30)))
        company.name_berlin()
        self.stdout.write("Created the company. Adding the measurements of one day.")
        self.started = now = timezone.now()
        for mac, middle in invented[:6] + invented[-4:]:
            mac.contact(minutes=list(_minutes(now, middle)))
        for index, (mac, _) in enumerate(invented[:3]):
            at = int((now - timedelta(minutes=50 * (index + 1))).timestamp())
            repair = {
                "record": f"r{index}",
                "repair": "restart_wifi",
                "origin": "alone",
                "state": "done",
                "seconds": 9 + 5 * index,
            }
            problem = {
                "key": f"p{index}",
                "cause": "wifi",
                "started_unix_seconds": at - 40,
                "ended_unix_seconds": at,
            }
            mac.contact(repairs=[repair | {"at_unix_seconds": at}], problems=[problem])
        self.stdout.write(
            f"Sign in as {email}. The code appears in the output of the server. Press Ctrl-C to stop the simulation."
        )
        broken = {mac.number for mac, _ in invented[8:22] if mac.address != HOME}
        for mac, _ in invented:
            if mac.number in broken:
                mac.contact(BROKEN_SERVER, problems=[_broken_since(now)])
        while True:
            for mac, middle in invented:
                self._contact(mac, middle, broken)
            time.sleep(5)

    def _contact(self, mac: Any, middle: float, broken: set[int]) -> None:
        minute = int(time.time()) // 60 - 1
        minutes = [_minute(target, minute, middle) for target in ("Router", "Cloudflare", "Google")]
        answer = mac.contact(BROKEN_SERVER if mac.number in broken else None, minutes=minutes)
        results, repairs = [], []
        for command in answer["commands"]:
            # One Mac does not recover, so that the dashboard shows a partial failure.
            is_good = command["kind"] == "undo" or mac.number != min(broken, default=0)
            state = ("undone" if command["kind"] == "undo" else "done") if is_good else "not_done"
            record = command["record"] or command["id"]
            results.append({"command": command["id"], "state": state, "record": record})
            now = int(time.time())
            repairs.append(
                {
                    "record": record, "repair": command["repair"], "origin": "company",
                    "state": state, "at_unix_seconds": now, "seconds": 5,
                }
            )  # fmt: skip
            if is_good:
                (broken.add if command["kind"] == "undo" else broken.discard)(mac.number)
        if results:
            problem = _broken_since(self.started, None if mac.number in broken else timezone.now())
            present = BROKEN_SERVER if mac.number in broken else None
            mac.contact(present, results=results, repairs=repairs, problems=[problem])


def _broken_since(start: datetime, end: datetime | None = None) -> dict[str, Any]:
    return {
        "key": "broken server", "cause": BROKEN_SERVER[0],
        "started_unix_seconds": int(start.timestamp()), "ended_unix_seconds": int(end.timestamp()) if end else 0,
    }  # fmt: skip


def _minutes(now: Any, middle: float) -> Any:
    last = int(now.timestamp()) // 60
    for minute in range(last - 24 * 60, last):
        # The Mac is asleep at night.
        if (minute // 60) % 24 in (1, 2, 3, 4):
            continue
        for target in ("Router", "Cloudflare", "Google"):
            yield _minute(target, minute, middle)


def _minute(target: str, minute: int, middle: float) -> dict[str, Any]:
    base = middle / 6 if target == "Router" else middle * (1.3 if target == "Google" else 1)
    wave = 1 + 0.4 * math.sin(minute / 90) + random.random() * 0.3
    is_bad = target != "Router" and minute % 500 < 12
    return {
        "target": target, "minute": minute, "milliseconds": round(base * wave * (4 if is_bad else 1), 1),
        "lost_percent": round(random.uniform(10, 45), 1) if is_bad else 0.0,
    }  # fmt: skip
