"""Creates the key pair for the licenses. The private key is written to a file and never displayed.

uv run python manage.py license_keys ~/deriba_license_key
"""

import base64
import os
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from django.core.management.base import BaseCommand, CommandError, CommandParser


class Command(BaseCommand):
    help = "Writes a new private key for the licenses into a file, and shows the public key"

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("file", type=Path)

    def handle(self, *_: Any, file: Path, **__: Any) -> None:
        private = Ed25519PrivateKey.generate()
        try:
            descriptor = os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            raise CommandError(f"{file} already exists. A new key would invalidate all existing licenses.") from None
        with os.fdopen(descriptor, "wb") as output:
            output.write(base64.b64encode(private.private_bytes_raw()))
        self.stdout.write(f"{file} contains DERIBA_LICENSE_PRIVATE_KEY. Keep a copy in your password manager.")
        self.stdout.write(
            f"DERIBA_LICENSE_PUBLIC_KEY={base64.b64encode(private.public_key().public_bytes_raw()).decode()}"
        )
