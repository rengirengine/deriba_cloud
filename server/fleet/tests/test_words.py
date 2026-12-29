"""Headlines, buttons and rules must not contain technical terms."""

import re
from pathlib import Path

import pytest

from fleet import cards, roles, words
from fleet.models import AgentTasks, Company, Mac, Place, Rule

# The text below a headline may contain these, because administrators need the cause.
TECHNICAL = re.compile(
    r"\b(DNS|IPv4|IPv6|DHCP|TCP|proxy|gateway|latency|packet|hop|ping|resolver|MTU)\b", re.IGNORECASE
)
BERLIN = Place(name="Berlin", kind="office")
LENA, SERVER = Mac(person="Lena Example", name="MBP-LE"), Mac(name="mini-3", person="Admin", is_server=True)


def headlines() -> list[str]:
    return [
        words.headline(BERLIN, [LENA] * number, total, repair, cause)
        for repair, cause in [*((repair, "") for repair in words.REPAIRS), *(("", cause) for cause in words.CAUSES)]
        for number, total in ((1, 1), (1, 2), (1, 9), (4, 9), (9, 9))
    ]


def explanations() -> list[str]:
    texts = []
    for repair, entry in words.REPAIRS.items():
        texts += [entry.risk, words.button(repair, [LENA]), words.button(repair, [LENA, SERVER])]
        texts += [words.rule_sentence(kind, repair, "Berlin", "Monday") for kind in ("alone", "never", "pause", "wake")]
        texts += [words.repaired_line(mac, repair, 14) for mac in (LENA, SERVER)]
    for cause in [*words.CAUSES, "something_new"]:
        texts += [words.cause_words(cause).advice, words.failure_of(cause, "Lena"), words.failure_in(cause, "Berlin")]
    return texts


def test_headlines_name_the_symptom():
    for text in headlines():
        assert not TECHNICAL.search(text), text


def test_sentences_are_short():
    for text in headlines() + explanations():
        assert "{" not in text, text
        for sentence in re.split(r"(?<=[.!?]) ", text):
            assert len(sentence.split()) <= 24, sentence


def test_the_names_are_the_names_of_the_command_line():
    """Both repositories use the same IDs. Unknown IDs become a general sentence."""
    source = Path(__file__).parents[4] / "deriba_cli/go/internal"
    if not source.exists():
        pytest.skip("the repository of the command line is not here")
    causes = (source / "diagnosis/cause.go").read_text()
    repairs = (source / "repair/table.go").read_text()
    for cause in {*words.CAUSES, *words.OF_THE_OFFICE}:
        assert f'"{cause}"' in causes, cause
    for repair in [*words.REPAIRS, *words.OWN_REPAIRS]:
        assert f'"{repair}"' in repairs, repair


@pytest.mark.parametrize(
    ("number", "total", "expected"),
    [
        (12, 84, "Berlin: 12 of 84 Macs cannot reach websites."),
        (1, 2, "Berlin: Lena's Mac cannot reach websites."),
        (83, 84, "Berlin: 83 of 84 Macs cannot reach websites."),
        (84, 84, "Berlin: 84 of 84 Macs cannot reach websites."),
    ],
)
def test_the_headline(number, total, expected):
    assert words.headline(BERLIN, [LENA] * number, total, "change_name_server", "name_server") == expected


def test_the_headline_of_a_solved_problem_describes_the_past():
    solved = words.headline(BERLIN, [LENA] * 12, 84, "change_name_server", "name_server", is_over=True)
    assert solved == "Berlin: 12 of 84 Macs could not reach websites."


def test_the_result():
    tom = Mac(person="Tom", name="x")
    works, failed = "The internet connection is working again on", "The repair did not solve the problem"
    refused = "because another repair was in progress, the hourly limit of repairs was reached, or this repair is not allowed."
    assert words.result([tom] * 11, [LENA], 0) == (
        f"{works} 11 of 12 Macs. {failed} on Lena's Mac, whose settings are the same as before."
    )
    assert words.result([tom], [], 0) == f"{works} Tom's Mac."
    assert words.result([tom] * 2, [], 0) == f"{works} both Macs."
    assert words.result([tom] * 3, [], 0) == f"{works} all 3 Macs."
    assert words.result([], [LENA], 0) == f"{failed}. The settings of the Mac are the same as before."
    assert words.result([], [LENA, tom], 0) == (
        f"{failed} on Lena's Mac and Tom's Mac, whose settings are the same as before."
    )
    assert words.result([], [], 1) == "The repair is in progress."
    assert words.result([], [], 2) == "The repair is in progress on both Macs."
    assert words.result([tom], [], 2) == "The repair is in progress on 2 of 3 Macs."
    assert words.result([], [], 0, [LENA]) == "Lena's Mac did not respond within 10 minutes and may be asleep."
    assert words.result([tom] * 10, [], 0, [tom] * 2) == (
        f"{works} 10 of 12 Macs. Tom's Mac and Tom's Mac did not respond within 10 minutes and may be asleep."
    )
    assert words.result([], [], 0, refused=[LENA]) == f"Deriba did not start the repair on Lena's Mac, {refused}"
    assert words.result([tom], [LENA], 0, refused=[tom]) == (
        f"{works} 1 of 3 Macs. {failed} on Lena's Mac, whose settings are the same as before. "
        f"Deriba did not start the repair on Tom's Mac, {refused}"
    )
    assert words.result([], [], 1, refused=[LENA]) == "The repair is in progress on 1 of 2 Macs."


def test_an_undo_that_did_not_reach_every_mac():
    again = "Click Undo to try again."
    assert words.partly_undone(0, [LENA]) == f"Deriba could not restore the previous settings of Lena's Mac. {again}"
    assert words.partly_undone(11, [LENA]) == (
        f"Deriba restored the previous settings of 11 Macs, but could not restore those of Lena's Mac. {again}"
    )


def test_the_agents_in_the_profile():
    """Without a folder, Codex rejects all tasks, and Claude Code can read only the measurements."""
    without_folder = (
        "With the new profile, administrators can give tasks to Claude Code, which can read only the measurements of "
        "Deriba. Codex does not accept tasks without a folder."
    )
    with_folder = (
        "With the new profile, administrators can give tasks to Claude Code and Codex, which can read the measurements "
        "of Deriba. Claude Code can also read the files in ~/Projects, whereas Codex can read all files of the user."
    )
    assert words.agent_tasks(AgentTasks.NEVER, "") == (
        "With the new profile, administrators cannot give tasks to Claude Code or Codex."
    )
    assert words.agent_tasks(AgentTasks.LOOK, "") == words.agent_tasks(AgentTasks.CHANGE, "") == without_folder
    assert words.agent_tasks(AgentTasks.LOOK, "~/Projects") == with_folder
    assert words.agent_tasks(AgentTasks.CHANGE, "~/Projects") == (
        f"{with_folder} Claude Code and Codex can also change the files in ~/Projects after an administrator has "
        "approved the proposed change."
    )


def test_a_rule_that_prohibits_a_repair_applies_to_any_mac():
    assert words.rule_sentence("never", "disconnect_vpn", "") == "Never disconnect the VPN on any Mac"
    assert words.rule_sentence("never", "disconnect_vpn", "Berlin") == "Never disconnect the VPN in Berlin"
    assert words.rule_sentence("alone", "change_name_server", "") == "Change the DNS server automatically on all Macs"


def test_a_rule_can_be_about_a_network_without_a_name():
    rule = Rule(kind="never", repair="turn_off_ipv6", place=Place(), company=Company(time_zone="Europe/Berlin"))
    assert cards.sentence_of(rule) == "Never turn off IPv6 in an unnamed network"


def test_each_permission_has_a_refusal():
    assert roles.DEEDS.keys() == roles.PERMISSIONS.keys()


def test_the_list_of_repairs():
    tom = Mac(person="Tom", name="x")
    assert words.repaired_line(tom, "restart_wifi", 14) == (
        "Deriba restarted Wi-Fi on Tom's Mac. The connection returned after 14 seconds."
    )
    assert words.repaired_line(SERVER, "turn_off_ipv6", 14) == "Deriba turned off IPv6 on mini-3."
    assert words.repaired_line(tom, "open_sign_in_page", 0) == (
        "Deriba opened the sign-in page of the network on Tom's Mac."
    )
    assert words.repaired_line(tom, "something_new", 14) == "Deriba repaired the connection on Tom's Mac."


def test_every_cause_has_a_past():
    for cause in [*words.CAUSES, "something_new"]:
        for present in (words.cause_words(cause).one, words.cause_words(cause).many):
            past = words.in_past(present)
            assert present.startswith(("was ", "were ")) or past != present, present
            assert past.split(" ", 1)[1].endswith(present.split(" ", 1)[1])
    assert words.in_past("cannot reach websites") == "could not reach websites"
