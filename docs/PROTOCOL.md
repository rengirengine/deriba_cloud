# Protocol between Macs and server

`server/fleet/contact.py` and `deriba_cli/go/internal/company` implement this protocol. Change them together.

Macs initiate all connections. They authenticate with `Authorization: Bearer TOKEN`, except when they join.

## Join

`POST /mac/join` returns a token. The server stores a digest of it.

| Field | Meaning |
|---|---|
| `code` | the code from the link `https://…/join/CODE` |
| `machine` | a hash of the hardware ID, which identifies the Mac after a new installation |
| `computer` | `name`, `person`, `model`, `os_version`, `deriba_version`, `is_server` (an estimate that administrators can correct), `is_portable`, `is_virtual` |
| `token` | the previous token of this Mac, if available |

- The hardware ID is not a proof of identity. Without the previous token, a known Mac can join again 10 minutes after its last contact or after `stop`, and administrators receive a message.
- The previous token remains valid until the first contact with the new one, because the response can be lost. This does not apply if the Mac joined without its previous token in the last 30 days. The server then keeps the token from before that instead.
- Macs that the company removed require a new link.
- The server returns 403 with an explanation in `detail` if the company does not have a seat for another Mac. The limit does not affect Macs that have already joined.

## Contact

`POST /mac/contact` runs every 60 seconds. During a problem, it runs every 10 seconds, and after ten minutes every 30 seconds.

| Request | Meaning |
|---|---|
| `computer` | as above |
| `problem` | the current problem: `cause`, and `repair` if an administrator can request one |
| `problems` | earlier problems, each with its own `key`; with `is_private`, the start is reduced to the day |
| `repairs` | completed repairs; `reason` explains why Deriba undid a repair |
| `minutes` | loss and round-trip time of each minute, if the server requested details |
| `results` | the results of commands |
| `sign` | `stop` before the recorder ends or the Mac leaves the company |

| Response | Meaning |
|---|---|
| `company` | the name of the company, which can change |
| `commands` | `id`, `kind` (`repair` or `undo`), `repair`, `record`; delivered once and valid for 10 minutes |
| `level`, `alone`, `never`, `paused_until_unix_seconds` | the rules for repairs; they can restrict the profile of the company but not extend it |
| `wants_details` | `true` in named offices and for servers; otherwise, the Mac omits minutes and times, and sends `problem` only if an administrator can request a repair |
| `next_contact_seconds` | the time until the next contact |
| `service` | `claude` or `chatgpt` if the company has an API key, otherwise an empty text |

| Status | Meaning |
|---|---|
| 401 | The company removed the Mac, which then deletes its token. |
| 429 | The server is still processing the previous contact. The Mac repeats its report a minute later. |

### Privacy

- Macs report times only between two contacts from an office. If a portable Mac did not reach the server for at least 5 minutes, and it slept, changed its network or restarted its recorder since the last contact, the time between both contacts is private as well. For problems and repairs outside of offices, the server stores the day. Servers always report times.
- The company always sees whether a Mac is on and when it last reported.
- The server stores public addresses as keyed hashes to recognize Macs in the same office.
- Contacts never contain names of networks, addresses of routers or visited websites.

### Limits

- Commands can only request the known repairs. They cannot contain programs, addresses or text.
- Macs execute at most 5 commands per response and 20 per hour, and undo only repairs that the company requested.
- The server stores at most 50,000 rows of `problems`, `repairs` and `minutes` per Mac and day.

## Tasks for Claude Code and Codex

Administrators can send tasks to Claude Code or Codex on a Mac after its user has allowed this with `deriba agents allow`, or the profile of the company has. A separate process with the rights of the user requests them.

`POST /mac/tasks/next` runs every 15 seconds.

| Request | Meaning |
|---|---|
| `user` | the user who allowed tasks |
| `agents` | the installed agents: `claude`, `codex` |
| `level` | `look` for reading, or `change` if tasks may change files |
| `running` | the `id` of the running task, or empty |

| Response | Meaning |
|---|---|
| `task` | `null`, or `id`, `agent`, `level`, `text`, `of` and `proposal_sha256`; delivered once, and never during another task |
| `stop` | `true` if somebody stopped the running task or the server does not know it |
| `next_seconds` | the time until the next request |

Each task begins with the level `look`. Its result can contain a `proposal`, and the Mac keeps a copy of it for 24 hours. After an administrator has approved the proposal, the Mac receives a second task with the level `change`, an empty `text` and the first task in `of`. The Mac then uses its own copy, so the server cannot determine the content of a change. If `proposal_sha256`, the digest of the text that the administrator read, does not match this copy, the Mac responds with `no_proposal`.

`POST /mac/tasks/ID/result` ends a task.

| Request | Meaning |
|---|---|
| `state` | `done`, `failed`, `refused` or `stopped` |
| `answer`, `proposal` | up to 8,000 and 4,000 characters, which the dashboard displays as plain text |
| `reason` | the reason without an answer: `not_allowed`, `not_installed`, `not_signed_in`, `personal_plan`, `too_many`, `timeout`, `no_proposal` or `failed` |

- Macs can repeat an identical result. A different one indicates that somebody else has the token, so the server deletes both results and cancels approved changes.
- Tasks expire after 10 minutes if no Mac requests them. The server considers running tasks lost 5 minutes after the last request, but accepts late results.
- The server deletes tasks after 30 days.
- Administrators confirm tasks and approvals with a new code from an e-mail. Claude and ChatGPT cannot create tasks.
- Anyone who controls the server can create reading tasks and see the answers. They can approve only changes that the Mac proposed in the last 24 hours. Users and companies can disable tasks to prevent this.

## Offices with a new address

Internet providers sometimes change the public address of an office. The server assigns the new address to the same office if all of these conditions are met:

- A desktop Mac reported from the old address less than five minutes earlier.
- At least three Macs are at the new address, and more than at the old address in the last day.
- No Mac has used the old address since then.

Until then, pauses and prohibitions of the office also apply at the new address, but permissions do not. If an office has only MacBooks, pauses and prohibitions apply as soon as three Macs are at the new address and none is at the old one. The dashboard then asks people to confirm the office. They also end when an administrator names the new address or answers that it is not an office.

## Claude and ChatGPT

`POST /mac/claude/v1/messages` accepts the requests of the Claude API, and `POST /mac/chatgpt/v1/responses` those of the Responses API of OpenAI. The server adds the API key of the company. It returns 409 if the company does not have an API key or if the key belongs to the other service, and 402 if the company has reached its monthly limit. `X-Deriba-Automatic: 1` marks automatic questions. Only one Mac of a network can ask them at the same time.
