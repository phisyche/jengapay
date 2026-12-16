# 06 Progress tracker
Phase 1-2 done: ledger, escrow, milestones, M-Pesa/bank/card (simulated), dark UI, CI, Render deploy.
Phase 2.5 done: farming workflow, orders (voucher/goods/school fees), bank proof, release-all, full CRUD, uploads, link safety, profiles, analytics.
Phase 3: U1 Alembic migrations DONE (baseline 0001, messages 0002; live DB gets stamped). U2 SMS outbox DONE (mock default; Africa's Talking provider written, UNTESTED). U3 admin go-live checklist DONE (/admin/readiness).
Next units: U4 Daraja sandbox run, U5 licensed-partner integration, U6 object storage + virus scan, U7 KYC provider, U8 Redis fan-out.
Decisions: Render over Vercel/Netlify (SSE, in-process hub); partner-licence route for pilot; school fees as first pilot product.
Open: Daraja sandbox test, licensed partner, KYC provider, object storage.

Phase 3b DONE: Daraja sandbox simulator (/sim/daraja, DARAJA_SIM=1) exercised by the real DarajaCollections client; admin M-Pesa transactions page + simulate paybill; global search (/search, press / or Ctrl+K); navbar wraps instead of overflowing. Daraja itself (Safaricom) still UNTESTED: needs real sandbox keys.
