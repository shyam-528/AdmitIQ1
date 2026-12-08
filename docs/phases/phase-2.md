# Phase 2: Core backend
Build the FastAPI backend on the Phase 1 schema. Deliver:
    Configuration, structured logging, error handling, request IDs and rate limiting.
    Auth: optional student accounts (guest mode must work) and role-based admin
    access, using the provider I chose.
    CRUD and search APIs for colleges, campuses, courses, fees, eligibility rules and
    counselling rounds, with pagination and filters.
    A CSV and XLSX importer that rejects any row without a source URL, source type and
    year, and writes verification_logs .
    Admin audit logging, and tests for every endpoint including permission failures.

Acceptance: the OpenAPI schema is complete and generates a TypeScript client; tests
pass; public endpoints never return unverified records.
