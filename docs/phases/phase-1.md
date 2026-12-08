# Phase 1: Product foundation
Follow the master prompt. Do not write business logic yet. Deliver:

    User journeys for students and admins, and low-fidelity wireframes (ASCII or simple
    HTML) for each key screen.
    docs/ARCHITECTURE.md with a Mermaid system diagram (web, API, database,
    workers, storage).
    The full schema as SQLAlchemy models and Alembic migrations, a Mermaid ER
    diagram, and docs/DATA_DICTIONARY.md explaining every table and the metric-type
    enum.
    The pathway configuration schema and form definitions for TNEA, JEE, SRM, VIT and
    NEET.
    A draft OpenAPI contract for the endpoints in section 10.
    Repository scaffold: monorepo, Docker Compose, Makefile, .env.example , lint and
    type-check configuration, CI workflow, a health endpoint and a blank Next.js shell
    with design tokens.

Acceptance: docker compose up starts every service, migrations apply to an empty
database, and CI passes. End with a list of open questions for me.
