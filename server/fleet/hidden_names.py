"""Replaces the names of people, Macs and offices in questions to a language model, and restores them in the
answers."""

import re
from collections import defaultdict

from . import box
from .models import Company, Mac, Place

# Shorter names are replaced only if they begin with a capital letter, because "Al" also occurs in "al
# dente".
SHORTEST_NAME = 3
REMOVED = "[a removed Mac]"
HOME, UNNAMED = "home", "an office without a name"
ADDRESS = re.compile(
    r"[\w.+-]+@[\w-]+\.[\w.-]+|\b\d{1,3}(?:\.\d{1,3}){3}\b|\b(?:[0-9a-f]{0,4}:){3,7}[0-9a-f]{0,4}\b", re.I
)
PLACEHOLDER = re.compile(r"\[(Mac|office) (\d+)\]")


def _names_of(mac: Mac) -> set[str]:
    """The name of the Mac, and the full name of its user with all parts, including those of Anna-Lena."""
    return {mac.name, mac.person, *mac.person.split(), *re.split(r"[\s-]+", mac.person)} - {""}


class HiddenNames:
    def __init__(self, company: Company) -> None:
        self.macs = list(Mac.objects.filter(company=company, removed_at=None).select_related("place").order_by("id"))
        self.offices = list(Place.objects.filter(company=company).exclude(name="").order_by("id"))
        self._number_of_mac = {mac.id: number for number, mac in enumerate(self.macs, 1)}
        self._number_of_office = {place.id: number for number, place in enumerate(self.offices, 1)}
        self.unnamed_offices = box.unnamed_offices(self.macs)
        covers: dict[str, list[str]] = defaultdict(list)
        for mac in self.macs:
            for name in _names_of(mac):
                covers[name].append(self.mac(mac))
        for place in self.offices:
            covers[place.name].append(self.office(place.id))
        for mac in Mac.objects.filter(company=company).exclude(removed_at=None):
            for name in _names_of(mac):
                if name not in covers:
                    covers[name].append(REMOVED)
        # Several people can have the same first name, and long names can contain short ones.
        labels: dict[str, list[str]] = defaultdict(list)
        for name, found in covers.items():
            labels[name.casefold()] += [label for label in found if label not in labels[name.casefold()]]
        self._covers = {name: " or ".join(found[:5]) for name, found in labels.items()}
        names = sorted((name for name in covers if len(name) > 1), key=len, reverse=True)
        # In "Webers Mac", the letter after the name stays in the text.
        patterns = [
            f"(?i:{re.escape(name)}(?=s?(?!\\w)))" if len(name) >= SHORTEST_NAME else f"{re.escape(name)}(?!\\w)"
            for name in names
        ]
        self._pattern = re.compile(rf"(?<!\w)(?:{'|'.join(patterns)})") if patterns else None

    def mac(self, mac: Mac) -> str:
        return f"[Mac {self._number_of_mac[mac.id]}]" if mac.id in self._number_of_mac else REMOVED

    def office(self, place_id: int | None) -> str:
        if place_id in self._number_of_office:
            return f"[office {self._number_of_office[place_id]}]"
        return UNNAMED if place_id in self.unnamed_offices else HOME

    def cover(self, text: str) -> str:
        if self._pattern:
            # A case-insensitive search can find variants of a letter that the table does not contain.
            text = self._pattern.sub(lambda found: self._covers.get(found[0].casefold(), "[a name]"), text)
        return ADDRESS.sub("[address]", text)

    def find(self, placeholder: str) -> Mac | Place | None:
        """The Mac or the office that belongs to a placeholder in an answer."""
        found = PLACEHOLDER.fullmatch(placeholder.strip())
        if not found:
            return None
        known = self.macs if found[1] == "Mac" else self.offices
        number = int(found[2])
        return known[number - 1] if 1 <= number <= len(known) else None

    def restore(self, text: str) -> str:
        def name(found: re.Match[str]) -> str:
            known = self.find(found[0])
            if known is None:
                return "a Mac" if found[1] == "Mac" else "an office"
            return known.name if isinstance(known, Place) else known.person or known.name

        return PLACEHOLDER.sub(name, text)
