"""The service that sends requests to Claude and ChatGPT. Only the server can reach it.

The server adds the API key of the company to each request. This service does not store or log keys, questions
or answers.
"""

import hmac
import os
from typing import Annotated, Any, Literal

import anthropic
import httpx2
from fastapi import Depends, FastAPI, Header, HTTPException, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from . import chatgpt, claude, company

SECRET = os.environ.get("DERIBA_ASSISTANT_SECRET", "local" if os.environ.get("DERIBA_LOCAL") else "")
if not SECRET:
    raise SystemExit("Set DERIBA_ASSISTANT_SECRET to the same value as on the server.")

app = FastAPI(title="Deriba assistant", docs_url=None, redoc_url=None, openapi_url=None)


async def key_of_company(authorization: Annotated[str, Header()], x_llm_key: Annotated[str, Header()]) -> str:
    if not hmac.compare_digest(authorization.encode(), f"Bearer {SECRET}".encode()):
        raise HTTPException(401)
    return x_llm_key


Key = Annotated[str, Depends(key_of_company)]


@app.exception_handler(anthropic.APIStatusError)
async def refused(_: object, error: anthropic.APIStatusError) -> JSONResponse:
    """Returns the error of Claude unchanged, because the library on the Mac can read it."""
    return JSONResponse(error.body or {"type": "error"}, status_code=error.status_code)


@app.exception_handler(anthropic.APIConnectionError)
async def unreachable(_: object, error: anthropic.APIConnectionError) -> JSONResponse:
    return no_answer("Claude is not reachable at the moment. Try again in a minute.", is_free=True)


@app.exception_handler(anthropic.APITimeoutError)
async def too_slow(_: object, error: anthropic.APITimeoutError) -> JSONResponse:
    """Counts the cost of the answer, because Claude may have written it although it arrived too late."""
    message = f"Claude did not answer within {claude.SECONDS_OF_AN_ANSWER} seconds. Ask the question again."
    return no_answer(message, is_free=False)


@app.exception_handler(httpx2.ConnectError)
@app.exception_handler(httpx2.ConnectTimeout)
async def chatgpt_unreachable(_: object, error: httpx2.TransportError) -> JSONResponse:
    return no_answer("ChatGPT is not reachable at the moment. Try again in a minute.", is_free=True)


@app.exception_handler(httpx2.TransportError)
async def chatgpt_interrupted(_: object, error: httpx2.TransportError) -> JSONResponse:
    """Counts the cost of the answer, because ChatGPT may have received the question."""
    return no_answer("ChatGPT did not send a complete answer. Ask the question again.", is_free=False)


def no_answer(message: str, is_free: bool) -> JSONResponse:
    body = {"type": "error", "error": {"type": "api_error", "message": message}}
    return JSONResponse(body, status_code=504, headers={} if is_free else {"X-Cost-Unknown": "1"})


@app.get("/health")
async def health() -> dict[str, bool]:
    return {"ok": True}


class MacRequest(BaseModel):
    """The requests to Claude that a Mac may send (deriba_cli/go/internal/assistant/claude.go).

    The limits prevent a modified program from using the key of the company for anything except short answers.
    """

    model_config = ConfigDict(extra="forbid")

    model: Literal["claude-opus-5-6"]
    max_tokens: Annotated[int, Field(ge=1, le=8000)]
    system: Annotated[list[dict[str, Any]], Field(max_length=2)]
    messages: Annotated[list[dict[str, Any]], Field(min_length=1, max_length=12)]
    tools: Annotated[list[dict[str, Any]], Field(max_length=12)] = []
    output_config: dict[str, Any]
    fallbacks: Literal["default"] = "default"


@app.post("/mac/messages")
async def answer_mac(body: MacRequest, key: Key) -> Response:
    raw = await claude.client(key).beta.messages.with_raw_response.create(
        **body.model_dump(exclude={"tools"}),
        tools=[{**tool, "type": "custom"} for tool in body.tools],
        betas=[claude.BETA_OF_FALLBACKS],
    )
    return await unchanged(raw)


async def unchanged(raw: Any) -> Response:
    """Returns the unchanged text, because the Mac must send the thinking of the model back."""
    message = await raw.parse()
    headers = {"X-Cost-Microdollars": str(claude.cost_of(message.usage))}
    return Response(await raw.text(), media_type="application/json", headers=headers)


class MacRequestToChatGPT(BaseModel):
    """The requests to ChatGPT that a Mac may send (deriba_cli/go/internal/assistant/chatgpt.go). The limits
    have the same purpose as those of MacRequest."""

    model_config = ConfigDict(extra="forbid")

    model: Literal["gpt-6.2-sol"]
    max_output_tokens: Annotated[int, Field(ge=1, le=chatgpt.MOST_TOKENS_OF_AN_ANSWER)]
    # Each query and each result is a separate item.
    input: Annotated[list[dict[str, Any]], Field(min_length=1, max_length=100)]
    tools: Annotated[list[dict[str, Any]], Field(max_length=12)] = []
    tool_choice: Literal["auto", "none"] = "auto"
    text: dict[str, Any]
    reasoning: dict[Literal["effort"], str]
    # OpenAI must not store the conversation.
    store: Literal[False]


@app.post("/mac/responses")
async def answer_mac_with_chatgpt(body: MacRequestToChatGPT, key: Key) -> Response:
    question = body.model_dump(exclude_unset=True)
    if body.tools:
        # The other types, such as a web search, would cost extra.
        question["tools"] = [{**tool, "type": "function"} for tool in body.tools]
    return with_cost(await chatgpt.ask(key, question))


def with_cost(response: httpx2.Response) -> Response:
    """Returns the unchanged text, because the Mac must send the items of the model back."""
    usage = response.json().get("usage") if response.is_success else None
    headers = {"X-Cost-Microdollars": str(chatgpt.cost_of(usage))} if usage else {}
    return Response(response.content, response.status_code, headers, media_type="application/json")


class CompanyRequest(BaseModel):
    """Answers a question about several Macs. The server runs the queries and sends all messages again."""

    model_config = ConfigDict(extra="forbid")

    messages: Annotated[list[dict[str, Any]], Field(min_length=1, max_length=12)]
    # There is not enough time for another query, so the model must answer now.
    is_last: bool = False


@app.post("/company/messages")
async def answer_company(body: CompanyRequest, key: Key) -> Response:
    raw = await claude.client(key).beta.messages.with_raw_response.create(
        model=claude.MODEL,
        max_tokens=8000,
        system=[{"type": "text", "text": company.INSTRUCTIONS, "cache_control": {"type": "ephemeral"}}],
        messages=body.messages,
        tools=company.QUERIES,
        tool_choice={"type": "none" if body.is_last else "auto"},
        # The next request for the same question contains these messages again.
        cache_control={"type": "ephemeral"},
        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": company.ANSWER}},
        fallbacks="default",
        betas=[claude.BETA_OF_FALLBACKS],
    )
    return await unchanged(raw)


class CompanyRequestToChatGPT(BaseModel):
    """The same as CompanyRequest in the format of OpenAI."""

    model_config = ConfigDict(extra="forbid")

    # Each query and each result is a separate item.
    input: Annotated[list[dict[str, Any]], Field(min_length=1, max_length=100)]
    is_last: bool = False


@app.post("/company/responses")
async def answer_company_with_chatgpt(body: CompanyRequestToChatGPT, key: Key) -> Response:
    return with_cost(await chatgpt.ask(key, chatgpt.question_of_company(body.input, body.is_last)))
