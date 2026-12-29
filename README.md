# Deriba for companies

| Folder | Content | Framework |
|---|---|---|
| `server` | sign-in, API for the Macs and the dashboard, messages, payments | Django |
| `web` | website and dashboard, which Django serves as static files | Next.js |
| `assistant` | questions to Claude and ChatGPT | FastAPI |
| `infra` | [installation in Azure](infra/README.md) | Terraform |
| `docs` | [development and operation](docs/RUNNING.md), [protocol between Macs and server](docs/PROTOCOL.md) | |

`deriba_cli` contains the program for the Macs and the wiki. `make wiki` there updates the help pages in `web/src/wiki`. `deriba_macos` contains the Mac app.
