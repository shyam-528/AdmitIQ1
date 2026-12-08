# Phase 5: Automated research engine
Implement section 8 end to end. Start with one pilot, the TNEA pipeline for the years I
name, then generalise to JoSAA and CSAB, SRM, VIT, MCC and one state medical system.
Deliver: search adapters, Scrapy spiders, the Playwright fetcher for approved sources,
HTML, PDF, spreadsheet and LLM extractors, normalisers, validators, the verifier, conflict
and change detection, bounded Celery jobs, a CLI ( research run --system --year --
budget ) and the request-time coverage hook.

Acceptance: robots.txt compliance tests pass; extraction tests run against saved fixtures;
the verbatim-source guard rejects a planted false value; conflicting or duplicate records
create a data_conflicts row; re-running a job creates no duplicates; job budgets are
enforced.
