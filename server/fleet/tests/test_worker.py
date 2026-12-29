"""The worker of a real installation with its own database connections."""

import threading
from datetime import timedelta

import pytest
from django.db import connection
from django.test import Client
from django.utils import timezone
from procrastinate.contrib.django import app
from procrastinate.contrib.django.models import ProcrastinateJob

from fleet import jobs, messages, thinking
from fleet.models import Company

from .company import InventedCompany

pytestmark = pytest.mark.django_db(transaction=True)


def work() -> None:
    """Runs all jobs that are due."""
    with app.replace_connector(app.connector.get_worker_connector()):
        app.run_worker(wait=False, install_signal_handlers=False, listen_notify=False)


def change_jobs(sql: str, *values: object) -> None:
    """Django may only read the tables of the library."""
    with connection.cursor() as cursor:
        cursor.execute(sql, values)


def test_a_message_does_not_wait_for_claude(no_jobs, monkeypatch):
    company = InventedCompany()
    is_sent, waited = threading.Event(), []
    monkeypatch.setattr(thinking, "advise", lambda *_: waited.append(is_sent.wait(timeout=10)))
    monkeypatch.setattr(messages, "send", lambda *_: is_sent.set())
    jobs.advise.defer(company_id=company.id, card_id="1")
    jobs.send_message.defer(company_id=company.id, channel="email", title="", text="", link="", button="")
    work()
    assert waited == [True]


def test_a_slow_address_of_one_company_does_not_stop_the_others(no_jobs, monkeypatch):
    company, slow = InventedCompany(), InventedCompany("Slow", "eve@example.com")
    is_sent, waited = threading.Event(), []

    def send(sender, *_):
        if sender.id == company.id:
            is_sent.set()
        elif not is_sent.is_set():
            waited.append(is_sent.wait(timeout=5))

    monkeypatch.setattr(messages, "send", send)
    for one in [slow] * 6 + [company]:
        with one.inside():
            jobs.tell_owners(Company.objects.get(id=one.id), "Title", "Text")
    work()
    assert waited == [True]


def test_no_connection_waits_for_slack(no_jobs, monkeypatch):
    company = InventedCompany()
    open_connections = []
    monkeypatch.setattr(messages, "send", lambda *_: open_connections.append(connection.connection))
    jobs.send_message.func(company.id, "email", "", "", "", "")
    assert open_connections == [None]


def test_the_job_of_a_stopped_worker_starts_again(no_jobs, monkeypatch):
    advised = []
    monkeypatch.setattr(thinking, "advise", lambda *arguments: advised.append(arguments))
    jobs.advise.defer(company_id=1, card_id="2")
    change_jobs("UPDATE procrastinate_jobs SET status = 'doing'")
    work()
    assert advised == []
    jobs.look_after_jobs.defer(timestamp=0)
    work()
    # The clock of a database in a container can be late, so the job may not be due yet.
    change_jobs("UPDATE procrastinate_jobs SET scheduled_at = NULL WHERE status = 'todo'")
    work()
    assert advised == [(1, "2")]


@pytest.mark.parametrize("end", ["succeeded", "failed", "cancelled", "aborted"])
def test_old_jobs_disappear_with_their_names(no_jobs, end):
    for hours in (1, 80):
        job_id = jobs.send_ticket_question.defer(company_id=1, email="tom@example.com", asker=f"{hours}")
        change_jobs("UPDATE procrastinate_jobs SET status = %s WHERE id = %s", end, job_id)
        change_jobs("DELETE FROM procrastinate_events WHERE job_id = %s", job_id)
        at = timezone.now() - timedelta(hours=hours)
        change_jobs("INSERT INTO procrastinate_events (job_id, type, at) VALUES (%s, %s, %s)", job_id, end, at)
    jobs.look_after_jobs.defer(timestamp=0)
    work()
    left = ProcrastinateJob.objects.filter(task_name=jobs.send_ticket_question.name)
    assert [job.args["asker"] for job in left] == ["1"]


def test_the_address_for_the_worker_tells_whether_it_looks(no_jobs):
    assert Client().get("/health/worker").status_code == 503
    jobs.look_for_silence.defer(timestamp=0)
    work()
    assert Client().get("/health/worker").status_code == 200
    change_jobs("UPDATE procrastinate_events SET at = at - interval '6 minutes'")
    late = Client().get("/health/worker")
    assert (late.status_code, b"in the last 5 minutes" in late.content) == (503, True)
    assert Client().get("/health").status_code == 200
