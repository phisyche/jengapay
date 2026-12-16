# 02 Architecture
Stack: FastAPI + SQLAlchemy 2 (SQLite dev, Postgres prod), vanilla JS SPA in web/, Render (Docker web service + Postgres), GitHub Actions CI.
Layers: main.py/crud.py/extra.py/files.py/mpesa.py = HTTP only; services.py = business rules; ledger.py = double entry; providers.py = payment rails; models.py = schema.
Invariants (never break):
1. Money is integer KES cents; every ledger transaction nets to zero; /admin/reconcile must be ok.
2. Payouts and external calls happen AFTER the DB commit (dispatch_*), never inside a transaction.
3. Webhooks are idempotent on the provider receipt; unmatched money goes to suspense.
4. Only https links or own /files/<id> uploads are stored as URLs; files are served only via signed short-lived links.
5. Deletes are blocked once money moved; suspend/archive instead.
6. Schema changes go through Alembic revisions (see docs/units/U1).
7. No secrets in code or chat; prod refuses default secrets.
