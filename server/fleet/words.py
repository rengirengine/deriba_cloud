"""All sentences about Macs, their problems and their repairs.

A headline names the symptom, such as "Lena's Mac cannot reach websites." The text below it names
the cause and the consequences of the repair.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from .models import AgentTasks, Level, Mac, Place


@dataclass(frozen=True)
class RepairWords:
    one: str
    many: str
    # "Turn off IPv6 on Lena's Mac" is a button, and "Never turn off IPv6 in Berlin" is a rule.
    order: str
    done: str
    risk: str


# An administrator can order these repairs in the dashboard. An offline Mac cannot receive orders.
REPAIRS = {
    "change_name_server": RepairWords(
        "cannot reach websites",
        "cannot reach websites",
        "change the DNS server",
        "changed the DNS server",
        "The DNS server of this network is not responding. Until it responds again, Deriba can use the DNS server of "
        "Cloudflare or Quad9, which receives the names of the visited websites. Internal servers may be unreachable "
        "during this time.",
    ),
    "turn_off_proxy": RepairWords(
        "cannot reach websites",
        "cannot reach websites",
        "turn off the proxy",
        "turned off the proxy",
        "The proxy server is not responding. Deriba can turn off the proxy until the server responds again, but "
        "internal websites of your company may be unreachable during this time.",
    ),
    "turn_off_ipv6": RepairWords(
        "loads websites slowly",
        "load websites slowly",
        "turn off IPv6",
        "turned off IPv6",
        "IPv6 is not working on this network. If Deriba turns off IPv6, websites load at normal speed, but services that "
        "require IPv6 will be unreachable. Deriba checks every hour whether it can turn IPv6 on again.",
    ),
    "clear_name_cache": RepairWords(
        "cannot reach websites",
        "cannot reach websites",
        "clear the DNS cache",
        "cleared the DNS cache",
        "The DNS cache of macOS contains outdated addresses of websites. Deriba can delete these addresses without "
        "changing any settings.",
    ),
    "disconnect_vpn": RepairWords(
        "cannot reach the internet through the VPN",
        "cannot reach the internet through the VPN",
        "disconnect the VPN",
        "disconnected the VPN",
        "The internet connection is working without the VPN. If Deriba disconnects the VPN, internal files and websites "
        "may be unreachable until somebody connects it again. On public Wi-Fi, other people may see the names of the "
        "visited websites.",
    ),
}

# The Macs make these repairs without an order from the dashboard.
OWN_REPAIRS = {
    "restart_wifi": ("restart Wi-Fi", "restarted Wi-Fi"),
    "renew_address": ("request a new IP address", "requested a new IP address"),
    "turn_on_wifi": ("turn on Wi-Fi", "turned on Wi-Fi"),
    "open_sign_in_page": ("open the sign-in page", "opened the sign-in page of the network"),
}

LEVELS = {
    Level.ALONE: "Deriba restarts Wi-Fi, requests new IP addresses and clears the DNS cache automatically. "
    "It asks for permission before all other repairs.",
    # The users answer on their Macs, and the others in the dashboard.
    Level.ASK: "Deriba asks the users of the Macs, the help desk or an administrator for permission before all repairs.",
    Level.ADVISE: "Instead of making repairs, Deriba explains how the users and administrators can solve the problems.",
}


def agent_tasks(tasks: str, folder: str) -> str:
    """What the configuration profile of a company allows. Without a folder, Claude Code and Codex cannot read or
    change files (deriba_cli/go/internal/agents)."""
    if tasks == AgentTasks.NEVER:
        return "With the new profile, administrators cannot give tasks to Claude Code or Codex."
    if not folder:
        return (
            "With the new profile, administrators can give tasks to Claude Code, which can read only the measurements "
            "of Deriba. Codex does not accept tasks without a folder."
        )
    text = (
        "With the new profile, administrators can give tasks to Claude Code and Codex, which can read the measurements "
        f"of Deriba. Claude Code can also read the files in {folder}, whereas Codex can read all files of the user."
    )
    if tasks == AgentTasks.CHANGE:
        text += (
            f" Claude Code and Codex can also change the files in {folder} after an administrator has approved the "
            "proposed change."
        )
    return text


@dataclass(frozen=True)
class CauseWords:
    one: str
    many: str
    advice: str
    # The failed part and what happened to it: "Lena's router" "did not respond".
    part: str
    failure: str


_ROUTER = "Restart the router by unplugging its power cable for 10 seconds."
_PROVIDER = "Call the internet provider if the problem lasts longer than an hour."
_RESTART = "The connection usually returns within two minutes."
CAUSES = {
    "no_network": CauseWords("was not connected to a network", "were not connected to a network", "", "Mac", "was not connected to a network"),
    "wifi_signal": CauseWords("has a weak Wi-Fi signal", "have a weak Wi-Fi signal", "Move the Mac closer to the access point, or check whether the access point has failed.", "Wi-Fi signal", "was too weak for a stable connection"),
    "wifi": CauseWords("has an unstable Wi-Fi connection", "have an unstable Wi-Fi connection", "Move the Mac closer to the access point. If the connection remains unstable, restart the access point.", "Wi-Fi connection", "was unstable"),
    "cable": CauseWords("has an unstable Ethernet connection", "have an unstable Ethernet connection", "Check whether the network cable is firmly plugged in at both ends, or replace the cable. If the connection remains unstable, restart the switch.", "Ethernet connection", "was unstable"),
    "first_hop": CauseWords("has an unstable connection to the router", "have an unstable connection to the router", _ROUTER, "connection to the router", "was unstable"),
    "router": CauseWords("cannot reach the router", "cannot reach the router", _ROUTER, "router", "did not respond"),
    "router_restart": CauseWords("cannot reach the internet, probably because the router restarted", "cannot reach the internet, probably because the router restarted", _RESTART, "router", "probably restarted"),
    "device_restart": CauseWords("cannot reach the internet, probably because a device in the network restarted", "cannot reach the internet, probably because a device in the network restarted", _RESTART, "network", "was interrupted, probably because one of its devices restarted"),
    "name_server": CauseWords("cannot reach websites", "cannot reach websites", "The DNS server of this network is not responding. Restart the router or the server that provides the DNS service.", "DNS server", "did not respond"),
    "ipv4": CauseWords("cannot reach many websites", "cannot reach many websites", f"IPv4 is not working on this network. {_ROUTER} {_PROVIDER}", "IPv4 connection", "was not working"),
    "ipv6": CauseWords("loads websites slowly", "load websites slowly", f"IPv6 is not working on this network. {_ROUTER}", "IPv6 connection", "was not working"),
    "traffic": CauseWords("has a slow internet connection because of a large data transfer", "have a slow internet connection because of large data transfers", "Pause large downloads, uploads and backups.", "Mac", "transferred large amounts of data"),
    "slow_vpn": CauseWords("has a slow VPN connection", "have a slow VPN connection", "Disconnect the VPN, or select another server in the VPN app.", "VPN connection", "was slow"),
    "vpn_or_provider": CauseWords("is affected by a problem of the VPN or the internet provider", "are affected by a problem of the VPN or the internet provider", "Disconnect the VPN on one of the Macs for a minute. If this Mac can reach websites without the VPN, select another server in the VPN app. Otherwise, call the internet provider.", "VPN or internet provider", "had a problem"),
    "provider": CauseWords("is affected by a problem of the internet provider", "are affected by a problem of the internet provider", f"The router and the Macs are working. {_PROVIDER}", "internet provider", "had a problem"),
    "local_device": CauseWords("is affected by a problem of the modem", "are affected by a problem of the modem", "The modem or another device between the router and the internet has a problem. Restart the modem first and the router afterwards.", "modem or another device behind the router", "had a problem"),
    "target": CauseWords("cannot reach one website", "cannot reach one website", "The operator of the website has to solve this problem. Try again later.", "", "The internet connection was working, but one website did not respond"),
}  # fmt: skip
UNKNOWN_CAUSE = CauseWords(
    "has a slow or interrupted internet connection",
    "have a slow or interrupted internet connection",
    f"{_ROUTER} {_PROVIDER}",
    "internet connection",
    "was slow or interrupted",
)

# These problems have the same cause for everybody in an office, so one card is enough.
OF_THE_OFFICE = {
    "first_hop",
    "router",
    "router_restart",
    "device_restart",
    "name_server",
    "ipv4",
    "ipv6",
    "provider",
    "local_device",
    "vpn_or_provider",
}


def cause_words(cause: str) -> CauseWords:
    return CAUSES.get(cause, UNKNOWN_CAUSE)


def failure_of(cause: str, person: str) -> str:
    """Lena's router did not respond."""
    words = cause_words(cause)
    return f"{possessive(person)} {words.part} {words.failure}" if words.part else words.failure


def failure_in(cause: str, place: str) -> str:
    """The router in Berlin did not respond."""
    words = cause_words(cause)
    return f"The {words.part} in {place} {words.failure}" if words.part else words.failure


PAST = {
    "has": "had", "have": "had", "cannot": "could not", "is": "was", "are": "were", "load": "loaded", "loads": "loaded",
}  # fmt: skip


def in_past(words: str) -> str:
    """Cannot reach websites: could not reach websites."""
    verb, rest = words.split(" ", 1)
    return f"{PAST.get(verb, verb)} {rest}"


def possessive(name: str) -> str:
    return f"{name}'" if name.endswith("s") else f"{name}'s"


def title_of(mac: Mac) -> str:
    """Tom's Mac, or the name of a server or of a Mac without a known person."""
    if mac.person and not mac.is_server:
        return f"{possessive(mac.person.split(' ')[0])} Mac"
    return mac.name


def count_of(number: int) -> str:
    return "1 Mac" if number == 1 else f"{number} Macs"


def list_of(names: Sequence[str]) -> str:
    """Anna's Mac, Tom's Mac and 4 more."""
    if len(names) > 3:
        return f"{', '.join(names[:2])} and {len(names) - 2} more"
    return " and ".join([", ".join(names[:-1]), names[-1]]) if len(names) > 1 else "".join(names)


def name_of(place: Place | None, number: int = 0) -> str:
    if place is None:
        return ""
    return place.name or (f"Unnamed network with {count_of(number)}" if number else "An unnamed network")


def problem_words(repair: str, cause: str) -> RepairWords | CauseWords:
    """Prefers the words of the repair, because a VPN that blocks all traffic has the cause slow_vpn."""
    return REPAIRS.get(repair) or cause_words(cause)


def headline(
    place: Place | None, macs: Sequence[Mac], total: int, repair: str, cause: str, *, is_over: bool = False
) -> str:
    """Berlin: 12 of 84 Macs cannot reach websites."""
    words = problem_words(repair, cause)
    number = len(macs)
    problem = words.one if number == 1 else words.many
    if is_over:
        problem = in_past(problem)
    if number == 1:
        where = f"{name_of(place, total)}: " if place and total > 1 else ""
        return f"{where}{title_of(macs[0])} {problem}."
    if place is None:
        return f"{number} Macs {problem}."
    return f"{name_of(place, total)}: {number} of {total} Macs {problem}."


def _capital(text: str) -> str:
    return text[0].upper() + text[1:]


def button(repair: str, macs: Sequence[Mac]) -> str:
    target = title_of(macs[0]) if len(macs) == 1 else count_of(len(macs))
    return f"{_capital(REPAIRS[repair].order)} on {target}"


def titles_of(macs: Sequence[Mac]) -> str:
    return list_of([title_of(mac) for mac in macs])


def result(
    done: Sequence[Mac], failed: Sequence[Mac], waiting: int, silent: Sequence[Mac] = (), refused: Sequence[Mac] = ()
) -> str:
    """The internet connection is working again on 11 of 12 Macs. The repair did not solve the problem on Lena's
    Mac, whose settings are the same as before."""
    total = len(done) + len(failed) + waiting + len(silent) + len(refused)
    if waiting:
        return f"The repair is in progress on {part_of(waiting, total)}." if total > 1 else "The repair is in progress."
    sentences = []
    if done:
        where = title_of(done[0]) if total == 1 else part_of(len(done), total)
        sentences.append(f"The internet connection is working again on {where}.")
    if failed and total == 1:
        sentences.append("The repair did not solve the problem. The settings of the Mac are the same as before.")
    elif failed:
        sentences.append(
            f"The repair did not solve the problem on {titles_of(failed)}, whose settings are the same as before."
        )
    if refused:
        # The server does not store which of these reasons the Mac reported.
        sentences.append(
            f"Deriba did not start the repair on {titles_of(refused)}, because another repair was in progress, "
            "the hourly limit of repairs was reached, or this repair is not allowed."
        )
    if silent:
        sentences.append(f"{titles_of(silent)} did not respond within 10 minutes and may be asleep.")
    return " ".join(sentences)


def part_of(number: int, total: int) -> str:
    """11 of 12 Macs, both Macs, or all 12 Macs."""
    if number < total:
        return f"{number} of {total} Macs"
    return "both Macs" if total == 2 else f"all {total} Macs"


def partly_undone(undone: int, kept: Sequence[Mac]) -> str:
    """Deriba restored the previous settings of 11 Macs, but could not restore those of Lena's Mac. Click Undo to
    try again."""
    text = f"Deriba could not restore the previous settings of {titles_of(kept)}."
    if undone:
        text = (
            f"Deriba restored the previous settings of {count_of(undone)}, but could not restore those of "
            f"{titles_of(kept)}."
        )
    return f"{text} Click Undo to try again."


def repaired_line(mac: Mac, repair: str, seconds: int) -> str:
    """Deriba restarted Wi-Fi on Tom's Mac. The connection returned after 14 seconds."""
    text = f"Deriba {done_of(repair)} on {title_of(mac)}."
    # Only the user can complete the sign-in, so Deriba does not know when the connection returned.
    if repair in OWN_REPAIRS and repair != "open_sign_in_page":
        text += f" The connection returned after {seconds} second{'' if seconds == 1 else 's'}."
    return text


def done_of(repair: str) -> str:
    if repair in REPAIRS:
        return REPAIRS[repair].done
    return OWN_REPAIRS[repair][1] if repair in OWN_REPAIRS else "repaired the connection"


def order_of(repair: str) -> str:
    """Change the DNS server. Without a capital letter, for the middle of a sentence."""
    if repair in REPAIRS:
        return REPAIRS[repair].order
    return OWN_REPAIRS[repair][0] if repair in OWN_REPAIRS else "repair the connection"


def label_of(repair: str) -> str:
    """Change the DNS server: the name of a repair, as on its button."""
    return _capital(order_of(repair))


def without_macs(*, can_add: bool, has_hidden: bool) -> str:
    if has_hidden:
        return "Your Macs are hidden because your company does not have seats for them."
    return "Add your first Mac." if can_add else "Your company has not added any Macs yet."


def rule_sentence(kind: str, repair: str, where: str, until: str = "", is_mac: bool = False) -> str:
    """A rule in the settings, such as: Change the DNS server automatically in Berlin."""
    place = f" {'on' if is_mac else 'in'} {where}" if where else " on any Mac" if kind == "never" else " on all Macs"
    if kind == "pause":
        return f"Pause automatic repairs and notifications{place} until {until}"
    if kind == "wake":
        return f"Send a notification even at night if {where or 'a server'} stops responding"
    return f"{label_of(repair)} automatically{place}" if kind == "alone" else f"Never {order_of(repair)}{place}"
