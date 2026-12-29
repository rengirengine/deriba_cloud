"""Personal licenses. This server signs them, and the apps check them offline.

The format is defined in deriba_cli/go/internal/license. The tests of all three programs read the same example.
"""

import base64
import json

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from django.conf import settings
from django.core.mail import send_mail
from django.db import connection
from django.utils import timezone

from . import tenancy
from .models import License

PREFIX = "DRB1."


def key_of(license: License) -> str:
    """The key is always the same for the same license."""
    facts = {"id": str(license.id), "email": license.email, "issued": license.issued.isoformat(), "kind": "personal"}
    signed = PREFIX + _encode(json.dumps(facts, separators=(",", ":"), ensure_ascii=False).encode())
    private = Ed25519PrivateKey.from_private_bytes(base64.b64decode(settings.LICENSE_PRIVATE_KEY))
    return f"{signed}.{_encode(private.sign(signed.encode()))}"


def _encode(content: bytes) -> str:
    return base64.urlsafe_b64encode(content).rstrip(b"=").decode()


def is_open(payment: str) -> bool:
    """Whether the customer has paid but not received the license yet."""
    with tenancy.of_proof(payment):
        return not License.objects.filter(payment=payment).exclude(sent_at=None, refunded_at=None).exists()


def send(payment: str, email: str) -> None:
    """Sends the license by e-mail. After an error, the job repeats this and sends the same key."""
    today = timezone.now().date()
    with tenancy.of_proof(payment):
        license, _ = License.objects.get_or_create(
            payment=payment, defaults={"email": email.strip().lower(), "issued": today}
        )
    # The mail server can take 10 seconds, and then the other jobs need the connection.
    connection.close()
    send_mail(
        "Your license key for Deriba",
        f"Thank you for buying Deriba. This is your license key:\n\n{key_of(license)}\n\n"
        # Some mail programs do not make links of this kind clickable, so the e-mail also contains the key itself.
        "If you have not installed Deriba yet, download the app first:\n\n"
        f"{settings.PUBLIC_URL}/downloads/Deriba.dmg\n\n"
        "To activate the full version, open this link on the Mac on which you have installed Deriba:\n\n"
        f"deriba://license/{key_of(license)}\n\n"
        'If the link does not open the app, open the settings of Deriba, select General, and paste the key under "Full '
        'Version". If you have installed the command line of Deriba, you can also enter deriba license add in Terminal, '
        "followed by the key.\n\n"
        "Keep this e-mail, because you will have to enter the key again on a new Mac. Paddle, which processed your "
        "payment, sends the receipt in a separate e-mail.\n\n"
        f"You can contact our support on this page: {settings.PUBLIC_URL}/support/\n",
        None,
        [license.email],
    )
    with tenancy.of_proof(payment):
        License.objects.filter(id=license.id).update(sent_at=timezone.now())


def refund(payment: str) -> None:
    """Marks the license as refunded. The refund can arrive before the payment."""
    now = timezone.now()
    with tenancy.of_proof(payment):
        License.objects.update_or_create(
            payment=payment, defaults={"refunded_at": now}, create_defaults={"refunded_at": now, "issued": now.date()}
        )
