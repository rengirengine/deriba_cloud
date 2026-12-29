"""Recipients and times of the messages."""

import io
import json
import logging
import re
import traceback
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
from django.core import mail
from django.core.cache import cache
from django.test import Client
from django.utils import timezone
from procrastinate.contrib.django.models import ProcrastinateJob

from fleet import cards, jobs, limits, messages, quiet_log
from fleet.models import Card, Company, Cost, Figure, Mac, Membership, Place, Rule, User
from fleet.secret_text import encrypt

from .company import InventedCompany, InventedMac

pytestmark = pytest.mark.django_db(transaction=True)
BROKEN_SERVER = ("name_server", "change_name_server")
SLACK = "https://hooks.slack.com/services/T0/B0/invented"


@pytest.fixture
def company(no_jobs):
    company = InventedCompany()
    with company.inside():
        # The first morning message was sent yesterday.
        Company.objects.update(last_morning=timezone.now() - timedelta(days=1))
    return company


def invite(company, email):
    return company.post("/api/team/invite", {"company_id": company.id, "email": email, "role": "helper"})


def invited(company):
    return [entry["email"] for entry in company.get(f"/api/team?company_id={company.id}")["invited"]]


@pytest.fixture
def posted(monkeypatch):
    """The messages to Slack and Teams."""
    sent = []

    def post(address, json, **_):
        sent.append((address, json))
        return httpx.Response(200, request=httpx.Request("POST", address))

    monkeypatch.setattr(httpx, "post", post)
    return sent


DONE: set[int] = set()


def run_jobs() -> None:
    """Runs all waiting jobs once, including those that are scheduled for later."""
    while waiting := [job for job in ProcrastinateJob.objects.order_by("id") if job.id not in DONE]:
        for job in waiting:
            DONE.add(job.id)
            getattr(jobs, job.task_name.rsplit(".", 1)[1]).func(**job.args)


def test_a_problem_that_stays_sends_one_message_with_a_link(company):
    macs = company.add_macs(4)
    company.name_berlin()
    for mac in macs[:3]:
        mac.contact(BROKEN_SERVER)
    job = ProcrastinateJob.objects.get()
    assert job.scheduled_at > timezone.now() + timedelta(seconds=100)
    run_jobs()
    (message,) = mail.outbox
    card = company.get("/api/now")["cards"][0]
    assert message.to == ["lena@example.com"]
    assert message.subject == "Berlin: 3 of 4 Macs cannot reach websites."
    assert f"/card/{card['id']}" in message.body
    assert "Review repair" in message.body


def test_a_broken_vpn_is_one_message(company):
    macs = company.add_macs(4)
    for _ in range(2):
        for number, mac in enumerate(macs):
            mac.address = f"198.51.100.{number}"
            mac.contact(("vpn_or_provider", "disconnect_vpn"))
    run_jobs()
    assert [message.subject for message in mail.outbox] == ["4 Macs cannot reach the internet through the VPN."]


def test_a_short_problem_and_a_problem_without_a_question_are_silent(company):
    macs = company.add_macs(4)
    company.name_berlin()
    macs[0].contact(BROKEN_SERVER)
    macs[0].contact()
    for mac in macs:
        mac.contact(("provider", ""))
    run_jobs()
    assert mail.outbox == []


def test_slack_hears_who_answered(company, posted):
    company.sign_in_again()
    assert company.post("/api/settings", {"slack_webhook": SLACK}).status_code == 200
    macs = company.add_macs(3)
    company.name_berlin()
    macs[0].contact(BROKEN_SERVER)
    run_jobs()
    card = company.get("/api/now")["cards"][0]
    company.post(f"/api/cards/{card['id']}/answer", {"reply": "yes"})
    run_jobs()
    texts = [json.dumps(body) for address, body in posted if address == SLACK]
    assert len(texts) == 2
    assert "Review repair" in texts[0]
    assert "Lena approved the repair." in texts[1]
    assert mail.outbox == []


def test_slack_gets_the_beginning_of_a_long_message(company, posted):
    """Slack refuses more than 3,000 characters in one block."""
    company.sign_in_again()
    company.post("/api/settings", {"slack_webhook": SLACK})
    lines = [f"R&D: Mac {number} cannot reach websites." for number in range(1, 101)]
    for number in (3, 100):
        text = "\n".join(lines[:number])
        jobs.send_message.func(company.id, "slack", "Good morning.", text, "https://example.com", "Open")
    short, long = [body["blocks"][0]["text"]["text"].split("\n") for _, body in posted]
    escaped = [line.replace("&", "&amp;") for line in lines]
    assert short == ["*Good morning.*", *escaped[:3]]
    assert len("\n".join(long)) <= 3000
    end = "This message is too long for Slack. Open the dashboard to see the remaining entries."
    assert long == ["*Good morning.*", *escaped[: len(long) - 2], end]
    assert len(long) > 50


def test_the_team_hears_until_when_a_question_waits(company):
    (mac,) = company.add_macs(1)
    mac.contact(BROKEN_SERVER)
    run_jobs()
    (card,) = company.get("/api/now")["cards"]
    company.post(f"/api/cards/{card['id']}/answer", {"reply": "no"})
    run_jobs()
    assert "Lena postponed the repair. If the problem still exists after " in mail.outbox[-1].body
    # The question has already been answered.
    assert "Review repair:" not in mail.outbox[-1].body


def test_addresses_of_other_servers_are_refused(company):
    company.sign_in_again()
    for address in ["http://169.254.169.254/latest", "https://hooks.slack.com.evil.example/x", "https://localhost/x"]:
        assert company.post("/api/settings", {"slack_webhook": address}).status_code == 422, address
        assert company.post("/api/settings", {"teams_webhook": address}).status_code == 422, address
    assert messages.is_teams("https://prod-1.westeurope.logic.azure.com:443/workflows/1")
    assert not messages.is_teams("https://evil.example/.logic.azure.com")
    assert not messages.is_teams("https://logic.azure.com@evil.example/")


def test_an_offline_office_is_one_message_and_not_forty(company, posted):
    macs = company.add_macs(8)
    company.name_berlin()
    company.turn_clock_back(minutes=4)
    jobs.look_for_silence.func()
    jobs.look_for_silence.func()
    (card,) = company.get("/api/now")["cards"]
    assert card["headline"] == "Berlin is offline, which affects 8 Macs."
    assert card["copy"]["label"] == "Copy report for the provider"
    here = jobs.local_time(Company(time_zone="Europe/Berlin"), timezone.now() - timedelta(minutes=4))
    assert f"Our office Berlin has been offline since {here:%Y-%m-%d %H:}" in card["copy"]["text"]
    assert "(time zone Europe/Berlin)" in card["copy"]["text"]
    assert "Person" not in card["copy"]["text"]
    run_jobs()
    (message,) = mail.outbox
    assert "Restart the router by unplugging its power cable for 10 seconds." in message.body
    macs[0].contact()
    jobs.look_for_silence.func()
    run_jobs()
    assert mail.outbox[-1].subject.startswith("Berlin is online again after an outage of ")


def test_a_long_outage_has_a_date_and_a_duration(company):
    company.add_macs(5)
    company.name_berlin()
    company.turn_clock_back(minutes=4)
    jobs.look_for_silence.func()
    since = timezone.now() - timedelta(hours=49)
    with company.inside():
        offline = Card.objects.get(kind="offline")
        offline.details["since"] = since.isoformat()
        offline.save()
    (card,) = company.get("/api/now")["cards"]
    here = jobs.local_time(Company(time_zone="Europe/Berlin"), since)
    last = f"on {here:%B %-d} at {here:%H:%M}"
    assert card["why"] == [f"Deriba lost contact with 5 Macs within two minutes and received the last data {last}."]
    assert card["text"].startswith(
        f"Deriba has not received any data from the affected Macs since {here:%B %-d, %H:%M}, "
    )
    for minutes, duration in ((1, "1 minute"), (60, "1 hour"), (1565, "26 hours and 5 minutes")):
        offline.ended_at = since + timedelta(minutes=minutes)
        with company.inside():
            headline = cards.view(offline, timezone.now())["headline"]
        assert headline == f"Berlin is online again after an outage of {duration}."


def test_an_office_is_back_also_with_a_new_address(company):
    macs = company.add_macs(5)
    company.name_berlin()
    company.turn_clock_back(minutes=4)
    jobs.look_for_silence.func()
    run_jobs()
    company.turn_clock_back(hours=2)
    # Macs that report from home do not end the outage of the office.
    for number, mac in enumerate(macs[:2]):
        mac.address = f"198.51.100.{number}"
        mac.contact()
    jobs.look_for_silence.func()
    assert company.get("/api/now")["headline"] == "Berlin is offline, which affects 5 Macs."
    for mac in macs[2:]:
        mac.address = "203.0.113.99"
        mac.contact()
    jobs.look_for_silence.func()
    assert [card["kind"] for card in company.get("/api/now")["cards"]] == ["name_place"]
    run_jobs()
    assert mail.outbox[-1].subject.startswith("Berlin is online again after an outage of ")


@pytest.mark.parametrize("order", ["pause Berlin until monday", "pause everything until monday"])
def test_a_paused_office_sends_no_messages(company, monkeypatch, order):
    """A power failure disconnects the whole office."""
    macs = company.add_macs(4)
    company.name_berlin()
    company.ask(order)
    company.turn_clock_back(minutes=4)
    jobs.look_for_silence.func()
    # The dashboard still displays the outage.
    assert company.get("/api/now")["headline"] == "Berlin is offline, which affects 4 Macs."
    monkeypatch.setattr(jobs, "MORNING_HOUR", 0)
    jobs.say_good_morning.func()
    run_jobs()
    macs[0].contact()
    jobs.look_for_silence.func()
    run_jobs()
    assert mail.outbox == []


def test_after_a_pause_the_morning_message_names_the_outage(company, monkeypatch):
    company.add_macs(4)
    company.name_berlin()
    company.ask("pause Berlin until monday")
    company.turn_clock_back(minutes=4)
    jobs.look_for_silence.func()
    run_jobs()
    assert mail.outbox == []
    company.ask("continue Berlin")
    monkeypatch.setattr(jobs, "MORNING_HOUR", 0)
    jobs.say_good_morning.func()
    run_jobs()
    assert [message.subject for message in mail.outbox] == ["Good morning. Berlin is offline, which affects 4 Macs."]


def end_the_pause(company, how):
    if how == "continue":
        company.ask("continue Berlin")
    else:
        with company.inside():
            Rule.objects.update(until=timezone.now())


@pytest.mark.parametrize("how", ["continue", "the time ends"])
def test_whoever_ends_a_pause_hears_of_the_outage(company, how):
    company.add_macs(4)
    company.name_berlin()
    company.ask("pause Berlin for 2 hours")
    company.turn_clock_back(minutes=4)
    for _ in range(2):
        jobs.look_for_silence.func()
        run_jobs()
    assert mail.outbox == []
    end_the_pause(company, how)
    for _ in range(2):
        jobs.look_for_silence.func()
        run_jobs()
    assert [message.subject for message in mail.outbox] == ["Berlin is offline, which affects 4 Macs."]


def test_a_pause_does_not_swallow_a_problem_from_before(company):
    macs = company.add_macs(4)
    company.name_berlin()
    macs[0].contact(BROKEN_SERVER)
    company.ask("pause Berlin for 2 hours")
    run_jobs()
    end_the_pause(company, "continue")
    jobs.look_for_silence.func()
    run_jobs()
    assert mail.outbox == []
    with company.inside():
        Card.objects.filter(kind="problem").update(created_at=timezone.now() - jobs.TIME_BEFORE_MESSAGE)
    jobs.look_for_silence.func()
    run_jobs()
    assert len(mail.outbox) == 1


def test_a_pause_that_ends_at_night_wakes_nobody(company, monkeypatch):
    company.add_macs(1, is_server=True)
    monkeypatch.setattr(jobs, "is_night", lambda *_: False)
    company.ask("pause Mac 1 for 2 hours")
    company.turn_clock_back(minutes=12)
    jobs.look_for_silence.func()
    end_the_pause(company, "the time ends")
    monkeypatch.setattr(jobs, "is_night", lambda *_: True)
    jobs.look_for_silence.func()
    run_jobs()
    assert mail.outbox == []
    monkeypatch.setattr(jobs, "is_night", lambda *_: False)
    jobs.look_for_silence.func()
    run_jobs()
    (message,) = mail.outbox
    assert message.subject.startswith("Mac 1 has not responded")


def test_no_job_starts_before_its_card_exists(company):
    """The worker stores its jobs over a separate connection."""
    company.add_macs(4)
    company.name_berlin()
    with company.inside():
        place = Place.objects.get(name="Berlin")
        broken = Card.objects.create(company_id=company.id, kind="problem", key="1", repair="disconnect_vpn")
        provider = Card.objects.create(company_id=company.id, kind="problem", key="2", cause="provider")
        offline = Card.objects.create(company_id=company.id, kind="offline", key="3", place=place)
        jobs.announce(broken)
        jobs.announce(provider)
        jobs._end_offline(offline, timezone.now())
        assert not ProcrastinateJob.objects.exists()
    assert [job.args["card_id"] for job in ProcrastinateJob.objects.order_by("id")] == [
        str(broken.id), str(provider.id), str(offline.id),
    ]  # fmt: skip


def test_a_paused_server_sends_no_message(company, monkeypatch):
    monkeypatch.setattr(jobs, "is_night", lambda *_: False)
    company.add_macs(2, is_server=True)
    company.ask("pause Mac 1 until monday")
    company.turn_clock_back(minutes=12)
    jobs.look_for_silence.func()
    run_jobs()
    (message,) = mail.outbox
    assert message.subject.startswith("Mac 2 has not responded since ")


def test_whoever_has_several_companies_reads_the_name(company, monkeypatch):
    company.add_macs(3)
    company.name_berlin()

    def subjects():
        mail.outbox.clear()
        with company.inside():
            Card.objects.filter(kind="offline").delete()
            Company.objects.update(last_morning=None)
        company.turn_clock_back(minutes=4)
        jobs.look_for_silence.func()
        monkeypatch.setattr(jobs, "MORNING_HOUR", 0)
        jobs.say_good_morning.func()
        jobs.send_limit.func(company.id)
        run_jobs()
        assert any(f"/app/settings/?company={company.id}" in message.body for message in mail.outbox)
        return {message.subject for message in mail.outbox}

    offline = "Berlin is offline, which affects 3 Macs."
    limit = "Your company has reached its monthly limit for Claude."
    assert subjects() == {offline, f"Good morning. {offline}", limit}
    other = company.post("/api/companies?name=Miller").json()["id"]
    assert subjects() == {
        f"Example, {offline}", f"Good morning, Example. {offline}", "Example has reached its monthly limit for Claude.",
    }  # fmt: skip
    # Access to the other company must end with the query.
    with company.inside():
        assert messages.names_company(Company.objects.get())
        assert not Company.objects.filter(id=other).exists()
        assert Membership.objects.count() == 1


def test_only_the_owners_hear_of_the_budget(company, posted):
    company.add_person("admin", "Mia")
    company.add_person("owner", "Tom")
    with company.inside():
        Company.objects.update(slack_webhook=encrypt(SLACK))
    jobs.send_limit.func(company.id)
    run_jobs()
    (message,) = mail.outbox
    assert (sorted(message.to), posted) == (["lena@example.com", "tom@example.com"], [])


def test_an_office_without_macs_is_not_offline(company):
    macs = company.add_macs(3)
    company.name_berlin()
    company.turn_clock_back(minutes=4)
    jobs.look_for_silence.func()
    assert company.get("/api/now")["headline"] == "Berlin is offline, which affects 3 Macs."
    for mac in macs:
        company.client.delete(f"/api/macs/{mac.row_id()}")
    jobs.look_for_silence.func()
    assert company.get("/api/now")["cards"] == []


def test_an_interruption_of_this_server_is_no_outage_of_the_offices(company, monkeypatch):
    other = InventedCompany("Other", "tom@example.com")
    returned, *_ = company.add_macs(4)
    other.add_macs(4, is_server=True)

    def silent():
        found = [card for one in (company, other) for card in one.get("/api/now")["cards"]]
        return [card["headline"] for card in found if card["kind"] in ("offline", "silent")]

    for one in (company, other):
        one.turn_clock_back(minutes=12)
    monkeypatch.setattr(jobs, "answers_itself", lambda: False)
    jobs.look_for_silence.func()
    assert silent() == []
    monkeypatch.setattr(jobs, "answers_itself", lambda: True)
    jobs.look_for_silence.func()
    assert silent() == []
    # The first Mac that returns must not make the others appear offline.
    returned.contact()
    jobs.look_for_silence.func()
    assert silent() == []
    # Macs count as offline again after a longer time.
    cache.delete("server_was_away")
    jobs.look_for_silence.func()
    assert silent() == ["An unnamed network is offline, which affects 4 Macs."]


def offline_places(company):
    return [card["headline"] for card in company.get("/api/now")["cards"] if card["kind"] == "offline"]


def test_after_an_interruption_of_the_database_all_macs_get_time_to_return(company):
    """The jobs were interrupted too, so the interruption was not recorded."""
    returned, *_ = company.add_macs(4)
    other = InventedCompany("Other", "tom@example.com")
    other.add_macs(4)
    for one in (company, other):
        one.turn_clock_back(minutes=5)
    cache.set("last_look", timezone.now() - timedelta(minutes=5), None)
    returned.contact()
    jobs.look_for_silence.func()
    assert offline_places(other) == []
    cache.delete("server_was_away")
    jobs.look_for_silence.func()
    assert offline_places(other) == ["An unnamed network is offline, which affects 4 Macs."]


def test_two_offices_of_the_only_company_can_fail_together(company):
    macs = company.add_macs(8)
    for mac in macs[4:]:
        mac.address = "192.0.2.77"
        mac.contact()
    company.turn_clock_back(minutes=4)
    jobs.look_for_silence.func()
    assert len(offline_places(company)) == 2


def test_two_companies_are_silent_only_after_some_minutes(company):
    """This is unlikely, but the dashboard must display it."""
    other = InventedCompany("Other", "tom@example.com")
    found = []
    for one in (company, other):
        one.add_macs(4)
    for minutes in (4, 11):
        cache.delete("server_was_away")
        for one in (company, other):
            one.turn_clock_back(minutes=minutes)
        jobs.look_for_silence.func()
        found.append(len(offline_places(company)))
    assert found == [0, 1]


@pytest.mark.parametrize(("macs", "returned", "is_back"), [(3, 1, False), (3, 2, True), (4, 2, True), (6, 2, False)])
def test_a_small_office_is_back_although_one_mac_is_missing(company, macs, returned, is_back):
    all_macs = company.add_macs(macs)
    company.name_berlin()
    company.turn_clock_back(minutes=4)
    jobs.look_for_silence.func()
    company.turn_clock_back(hours=2)
    for mac in all_macs[:returned]:
        mac.address = "203.0.113.99"
        mac.contact()
    jobs.look_for_silence.func()
    assert offline_places(company) == ([] if is_back else [f"Berlin is offline, which affects {macs} Macs."])


@pytest.mark.parametrize("is_named", [True, False])
def test_guests_of_another_office_do_not_end_an_outage(company, is_named):
    macs = company.add_macs(6)
    company.name_berlin()
    for number in (11, 12, 13):
        mac = InventedMac(company, number)
        mac.address = "192.0.2.77"
        mac.contact()
    if is_named:
        with company.inside():
            Place.objects.filter(name="").update(name="Munich", kind="office")
    with company.inside():
        Mac.objects.filter(place__name="Berlin").update(last_contact_at=timezone.now() - timedelta(minutes=4))
        Place.objects.update(created_at=timezone.now() - timedelta(days=9))
    jobs.look_for_silence.func()
    for mac in macs[:3]:
        mac.address = "192.0.2.77"
        mac.contact()
    jobs.look_for_silence.func()
    assert offline_places(company) == ["Berlin is offline, which affects 6 Macs."]


def test_a_closed_macbook_sends_one_message_a_day(company):
    """The Mac wakes briefly several times with the same problem."""
    (mac,) = company.add_macs(1, is_portable=True)
    mac.contact(BROKEN_SERVER)
    first = company.get("/api/now")["cards"][0]["id"]
    # The Mac sleeps for the first time before the message.
    company.turn_clock_back(minutes=12)
    jobs.look_for_silence.func()
    run_jobs()
    assert mail.outbox == []
    for _ in range(3):
        mac.contact(BROKEN_SERVER)
        run_jobs()
        company.turn_clock_back(minutes=12)
        jobs.look_for_silence.func()
        assert company.get("/api/now")["cards"] == []
    assert len(mail.outbox) == 1
    mac.contact(BROKEN_SERVER)
    assert company.get("/api/now")["cards"][0]["id"] == first
    # A problem that ended and returned counts as a new one.
    mac.contact()
    mac.contact(BROKEN_SERVER)
    run_jobs()
    assert len(mail.outbox) == 2


def test_an_evening_is_not_an_outage(company):
    company.add_macs(6)
    company.name_berlin()
    with company.inside():
        for number, mac in enumerate(Mac.objects.all()):
            mac.last_contact_at = timezone.now() - timedelta(minutes=4 + number * 2)
            mac.save()
    jobs.look_for_silence.func()
    assert company.get("/api/now")["cards"] == []


def test_macs_that_shut_down_together_are_not_an_outage(company):
    macs = company.add_macs(4)
    company.name_berlin()
    for mac in macs:
        mac.contact(sign="stop")
    company.turn_clock_back(minutes=4)
    jobs.look_for_silence.func()
    assert offline_places(company) == []


def test_macbooks_that_close_after_the_other_macs_shut_down_are_not_an_outage(company):
    macs = company.add_macs(10)
    company.name_berlin()
    with company.inside():
        for number, mac in enumerate(Mac.objects.order_by("id")):
            has_stopped = number < 7
            mac.last_sign = "stop" if has_stopped else ""
            mac.last_contact_at = timezone.now() - timedelta(minutes=5 + number if has_stopped else 4)
            mac.save()
    assert len(macs) == 10
    jobs.look_for_silence.func()
    assert offline_places(company) == []


def test_a_silent_server_wakes_nobody_until_somebody_wants_it(company, monkeypatch):
    server = InventedMac(company, 1, name="mini-3", is_server=True)
    InventedMac(company, 2, name="vm-1", is_server=True, is_virtual=True)
    server.contact(sign="stop")
    company.turn_clock_back(minutes=12)
    monkeypatch.setattr(jobs, "is_night", lambda *_: True)
    jobs.look_for_silence.func()
    run_jobs()
    (card,) = company.get("/api/now")["cards"]
    assert card["headline"].startswith("mini-3 has not responded since ")
    reason = "Somebody shut down or restarted the server, or stopped Deriba on it."
    assert card["text"] == (
        f"{reason} Between 22:00 and 07:00, Deriba sends notifications about this server only if you allow them."
    )
    assert (card["yes"], card["no"]) == ("Send notifications at night", "Wait until morning")
    assert mail.outbox == []
    assert company.post(f"/api/cards/{card['id']}/answer", {"reply": "yes"}).status_code == 200
    # The server is still offline, so the card stays open.
    jobs.look_for_silence.func()
    run_jobs()
    (still,) = company.get("/api/now")["cards"]
    assert (still["id"], still["text"], still["yes"], mail.outbox) == (card["id"], reason, None, [])
    assert company.post(f"/api/cards/{card['id']}/answer", {"reply": "no"}).status_code == 409
    server.contact()
    jobs.look_for_silence.func()
    assert company.get("/api/now")["cards"] == []
    finished = company.get(f"/api/cards/{card['id']}")
    assert (finished["headline"], finished["text"]) == ("mini-3 is online again.", "")
    company.turn_clock_back(minutes=12)
    jobs.look_for_silence.func()
    run_jobs()
    (message,) = mail.outbox
    assert message.subject.startswith("mini-3 has not responded since ")


def test_a_silent_server_without_a_seat_is_not_online_again(company):
    server = InventedMac(company, 1, name="mini-3", is_server=True)
    server.contact()
    company.turn_clock_back(minutes=12)
    jobs.look_for_silence.func()
    (card,) = company.get("/api/now")["cards"]
    row = server.row_id()
    with company.inside():
        Mac.objects.filter(id=row).update(is_outside_plan=True)
    jobs.look_for_silence.func()
    finished = company.get(f"/api/cards/{card['id']}")
    assert (finished["state"], finished["headline"]) == ("done", "Deriba no longer monitors mini-3.")


def test_nobody_hears_of_a_removed_mac_or_of_one_that_is_no_server(company):
    macs = company.add_macs(2, is_server=True)
    paths = [f"/api/macs/{mac.row_id()}" for mac in macs]
    company.turn_clock_back(minutes=12)
    jobs.look_for_silence.func()
    found = company.get("/api/now")["cards"]
    assert len(found) == 2
    assert company.client.delete(paths[0]).status_code == 200
    assert company.client.patch(paths[1], '{"is_server": false}', content_type="application/json").status_code == 200
    jobs.look_for_silence.func()
    assert company.get("/api/now")["cards"] == []
    for card in found:
        assert company.get(f"/api/cards/{card['id']}")["headline"].startswith("Deriba no longer monitors Mac ")


def test_a_virtual_mac_is_a_server_only_if_somebody_wants_it(company):
    (mac,) = company.add_macs(1, is_server=True, is_virtual=True)
    path = f"/api/macs/{mac.row_id()}"
    assert company.get(path)["is_server"] is False
    assert company.client.patch(path, '{"is_server": true}', content_type="application/json").status_code == 200
    company.turn_clock_back(minutes=12)
    jobs.look_for_silence.func()
    (card,) = company.get("/api/now")["cards"]
    assert card["headline"].startswith("Mac 1 has not responded since ")
    assert card["text"].startswith("The server has probably lost power or its network connection, ")


def test_the_morning_message_comes_once_and_only_with_news(company, monkeypatch):
    (mac,) = company.add_macs(1, is_server=True)
    morning = datetime(2026, 12, 29, 7, 5, tzinfo=UTC)
    monkeypatch.setattr(jobs.timezone, "now", lambda: morning)
    jobs.say_good_morning.func()
    run_jobs()
    assert mail.outbox == []
    with company.inside():
        Company.objects.update(last_morning=None)
    repair = {
        "record": "r1",
        "repair": "restart_wifi",
        "origin": "alone",
        "state": "done",
        "at_unix_seconds": int(morning.timestamp()) - 3600,
        "seconds": 14,
    }
    mac.contact(repairs=[repair])
    jobs.say_good_morning.func()
    jobs.say_good_morning.func()
    run_jobs()
    (message,) = mail.outbox
    assert message.subject == (
        "Good morning. Since yesterday, Deriba has automatically repaired the internet connection of 1 Mac."
    )


def test_the_morning_message_counts_the_repairs_at_home_by_day(company):
    """In America, noon in UTC is long before the message of the next morning."""
    (mac,) = company.add_macs(1)
    with company.inside():
        Company.objects.update(time_zone="America/New_York")
    noon = int(datetime(2026, 1, 13, 12, tzinfo=UTC).timestamp())
    repair = {"record": "1", "repair": "restart_wifi", "origin": "alone", "state": "done", "is_private": True}
    mac.contact(repairs=[repair | {"at_unix_seconds": noon}])
    with company.inside():
        example = Company.objects.get()
        messages = [jobs.morning_text(example, datetime(2026, 1, day, 13, 5, tzinfo=UTC)) for day in (13, 14, 15)]
    line = "Since yesterday, Deriba has automatically repaired the internet connection of 1 Mac."
    assert messages == [[], [line], []]


def test_the_figures_of_macs_have_a_history(company):
    macs = company.add_macs(2, is_server=True, os_version="26.2")
    with company.inside():
        Company.objects.update(time_zone="America/Los_Angeles")
    # It is still the evening of November 30 there.
    at = int(datetime(2026, 12, 1, 4, tzinfo=UTC).timestamp())
    repair = {"record": "1", "repair": "restart_wifi", "origin": "alone", "state": "done", "at_unix_seconds": at}
    macs[0].contact(repairs=[repair])
    days = [date(2026, 12, 1), date(2026, 12, 2)]
    for day in days:
        with company.inside():
            Mac.objects.update(last_contact_at=datetime(2026, 12, day.day, 12, tzinfo=UTC))
            for _ in range(2):
                jobs.store_figures(company.id, day)
    with company.inside():
        figures = list(Figure.objects.order_by("kind", "day").values_list("kind", "day", "macs"))
        assert figures == [("macs", days[0], 2), ("macs", days[1], 2), ("repair", date(2026, 11, 30), 1)]
        assert "made 1 automatic repair" in jobs.month_text(Company.objects.get(), days[0])[0]


def test_the_first_message_of_a_month_has_one_line_about_the_last_one(company, monkeypatch):
    (mac,) = company.add_macs(1)
    first = datetime(2027, 1, 1, 8, 5, tzinfo=UTC)
    in_december = int(first.timestamp()) - 6 * 86_400
    repair = {"repair": "restart_wifi", "state": "done", "at_unix_seconds": in_december, "seconds": 14}
    problem = {"cause": "wifi", "started_unix_seconds": in_december, "ended_unix_seconds": in_december + 60}
    mac.contact(
        repairs=[
            repair | {"record": "1", "origin": "alone"},
            repair | {"record": "2", "origin": "asked"},
            repair | {"record": "3", "origin": "asked", "repair": "open_sign_in_page"},
        ],
        problems=[problem | {"key": "1"}, problem | {"key": "2"}],
    )
    with company.inside():
        Company.objects.update(last_morning=date(2026, 12, 31))
        Cost.objects.create(company_id=company.id, month=date(2026, 12, 1), microdollars=3_204_000)
    monkeypatch.setattr(jobs.timezone, "now", lambda: first)
    jobs.say_good_morning.func()
    run_jobs()
    (message,) = mail.outbox
    assert (
        "In December, Deriba detected 2 problems and made 1 automatic repair. "
        "Deriba made 1 other repair after somebody had approved it."
    ) in message.subject
    # Administrators also receive this message, but only owners can change the limit.
    assert "$" not in message.subject + message.body


@pytest.mark.parametrize(
    ("problems", "alone", "asked", "text"),
    [
        (0, 0, 1, []),
        (0, 2, 0, ["In December, Deriba made 2 automatic repairs."]),
        (1, 0, 0, ["In December, Deriba detected 1 problem but did not make any automatic repairs."]),
        (2, 0, 2, [
            "In December, Deriba detected 2 problems but did not make any automatic repairs. "
            "Deriba made 2 repairs after somebody had approved them."
        ]),
        (1, 1, 2, [
            "In December, Deriba detected 1 problem and made 1 automatic repair. "
            "Deriba made 2 other repairs after somebody had approved them."
        ]),
    ],
)  # fmt: skip
def test_the_line_about_a_month_counts_correctly(company, problems, alone, asked, text):
    (mac,) = company.add_macs(1)
    at = int(datetime(2026, 12, 20, 12, tzinfo=UTC).timestamp())
    repair = {"repair": "restart_wifi", "state": "done", "at_unix_seconds": at, "seconds": 14}
    problem = {"cause": "wifi", "started_unix_seconds": at, "ended_unix_seconds": at + 60}
    origins = ["alone"] * alone + ["asked"] * asked
    mac.contact(
        repairs=[repair | {"record": str(number), "origin": origin} for number, origin in enumerate(origins)],
        problems=[problem | {"key": str(number)} for number in range(problems)],
    )
    with company.inside():
        assert jobs.month_text(Company.objects.get(), date(2027, 1, 1)) == text


def test_a_command_that_nobody_answers_ends(company):
    macs = company.add_macs(3)
    company.name_berlin()
    macs[0].contact(BROKEN_SERVER)
    (card,) = company.get("/api/now")["cards"]
    company.post(f"/api/cards/{card['id']}/answer", {"reply": "yes"})
    with company.inside():
        Card.objects.get(id=card["id"]).command_set.update(expires_at=timezone.now())
    jobs.look_for_silence.func()
    assert macs[0].contact(BROKEN_SERVER)["commands"] == []
    assert company.get(f"/api/cards/{card['id']}")["state"] == "not_done"


def test_an_invitation_is_a_question(company):
    company.sign_in_again()
    assert invite(company, "Tom@example.com").status_code == 200
    run_jobs()
    assert mail.outbox[0].to == ["tom@example.com"]
    assert mail.outbox[0].subject == "lena@example.com invites you to Deriba"
    tom = InventedCompany("Tom's own", "tom@example.com")
    now = tom.get("/api/now")
    # Opening the page must not change anything.
    assert [entry["name"] for entry in now["companies"]] == ["Tom's own"]
    (invitation,) = now["invitations"]
    assert (invitation["company"], invitation["inviter"]) == ("Example", "lena@example.com")
    other = InventedCompany("Other", "eve@example.com")
    path = f"/api/invitations/{invitation['id']}/answer"
    assert other.post(path, {"reply": "yes"}).status_code == 404
    assert tom.post(path, {"reply": "yes"}).status_code == 200
    now = tom.get("/api/now")
    assert [entry["name"] for entry in now["companies"]] == ["Example", "Tom's own"]
    assert now["invitations"] == []


def test_a_foreign_company_never_becomes_the_own_one(company):
    """The link of another company would connect all Macs to that company."""
    company.sign_in_again()
    invite(company, "tom@example.com")
    tom = InventedCompany("Tom's own", "tom@example.com")
    (invitation,) = tom.get("/api/now")["invitations"]
    tom.post(f"/api/invitations/{invitation['id']}/answer", {"reply": "yes"})
    for path in ("/api/settings", "/api/profile"):
        assert tom.client.get(path).status_code == 409
    assert tom.post("/api/ask", {"text": "pause until monday"}).status_code == 409
    assert tom.code in tom.get(f"/api/settings?company_id={tom.id}")["join"]["link"]
    assert tom.code in tom.client.get(f"/api/profile?company_id={tom.id}").content.decode()


def test_a_refused_invitation_is_gone(company):
    company.sign_in_again()
    invite(company, "tom@example.com")
    tom = InventedCompany("Tom's own", "tom@example.com")
    (invitation,) = tom.get("/api/now")["invitations"]
    tom.post(f"/api/invitations/{invitation['id']}/answer", {"reply": "no"})
    now = tom.get("/api/now")
    assert (len(now["companies"]), now["invitations"]) == (1, [])
    assert invited(company) == []


def test_invitations_are_no_way_to_send_spam(company, monkeypatch):
    monkeypatch.setattr(limits, "MOST_MAILS_PER_DAY", 4)
    company.sign_in_again()
    assert company.post("/api/settings", {"name": "Win at https://evil.com/now"}).status_code == 200
    # The confirmation can be sent again, and each e-mail counts toward the limit.
    for _ in range(2):
        invite(company, "a@example.com")
    run_jobs()
    sent, again = mail.outbox
    assert (again.to, again.body) == (["a@example.com"], sent.body)
    assert "evil com" in sent.body
    assert "evil.com" not in sent.body
    # Removing an invitation does not restore the limit.
    for _ in range(2):
        company.post("/api/team/remove", {"company_id": company.id, "email": "a@example.com"})
        assert invite(company, "a@example.com").status_code == 200
    assert invite(company, "a@example.com").status_code == 429
    refused = company.post("/api/settings", {"ticket_email": "b@example.com"})
    assert (refused.status_code, refused.json()["detail"]) == (
        429, "You have reached the daily limit of 4 invitations and confirmation e-mails. Try again tomorrow.",
    )  # fmt: skip
    assert invited(company) == ["a@example.com"]


def test_the_name_of_a_mac_makes_no_link_in_an_e_mail(company):
    (mac,) = company.add_macs(1, name="Sign in again at deriba-login.com", person="")
    mac.contact(BROKEN_SERVER)
    run_jobs()
    (sent,) = mail.outbox
    assert sent.subject == "Sign in again at deriba-login com cannot reach websites."
    assert "deriba-login.com" not in sent.body


def test_a_blocked_person_gets_no_messages(company):
    company.add_person("owner", "Tom")
    User.objects.filter(email="tom@example.com").update(is_active=False)
    (mac,) = company.add_macs(1)
    mac.contact(BROKEN_SERVER)
    run_jobs()
    assert [sent.to for sent in mail.outbox] == [["lena@example.com"]]
    with company.inside():
        assert messages.people_of(Company.objects.get(), "owners") == ["lena@example.com"]


def test_an_address_for_tickets_has_to_agree(company):
    company.sign_in_again()
    company.post("/api/settings", {"ticket_email": "help@example.com"})
    found = company.get("/api/settings")["messages"]
    assert (found["ticket_email"], found["asked_ticket_email"]) == ("", "help@example.com")
    run_jobs()
    (sent,) = mail.outbox
    assert sent.to == ["help@example.com"]
    # The recipient may not know Deriba yet.
    assert "Deriba monitors and repairs the internet connections of the Macs in this company." in sent.body
    page = re.search(r"/tickets/\S+", sent.body)[0]
    stranger = Client()
    assert b"Confirm address</button>" in stranger.get(page).content
    assert company.get("/api/settings")["messages"]["ticket_email"] == ""
    assert b"Deriba will send tickets to help@example.com" in stranger.post(page).content
    assert company.get("/api/settings")["messages"]["ticket_email"] == "help@example.com"
    assert [entry["text"] for entry in company.get("/api/team")["activity"]] == [
        "Confirmed that Deriba may send tickets to this address.",
        "Asked help@example.com to confirm that Deriba may send tickets to this address.",
    ]
    # An old link must not restore an address that was removed.
    company.post("/api/settings", {"ticket_email": ""})
    assert stranger.post(page).status_code == 404
    assert stranger.get(page + "x").status_code == 404
    assert b"<h1>This link is not valid</h1>" in stranger.get(page).content


def test_the_address_of_a_channel_stays_out_of_the_log(company, monkeypatch):
    company.sign_in_again()
    company.post("/api/settings", {"slack_webhook": SLACK})

    def post(address, **_):
        return httpx.Response(404, request=httpx.Request("POST", address))

    monkeypatch.setattr(httpx, "post", post)
    with pytest.raises(messages.NotSentError) as error:
        jobs.send_message.func(company.id, "slack", "Title", "Text", "https://example.com", "Open")
    assert "invented" not in "".join(traceback.format_exception(error.value))
    record = logging.LogRecord(
        "procrastinate.worker", 40, "", 1, "Job send_message[7](title='Tom', text='(a)') failed", None, None
    )
    quiet_log.WithoutArguments().filter(record)
    assert record.getMessage() == "Job send_message[7] failed"


@pytest.mark.parametrize("end", [".", "/"])
def test_the_code_of_a_link_stays_out_of_the_log(company, end):
    stream = io.StringIO()
    (console,) = [handler for handler in logging.getLogger().handlers if type(handler) is logging.StreamHandler]
    normal = console.setStream(stream)
    try:
        assert Client().get(f"/join/{company.code}{end}").status_code == 404
    finally:
        console.setStream(normal)
    assert stream.getvalue() == "Not Found: /join/...\n"


def test_the_morning_message_leaves_out_macs_without_a_seat(company):
    now = timezone.now()
    ago = int((now - timedelta(minutes=9)).timestamp())
    problem = {"key": "p1", "cause": "name_server", "started_unix_seconds": ago, "ended_unix_seconds": ago + 60}
    repair = {"record": "1", "repair": "restart_wifi", "origin": "alone", "state": "done", "at_unix_seconds": ago}
    macs = company.add_macs(5)
    company.name_berlin()
    for mac in macs:
        mac.contact(problems=[problem], repairs=[repair])
    with company.inside():
        example = Company.objects.get()
        assert jobs.morning_text(example, now) == [
            "Since yesterday, Deriba has automatically repaired the internet connections of 5 Macs.",
            "Berlin: 5 Macs could not reach websites in the last 24 hours.",
        ]
        Mac.objects.update(is_outside_plan=True)
        assert jobs.morning_text(example, now) == []


def test_the_morning_message_names_a_problem_once(company):
    now = timezone.now()
    problem = {
        "key": "p1", "cause": "name_server",
        "started_unix_seconds": int((now - timedelta(minutes=9)).timestamp()),
    }  # fmt: skip
    macs = company.add_macs(5)
    company.name_berlin()
    for mac in macs:
        mac.contact(("name_server", "change_name_server"), problems=[problem])
    with company.inside():
        example = Company.objects.get()
        assert jobs.morning_text(example, now) == ["Berlin: 5 of 5 Macs cannot reach websites."]
    for mac in macs:
        mac.contact(problems=[problem | {"ended_unix_seconds": int(now.timestamp())}])
    with company.inside():
        Card.objects.update(ended_at=now, state=Card.State.DONE)
        assert jobs.morning_text(example, now) == ["Berlin: 5 Macs could not reach websites in the last 24 hours."]
