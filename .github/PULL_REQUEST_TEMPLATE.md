## Summary

<!-- Briefly describe what this PR changes and why. -->

## Related Issue

<!-- Link any related issue, e.g. Closes #123 -->

## Type of Change

- [ ] Bug fix (`fix:`)
- [ ] New feature (`feat:`)
- [ ] Refactor / Performance (`refactor:`)
- [ ] Documentation / Translation (`docs:`)
- [ ] CI / Build / Chore (`chore:`)

## Testing Done

<!-- Check the suites you ran locally and note any additional manual verification. -->

- [ ] Backend unit & runtime tests (`PYTHONPATH=backend backend/.venv/bin/python -B -m unittest discover -s tests -v`)
- [ ] Frontend typecheck, Vitest & build (`cd monitor-ui && npm run typecheck && npm test && npm run build`)
- [ ] Desktop Rust check & tests (`cd desktop/src-tauri && cargo check && cargo test`) — *if touching desktop or sidecar*

## Checklist

- [ ] **Venue-agnostic design**: No hardcoded single-conference or single-year exceptions in score parsing or scheduling logic.
- [ ] **Privacy & secret hygiene**: No real paper IDs, blind-review data, credentials, TOTP secrets, or plaintext secrets in code, tests, logs, or API responses.
- [ ] **Docs & bilingual sync**: Updated relevant documentation (`README.md` / `README_zh.md`, `docs/`) and UI i18n (`en` / `zh`) if user-facing behavior changed.
- [ ] **UI screenshots**: Attached before/after screenshots or a short recording below if this PR changes UI layout or styling.

<!-- Optional screenshots / notes -->
