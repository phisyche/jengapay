# 06 Progress tracker
Phase 1-2 done: ledger, escrow, milestones, M-Pesa/bank/card (simulated), dark UI, CI, Render deploy.
Phase 2.5 done: farming workflow, orders (voucher/goods/school fees), bank proof, release-all, full CRUD, uploads, link safety, profiles, analytics.
Phase 3: U1 Alembic migrations DONE (baseline 0001, messages 0002; live DB gets stamped). U2 SMS outbox DONE (mock default; Africa's Talking provider written, UNTESTED). U3 admin go-live checklist DONE (/admin/readiness).
Next units: U4 Daraja sandbox run, U5 licensed-partner integration, U6 object storage + virus scan, U7 KYC provider, U8 Redis fan-out.
Decisions: Render over Vercel/Netlify (SSE, in-process hub); partner-licence route for pilot; school fees as first pilot product.
Open: Daraja sandbox test, licensed partner, KYC provider, object storage.

Phase 3b DONE: Daraja sandbox simulator (/sim/daraja, DARAJA_SIM=1) exercised by the real DarajaCollections client; admin M-Pesa transactions page + simulate paybill; global search (/search, press / or Ctrl+K); navbar wraps instead of overflowing. Daraja itself (Safaricom) still UNTESTED: needs real sandbox keys.

Phase 4 DONE (2026-12-17..19): 2FA (TOTP, recovery codes, lockout) and KYC review flow (migrations 0003, 0004). Landing page/PWA/waitlist NOT built (agents hit the usage limit; dropped on request).
Phase 5 DONE: invoices behind every payment (funding, payout, deposit, exchange) with attachable documents incl. KRA eTIMS reference; multi-currency wallet + exchange (ledger nets to zero per currency, treasury page); partner-store orders (voucher, signed store webhook, store-reported till transactions as system evidence, family receipts, release only after the store confirms, commission kept by us); project/milestone duration with overdue flags; migration 0005.
Refactor: shared app/util.py (Err, guard, minor); batched summaries/milestone views (GET /projects 27->5 queries, project detail 25->10); startup backfill of invoices for older payments; fixed a Postgres-only FK failure when deleting files of a rejected KYC submission.
Verified: 75 tests on SQLite and on Postgres 16; migrations 0001->0005 up/down on SQLite, fresh upgrade on Postgres.
Still UNTESTED/assumed: no real store API or agreement exists (sim only); commission 2% is a placeholder; FX rates are placeholders; wallet deposits need a licensed bank account; Daraja against Safaricom.

## 2026-12-20: landing page, live FX, pricing
- Public landing page (EN/SW, waitlist, draft legal pages), redesigned with a vibrant fintech look and more general wording.
- Live FX feed (open.er-api.com, daily, attribution shown). Verified on Render: 6 rows fetched at first startup. Rates older than 72 h stop FX quotes; admin can set a rate by hand.
- Pricing is editable in Admin > Treasury > Pricing. Defaults are assumptions to be checked against real processor and store contracts: spread 0.70%, bank 0.75%, M-Pesa 0.90%, card 3.50%, wallet 0.50%, partner commission 2.5%.
- Live DB at migration 0007.

## 2026-12-20/21: app redesign and role homes
- Password rules (blank and common passwords rejected, 10 to 128 characters), show/hide eye and rule meter on every password field, 14 tests.
- Whole web app moved to the landing page's look (indigo base, violet brand, mint for money and primary actions), with depth and motion that respect reduced-motion.
- Sender Home (GET /me/overview): totals, needs-you list, monthly chart, delivered-by-kind donut, project rings, activity, wallet. Menu cut to Home, Projects, Shop, Wallet, Invoices, Account.
- Admin menu grouped into six entries with sub-tabs; admin Overview, vendor, inspector and family homes added.
- 99 tests pass; live deploy 4fab1c5; live DB at migration 0007; FX feed fetching on Render.
- Known gaps: long admin tables only restyled, family gets no actionable items, new UI strings are English only, Swahili copy needs native review.
