"""Sends a question through the server and the real assistant service to a simulated Claude and a
simulated ChatGPT."""

import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest

from fleet import llm
from fleet.models import Cost

from .company import InventedCompany

ASSISTANT = Path(__file__).resolve().parents[3] / "assistant"

pytestmark = [
    pytest.mark.django_db(transaction=True),
    pytest.mark.skipif(not ASSISTANT.exists() or not shutil.which("uv"), reason="needs assistant/ and uv"),
]


ASKED = {"by": "state", "office": ""}
TEXT = json.dumps({"answer": "All 3 Macs work.", "order": "", "card": 0})


def answer_of_claude(body):
    is_first = len(body["messages"]) == 1
    query = {"type": "tool_use", "id": "t1", "name": "count_macs", "input": ASKED}
    return {
        "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-6", "stop_sequence": None,
        "content": [query] if is_first else [{"type": "text", "text": TEXT}],
        "stop_reason": "tool_use" if is_first else "end_turn",
    }  # fmt: skip


def answer_of_chatgpt(body):
    # The first item contains the instructions.
    is_first = len(body["input"]) == 2
    query = {"type": "function_call", "call_id": "t1", "name": "count_macs", "arguments": json.dumps(ASKED)}
    message = {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": TEXT}]}
    return {"id": "resp_1", "status": "completed", "output": [query if is_first else message]}


@pytest.fixture
def asked():
    """A simulated model that first requests a query and then answers."""
    requests = []

    class Model(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append({"key": self.headers["Authorization"], "body": body})
            message = answer_of_chatgpt(body) if self.path == "/v1/responses" else answer_of_claude(body)
            message["usage"] = {"input_tokens": 1000, "output_tokens": 100}
            data = json.dumps(message).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Model) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        # The fixture "assistant" takes this address out again.
        requests.append(f"http://127.0.0.1:{server.server_port}")
        yield requests
        server.shutdown()


@pytest.fixture
def assistant(asked, settings):
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    hidden = ("ANTHROPIC", "VIRTUAL_ENV", "DERIBA")
    environment = {name: value for name, value in os.environ.items() if not name.startswith(hidden)}
    environment |= {
        "DERIBA_ASSISTANT_SECRET": "between",
        "DERIBA_CLAUDE_URL": asked[0],
        "DERIBA_OPENAI_URL": asked.pop(),
    }
    command = ["uv", "run", "uvicorn", "deriba_assistant.main:app", "--port", str(port), "--log-level", "warning"]
    settings.ASSISTANT_URL, settings.ASSISTANT_SECRET = f"http://127.0.0.1:{port}", "between"
    with subprocess.Popen(command, cwd=ASSISTANT, env=environment) as service:
        try:
            for _ in range(200):
                try:
                    httpx.get(f"{settings.ASSISTANT_URL}/health")
                    break
                except httpx.HTTPError:
                    time.sleep(0.1)
            yield
        finally:
            service.terminate()


@pytest.mark.parametrize(("key", "microdollars"), [("sk-ant-invented", 12_000), ("sk-proj-invented", 6_000)])
def test_a_question_goes_through_both_services(asked, assistant, no_jobs, key, microdollars):
    company = InventedCompany()
    company.add_key(key)
    company.add_macs(3)
    assert company.ask("How are we?")["text"] == "All 3 Macs work."
    first, second = asked
    assert first["key"] == f"Bearer {key}"
    if key.startswith("sk-ant-"):
        result = second["body"]["messages"][-1]["content"][0]["content"]
    else:
        result = second["body"]["input"][-1]["output"]
    assert json.loads(result) == {"works": 3}
    with company.inside():
        # Two requests, each with 1,000 input tokens and 100 output tokens.
        assert Cost.objects.get().microdollars == microdollars


def test_the_server_waits_longer_than_the_assistant():
    """The server would lose a later answer, but the company would pay for it."""
    for name in ("claude", "chatgpt"):
        text = (ASSISTANT / f"deriba_assistant/{name}.py").read_text()
        assert int(re.search(r"^SECONDS_OF_AN_ANSWER = (\d+)$", text, re.M)[1]) + 30 < llm.SECONDS_OF_THE_SERVICE
