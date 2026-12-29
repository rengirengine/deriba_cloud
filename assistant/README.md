# Assistant

This FastAPI service sends the questions of companies to Claude or ChatGPT. It uses the API key that the server adds to each request, and it does not store keys, questions or answers.

    uv run uvicorn deriba_assistant.main:app --port 8001

| Variable | Meaning |
|---|---|
| `DERIBA_ASSISTANT_SECRET` | the same value as on the server |
| `DERIBA_CLAUDE_URL` | replaces `https://api.anthropic.com` in tests |
| `DERIBA_OPENAI_URL` | replaces `https://api.openai.com` in tests |

Anthropic stores requests to `claude-opus-5-6` for 30 days. Read [which models can be used without this storage](https://platform.claude.com/docs/en/manage-claude/api-and-data-retention) before you select a model for such a company in `deriba_assistant/claude.py`.

OpenAI does not store the conversations, because each request contains `store: false`. Its [abuse monitoring logs](https://developers.openai.com/api/docs/guides/your-data) can contain requests for up to 30 days.
