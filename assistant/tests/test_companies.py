QUESTION = {"messages": [{"role": "user", "content": '{"question": "Is Berlin slow?"}'}]}


def test_a_question_gets_the_queries_and_the_form_of_the_answer(client, invented):
    invented.will_say({"type": "text", "text": '{"answer": "No.", "order": "", "card": 0}'})
    response = client.post("/company/messages", json=QUESTION)
    assert response.status_code == 200, response.text
    assert int(response.headers["X-Cost-Microdollars"]) > 0
    (request,) = invented.requests
    body = request["body"]
    assert [tool["name"] for tool in body["tools"]] == [
        "count_macs",
        "list_macs",
        "count_problems",
        "count_repairs",
        "measure",
    ]
    assert all(tool["strict"] for tool in body["tools"])
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert body["messages"] == QUESTION["messages"]
    # The model rejects these parameters.
    assert not {"temperature", "top_p", "thinking"} & set(body)


def test_the_last_request_gets_an_answer_and_no_query(client, invented):
    """The model rejects a changed list of tools in the same conversation. "none" does not change the list."""
    for is_last in (False, True):
        invented.will_say({"type": "text", "text": '{"answer": "No.", "order": "", "card": 0}'})
        assert client.post("/company/messages", json=QUESTION | {"is_last": is_last}).status_code == 200
    first, last = [request["body"] for request in invented.requests]
    assert (first.pop("tool_choice"), last.pop("tool_choice")) == ({"type": "auto"}, {"type": "none"})
    assert first == last


def test_only_messages_are_possible(client, invented):
    assert client.post("/company/messages", json=QUESTION | {"system": "x"}).status_code == 422
    assert invented.requests == []
