"""The text field understands short instructions and questions, also without a language model."""

from datetime import UTC, datetime, timedelta

import pytest
from django.utils import timezone

from fleet import box
from fleet.models import Company, Mac, Minute, Place, Problem, Rule

from .company import HOME, InventedCompany, InventedMac

pytestmark = pytest.mark.django_db(transaction=True)
# Wednesday, 16:30 in Berlin.
NOW = datetime(2026, 12, 30, 15, 30, tzinfo=UTC)


@pytest.fixture
def company():
    company = InventedCompany()
    company.add_macs(3)
    company.name_berlin()
    return company


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("pause berlin until monday", "Monday 07:00"),
        ("pause until wednesday", "Wednesday 07:00"),
        ("pause until 18:00", "Wednesday 18:00"),
        ("pause until 9", "Thursday 09:00"),
        ("pause until 6 pm", "Wednesday 18:00"),
        ("pause until 5", "Wednesday 17:00"),
        ("pause until 4", "Thursday 04:00"),
        ("pause until 05:00", "Thursday 05:00"),
        ("pause until friday at 5", "Friday 17:00"),
        ("pause until tomorrow at 5:30", "Thursday 17:30"),
        ("pause for 2 hours", "Wednesday 18:30"),
        ("pause until tomorrow", "Thursday 07:00"),
        ("pause until tomorrow at 9", "Thursday 09:00"),
        ("pause until next friday, 14:30", "Friday 14:30"),
        ("pause until 12 pm", "Thursday 12:00"),
        ("pause until 24:00", "Thursday 00:00"),
        ("pause until tomorrow at 24:00", "Friday 00:00"),
        ("pause until friday at 24:00", "Saturday 00:00"),
        ("pause until wednesday at 24:00", "Thursday 00:00"),
        ("pause for 90 minutes", "Wednesday 18:00"),
        ("pause for an hour", "Wednesday 17:30"),
        ("pause", None),
        ("pause until 5 january", None),
        ("pause for 0 hours", None),
    ],
)
def test_the_end_of_a_pause(text, expected):
    end = box.end_of_pause(Company(time_zone="Europe/Berlin"), text, NOW)
    found = box.local_time(Company(time_zone="Europe/Berlin"), end) if end else None
    assert (f"{found:%A %H:%M}" if found else None) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("zoom was bad at 3", "Wednesday 15:00"),
        ("zoom was bad at 3 pm yesterday", "Tuesday 15:00"),
        ("call froze around 15:10", "Wednesday 15:10"),
        ("slow at 18:00", "Tuesday 18:00"),
        ("slow on monday at 3", "Monday 15:00"),
        ("slow on wednesday at 18:00", "Wednesday 18:00"),
        ("no internet at 06:40", "Wednesday 06:40"),
        ("no internet at 6:40 am", "Wednesday 06:40"),
        ("slow yesterday at 12 am", "Tuesday 00:00"),
        ("slow at 12:30 am", "Wednesday 00:30"),
        ("slow at 12 pm", "Wednesday 12:00"),
        ("slow since 3", "Wednesday 15:00"),
        ("it is slow", None),
        ("anna's call dropped about 2 hours ago", None),
        ("slow for about 10 minutes", None),
        ("about 5 macs are slow", None),
        ("around 20 people cannot work", None),
        ("since 3 days, about 5 percent of the calls fail", None),
        ("zoom froze about 4 times", None),
        ("zoom froze about 1.5 hours ago", None),
        ("zoom froze about 2-3 hours ago", None),
        ("zoom froze about 2 and a half hours ago", None),
        ("yesterday at 8 pm people could not connect", "Tuesday 20:00"),
        ("at 9:30 users lost the vpn", "Wednesday 09:30"),
        ("bad this morning at 6:30", "Wednesday 06:30"),
        ("bad this morning, at 6.30", "Wednesday 06:30"),
        ("it worked this morning, but at 3 it failed", "Wednesday 15:00"),
        ("slow yesterday at 7 p.m.", "Tuesday 19:00"),
        ("slow yesterday at 8.30 pm", "Tuesday 20:30"),
        ("slow at 5 a.m.", "Wednesday 05:00"),
        ("slow at 9 tonight", "Tuesday 21:00"),
        ("slow yesterday evening at 8", "Tuesday 20:00"),
        ("slow at 8 in the evening on monday", "Monday 20:00"),
        ("slow at 8 on monday evening", "Monday 20:00"),
        ("last night at 11 zoom froze", "Tuesday 23:00"),
        ("last night at 2 the backup failed", "Wednesday 02:00"),
        ("last night at 12 the backup failed", "Wednesday 00:00"),
        ("slow at 20.15", "Tuesday 20:15"),
        ("slow two days ago at 3 pm", "Monday 15:00"),
        ("slow a week ago at 3 pm", "Wednesday 15:00"),
        ("slow the day before yesterday at 9", "Monday 09:00"),
        ("the call at 3 may have failed", "Wednesday 15:00"),
        ("the server at 10.0.0.1 is slow", None),
        ("the call on 5 january at 15:00 froze", None),
        ("the call on march 5 at 15:00 froze", None),
    ],
)
def test_the_moment_of_a_complaint(text, expected):
    moment = box.moment_of(Company(time_zone="Europe/Berlin"), text, NOW)
    assert (f"{moment:%A %H:%M}" if moment else None) == expected


def test_a_pause_stops_repairs_and_can_be_taken_back(company):
    (mac, *_) = [InventedMac(company, 1)]
    answer = company.ask("Pause Berlin until Monday")
    assert answer["text"].startswith("Deriba has paused automatic repairs and notifications in Berlin until Monday")
    assert mac.contact()["paused_until_unix_seconds"] > timezone.now().timestamp()
    rule = "Pause automatic repairs and notifications in Berlin until Monday"
    assert rule in company.ask("What did I allow?")["text"]
    company.post("/api/settings", {"withdraw_rules": answer["rule_ids"]})
    assert mac.contact()["paused_until_unix_seconds"] == 0
    company.ask("pause berlin for 2 hours")
    assert company.ask("continue")["text"] == "The pause of the automatic repairs has ended."
    company.ask("pause Mac 1 and Mac 2 until monday")
    assert company.ask("continue")["text"] == "The 2 pauses of the automatic repairs have ended."


def test_a_pause_needs_an_end_and_a_known_place(company):
    assert company.ask("pause berlin")["text"] == (
        'Add the end of the pause to your instruction, for example "pause until Monday" or "pause for 2 hours".'
    )
    assert (
        company.ask("pause munich until monday")["text"]
        == "Deriba did not find an office or a Mac with the name munich."
    )
    with company.inside():
        assert not Rule.objects.exists()


def paused(company):
    """The names of the paused offices and Macs, or "everything" for the whole company."""
    with company.inside():
        rules = Rule.objects.filter(kind="pause", withdrawn_at=None).select_related("place", "mac").order_by("id")
        return [(rule.mac or rule.place).name if rule.mac or rule.place else "everything" for rule in rules]


@pytest.mark.parametrize(
    ("text", "names"),
    [
        ("pause mini-1 to mini-3 until monday", ["mini-1", "mini-2", "mini-3"]),
        ("pause mini-1 through mini-3 for 2 hours", ["mini-1", "mini-2", "mini-3"]),
        ("Pause Mini-1 \u2013 Mini-3 until 18:00", ["mini-1", "mini-2", "mini-3"]),
        ("pause mini-1-3 until monday", ["mini-1", "mini-2", "mini-3"]),
        ("pause mini-1..mini-3 until monday", ["mini-1", "mini-2", "mini-3"]),
        ("pause mini-9 to 11 until 8 pm", ["mini-9", "mini-10", "mini-11"]),
        ("pause from mini 3 to mini 2 until tomorrow", ["mini-2", "mini-3"]),
        ("pause mini-1 until 3 pm", ["mini-1"]),
        ("pause mini-1 and mini-3 until monday", ["mini-1", "mini-3"]),
        ("pause mini-1, mini-2 and Berlin until monday", ["Berlin", "mini-1", "mini-2"]),
        ("pause mini-10 until monday", ["mini-10"]),
        ("pause mini-2 in Berlin until monday", ["mini-2"]),
        ("please pause all Macs in the Berlin office until Friday at 18:00", ["Berlin"]),
        ("stop repairing until monday", ["everything"]),
    ],
)
def test_a_pause_of_several_macs(company, text, names):
    for number in range(1, 13):
        InventedMac(company, 20 + number, name=f"mini-{number}", person="").contact()
    answer = company.ask(text)
    assert paused(company) == names
    assert len(answer["rule_ids"]) == len(names)
    # One click removes all of them.
    assert company.post("/api/settings", {"withdraw_rules": answer["rule_ids"]}).status_code == 200
    assert paused(company) == []


def test_a_range_that_nobody_can_know_pauses_nothing(company):
    for name in ("red", "blue", "mini-1", "mini-1-3"):
        InventedMac(company, 20 + len(name), name=name, person="").contact()
    for text in ("pause red to blue until monday", "pause red - blue until monday", "pause red...blue for 2 hours"):
        assert company.ask(text)["text"].startswith("Deriba cannot determine which Macs are between these names.")
    assert paused(company) == []
    # A name has priority over a range.
    company.ask("pause mini-1-3 until monday")
    assert paused(company) == ["mini-1-3"]


def test_an_unknown_name_never_changes_everything(company):
    for text in (
        "pause Berlin and Munich until monday",
        "pause the Munich office until monday",
        "pause mini-7 for 2 hours",
        "pause everything except Berlin until monday",
        "never disconnect the vpn in Munich",
        "continue Munich",
        "report Munich",
    ):
        assert company.ask(text)["text"].startswith("Deriba did not find an office or a Mac"), text
    assert "Add the end of the pause" in company.ask("pause for a while")["text"]
    assert "Add the end of the pause" in company.ask("pause until 5 January")["text"]
    with company.inside():
        assert not Rule.objects.exists()


def test_a_report_about_a_bad_line_has_its_times_and_measurements(company):
    text = "In the last seven days, Deriba did not detect a failure of the internet connection in {}."
    assert company.ask("report for the provider")["text"] == text.format("your offices")
    assert company.ask("report for Berlin for the provider")["text"] == text.format("Berlin")
    macs = [InventedMac(company, number) for number in (1, 2, 3)]
    start = timezone.now() - timedelta(minutes=20)
    problem = {"key": "1", "cause": "provider", "started_unix_seconds": int(start.timestamp())}
    minute = {"minute": int(start.timestamp()) // 60 + 1, "milliseconds": 20}
    macs[0].contact(
        ("provider", ""), problems=[problem],
        minutes=[minute | {"target": "Router", "lost_percent": 0}, minute | {"target": "Google", "lost_percent": 34}],
    )  # fmt: skip
    for mac in macs[1:]:
        mac.contact(("provider", ""))
    answer = company.ask("report for the provider")
    assert answer["text"] == (
        "You can copy the report about the last failure of the internet connection and send it to your internet provider."
    )
    assert answer["copy"] == (
        "Our office Berlin has had a slow or interrupted internet connection since "
        f"{box.local_time(Company(time_zone='Europe/Berlin'), start):%Y-%m-%d %H:%M} (time zone Europe/Berlin). "
        "3 computers could reach our router, but their pings to servers on the internet were delayed or lost. "
        "On average, 34% of these pings were lost. "
        "We ask you to check the line and to inform us about the cause and the expected time of the repair."
    )
    for mac in macs:
        mac.contact()
    report = company.ask("report for Berlin")["copy"]
    assert "Our office Berlin had a slow or interrupted internet connection from " in report
    # The line is working again, so the provider does not have to repair it.
    assert report.endswith("We ask you to determine the cause and to inform us about it.")


def test_a_long_pause_shows_its_date(company):
    here = box.local_time(Company(time_zone="Europe/Berlin"), timezone.now() + timedelta(days=14))
    assert company.ask("pause for 2 weeks")["text"].startswith(
        f"Deriba has paused automatic repairs and notifications on all Macs until {here:%A, %B %-d}, "
    )


def test_continue_ends_only_the_named_pause(company):
    company.ask("pause Mac 1 until monday")
    company.ask("pause Berlin until monday")
    still = "The pause for Berlin still applies to Person2's Mac. To end this pause, enter: continue Berlin"
    assert company.ask("continue Mac 2")["text"] == still
    assert paused(company) == ["Mac 1", "Berlin"]
    assert company.ask("continue Berlin")["text"] == "The pause of the automatic repairs has ended."
    assert paused(company) == ["Mac 1"]
    company.ask("pause Berlin until monday")
    assert company.ask("continue Mac 1")["text"] == still.replace("Person2", "Person1")
    assert paused(company) == ["Berlin"]
    company.ask("continue Berlin")
    assert company.ask("continue Mac 1")["text"] == "Automatic repairs are not paused."
    company.ask("pause everything until monday")
    assert company.ask("resume Mac 1")["text"].startswith("The pause for all Macs is still active.")
    assert paused(company) == ["everything"]
    company.ask("continue")
    assert paused(company) == []
    assert company.ask("continue")["text"] == "Automatic repairs are not paused."


@pytest.mark.parametrize(
    "text",
    [
        "Don't know why my Wi-Fi drops all the time",
        "Do not understand why the VPN is so slow",
        "Don't have any Wi-Fi in the meeting room",
        "Don't use the VPN and it is still slow",
        "Don't use the VPN",
        "Do not get a connection to the server in Berlin",
        "Don\u2019t think it is the VPN",
        "Do not disconnect the VPN while I am in a call, it always happens",
        "Never had such a slow VPN",
        "Never had problems with the Wi-Fi in Berlin before",
        "Never works, the server says no",
        "Never turn off the server, they told me, and now it is slow",
        "Continued problems with the wifi",
        "Continue to have problems with the VPN in Berlin",
        "Continuing trouble with Teams since yesterday",
        "Resume of the upload fails",
        "Pause button in Teams does nothing",
        "Paused downloads never continue",
        "Pauses in every Zoom call until I restart the Wi-Fi",
        "Pause, then noise, then a pause again for 2 minutes in every call",
        "Stop repairing my Mac, it was slow before and now it does not work",
        "Reports from Anna: Zoom is bad",
        "Report from Tom: no internet since 9",
        "Reporting a broken Wi-Fi in the kitchen",
        "Undo does not work in Word",
        "Rules for the VPN are unclear, and it is slow",
        "Please help, never saw this: the VPN disconnects in Berlin",
    ],
)
def test_a_complaint_is_never_an_order(company, text):
    company.ask("pause Berlin until monday")
    assert company.ask(text)["text"] == "Whose Mac has the problem?"
    assert paused(company) == ["Berlin"]
    with company.inside():
        assert Rule.objects.count() == 1


@pytest.mark.parametrize(
    ("text", "answer"),
    [
        ("never disconnect the VPN", "never disconnect the VPN on any Mac"),
        # The sentence of a rule is also an instruction that Deriba understands.
        ("Never disconnect the VPN on any Mac", "never disconnect the VPN on any Mac"),
        ("Please never turn the VPN off again.", "never disconnect the VPN on any Mac"),
        ("don\u2019t close our VPN in Berlin", "never disconnect the VPN in Berlin"),
        ("never the vpn on Mac 2", "never disconnect the VPN on Mac 2"),
        ("do not restart the Wi-Fi in the Berlin office", "never restart Wi-Fi in Berlin"),
        ("never reset the wifi", "never restart Wi-Fi on any Mac"),
        ("never switch to another server", "never change the DNS server on any Mac"),
        ("never change the DNS on Mac 1 and Mac 2", "never change the DNS server on Mac 1 and Mac 2"),
        ("never turn off a broken proxy", "never turn off the proxy on any Mac"),
        ("don't turn off IPv6", "never turn off IPv6 on any Mac"),
    ],
)
def test_never(company, text, answer):
    found = company.ask(text)
    assert found["text"] == f"Deriba must {answer}. Click Undo to remove this rule."
    with company.inside():
        assert Rule.objects.filter(kind="never").count() == len(found["rule_ids"]) == (2 if " and " in answer else 1)


def test_never_the_vpn(company):
    mac = InventedMac(company, 1)
    company.ask("never disconnect the VPN")
    assert company.get("/api/settings")["rules"][0]["sentence"] == "Never disconnect the VPN on any Mac"
    assert "disconnect_vpn" in mac.contact()["never"]
    mac.contact(("slow_vpn", "disconnect_vpn"))
    assert all(card["yes"] is None for card in company.get("/api/now")["cards"])


def test_it_was_annas_own_wifi(company):
    anna = InventedMac(company, 9, person="Anna Example")
    anna.address = HOME
    now = int(timezone.now().timestamp())
    anna.contact(
        problems=[
            {
                "key": "p",
                "cause": "wifi_signal",
                "started_unix_seconds": now - 60,
                "ended_unix_seconds": 0,
            }
        ]
    )
    asked = company.ask("Zoom was bad")
    assert asked["text"] == "Whose Mac has the problem?"
    choice = next(choice for choice in asked["choices"] if choice["label"] == "Anna Example")
    answer = company.ask(choice["text"], mac_id=choice["mac_id"])
    assert answer["text"] == (
        "Anna's Wi-Fi signal was too weak for a stable connection. The office network did not cause the problem."
    )
    assert answer["copy"].startswith("Your Wi-Fi signal was too weak for a stable connection.")
    assert company.ask("anna says zoom was bad")["text"] == answer["text"]


def test_it_was_the_office(company):
    started = int((timezone.now() - timedelta(minutes=5)).timestamp())
    problem = {
        "key": "p",
        "cause": "provider",
        "started_unix_seconds": started,
        "ended_unix_seconds": 0,
    }
    macs = [InventedMac(company, number) for number in (1, 2, 3)]
    for mac in macs:
        mac.contact(problems=[problem])
    answer = company.ask("Person1 has no internet")
    assert answer["text"] == "3 Macs in Berlin are affected by a problem of the internet provider."
    assert answer["copy"] == (
        "A problem in the office network affects 3 Macs at the moment. Your Mac did not cause the problem."
    )


def test_a_problem_that_has_just_ended_is_over(company):
    now = timezone.now()
    started, ended = (int((now - timedelta(minutes=minutes)).timestamp()) for minutes in (35, 25))
    problem = {"key": "p", "cause": "provider", "started_unix_seconds": started, "ended_unix_seconds": ended}
    macs = [InventedMac(company, number) for number in (1, 2, 3)]
    for mac in macs:
        mac.contact(problems=[problem])
    question = "Person1 says the internet is slow"
    answer = company.ask(question)
    when = box.day_words(Company(time_zone="Europe/Berlin"), datetime.fromtimestamp(started, UTC), now)
    assert answer["text"] == f"The internet provider in Berlin had a problem {when}. The problem affected 3 Macs."
    assert answer["copy"].startswith(f"A problem in the office network affected 3 Macs {when}.")
    # One Mac still has the problem.
    macs[1].contact(("provider", ""))
    assert company.ask(question)["text"] == "3 Macs in Berlin are affected by a problem of the internet provider."
    macs[1].contact()
    with company.inside():
        # The Macs reported this problem before somebody named the office.
        today = box.local_time(Company(time_zone="Europe/Berlin"), now).date()
        Problem.objects.update(started_at=None, ended_at=None, day=today)
    assert company.ask(question)["text"].startswith("The internet provider in Berlin had a problem today. ")


def test_the_present_problem_is_more_important_than_the_previous_one(company):
    now = timezone.now()
    started, ended = (int((now - timedelta(minutes=minutes)).timestamp()) for minutes in (35, 25))
    problem = {"key": "p", "cause": "provider", "started_unix_seconds": started, "ended_unix_seconds": ended}
    macs = [InventedMac(company, number) for number in (1, 2, 3)]
    for mac in macs:
        mac.contact(problems=[problem])
    macs[0].contact(("wifi_signal", ""))
    answer = company.ask("Person1 says the internet is slow")
    assert "provider" not in answer["text"]
    assert answer["text"] == "At the moment, Person1's Mac has a weak Wi-Fi signal."


def lasting(cause, minutes=20):
    """A current problem as a real Mac reports it: The end is the time of the last contact before the report."""
    started, ended = (int((timezone.now() - timedelta(minutes=ago)).timestamp()) for ago in (minutes, 1))
    return {"key": "lasting", "cause": cause, "started_unix_seconds": started, "ended_unix_seconds": ended}


def test_a_problem_at_home_does_not_explain_the_present_problem_of_the_office(company):
    macs = [InventedMac(company, number) for number in (1, 2, 3)]
    today = int(timezone.now().timestamp())
    at_home = {"key": "h", "cause": "provider", "started_unix_seconds": today, "ended_unix_seconds": 0, "is_private": True}  # fmt: skip
    macs[0].contact(problems=[at_home])
    for mac in macs:
        mac.contact(("provider", ""), problems=[lasting("provider")])
    first, second = (company.ask(f"Person{number} says the internet is slow")["text"] for number in (1, 2))
    assert first == second == "3 Macs in Berlin are affected by a problem of the internet provider."


def test_a_lasting_problem_of_one_mac_is_not_the_fault_of_the_office(company):
    mac = InventedMac(company, 1)
    mac.contact(("wifi_signal", ""), problems=[lasting("wifi_signal")])
    answer = company.ask("Person1 says the internet is slow")
    assert answer["text"] == (
        "Person1's Wi-Fi signal was too weak for a stable connection. The office network did not cause the problem."
    )
    assert "router" in answer["copy"]


@pytest.mark.parametrize(
    ("example", "expected"),
    [
        ("Why was Anna's connection interrupted at 3 pm?", "Deriba did not receive any data from Anna's Mac "),
        (
            "Pause repairs in Berlin until Monday",
            "Deriba has paused automatic repairs and notifications in Berlin until ",
        ),
        ("Report about the last outage for our internet provider", "In the last seven days, Deriba did not detect "),
    ],
)
def test_deriba_understands_the_examples_of_the_page(company, example, expected):
    """The same examples are in web/src/dashboard/Box.tsx."""
    InventedMac(company, 9, person="Anna Weber").contact()
    assert company.ask(example)["text"].startswith(expected)


def test_a_mac_without_a_problem(company):
    answer = company.ask("Person2 cannot open the calendar")
    assert (
        answer["text"]
        == "Person2's internet connection is working. The app or the website itself probably had a problem."
    )
    assert answer["copy"] == (
        "We checked your internet connection, which is working. The app or the website itself probably had a problem. "
        "Tell us if the problem occurs again."
    )


def test_undo_shows_the_last_repair(company):
    mac = InventedMac(company, 1)
    assert company.ask("undo")["text"] == "Deriba did not find a repair that it can undo."
    mac.contact(("name_server", "change_name_server"))
    card = company.get("/api/now")["cards"][0]
    company.post(f"/api/cards/{card['id']}/answer", {"reply": "yes"})
    (command,) = mac.contact(("name_server", "change_name_server"))["commands"]
    mac.contact(results=[{"command": command["id"], "state": "done", "record": "1"}])
    assert company.ask("undo")["card"]["undo"] == "Undo"


def finish(mac, problem):
    """The Mac follows the instruction."""
    (command,) = mac.contact(problem)["commands"]
    mac.contact(results=[{"command": command["id"], "state": "done", "record": "1"}])


def test_undo_names_a_later_repair_that_deriba_made_alone(company):
    def repair(name, seconds):
        at = int(timezone.now().timestamp()) + seconds
        return {"record": f"{name}{seconds}", "repair": name, "origin": "alone", "state": "done", "at_unix_seconds": at, "seconds": 2}  # fmt: skip

    macs = [InventedMac(company, number) for number in (1, 2)]
    macs[0].contact(repairs=[repair("clear_name_cache", 0)])
    assert company.ask("undo")["text"] == "Deriba did not find a repair that it can undo."
    for mac in macs:
        mac.contact(repairs=[repair("disconnect_vpn", 0)])
    answer = company.ask("undo")
    assert answer["text"] == (
        "In the last repair, Deriba automatically disconnected the VPN on 2 Macs in Berlin. "
        'To restore the previous settings, enter "deriba undo" in Terminal on these Macs.'
    )
    assert answer["card"] is None
    # A repair that a user started later has a button.
    broken = ("name_server", "change_name_server")
    macs[0].contact(broken)
    (card,) = company.get("/api/now")["cards"]
    company.post(f"/api/cards/{card['id']}/answer", {"reply": "yes"})
    finish(macs[0], broken)
    answer = company.ask("undo")
    text = "To undo the last repair that a member of your company started, click Undo below."
    assert (answer["text"], answer["card"]["undo"]) == (text, "Undo")


def test_more_macs_than_choices(company):
    assert company.ask("Zoom is bad")["text"] == "Whose Mac has the problem?"
    for number in range(4, 10):
        InventedMac(company, number).contact()
    answer = company.ask("Zoom is bad")
    assert len(answer["choices"]) == 8
    assert answer["text"] == (
        "Whose Mac has the problem? If the list does not contain the Mac, add the name of the Mac or of its user to "
        "your text."
    )
    assert company.ask("Zoom is bad on Person9's Mac")["text"].startswith("Person9's internet connection is working.")


def test_a_mac_that_is_off_does_not_work(company):
    company.turn_clock_back(hours=5)
    answer = company.ask("Person2 cannot open the calendar")
    assert answer["text"].startswith("Deriba has not received any data from Person2's Mac since ")
    assert answer["text"].endswith("The Mac is turned off, asleep or offline.")
    assert answer["copy"] == ""
    company.turn_clock_back(days=20)
    here = box.local_time(Company(time_zone="Europe/Berlin"), timezone.now() - timedelta(days=20))
    assert f"from Person2's Mac since {here:%B %-d}." in company.ask("Person2 cannot open the calendar")["text"]


def test_the_present_problem_counts_before_its_end(company):
    """A Mac reports a problem in its list later than in its current state."""
    macs = [InventedMac(company, number) for number in (1, 2, 3)]
    macs[1].contact(("wifi_signal", ""))
    assert company.ask("Person2 has no internet")["text"] == "At the moment, Person2's Mac has a weak Wi-Fi signal."
    for mac in macs:
        mac.contact(("provider", ""))
    answer = company.ask("Person2 has no internet")
    assert answer["text"].startswith("3 Macs in Berlin are affected by a problem of the internet provider.")
    macs[1].address = HOME
    macs[1].contact(("wifi_signal", ""))
    assert company.ask("Person2 has no internet")["text"] == (
        "Person2's Wi-Fi signal was too weak for a stable connection. The office network did not cause the problem."
    )


def test_an_answer_about_the_past_needs_measurements(company):
    now = timezone.now()
    moment = box.local_time(Company(time_zone="Europe/Berlin"), now - timedelta(hours=2))
    text = f"Person2 had no internet at {moment:%H:%M}"
    with company.inside():
        Mac.objects.update(joined_at=now - timedelta(days=3))
    assert company.ask(text)["text"].startswith("Deriba did not receive any data from Person2's Mac ")
    with company.inside():
        mac = Mac.objects.get(name="Mac 2")
        Minute.objects.create(company_id=company.id, mac_id=mac.id, target="Router", at=moment, lost_percent=0, milliseconds=3)  # fmt: skip
    assert company.ask(text)["text"].startswith("Person2's internet connection worked ")
    with company.inside():
        # Macs at home report only the day.
        Minute.objects.all().delete()
        Mac.objects.filter(id=mac.id).update(place=Place.objects.create(company_id=company.id, kind="home"))
    answer = company.ask(text)
    assert answer["text"].startswith("Deriba did not detect a problem on Person2's Mac ")
    assert answer["copy"].startswith(
        "We checked your internet connection. Deriba did not detect a problem on your Mac "
    )


def test_an_old_moment_has_no_measurements_of_minutes(company):
    now = timezone.now()
    moment = box.local_time(Company(time_zone="Europe/Berlin"), now - timedelta(weeks=6))
    with company.inside():
        Mac.objects.update(joined_at=now - timedelta(days=60))
    assert company.ask("Person2 had no internet 6 weeks ago at 15:00") | {"company_id": None} == {
        "text": f"Deriba did not detect a problem on Person2's Mac on {moment:%B %-d} at 15:00. However, it can no "
        "longer determine whether the connection was briefly interrupted, because it deletes the measurements per "
        "minute after 30 days.",
        "copy": "", "choices": [], "card": None, "rule_ids": [], "company_id": None,
    }  # fmt: skip


@pytest.mark.parametrize(
    ("days", "expected"),
    [(0, "at 16:30"), (1, "yesterday at 16:30"), (6, "Thursday at 16:30"), (7, "on December 23 at 16:30")],
)
def test_the_name_of_a_day_is_never_that_of_today(days, expected):
    assert box.day_words(Company(time_zone="Europe/Berlin"), NOW - timedelta(days=days), NOW) == expected


def test_a_question_about_an_office_shows_its_problems(company):
    macs = [InventedMac(company, number) for number in (1, 2, 3)]
    question = "What is wrong with Berlin?"
    # Without a problem in the office, the assistant asks which Mac is affected.
    assert company.ask(question)["text"] == "Whose Mac has the problem?"
    macs[0].contact(("name_server", "change_name_server"))
    answer = company.ask(question)
    assert answer["text"] == "Deriba detected a problem in Berlin."
    assert answer["card"]["yes"] == "Change the DNS server on Person1's Mac"
    macs[1].contact(("slow_vpn", "disconnect_vpn"))
    answer = company.ask(question)
    assert answer["text"] == (
        "Deriba detected 2 problems in Berlin. Berlin: Person2's Mac cannot reach the internet through the VPN."
    )
    assert answer["card"]["headline"] == "Berlin: Person1's Mac cannot reach websites."


def test_the_choices_name_people_and_not_their_macs(company):
    for number, person in enumerate(["Anna Weber", "Anna Novak", "Anna Novak", "Tom Rossi"], 1):
        InventedMac(company, number, name=f"MacBook-{number}", person=person)
    asked = company.ask("Anna says Zoom was bad at 10")
    assert asked["text"] == "Whose Mac has the problem?"
    assert sorted(choice["label"] for choice in asked["choices"]) == [
        "Anna Novak (MacBook-2)",
        "Anna Novak (MacBook-3)",
        "Anna Weber",
    ]
    assert company.ask("Anna Novak says Zoom was bad at 10")["text"] == "Which Mac has the problem?"


@pytest.mark.parametrize(
    ("level", "first"),
    [
        (
            "alone",
            "Deriba restarts Wi-Fi, requests new IP addresses and clears the DNS cache automatically. It asks for "
            "permission before all other repairs.",
        ),
        (
            "ask",
            "Deriba asks the users of the Macs, the help desk or an administrator for permission before all repairs.",
        ),
        (
            "advise",
            "Instead of making repairs, Deriba explains how the users and administrators can solve the problems.",
        ),
    ],
)
def test_what_did_i_allow_lists_one_sentence_on_each_line(company, level, first):
    InventedMac(company, 1, name="mini-1", person="")
    with company.inside():
        Company.objects.update(level=level)
    assert company.ask("What did I allow?")["text"] == first
    company.ask("pause mini-1 until monday")
    lines = company.ask("What did I allow?")["text"].split("\n")
    assert lines[0] == first
    assert lines[1].startswith("Pause automatic repairs and notifications on mini-1 until Monday, ")


def test_the_last_wednesday_was_a_week_ago():
    moment = box.moment_of(Company(time_zone="Europe/Berlin"), "slow on wednesday at 18:00", NOW)
    assert NOW - moment > timedelta(days=6)


@pytest.mark.parametrize(
    ("bad", "answer"),
    [
        ({1}, "Person1's internet connection was unstable "),
        ({1, 2, 3}, "The internet connection in Berlin was unstable "),
        # The answer must not tell two people that only their own connection was affected.
        ({1, 5}, "Person1's Mac had an unstable internet connection "),
        ({2}, "Person1's internet connection worked "),
    ],
)
def test_an_answer_agrees_with_the_graph(company, bad, answer):
    now = timezone.now()
    macs = {number: InventedMac(company, number) for number in range(1, 6)}
    at = int((now - timedelta(minutes=30)).timestamp()) // 60
    for number, mac in macs.items():
        lost = 40 if number in bad else 0
        minutes = [
            {"target": "Router", "minute": at, "milliseconds": 3, "lost_percent": 0},
            {"target": "Google", "minute": at, "milliseconds": 20, "lost_percent": lost},
            # A single unavailable website does not indicate a problem.
            {"target": "Example", "minute": at, "milliseconds": 20, "lost_percent": lost or 100},
        ]
        mac.contact()
        mac.contact(minutes=minutes)
    here = box.local_time(Company(time_zone="Europe/Berlin"), now - timedelta(minutes=30))
    asked = company.ask(f"Person1 says Zoom was bad at {here:%H:%M}")
    assert asked["text"].startswith(answer), asked["text"]
    assert asked["copy"].startswith(
        {
            (1,): "Your internet connection was unstable",
            (1, 2, 3): "The internet connection of the office was unstable",
            (1, 5): "Your internet connection was unstable",
            (2,): "We checked",
        }[tuple(sorted(bad))]
    )
    with company.inside():
        Minute.objects.update(at=now - timedelta(minutes=2))
    assert ("in the last 10 minutes" in company.ask("Zoom is bad, says Person1")["text"]) == (1 in bad)


def permissions(company):
    return [
        rule["sentence"] for rule in company.get("/api/settings")["rules"] if " automatically in " in rule["sentence"]
    ]


def test_an_undo_of_never_keeps_the_permission(company):
    mac = InventedMac(company, 1)
    with company.inside():
        berlin = Place.objects.get(name="Berlin")
        Rule.objects.create(company_id=company.id, kind="alone", repair="change_name_server", place=berlin)
    before = permissions(company)
    answer = company.ask("never change the dns in Berlin")
    # On the Mac, "never" has priority. A list with both rules would be confusing.
    assert mac.contact()["never"] == ["change_name_server"]
    assert (len(before), permissions(company)) == (1, [])
    assert company.post("/api/settings", {"withdraw_rules": answer["rule_ids"]}).status_code == 200
    assert (mac.contact()["never"], mac.contact()["alone"]) == ([], ["change_name_server"])
    assert permissions(company) == before


@pytest.mark.parametrize(
    "text", ["don't disconnect the vpn now", "do not restart the wifi now", "never touch the dns now"]
)
def test_now_is_not_forever(company, text):
    company.ask(text)
    with company.inside():
        assert not Rule.objects.exists()


@pytest.mark.parametrize("seconds", [60, 150])
def test_a_mac_that_has_just_stopped_does_not_work_now(company, seconds):
    company.turn_clock_back(seconds=seconds)
    text = company.ask("Person1 has no internet")["text"]
    assert ("internet connection is working" in text) == (seconds == 60), text
