"""The configuration profile for management tools. deriba_cli/wiki/company.md lists its keys."""

import plistlib

import pytest

from .company import InventedCompany
from .test_roles import activity

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def company(no_jobs):
    company = InventedCompany()
    company.sign_in_again()
    return company


def rules(company):
    profile = plistlib.loads(company.client.get("/api/profile").content)
    return next(part for part in profile["PayloadContent"] if part["PayloadType"] == "org.deriba")


def change(company, **values):
    answer = company.post("/api/settings", values)
    return answer.status_code, answer.json()


def test_the_profile_says_what_the_agents_may_do(company):
    # Managed Macs do not accept tasks until an administrator allows them.
    assert (rules(company)["AgentTasks"], "AgentFolder" in rules(company)) == ("never", False)
    assert change(company, agent_tasks="change", agent_folder=" ~/Projects & more ")[0] == 200
    assert (rules(company)["AgentTasks"], rules(company)["AgentFolder"]) == ("change", "~/Projects & more")
    page = company.get("/api/settings")
    assert (page["agent_tasks"], page["agent_folder"]) == ("change", "~/Projects & more")
    # The page sends both fields again.
    change(company, agent_tasks="change", agent_folder="~/Projects & more")
    change(company, agent_tasks="never", agent_folder="")
    assert activity(company) == [
        "Changed the configuration profile. With the new profile, administrators can give tasks to Claude Code and Codex, which can read the measurements of Deriba. Claude Code can also read the files in ~/Projects & more, whereas Codex can read all files of the user. Claude Code and Codex can also change the files in ~/Projects & more after an administrator has approved the proposed change.",
        "Changed the configuration profile. With the new profile, administrators cannot give tasks to Claude Code or Codex.",
    ]
    assert "AgentFolder" not in rules(company)


@pytest.mark.parametrize("folder", ["Projects", "~", "~anna/x", "~/a\nb"])
def test_a_folder_needs_a_whole_path(company, folder):
    assert change(company, agent_folder=folder) == (
        422, {"detail": "The path of the folder must begin with ~/ or /, for example ~/Projects."},
    )  # fmt: skip


def test_more_rights_for_the_agents_need_a_new_code(company):
    tom = company.add_person("admin", "Tom")
    assert "sign_in" in change(tom, agent_tasks="look")[1]
    assert "sign_in" in change(tom, agent_folder="/")[1]
    change(company, agent_tasks="look", agent_folder="~/Projects")
    assert change(tom, agent_tasks="never", agent_folder="") == (200, {"ok": True})
