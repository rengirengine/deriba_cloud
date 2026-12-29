"""Requests to Claude or ChatGPT with the API key of a company, up to the monthly limit of the company.

The service in assistant/ sends the requests to Anthropic or OpenAI. This file checks who may ask and adds up
the costs. Before a request, it reserves the highest possible price, so that simultaneous requests
cannot exceed the limit together. If there is no answer, the Mac chooses the repair without it.
"""

import json
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

import httpx
from django.conf import settings
from django.db import connection
from django.db.models import F
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from . import jobs, tenancy
from .contact import Token
from .models import Company, Cost, LLMService, Mac, Place
from .secret_text import decrypt

MICRODOLLARS_PER_CENT = 10_000
# A question can need up to five requests.
REQUESTS_OF_A_MAC_PER_DAY = 100
# The Macs of an office often have the same problem at the same time. One answer is enough for them.
TIME_BETWEEN_AUTOMATIC_QUESTIONS = timedelta(minutes=2)
# A question with the measurements of a Mac is about 20,000 bytes long.
MOST_BYTES = 200_000
# For the estimate of the price before the answer. The service adds its own instructions
# (assistant/deriba_assistant/company.py).
BYTES_OF_A_TOKEN = 2
TOKENS_OF_THE_SERVICE = 5_000
# The assistant service waits 60 seconds for an answer and can need some time to start. With a shorter timeout,
# the server would lose answers that the company has to pay.
SECONDS_OF_THE_SERVICE = 100
# These are the numbers of Claude. ChatGPT may write twice as many tokens for half of the price.
MOST_TOKENS_OF_AN_ANSWER = 8_000
MICRODOLLARS_OF_INPUT, MICRODOLLARS_OF_OUTPUT = 5, 20


# The error codes of Anthropic and OpenAI for missing credit and for limits of the account. The status is 429, as
# for too many requests, but another attempt does not help. The Macs have the same list
# (deriba_cli/go/internal/assistant/service.go).
CODES_OF_THE_ACCOUNT = {
    "enforced_spend_limit_reached",
    "credit_balance_exhausted", "organization_spend_limit_exceeded", "project_spend_limit_exceeded",
    "api_key_spend_limit_exceeded", "organization_usage_limit_exceeded",
}  # fmt: skip

# The paths of the assistant service.
PATHS = {LLMService.CLAUDE: "/mac/messages", LLMService.CHATGPT: "/mac/responses"}


class NoAnswerError(Exception):
    """The request is refused or failed. The Mac writes the text into its log."""

    def __init__(self, status: int, kind: str, message: str) -> None:
        super().__init__(message)
        self.status, self.kind = status, kind


class BusyError(NoAnswerError, jobs.LaterError):
    """The request did not cost anything and can succeed later."""


@dataclass(frozen=True)
class Payer:
    company_id: int
    key: str
    service: LLMService

    def limit_reached(self) -> NoAnswerError:
        message = (
            f"Your company has reached its monthly limit for {self.service.label}. An owner can raise the limit in the "
            "dashboard, under Settings."
        )
        return NoAnswerError(402, "billing_error", message)


def service_of(key: str) -> LLMService | None:
    """The same rule as in deriba_cli/go/internal/assistant/service.go. The keys of OpenAI begin for example with
    sk-proj-."""
    if key.startswith("sk-ant-"):
        return LLMService.CLAUDE
    return LLMService.CHATGPT if key.startswith("sk-") else None


def payer_of(company: Company) -> Payer:
    if not company.llm_key:
        # The Mac asks until the next reply of contact.py. With 402, it would mention the spending limit.
        message = (
            "Your company has not added an API key for Claude or ChatGPT. An owner can add a key in the dashboard, "
            "under Settings."
        )
        raise NoAnswerError(409, "invalid_request_error", message)
    payer = Payer(company.id, decrypt(company.llm_key), LLMService(company.llm_service))
    month = timezone.now().date().replace(day=1)
    cost = Cost.objects.filter(company=company, month=month).first() or Cost()
    # Reservations are much higher than the real costs, so they do not count here.
    spent = cost.microdollars - cost.reserved_microdollars
    if spent >= company.monthly_limit_cents * MICRODOLLARS_PER_CENT:
        raise payer.limit_reached()
    return payer


def has_payer(company: Company) -> bool:
    try:
        payer_of(company)
    except NoAnswerError:
        return False
    return True


def ask(payer: Payer, path: str, body: Any, seconds: float = SECONDS_OF_THE_SERVICE) -> httpx.Response:
    """Sends the request to the service and stores the cost. Do not call it in a transaction."""
    content = json.dumps(body).encode()
    if len(content) > MOST_BYTES:
        message = f"The request exceeds the limit of {MOST_BYTES // 1000} KB. Ask a shorter or more specific question."
        raise NoAnswerError(413, "request_too_large", message)
    reserved = _reserve(payer, len(content))
    headers = {
        "Authorization": f"Bearer {settings.ASSISTANT_SECRET}",
        "X-LLM-Key": payer.key,
        "Content-Type": "application/json",
    }
    # Otherwise Django keeps the connection until the end of the request. A few slow answers would
    # then use all connections of the process, and the server could not process reports of Macs.
    connection.close()
    try:
        response = httpx.post(
            f"{settings.ASSISTANT_URL}{path}",
            content=content,
            headers=headers,
            timeout=httpx.Timeout(seconds, connect=3),
        )
    except (httpx.ConnectError, httpx.ConnectTimeout) as error:
        _settle(payer, reserved, 0)
        message = f"{payer.service.label} is not reachable at the moment. Try again in a minute."
        raise BusyError(504, "api_error", message) from error
    except httpx.HTTPError as error:
        # The model may have answered, and the price is unknown. The full reservation counts as the cost.
        _settle(payer, reserved, reserved.microdollars)
        message = f"{payer.service.label} did not answer. Ask the question again."
        raise NoAnswerError(504, "api_error", message) from error
    except BaseException:
        # The request was not sent. Without this, the reservation would count until the end of the month.
        _settle(payer, reserved, 0)
        raise
    unknown = reserved.microdollars if response.headers.get("X-Cost-Unknown") else 0
    _settle(payer, reserved, int(response.headers.get("X-Cost-Microdollars", unknown)))
    return response


@dataclass(frozen=True)
class Reservation:
    cost_id: int
    microdollars: int


def _reserve(payer: Payer, size: int) -> Reservation:
    """The queries contain the conditions, so simultaneous requests see the reservations of each other."""
    tokens = size // BYTES_OF_A_TOKEN + TOKENS_OF_THE_SERVICE
    price = tokens * MICRODOLLARS_OF_INPUT + MOST_TOKENS_OF_AN_ANSWER * MICRODOLLARS_OF_OUTPUT
    month = timezone.now().date().replace(day=1)
    with tenancy.of_companies([payer.company_id]):
        company = Company.objects.filter(id=payer.company_id)
        limit = company.values_list("monthly_limit_cents", flat=True).get() * MICRODOLLARS_PER_CENT
        row, _ = Cost.objects.get_or_create(company_id=payer.company_id, month=month)
        cost = Cost.objects.filter(id=row.id)
        is_reserved = cost.filter(microdollars__lt=limit).update(
            microdollars=F("microdollars") + price, reserved_microdollars=F("reserved_microdollars") + price
        )
        if not is_reserved:
            if cost.filter(microdollars__lt=limit + F("reserved_microdollars")).exists():
                message = f"Too many Macs are asking {payer.service.label} at the same time. Try again in a minute."
                raise BusyError(429, "rate_limit_error", message)
            raise payer.limit_reached()
    return Reservation(row.id, price)


def _settle(payer: Payer, reserved: Reservation, microdollars: int) -> None:
    """Replaces the reservation with the real cost."""
    with tenancy.of_companies([payer.company_id]):
        cost = Cost.objects.filter(id=reserved.cost_id)
        cost.update(
            microdollars=F("microdollars") + microdollars - reserved.microdollars,
            reserved_microdollars=F("reserved_microdollars") - reserved.microdollars,
        )
        if not microdollars:
            return
        row, company = cost.get(), Company.objects.get(id=payer.company_id)
        spent = row.microdollars - row.reserved_microdollars
        # The condition limit_told_at=None lets one of several simultaneous requests send the message.
        if spent >= company.monthly_limit_cents * MICRODOLLARS_PER_CENT and cost.filter(limit_told_at=None).update(
            limit_told_at=timezone.now()
        ):
            jobs.send_limit.defer(company_id=payer.company_id)


def is_about_account(response: httpx.Response) -> bool:
    """Whether the account of the company at Anthropic or OpenAI does not have credit or has reached a limit."""
    if response.status_code != 429:
        return response.status_code == 402
    try:
        error = response.json()["error"]
        codes = {error.get("code"), (error.get("details") or {}).get("error_code")}
    except (ValueError, KeyError, TypeError, AttributeError):
        return False
    return error.get("type") == "insufficient_quota" or not CODES_OF_THE_ACCOUNT.isdisjoint(codes)


def _admit(company_id: int, mac_id: int, service: LLMService, is_automatic: bool) -> Payer:
    now = timezone.now()
    with tenancy.of_companies([company_id]):
        mac = Mac.objects.select_for_update().get(id=mac_id)
        requests = mac.llm_requests + 1 if mac.llm_day == now.date() else 1
        if requests > REQUESTS_OF_A_MAC_PER_DAY:
            message = (
                f"This Mac has reached the limit of {REQUESTS_OF_A_MAC_PER_DAY} requests to Claude or ChatGPT per day. "
                "Try again tomorrow."
            )
            raise NoAnswerError(429, "rate_limit_error", message)
        payer = payer_of(Company.objects.get(id=company_id))
        if payer.service != service:
            # The next reply of contact.py tells the Mac the new service.
            message = (
                f"Your company now uses {payer.service.label} instead of {service.label}. Ask the question again in a "
                "minute."
            )
            raise NoAnswerError(409, "invalid_request_error", message)
        if is_automatic and mac.place_id:
            free = Place.objects.filter(id=mac.place_id).exclude(
                llm_asked_at__gt=now - TIME_BETWEEN_AUTOMATIC_QUESTIONS
            )
            if not free.update(llm_asked_at=now):
                minutes = TIME_BETWEEN_AUTOMATIC_QUESTIONS // timedelta(minutes=1)
                message = f"Another Mac in this network asked {service.label} less than {minutes} minutes ago."
                raise NoAnswerError(429, "rate_limit_error", message)
        mac.llm_day, mac.llm_requests = now.date(), requests
        mac.save(update_fields=["llm_day", "llm_requests"])
        return payer


@csrf_exempt
@require_POST
def for_mac(request: HttpRequest, service: LLMService) -> HttpResponse:
    """Accepts the same requests as the APIs of Anthropic and OpenAI, so that the Mac can use the same code with
    its own key."""
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    found = Token().authenticate(request, token) if scheme.lower() == "bearer" and token else None
    if found is None:
        return _error(NoAnswerError(401, "authentication_error", "This Mac is not connected to a company."))
    try:
        body = json.loads(request.body)
    except ValueError:
        return _error(NoAnswerError(400, "invalid_request_error", "The request is not valid JSON."))
    try:
        company_id, mac_id, _ = found
        payer = _admit(company_id, mac_id, service, is_automatic=request.headers.get("X-Deriba-Automatic") == "1")
        response = ask(payer, PATHS[service], body)
    except NoAnswerError as error:
        return _error(error)
    if response.status_code == 401:
        # The original text can contain a part of the key.
        message = (
            f"{service.label} rejected the API key of your company. An owner can enter a new key in the dashboard, "
            "under Settings."
        )
        return _error(NoAnswerError(502, "api_error", message))
    if is_about_account(response):
        message = (
            f"Your company does not have any credit for {service.label}, or its account has reached a spending or usage "
            "limit."
        )
        return _error(NoAnswerError(502, "api_error", message))
    # With 401 or 403, the Mac would assume that its own token is wrong.
    status = 502 if response.status_code == 403 else response.status_code
    # The company may have paid for this answer, and a second attempt could cost the same again.
    headers = {"X-Should-Retry": "false"} if "X-Cost-Unknown" in response.headers else {}
    return HttpResponse(response.content, status=status, headers=headers, content_type="application/json")


def _error(error: NoAnswerError) -> JsonResponse:
    body = {"type": "error", "error": {"type": error.kind, "message": str(error)}}
    # Another attempt of the client library would fail for the same reason.
    return JsonResponse(body, status=error.status, headers={"X-Should-Retry": "false"})
