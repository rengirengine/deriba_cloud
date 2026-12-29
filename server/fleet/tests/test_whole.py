"""An end-to-end test: the real client program with a simulated Mac reports a problem over HTTP, an
administrator answers the card, and the Mac runs the repair."""

import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from .company import InventedCompany

PROGRAM = Path(__file__).resolve().parents[4] / "deriba_cli" / "go"

pytestmark = [
    pytest.mark.django_db(transaction=True),
    pytest.mark.skipif(not PROGRAM.exists() or not shutil.which("go"), reason="needs deriba_cli and Go"),
]


def _wait_for(look, seconds=30):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        found = look()
        if found:
            return found
        time.sleep(0.1)
    raise AssertionError("this did not happen in time")


def test_a_real_program_repairs_and_takes_back(live_server, tmp_path):
    company = InventedCompany()

    def card(state):
        cards = company.get("/api/now")["cards"]
        return next((card for card in cards if card["kind"] == "problem" and card["state"] == state), None)

    end = tmp_path / "end"
    environment = os.environ | {
        "DERIBA_TEST_LINK": f"{live_server.url}/join/{company.code}",
        "DERIBA_TEST_END": str(end),
    }
    command = ["go", "test", "./cmd/deriba", "-run", "TestAgainstTheRealServer", "-v", "-count=1", "-timeout=100s"]
    with subprocess.Popen(
        command, cwd=PROGRAM, env=environment, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
    ) as mac:
        try:
            # The first start includes the compilation of the program.
            opened = _wait_for(lambda: card("open"), seconds=90)
            assert opened["headline"].endswith("cannot reach websites.")
            assert company.post(f"/api/cards/{opened['id']}/answer", {"reply": "yes"}).status_code == 200
            done = _wait_for(lambda: card("done"))
            assert done["undo"] == "Undo"
            assert company.post(f"/api/cards/{opened['id']}/answer", {"reply": "undo"}).status_code == 200
            _wait_for(lambda: card("undone"))
        finally:
            end.touch()
        output, _ = mac.communicate(timeout=60)
    assert mac.returncode == 0, output
    assert "your company" in output
