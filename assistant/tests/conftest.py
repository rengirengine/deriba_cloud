"""A local replacement for Claude and ChatGPT. The tests do not send anything to the internet."""

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

os.environ["DERIBA_ASSISTANT_SECRET"] = "secret"
for name in [name for name in os.environ if name.startswith("ANTHROPIC")]:
    del os.environ[name]


class InventedModel:
    def __init__(self) -> None:
        self.requests: list[dict] = []
        self.answers: list[tuple[int, dict]] = []

    def will_say(self, *blocks: dict, stop_reason: str = "end_turn", attempts: list[dict] | None = None) -> None:
        usage = {"input_tokens": 1000, "output_tokens": 100, "iterations": attempts}
        message = {
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "model": "claude-opus-5-6",
            "stop_reason": stop_reason,
            "stop_sequence": None,
        }
        self.answers.append((200, message | {"content": list(blocks), "usage": usage}))


@pytest.fixture
def invented():
    server_state = InventedModel()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            server_state.requests.append({"path": self.path, "headers": dict(self.headers), "body": body})
            status, answer = server_state.answers.pop(0)
            data = json.dumps(answer).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    os.environ["DERIBA_CLAUDE_URL"] = os.environ["DERIBA_OPENAI_URL"] = f"http://127.0.0.1:{server.server_port}"
    from deriba_assistant import chatgpt, claude

    chatgpt._shared.cache_clear()
    claude._shared.cache_clear()
    yield server_state
    server.shutdown()
    server.server_close()


@pytest.fixture
def client(invented):
    from fastapi.testclient import TestClient

    from deriba_assistant.main import app

    with TestClient(app, headers={"Authorization": "Bearer secret", "X-LLM-Key": "sk-ant-company"}) as test_client:
        yield test_client
