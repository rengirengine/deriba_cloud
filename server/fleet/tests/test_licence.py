"""One payment creates one license, which the server sends by e-mail and the apps accept."""

import base64
import json
import re
import uuid
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from django.core import mail
from django.core.management import CommandError, call_command
from django.db import transaction
from django.utils import timezone

from fleet import jobs, licence, tenancy
from fleet.models import License

from .paddle import InventedPaddle, event_of, send
from .test_messages import run_jobs

pytestmark = pytest.mark.django_db(transaction=True)
# A copy of deriba_cli/go/internal/license/testdata/vector.json.
VECTOR = json.loads((Path(__file__).parent / "license_vector.json").read_text())


@pytest.fixture(autouse=True)
def paddle(no_jobs, settings, monkeypatch):
    settings.LICENSE_PRIVATE_KEY = VECTOR["private_seed_base64"]
    return InventedPaddle(settings, monkeypatch)


def payment(number="txn_1", price="pri_personal", **values):
    items = [{"price": {"id": price}, "quantity": 1}]
    return event_of("transaction.completed", id=number, customer_id="ctm_1", items=items, **values)


def refund(number="txn_1", kind="adjustment.updated", **values):
    data = {"action": "refund", "type": "full", "status": "approved", "transaction_id": number, "subscription_id": None}
    return event_of(kind, id="adj_1", **(data | values))


def tell(event):
    assert send(event) == 200
    run_jobs()


def key_in_mail():
    return re.search(r"^DRB1\.\S+$", mail.outbox[-1].body, re.MULTILINE)[0]


def read(key):
    """The verification that the command-line program performs."""
    signed, _, signature = key.rpartition(".")
    public = Ed25519PublicKey.from_public_bytes(base64.b64decode(VECTOR["public_key_base64"]))
    public.verify(base64.urlsafe_b64decode(signature + "=="), signed.encode())
    return json.loads(base64.urlsafe_b64decode(signed.removeprefix("DRB1.") + "=="))


def test_the_key_is_the_one_of_the_apps():
    facts = json.loads(VECTOR["payload"])
    license = License(id=uuid.UUID(facts["id"]), email=facts["email"], issued=date.fromisoformat(facts["issued"]))
    assert licence.key_of(license) == VECTOR["key"]


def test_the_buyer_gets_one_license(paddle):
    # Paddle repeats an event if it did not receive the response.
    tell(payment())
    tell(payment())
    (message,) = mail.outbox
    # The app from the website opens this link.
    assert f"\nderiba://license/{key_in_mail()}\n" in message.body
    assert (message.to, message.subject) == (["anna@example.com"], "Your license key for Deriba")
    facts = read(key_in_mail())
    assert (facts["email"], facts["kind"]) == ("anna@example.com", "personal")
    assert paddle.asked == [("GET", "/customers/ctm_1", None)]
    tell(payment("txn_2"))
    assert len(mail.outbox) == 2
    assert read(key_in_mail())["id"] != facts["id"]


def test_a_broken_mail_server_loses_no_license(monkeypatch):
    def fail(*_):
        raise ConnectionRefusedError

    sends = licence.send_mail
    monkeypatch.setattr(licence, "send_mail", fail)
    send(payment())
    with pytest.raises(ConnectionRefusedError):
        run_jobs()
    monkeypatch.setattr(licence, "send_mail", sends)
    tell(payment())
    tell(payment())
    assert len(mail.outbox) == 1
    with tenancy.of_proof("txn_1"):
        assert str(License.objects.get().id) == read(key_in_mail())["id"]


def test_a_payment_waits_two_weeks_for_a_new_key():
    """The API key of Paddle expires after 90 days."""
    pauses, error = [], Exception()
    while decision := jobs.TRIES_OF_A_PAYMENT.get_retry_decision(
        exception=error, job=SimpleNamespace(attempts=len(pauses))
    ):
        pauses.append(decision.retry_at - timezone.now())
    assert max(pauses) < timedelta(hours=8)
    assert timedelta(days=13) < sum(pauses, timedelta()) < timedelta(days=15)


def test_a_refund_stops_the_license(paddle):
    """The refund can arrive before the payment. Issued licenses are verified offline, so they remain valid."""
    tell(refund())
    tell(payment())
    assert (mail.outbox, paddle.asked) == ([], [])
    tell(payment("txn_2"))
    tell(refund("txn_2"))
    tell(payment("txn_2"))
    assert len(mail.outbox) == 1
    with tenancy.of_proof("txn_2"):
        assert License.objects.get().refunded_at


@pytest.mark.parametrize(
    "values",
    [{"status": "pending_approval"}, {"status": "rejected"}, {"type": "partial"}, {"action": "credit"},
     {"action": "chargeback_warning"}, {"subscription_id": "sub_1"}],
)  # fmt: skip
def test_only_a_whole_refund_counts(values):
    tell(refund(**values))
    tell(payment())
    assert len(mail.outbox) == 1


def test_only_the_price_for_persons_gives_a_license(caplog):
    tell(payment(price="pri_seat"))
    assert caplog.text == ""
    tell(payment(price="pri_unknown"))
    assert "unknown price in the payment txn_1" in caplog.text
    assert mail.outbox == []


def test_nobody_reads_the_list_of_the_buyers():
    tell(payment())
    tell(refund("txn_2"))
    with transaction.atomic():
        assert License.objects.count() == 0
    with tenancy.of_companies([1]):
        assert License.objects.count() == 0
    with tenancy.of_proof("anna@example.com"):
        assert License.objects.count() == 1


def test_the_owner_makes_a_license_by_hand(capsys, settings):
    def shown(*options):
        call_command("license", "Anna@example.com", *options)
        return capsys.readouterr().out.splitlines()

    # A mistyped value must not create a license.
    with pytest.raises(CommandError, match="did not find a license"):
        shown()
    new, first, key = shown("--new")
    assert new == "Created a new license without a payment."
    assert first == f"License of anna@example.com, issued on {read(key)['issued']}:"
    # Users who lost the e-mail receive the same license again.
    assert shown() == shown("--new") == [first, key]
    tell(payment())
    assert shown()[1::2] == [key, key_in_mail()]
    settings.LICENSE_PRIVATE_KEY = ""
    with pytest.raises(CommandError, match="DERIBA_LICENSE_PRIVATE_KEY"):
        call_command("license", "anna@example.com")


def test_the_command_shows_no_license_after_a_refund(capsys):
    tell(payment())
    tell(refund())
    with pytest.raises(CommandError, match="was refunded"):
        call_command("license", "anna@example.com")
    assert capsys.readouterr().out == ""


def test_nobody_sees_a_new_private_key(tmp_path, capsys, settings):
    file = tmp_path / "key"
    call_command("license_keys", str(file))
    printed = capsys.readouterr().out
    assert file.stat().st_mode & 0o777 == 0o600
    assert file.read_text() not in printed
    settings.LICENSE_PRIVATE_KEY = file.read_text()
    signed, _, signature = licence.key_of(License(email="a@example.com", issued=date(2027, 1, 1))).rpartition(".")
    public = re.search(r"DERIBA_LICENSE_PUBLIC_KEY=(\S+)", printed)[1]
    Ed25519PublicKey.from_public_bytes(base64.b64decode(public)).verify(
        base64.urlsafe_b64decode(signature + "=="), signed.encode()
    )
    # A second command must not replace the key that signs all licenses.
    with pytest.raises(CommandError, match="already exists"):
        call_command("license_keys", str(file))
