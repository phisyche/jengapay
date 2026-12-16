# 03 Code standards
Python: type hints, small functions, errors via svc.Err(status, message), pydantic models for input with validators (safe_url for any URL).
JS: no build step; app.js is the shell, extras.js adds screens through the JP_EXTRA hook; all text through esc(); links via rel="noopener noreferrer".
Tests: every endpoint gets a pytest in tests/; money paths get a ledger-balances assertion. Run: python3 -m pytest -q ; ruff check app tests --select E9,F63,F7,F82.
Commits: small, one unit each, trailers required by the harness.
