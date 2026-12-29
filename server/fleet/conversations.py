"""The conversations with Claude and ChatGPT in the formats of their APIs.

The service in assistant/ adds the instructions, the queries and the format of the answer. Neither
Anthropic nor OpenAI stores the conversation for the next request, so each request contains all of it.
"""

import json
from dataclasses import dataclass, field
from typing import Any

from .models import LLMService


@dataclass(frozen=True)
class Query:
    """A query that the model requests."""

    id: str
    name: str
    values: dict[str, Any]


@dataclass(frozen=True)
class Reply:
    """Contains queries or an answer. Without both, the model did not finish its answer."""

    queries: list[Query] = field(default_factory=list)
    # The JSON document with the answer.
    answer: str = ""
    # The answer has the wrong format, but a second attempt can succeed.
    can_succeed_later: bool = False


class ClaudeConversation:
    path = "/company/messages"

    def __init__(self, facts: str) -> None:
        self.messages: list[dict[str, Any]] = [{"role": "user", "content": facts}]

    def body(self) -> dict[str, Any]:
        return {"messages": self.messages}

    def read(self, response: dict[str, Any]) -> Reply:
        content, reason = response["content"], response["stop_reason"]
        if reason == "tool_use":
            # The API requires the thinking blocks without changes.
            self.messages.append({"role": "assistant", "content": content})
            blocks = [block for block in content if block.get("type") == "tool_use"]
            return Reply(queries=[Query(block["id"], block["name"], block["input"]) for block in blocks])
        if reason == "end_turn":
            # Only the last text block counts, because an interrupted answer can precede it.
            return Reply(answer=[block["text"] for block in content if block["type"] == "text"][-1])
        return Reply(can_succeed_later=reason == "schema_enforcement_failed")

    def add_results(self, results: list[tuple[Query, str, bool]]) -> None:
        blocks = []
        for query, text, is_error in results:
            block = {"type": "tool_result", "tool_use_id": query.id, "content": text}
            blocks.append(block | {"is_error": True} if is_error else block)
        self.messages.append({"role": "user", "content": blocks})


class ChatGPTConversation:
    path = "/company/responses"

    def __init__(self, facts: str) -> None:
        self.items: list[dict[str, Any]] = [{"role": "user", "content": facts}]

    def body(self) -> dict[str, Any]:
        return {"input": self.items}

    def read(self, response: dict[str, Any]) -> Reply:
        if response["status"] != "completed":
            return Reply()
        output = response["output"]
        if calls := [item for item in output if item["type"] == "function_call"]:
            # The API requires all items without changes, including the encrypted thinking.
            self.items += output
            return Reply(
                queries=[Query(call["call_id"], call["name"], json.loads(call["arguments"])) for call in calls]
            )
        parts = [part for item in output if item["type"] == "message" for part in item["content"]]
        # A refusal is a part of its own type.
        if not parts or any(part["type"] != "output_text" for part in parts):
            return Reply()
        return Reply(answer=parts[-1]["text"])

    def add_results(self, results: list[tuple[Query, str, bool]]) -> None:
        self.items += [
            {"type": "function_call_output", "call_id": query.id, "output": f"Error: {text}" if is_error else text}
            for query, text, is_error in results
        ]


Conversation = ClaudeConversation | ChatGPTConversation


def begin(service: LLMService, facts: str) -> Conversation:
    return ChatGPTConversation(facts) if service == LLMService.CHATGPT else ClaudeConversation(facts)
