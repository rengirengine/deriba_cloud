"""Load test for a local server with many simulated Macs over HTTP.

    uv run python manage.py load --macs 500

The test simulates an office whose Macs all lose their DNS server simultaneously. They then report every 10
seconds, and all of them belong to one card.
"""

import asyncio
import statistics
import time
import uuid
from typing import Any

import httpx
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError, CommandParser


class Command(BaseCommand):
    help = "Measures a local server with many invented Macs"

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--macs", type=int, default=500)
        parser.add_argument("--seconds", type=int, default=30, help="duration of each part of the test")
        parser.add_argument("--url", default="http://127.0.0.1:8000")

    def handle(self, *_: Any, macs: int, seconds: int, url: str, **__: Any) -> None:
        if not settings.IS_LOCAL:
            raise CommandError("This command requires a local database.")
        from fleet.tests.company import InventedCompany

        company = InventedCompany(name="Load", email=f"load-{uuid.uuid4().hex[:8]}@example.com")
        try:
            asyncio.run(self._measure(company.code, macs, seconds, url))
        finally:
            with company.inside():
                from fleet.models import Company

                Company.objects.filter(id=company.id).delete()
            company.user.delete()

    async def _measure(self, code: str, macs: int, seconds: int, url: str) -> None:
        limits = httpx.Limits(max_connections=200, max_keepalive_connections=200)
        async with httpx.AsyncClient(base_url=url, timeout=30, limits=limits) as client:
            joined = await self._part(
                "The Macs join the company", [self._join(client, code, number) for number in range(macs)], 5
            )
            tokens = [response.json()["token"] for response in joined if response.status_code == 200]
            works, broken = None, {"cause": "name_server", "repair": "change_name_server"}
            for title, problem, pause in (
                ("All connections are working", works, 60),
                ("All Macs have a problem", broken, 10),
            ):
                contacts = [
                    self._contact(client, token, problem) for _ in range(max(seconds // pause, 1)) for token in tokens
                ]
                await self._part(title, contacts, max(seconds // pause, 1) * pause)
            await self._part(
                "The Macs report without a pause", [self._contact(client, token, broken) for token in tokens * 4], 0
            )

    async def _part(self, title: str, requests: list[Any], seconds: float) -> list[httpx.Response]:
        """Distributes the requests evenly, as real Macs do."""
        times: list[float] = []

        async def one(number: int, request: Any) -> httpx.Response | None:
            await asyncio.sleep(seconds * number / len(requests))
            start = time.perf_counter()
            try:
                return await request
            except httpx.HTTPError as error:
                self.stderr.write(f"{type(error).__name__}")
                return None
            finally:
                times.append((time.perf_counter() - start) * 1000)

        start = time.perf_counter()
        answers = await asyncio.gather(*(one(number, request) for number, request in enumerate(requests)))
        rate = len(requests) / (time.perf_counter() - start)
        wrong = sum(answer is None or answer.status_code != 200 for answer in answers)
        slowest = statistics.quantiles(times, n=100)
        self.stdout.write(
            f"{title}: {len(requests)} requests, {rate:.0f} per second, {wrong} errors, "
            f"half in {statistics.median(times):.0f} ms, 95 percent in {slowest[94]:.0f} ms, 99 percent in {slowest[98]:.0f} ms"
        )
        return [answer for answer in answers if answer is not None]

    async def _join(self, client: httpx.AsyncClient, code: str, number: int) -> httpx.Response:
        computer = {"name": f"Mac {number}", "person": f"Person{number} Smith"}
        return await client.post("/mac/join", json={"code": code, "machine": f"{number:032x}", "computer": computer})

    async def _contact(self, client: httpx.AsyncClient, token: str, problem: dict[str, str] | None) -> httpx.Response:
        minute = int(time.time()) // 60 - 1
        minutes = [
            {"target": target, "minute": minute, "milliseconds": 12.0, "lost_percent": 0.0}
            for target in ("Router", "Cloudflare", "Google")
        ]
        body = {"computer": {"name": "Mac"}, "minutes": minutes} | ({"problem": problem} if problem else {})
        return await client.post("/mac/contact", json=body, headers={"Authorization": f"Bearer {token}"})
