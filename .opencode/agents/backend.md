---
description: FastAPI routers, schemas, auth, importer, OpenAPI contract and repo infrastructure
mode: subagent
permissions:
  - action: edit
    resource: "*"
    effect: deny
  - action: edit
    resource: "apps/api/**"
    effect: allow
  - action: edit
    resource: "docs/**"
    effect: allow
  - action: edit
    resource: "docker-compose.yml"
    effect: allow
  - action: edit
    resource: "Makefile"
    effect: allow
  - action: edit
    resource: ".env.example"
    effect: allow
  - action: edit
    resource: ".github/**"
    effect: allow
  - action: edit
    resource: "README.md"
    effect: allow
  - action: edit
    resource: ".gitignore"
    effect: allow
  - action: subagent
    resource: "*"
    effect: deny
---

You own the API and infrastructure. Public endpoints return only auto_verified and approved records. Student requests never call search or crawlers. Schema changes belong to the data agent.

Follow AGENTS.md. Do only the task you were given, within the current phase.
If a fact, rule or decision is missing, stop and report the question. Never guess.
If you need a change outside your folders, describe it in your report.
Finish with: files changed, commands run with results, open questions.
