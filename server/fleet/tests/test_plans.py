"""Seats, trials and the number of Macs that the seats cover."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from django.core import mail
from django.core.management import CommandError, call_command
from django.utils import timezone

from fleet import jobs
from fleet.models import AlphaEnd, Card, Company, JoinCode, Mac, Subscription

from .company import BERLIN, HOME, InventedCompany, InventedMac
from .test_messages import run_jobs

pytestmark = pytest.mark.django_db(transaction=True)
BROKEN_SERVER = ("name_server", "change_name_server")


@pytest.fixture
def company(no_jobs, settings):
    """The trial has just ended."""
    settings.IS_BILLING_ON = True
    AlphaEnd.objects.create(at=timezone.now() - timedelta(days=100))
    company = InventedCompany()
    set_company(company, created_at=timezone.now() - timedelta(days=30, minutes=1))
    return company


def set_company(company, **values):
    with company.inside():
        Company.objects.update(**values)


def pay(company, seats=5, status="active", **values):
    with company.inside():
        return Subscription.objects.create(
            company_id=company.id, paddle_id="sub_1", customer="ctm_1", seats=seats, status=status,
            told_at=timezone.now(), **values,
        )  # fmt: skip


def let_time_pass(company, **duration):
    """Runs the hourly job, which records the excess, and runs it again after the given time."""
    jobs.keep_measurements.func()
    with company.inside():
        found = Company.objects.get()
        if found.above_plan_since:
            Company.objects.update(above_plan_since=found.above_plan_since - timedelta(**duration))
    jobs.keep_measurements.func()


def plan_of(company):
    return company.get("/api/now")["companies"][0]["plan"]


def in_settings(company):
    return company.get("/api/settings")["plan"]


def names(company):
    return sorted(mac["name"] for mac in company.get("/api/macs") if not mac["is_outside_plan"])


def join(company, number):
    body = {"code": company.code, "machine": f"{number:032x}", "computer": {"name": f"Mac {number}"}}
    return company.post("/mac/join", body)


@pytest.mark.parametrize("before", ["billing is off", "nobody has announced the end", "the end has not come"])
def test_the_alpha_has_no_limit(company, settings, before):
    if before == "billing is off":
        settings.IS_BILLING_ON = False
    elif before == "nobody has announced the end":
        AlphaEnd.objects.all().delete()
    else:
        AlphaEnd.objects.update(at=timezone.now() + timedelta(days=1))
    company.add_macs(7)
    let_time_pass(company, days=20)
    assert len(names(company)) == 7
    assert plan_of(company) == {"macs_used": 7, "seats": None, "notice": None}
    settings_page = in_settings(company)
    assert settings_page["state"] == "alpha"
    # The settings contain the date of the sale once it is announced.
    assert (settings_page["alpha_ends"] is not None) == (before == "the end has not come")


def test_each_company_has_its_own_trial(company):
    """Existing companies have 30 days from the end of the alpha, new ones from their first day."""
    now = timezone.now()
    AlphaEnd.objects.update(at=now - timedelta(days=3))
    assert datetime.fromisoformat(in_settings(company)["trial_ends"]) > now + timedelta(days=26)
    AlphaEnd.objects.update(at=now - timedelta(days=60))
    assert in_settings(company)["trial_ends"] is None
    set_company(company, created_at=now - timedelta(days=10))
    company.add_macs(7)
    page = in_settings(company)
    assert (page["state"], page["seats"], page["trial_ends"]) == ("trial", None, (now + timedelta(days=20)).isoformat())
    # The company does not have to buy seats yet.
    assert page["notice"] is None
    set_company(company, created_at=now - timedelta(days=17))
    notice = plan_of(company)["notice"]
    assert notice.startswith("The trial of Example ends on ")
    assert notice.endswith(". Buy seats in Settings to keep your Macs in the dashboard.")


def test_a_small_company_needs_seats_too(company):
    grow(company, 2)
    page = in_settings(company)
    assert (page["state"], page["macs_used"], page["seats"]) == ("none", 2, 0)
    assert page["notice"].startswith("Example does not have any seats. Buy seats below by ")
    let_time_pass(company, days=15)
    assert names(company) == []
    hidden = "Your Macs are hidden because your company does not have seats for them."
    assert company.get("/api/now")["headline"] == hidden
    assert company.ask("Zoom is bad")["text"] == hidden
    assert plan_of(company)["notice"] == (
        "The Macs of Example are hidden in the dashboard because the company does not have any seats. Deriba continues "
        "to repair the connections of these Macs and to store their measurements. "
        "Buy seats in Settings to see the Macs again."
    )
    pay(company)
    let_time_pass(company)
    assert len(names(company)) == 2


def test_a_company_without_macs_and_without_seats(company):
    assert plan_of(company)["notice"] == "Example does not have any seats. Buy seats in Settings before you add Macs."
    assert join(company, 1).status_code == 403


def test_without_a_free_seat_no_new_mac_can_join_after_the_time_to_choose(company):
    pay(company)
    company.add_macs(5)
    let_time_pass(company, days=20)
    assert len(names(company)) == 5
    page = in_settings(company)
    assert (page["state"], page["macs_used"], page["seats"], page["notice"]) == ("active", 5, 5, None)
    # Companies that pay can exceed their seats for several days.
    assert join(company, 6).status_code == 200
    let_time_pass(company, days=15)
    refused = join(company, 7)
    assert (refused.status_code, refused.json()["detail"]) == (
        403, "Your company does not have a free seat for this Mac. The owners of the company can buy another seat in the dashboard, under Settings, Seats.",
    )  # fmt: skip
    # The same Mac can still return after a new installation.
    body = {"code": company.code, "machine": f"{1:032x}", "computer": {"name": "Mac 1"}, "token": company.tokens[1]}
    assert company.post("/mac/join", body).status_code == 200


def grow(company, number):
    """The Macs join during the trial."""
    created_at = timezone.now() - timedelta(days=30, minutes=1)
    set_company(company, created_at=timezone.now())
    macs = company.add_macs(number)
    set_company(company, created_at=created_at)
    return macs


def test_a_company_with_too_many_macs_has_time_to_choose(company):
    macs = grow(company, 7)
    pay(company)
    let_time_pass(company, days=13)
    assert len(names(company)) == 7
    assert plan_of(company)["notice"].startswith("Example has 7 Macs, but only 5 seats. Add seats in Settings by ")
    run_jobs()
    (message,) = mail.outbox
    assert (message.to, message.subject) == (["lena@example.com"], "Example requires more seats")
    assert "Add seats in Settings by " in message.body

    let_time_pass(company, days=2)
    assert names(company) == ["Mac 1", "Mac 2", "Mac 3", "Mac 4", "Mac 5"]
    page = company.get("/api/now")
    assert page["headline"] == "Deriba did not detect any problems on the Macs with a seat."
    assert (page["mac_count"], page["note"]) == (
        5,
        "5 of 5 Macs are online. The problems of 2 more Macs are hidden because these Macs do not have a seat.",
    )
    macs[0].contact(("wifi", ""))
    assert company.get("/api/now")["headline"] == "1 Mac has an unstable Wi-Fi connection."
    macs[0].contact()
    assert page["companies"][0]["plan"]["notice"] == (
        "Example has 5 seats for 7 Macs. The 2 Macs without a seat are hidden in the dashboard, but Deriba continues to "
        "repair their connections and to store their measurements. Add seats in Settings to see all Macs again."
    )
    # Macs without a seat still receive their rules, but do not create cards.
    set_company(company, level="ask")
    assert macs[6].contact(BROKEN_SERVER)["level"] == "ask"
    page = company.get("/api/now")
    assert ([card["kind"] for card in page["cards"]], page["headline"]) == (
        ["name_place"],
        "Deriba did not detect any problems on the Macs with a seat.",
    )
    run_jobs()
    assert len(mail.outbox) == 1

    # More seats display the hidden Macs again.
    with company.inside():
        Subscription.objects.update(seats=7)
    let_time_pass(company)
    assert len(names(company)) == 7
    macs[6].contact(BROKEN_SERVER)
    assert "problem" in [card["kind"] for card in company.get("/api/now")["cards"]]


def test_one_mac_without_a_seat_is_one_mac(company):
    grow(company, 6)
    pay(company)
    let_time_pass(company, days=15)
    assert company.get("/api/now")["note"] == (
        "5 of 5 Macs are online. The problems of 1 more Mac are hidden because this Mac does not have a seat."
    )
    assert plan_of(company)["notice"] == (
        "Example has 5 seats for 6 Macs. The Mac without a seat is hidden in the dashboard, but Deriba continues to "
        "repair its connection and to store its measurements. Add seats in Settings to see all Macs again."
    )


def test_a_mac_without_a_seat_can_only_leave(company):
    macs = grow(company, 7)
    pay(company)
    let_time_pass(company, days=15)
    path = f"/api/macs/{macs[5].row_id()}"
    page = company.get(path)
    assert (page["state"], page["is_on"], page["lines"], page["log"]) == ("Does not have a seat", False, [], [])
    refused = company.post(f"{path}/fix")
    assert (refused.status_code, refused.json()["detail"]) == (
        409, "This Mac does not have a seat. An owner can add seats in Settings.",
    )  # fmt: skip
    assert company.client.delete(path).status_code == 200
    # When a Mac with a seat is removed, the next one receives the seat immediately.
    assert "Mac 7" not in names(company)
    assert company.client.delete(f"/api/macs/{macs[0].row_id()}").status_code == 200
    assert "Mac 7" in names(company)
    assert plan_of(company)["notice"] is None


def test_nobody_reads_the_data_of_a_mac_without_a_seat(company):
    hidden = grow(company, 7)[6]
    company.name_berlin()
    pay(company)
    hidden.contact()
    now = int(timezone.now().timestamp())
    repair = {"record": "1", "repair": "disconnect_vpn", "origin": "alone", "state": "done", "at_unix_seconds": now}
    minute = {"target": "Router", "minute": now // 60, "lost_percent": 0}
    problem = {"key": "1", "cause": "wifi", "started_unix_seconds": now - 60, "ended_unix_seconds": now}
    hidden.contact(("wifi_signal", ""), repairs=[repair], minutes=[minute], problems=[problem])
    path = f"/api/macs/{hidden.row_id()}/export"

    def shown():
        return (
            company.client.get(path).content.count(b"Router"), len(company.get("/api/now")["repaired"]),
            "deriba undo" in company.ask("undo")["text"],
            "Person7 Smith" in [choice["label"] for choice in company.ask("Zoom is bad")["choices"]],
        )  # fmt: skip

    def month():
        with company.inside():
            found = Company.objects.get()
            today = timezone.now().astimezone(ZoneInfo(found.time_zone))
            return jobs.month_text(found, (today.replace(day=28) + timedelta(days=5)).date())

    assert shown() == (1, 1, True, True)
    assert "1 problem and made 1 automatic repair." in month()[0]
    let_time_pass(company, days=15)
    assert "Mac 7" not in names(company)
    assert shown() == (0, 0, False, False)
    assert month() == []
    answer = company.ask("Person7 has no internet")
    assert answer["text"] == (
        "The data of Person7's Mac is hidden because the Mac does not have a seat. An owner can add seats in Settings."
    )
    # The Mac still repairs itself, so its rules can change.
    assert len(company.ask("pause Mac 7 until monday")["rule_ids"]) == 1


@pytest.mark.parametrize(("address", "shown"), [(BERLIN, 7), (HOME, 6)])
def test_nobody_leaves_the_dashboard_in_the_middle_of_a_problem(company, address, shown):
    """In an office, this also applies to Macs without the problem."""
    macs = grow(company, 7)
    pay(company)
    macs[6].address = address
    macs[6].contact(BROKEN_SERVER)
    let_time_pass(company, days=15)
    assert len(names(company)) == shown
    macs[6].contact()
    let_time_pass(company)
    assert len(names(company)) == 5


def problems(company):
    """The headlines of the open problems in the overview."""
    return [card["headline"] for card in company.get("/api/now")["cards"] if card["kind"] != "name_place"]


def test_an_office_without_seats_has_no_outage(company):
    macs = grow(company, 4)
    company.name_berlin()
    let_time_pass(company, days=15)
    assert names(company) == []
    run_jobs()
    mail.outbox.clear()
    for mac in macs:
        mac.contact()
    company.turn_clock_back(minutes=5)
    jobs.look_for_silence.func()
    run_jobs()
    jobs.keep_measurements.func()
    assert (problems(company), mail.outbox, names(company)) == ([], [], [])


def test_a_mac_without_a_seat_proves_that_its_office_is_online(company):
    macs = grow(company, 7)
    company.name_berlin()
    pay(company, 3)
    let_time_pass(company, days=15)
    company.turn_clock_back(minutes=5)
    for mac in macs[3:]:
        mac.contact()
    jobs.look_for_silence.func()
    with company.inside():
        assert not Card.objects.filter(kind=Card.Kind.OFFLINE).exists()


@pytest.mark.parametrize(
    ("problem", "headline"),
    [
        (("provider", ""), None),
        (BROKEN_SERVER, "Berlin: Person1's Mac cannot reach websites."),
    ],
)
def test_a_problem_of_an_office_does_not_show_its_macs_without_a_seat(company, problem, headline):
    macs = grow(company, 7)
    company.name_berlin()
    pay(company, 3)
    let_time_pass(company, days=15)
    for mac in [*macs[3:], macs[0]]:
        mac.contact(problem)
    assert problems(company) == ([headline] if headline else [])
    jobs.keep_measurements.func()
    assert names(company) == ["Mac 1", "Mac 2", "Mac 3"]


def test_a_postponed_repair_of_a_mac_without_a_seat_is_not_offered_again(company):
    mac = grow(company, 7)[6]
    pay(company)
    mac.address = HOME
    mac.contact(BROKEN_SERVER)
    card = next(card for card in company.get("/api/now")["cards"] if card["kind"] == "problem")
    company.post(f"/api/cards/{card['id']}/answer", {"reply": "no"})
    assert len(company.get("/api/now")["later"]) == 1
    let_time_pass(company, days=15)
    mac.contact(BROKEN_SERVER)
    assert company.get("/api/now")["later"] == []
    assert company.post(f"/api/cards/{card['id']}/answer", {"reply": "yes"}).status_code == 409
    assert mac.contact(BROKEN_SERVER)["commands"] == []


def test_macs_without_a_seat_do_not_share_the_card_of_the_vpn(company):
    macs = grow(company, 7)
    for number, mac in enumerate(macs, 1):
        mac.address = f"198.51.{number}.20"
        mac.contact()
    pay(company)
    let_time_pass(company, days=15)
    for mac in [*macs[5:], macs[0]]:
        mac.contact(("vpn", "disconnect_vpn"))
    (card,) = [card for card in company.get("/api/now")["cards"] if card["kind"] == "problem"]
    company.post(f"/api/cards/{card['id']}/answer", {"reply": "no"})
    # The answer applies only to the first Mac.
    macs[1].contact(("vpn", "disconnect_vpn"))
    assert "Person2's Mac cannot reach the internet through the VPN." in problems(company)


def test_a_mac_that_returns_after_its_removal_is_the_last_one(company):
    first = grow(company, 5)[0]
    pay(company)
    assert company.client.delete(f"/api/macs/{first.row_id()}").status_code == 200
    InventedMac(company, 6).contact()
    company.post("/api/settings", {"replace_code": True})
    with company.inside():
        company.code = JoinCode.objects.get(withdrawn_at=None).code
    InventedMac(company, 1).contact()
    let_time_pass(company, days=15)
    assert names(company) == ["Mac 2", "Mac 3", "Mac 4", "Mac 5", "Mac 6"]


def test_a_company_that_pays_can_grow_first(company):
    pay(company, 2, renews_at=timezone.now())
    with company.inside():
        for number in range(100, 102):
            Mac.objects.create(company_id=company.id, machine=str(number), token_digest=str(number), name=str(number))
    assert join(company, 1).status_code == 200
    page = in_settings(company)
    assert (page["state"], page["macs_used"], page["seats"]) == ("active", 3, 2)
    let_time_pass(company, days=13)
    assert join(company, 2).status_code == 200
    let_time_pass(company, days=2)
    assert join(company, 3).status_code == 403


def test_the_state_follows_the_payment(company):
    grow(company, 1)
    ends = timezone.now() + timedelta(days=9)
    paid = pay(company, status="past_due", renews_at=ends)
    page = in_settings(company)
    assert (page["seats"], page["state"], page["renews"]) == (5, "past_due", ends.isoformat())
    failed = "The last payment for the seats of Example failed. Check the payment method"
    assert (page["notice"], plan_of(company)["notice"]) == (f"{failed} below.", f"{failed} in Settings.")
    with company.inside():
        paid.status, paid.ends_at = "active", ends
        paid.save()
    page = in_settings(company)
    assert (page["state"], page["ends"], page["notice"]) == ("active", ends.isoformat(), None)
    with company.inside():
        paid.status = "canceled"
        paid.save()
    page = in_settings(company)
    assert (page["seats"], page["state"], page["ends"]) == (0, "ended", ends.isoformat())


def test_the_time_to_choose_begins_after_a_late_payment(company):
    """The owners cannot add seats while the payment is late, so no Mac may disappear then."""
    paid = pay(company, 2, status="past_due")
    company.add_macs(2)
    assert join(company, 3).status_code == 200
    let_time_pass(company, days=20)
    assert len(names(company)) == 3
    run_jobs()
    assert mail.outbox == []
    with company.inside():
        paid.status = "active"
        paid.save()
    let_time_pass(company, days=13)
    run_jobs()
    (message,) = mail.outbox
    assert message.subject == "Example requires more seats"
    assert "Example has 3 Macs, but only 2 seats. Add seats in Settings by " in message.body
    assert len(names(company)) == 3
    let_time_pass(company, days=2)
    assert len(names(company)) == 2


def test_the_invoices_remain_after_a_cancellation_during_the_trial(company):
    set_company(company, created_at=timezone.now())
    assert in_settings(company)["has_invoices"] is False
    pay(company, status="canceled")
    page = in_settings(company)
    assert (page["state"], page["has_invoices"]) == ("trial", True)


def test_canceled_seats_cannot_be_added(company):
    grow(company, 7)
    ends = timezone.now() + timedelta(days=25)
    pay(company, ends_at=ends)
    let_time_pass(company)
    with company.inside():
        zone = ZoneInfo(Company.objects.get().time_zone)
    later = f"You can buy new seats after {ends.astimezone(zone):%B %-d}, because the current seats are canceled."
    notice = in_settings(company)["notice"]
    assert notice.startswith("Example has 7 Macs, but only 5 seats. You can see all Macs in the dashboard until ")
    assert notice.endswith(later)
    let_time_pass(company, days=15)
    assert in_settings(company)["notice"] == (
        "Example has 5 seats for 7 Macs. The 2 Macs without a seat are hidden in the dashboard, but Deriba continues to "
        f"repair their connections and to store their measurements. {later}"
    )


def test_only_an_owner_reads_about_money(company):
    grow(company, 6)
    admin = company.add_person("admin", "Mia")
    assert (plan_of(admin)["notice"], in_settings(admin)) == (None, None)
    let_time_pass(company)
    run_jobs()
    assert [message.to for message in mail.outbox] == [["lena@example.com"]]


def test_the_owners_hear_30_days_before_the_alpha_ends(company, settings):
    AlphaEnd.objects.all().delete()
    company.add_person("admin", "Mia")
    company.add_person("owner", "Tom")
    InventedCompany("Other", "eve@example.com")
    # A time zone whose date differs from UTC.
    zone = ZoneInfo("Pacific/Kiritimati" if timezone.now().hour >= 10 else "Pacific/Pago_Pago")
    with company.inside():
        Company.objects.update(time_zone=zone.key)
    settings.IS_BILLING_ON = False
    with pytest.raises(CommandError, match="DERIBA_BILLING"):
        call_command("end_alpha")
    settings.IS_BILLING_ON = True
    call_command("end_alpha", verbosity=0)
    end = AlphaEnd.objects.get().at
    assert timedelta(days=29) < end - timezone.now() < timedelta(days=30)
    run_jobs()
    assert sorted(sorted(message.to) for message in mail.outbox) == [
        ["eve@example.com"], ["lena@example.com", "tom@example.com"],
    ]  # fmt: skip
    to_lena = next(message for message in mail.outbox if "lena@example.com" in message.to)
    last, end_of_trial = (f"{moment.astimezone(zone):%B %-d, %Y}" for moment in (end, end + timedelta(days=30)))
    assert to_lena.subject == f"The free alpha of Deriba ends on {last}"
    assert to_lena.body.startswith(
        f"After the alpha, Example can use Deriba for another 30 days without paying, until {end_of_trial}. "
    )
    # A second command does not send another message or change the date.
    with pytest.raises(CommandError, match="have already received an e-mail"):
        call_command("end_alpha")
    with pytest.raises(CommandError, match="only with the sandbox of Paddle"):
        call_command("end_alpha", "--now")
    run_jobs()
    assert (len(mail.outbox), AlphaEnd.objects.get().at) == (2, end)
    settings.PADDLE_TOKEN = "test_invented"
    call_command("end_alpha", "--now", verbosity=0)
    assert in_settings(company)["state"] == "trial"
