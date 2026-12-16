# 04 AI workflow rules
- Read docs/context/* and the unit spec first. Do one unit at a time; mark it in 06-progress.md as in progress.
- Verify against real output: run tests and a browser check before calling a unit done.
- No scope beyond the spec. If a requirement is unclear, pick the safest reading, state it in the spec's Decisions, continue.
- Never claim an integration works if it was not run against the real provider; label it untested.
- Never ask the user to paste secrets; they live in Render or GitHub secrets.
- Every unit ends deployable: tests green, push, confirm Render deploy.
