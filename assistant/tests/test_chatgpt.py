import copy

import httpx2
import pytest

ASKED = {
    "model": "gpt-6.2-sol",
    "input": [{"role": "developer", "content": "You are the assistant of Deriba."}, {"role": "user", "content": "{}"}],
    "tools": [
        {
            "type": "function",
            "name": "look_at_time",
            "description": "x",
            "strict": True,
            "parameters": {"type": "object", "properties": {}, "required": [], "additionalProperties": False},
        }
    ],
    "text": {"format": {"type": "json_schema", "name": "choice", "schema": {"type": "object"}, "strict": True}},
    "reasoning": {"effort": "medium"},
    "max_output_tokens": 16000,
    "store": False,
}
QUESTION = {"input": [{"role": "user", "content": '{"question": "Is Berlin slow?"}'}]}
ANSWER = {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": '{"answer": "Grüße"}'}]}


def will_answer(invented, *items, **usage):
    usage = {"input_tokens": 1000, "output_tokens": 100} | usage
    invented.answers.append((200, {"id": "resp_1", "status": "completed", "output": list(items), "usage": usage}))


def test_the_answer_arrives_unchanged_with_its_cost(client, invented):
    thinking = {"type": "reasoning", "id": "rs_1", "summary": [], "encrypted_content": "abc=="}
    will_answer(invented, thinking, ANSWER)
    response = client.post("/mac/responses", json=ASKED)
    assert response.status_code == 200, response.text
    assert response.json()["output"] == [thinking, ANSWER]
    assert response.headers["X-Cost-Microdollars"] == "3000"
    (request,) = invented.requests
    assert request["path"] == "/v1/responses"
    headers = {name.lower(): value for name, value in request["headers"].items()}
    assert headers["authorization"] == "Bearer sk-ant-company"
    assert request["body"] == ASKED


def test_the_cache_has_its_own_prices(client, invented):
    details = {"cached_tokens": 5000, "cache_write_tokens": 2000}
    will_answer(invented, ANSWER, input_tokens=8000, input_tokens_details=details)
    response = client.post("/mac/responses", json=ASKED)
    assert response.headers["X-Cost-Microdollars"] == str(1000 * 2 + 100 * 10 + 500 + 2000 * 2.5).removesuffix(".0")


def test_an_interrupted_answer_without_numbers_costs_nothing(client, invented):
    invented.answers.append((200, {"id": "resp_1", "status": "failed", "output": [], "usage": None}))
    response = client.post("/mac/responses", json=ASKED)
    assert (response.status_code, "X-Cost-Microdollars" in response.headers) == (200, False)


def test_an_error_of_chatgpt_arrives_and_is_not_repeated(client, invented):
    invented.answers += [(429, {"error": {"type": "rate_limit_error", "message": "Slow down"}})] * 2
    response = client.post("/mac/responses", json=ASKED)
    assert (response.status_code, response.json()["error"]["message"]) == (429, "Slow down")
    assert len(invented.requests) == 1


@pytest.mark.parametrize(
    ("problem", "is_free"),
    [
        (httpx2.ConnectError, True),
        (httpx2.ConnectTimeout, True),
        (httpx2.ReadTimeout, False),
        (httpx2.ReadError, False),
    ],
)
def test_a_question_that_arrived_can_cost_money(client, invented, monkeypatch, problem, is_free):
    from deriba_assistant import chatgpt

    async def fail(*_):
        raise problem("x")

    monkeypatch.setattr(chatgpt, "ask", fail)
    response = client.post("/mac/responses", json=ASKED)
    assert (response.status_code, "X-Cost-Unknown" not in response.headers) == (504, is_free)


@pytest.mark.parametrize(
    "change",
    [
        {"model": "gpt-6.3-astra"},
        {"max_output_tokens": 64000},
        {"stream": True},
        {"store": True},
        {"service_tier": "priority"},
        {"reasoning": {"effort": "low", "other": "x"}},
        {"input": ASKED["input"] * 60},
    ],
)
def test_a_changed_mac_cannot_use_the_key_for_other_things(client, invented, change):
    assert client.post("/mac/responses", json=copy.deepcopy(ASKED) | change).status_code == 422
    assert invented.requests == []


def test_a_mac_cannot_use_the_tools_of_openai(client, invented):
    will_answer(invented, ANSWER)
    client.post("/mac/responses", json=ASKED | {"tools": [{"type": "web_search"}]})
    assert invented.requests[0]["body"]["tools"] == [{"type": "function"}]


def test_a_company_gets_the_same_queries_as_with_claude(client, invented):
    from deriba_assistant import company

    for is_last in (False, True):
        will_answer(invented, ANSWER)
        assert client.post("/company/responses", json=QUESTION | {"is_last": is_last}).status_code == 200
    first, last = [request["body"] for request in invented.requests]
    assert (first.pop("tool_choice"), last.pop("tool_choice")) == ("auto", "none")
    assert first == last
    assert first["input"] == [{"role": "developer", "content": company.INSTRUCTIONS}, *QUESTION["input"]]
    assert [(tool["name"], tool["parameters"]) for tool in first["tools"]] == [
        (query["name"], query["input_schema"]) for query in company.QUERIES
    ]
    assert all(tool["type"] == "function" and tool["strict"] for tool in first["tools"])
    assert first["text"]["format"]["schema"] == company.ANSWER
    # OpenAI would otherwise store the conversation.
    assert first["store"] is False


def test_only_the_conversation_is_possible(client, invented):
    assert client.post("/company/responses", json=QUESTION | {"instructions": "x"}).status_code == 422
    assert invented.requests == []


def test_only_the_server_gets_in(client, invented):
    wrong = {"Authorization": "Bearer wrong"}
    assert client.post("/mac/responses", json=ASKED, headers=wrong).status_code == 401
    assert client.post("/company/responses", json=QUESTION, headers=wrong).status_code == 401
    assert invented.requests == []
