"""The steps of a problem: a Mac reports it, an administrator answers, the Mac runs the repair, and the
dashboard displays the result."""

import asyncio
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, time, timedelta
from threading import Event
from zoneinfo import ZoneInfo

import pytest
from django.db import connection
from django.test import RequestFactory
from django.utils import timezone

from fleet import cards, contact, jobs, tenancy, views
from fleet.models import Card, Command, Company, Hour, Mac, Minute, Place, Problem, Repair, Rule

from .company import HOME, InventedCompany, InventedMac

pytestmark = pytest.mark.django_db(transaction=True)
BROKEN_SERVER = ("name_server", "change_name_server")
SWITCH = {"record": "r", "repair": "change_name_server", "origin": "alone", "state": "done", "seconds": 1200}


@pytest.fixture
def company():
    return InventedCompany()


def test_an_office_is_repaired_with_one_click(company):
    macs = company.add_macs(5)
    company.name_berlin()
    for mac in macs[:3]:
        assert mac.contact(BROKEN_SERVER)["commands"] == []
    now = company.get("/api/now")
    assert now["headline"] == "Berlin: 3 of 5 Macs cannot reach websites."
    (card,) = now["cards"]
    assert card["yes"] == "Change the DNS server on 3 Macs"
    assert card["text"].startswith("The DNS server of this network is not responding.")
    assert card["why"][-1] == "The affected Macs are Mac 1, Mac 2 and Mac 3."

    answered = company.post(f"/api/cards/{card['id']}/answer", {"reply": "yes"}).json()
    assert answered["state"] == "working"
    assert company.post(f"/api/cards/{card['id']}/answer", {"reply": "yes"}).status_code == 409

    for number, mac in enumerate(macs[:3]):
        (command,) = mac.contact(BROKEN_SERVER)["commands"]
        assert command["repair"] == "change_name_server"
        # The same command must not arrive twice.
        assert mac.contact(BROKEN_SERVER)["commands"] == []
        result = {"command": command["id"], "state": "done", "record": f"record-{number}"}
        if number == 2:
            result = {"command": command["id"], "state": "not_done", "reason": "did_not_help"}
        mac.contact(BROKEN_SERVER if number == 2 else None, results=[result])
    (card,) = company.get("/api/now")["cards"]
    assert (
        card["text"]
        == "The internet connection is working again on 2 of 3 Macs. The repair did not solve the problem on Person3's Mac, whose settings are the same as before."
    )
    assert card["undo"] == "Undo"

    undone = company.post(f"/api/cards/{card['id']}/answer", {"reply": "undo"}).json()
    assert (undone["state"], undone["text"]) == ("working", "Deriba is restoring the previous settings.")
    for number, mac in enumerate(macs[:2]):
        (command,) = mac.contact()["commands"]
        assert (command["kind"], command["record"]) == ("undo", f"record-{number}")
        mac.contact(BROKEN_SERVER, results=[{"command": command["id"], "state": "undone"}])
    (card,) = company.get("/api/now")["cards"]
    assert card["state"] == "undone"
    assert (
        card["tip"]
        == "To stop all questions, automatic repairs and notifications in Berlin until Monday, enter this instruction on the Overview page: pause in Berlin until Monday"
    )


def click(company, mac, reply):
    """Answers the card of a Mac and returns its ID."""
    with company.inside():
        card = Card.objects.filter(macs__mac=mac.row(), kind="problem").latest("created_at")
    assert company.post(f"/api/cards/{card.id}/answer", {"reply": reply}).status_code == 200
    return card.id


def finish(mac, **result):
    """Lets a Mac fetch its command and report the result."""
    (command,) = mac.contact(BROKEN_SERVER)["commands"]
    result = {"command": command["id"], "state": "done", "record": f"record-{mac.number}"} | result
    mac.contact(None if result["state"] == "done" else BROKEN_SERVER, results=[result])


def end_time_of_commands(company):
    with company.inside():
        Command.objects.filter(ended_at=None).update(expires_at=timezone.now())
    jobs.look_for_silence.func()


def test_an_undo_that_one_mac_missed_can_be_repeated(company):
    macs = company.add_macs(3)
    company.name_berlin()
    for mac in macs:
        mac.contact(BROKEN_SERVER)
    card_id = click(company, macs[0], "yes")
    finish(macs[0])
    finish(macs[1])
    finish(macs[2], state="not_done", reason="did_not_help")
    click(company, macs[0], "undo")
    finish(macs[0], state="undone")
    end_time_of_commands(company)
    (card,) = company.get("/api/now")["cards"]
    assert (card["state"], card["undo"]) == ("done", "Undo")
    assert card["text"] == (
        "Deriba restored the previous settings of 1 Mac, but could not restore those of Person2's Mac. Click Undo to try again."
    )
    # The repair was undone a moment ago, so the dashboard does not offer it again.
    macs[0].contact(BROKEN_SERVER)
    assert len(company.get("/api/now")["cards"]) == 1
    # The second undo applies only to the Mac on which the repair is still in effect.
    click(company, macs[0], "undo")
    assert macs[0].contact()["commands"] == []
    # macOS refused the change.
    (command,) = macs[1].contact()["commands"]
    macs[1].contact(results=[{"command": command["id"], "state": "not_done", "reason": "failed", "record": ""}])
    assert company.get(f"/api/cards/{card_id}")["undo"] == "Undo"
    click(company, macs[0], "undo")
    finish(macs[1], state="refused", reason="nothing_to_undo")
    card = company.get(f"/api/cards/{card_id}")
    assert card["state"] == "undone"
    assert card["text"].startswith("Deriba restored the previous settings.")


def test_an_undo_of_a_repeated_repair_reaches_each_mac_once(company):
    (mac,) = company.add_macs(1)
    mac.contact(BROKEN_SERVER)
    click(company, mac, "yes")
    finish(mac, record="first")
    click(company, mac, "undo")
    finish(mac, state="undone", record="first")
    mac.contact(BROKEN_SERVER)
    click(company, mac, "yes")
    finish(mac, record="second")
    click(company, mac, "undo")
    assert [command["record"] for command in mac.contact()["commands"]] == ["second"]
    assert company.get("/api/team")["activity"][0]["text"] == (
        'Undid the repair "Change the DNS server" on Person1\'s Mac.'
    )


def test_a_mac_without_a_repair_has_nothing_to_undo(company):
    """The problem ended before the repair."""
    macs = company.add_macs(3)
    company.name_berlin()
    for mac in macs:
        mac.contact(BROKEN_SERVER)
    card_id = click(company, macs[0], "yes")
    finish(macs[2], state="not_done", reason="not_needed", record="")
    for mac in macs[:2]:
        finish(mac)
    card = company.get(f"/api/cards/{card_id}")
    text = "The internet connection is working again on all 3 Macs."
    assert (card["state"], card["text"], card["undo"]) == ("done", text, "Undo")
    click(company, macs[0], "undo")
    for mac in macs[:2]:
        finish(mac, state="undone")
    for mac in macs:
        mac.contact()
    card = company.get(f"/api/cards/{card_id}")
    assert (card["state"], card["text"]) == ("undone", "Deriba restored the previous settings.")


def test_a_card_without_any_repair_offers_no_undo(company):
    (mac,) = company.add_macs(1)
    mac.contact(BROKEN_SERVER)
    card_id = click(company, mac, "yes")
    finish(mac, state="not_done", reason="not_needed", record="")
    card = company.get(f"/api/cards/{card_id}")
    text = "The internet connection is working again on Person1's Mac."
    assert (card["state"], card["text"], card["undo"]) == ("done", text, None)


def test_the_report_of_a_repair_replaces_a_lost_result(company):
    """The recorder stopped after the repair, before it stored the result."""
    (mac,) = company.add_macs(1)
    mac.contact(BROKEN_SERVER)
    card_id = click(company, mac, "yes")
    assert mac.contact(BROKEN_SERVER)["commands"]
    end_time_of_commands(company)
    repair = SWITCH | {"origin": "company", "at_unix_seconds": int(timezone.now().timestamp())}
    # An older repair of the company does not say anything about this command.
    mac.contact(repairs=[repair | {"record": "old", "at_unix_seconds": repair["at_unix_seconds"] - 86400}])
    assert company.get(f"/api/cards/{card_id}")["state"] == "not_done"
    mac.contact(repairs=[repair])
    card = company.get(f"/api/cards/{card_id}")
    assert (card["state"], card["undo"]) == ("done", "Undo")
    click(company, mac, "undo")
    (command,) = mac.contact()["commands"]
    assert (command["kind"], command["record"]) == ("undo", "r")
    mac.contact(repairs=[repair | {"state": "undone", "reason": "asked"}])
    assert company.get(f"/api/cards/{card_id}")["state"] == "undone"


@pytest.mark.parametrize("reason", ["old_way_works", "not_restored"])
def test_the_box_offers_no_undo_for_a_repair_that_has_ended(company, reason):
    (mac,) = company.add_macs(1, is_server=True)
    repair = SWITCH | {"at_unix_seconds": int(timezone.now().timestamp()) - 1}
    mac.contact(repairs=[repair])
    assert "deriba undo" in company.ask("undo")["text"]
    mac.contact(repairs=[repair | {"state": "undone", "reason": reason}])
    assert company.ask("undo")["text"] == "Deriba did not find a repair that it can undo."
    # If macOS refused the undo, the log must not state that the old setting is restored.
    assert "undid" not in company.get(f"/api/macs/{mac.row_id()}")["log"][0]["text"]


def test_a_late_result_corrects_the_card(company):
    macs = company.add_macs(3)
    company.name_berlin()
    for mac in macs[:2]:
        mac.contact(BROKEN_SERVER)
    card_id = click(company, macs[0], "yes")
    (command,) = macs[0].contact(BROKEN_SERVER)["commands"]
    end_time_of_commands(company)
    card = company.get(f"/api/cards/{card_id}")
    assert (card["state"], card["text"]) == (
        "not_done", "Person1's Mac and Person2's Mac did not respond within 10 minutes and may be asleep.",
    )  # fmt: skip
    # The result of the repair is not known yet, so the dashboard offers it again for a Mac that is back.
    macs[1].contact(BROKEN_SERVER)
    assert company.get("/api/now")["cards"][0]["yes"] == "Change the DNS server on Person2's Mac"
    macs[0].contact(results=[{"command": command["id"], "state": "done", "record": "r"}])
    card = company.get(f"/api/cards/{card_id}")
    assert (card["state"], card["undo"]) == ("done", "Undo")
    assert card["text"] == (
        "The internet connection is working again on 1 of 2 Macs. "
        "Person2's Mac did not respond within 10 minutes and may be asleep."
    )


def test_an_answer_to_a_command_that_never_arrived_does_nothing(company):
    (mac,) = company.add_macs(1)
    mac.contact(BROKEN_SERVER)
    card_id = click(company, mac, "yes")
    with company.inside():
        command = str(Command.objects.get().id)
    end_time_of_commands(company)
    mac.contact(results=[{"command": command, "state": "done", "record": "r"}])
    assert company.get(f"/api/cards/{card_id}")["state"] == "not_done"


def test_a_problem_that_goes_away_needs_nobody(company):
    macs = company.add_macs(4)
    company.name_berlin()
    macs[0].contact(BROKEN_SERVER)
    assert len(company.get("/api/now")["cards"]) == 1
    macs[0].contact()
    now = company.get("/api/now")
    headline = "Deriba did not detect any problems."
    assert (now["cards"], now["headline"], now["note"]) == ([], headline, "4 of 4 Macs are online.")


def test_two_problems_in_one_office_have_two_cards(company):
    macs = company.add_macs(4)
    company.name_berlin()
    macs[0].contact(BROKEN_SERVER)
    macs[1].contact(("slow_vpn", "disconnect_vpn"))
    assert sorted(card["headline"] for card in company.get("/api/now")["cards"]) == [
        "Berlin: Person1's Mac cannot reach websites.",
        "Berlin: Person2's Mac cannot reach the internet through the VPN.",
    ]
    # The page of the Mac must match the card.
    assert company.get(f"/api/macs/{macs[1].row_id()}")["state"] == "Cannot reach the internet through the VPN"


def test_one_mac_of_the_provider_is_not_a_card_but_an_office_is(company):
    macs = company.add_macs(4)
    company.name_berlin()
    macs[0].contact(("provider", ""))
    now = company.get("/api/now")
    assert now["cards"] == []
    assert now["headline"] == "1 Mac is affected by a problem of the internet provider."
    # The page links to this Mac, because it does not appear on a card.
    assert now["macs_without_card"] == [macs[0].row_id()]
    for mac in macs[1:]:
        mac.contact(("provider", ""))
    now = company.get("/api/now")
    (card,) = now["cards"]
    assert now["macs_without_card"] == []
    assert card["headline"] == "Berlin: 4 of 4 Macs are affected by a problem of the internet provider."
    assert card["yes"] is None


def test_one_mac_alone_says_little_about_an_office(company):
    macs = company.add_macs(4)
    company.name_berlin()
    for mac in macs[:3]:
        mac.contact(("provider", ""))
    assert len(company.get("/api/now")["cards"]) == 1
    macs[0].contact()
    for mac in macs[1:3]:
        mac.contact(("provider", ""))
    assert company.get("/api/now")["cards"] == []


def test_a_mac_that_sleeps_with_a_problem_leaves_its_card(company):
    macs = company.add_macs(3)
    company.name_berlin()
    for mac in macs[:2]:
        mac.contact(BROKEN_SERVER)
    with company.inside():
        Mac.objects.filter(id=macs[0].row().id).update(last_contact_at=timezone.now() - timedelta(minutes=11))
    jobs.look_for_silence.func()
    (card,) = company.get("/api/now")["cards"]
    assert card["headline"] == "Berlin: Person2's Mac cannot reach websites."
    macs[0].contact(BROKEN_SERVER)
    assert company.get("/api/now")["cards"][0]["mac_count"] == 2
    macs[2].contact()
    with company.inside():
        rows = Mac.objects.exclude(id=macs[2].row().id)
        rows.update(last_contact_at=timezone.now() - timedelta(minutes=11))
    jobs.look_for_silence.func()
    now = company.get("/api/now")
    assert (now["cards"], now["headline"]) == ([], "Deriba did not detect any problems.")


def test_a_removed_mac_takes_its_cards_along(company):
    macs = company.add_macs(3)
    company.name_berlin()
    for mac in macs[:2]:
        mac.contact(BROKEN_SERVER)
    macs[0].contact()
    with company.inside():
        Company.objects.update(created_at=timezone.now() - timedelta(days=2))
    new = InventedMac(company, 9)
    assert {card["kind"] for card in company.get("/api/now")["cards"]} == {"problem", "new_macs"}
    for mac in (macs[1], new):
        assert company.client.delete(f"/api/macs/{mac.row_id()}").status_code == 200
    assert company.get("/api/now")["cards"] == []


def test_many_macs_and_permissions_need_a_fresh_sign_in(company):
    macs = company.add_macs(11)
    company.name_berlin()
    for mac in macs:
        mac.contact(BROKEN_SERVER)
    (card,) = company.get("/api/now")["cards"]
    refused = company.post(f"/api/cards/{card['id']}/answer", {"reply": "yes"})
    assert (refused.status_code, refused.json()["sign_in"]) == (403, "/accounts/reauthenticate/code/")
    with company.inside():
        assert not Command.objects.exists()
    company.sign_in_again()
    assert company.post(f"/api/cards/{card['id']}/answer", {"reply": "yes"}).status_code == 200


def test_after_the_third_yes_the_question_becomes_a_rule(company):
    macs = company.add_macs(3)
    company.name_berlin()
    for _ in range(3):
        macs[0].contact(BROKEN_SERVER)
        card = next(card for card in company.get("/api/now")["cards"] if card["state"] == "open")
        company.post(f"/api/cards/{card['id']}/answer", {"reply": "yes"})
        (command,) = macs[0].contact(BROKEN_SERVER)["commands"]
        macs[0].contact(results=[{"command": command["id"], "state": "done", "record": "1"}])
    card = next(card for card in company.get("/api/now")["cards"] if card["kind"] == "alone")
    assert card["headline"] == "May Deriba change the DNS server in Berlin automatically in the future?"
    assert company.post(f"/api/cards/{card['id']}/answer", {"reply": "yes"}).status_code == 403
    company.sign_in_again()
    company.post(f"/api/cards/{card['id']}/answer", {"reply": "yes"})
    assert macs[1].contact()["alone"] == ["change_name_server"]
    (rule,) = company.get("/api/settings")["rules"]
    assert rule["sentence"] == "Change the DNS server automatically in Berlin"
    company.post("/api/settings", {"withdraw_rule": rule["id"]})
    assert macs[1].contact()["alone"] == []


def test_a_lower_level_ends_the_question(company):
    with company.inside():
        Card.objects.create(
            company_id=company.id, kind="alone", key="alone::change_name_server", repair="change_name_server"
        )
    assert [card["kind"] for card in company.get("/api/now")["cards"]] == ["alone"]
    assert company.post("/api/settings", {"level": "ask"}).status_code == 200
    assert company.get("/api/now")["cards"] == []


def test_the_level_ask_makes_the_question_useless(company):
    (mac,) = company.add_macs(1)
    company.post("/api/settings", {"level": "ask"})
    for _ in range(3):
        mac.contact(BROKEN_SERVER)
        click(company, mac, "yes")
        finish(mac)
    assert [card["kind"] for card in company.get("/api/now")["cards"]] == ["problem"] * 3


def test_a_no_stays_a_no(company):
    macs = company.add_macs(3)
    company.name_berlin()
    macs[0].contact(BROKEN_SERVER)
    (card,) = company.get("/api/now")["cards"]
    declined = company.post(f"/api/cards/{card['id']}/answer", {"reply": "no"}).json()
    assert (
        declined["tip"]
        == "To stop all questions, automatic repairs and notifications in Berlin until Monday, enter this instruction on the Overview page: pause in Berlin until Monday"
    )
    later = r"If the problem still exists after [A-Z][a-z]+ \d+, \d\d:\d\d, Deriba will ask about this repair again\."
    assert re.fullmatch(later, declined["text"])
    # The link in the e-mail leads to the same button.
    page = company.get(f"/api/cards/{card['id']}")
    assert (page["yes"], page["risk"]) == (card["yes"], card["text"])
    # Without a problem, there is nothing to postpone.
    macs[0].contact()
    page = company.get(f"/api/cards/{card['id']}")
    assert (page["text"], page["yes"], page["risk"]) == ("Deriba will not make this repair.", None, None)
    macs[1].contact(BROKEN_SERVER)
    assert company.get("/api/now")["cards"] == []


def test_a_home_keeps_its_times(company):
    company.add_macs(3)
    mac = InventedMac(company, 9, person="Anna Example")
    mac.address = HOME
    minutes = [{"target": "router", "minute": 29_700_000, "lost_percent": 5.0}]
    problem = {
        "key": "p1",
        "cause": "wifi_signal",
        "started_unix_seconds": 1_798_300_000,
        "ended_unix_seconds": 1_798_300_600,
    }
    assert mac.contact(problems=[problem], minutes=minutes)["wants_details"] is False
    with company.inside():
        stored = Problem.objects.get()
        assert (stored.started_at, stored.ended_at, str(stored.day)) == (None, None, "2026-12-26")
        assert not Minute.objects.exists()
        # The database must not contain addresses, not even hidden ones.
        assert HOME not in str(list(Mac.objects.filter(id=mac.row().id).values()))


def test_a_repair_at_home_has_only_a_day(company):
    """Applies even if a faulty program on the Mac sends the time."""
    (mac,) = company.add_macs(1)
    at_night = int(datetime(2026, 12, 26, 23, 30, tzinfo=UTC).timestamp())
    repair = SWITCH | {"at_unix_seconds": at_night}
    mac.contact(repairs=[repair, repair | {"record": "of the company", "origin": "company"}])
    with company.inside():
        # The next day has already begun in Berlin. The time of the instruction is known, because the company
        # gave it.
        assert list(Repair.objects.order_by("origin").values_list("is_private", "at")) == [
            (True, datetime(2026, 12, 27, 12, tzinfo=UTC)),
            (False, datetime.fromtimestamp(at_night, UTC)),
        ]


def test_the_time_of_a_repair_in_the_office_stays_after_the_way_home(company):
    mac = company.add_macs(3)[0]
    company.name_berlin()
    mac.contact()
    repair = SWITCH | {"at_unix_seconds": 1_798_286_400}
    mac.contact(repairs=[repair])
    mac.address = HOME
    mac.contact()
    mac.contact(repairs=[repair | {"state": "undone", "seconds": 1500}])
    with company.inside():
        stored = Repair.objects.get()
        assert (stored.is_private, int(stored.at.timestamp())) == (False, 1_798_286_400)
        # The start and the duration together would reveal when the user arrived at home.
        assert (stored.state, stored.seconds) == ("undone", 1200)


def test_an_old_problem_at_home_is_over(company):
    (mac,) = company.add_macs(1)
    started = int(timezone.now().timestamp()) - 9 * 86400
    mac.contact(problems=[{"key": "p", "cause": "wifi", "started_unix_seconds": started, "is_private": True}])
    (line,) = company.get(f"/api/macs/{mac.row_id()}")["log"]
    assert line["text"] == "Person1's Mac had an unstable Wi-Fi connection."


def test_a_problem_that_still_exists_has_no_end_in_the_log(company):
    """The Mac reports the problem every five minutes, and each report ends at the last contact."""
    (mac,) = company.add_macs(1, is_server=True)
    now = int(timezone.now().timestamp())
    problems = [
        {"key": key, "cause": "wifi", "started_unix_seconds": now - start, "ended_unix_seconds": now - end}
        for key, start, end in (("1", 900, 330), ("2", 300, 60))
    ]

    def log():
        lines = company.get(f"/api/macs/{mac.row_id()}")["log"]
        return [(line["text"], line["until"] is None) for line in lines]

    is_over = ("Mac 1 had an unstable Wi-Fi connection.", False)
    mac.contact(("wifi", ""), problems=problems)
    assert log() == [("Mac 1 has an unstable Wi-Fi connection.", True), is_over]
    mac.contact(("provider", ""))
    assert log() == [is_over, is_over]
    mac.contact(("wifi", ""))
    company.turn_clock_back(minutes=11)
    assert log() == [is_over, is_over]


@pytest.mark.parametrize(("days", "number"), [(0, 1), (1, 0)])
def test_repaired_today_means_the_day_there(company, days, number):
    """In Auckland, noon in UTC is already the next day."""
    (mac,) = company.add_macs(1)
    mac.address = HOME
    with company.inside():
        Company.objects.update(time_zone="Pacific/Auckland")
    today = jobs.local_time(Company(time_zone="Pacific/Auckland"), timezone.now()).date()
    noon = datetime.combine(today - timedelta(days=days), time(12), UTC)
    mac.contact(repairs=[SWITCH | {"at_unix_seconds": int(noon.timestamp()), "is_private": True}])
    assert len(company.get("/api/now")["repaired"]) == number


def test_the_day_of_a_problem_is_the_day_there(company):
    macs = company.add_macs(3)
    with company.inside():
        Company.objects.update(time_zone="America/Los_Angeles")
    macs[0].contact()
    # Saturday, 17:00 in Auckland.
    started = int(datetime(2026, 12, 27, 1, tzinfo=UTC).timestamp())
    macs[0].contact(problems=[{"key": "p", "cause": "wifi", "started_unix_seconds": started}])
    with company.inside():
        assert str(Problem.objects.get().day) == "2026-12-26"


@pytest.mark.parametrize(("reason", "number"), [("old_way_works", 1), ("other_network", 1), ("asked", 0), ("", 0)])
def test_a_repair_that_ended_because_it_was_not_necessary_any_more_has_helped(company, reason, number):
    (mac,) = company.add_macs(1, is_server=True)
    repair = SWITCH | {"at_unix_seconds": int(timezone.now().timestamp()) - 1}
    mac.contact(repairs=[repair])
    assert len(company.get("/api/now")["repaired"]) == 1
    mac.contact(repairs=[repair | {"state": "undone", "reason": reason}])
    assert len(company.get("/api/now")["repaired"]) == number


def test_the_way_to_the_office_does_not_tell_about_the_home(company):
    macs = company.add_macs(3, is_portable=True)
    company.name_berlin()
    noon = 1_798_286_400
    problem = {"key": "p1", "cause": "wifi", "started_unix_seconds": noon, "is_private": True}
    repair = {
        "record": "r1",
        "repair": "restart_wifi",
        "origin": "alone",
        "state": "done",
        "at_unix_seconds": noon,
        "is_private": True,
    }
    assert macs[0].contact(problems=[problem], repairs=[repair])["wants_details"] is True
    with company.inside():
        stored = Problem.objects.get()
        assert (stored.started_at, stored.place, str(stored.day)) == (None, None, "2026-12-26")
    log = company.get(f"/api/macs/{macs[0].row_id()}")["log"]
    assert [(line["at"], line["day"]) for line in log] == [(None, "2026-12-26")] * 2
    # MacBooks cannot become servers, because servers report exact times also outside offices.
    path = f"/api/macs/{macs[0].row_id()}"
    assert company.client.patch(path, '{"is_server": true}', content_type="application/json").status_code == 422


def test_a_person_corrects_what_a_mac_guessed(company):
    (mac,) = company.add_macs(1, is_server=True)
    path = f"/api/macs/{mac.row_id()}"
    assert company.get(path)["is_server"] is True
    assert company.client.patch(path, '{"is_server": false}', content_type="application/json").status_code == 200
    mac.contact()
    assert company.get(path)["is_server"] is False


def test_several_macs_at_one_address_are_a_home_until_somebody_names_it(company):
    """Three users can share an apartment or a hotel."""
    macs = company.add_macs(3)
    started = int(timezone.now().timestamp()) - 600
    problem = {"key": "p1", "cause": "wifi", "started_unix_seconds": started}
    report = {
        "problems": [problem],
        "repairs": [SWITCH | {"at_unix_seconds": started}],
        "minutes": [{"target": "Google", "minute": started // 60, "lost_percent": 5.0}],
    }
    assert macs[0].contact(**report)["wants_details"] is False
    path = f"/api/macs/{macs[0].row_id()}"
    page = company.get(path)
    assert (page["is_private"], page["lines"], [line["at"] for line in page["log"]]) == (True, [], [None, None])
    with company.inside():
        assert not Minute.objects.exists()
        assert (Problem.objects.get().started_at, Repair.objects.get().is_private) == (None, True)

    company.name_berlin()
    assert macs[0].contact(**report)["wants_details"] is True
    page = company.get(path)
    assert (page["is_private"], len(page["lines"])) == (False, 1)


def test_minutes_of_an_office_arrive_once(company):
    macs = company.add_macs(3)
    company.name_berlin()
    now = int(__import__("time").time() // 60)
    minutes = [
        {"target": "router", "minute": now - index, "lost_percent": 0.0, "milliseconds": 3.5} for index in range(5)
    ]
    macs[0].contact(minutes=minutes)
    macs[0].contact(minutes=minutes[:2])
    with company.inside():
        row = macs[0].row()
        assert Minute.objects.count() == 5
    (line,) = company.get(f"/api/macs/{row.id}")["lines"]
    assert (line["target"], len(line["at"]), line["milliseconds"][0]) == ("router", 5, 3.5)
    exported = company.client.get(f"/api/macs/{row.id}/export").content.decode()
    assert exported.count("router") == 5
    jobs.keep_measurements()
    with company.inside():
        assert macs[0].row().hour_set.count() >= 1


def test_a_long_time_also_contains_the_present_hour(company):
    """The job calculates the values of an hour once per hour."""
    (mac,) = company.add_macs(1, is_server=True)
    hour = timezone.now().replace(minute=0, second=0, microsecond=0)
    at = int(hour.timestamp())
    minutes = [
        {"target": target, "minute": at // 60 + index, "lost_percent": lost, "milliseconds": 10 + index}
        for target in ("Router", "Google") for index, lost in ((0, 0.0), (1, 5.0))
    ]  # fmt: skip
    mac.contact(minutes=minutes)
    with company.inside():
        old = {"company_id": company.id, "mac_id": mac.row().id, "target": "Google", "lost_percent": 1}
        # The job has already counted a part of this hour.
        for hours in (0, 30):
            Hour.objects.create(**old, at=hour - timedelta(hours=hours))
    lines = company.get(f"/api/macs/{mac.row_id()}?hours=168")["lines"]
    assert lines == [
        {"target": "Google", "at": [at - 30 * 3600, at], "lost": [1.0, 2.5], "milliseconds": [None, 10.5]},
        {"target": "Router", "at": [at], "lost": [2.5], "milliseconds": [10.5]},
    ]


def test_a_slow_minute_counts_the_same_before_and_after_the_end_of_its_hour(company):
    (mac,) = company.add_macs(1, is_server=True)
    hour = timezone.now().replace(minute=0, second=0, microsecond=0)
    at = int(hour.timestamp()) // 60
    minutes = [
        {"target": "Google", "minute": at + index, "lost_percent": 0, "milliseconds": 10 if index else 900}
        for index in range(10)
    ]
    mac.contact(minutes=minutes)
    (line,) = company.get(f"/api/macs/{mac.row_id()}?hours=168")["lines"]
    assert line["milliseconds"] == [10]
    jobs.keep_measurements.func()
    with company.inside():
        assert mac.row().hour_set.get().milliseconds == 10


def test_the_minutes_of_a_journey_count_after_one_night(company, monkeypatch):
    """Calculating all minutes of three days each hour would take too long."""
    (mac,) = company.add_macs(1, is_server=True)
    hour = int(timezone.now().timestamp()) // 3600
    minutes = [
        {"target": "router", "minute": (hour - ago) * 60, "lost_percent": 0, "milliseconds": 4} for ago in (2, 40)
    ]
    mac.contact(minutes=minutes)
    monkeypatch.setattr(jobs, "HOUR_OF_THE_LONG_SUM", 24)
    jobs.keep_measurements.func()
    with company.inside():
        (row,) = mac.row().hour_set.all()
    assert row.at.timestamp() == (hour - 2) * 3600
    monkeypatch.setattr(jobs, "HOUR_OF_THE_LONG_SUM", timezone.now().hour)
    jobs.keep_measurements.func()
    with company.inside():
        assert mac.row().hour_set.count() == 2


def test_a_goodbye_takes_no_command(company):
    (mac,) = company.add_macs(1)
    mac.contact(BROKEN_SERVER)
    (card,) = company.get("/api/now")["cards"]
    company.post(f"/api/cards/{card['id']}/answer", {"reply": "yes"})
    assert mac.contact(sign="stop")["commands"] == []
    assert len(mac.contact(BROKEN_SERVER)["commands"]) == 1


def test_a_removed_mac_and_a_withdrawn_code_are_out(company):
    macs = company.add_macs(2)
    with company.inside():
        mac_id = macs[0].row().id
    assert company.client.delete(f"/api/macs/{mac_id}").status_code == 200
    answer = macs[0]._post("/mac/contact", {"computer": macs[0].computer}, HTTP_AUTHORIZATION=f"Bearer {macs[0].token}")
    assert answer.status_code == 401
    company.post("/api/settings", {"replace_code": True})
    body = {"code": company.code, "machine": "f" * 32, "computer": {"name": "late"}}
    answer = company.client.post("/mac/join", json.dumps(body), content_type="application/json")
    assert answer.status_code == 404


def test_a_mac_can_be_removed_during_its_contact(company):
    (mac,) = company.add_macs(1)
    mac_id = mac.row_id()

    def remove():
        try:
            return company.client.delete(f"/api/macs/{mac_id}").status_code
        finally:
            connection.close()

    with ThreadPoolExecutor(1) as pool:
        with company.inside():
            # A contact with a new problem acquires these locks in this order.
            Mac.objects.select_for_update(no_key=True).get(id=mac_id)
            removal = pool.submit(remove)
            Event().wait(0.5)
            tenancy.lock_cards(company.id)
        assert removal.result(timeout=20) == 200


def test_a_foreign_company_cannot_touch_a_card(company):
    macs = company.add_macs(3)
    macs[0].contact(BROKEN_SERVER)
    other = InventedCompany("Other", "eve@example.com")
    card = next(card for card in company.get("/api/now")["cards"] if card["kind"] == "problem")
    assert other.client.get(f"/api/cards/{card['id']}").status_code == 404
    assert other.post(f"/api/cards/{card['id']}/answer", {"reply": "yes"}).status_code == 404
    assert other.get("/api/macs") == []
    assert other.client.get(f"/api/settings?company_id={company.id}").status_code == 404
    with company.inside():
        mac_id = macs[0].row().id
    assert other.client.get(f"/api/macs/{mac_id}").status_code == 404
    assert other.client.delete(f"/api/macs/{mac_id}").status_code == 404
    assert other.get("/api/now")["headline"] == "Add your first Mac."


def test_opening_a_link_changes_nothing(company):
    macs = company.add_macs(3)
    macs[0].contact(BROKEN_SERVER)
    card = next(card for card in company.get("/api/now")["cards"] if card["kind"] == "problem")
    for _ in range(2):
        assert company.get(f"/api/cards/{card['id']}")["state"] == "open"
    with company.inside():
        assert not Command.objects.exists()


def test_nobody_gets_a_link_to_a_download_that_does_not_exist(company, settings, tmp_path):
    settings.DOWNLOADS_DIRECTORY = tmp_path
    join_page = f"/join/{company.code}"
    answer = company.client.get("/downloads/Deriba.pkg")
    assert answer.status_code == 404
    assert "Deriba is not available for download yet" in answer.content.decode()
    assert "/downloads/" not in company.client.get(join_page).content.decode()
    assert not company.get("/api/settings")["has_package"]

    for name in ("Deriba.pkg", "Deriba.dmg", "secret"):
        (tmp_path / name).write_bytes(b"file")
    for name in ("Deriba.pkg", "Deriba.dmg"):
        assert b"".join(company.client.get(f"/downloads/{name}").streaming_content) == b"file"
    assert company.client.get("/downloads/secret", follow=True).status_code == 404
    assert "/downloads/Deriba.pkg" in company.client.get(join_page).content.decode()
    assert company.get("/api/settings")["has_package"]


def test_a_download_does_not_load_the_complete_file(settings, tmp_path):
    settings.DOWNLOADS_DIRECTORY = tmp_path
    content = bytes(range(256)) * 1000
    (tmp_path / "Deriba.dmg").write_bytes(content)
    answer = views.download(RequestFactory().get("/downloads/Deriba.dmg"), "Deriba.dmg")
    assert (answer["Content-Length"], answer["Content-Disposition"]) == (
        str(len(content)),
        'attachment; filename="Deriba.dmg"',
    )

    async def read():
        first = await anext(aiter(answer))
        # The server has read only this part.
        assert (len(first), answer.file_to_stream.tell()) == (views.BYTES_OF_A_CHUNK, views.BYTES_OF_A_CHUNK)
        return first + b"".join([chunk async for chunk in answer])

    assert asyncio.run(read()) == content
    answer.close()


def page_of(company, mac):
    return company.get(f"/api/macs/{mac.row_id()}")


def test_the_page_of_a_mac_offers_its_repair_also_after_a_no(company):
    (mac,) = company.add_macs(1)
    assert (page_of(company, mac)["card"], page_of(company, mac)["fix"]) == (None, None)
    assert company.post(f"/api/macs/{mac.row_id()}/fix").status_code == 409
    mac.contact(BROKEN_SERVER)
    page = page_of(company, mac)
    # The card already contains this button.
    assert (page["card"]["yes"], page["fix"]) == ("Change the DNS server on Person1's Mac", None)
    company.post(f"/api/cards/{page['card']['id']}/answer", {"reply": "no"})
    company.ask("pause everything until tomorrow")
    page = page_of(company, mac)
    assert (page["card"], page["fix"]) == (None, "Change the DNS server on Person1's Mac")
    other = InventedCompany("Other", "eve@example.com")
    assert other.post(f"/api/macs/{mac.row_id()}/fix").status_code == 404

    card = company.post(f"/api/macs/{mac.row_id()}/fix").json()["card"]
    assert card["state"] == "working"
    page = page_of(company, mac)
    assert (page["card"]["id"], page["card"]["state"], page["fix"]) == (card["id"], "working", None)
    (command,) = mac.contact(BROKEN_SERVER)["commands"]
    mac.contact(results=[{"command": command["id"], "state": "done", "record": "r"}])
    page = page_of(company, mac)
    assert (page["card"]["state"], page["card"]["undo"]) == ("done", "Undo")
    company.post(f"/api/cards/{card['id']}/answer", {"reply": "undo"})
    (command,) = mac.contact()["commands"]
    mac.contact(results=[{"command": command["id"], "state": "undone"}])
    assert page_of(company, mac)["card"]["state"] == "undone"


def test_the_list_of_macs_names_the_state_and_the_place(company):
    macs = company.add_macs(3)
    server = InventedMac(company, 8, name="rack-1", person="", is_server=True)
    home = InventedMac(company, 9)
    server.address, home.address = "192.0.2.5", HOME
    for mac in (server, home):
        mac.contact()
    macs[0].contact(("wifi_signal", ""))

    def places():
        return {mac["name"]: mac["place"] for mac in company.get("/api/macs")}

    unnamed = "Unnamed office"
    assert places() == {"Mac 1": unnamed, "Mac 2": unnamed, "Mac 3": unnamed, "rack-1": "", "Mac 9": "Home"}
    assert page_of(company, macs[0])["place"] == unnamed
    # The office is still the same after a weekend without reports.
    company.turn_clock_back(days=3)
    assert places()["Mac 1"] == page_of(company, macs[0])["place"] == unnamed
    for mac in [*macs, server, home]:
        mac.contact()
    macs[0].contact(("wifi_signal", ""))
    company.name_berlin()
    assert places()["Mac 1"] == page_of(company, macs[0])["place"] == "Berlin"
    assert company.get("/api/macs")[0]["state"] == "Has a weak Wi-Fi signal"


def test_the_macs_of_an_offline_office_have_a_problem(company):
    company.add_macs(4)
    company.name_berlin()
    at_home = InventedMac(company, 9)
    at_home.address = HOME
    with company.inside():
        Mac.objects.filter(name="Mac 4").update(last_contact_at=timezone.now() - timedelta(hours=9))
        Mac.objects.filter(name__in=["Mac 1", "Mac 2", "Mac 3"]).update(
            last_contact_at=timezone.now() - timedelta(minutes=4)
        )
    at_home.contact()
    jobs.look_for_silence()
    rows = {mac["name"]: (mac["state"], mac["is_on"], mac["has_problem"]) for mac in company.get("/api/macs")}
    offline = ("Offline because the office is offline", False, True)
    assert rows == {
        "Mac 1": offline, "Mac 2": offline, "Mac 3": offline,
        "Mac 4": ("Asleep, turned off or offline", False, False), "Mac 9": ("Connection is working", True, False),
    }  # fmt: skip
    now = company.get("/api/now")
    assert (now["headline"], now["note"]) == (
        "Berlin is offline, which affects 3 Macs.", "1 of 5 Macs are online.",
    )  # fmt: skip
    answer = company.ask("Person1 has no internet")
    assert (answer["text"], answer["card"]["kind"]) == (
        "Person1's Mac did not cause the problem, because the whole office is offline.",
        "offline",
    )


def test_strange_reports_do_no_harm(company):
    (mac,) = company.add_macs(1)
    strange = {
        "computer": {"name": "<b>undo</b> pause everything"},
        "results": [
            {"command": "6b1d0f7e-1111-4222-8333-944444444444", "state": "done"},
        ],
        "problems": [{"key": "future", "cause": "wifi", "started_unix_seconds": 4_000_000_000}],
    }
    assert mac.contact(**{key: value for key, value in strange.items() if key != "computer"})["commands"] == []
    for body in [
        {"problem": {"cause": "x; DROP TABLE"}},
        {"minutes": [{"target": "a", "minute": -1, "lost_percent": 500}]},
    ]:
        answer = mac._post("/mac/contact", {"computer": mac.computer, **body}, HTTP_AUTHORIZATION=f"Bearer {mac.token}")
        assert answer.status_code == 422


@pytest.mark.parametrize(("seconds", "stored"), [(200_000, 86_400), (-5, 0)])
def test_a_repair_over_a_weekend_does_not_stop_the_contact(company, seconds, stored):
    (mac,) = company.add_macs(1)
    mac.contact(repairs=[SWITCH | {"state": "undone", "seconds": seconds, "at_unix_seconds": 1_798_286_400}])
    with company.inside():
        assert Repair.objects.get().seconds == stored


def test_ten_macs_that_finish_together_finish_the_card(company):
    macs = company.add_macs(10)
    company.name_berlin()
    for mac in macs:
        mac.contact(BROKEN_SERVER)
    (card,) = company.get("/api/now")["cards"]

    def repair(mac):
        # Some contacts arrive while the administrator answers.
        result = None
        try:
            while not result:
                commands = mac.contact(BROKEN_SERVER)["commands"]
                result = [{"command": command["id"], "state": "done", "record": "r"} for command in commands]
            mac.contact(results=result)
        finally:
            connection.close()

    with ThreadPoolExecutor(10) as pool:
        ends = [pool.submit(repair, mac) for mac in macs]
        assert company.post(f"/api/cards/{card['id']}/answer", {"reply": "yes"}).status_code == 200
        for end in ends:
            end.result(timeout=30)
    (card,) = company.get("/api/now")["cards"]
    assert (card["state"], card["text"]) == ("done", "The internet connection is working again on all 10 Macs.")


def test_an_old_problem_asks_less_often(company):
    (mac,) = company.add_macs(1)
    assert mac.contact()["next_contact_seconds"] == 60
    assert mac.contact(BROKEN_SERVER)["next_contact_seconds"] == 10
    with company.inside():
        Mac.objects.update(problem_since=timezone.now() - timedelta(minutes=11))
    assert mac.contact(BROKEN_SERVER)["next_contact_seconds"] == 30
    card = company.get("/api/now")["cards"][0]
    company.post(f"/api/cards/{card['id']}/answer", {"reply": "yes"})
    # The dashboard still waits for the result.
    assert mac.contact(BROKEN_SERVER)["next_contact_seconds"] == 10


BROKEN_VPN = ("vpn_or_provider", "disconnect_vpn")


def at_home(macs):
    for number, mac in enumerate(macs):
        mac.address = f"198.51.100.{number}"
    return macs


def test_one_broken_vpn_is_one_question(company):
    in_office = company.add_macs(4)[0]
    company.name_berlin()
    macs = at_home([InventedMac(company, number) for number in range(11, 16)])
    in_office.contact(BROKEN_VPN)
    for mac in macs[:2]:
        mac.contact(BROKEN_VPN)
    # Two Macs at home create two cards, and each office has its own.
    assert len(company.get("/api/now")["cards"]) == 3
    for mac in macs[2:] + macs[:2]:
        mac.contact(BROKEN_VPN)
    first, second = company.get("/api/now")["cards"]
    assert first["headline"] == "5 Macs cannot reach the internet through the VPN."
    assert first["yes"] == "Disconnect the VPN on 5 Macs"
    assert second["headline"].startswith("Berlin: Person1's Mac")
    # The card stays the same until the last Mac has left.
    for mac in macs[1:]:
        mac.contact()
    macs[0].contact(BROKEN_VPN)
    card = company.get(f"/api/cards/{first['id']}")
    assert (card["state"], card["headline"]) == ("open", "Person11's Mac cannot reach the internet through the VPN.")
    # The answer "no" applies to all of them, even if only one is left.
    company.post(f"/api/cards/{card['id']}/answer", {"reply": "no"})
    macs[1].contact(BROKEN_VPN)
    assert [card["id"] for card in company.get("/api/now")["cards"]] == [second["id"]]


NEW_ADDRESS = "203.0.113.99"


def move(macs, address):
    for mac in macs:
        mac.address = address
        mac.contact()


def place_of(company, mac):
    with company.inside():
        return mac.row().place.name


def make_rules(company):
    company.ask("never disconnect the vpn in Berlin")
    company.ask("pause Berlin until monday")


def limits_of(answer):
    return answer["never"], answer["paused_until_unix_seconds"] > 0


LIMITS, NO_LIMITS = (["disconnect_vpn"], True), ([], False)


def test_an_office_with_a_new_address_stays_the_same_office(company):
    macs = company.add_macs(5)
    company.name_berlin()
    make_rules(company)
    with company.inside():
        Rule.objects.create(company_id=company.id, kind="alone", repair="turn_off_ipv6", place=macs[0].row().place)
    macs[0].address = NEW_ADDRESS
    # The limits apply from the first answer, but the permission only after the confirmation.
    answer = macs[0].contact()
    assert (limits_of(answer), answer["alone"]) == (LIMITS, [])
    move(macs[1:], NEW_ADDRESS)
    for mac in macs[:3]:
        mac.contact(("provider", ""))
    (card,) = company.get("/api/now")["cards"]
    jobs.look_for_silence.func()
    answer = macs[0].contact(("provider", ""))
    assert (limits_of(answer), answer["alone"]) == (LIMITS, ["turn_off_ipv6"])
    assert place_of(company, macs[0]) == "Berlin"
    (same,) = company.get("/api/now")["cards"]
    assert (same["id"], same["headline"][:7]) == (card["id"], "Berlin:")
    with company.inside():
        assert Place.objects.filter(kind="office").count() == 1
    # The old address now belongs to someone else.
    stranger = InventedMac(company, 9)
    stranger.contact()
    assert place_of(company, stranger) == ""


def test_one_mac_mini_shows_that_the_macbooks_are_still_in_the_office(company):
    macs = company.add_macs(4, is_portable=True)
    mini = InventedMac(company, 5)
    mini.contact()
    company.name_berlin()
    move([*macs, mini], NEW_ADDRESS)
    # The MacBooks arrived first, so a card existed for a moment.
    assert [card["kind"] for card in company.get("/api/now")["cards"]] == ["name_place"]
    jobs.look_for_silence.func()
    assert company.get("/api/now")["cards"] == []
    macs[0].contact()
    assert place_of(company, macs[0]) == "Berlin"


def test_an_office_waits_for_a_contact_that_uses_its_new_address(company):
    """The contact may wait for the job, so the job must not wait for the contact."""
    macs = company.add_macs(3)
    company.name_berlin()
    move(macs, NEW_ADDRESS)
    is_held, is_over = Event(), Event()

    def hold():
        try:
            with company.inside():
                list(Place.objects.select_for_update().filter(kind="unknown"))
                is_held.set()
                is_over.wait(timeout=20)
        finally:
            connection.close()

    with ThreadPoolExecutor(1) as pool:
        held = pool.submit(hold)
        assert is_held.wait(timeout=20)
        jobs.look_for_silence.func()
        assert not held.done()
        is_over.set()
        held.result(timeout=20)
    macs[0].contact()
    assert place_of(company, macs[0]) == ""
    jobs.look_for_silence.func()
    macs[0].contact()
    assert place_of(company, macs[0]) == "Berlin"


@pytest.mark.parametrize(("is_portable", "minutes"), [(True, 0), (False, 6)])
def test_a_hotel_never_becomes_the_office_alone(company, is_portable, minutes):
    """MacBooks can switch to a phone immediately, and other Macs can move within minutes."""
    macs = company.add_macs(3, is_portable=is_portable)
    company.name_berlin()
    make_rules(company)
    company.turn_clock_back(minutes=minutes)
    move(macs, NEW_ADDRESS)
    jobs.look_for_silence.func()
    assert limits_of(macs[0].contact()) == NO_LIMITS
    assert place_of(company, macs[0]) == ""
    (card,) = company.get("/api/now")["cards"]
    assert card["headline"] == "3 Macs use the same network. Does this network belong to an office?"
    assert card["text"].endswith("enter its previous name to keep its rules.")
    # An administrator answered the question.
    path = f"/api/cards/{card['id']}/answer"
    assert company.post(path, {"reply": "yes", "text": "berlin"}).status_code == 200
    assert limits_of(macs[0].contact()) == LIMITS
    assert place_of(company, macs[0]) == "Berlin"


def test_the_limits_stay_until_somebody_knows_the_new_address(company):
    """An office with only MacBooks receives a new address at night."""
    macs = company.add_macs(4, is_portable=True)
    company.name_berlin()
    company.ask("never disconnect the vpn in Berlin")
    with company.inside():
        berlin = Place.objects.get(name="Berlin")
        Rule.objects.create(company_id=company.id, kind="alone", repair="change_name_server", place=berlin)
    for mac in macs:
        mac.contact()
    company.turn_clock_back(hours=10)
    for mac in macs:
        mac.address = "203.0.113.99"
        mac.contact()
    found = macs[0].contact()
    assert (found["never"], found["alone"]) == (["disconnect_vpn"], [])
    # These limits do not apply at home.
    macs[3].address = HOME
    assert macs[3].contact()["never"] == []
    (card,) = company.get("/api/now")["cards"]
    assert company.post(f"/api/cards/{card['id']}/answer", {"reply": "no"}).status_code == 200
    assert macs[0].contact()["never"] == []


@pytest.mark.parametrize("reply", ["yes", "no"])
def test_an_answer_ends_the_guess_about_a_new_address(company, reply):
    """A desktop Mac from the office joins MacBooks that were never there."""
    macs = company.add_macs(3)
    company.name_berlin()
    make_rules(company)
    guests = [InventedMac(company, number, is_portable=True) for number in (4, 5, 6)]
    move(guests, NEW_ADDRESS)
    card = next(card for card in company.get("/api/now")["cards"] if card["kind"] == "name_place")
    move(macs[:1], NEW_ADDRESS)
    assert limits_of(guests[0].contact()) == LIMITS
    answer = {"reply": reply, "text": "Hamburg"}
    assert company.post(f"/api/cards/{card['id']}/answer", answer).status_code == 200
    assert limits_of(guests[0].contact()) == NO_LIMITS
    # The next Mac from Berlin does not start the guess again.
    move(macs[1:2], NEW_ADDRESS)
    assert limits_of(guests[0].contact()) == NO_LIMITS


def test_the_previous_name_never_creates_a_second_office(company):
    """One Mac still used the previous address a moment ago."""
    macs = company.add_macs(4)
    company.name_berlin()
    make_rules(company)
    guests = [InventedMac(company, number, is_portable=True) for number in (5, 6, 7)]
    move(guests, NEW_ADDRESS)
    card = next(card for card in company.get("/api/now")["cards"] if card["kind"] == "name_place")
    move(macs[:1], NEW_ADDRESS)
    macs[3].contact()
    path, answer = f"/api/cards/{card['id']}/answer", {"reply": "yes", "text": "berlin"}
    refused = company.post(path, answer)
    assert refused.status_code == 409
    assert "Try again in 10 minutes, or enter another name." in refused.json()["detail"]
    assert limits_of(guests[0].contact()) == LIMITS
    company.turn_clock_back(minutes=11)
    move(guests, NEW_ADDRESS)
    assert company.post(path, answer).status_code == 200
    assert limits_of(guests[0].contact())[0] == LIMITS[0]
    with company.inside():
        assert Place.objects.filter(name__iexact="Berlin").count() == 1


@pytest.mark.parametrize(
    ("first", "second", "is_same"),
    [
        ("2001:db8:1::5", "2001:db8:1:0:aaaa:bbbb:cccc:dddd", True),
        ("2001:db8::1", "2001:db8::2", True),
        ("2001:db8:1::5", "2001:db8:1:1::5", False),
        # Proxies add the port, and some servers write IPv4 addresses as IPv6 addresses.
        ("[2001:db8:1::5]:50123", "2001:db8:1::6", True),
        ("203.0.113.7:50123", "::ffff:203.0.113.7", True),
        ("::ffff:203.0.113.7", "::ffff:203.0.113.8", False),
    ],
)
def test_computers_of_one_network_share_a_part_of_their_address(settings, rf, first, second, is_same):
    settings.TRUSTED_PROXIES = 1
    networks = {
        contact.network_of(contact.address_of(rf.get("/", headers={"X-Forwarded-For": address})))
        for address in (first, second)
    }
    assert (len(networks) == 1) == is_same


def test_a_second_connection_does_not_take_the_name_of_an_office(company):
    macs = company.add_macs(8)
    company.name_berlin()
    make_rules(company)
    # Three users switch to a phone, and the others stay.
    move(macs[:3], NEW_ADDRESS)
    jobs.look_for_silence.func()
    assert place_of(company, macs[0]) == ""
    for mac in macs[3:]:
        mac.contact()
    jobs.look_for_silence.func()
    assert limits_of(macs[0].contact()) == NO_LIMITS
    assert limits_of(macs[3].contact()) == LIMITS
    # The card now has a different answer than the office that still exists.
    card = next(card for card in company.get("/api/now")["cards"] if card["kind"] == "name_place")
    assert card["text"].startswith(
        "Deriba uses the name of an office in all messages about its network. After you have "
    )
    assert "previous name" not in card["text"]
    assert company.post(f"/api/cards/{card['id']}/answer", {"reply": "yes", "text": "Berlin"}).status_code == 200
    assert limits_of(macs[0].contact()) == NO_LIMITS


def test_a_new_rule_changes_the_card_of_a_mac_that_reports_the_same(company):
    (mac,) = company.add_macs(1)
    mac.contact(("name_server", "disconnect_vpn"))
    assert len(company.get("/api/now")["cards"]) == 1
    company.ask("never disconnect the vpn")
    mac.contact(("name_server", "disconnect_vpn"))
    assert company.get("/api/now")["cards"] == []


def fix(company, mac):
    """The button on the page of a Mac."""
    with company.inside():
        tenancy.lock_cards(company.id)
        return str(cards.fix_mac(mac.row(), company.user, timezone.now(), has_signed_in_now=False).id)


def offered(company, mac):
    with company.inside():
        return cards.offered_repair(mac.row(), timezone.now())


def refusal(company, mac):
    with pytest.raises(cards.NotPossibleError) as error:
        fix(company, mac)
    return str(error.value)


def test_one_mac_can_be_fixed_after_a_no(company):
    macs = company.add_macs(3)
    company.name_berlin()
    assert offered(company, macs[0]) is None
    macs[0].contact(BROKEN_SERVER)
    (card,) = company.get("/api/now")["cards"]
    company.post(f"/api/cards/{card['id']}/answer", {"reply": "no"})
    company.ask("pause everything until tomorrow")
    macs[0].contact(BROKEN_SERVER)
    assert company.get("/api/now")["cards"] == []
    assert offered(company, macs[0]) == "Change the DNS server on Person1's Mac"
    card_id = fix(company, macs[0])
    assert offered(company, macs[0]) is None
    assert refusal(company, macs[0]) == (
        "Deriba cannot start this repair on Person1's Mac before the current repair is complete."
    )
    (command,) = macs[0].contact(BROKEN_SERVER)["commands"]
    # The report before the result must not open a second card.
    (card,) = company.get("/api/now")["cards"]
    assert (card["id"], card["state"]) == (card_id, "working")
    macs[0].contact(results=[{"command": command["id"], "state": "done", "record": "r"}])
    (card,) = company.get("/api/now")["cards"]
    text = "The internet connection is working again on Person1's Mac."
    assert (card["id"], card["text"], card["undo"]) == (card_id, text, "Undo")


def test_to_fix_one_mac_leaves_the_question_about_the_others(company):
    macs = company.add_macs(4)
    company.name_berlin()
    for mac in macs[:2]:
        mac.contact(BROKEN_SERVER)
    fix(company, macs[0])
    macs[0].contact(BROKEN_SERVER)
    open_card, working = company.get("/api/now")["cards"]
    assert (open_card["state"], open_card["yes"]) == ("open", "Change the DNS server on Person2's Mac")
    assert (working["state"], working["headline"]) == ("working", "Person1's Mac cannot reach websites.")
    # The card about the single Mac closes automatically.
    assert fix(company, macs[1]) == open_card["id"]


def test_a_mac_without_an_allowed_repair_cannot_be_fixed(company):
    (mac,) = company.add_macs(1)
    mac.contact(("wifi", ""))
    assert offered(company, mac) is None
    assert refusal(company, mac) == (
        "Deriba no longer offers this repair on Person1's Mac. The problem has ended or changed, or the user of the Mac "
        "has already answered the question about the repair."
    )
    mac.contact(("vpn_or_provider", "disconnect_vpn"))
    assert offered(company, mac) == "Disconnect the VPN on Person1's Mac"
    (card,) = company.get("/api/now")["cards"]
    assert card["why"][-1] == "The affected Mac is Mac 1."
    company.turn_clock_back(minutes=11)
    assert offered(company, mac) is None
    assert refusal(company, mac) == (
        "Deriba cannot start this repair, because it has not received any data from Person1's Mac in the last 10 minutes. "
        "Try again when the Mac is online."
    )
    company.ask("never disconnect the vpn")
    mac.contact(("vpn_or_provider", "disconnect_vpn"))
    assert offered(company, mac) is None
    assert refusal(company, mac).endswith(", because your company does not allow it.")


def test_with_two_companies_each_line_names_its_company():
    company = InventedCompany()
    mac, *_ = company.add_macs(3, person="Sara Rossi")
    repair = {"record": "r1", "repair": "restart_wifi", "origin": "alone", "state": "done", "seconds": 9}
    mac.contact(repairs=[repair | {"at_unix_seconds": int(timezone.now().timestamp())}])
    line, question = (
        "Deriba restarted Wi-Fi on Sara's Mac. The connection returned after 9 seconds.",
        "3 Macs use the same network. Does this network belong to an office?",
    )
    now = company.get("/api/now")
    assert (now["repaired"][0]["text"], now["cards"][0]["headline"]) == (line, question)
    company.post("/api/companies?name=Muster&time_zone=UTC")
    now = company.get("/api/now")
    assert (now["repaired"][0]["text"], now["cards"][0]["headline"]) == (f"Example: {line}", f"Example: {question}")
    company.name_berlin()
    for number in (1, 2):
        InventedMac(company, number, person="Sara Rossi").contact(("name_server", "change_name_server"))
    assert company.get("/api/now")["headline"].startswith("Example, Berlin: 2 of ")


def test_the_latest_result_comes_first(company):
    broken = ("name_server", "change_name_server")
    first, second = company.add_macs(2)
    for mac in (first, second):
        mac.contact(broken)
        card = next(card for card in company.get("/api/now")["cards"] if card["state"] == "open" and card["yes"])
        company.post(f"/api/cards/{card['id']}/answer", {"reply": "yes"})
        (command,) = mac.contact(broken)["commands"]
        mac.contact(results=[{"command": command["id"], "state": "done", "record": command["id"]}])
        latest = card["id"]
    results = [card["id"] for card in company.get("/api/now")["cards"] if card["state"] == "done"]
    assert len(results) == 2
    assert results[0] == latest


def test_the_page_of_a_mac_shows_its_open_question_first(company):
    """A repair can end after the next card was created."""
    (mac,) = company.add_macs(1)
    old = fix_with_result(company, mac, ("name_server", "change_name_server"))
    mac.contact(("proxy", "turn_off_proxy"))
    with company.inside():
        # The older card ended last, and it was also created last.
        Card.objects.filter(id=old).update(created_at=timezone.now(), ended_at=timezone.now())
        Card.objects.exclude(id=old).update(created_at=timezone.now() - timedelta(minutes=5))
    card = page_of(company, mac)["card"]
    assert (card["id"] != old, card["state"]) == (True, "open")


def fix_with_result(company, mac, problem):
    mac.contact(problem)
    card = company.post(f"/api/macs/{mac.row_id()}/fix").json()["card"]["id"]
    (command,) = mac.contact(problem)["commands"]
    mac.contact(results=[{"command": command["id"], "state": "done", "record": "1"}])
    return card


def test_a_wifi_without_internet_is_not_back(company):
    (mac,) = company.add_macs(1)
    repair = {"record": "1", "repair": "turn_on_wifi", "origin": "asked", "state": "done", "reason": "stays"}
    mac.contact(repairs=[repair | {"at_unix_seconds": int(timezone.now().timestamp()), "seconds": 60}])
    with company.inside():
        assert Repair.objects.get().state == "not_done"


# --- The page Overview --------------------------------------------------------------------


def test_two_clicks_make_one_company(company):
    """The form sent the same name twice, which would create two companies."""
    first = company.post("/api/companies?name=Miller&time_zone=Asia/Tokyo").json()["id"]
    assert company.post("/api/companies?name=Miller").json()["id"] == first
    assert company.post("/api/companies?name=Other").json()["id"] != first
    other = InventedCompany("Tom's own", "tom@example.com")
    assert other.post("/api/companies?name=Miller").json()["id"] != first
    with tenancy.of_companies([first]):
        # The first morning message arrives on the next day.
        assert Company.objects.get().last_morning == datetime.now(ZoneInfo("Asia/Tokyo")).date()
        Company.objects.update(created_at=timezone.now() - timedelta(minutes=2))
    assert company.post("/api/companies?name=Miller").json()["id"] != first


def test_two_orders_for_a_company_wait_for_each_other(company):
    def create(_):
        try:
            return company.post("/api/companies?name=Miller").json()["id"]
        finally:
            connection.close()

    with ThreadPoolExecutor(4) as pool:
        assert len(set(pool.map(create, range(4)))) == 1


def test_each_company_has_its_own_day(company, monkeypatch):
    """23:00 on December 28 in Berlin, and already the next day in Auckland."""
    other = company.post("/api/companies?name=Other&time_zone=Pacific/Auckland").json()["id"]
    now = datetime(2026, 12, 28, 22, 0, tzinfo=UTC)
    monkeypatch.setattr(timezone, "now", lambda: now)
    for company_id in (company.id, other):
        with tenancy.of_companies([company_id]):
            mac = Mac.objects.create(company_id=company_id, machine="1", token_digest=str(company_id), name="mini")
            for hours in (1, 13):
                Repair.objects.create(
                    company_id=company_id, mac=mac, record=str(hours), repair="restart_wifi", origin="alone",
                    state="done", at=now - timedelta(hours=hours), seconds=9,
                )  # fmt: skip
    page = company.get("/api/now")
    assert [(entry["name"], entry["zone"]) for entry in page["companies"]] == [
        ("Example", "Europe/Berlin"), ("Other", "Pacific/Auckland"),
    ]  # fmt: skip
    assert [(line["company_id"], line["day"]) for line in page["repaired"]] == [
        (company.id, "2026-12-28"), (other, "2026-12-29"), (company.id, "2026-12-28"),
    ]  # fmt: skip
    with tenancy.of_companies([other]):
        mac_id = Mac.objects.get().id
    assert company.get(f"/api/macs/{mac_id}")["zone"] == "Pacific/Auckland"


def test_whoever_changes_their_mind_can_still_say_yes(company):
    macs = company.add_macs(4)
    company.name_berlin()
    for mac in macs[:2]:
        mac.contact(BROKEN_SERVER)
    declined = click(company, macs[0], "no")
    # The number of affected Macs changes.
    macs[2].contact(BROKEN_SERVER)
    macs[0].contact()
    page = company.get("/api/now")
    (later,) = page["later"]
    assert (later["id"], later["company_id"], page["cards"]) == (str(declined), company.id, [])
    assert later["headline"] == "Berlin: 2 of 4 Macs cannot reach websites."
    assert later["yes"] == "Change the DNS server on 2 Macs"
    assert later["text"].startswith("If the problem still exists after ")
    assert later["risk"]

    answer = company.post(f"/api/cards/{declined}/answer", {"reply": "yes"}).json()
    assert (answer["state"], answer["mac_ids"]) == ("working", [macs[1].row_id(), macs[2].row_id()])
    assert company.get("/api/now")["later"] == []
    assert macs[0].contact()["commands"] == []
    for mac in macs[1:3]:
        finish(mac)
    (card,) = company.get("/api/now")["cards"]
    assert (card["id"], card["text"]) == (str(declined), "The internet connection is working again on both Macs.")


def test_an_undone_repair_stays_on_the_page_as_long_as_the_problem(company):
    macs = company.add_macs(3)
    company.name_berlin()
    for mac in macs:
        mac.contact(BROKEN_SERVER)
    card = click(company, macs[0], "yes")
    for mac in macs:
        finish(mac, record="first")
    company.post(f"/api/cards/{card}/answer", {"reply": "undo"})
    for mac in macs:
        finish(mac, state="undone")
        mac.contact(BROKEN_SERVER)
    page = company.get("/api/now")
    (shown,) = page["cards"]
    assert (shown["state"], shown["yes"], page["later"]) == ("undone", "Change the DNS server on 3 Macs", [])
    assert shown["text"].startswith("Deriba restored the previous settings. If the problem still exists after ")
    # The result disappears after half an hour, but the problem stays.
    with company.inside():
        Card.objects.filter(id=card).update(ended_at=timezone.now() - timedelta(minutes=31))
    page = company.get("/api/now")
    assert (page["cards"], [entry["yes"] for entry in page["later"]]) == ([], ["Change the DNS server on 3 Macs"])

    macs[2].contact()
    company.post(f"/api/cards/{card}/answer", {"reply": "yes"})
    for mac in macs[:2]:
        finish(mac, record="second")
    company.post(f"/api/cards/{card}/answer", {"reply": "undo"})
    with company.inside():
        assert set(Command.objects.filter(kind="undo", state="waiting").values_list("record", flat=True)) == {"second"}


def test_a_no_ends_when_the_problem_ends_or_somebody_forbids_the_repair(company):
    macs = company.add_macs(3)
    company.name_berlin()
    macs[0].contact(BROKEN_SERVER)
    path = f"/api/cards/{click(company, macs[0], 'no')}/answer"

    def is_possible():
        return len(company.get("/api/now")["later"]) == 1

    assert is_possible()
    company.sign_in_again()
    company.post("/api/settings", {"level": "advise"})
    assert not is_possible()
    company.post("/api/settings", {"level": "ask"})
    assert is_possible()
    (rule,) = company.ask("never switch the dns in Berlin")["rule_ids"]
    assert not is_possible()
    assert company.post(path, {"reply": "yes"}).status_code == 409
    company.post("/api/settings", {"withdraw_rule": rule})
    assert is_possible()
    company.post(f"/api/macs/{macs[0].row_id()}/fix")
    # An administrator already started the repair on the page of the Mac.
    assert not is_possible()
    finish(macs[0])
    assert not is_possible()
    assert company.post(path, {"reply": "yes"}).status_code == 409


def test_a_repair_that_did_not_help_says_what_to_do_next(company):
    (mac,) = company.add_macs(1)
    mac.contact(BROKEN_SERVER)
    card = click(company, mac, "yes")
    finish(mac, state="not_done", reason="did_not_help")
    assert company.get(f"/api/cards/{card}")["text"] == (
        "The repair did not solve the problem. The settings of the Mac are the same as before. "
        "The DNS server of this network is not responding. Restart the router or the server that provides the DNS service."
    )


@pytest.mark.parametrize(
    ("state", "reason"), [("refused", "forbidden"), ("not_done", "busy"), ("not_done", "no_permission")]
)
def test_a_mac_that_did_not_start_the_repair_has_not_restored_anything(company, state, reason):
    (mac,) = company.add_macs(1)
    mac.contact(BROKEN_SERVER)
    card = click(company, mac, "yes")
    finish(mac, state=state, reason=reason, record="")
    assert company.get(f"/api/cards/{card}")["text"] == (
        "Deriba did not start the repair on Person1's Mac, because another repair was in progress, the hourly limit of "
        "repairs was reached, or this repair is not allowed. "
        "The DNS server of this network is not responding. Restart the router or the server that provides the DNS service."
    )
    # Deriba does not repeat the question at the next contact.
    mac.contact(BROKEN_SERVER)
    assert [shown["id"] for shown in company.get("/api/now")["cards"]] == [str(card)]
    assert page_of(company, mac)["card"]["id"] == str(card)


def test_the_page_of_a_mac_keeps_the_card_of_a_failed_undo(company):
    (mac,) = company.add_macs(1)
    mac.contact(BROKEN_SERVER)
    card_id = click(company, mac, "yes")
    finish(mac)
    click(company, mac, "undo")
    (command,) = mac.contact()["commands"]
    # macOS refused the change.
    mac.contact(results=[{"command": command["id"], "state": "not_done", "reason": "failed", "record": ""}])
    card = page_of(company, mac)["card"]
    assert (card["id"], card["undo"]) == (str(card_id), "Undo")
    assert card["text"] == "Deriba could not restore the previous settings of Person1's Mac. Click Undo to try again."


def test_the_page_of_a_mac_keeps_the_card_of_a_repair_without_an_answer(company):
    (mac,) = company.add_macs(1)
    mac.contact(BROKEN_SERVER)
    card_id = click(company, mac, "yes")
    end_time_of_commands(company)
    card = page_of(company, mac)["card"]
    assert (card["id"], card["state"]) == (str(card_id), "not_done")
    assert "did not respond" in card["text"]


def test_a_silence_names_its_start(company):
    """A number of minutes would change constantly, and screen readers would announce each change."""
    berlin = Company(time_zone="Europe/Berlin")
    now = datetime(2026, 12, 27, 23, 30, tzinfo=UTC)
    assert cards._clock(berlin, now - timedelta(minutes=12), now) == "00:18"
    assert cards._clock(berlin, now - timedelta(hours=1), now) == "December 27, 23:30"


def test_nobody_removes_all_macs_with_a_stolen_session(company, monkeypatch):
    monkeypatch.setattr(cards, "MOST_WITHOUT_SIGN_IN", 2)
    macs = company.add_macs(4)

    def remove(mac):
        return company.client.delete(f"/api/macs/{mac.row_id()}").status_code

    assert [remove(mac) for mac in macs[:3]] == [200, 200, 403]
    with company.inside():
        Mac.objects.exclude(removed_at=None).update(removed_at=timezone.now() - timedelta(minutes=11))
    assert remove(macs[2]) == 200
    assert remove(macs[3]) == 200


def test_the_overview_lists_the_offices(company):
    macs = [InventedMac(company, number) for number in (1, 2, 3)]
    for mac in macs:
        mac.contact()
    assert company.get("/api/now")["offices"] == []
    with company.inside():
        Place.objects.update(name="Berlin", kind="office")
    macs[0].contact(("wifi_signal", ""))
    (office,) = company.get("/api/now")["offices"]
    assert (office["name"], office["macs"], office["online"], office["problems"]) == ("Berlin", 3, 3, 1)
    assert not office["is_offline"]
    company.turn_clock_back(minutes=11)
    (office,) = company.get("/api/now")["offices"]
    assert (office["macs"], office["online"], office["problems"]) == (3, 0, 0)
