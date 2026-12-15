# JengaPay

Diaspora Kenyans fund projects back home (house, shop, school fees). Money sits in escrow per project and is released to verified Kenyan vendors only after evidence and approval. Family can follow along live.

## What works today (verified by tests and a browser run)
- Double-entry ledger in KES minor units; every transaction nets to zero; reconciliation endpoint.
- FX quotes (fee 1.00%, spread 0.60%, configurable), locked for 15 minutes, single use.
- Funding with idempotency keys and HMAC-signed webhooks (replay-safe, amount-checked).
- Milestone state machine: planned, evidence, inspector verify, owner approve, payout pending, paid or failed (funds return to escrow, retry allowed).
- Roles: sender, family (read-only), vendor, inspector, admin. Admin console: stats, vendor and KYC verification, payouts, funding, ledger, audit.
- Real-time: Server-Sent Events plus in-app notifications. The UI updates without refresh.
- 15 automated tests: `python -m pytest -q`.

## Not done (be honest with users and regulators)
- Funding and payouts are **mock providers**. No real money moves.
- `DarajaPayout` (M-Pesa B2B/B2C) is written from public docs and **untested against Safaricom**. Run it in their sandbox first.
- No card/bank/Gulf collection rails yet; no bank (PesaLink) payouts; no photo upload (evidence is a link).
- No KYC vendor integration, sanctions screening, or rate limiting. Single-instance real-time hub (use Postgres LISTEN/NOTIFY or Redis to scale out).
- Schema is created with `create_all`; add Alembic migrations before a pilot.
- **No licence.** Holding customer funds in Kenya needs CBK authorisation or a licensed partner. Get legal advice before taking real money.

## Run locally
```
pip install -r requirements.txt
DEMO_MODE=1 DEMO_SEED=1 MOCK_SETTLE_DELAY_S=4 ADMIN_EMAIL=admin@demo.jengapay ADMIN_PASSWORD=Demo-Pass-2026 \
  uvicorn app.main:app --reload
```
Open http://localhost:8000 and pick a sample person (password for all: `Demo-Pass-2026`).

## Deploy a demo others can test
- Render: push to GitHub, New > Blueprint, point at this repo (`render.yaml`).
- Anywhere with Docker: `docker build -t jengapay . && docker run -p 8000:8000 --env-file .env jengapay`.
- Staging with Postgres: `docker compose up --build` (compose and Postgres path not run in the build session).

## Layout
`app/` API (services.py is the business logic) · `web/` the single-page app · `web/demo.js` in-browser backend used by the shared claude.ai demo · `build_demo.py` bundles that demo · `tests/`.

## Payment methods
| Method | Flow | Confirmed by |
|---|---|---|
| M-Pesa prompt (STK Push) | sender enters phone, gets a PIN prompt | Daraja callback, re-checked with STK Query |
| M-Pesa Paybill | sender pays business no. + account `JP<id>` | Daraja C2B confirmation; wrong account/amount goes to **Unmatched** (suspense) |
| Bank transfer | sender wires with reference `JPB<id>` | admin "Mark received" |
| Card | mock checkout today; plug a card PSP behind `funding_provider()` | provider webhook |

KES methods have no FX spread. Fees per method come from `METHOD_FEE_BPS` (defaults are assumptions, not quotes from any provider).

## Deploy (Render)
1. Push to GitHub (CI in `.github/workflows/ci.yml` runs tests, builds the Docker image and boots it).
2. Render: New > Blueprint > select the repo. `render.yaml` creates the web service + Postgres; deploys only after CI passes.
3. Open the service URL. Demo logins are on the sign-in page; the admin password is in the service's Environment tab.
4. Monitoring: `/ready` (DB check, used as health check), `/metrics` (Prometheus text, `METRICS_TOKEN`), JSON request logs, optional Sentry via `SENTRY_DSN`.

## Going live with M-Pesa
1. Create a Daraja app, get sandbox key/secret/passkey/shortcode; set the `MPESA_*`/`DARAJA_*` variables in the Render dashboard and `FUNDING_PROVIDER=daraja`.
2. As admin call `POST /admin/mpesa/register-c2b` once to register the Paybill URLs.
3. Test STK + Paybill in the sandbox, then request production go-live from Safaricom (they may require your server IPs to be whitelisted; Render free instances have no fixed IP).
4. Set `DEMO_MODE=0`, `DEMO_SEED=0`, `PAYOUT_PROVIDER=daraja`.

## Honest status
- Tested: ledger, escrow, milestones, all payment flows against mocks (28 tests, also green on PostgreSQL 16), UI in a real browser.
- **Not tested against Safaricom**: Daraja STK/C2B/B2B/B2C code was written from public docs; only request shapes are unit-tested. Run it in the sandbox first.
- Schema is created with `create_all`; add Alembic before the first schema change on a live database.
- Realtime hub is in-process: run one instance, or move to Redis/Postgres LISTEN before scaling out.
- Not built yet: SMS/WhatsApp notifications, card PSP, bank payouts (PesaLink), photo upload storage, KYC provider, licence/compliance work.


## Orders, school fees and merchants

- **Send & shop** (senders): gift vouchers from supermarkets, goods from wholesalers, school fees. Each order is a one-milestone project that requires evidence (voucher code, delivery note or receipt) before the merchant is paid. School fees use the admission number as the paybill account.
- **Merchant names in the seed (Naivas, Kanini Haraka and the wholesalers/schools) are demo placeholders.** Real vouchers, wholesale delivery and school payments need an agreement with each merchant.
- **Release all ready tranches** approves every eligible milestone in order (staged projects pay earlier tranches first).
- **Bank transfer:** the sender submits their bank reference (and optional slip link); an admin confirms or rejects. Pending payments can be cancelled; a late payment after cancelling is parked in suspense.
- **CRUD:** admins create/edit/suspend/delete users, vendors and projects; everyone edits their profile and password; vendors edit their business (payout changes trigger re-verification); owners edit or remove milestones and evidence before approval. Deletes are blocked when money has moved: suspend or archive instead.
