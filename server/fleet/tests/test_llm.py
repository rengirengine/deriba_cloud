"""The API key of a company stays on the server, and the costs stay below the limit."""

import json
import threading
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from django.db import connection
from django.utils import timezone
from procrastinate.contrib.django.models import ProcrastinateJob

from fleet import limits
from fleet.models import Company, Cost, User

from .company import InventedCompany

pytestmark = pytest.mark.django_db(transaction=True)
KEY = "sk-ant-key-of-the-company"
KEY_OF_CHATGPT = "sk-proj-key-of-the-company"


@pytest.fixture
def company(no_jobs):
    return InventedCompany()


@pytest.fixture
def asked(monkeypatch):
    """The requests to the assistant service."""
    requests = []

    def post(address, headers, **_):
        requests.append((address, headers["X-LLM-Key"]))
        return httpx.Response(
            200, json={"id": "msg_1"}, headers={"X-Cost-Microdollars": "40000"}, request=httpx.Request("POST", address)
        )

    monkeypatch.setattr(httpx, "post", post)
    return requests


def ask(mac, path="claude/v1/messages?beta=true", **headers):
    return mac.client.post(
        f"/mac/{path}",
        "{}",
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {mac.token}",
        **headers,
    )


def set_key(company, dollars=20.0):
    company.sign_in_again()
    changes = {"llm_key": KEY, "monthly_limit_dollars": dollars}
    assert company.post("/api/settings", changes).status_code == 200


def test_the_company_pays_until_its_limit(company, asked):
    set_key(company, dollars=0.1)
    (mac,) = company.add_macs(1)
    assert [ask(mac).status_code for _ in range(5)] == [200, 200, 200, 402, 402]
    assert asked == [("http://127.0.0.1:8001/mac/messages", KEY)] * 3
    assert KEY not in json.dumps(company.get("/api/settings"))
    assert company.get("/api/settings")["llm"]["used_dollars"] == 0.12
    with company.inside():
        assert KEY not in Company.objects.get().llm_key
    assert ProcrastinateJob.objects.filter(task_name__endswith="send_limit").count() == 1


def test_without_a_key_nobody_can_ask(company, asked):
    (mac,) = company.add_macs(1)
    refused = ask(mac)
    assert (refused.status_code, asked) == (409, [])
    assert refused.json()["error"]["message"] == (
        "Your company has not added an API key for Claude or ChatGPT. An owner can add a key in the dashboard, under "
        "Settings."
    )
    company.sign_in_again()
    company.post("/api/settings", {"llm_key": KEY})
    assert ask(mac).status_code == 200
    company.post("/api/settings", {"llm_key": ""})
    assert ask(mac).status_code == 409


def test_the_company_chooses_chatgpt_with_its_key(company, asked):
    """The Mac learns the service with its next report."""
    set_key(company)
    (mac,) = company.add_macs(1)
    assert mac.contact()["service"] == company.get("/api/settings")["llm"]["service"] == "claude"
    company.post("/api/settings", {"llm_key": KEY_OF_CHATGPT})
    refused = ask(mac)
    assert (refused.status_code, refused.headers["X-Should-Retry"]) == (409, "false")
    assert refused.json()["error"]["message"] == (
        "Your company now uses ChatGPT instead of Claude. Ask the question again in a minute."
    )
    assert mac.contact()["service"] == company.get("/api/settings")["llm"]["service"] == "chatgpt"
    assert ask(mac, "chatgpt/v1/responses").status_code == 200
    assert asked == [("http://127.0.0.1:8001/mac/responses", KEY_OF_CHATGPT)]
    company.post("/api/settings", {"llm_key": ""})
    assert mac.contact()["service"] == company.get("/api/settings")["llm"]["service"] == ""
    said = [entry["text"] for entry in company.get("/api/team")["activity"]]
    assert said[:3] == [
        "Deleted the API key for ChatGPT.",
        "Saved an API key for ChatGPT.",
        "Changed the monthly limit for Claude or ChatGPT to $20.00.",
    ]


def test_a_mac_does_not_see_a_part_of_a_wrong_key(company, monkeypatch):
    set_key(company)
    company.post("/api/settings", {"llm_key": KEY_OF_CHATGPT})
    (mac,) = company.add_macs(1)
    refusal = {"error": {"message": "Incorrect API key provided: sk-proj-****pany"}}
    monkeypatch.setattr(httpx, "post", lambda *_, **__: httpx.Response(401, json=refusal))
    refused = ask(mac, "chatgpt/v1/responses")
    assert refused.status_code == 502
    assert refused.json()["error"]["message"] == (
        "ChatGPT rejected the API key of your company. An owner can enter a new key in the dashboard, under Settings."
    )


@pytest.mark.parametrize("key", ["sk-ant-a\u200bb", "sk-ant-a\u2026", "sk-ant-a b", "sk-ant-a\nb", "key", " "])
def test_the_settings_refuse_an_invalid_key(company, key):
    company.sign_in_again()
    assert company.post("/api/settings", {"llm_key": key}).status_code == 422
    assert company.post("/api/settings", {"llm_key": f" {KEY}\n"}).status_code == 200


def test_a_request_that_was_not_sent_costs_nothing(company, asked, monkeypatch):
    """The reservations would otherwise block Claude until the end of the month."""
    set_key(company)
    (mac,) = company.add_macs(1)

    def fail(*_, **__):
        raise ValueError("The header is invalid.")

    with monkeypatch.context() as broken:
        broken.setattr(httpx, "post", fail)
        with pytest.raises(ValueError, match="The header is invalid"):
            ask(mac)
    with company.inside():
        assert Cost.objects.values_list("microdollars", "reserved_microdollars").get() == (0, 0)
    assert ask(mac).status_code == 200


def test_the_owners_hear_again_after_a_new_limit(company, asked):
    set_key(company, dollars=0.08)
    (mac,) = company.add_macs(1)
    told = ProcrastinateJob.objects.filter(task_name__endswith="send_limit")
    assert [ask(mac).status_code for _ in range(3)] == [200, 200, 402]
    assert told.count() == 1
    company.post("/api/settings", {"monthly_limit_dollars": 0.12})
    assert [ask(mac).status_code for _ in range(2)] == [200, 402]
    assert told.count() == 2


def test_a_waiting_question_needs_no_connection(company, monkeypatch):
    """Six slow answers must not block the reports of the Macs."""
    set_key(company)
    (mac,) = company.add_macs(1)
    connections = []

    def post(address, **_):
        connections.append(connection.connection)
        return httpx.Response(
            200, json={}, headers={"X-Cost-Microdollars": "1"}, request=httpx.Request("POST", address)
        )

    monkeypatch.setattr(httpx, "post", post)
    assert ask(mac).status_code == 200
    company.ask("Is Berlin slower than Munich?")
    assert connections == [None, None]


def test_an_office_asks_once(company, asked):
    set_key(company)
    macs = company.add_macs(4)
    first, *others = [ask(mac, HTTP_X_DERIBA_AUTOMATIC="1") for mac in macs]
    assert [first.status_code, *(other.status_code for other in others)] == [200, 429, 429, 429]
    assert others[0].json()["error"]["message"] == "Another Mac in this network asked Claude less than 2 minutes ago."
    # Questions from users always receive an answer.
    assert ask(macs[1]).status_code == 200


def test_many_requests_at_once_do_not_pass_the_limit(company, monkeypatch):
    """40 simultaneous requests must not exceed the limit, although their costs are known only afterwards."""
    set_key(company, dollars=0.3)
    macs = company.add_macs(8)
    everybody_asked, refused = threading.Event(), []

    def post(address, **_):
        # The accepted requests wait here until all others are refused.
        assert everybody_asked.wait(20)
        return httpx.Response(200, json={}, headers={"X-Cost-Microdollars": "20000"})

    monkeypatch.setattr(httpx, "post", post)

    def one(mac):
        try:
            status = ask(mac).status_code
        finally:
            connection.close()
        # The reservations reach the limit, but the real costs do not.
        if status == 429:
            refused.append(mac)
            if len(refused) == 6:
                everybody_asked.set()
        return status

    with ThreadPoolExecutor(8) as pool:
        assert sorted(pool.map(one, macs)) == [200, 200, *[429] * 6]
    with company.inside():
        cost = Cost.objects.get()
        assert (cost.microdollars, cost.reserved_microdollars) == (40_000, 0)


@pytest.mark.parametrize(
    ("problem", "is_paid"), [(httpx.ReadTimeout("slow"), True), (httpx.ConnectError("away"), False)]
)
def test_an_answer_that_nobody_read_costs_too(company, monkeypatch, problem, is_paid):
    set_key(company)
    (mac,) = company.add_macs(1)

    def post(*_, **__):
        raise problem

    monkeypatch.setattr(httpx, "post", post)
    assert ask(mac).status_code == 504
    with company.inside():
        assert (Cost.objects.get().microdollars > 0) == is_paid


def test_a_person_can_create_a_limited_number_of_companies(company):
    assert company.post("/api/companies?name=Second").status_code == 200
    User.objects.update(created_companies=limits.MOST_COMPANIES)
    assert company.post("/api/companies?name=Third").status_code == 429


def test_strangers_do_not_get_in(company, asked):
    (mac,) = company.add_macs(1)
    mac.token = "wrong"
    assert ask(mac).status_code == 401
    assert asked == []


def test_open_reservations_do_not_use_up_the_budget(company, monkeypatch):
    """Two Macs ask at the same time near the limit. The owners must receive one message, after the real costs
    are known."""
    set_key(company)
    slow, quick = company.add_macs(2)
    with company.inside():
        month = timezone.now().date().replace(day=1)
        Cost.objects.create(company_id=company.id, month=month, microdollars=19_900_000)
    has_begun, may_end = threading.Event(), threading.Event()

    def post(address, **_):
        if not has_begun.is_set():
            has_begun.set()
            assert may_end.wait(20)
        return httpx.Response(200, json={}, headers={"X-Cost-Microdollars": "10000"})

    monkeypatch.setattr(httpx, "post", post)

    def ask_slowly():
        try:
            return ask(slow).status_code
        finally:
            connection.close()

    def told():
        return ProcrastinateJob.objects.filter(task_name__endswith="send_limit").count()

    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(ask_slowly)
        assert has_begun.wait(20)
        # The reservation of the first question reaches the limit, but its real cost does not.
        refused = ask(quick)
        assert (refused.status_code, told()) == (429, 0)
        assert "at the same time" in refused.json()["error"]["message"]
        assert company.get("/api/settings")["llm"]["used_dollars"] == 19.9
        may_end.set()
        assert first.result() == 200
    assert (ask(quick).status_code, told()) == (200, 0)
    with company.inside():
        assert Cost.objects.get().reserved_microdollars == 0
        Cost.objects.update(microdollars=19_995_000)
    assert (ask(quick).status_code, told()) == (200, 1)
    refused = ask(quick)
    assert (refused.status_code, told()) == (402, 1)
    assert "monthly limit" in refused.json()["error"]["message"]


ERRORS_ABOUT_THE_ACCOUNT = [
    (402, {"type": "billing_error"}),
    (429, {"type": "rate_limit_error", "details": {"error_code": "enforced_spend_limit_reached"}}),
    (429, {"type": "insufficient_quota", "code": "insufficient_quota"}),
    (429, {"type": None, "code": "credit_balance_exhausted"}),
]


@pytest.mark.parametrize(
    ("status", "error", "headers", "expected"),
    [
        *[(status, error, {}, (502, "false")) for status, error in ERRORS_ABOUT_THE_ACCOUNT],
        # The company may have paid for the answer, so the Mac must not ask again.
        (504, {"type": "api_error"}, {"X-Cost-Unknown": "1"}, (504, "false")),
        (429, {"type": "rate_limit_error", "details": None}, {}, (429, None)),
        (429, {"code": "rate_limit_exceeded"}, {}, (429, None)),
        (500, {"type": "api_error"}, {}, (500, None)),
    ],
)
def test_a_mac_repeats_only_questions_that_can_succeed(company, monkeypatch, status, error, headers, expected):
    set_key(company)
    (mac,) = company.add_macs(1)
    answer = httpx.Response(status, json={"error": error}, headers=headers, request=httpx.Request("POST", "http://x"))
    monkeypatch.setattr(httpx, "post", lambda *_, **__: answer)
    refused = ask(mac)
    assert (refused.status_code, refused.headers.get("X-Should-Retry")) == expected
