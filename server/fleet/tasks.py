"""Tasks for Claude Code and Codex on a Mac (docs/PROTOCOL.md).

The Mac runs a task only if its user or the configuration profile of the company allows this. In the
first run, the agent can only read files. If it proposes a change, a person has to approve it. The Mac
then uses its own copy of the proposal, so this server cannot alter it.

An LLM must never write or approve a task. Therefore, thinking.py and box.py do not use this file.
"""

import hashlib
import uuid
from datetime import datetime, timedelta
from typing import Any

from django.db.models import Q

from . import roles, words
from .cards import NeedsFreshSignInError, NotPossibleError
from .models import Mac, Task, User
from .plain import lines

SECONDS_BETWEEN_QUESTIONS = 15
# A Mac is ready if it asked for tasks in this time.
TIME_OF_A_READY_MAC = timedelta(minutes=1)
# A task expires if the Mac does not fetch it, or stops reporting about it, in this time.
TIME_TO_FETCH = timedelta(minutes=10)
TIME_OF_SILENCE = timedelta(minutes=5)
# The Mac deletes a proposal after this time.
TIME_TO_APPROVE = timedelta(hours=24)
KEPT_DAYS = 30
MOST_LETTERS, MOST_LETTERS_OF_AN_ANSWER, MOST_LETTERS_OF_A_PROPOSAL = 4000, 8000, 4000
SHOWN_TASKS = 20
EXPIRED = "expired"
TWO_RESULTS = "two_results"

REASONS = {
    "not_allowed": "{agent} does not have permission for this task. The user of this Mac or your company has to give the permission first.",
    "not_installed": "{agent} is not installed on this Mac.",
    "not_signed_in": "The user of this Mac has not signed in to {agent}.",
    "personal_plan": "The user of this Mac has signed in to {agent} with a personal plan. Tasks require an API key or a plan for teams or companies.",
    # The two limits are in deriba_cli/go/internal/agents.
    "too_many": "Deriba has already started 10 tasks on this Mac in the last hour, which is the limit. Create the task again later.",
    "timeout": "Deriba stopped {agent} because the task took longer than 10 minutes.",
    TWO_RESULTS: "Deriba received two different results for this task and does not display either of them, because another computer may be using the identity of this Mac. Remove the Mac from the company, replace the link in Settings, under Add Macs, and open the new link on the Mac.",
    "no_proposal": "Deriba did not find this proposal among the proposals of the last 24 hours on this Mac. Create the task again.",
}


def _is_running(now: datetime) -> Q:
    return Q(state=Task.State.RUNNING, seen_at__gt=now - TIME_OF_SILENCE)


def _is_waiting(now: datetime) -> Q:
    return Q(state=Task.State.WAITING, asked_at__gt=now - TIME_TO_FETCH)


def _state_of(task: Task, now: datetime) -> str:
    is_late = (task.state == Task.State.WAITING and task.asked_at <= now - TIME_TO_FETCH) or (
        task.state == Task.State.RUNNING and task.seen_at <= now - TIME_OF_SILENCE
    )
    return EXPIRED if is_late else task.state


def is_ready(mac: Mac, now: datetime) -> bool:
    return mac.agents_seen_at is not None and mac.agents_seen_at > now - TIME_OF_A_READY_MAC


# --- Requests from users ----------------------------------------------------------------


def _obstacle(mac: Mac, agent: str, now: datetime) -> str:
    """Returns why this Mac cannot receive a task now, or an empty text."""
    name = words.title_of(mac)
    if mac.is_outside_plan:
        return f"{name} does not have a seat. An owner can add seats in Settings."
    if not is_ready(mac, now):
        return (
            f"Deriba cannot start tasks on {name} at the moment, because the Mac is asleep, nobody is signed in to "
            "macOS, or somebody has prohibited tasks."
        )
    if agent not in mac.agents.split():
        return f"{Task.Agent(agent).label} is not installed on {name}."
    if Task.objects.filter(_is_waiting(now) | _is_running(now), mac=mac).exists():
        return f"Another task is still in progress on {name}. Wait until the task has finished, or stop it."
    return ""


def _obstacle_to_change(look: Task, now: datetime) -> str:
    """Returns why the proposal of this task cannot be approved now, or an empty text."""
    if not look.proposal:
        return "This task does not contain a proposal."
    if look.ended_at <= now - TIME_TO_APPROVE:
        hours = TIME_TO_APPROVE // timedelta(hours=1)
        return f"This proposal has expired because it is older than {hours} hours. Create the task again."
    # The Mac carries out a proposal once. It can try again only if it refused to start.
    was_fetched = Q(seen_at__isnull=False) & ~Q(state=Task.State.REFUSED)
    if look.changes.filter(_is_waiting(now) | was_fetched).exists():
        return "Somebody has already approved this proposal."
    if look.mac.agent_level != "change":
        return f"Claude Code and Codex are not allowed to change files on {words.title_of(look.mac)}."
    return _obstacle(look.mac, look.agent, now)


def _lock(mac_id: int) -> Mac:
    """Prevents two orders for the same Mac at the same time."""
    return Mac.objects.select_for_update(of=("self",), no_key=True).get(id=mac_id)


def order(mac: Mac, user: User, agent: str, text: str, now: datetime, *, has_signed_in_now: bool) -> Task:
    if obstacle := _obstacle(_lock(mac.id), agent, now):
        raise NotPossibleError(obstacle)
    if not (text := lines(text)):
        raise NotPossibleError("Enter a description of the task.")
    if not has_signed_in_now:
        raise NeedsFreshSignInError
    task = Task.objects.create(company_id=mac.company_id, mac=mac, agent=agent, text=text, asked_by=user, asked_at=now)
    # The text can name a person, so it does not appear in the activity log.
    roles.note(mac.company_id, user, f"Gave {task.get_agent_display()} a task on {words.title_of(mac)}.")
    return task


def approve(look: Task, user: User, now: datetime, *, has_signed_in_now: bool) -> Task:
    look.mac = _lock(look.mac_id)
    if obstacle := _obstacle_to_change(look, now):
        raise NotPossibleError(obstacle)
    if not has_signed_in_now:
        raise NeedsFreshSignInError
    task = Task.objects.create(
        company_id=look.company_id, mac=look.mac, agent=look.agent, of=look, asked_by=user, asked_at=now
    )
    name = words.title_of(look.mac)
    roles.note(look.company_id, user, f"Approved a change by {look.get_agent_display()} on {name}.")
    return task


def stop(task: Task, user: User, now: datetime) -> None:
    """Stops a waiting task immediately, and a running one when the Mac asks again."""
    same = Task.objects.filter(id=task.id)
    is_stopped = same.filter(_is_waiting(now)).update(state=Task.State.STOPPED, stopped_at=now, ended_at=now)
    is_stopped = is_stopped or same.filter(_is_running(now), stopped_at=None).update(stopped_at=now)
    if not is_stopped:
        raise NotPossibleError("This task has already ended.")
    roles.note(task.company_id, user, f"Stopped {task.get_agent_display()} on {words.title_of(task.mac)}.")
    task.refresh_from_db()


# --- What the pages show -----------------------------------------------------------------


def agents_of(mac: Mac, now: datetime) -> dict[str, Any] | None:
    if mac.agents_seen_at is None:
        return None
    return {"names": mac.agents.split(), "level": mac.agent_level, "is_ready": is_ready(mac, now)}


def documents(mac: Mac, role: str, now: datetime) -> list[dict[str, Any]]:
    latest = Task.objects.filter(mac=mac).select_related("mac", "of", "asked_by").order_by("-asked_at")
    return [document(task, role, now) for task in latest[:SHOWN_TASKS]]


def document(task: Task, role: str, now: datetime) -> dict[str, Any]:
    """Only people who can give tasks see their texts and answers, which can contain names and files."""
    state = _state_of(task, now)
    shown = {
        "id": str(task.id), "agent_name": task.get_agent_display(),
        "level": "change" if task.of else "look", "state": state, "state_text": _sentence(task, state),
        "text": "", "answer": "", "proposal": "", "can_approve": False, "can_stop": False,
        "asked_by": task.asked_by.short_name if task.asked_by else "", "asked_at": task.asked_at.isoformat(),
    }  # fmt: skip
    if not roles.includes(role, "tasks"):
        return shown
    obstacle = _obstacle_to_change(task, now)
    if task.proposal and obstacle:
        shown["state_text"] += f" {obstacle}"
    is_open = state in (Task.State.WAITING, Task.State.RUNNING)
    return shown | {
        "text": task.of.proposal if task.of else task.text, "answer": task.answer, "proposal": task.proposal,
        "can_approve": not obstacle, "can_stop": is_open and task.stopped_at is None,
    }  # fmt: skip


def _sentence(task: Task, state: str) -> str:
    agent = task.get_agent_display()
    if state == EXPIRED:
        if task.seen_at is None:
            minutes = TIME_TO_FETCH // timedelta(minutes=1)
            return f"The task has expired because the Mac did not receive it within {minutes} minutes."
        return "The Mac stopped responding during the task."
    if state == Task.State.RUNNING:
        return f"{agent} is stopping." if task.stopped_at else f"{agent} is working on the task."
    if state in (Task.State.FAILED, Task.State.REFUSED):
        return REASONS.get(task.reason, "The task failed for an unknown reason.").format(agent=agent)
    return {
        Task.State.WAITING: "The Mac has not received the task yet.",
        # The Mac also stops a task if its user logs out or withdraws the permission.
        Task.State.STOPPED: f"The task was stopped before {agent} had finished it.",
        Task.State.DONE: f"{agent} has finished the task.",
    }[state]


# --- What the Mac asks and reports -------------------------------------------------------


def next_for(
    mac_id: int, account: str, agents: list[str], level: str, running: uuid.UUID | None, now: datetime
) -> dict[str, Any]:
    """Returns the next task for the Mac. The update also locks the Mac, so that two requests at the same
    moment cannot get the same task."""
    Mac.objects.filter(id=mac_id).update(agents=" ".join(agents), agent_level=level, agents_seen_at=now)
    of_mac = Task.objects.filter(mac_id=mac_id)
    answer = {"task": None, "stop": False, "next_seconds": SECONDS_BETWEEN_QUESTIONS}
    if running:
        wanted = of_mac.filter(id=running, state=Task.State.RUNNING)
        wanted.update(seen_at=now)
        return answer | {"stop": not wanted.filter(stopped_at=None).exists()}
    if of_mac.filter(_is_running(now)).exists():
        # Another user of this Mac has a task.
        return answer
    is_for_account = Q(of=None) | Q(of__account=account) if level == "change" else Q(of=None)
    waiting = of_mac.filter(_is_waiting(now), is_for_account, agent__in=agents)
    task = waiting.first()
    # The user may stop the task at the same time.
    if task is None or not waiting.filter(id=task.id).update(state=Task.State.RUNNING, seen_at=now, account=account):
        return answer
    document = {"id": str(task.id), "agent": task.agent, "text": task.text, "of": str(task.of_id or "")}
    if task.of is None:
        return answer | {"task": document | {"level": "look", "proposal_sha256": ""}}
    # The Mac compares it with its own copy of the proposal.
    read = hashlib.sha256(task.of.proposal.encode()).hexdigest()
    return answer | {"task": document | {"level": "change", "proposal_sha256": read}}


def note_result(
    mac_id: int, task_id: uuid.UUID, state: str, answer: str, proposal: str, reason: str, now: datetime
) -> bool:
    """Stores a result, and returns whether the Mac has this task. Repeated and late results are allowed."""
    task = Task.objects.select_for_update(of=("self",)).filter(id=task_id, mac_id=mac_id).first()
    if task is None:
        return False
    # Only the first run can propose a change. The second one carries it out.
    has_proposal = state == Task.State.DONE and task.of_id is None
    result = (state, lines(answer), lines(proposal) if has_proposal else "", reason)
    if task.state == Task.State.RUNNING:
        task.state, task.answer, task.proposal, task.reason = result
        task.ended_at = now
        task.save()
    elif task.reason != TWO_RESULTS and result != (task.state, task.answer, task.proposal, task.reason):
        _forget_result(task, now)
    return True


def _forget_result(task: Task, now: datetime) -> None:
    """A Mac repeats only the same result. A thief with its token could show another proposal than the one
    that the Mac then carries out."""
    task.state, task.answer, task.proposal, task.reason = Task.State.FAILED, "", "", TWO_RESULTS
    task.save()
    task.changes.filter(_is_waiting(now)).update(state=Task.State.STOPPED, stopped_at=now, ended_at=now)
    task.changes.filter(_is_running(now), stopped_at=None).update(stopped_at=now)


def forget_old(company_id: int, now: datetime) -> None:
    """Deletes old tasks, because their answers can contain parts of files."""
    Task.objects.filter(company_id=company_id, asked_at__lt=now - timedelta(days=KEPT_DAYS)).delete()
