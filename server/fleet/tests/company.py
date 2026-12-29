"""A company with simulated Macs that send the same requests as real ones."""

import json
import time
from datetime import timedelta
from typing import Any

from allauth.account.models import EmailAddress
from django.test import Client
from django.utils import timezone

from fleet import llm, tenancy
from fleet.models import Company, JoinCode, Mac, Membership, User
from fleet.secret_text import encrypt

BERLIN, HOME = "203.0.113.7", "198.51.100.20"


class InventedMac:
    def __init__(self, company: "InventedCompany", number: int, **computer: Any) -> None:
        self.company, self.number, self.address = company, number, BERLIN
        self.client = Client()
        self.computer = {"name": f"Mac {number}", "person": f"Person{number} Smith"} | computer
        # The Mac sends its old token when it joins again.
        body = {"code": company.code, "machine": f"{number:032x}", "computer": self.computer}
        body["token"] = company.tokens.get(number, "")
        self.token = company.tokens[number] = self._post("/mac/join", body).json()["token"]

    def _post(self, path: str, body: dict[str, Any], **headers: str) -> Any:
        return self.client.post(
            path, json.dumps(body), content_type="application/json", REMOTE_ADDR=self.address, **headers
        )

    def contact(self, problem: tuple[str, str] | None = None, **report: Any) -> dict[str, Any]:
        body = {"computer": self.computer, **report}
        if problem:
            body["problem"] = {"cause": problem[0], "repair": problem[1]}
        response = self._post("/mac/contact", body, HTTP_AUTHORIZATION=f"Bearer {self.token}")
        assert response.status_code == 200, response.content
        return response.json()

    def row(self) -> Mac:
        return Mac.objects.get(machine=f"{self.number:032x}")

    def row_id(self) -> int:
        with self.company.inside():
            return self.row().id


class InventedPerson:
    def __init__(self, email: str, name: str) -> None:
        self.client = Client()
        self.user = User.objects.create_user(email, name=name)
        EmailAddress.objects.create(user=self.user, email=email, verified=True, primary=True)
        self.client.force_login(self.user, "allauth.account.auth_backends.AuthenticationBackend")

    def sign_in_again(self) -> None:
        session = self.client.session
        session["account_authentication_methods"] = [{"method": "code", "at": time.time(), "reauthenticated": True}]
        session["account_authentication_methods_user"] = str(self.user.pk)
        session.save()

    def post(self, path: str, body: dict[str, Any] | None = None) -> Any:
        return self.client.post(path, json.dumps(body or {}), content_type="application/json")

    def get(self, path: str) -> Any:
        response = self.client.get(path)
        assert response.status_code == 200, response.content
        return response.json()

    def ask(self, text: str, **values: Any) -> dict[str, Any]:
        response = self.post("/api/ask", {"text": text, **values})
        assert response.status_code == 200, response.content
        return response.json()


class InventedCompany(InventedPerson):
    """The company and the user who created it."""

    def __init__(self, name: str = "Example", email: str = "lena@example.com") -> None:
        super().__init__(email, "Lena Admin")
        self.tokens: dict[int, str] = {}
        self.id = self.post(f"/api/companies?name={name}&time_zone=Europe/Berlin").json()["id"]
        with self.inside():
            self.code = JoinCode.objects.get().code

    def inside(self) -> Any:
        return tenancy.of_companies([self.id])

    def add_person(self, role: str, name: str) -> InventedPerson:
        person = InventedPerson(f"{name.lower()}@example.com", name)
        with self.inside():
            Membership.objects.create(company_id=self.id, user=person.user, role=role)
        return person

    def add_key(self, key: str = "sk-ant-invented") -> None:
        with self.inside():
            Company.objects.update(llm_key=encrypt(key), llm_service=llm.service_of(key))

    def add_macs(self, number: int, **computer: Any) -> list[InventedMac]:
        macs = [InventedMac(self, index, **computer) for index in range(1, number + 1)]
        for mac in macs:
            mac.contact()
        return macs

    def name_berlin(self) -> None:
        card = next(card for card in self.get("/api/now")["cards"] if card["kind"] == "name_place")
        assert self.post(f"/api/cards/{card['id']}/answer", {"reply": "yes", "text": "Berlin"}).status_code == 200

    def turn_clock_back(self, **duration: int) -> None:
        """Moves the last contact of all Macs into the past."""
        with self.inside():
            Mac.objects.update(last_contact_at=timezone.now() - timedelta(**duration))
