# U1 Alembic migrations
Goal: schema changes tracked by revisions, safe on the live Render DB that was built by create_all.
Design: baseline revision = current models. app/migrate.py: if tables exist but no alembic_version -> stamp head; else upgrade head. Called at startup after create_all+ensure_columns.
Done when: [ ] fresh DB ends at head [ ] pre-existing DB is stamped, not re-created [ ] idempotent restart [ ] test passes [ ] Render deploy healthy.
