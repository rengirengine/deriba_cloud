# Development and operation

## Development

```sh
docker compose up -d --wait database
cd server
export DERIBA_LOCAL=1
DERIBA_DATABASE_ROLE=deriba_owner uv run python manage.py migrate
uv run uvicorn deriba.asgi:application --port 8000
```

Run the worker in a second terminal:

```sh
cd server && DERIBA_LOCAL=1 uv run python manage.py procrastinate worker
```

The terminals show all e-mails, including the sign-in codes. For the pages, run `npm ci` and `npm run dev` in `web/` and open http://localhost:3000. `npm run build` creates the files that the server delivers.

| Command | Purpose |
|---|---|
| `uv run python manage.py invent` | creates an example company with 84 Macs |
| `uv run python manage.py load` | simulates 500 Macs to measure the server |
| `docker compose --profile all up --build` | starts everything in containers |
| `uv run python manage.py staff you@example.com` | allows this person to open `/admin/`, which lists companies and people |

Run the tests with `uv run pytest` in `server/` and `assistant/`, `npm test` in `web/`, and `terraform test` in `infra/`.

GitHub Actions runs them for pull requests, pushes to `main` and version tags. Two tests require `deriba_cli` and the secret `DERIBA_READ_TOKEN`, so they do not run for pull requests. `wiki/developers/release.md` in `deriba_cli` describes the secrets and the steps of a release.

## Before a release

1. Write the name, address and e-mail of the operator into `web/operator.json`. `npm run check:release` in `web/` fails until all three values are present.
2. Copy `Deriba.dmg` and `Deriba.pkg` into `downloads/` before you build the image. Without these files, the website does not offer a download.

## Services

| Service | Purpose | Access |
|---|---|---|
| server | pages and the API for the Macs | public |
| worker | messages, detection of Macs without contact, deletion of old data | none |
| assistant | requests to Claude and ChatGPT | server and worker |
| database | PostgreSQL 18 | the services above |

Run a single worker. Without it, nobody receives messages about outages. Monitor `/health/worker` from outside: it returns 503 if the worker has been inactive for 5 minutes. Do not use this address as the health check of the server.

Each table with company data is protected by row-level security. `server/fleet/tenancy.py` selects the company, and queries without a company return nothing.

`docker compose --profile figures up -d metabase` starts Metabase on http://localhost:3001. Connect it to the host `database`, port `5432`, database `deriba` with the role `deriba_reports`. This role can read the anonymous daily figures only.

## Environment variables

| Variable | Meaning |
|---|---|
| `DERIBA_PUBLIC_URL` | the address of the server for links in messages |
| `DERIBA_OTHER_HOSTS` | earlier host names, separated by commas; never remove one, because Macs keep the address with which they connected |
| `DERIBA_SECRET_KEY` | protects the sessions |
| `DERIBA_ENCRYPTION_KEYS` | encrypt the API keys and webhooks of companies; the first key encrypts, and all keys decrypt |
| `DERIBA_DATABASE_HOST`, `_PORT`, `_NAME`, `_ROLE`, `_PASSWORD` | the database; server and worker use the role `deriba_app`, migrations use `deriba_owner` |
| `DERIBA_DATABASE_ADMIN`, `_ADMIN_PASSWORD`, `_OWNER_PASSWORD`, `_APP_PASSWORD`, `_REPORTS_PASSWORD` | for `manage.py prepare_database`, which creates the roles and migrates the tables |
| `DERIBA_DATABASE_CONNECTIONS` | the maximum number of connections per process; 6 by default |
| `DERIBA_EMAIL_*` | the mail server, which is required for sign-ins |
| `DERIBA_ASSISTANT_URL`, `DERIBA_ASSISTANT_SECRET` | the service `assistant` |
| `DERIBA_TRUSTED_PROXIES` | the number of proxies in front of the server; a wrong number assigns all Macs to one office |
| `DERIBA_GOOGLE_*`, `DERIBA_MICROSOFT_*` | client ID and secret for these sign-ins |
| `DERIBA_BILLING` | `on` enables payments and the limit of the seats; it requires the variables below |
| `DERIBA_PADDLE_TOKEN` | the public client-side token; tokens that begin with `test_` use the sandbox |
| `DERIBA_PADDLE_API_KEY`, `DERIBA_PADDLE_WEBHOOK_SECRET` | the secrets of Paddle |
| `DERIBA_PADDLE_PRICE_PERSONAL`, `DERIBA_PADDLE_PRICE_SEAT` | the IDs of the two prices |
| `DERIBA_LICENSE_PRIVATE_KEY` | signs the licenses for home users |

## Payments

Omit `uv run` from these commands in a container. [Installation in Azure](../infra/README.md#first-installation) explains how to open a shell there.

[Paddle](https://developer.paddle.com) processes payments, taxes and invoices. Complete steps 2 to 7 in the [sandbox](https://sandbox-vendors.paddle.com) first, with a test installation that Paddle can reach.

1. **Open an account.** Paddle examines your identity and your website, so complete `web/operator.json` first. Describe Deriba as network monitoring software, because Paddle does not accept cleaners and antivirus programs.
2. **Create the products and prices.** The amounts must match `web/src/prices.ts`.

   | Product | Price | Quantity | Variable |
   |---|---|---|---|
   | Deriba | $19.99 once | exactly 1 | `DERIBA_PADDLE_PRICE_PERSONAL` |
   | Deriba for companies | €5.00 per month | 1 to 10,000 | `DERIBA_PADDLE_PRICE_SEAT` |

   Add country prices to the second one: $5.35 for the United States, £4.19 for the United Kingdom, A$8.21 for Australia and C$7.68 for Canada. These are the equivalents of €5 at the [reference rates of the European Central Bank](https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/index.en.html) of December 24, 2026.

   For a volume discount, add a discount for this customer in Paddle.

3. **Request the approval of your domain** in the settings of Paddle, under Website approval. Then enter `https://YOUR-DOMAIN/buy/` as the default payment link in Checkout, under Checkout settings.
4. **Create the token and the API key** in the settings of Paddle, under Authentication. The key requires the permissions `transaction.write`, `subscription.write`, `customer.read` and `customer_portal_session.write`. It expires after 90 days unless you select another date. After the expiration, customers cannot buy seats or receive a license. The server repeats failed deliveries for two weeks.
5. **Create the webhook** in Events, under Notifications, with the address `https://YOUR-DOMAIN/paddle`. Select all `subscription.` events, `transaction.completed`, `adjustment.created` and `adjustment.updated`.
6. **Create the license keys** once for the sandbox and the real account:

   ```sh
   DERIBA_LOCAL=1 uv run python manage.py license_keys ~/deriba_license_key
   ```

   Store the private key from this file in your password manager, and delete the file. Without this key, you cannot sell licenses that existing apps accept. Anyone who has it can create licenses. The releases of the command line and the app require the public key.
7. **Set the variables and test** a license, a purchase of seats, a change of their number, a cancellation and a refund with the [test cards](https://developer.paddle.com/sdks/sandbox.md). End the alpha in the sandbox with `uv run python manage.py end_alpha --now`. Check the browser console on `/buy/` for blocked hosts, and add them in `server/fleet/views.py`.
8. **Repeat steps 2 to 5 in the real account.**

Never remove `DERIBA_BILLING` after the first payment of a company. Paddle would continue to charge it, but the server would ignore the payments.

### End of the alpha

```sh
uv run python manage.py end_alpha
```

This command announces the end to all owners by e-mail. The alpha ends 30 days later. Each company then has a trial of 30 days and 14 more days to buy seats. Afterwards, its Macs are hidden in the dashboard, but Deriba continues to repair their connections and to store their measurements.

Update these texts on the same day, because they mention the alpha: `web/src/dashboard/Header.tsx`, `web/src/dashboard/Seats.tsx`, and `companies/page.tsx`, `companies/pricing/page.tsx` and `SeatPrices.tsx` in `web/src/app/(site)`.

### Customer requests

| Request | Solution |
|---|---|
| The customer lost the license. | `uv run python manage.py license anna@example.com` displays the key. `--new` creates a license without a payment. |
| The customer requests a refund. | Refund the payment in Paddle. Cancel the subscription as well if the payment was for seats. Installed licenses remain valid, because the app does not contact the server. |
| The customer paid but did not receive anything. | Check the logs of the server and the worker for a price, a company or a subscription that they could not process. |
| Somebody deleted the company during the payment. | The server cancels the subscription and logs its number. Refund the payment in Paddle. |
