![Basit CRM](app/static/img/logo-full.svg)

# Basit CRM

A bilingual, English/Arabic real-estate CRM for managing HQ property inventory, account-scoped agent workspaces, client relationships, WhatsApp conversations, viewings, and AI-assisted replies. The browser app is served by Flask; an optional PyWebView launcher uses the same backend.

## Requirements

- Python 3.12+
- PostgreSQL
- Node.js for the JavaScript test suites

## Run the CRM

1. Create a PostgreSQL database for the application and a separate database for tests.
2. Create `.env` from `.env.example`. Set `DATABASE_URL` and `TEST_DATABASE_URL` to the appropriate PostgreSQL URLs. Never commit `.env` or production credentials.
3. Install and start:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python run.py
```

Open `http://127.0.0.1:5000`. On a fresh database the app creates the initial owner account; replace its initial password at first sign-in. Migrations run automatically by default. Set `MM_AUTO_MIGRATE=0` to disable automatic migrations.

For the desktop shell, run `python desktop/main.py`.

## Tests

The CRM test fixture rebuilds the schema and truncates its database. Set `TEST_DATABASE_URL` to a dedicated test database that is different from `DATABASE_URL` before running tests:

```bash
pytest
```

Run browser-independent frontend tests with Node:

```bash
node --test tests/ui/*.mjs
```

The WhatsApp Gateway backend tests use SQLite:

```bash
pytest whatsapp_gateway/tests/test_mirror_gateway.py
```

## WhatsApp Gateway

The optional gateway stack includes Evolution API, Redis, PostgreSQL, a Flask router, and a developer monitor. Configure `whatsapp_gateway/.env` from `whatsapp_gateway/.env.example`, then start it with Docker Compose:

```bash
docker compose up -d --build
```

## Documentation

- [Project architecture, API, data model, and operations](Project.md)
- [Full codebase audit](FULL_AUDIT_REPORT.md)
- [Remediation report](REMEDIATION_REPORT.md)
- [Code change handoff](CODE_CHANGE_HANDOFF.md)
