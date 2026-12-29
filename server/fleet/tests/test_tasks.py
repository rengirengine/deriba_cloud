"""Tasks for Claude Code and Codex. Only users can write and approve them."""

import hashlib
import re
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

import pytest
from django.db import connection
from django.utils import timezone

from fleet import tasks
from fleet.models import Mac, Task

from .company import InventedCompany

pytestmark = pytest.mark.django_db(transaction=True)
QUESTION = {"user": "anna", "agents": ["claude"], "level": "change", "running": ""}


@pytest.fixture
def company(no_jobs):
    company = InventedCompany()
    company.sign_in_again()
    return company


@pytest.fixture
def mac(company):
    (mac,) = company.add_macs(1)
    ask_next(mac)
    return mac


def of_mac(mac, path, body, expected=200):
    answer = mac._post(f"/mac/tasks/{path}", body, HTTP_AUTHORIZATION=f"Bearer {mac.token}")
    assert answer.status_code == expected, answer.content
    return answer.json()


def ask_next(mac, **values):
    return of_mac(mac, "next", QUESTION | values)


def order(company, mac, text="Why is the Wi-Fi slow?", agent="claude"):
    return company.post(f"/api/macs/{mac.row_id()}/tasks", {"agent": agent, "text": text})


def shown(company, mac):
    return company.get(f"/api/macs/{mac.row_id()}")["tasks"]


def make_old(company, **fields):
    with company.inside():
        Task.objects.update(**{name: timezone.now() - duration for name, duration in fields.items()})


def look(company, mac, proposal="Delete the file old.conf.", **question):
    """A completed analysis with a proposal."""
    task = order(company, mac).json()
    assert ask_next(mac, **question)["task"]["id"] == task["id"]
    of_mac(mac, f"{task['id']}/result", {"state": "done", "answer": "It is old.", "proposal": proposal})
    return task["id"]


def test_a_look_and_its_change(company, mac):
    ordered = order(company, mac, "Why is the Wi-Fi slow?\nLook at the logs.").json()
    assert (ordered["state"], ordered["state_text"]) == ("waiting", "The Mac has not received the task yet.")
    assert (ordered["agent_name"], ordered["asked_by"], ordered["can_stop"]) == ("Claude Code", "Lena", True)
    answer = ask_next(mac)
    assert answer == {
        "task": {
            "id": ordered["id"], "agent": "claude", "level": "look", "of": "", "proposal_sha256": "",
            "text": "Why is the Wi-Fi slow?\nLook at the logs.",
        },
        "stop": False, "next_seconds": 15,
    }  # fmt: skip
    # Tasks are delivered once.
    assert ask_next(mac)["task"] is None
    assert ask_next(mac, running=ordered["id"]) == {"task": None, "stop": False, "next_seconds": 15}
    (running,) = shown(company, mac)
    assert (running["state"], running["state_text"]) == ("running", "Claude Code is working on the task.")
    result = {"state": "done", "answer": "A file is old.", "proposal": "Delete it.", "reason": ""}
    # The Mac may repeat a result.
    for _ in range(2):
        assert of_mac(mac, f"{ordered['id']}/result", result) == {"ok": True}
    (done,) = shown(company, mac)
    assert (done["state"], done["answer"], done["proposal"]) == ("done", "A file is old.", "Delete it.")
    assert (done["can_approve"], done["can_stop"]) == (True, False)

    change = company.post(f"/api/tasks/{done['id']}/approve").json()
    assert (change["level"], change["text"], change["state"]) == ("change", "Delete it.", "waiting")
    # The server never sends the text of a change.
    assert ask_next(mac)["task"] == {
        "id": change["id"], "agent": "claude", "level": "change", "text": "", "of": done["id"],
        "proposal_sha256": hashlib.sha256(b"Delete it.").hexdigest(),
    }  # fmt: skip
    of_mac(mac, f"{change['id']}/result", {"state": "done", "answer": "Deleted.", "proposal": "And more?"})
    newest, oldest = shown(company, mac)
    assert (newest["answer"], newest["proposal"], newest["can_approve"]) == ("Deleted.", "", False)
    assert (oldest["can_approve"], oldest["state_text"]) == (
        False,
        "Claude Code has finished the task. Somebody has already approved this proposal.",
    )
    assert company.post(f"/api/tasks/{done['id']}/approve").status_code == 409
    assert company.post(f"/api/tasks/{newest['id']}/approve").status_code == 409
    assert [entry["text"] for entry in company.get("/api/team")["activity"]] == [
        "Approved a change by Claude Code on Person1's Mac.",
        "Gave Claude Code a task on Person1's Mac.",
    ]


def test_a_task_needs_a_new_code(company, mac):
    task_id = look(company, mac)
    session = company.client.session
    session["account_authentication_methods"] = []
    session.save()
    for answer in (order(company, mac), company.post(f"/api/tasks/{task_id}/approve")):
        assert (answer.status_code, answer.json()["sign_in"]) == (403, "/accounts/reauthenticate/code/")
    with company.inside():
        assert Task.objects.count() == 1


@pytest.mark.parametrize("role", ["viewer", "helper", "admin"])
def test_only_an_administrator_reads_and_approves_the_tasks(company, mac, role):
    """Tasks can contain names, and answers can quote files."""
    look_id = look(company, mac)
    person = company.add_person(role, "Paul")

    def tasks_of_mac():
        page = person.get(f"/api/macs/{mac.row_id()}")
        assert page["agents"] == {"names": ["claude"], "level": "change", "is_ready": True}
        return page["tasks"]

    def texts(task):
        return task["text"], task["answer"], task["proposal"]

    (task,) = tasks_of_mac()
    is_admin = role == "admin"
    assert task["can_approve"] == is_admin
    finished = "Claude Code has finished the task."
    assert (task["agent_name"], task["state_text"], task["asked_by"]) == ("Claude Code", finished, "Lena")
    assert texts(task) == (
        ("Why is the Wi-Fi slow?", "It is old.", "Delete the file old.conf.") if is_admin else ("",) * 3
    )
    company.post(f"/api/tasks/{look_id}/approve")
    # The new task contains the proposal, and the old one states that it was approved.
    change, old = tasks_of_mac()
    assert (change["can_stop"], texts(change)) == (is_admin, ("Delete the file old.conf." if is_admin else "", "", ""))
    assert old["state_text"] == f"{finished}{' Somebody has already approved this proposal.' if is_admin else ''}"


def test_a_task_runs_only_on_a_ready_mac(company):
    mac, other = company.add_macs(2)
    page = company.get(f"/api/macs/{mac.row_id()}")
    assert (page["agents"], page["tasks"]) == (None, [])
    refused = order(company, mac)
    assert (refused.status_code, refused.json()["detail"]) == (
        409, "Deriba cannot start tasks on Person1's Mac at the moment, because the Mac is asleep, nobody is signed in to macOS, or somebody has prohibited tasks.",
    )  # fmt: skip
    ask_next(mac)
    assert order(company, mac, agent="codex").json()["detail"] == "Codex is not installed on Person1's Mac."
    assert order(company, mac, "\u202e \n").json()["detail"] == "Enter a description of the task."
    assert order(company, mac, "x" * 4001).status_code == 422
    assert order(company, mac).status_code == 200
    assert (
        order(company, mac).json()["detail"]
        == "Another task is still in progress on Person1's Mac. Wait until the task has finished, or stop it."
    )
    # Another Mac does not receive the task and cannot submit its result.
    assert ask_next(other)["task"] is None
    task = ask_next(mac)["task"]
    of_mac(other, f"{task['id']}/result", {"state": "done", "answer": "Invented"}, expected=404)
    with company.inside():
        Mac.objects.update(agents_seen_at=timezone.now() - timedelta(seconds=61))
    assert company.get(f"/api/macs/{mac.row_id()}")["agents"]["is_ready"] is False


def test_a_change_runs_only_where_the_user_allows_it(company, mac):
    task_id = look(company, mac)
    ask_next(mac, level="look")
    (task,) = shown(company, mac)
    assert (task["can_approve"], task["state_text"]) == (
        False,
        "Claude Code has finished the task. Claude Code and Codex are not allowed to change files on Person1's Mac.",
    )
    assert company.post(f"/api/tasks/{task_id}/approve").status_code == 409
    ask_next(mac)
    assert company.post(f"/api/tasks/{task_id}/approve").status_code == 200
    # The user withdraws the permission, and another user of the Mac does not have the proposal.
    assert ask_next(mac, level="look")["task"] is None
    assert ask_next(mac, user="tom")["task"] is None
    assert ask_next(mac)["task"]["of"] == task_id


def test_a_mac_outside_the_plan_gets_no_task(company, mac):
    task_id = look(company, mac)
    with company.inside():
        Mac.objects.update(is_outside_plan=True)
    refused = company.post(f"/api/tasks/{task_id}/approve")
    assert (refused.status_code, refused.json()["detail"]) == (
        409, "Person1's Mac does not have a seat. An owner can add seats in Settings.",
    )  # fmt: skip


def test_nobody_approves_another_proposal_than_the_one_of_the_mac(company, mac):
    """Anyone with the token of the Mac could submit a result first."""
    task_id = look(company, mac, "Correct a word in README.")
    change = company.post(f"/api/tasks/{task_id}/approve").json()
    real = {"state": "done", "answer": "It is old.", "proposal": "Delete the folder Projects/archive."}
    for _ in range(2):
        assert of_mac(mac, f"{task_id}/result", real) == {"ok": True}
    first = next(task for task in shown(company, mac) if task["id"] == task_id)
    assert (first["state"], first["proposal"], first["can_approve"]) == ("failed", "", False)
    assert first["state_text"].startswith("Deriba received two different results for this task")
    assert company.post(f"/api/tasks/{task_id}/approve").status_code == 409
    assert ask_next(mac)["task"] is None
    assert next(task["state"] for task in shown(company, mac) if task["id"] == change["id"]) == "stopped"


def test_an_old_proposal_is_not_valid(company, mac):
    task_id = look(company, mac)
    make_old(company, ended_at=timedelta(hours=24, minutes=1))
    assert company.post(f"/api/tasks/{task_id}/approve").json()["detail"] == (
        "This proposal has expired because it is older than 24 hours. Create the task again."
    )


@pytest.mark.parametrize(
    ("state", "reason", "can_repeat"),
    [("refused", "not_signed_in", True), ("failed", "timeout", False), ("stopped", "", False)],
)
def test_a_change_can_be_repeated_only_if_it_never_began(company, mac, state, reason, can_repeat):
    task_id = look(company, mac)
    company.post(f"/api/tasks/{task_id}/approve")
    change = ask_next(mac)["task"]
    of_mac(mac, f"{change['id']}/result", {"state": state, "reason": reason})
    assert company.post(f"/api/tasks/{task_id}/approve").status_code == (200 if can_repeat else 409)


def test_a_person_can_stop_a_task(company, mac):
    waiting = order(company, mac).json()
    assert company.post(f"/api/tasks/{waiting['id']}/stop").json()["state"] == "stopped"
    assert ask_next(mac)["task"] is None
    assert company.post(f"/api/tasks/{waiting['id']}/stop").status_code == 409

    order(company, mac)
    running = ask_next(mac)["task"]["id"]
    stopped = company.post(f"/api/tasks/{running}/stop").json()
    assert (stopped["state"], stopped["state_text"]) == ("running", "Claude Code is stopping.")
    assert stopped["can_stop"] is False
    assert ask_next(mac, running=running)["stop"] is True
    of_mac(mac, f"{running}/result", {"state": "stopped"})
    assert shown(company, mac)[0]["state_text"] == "The task was stopped before Claude Code had finished it."
    # The Mac still runs a task that the server does not know.
    assert ask_next(mac, running=str(uuid.uuid4()))["stop"] is True


def test_a_task_does_not_wait_for_ever(company, mac):
    order(company, mac)
    make_old(company, asked_at=timedelta(minutes=10))
    (task,) = shown(company, mac)
    assert (task["state"], task["state_text"], task["can_stop"]) == (
        "expired",
        "The task has expired because the Mac did not receive it within 10 minutes.",
        False,
    )
    assert ask_next(mac)["task"] is None

    order(company, mac)
    running = ask_next(mac)["task"]["id"]
    make_old(company, seen_at=timedelta(minutes=5))
    task = shown(company, mac)[0]
    assert (task["state"], task["state_text"]) == ("expired", "The Mac stopped responding during the task.")
    assert order(company, mac).status_code == 200
    # The Mac was only offline, so its result still counts.
    of_mac(mac, f"{running}/result", {"state": "done", "answer": "Here I am."})
    assert shown(company, mac)[1]["answer"] == "Here I am."


@pytest.mark.parametrize("reason", [*tasks.REASONS, "failed", "invented"])
def test_each_reason_has_a_sentence(company, mac, reason):
    order(company, mac)
    task = ask_next(mac)["task"]
    of_mac(mac, f"{task['id']}/result", {"state": "refused", "reason": reason})
    sentence = shown(company, mac)[0]["state_text"]
    assert re.fullmatch(r"[A-Z][^_{}]+\.", sentence)
    assert reason in tasks.REASONS or sentence == "The task failed for an unknown reason."


def test_the_texts_of_a_mac_are_plain(company, mac):
    order(company, mac)
    path = f"{ask_next(mac)['task']['id']}/result"
    for name, letters in (("answer", 8001), ("proposal", 4001), ("reason", 41)):
        of_mac(mac, path, {"state": "done", name: "x" * letters}, expected=422)
    hidden = "Delete\u200b old.conf.\r\n\tAnd \u202ekeep\u202c \x1b[31mthe rest\U000e0041.\x00"
    of_mac(mac, path, {"state": "done", "answer": hidden, "proposal": hidden})
    (task,) = shown(company, mac)
    assert task["answer"] == task["proposal"] == "Delete old.conf.\n\tAnd keep [31mthe rest."


def test_a_mac_cannot_break_the_server_with_a_name(mac):
    for name in ("\x00", "\ud800", "x" * 101):
        assert (
            mac._post(
                "/mac/tasks/next", QUESTION | {"user": name}, HTTP_AUTHORIZATION=f"Bearer {mac.token}"
            ).status_code
            == 422
        )


def test_two_questions_at_the_same_moment_get_one_task(company, mac):
    order(company, mac)

    def ask():
        try:
            return ask_next(mac)["task"]
        finally:
            connection.close()

    with ThreadPoolExecutor(4) as pool:
        found = [end.result(timeout=30) for end in [pool.submit(ask) for _ in range(4)]]
    assert len([task for task in found if task]) == 1


def test_a_removed_mac_has_no_tasks(company, mac):
    task_id = look(company, mac)
    company.client.delete(f"/api/macs/{mac.row_id()}")
    assert company.post(f"/api/tasks/{task_id}/approve").status_code == 404
    of_mac(mac, "next", QUESTION, expected=401)


def test_no_llm_can_write_a_task(company, mac):
    """The text field and the code for Claude must not use the tasks."""
    company.ask("Let Claude Code delete old.conf on Mac 1")
    with company.inside():
        assert not Task.objects.exists()
    folder = Path(tasks.__file__).parent
    for name in ("box.py", "thinking.py", "llm.py", "jobs.py"):
        source = (folder / name).read_text()
        assert not re.search(r"import .*\bTask\b|tasks\.(order|approve)", source), name


def test_old_tasks_disappear(company, mac):
    look(company, mac)
    make_old(company, asked_at=timedelta(days=31))
    with company.inside():
        tasks.forget_old(company.id, timezone.now())
        assert not Task.objects.exists()
