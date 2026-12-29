"""Claude and ChatGPT answer questions about many Macs without names and without the ability to change anything."""

import json
import re
from datetime import UTC, datetime, time, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import httpx
import pytest
from django.utils import timezone

from fleet import box, jobs, thinking
from fleet.hidden_names import HiddenNames
from fleet.models import Card, Company, Hour, Mac, Place, Problem, Repair, Rule

from .company import HOME, InventedCompany, InventedMac

pytestmark = pytest.mark.django_db(transaction=True)
NO_CONNECTION = 0
NO_ANSWER = "{} did not answer, but Deriba can examine the measurements of one Mac. Whose Mac has the problem?"


class InventedClaude:
    path, conversation = "/company/messages", "messages"

    def __init__(self):
        self.asked, self.answers, self.were_last, self.timeouts = [], [], [], []
        self.now, self.seconds_of_an_answer = 0, 1

    def post(self, address, content, timeout, **_):
        assert address.endswith(self.path)
        body = json.loads(content)
        self.asked.append(body[self.conversation])
        self.were_last.append(body["is_last"])
        self.timeouts.append(timeout.read)
        self.now += self.seconds_of_an_answer
        status, message, headers = self.answers.pop(0)
        if status == NO_CONNECTION:
            raise httpx.ConnectError("")
        return httpx.Response(status, json=message, headers=headers, request=httpx.Request("POST", address))

    def will_answer(self, message):
        self.answers.append((200, message, {"X-Cost-Microdollars": "1000"}))

    def will_fail(self, status, **headers):
        self.answers.append((status, {}, headers))

    def will_query(self, *queries):
        blocks = [
            {"type": "tool_use", "id": f"t{number}", "name": name, "input": values}
            for number, (name, values) in enumerate(queries)
        ]
        self.will_answer(
            {"stop_reason": "tool_use", "content": [{"type": "thinking", "thinking": "", "signature": "s"}, *blocks]}
        )

    def will_say(self, answer, order="", card=0, stop_reason="end_turn"):
        text = json.dumps({"answer": answer, "order": order, "card": card})
        self.will_answer({"stop_reason": stop_reason, "content": [{"type": "text", "text": text}]})

    def results(self):
        """The results of the last queries."""
        blocks = self.asked[-1][-1]["content"]
        return [block["content"] if block.get("is_error") else json.loads(block["content"]) for block in blocks]


class InventedChatGPT(InventedClaude):
    path, conversation = "/company/responses", "input"

    def will_query(self, *queries):
        calls = [
            {"type": "function_call", "id": f"fc_{number}", "call_id": f"t{number}", "name": name, "arguments": json.dumps(values)}
            for number, (name, values) in enumerate(queries)
        ]  # fmt: skip
        self.will_answer({"status": "completed", "output": [REASONING, *calls]})

    def will_say(self, answer, order="", card=0, status="completed"):
        text = json.dumps({"answer": answer, "order": order, "card": card})
        message = {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": text}]}
        self.will_answer({"status": status, "output": [REASONING, message]})


REASONING = {"type": "reasoning", "id": "rs_1", "summary": [], "encrypted_content": "e"}


def invent(monkeypatch, invented):
    monkeypatch.setattr(httpx, "post", invented.post)
    monkeypatch.setattr(thinking.time, "monotonic", lambda: invented.now)
    return invented


@pytest.fixture
def claude(monkeypatch, no_jobs):
    return invent(monkeypatch, InventedClaude())


@pytest.fixture
def chatgpt(monkeypatch, no_jobs, company):
    company.add_key("sk-proj-invented")
    return invent(monkeypatch, InventedChatGPT())


@pytest.fixture
def company(no_jobs):
    company = InventedCompany()
    company.add_key()
    company.add_macs(4)
    company.name_berlin()
    return company


def test_no_name_leaves_the_server(company, claude):
    claude.will_say("[Mac 2] is fine, and [office 1] too.")
    answer = company.ask("Is Person2 Smith slower than the rest of Berlin? Write to lena@example.com or 192.168.7.1")
    assert answer["text"] == "Person2 Smith is fine, and Berlin too."
    (messages,) = claude.asked
    sent = messages[0]["content"]
    assert json.loads(sent)["text"] == "Is [Mac 2] slower than the rest of [office 1]? Write to [address] or [address]"
    for secret in ("Smith", "Berlin", "example.com", "192.168", 'Mac 1"'):
        assert secret not in sent


def test_parts_of_names_and_former_people_stay_here_too(company, claude):
    InventedMac(company, 7, name="Al", person="Bo Lindqvist")
    gone = InventedMac(company, 8, name="Old one", person="Omar Okafor")
    company.client.delete(f"/api/macs/{gone.row_id()}")
    claude.will_say("Nobody.")
    company.ask("Was it LINDQVIST, Bo or Okafor? Al dente, al dente, and \u017fmith too")
    text = json.loads(claude.asked[0][0]["content"])["text"]
    assert text == (
        "Was it [Mac 5], [Mac 5] or [a removed Mac]? [Mac 5] dente, al dente, and "
        "[Mac 1] or [Mac 2] or [Mac 3] or [Mac 4] too"
    )


def test_the_queries_find_only_the_own_company(company, claude):
    other = InventedCompany("Other", "eve@example.com")
    other.add_macs(3, os_version="99")
    noon = 1_798_286_400
    problem = {
        "key": "p",
        "cause": "wifi",
        "started_unix_seconds": noon,
        "ended_unix_seconds": noon + 60,
    }
    repair = {
        "record": "r",
        "repair": "restart_wifi",
        "origin": "alone",
        "state": "done",
        "at_unix_seconds": noon,
        "seconds": 9,
    }
    mac = company.add_macs(1)[0]
    minutes = [{"target": "Router", "minute": noon // 60, "lost_percent": 50, "milliseconds": 4}]
    mac.contact(("name_server", "change_name_server"), problems=[problem], repairs=[repair], minutes=minutes)
    everything = {"office": "", "mac": ""}
    claude.will_query(
        ("count_macs", {"by": "state", "office": ""}),
        ("list_macs", {"state": "problem", "office": "[office 1]"}),
        ("count_problems", {"by": "cause", "days": 365, **everything}),
        ("count_repairs", {"by": "starter", "days": 365, "office": "[office 1]", "mac": "[Mac 1]"}),
        ("count_macs", {"by": "macos", "office": "[office 9]"}),
        ("measure", {"hours": 720, **everything}),
        ("count_problems", {"by": "hour", "days": 365, **everything}),
    )
    claude.will_say("Four Macs work.")
    assert company.ask("How are we?")["text"] == "Four Macs work."
    macs, listed, problems, repairs, unknown, measured, hours = claude.results()
    assert macs == {"works": 3, "name_server": 1}
    assert [row["mac"] for row in listed["rows"]] == ["[Mac 1]"]
    assert problems == [{"cause": "wifi", "problems": 1, "macs": 1}]
    assert repairs == [{"starter": "alone", "repairs": 1, "macs": 1}]
    assert (
        unknown
        == "There is no office with the name [office 9]. These exist: [office 1], an office without a name, home."
    )
    assert measured == "There are no measurements in this time."
    # Berlin is one hour ahead of UTC in winter.
    assert hours == [{"hour": "13", "problems": 1, "macs": 1}]
    # The thinking of the model must be sent back unchanged.
    assert claude.asked[-1][1]["content"][0]["signature"] == "s"


def test_claude_does_not_read_about_macs_without_a_seat(company, claude):
    macs = company.add_macs(4)
    macs[3].contact(("wifi", ""), problems=[{"key": "p", "cause": "wifi", "started_unix_seconds": 1_798_286_400}])
    with company.inside():
        Mac.objects.filter(id=macs[3].row().id).update(is_outside_plan=True)
    asked = {"days": 365, "office": ""}
    claude.will_query(
        ("count_macs", {"by": "state", "office": ""}),
        ("list_macs", {"state": "any", "office": ""}),
        ("count_problems", {"by": "cause", "mac": "", **asked}),
        ("count_problems", {"by": "cause", "mac": "[Mac 4]", **asked}),
    )
    claude.will_say("Three Macs work.")
    company.ask("How are we?")
    facts = json.loads(claude.asked[0][0]["content"])
    assert (facts["macs"], facts["problems_now"]) == ([{"office": "[office 1]", "macs": 3, "on_now": 3}], [])
    counted, listed, problems, refused = claude.results()
    assert (counted, listed["macs"], problems) == ({"works": 3}, 3, [])
    assert refused == "[Mac 4] does not have a seat, so its data is hidden."


def test_the_hours_of_a_mac_at_home_stay_there(company, claude):
    mac = company.add_macs(1)[0]
    mac.address = HOME
    mac.contact(problems=[{"key": "p", "cause": "wifi", "started_unix_seconds": 1_798_286_400, "is_private": True}])
    asked = {"days": 365, "office": "", "mac": "[Mac 1]"}
    claude.will_query(("count_problems", {"by": "hour", **asked}), ("count_problems", {"by": "day", **asked}))
    claude.will_say("On one day.")
    company.ask("When did it fail for them?")
    assert claude.results() == [[], [{"day": "2026-12-26", "problems": 1, "macs": 1}]]


def test_by_day_claude_gets_the_latest_days(company, claude):
    today = timezone.now().replace(hour=12)
    with company.inside():
        mac = Mac.objects.get(name="Mac 1")
        for days in range(100):
            at = today - timedelta(days=days)
            Problem.objects.create(company_id=company.id, mac=mac, key=f"{days}", cause="wifi", day=at.date())
            Repair.objects.create(company_id=company.id, mac=mac, record=f"{days}", repair="restart_wifi", origin="alone", state="done", at=at)  # fmt: skip
    asked = {"by": "day", "days": 365, "office": "", "mac": ""}
    claude.will_query(("count_problems", asked), ("count_repairs", asked))
    claude.will_say("Every day.")
    company.ask("How often?")
    latest = [f"{today - timedelta(days=days):%Y-%m-%d}" for days in range(59, -1, -1)]
    for rows in claude.results():
        assert [row["day"] for row in rows] == latest


def test_an_office_without_a_name_is_not_a_home(claude):
    company = InventedCompany()
    company.add_key()
    macs = company.add_macs(3)
    home = InventedMac(company, 9)
    home.address = HOME
    home.contact()
    macs[0].contact(("wifi", ""))
    with company.inside():
        for mac in Mac.objects.filter(name__in=["Mac 1", "Mac 9"]):
            Problem.objects.create(company_id=company.id, mac=mac, place=mac.place, key="p", cause="wifi", day=timezone.now().date())  # fmt: skip
    claude.will_query(
        ("count_macs", {"by": "office", "office": ""}),
        ("list_macs", {"state": "problem", "office": ""}),
        ("count_problems", {"by": "office", "days": 7, "office": "", "mac": ""}),
    )
    claude.will_say("It is the office.")
    company.ask("Who has a problem?")
    unnamed = "an office without a name"
    facts = json.loads(claude.asked[0][0]["content"])
    assert facts["macs"] == [
        {"office": unnamed, "macs": 3, "on_now": 3},
        {"office": "home", "macs": 1, "on_now": 1},
    ]
    counted, listed, problems = claude.results()
    assert counted == {unnamed: 3, "home": 1}
    assert [row["office"] for row in listed["rows"]] == [unnamed]
    assert sorted(row["office"] for row in problems) == [unnamed, "home"]


def test_an_order_is_only_a_button(company, claude):
    claude.will_say("Builders cut the line in [office 1].", order="pause [office 1] until monday")
    answer = company.ask("There are builders in the office")
    assert answer["choices"] == [
        {"label": "Pause Berlin until monday", "mac_id": None, "text": "pause Berlin until monday"}
    ]
    with company.inside():
        assert not Rule.objects.exists()
    company.ask(answer["choices"][0]["text"])
    with company.inside():
        assert Rule.objects.get().place == Place.objects.get(name="Berlin")


@pytest.mark.parametrize(
    "order", ["pause everything forever", "delete [Mac 1]", "pause [office 1] until monday; undo", "[office 1]"]
)
def test_an_unknown_order_is_no_button(company, claude, order):
    claude.will_say("Fine.", order=order)
    assert company.ask("What should I do?")["choices"] == []


def test_a_card_can_be_the_answer(company, claude):
    company.add_macs(1)[0].contact(("name_server", "change_name_server"))
    claude.will_say("One Mac needs another server.", card=1)
    assert company.ask("What is open?")["card"]["yes"]


@pytest.mark.parametrize("stop_reason", ["refusal", "max_tokens"])
def test_without_a_good_answer_the_fixed_words_work(company, claude, stop_reason):
    claude.will_say("Half an ans", stop_reason=stop_reason)
    assert company.ask("The internet is slow")["text"] == NO_ANSWER.format("Claude")


def test_an_answer_in_a_wrong_form_is_asked_for_once_more(company, claude):
    for _ in range(3):
        claude.will_say("Half an ans", stop_reason="schema_enforcement_failed")
    assert company.ask("The internet is slow")["text"] == NO_ANSWER.format("Claude")
    assert len(claude.asked) == 2
    assert claude.asked[0] == claude.asked[1]
    claude.answers.clear()
    claude.will_say("Half an ans", stop_reason="schema_enforcement_failed")
    claude.will_say("It is the provider.")
    assert company.ask("The internet is slow")["text"] == "It is the provider."


def test_the_text_of_a_model_that_refused_does_not_count(company, claude):
    whole = json.dumps({"answer": "It is the provider.", "order": "", "card": 0})
    content = [{"type": "text", "text": '{"answer": "It'}, {"type": "fallback"}, {"type": "text", "text": whole}]
    claude.will_answer({"stop_reason": "end_turn", "content": content})
    assert company.ask("The internet is slow")["text"] == "It is the provider."


def test_a_long_answer_arrives_completely(company, claude):
    claude.will_say(f"{'Yes. ' * 150}Call the provider.")
    assert company.ask("The internet is slow")["text"].endswith("Call the provider.")


def test_a_plain_complaint_and_an_order_cost_nothing(company, claude):
    assert company.ask("Zoom was bad at 3")["text"] == "Whose Mac has the problem?"
    assert company.ask("What did I allow?")["text"].startswith("Deriba ")
    assert claude.asked == []


def test_a_company_without_a_key_gets_the_fixed_words(company, claude):
    with company.inside():
        Company.objects.update(llm_key="")
    assert company.ask("The internet is slow")["text"] == "Whose Mac has the problem?"
    assert claude.asked == []


def test_claude_stops_after_a_few_queries(company, claude):
    for _ in range(thinking.MOST_REQUESTS - 1):
        claude.will_query(("count_macs", {"by": "model", "office": ""}))
    claude.will_say("It is the provider.")
    assert company.ask("The internet is slow")["text"] == "It is the provider."
    assert claude.were_last == [False] * (thinking.MOST_REQUESTS - 1) + [True]


def test_a_person_waits_at_most_45_seconds(company, claude):
    claude.seconds_of_an_answer = 13
    for _ in range(9):
        claude.will_query(("count_macs", {"by": "model", "office": ""}))
    assert company.ask("The internet is slow")["text"] == NO_ANSWER.format("Claude")
    assert claude.were_last == [False, False, True]
    assert claude.timeouts == [45, 32, 19]


def test_the_places_without_a_name_are_no_empty_result(claude):
    """Claude reads these names in the instructions. An empty result would mean that the location has no
    problems."""
    company = InventedCompany()
    company.add_key()
    company.add_macs(3)
    for number, address in ((8, HOME), (9, HOME)):
        mac = InventedMac(company, number)
        mac.address = address
        mac.contact()
    with company.inside():
        Mac.objects.filter(name="Mac 9").update(place=None)
        for mac in Mac.objects.all():
            Problem.objects.create(company_id=company.id, mac=mac, place=mac.place, key="p", cause="wifi", day=timezone.now().date())  # fmt: skip
    asked = {"by": "cause", "days": 7, "mac": ""}
    claude.will_query(
        ("count_problems", asked | {"office": "home"}),
        ("count_problems", asked | {"office": "an office without a name"}),
        ("count_problems", asked | {"office": "", "mac": "[Mac 6]"}),
    )
    claude.will_say("Two people at home and the office.")
    company.ask("Who has a problem?")
    home, unnamed, unknown = claude.results()
    assert home == [{"cause": "wifi", "problems": 2, "macs": 2}]
    assert unnamed == [{"cause": "wifi", "problems": 3, "macs": 3}]
    assert unknown == "There is no [Mac 6]. The Macs are [Mac 1] to [Mac 5]."


def test_the_measurements_reach_until_now(company, claude):
    """The table with hourly values is complete some minutes after each hour."""
    (mac,) = company.add_macs(1)
    hour = timezone.now().replace(minute=0, second=0, microsecond=0)
    minute = int(hour.timestamp()) // 60
    rows = [
        {"target": "Router", "minute": minute - before, "lost_percent": lost, "milliseconds": 4}
        for before, lost in ((0, 60), (1, 40), (59, 20), (61, 10))
    ]
    mac.contact(minutes=rows)
    jobs.keep_measurements.func()
    with company.inside():
        # The job ran shortly after the last hour began.
        Hour.objects.filter(at=hour).delete()
        Hour.objects.filter(at=hour - timedelta(hours=1)).update(lost_percent=0)
    claude.will_query(
        ("measure", {"hours": 3, "office": "[office 1]", "mac": ""}),
        ("measure", {"hours": 720, "office": "", "mac": ""}),
    )
    claude.will_say("Berlin loses more and more.")
    company.ask("Why is Berlin slow?")
    hours, days = claude.results()
    assert [row["lost_percent"] for row in hours["Router"]["times"].values()] == [10, 30, 60]
    assert sum(len(target["times"]) for target in days.values()) in (1, 2)


def test_a_slow_minute_does_not_change_the_time_of_an_hour(company, claude):
    """The graph and the table with hourly values contain the medians of the Macs."""
    macs = company.add_macs(2)
    minute = int(timezone.now().replace(minute=0, second=0, microsecond=0).timestamp()) // 60
    for mac, times in zip(macs, ([900, 10, 10], [100, 100, 100]), strict=True):
        rows = [
            {
                "target": "Google",
                "minute": minute + index,
                "lost_percent": 10 * mac.number,
                "milliseconds": milliseconds,
            }
            for index, milliseconds in enumerate(times)
        ]
        mac.contact(minutes=[*rows, {"target": "Offline", "minute": minute, "lost_percent": 100}])
    claude.will_query(("measure", {"hours": 24, "office": "[office 1]", "mac": ""}))
    claude.will_say("Berlin is fast.")
    company.ask("Is Berlin slow?")
    (found,) = claude.results()
    assert {target: (values["macs"], list(values["times"].values())) for target, values in found.items()} == {
        "Google": (2, [{"lost_percent": 15, "milliseconds": 55}]),
        "Offline": (2, [{"lost_percent": 100, "milliseconds": None}]),
    }


def test_a_problem_without_a_repair_gets_advice_once(company, claude):
    for mac in company.add_macs(4):
        mac.contact(("provider", ""))
    (card,) = [card for card in company.get("/api/now")["cards"] if card["kind"] == "problem"]
    claude.will_say("The provider of [office 1] has an outage. Call them, and use a phone as a hotspot until then.")
    jobs.advise(company.id, card["id"])
    jobs.advise(company.id, card["id"])
    assert len(claude.asked) == 1
    (card,) = [card for card in company.get("/api/now")["cards"] if card["kind"] == "problem"]
    assert card["text"] == "The provider of Berlin has an outage. Call them, and use a phone as a hotspot until then."


@pytest.mark.parametrize(("reason", "is_tried"), [("did_not_help", True), ("busy", False)])
def test_claude_hears_only_of_a_repair_that_a_mac_has_tried(company, claude, reason, is_tried):
    (mac,) = company.add_macs(1)
    mac.contact(("name_server", "change_name_server"))
    card = company.post(f"/api/macs/{mac.row_id()}/fix").json()["card"]["id"]
    (command,) = mac.contact(("name_server", "change_name_server"))["commands"]
    mac.contact(results=[{"command": command["id"], "state": "not_done", "reason": reason}])
    claude.will_say("Restart the DNS server.")
    jobs.advise.func(company.id, card)
    question = json.loads(claude.asked[0][0]["content"])["text"]
    assert ("Deriba tried to change the DNS server, and it did not help." in question) == is_tried


def open_problem(company, cause="provider"):
    """An office with a problem that Deriba cannot repair, after an earlier problem has ended."""
    macs = company.add_macs(4)
    for mac in macs:
        mac.contact((cause, ""))
    return next(card["id"] for card in company.get("/api/now")["cards"] if card["kind"] == "problem")


def test_a_problem_that_returns_keeps_its_advice(company, claude):
    claude.will_say("Call the provider.")
    jobs.advise.func(company.id, open_problem(company))
    second = open_problem(company)
    jobs.advise.func(company.id, second)
    assert company.get(f"/api/cards/{second}")["text"] == "Call the provider."
    assert len(claude.asked) == 1
    with company.inside():
        for card in Card.objects.filter(details__has_key="advised_at"):
            card.details["advised_at"] = (timezone.now() - timedelta(hours=25)).isoformat()
            card.save()
    claude.will_say("Call them again.")
    third = open_problem(company)
    jobs.advise.func(company.id, third)
    assert company.get(f"/api/cards/{third}")["text"] == "Call them again."


def test_a_question_without_an_answer_waits_an_hour(company, claude):
    claude.will_say("Half an ans", stop_reason="refusal")
    jobs.advise.func(company.id, open_problem(company))
    second = open_problem(company)
    jobs.advise.func(company.id, second)
    assert len(claude.asked) == 1
    assert "provider" in company.get(f"/api/cards/{second}")["text"]
    with company.inside():
        for card in Card.objects.filter(details__has_key="advised_at"):
            card.details["advised_at"] = (timezone.now() - timedelta(minutes=61)).isoformat()
            card.save()
    claude.will_say("Call the provider.")
    jobs.advise.func(company.id, open_problem(company))
    assert len(claude.asked) == 2


def retry_of(error):
    return jobs.advise.get_retry_exception(error, SimpleNamespace(attempts=0))


@pytest.mark.parametrize("status", [429, 500, 529, 504, NO_CONNECTION])
def test_an_advice_that_cost_nothing_gets_another_try(company, claude, status):
    card = open_problem(company)
    claude.will_fail(status)
    with pytest.raises(jobs.LaterError) as error:
        jobs.advise.func(company.id, card)
    assert retry_of(error.value)
    claude.will_say("Call the provider.")
    jobs.advise.func(company.id, card)
    assert company.get(f"/api/cards/{card}")["text"] == "Call the provider."


def test_an_advice_with_an_unknown_price_gets_no_other_try(company, claude):
    card = open_problem(company)
    claude.will_fail(504, **{"X-Cost-Unknown": "1"})
    jobs.advise.func(company.id, card)
    jobs.advise.func(company.id, card)
    assert len(claude.asked) == 1
    assert not retry_of(ValueError())


def test_an_advice_without_credit_gets_no_other_try(company, chatgpt):
    card = open_problem(company)
    chatgpt.answers.append((429, {"error": {"type": "insufficient_quota", "code": "credit_balance_exhausted"}}, {}))
    jobs.advise.func(company.id, card)
    jobs.advise.func(company.id, card)
    assert len(chatgpt.asked) == 1


def test_the_day_of_a_repair_is_the_day_of_the_company(company, claude):
    """Shortly after midnight in Berlin, the date in UTC is still yesterday."""
    berlin = ZoneInfo("Europe/Berlin")
    at = (timezone.now().astimezone(berlin) - timedelta(days=2)).replace(hour=0, minute=30)
    assert at.date() != at.astimezone(UTC).date()
    with company.inside():
        mac = Mac.objects.get(name="Mac 1")
        Repair.objects.create(company_id=company.id, mac=mac, record="1", repair="restart_wifi", origin="alone", state="done", at=at)  # fmt: skip
        noon = datetime.combine(at.date(), time(12), UTC)
        Repair.objects.create(company_id=company.id, mac=mac, record="2", repair="restart_wifi", origin="alone", state="done", at=noon, is_private=True)  # fmt: skip
    claude.will_query(("count_repairs", {"by": "day", "days": 7, "office": "", "mac": ""}))
    claude.will_say("Two repairs.")
    company.ask("How often?")
    assert claude.results() == [[{"day": f"{at:%Y-%m-%d}", "repairs": 2, "macs": 1}]]
    assert [line["day"] for line in company.get(f"/api/macs/{mac.id}")["log"]] == [f"{at:%Y-%m-%d}"] * 2


def test_a_complaint_shortly_after_midnight_means_the_day_of_the_company(company):
    """Only the day is known for problems at home."""
    berlin = ZoneInfo("Europe/Berlin")
    now = (timezone.now().astimezone(berlin) - timedelta(days=1)).replace(hour=0, minute=40)
    with company.inside():
        mac = Mac.objects.get(name="Mac 1")
        mac.place = Place.objects.create(company_id=company.id, kind="home")
        mac.save()
        Problem.objects.create(company_id=company.id, mac=mac, key="1", cause="wifi", day=now.date())
        found = box.problems_at(mac.company, now.astimezone(UTC))
        assert [problem.key for problem in found] == ["1"]


@pytest.mark.parametrize(
    "text",
    [
        "Mr. Weber is offline",
        "WEBER is offline",
        "Webers Mac is slow",
        "Weber's Mac is slow",
        "Ms. Schmidt has no internet",
        "Ms. Müller-Schmidt has no internet",
        "Lena cannot work",
        "karl.weber@x.example cannot work",
    ],
)
def test_no_part_of_a_name_leaves_the_server(text):
    company = InventedCompany()
    company.add_key()
    InventedMac(company, 1, name="MacBook of Karl", person="Karl Weber").contact()
    InventedMac(company, 2, name="ALMS-Air", person="Anna-Lena Müller-Schmidt").contact()
    with company.inside():
        covered = HiddenNames(Company.objects.get()).cover(text)
    assert not re.search("weber|schmidt|müller|lena|karl", covered, re.IGNORECASE), covered


def test_chatgpt_can_use_the_same_queries(company, chatgpt):
    chatgpt.will_query(
        ("count_macs", {"by": "state", "office": ""}), ("list_macs", {"state": "any", "office": "[office 9]"})
    )
    chatgpt.will_say("[Mac 2] works in [office 1].", order="pause [office 1] until monday")
    answer = company.ask("How is Berlin?")
    assert answer["text"] == "Person2 Smith works in Berlin."
    assert [choice["text"] for choice in answer["choices"]] == ["pause Berlin until monday"]
    first, second = chatgpt.asked
    assert json.loads(first[0]["content"])["text"] == "How is [office 1]?"
    # OpenAI requires its items without changes, and then one result for each query.
    assert second[: len(first) + 1] == [*first, REASONING]
    counted, unknown = second[-2:]
    assert counted == {"type": "function_call_output", "call_id": "t0", "output": '{"works": 4}'}
    assert unknown["output"].startswith("Error: There is no office with the name [office 9].")


def test_without_a_good_answer_of_chatgpt_the_fixed_words_work(company, chatgpt):
    refusal = {"type": "message", "role": "assistant", "content": [{"type": "refusal", "refusal": "No."}]}
    chatgpt.will_say("Half an ans", status="incomplete")
    chatgpt.will_answer({"status": "completed", "output": [REASONING, refusal]})
    chatgpt.will_answer({"status": "completed", "output": []})
    chatgpt.will_answer({"status": "failed", "output": [], "error": {"code": "server_error"}})
    for _ in range(4):
        assert company.ask("The internet is slow")["text"] == NO_ANSWER.format("ChatGPT")
    assert chatgpt.answers == []
