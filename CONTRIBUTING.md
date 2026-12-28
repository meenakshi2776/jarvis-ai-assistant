# Contributing

1. Open an issue first for anything larger than a fix.
2. Follow the local setup in the README.
3. Add a test for the behaviour you change. New personal data needs a case in `backend/tests/test_isolation.py`.
4. Run the checks:

```bash
cd backend && ruff check . && ruff format . && pytest
cd web && npm run build && npm test && npm run e2e
cd mobile && npm run typecheck && npm test
cd desktop && ruff check . && ruff format . && pytest     # BACKEND_PYTHON=... includes the full window test
```

Do not commit keys, `.env` files, databases or personal data. Tools that delete, send or publish must use
`confirm=True`.
