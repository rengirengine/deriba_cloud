"""A local replacement for Paddle."""

import hashlib
import hmac
import json
import re
from datetime import datetime, timedelta
from typing import Any

import httpx
from django.test import Client
from django.utils import timezone

from fleet.models import AlphaEnd

SECRET = "pdl_ntfset_invented"
PRICES = {"personal": "pri_personal", "seat": "pri_seat"}


class InventedPaddle:
    def __init__(self, settings: Any, monkeypatch: Any) -> None:
        settings.IS_BILLING_ON = True
        settings.PADDLE_TOKEN = "test_invented"
        settings.PADDLE_API_KEY = "key of the api"
        settings.PADDLE_WEBHOOK_SECRET = SECRET
        settings.PADDLE_PRICES = PRICES
        AlphaEnd.objects.create(at=timezone.now() - timedelta(days=100))
        # The requests of the server and the prepared answers.
        self.asked: list[tuple[str, str, Any]] = []
        self.status = 200
        self.error = "forbidden"
        # The states of subscriptions and payments.
        self.subscriptions: dict[str, str] = {}
        self.payments: dict[str, str] = {}
        monkeypatch.setattr(httpx, "request", self._answer)

    def _answer(self, method: str, address: str, *, json: Any, headers: dict[str, str], timeout: int) -> httpx.Response:
        assert headers == {"Authorization": "Bearer key of the api", "Paddle-Version": "1"}
        path = address.removeprefix("https://sandbox-api.paddle.com")
        self.asked.append((method, path, json))
        if self.status == 0:
            raise httpx.ConnectTimeout("no answer")
        if self.status >= 300:
            return httpx.Response(self.status, json={"error": {"code": self.error}})
        if path.startswith("/transactions"):
            number = path.removeprefix("/transactions").strip("/") or f"txn_{len(self.payments) + 1}"
            data: dict[str, Any] = {
                "id": number, "status": self.payments.setdefault(number, "draft"),
                "checkout": {"url": f"https://deriba.example/buy/?_ptxn={number}"},
            }  # fmt: skip
        elif path.endswith("/portal-sessions"):
            data = {"urls": {"general": {"overview": "https://customer-portal.paddle.com/cpl_1"}}}
        elif path.startswith("/subscriptions/"):
            _, _, number, *action = path.split("/")
            if action == ["cancel"]:
                self.subscriptions[number] = "canceled"
            data = {"id": number, "status": self.subscriptions.get(number, "active")}
        else:
            data = {"id": re.sub(r".*/", "", path), "email": "Anna@Example.com"}
        return httpx.Response(200, json={"data": data})


def send(event: dict[str, Any], *, header: str = "", secret: str = SECRET, age: int = 0) -> int:
    body = json.dumps(event)
    at = int(timezone.now().timestamp()) - age
    signature = hmac.new(secret.encode(), f"{at}:{body}".encode(), hashlib.sha256).hexdigest()
    header = header.format(at=at, signature=signature) or f"ts={at};h1={signature}"
    answer = Client().post("/paddle", body, content_type="application/json", headers={"Paddle-Signature": header})
    return answer.status_code


def event_of(kind: str, at: datetime | None = None, **data: Any) -> dict[str, Any]:
    at = at or timezone.now()
    return {
        "event_id": "evt_1",
        "event_type": kind,
        "occurred_at": at.isoformat(),
        "notification_id": "ntf_1",
        "data": data,
    }


def of_subscription(
    company: Any, at: datetime | None = None, *, seats: int = 25, price: str = "pri_seat", **values: Any
) -> dict[str, Any]:
    """An event with the fields from the examples in Paddle's documentation."""
    data = {
        "id": "sub_1", "status": "active", "customer_id": "ctm_1", "custom_data": {"company": company},
        "items": [{"price": {"id": price}, "quantity": seats}], "scheduled_change": None, "canceled_at": None,
        "next_billed_at": "2027-02-01T10:18:47.635628Z",
    }  # fmt: skip
    return event_of("subscription.updated", at, **(data | values))
