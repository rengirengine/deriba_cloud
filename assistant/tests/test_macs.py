import copy

import pytest

ASKED = {
    "model": "claude-opus-5-6",
    "max_tokens": 8000,
    "system": [{"type": "text", "text": "You are the assistant of Deriba."}],
    "messages": [{"role": "user", "content": [{"type": "text", "text": "{}"}]}],
    "tools": [
        {
            "name": "look_at_time",
            "description": "x",
            "strict": True,
            "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
        }
    ],
    "output_config": {"effort": "low", "format": {"type": "json_schema", "schema": {"type": "object"}}},
    "fallbacks": "default",
}


def test_the_answer_arrives_unchanged_with_its_cost(client, invented):
    thinking = {"type": "thinking", "thinking": "", "signature": "abc=="}
    invented.will_say(thinking, {"type": "text", "text": '{"answer": "Grüße"}'})
    response = client.post("/mac/messages", json=ASKED)
    assert response.status_code == 200, response.text
    assert response.json()["content"][0] == thinking
    assert response.headers["X-Cost-Microdollars"] == "6000"
    (request,) = invented.requests
    headers = {name.lower(): value for name, value in request["headers"].items()}
    assert headers["authorization"] == "Bearer sk-ant-company"
    assert "server-side-fallback" in headers["anthropic-beta"]
    assert request["body"]["messages"] == ASKED["messages"]
    assert request["body"]["output_config"] == ASKED["output_config"]


def test_a_refused_attempt_costs_money_too(client, invented):
    """After a refusal, another model answers, and the main numbers cover only its answer."""
    cache = {"cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}
    refused = {"type": "message", "input_tokens": 9000, "output_tokens": 3000, **cache}
    answered = {
        "type": "fallback_message",
        "model": "claude-opus-4-8",
        "input_tokens": 1000,
        "output_tokens": 100,
        **cache,
    }
    invented.will_say({"type": "text", "text": "{}"}, attempts=[refused, answered])
    response = client.post("/mac/messages", json=ASKED)
    assert response.headers["X-Cost-Microdollars"] == str(9000 * 4 + 3000 * 20 + 6000)


def test_an_error_of_claude_reaches_the_mac(client, invented):
    body = {"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}}
    invented.answers.append((401, body))
    response = client.post("/mac/messages", json=ASKED)
    assert (response.status_code, response.json()["error"]["type"]) == (401, "authentication_error")


def test_a_failed_question_is_not_asked_again(client, invented):
    """The second answer would arrive too late for the server, but the company would pay for it."""
    overloaded = {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}
    invented.answers += [(529, overloaded)] * 2
    assert client.post("/mac/messages", json=ASKED).status_code == 529
    assert len(invented.requests) == 1


@pytest.mark.parametrize(
    "change",
    [
        {"model": "claude-fable-5-2"},
        {"max_tokens": 64000},
        {"stream": True},
        {"mcp_servers": []},
        {"messages": ASKED["messages"] * 20},
    ],
)
def test_a_changed_mac_cannot_use_the_key_for_other_things(client, invented, change):
    assert client.post("/mac/messages", json=copy.deepcopy(ASKED) | change).status_code == 422
    assert invented.requests == []


def test_only_the_server_gets_in(client, invented):
    assert client.post("/mac/messages", json=ASKED, headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert invented.requests == []
