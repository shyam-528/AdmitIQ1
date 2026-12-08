# Pathway configuration

Every student form is driven by configuration, not by a bespoke page. One JSON
definition per pathway describes the fields to ask for, and the same definition is
validated by the API (Pydantic) and, later, by the web client (Zod). Adding a pathway
means adding configuration and tests, not a new form component.

## Where things live

| Piece | Location |
|---|---|
| Pydantic models | `apps/api/app/schemas/pathway.py` (`PathwayDefinition`, `PathwayField`, `FieldOption`, `FieldInputType`) |
| Loader | `apps/api/app/services/pathways.py` |
| Definitions | `apps/api/app/config/pathways/{tnea,jee,srm,vit,neet}.json` |
| Endpoints | `GET /api/v1/pathways`, `GET /api/v1/pathways/{pathway_id}/form-schema` (`apps/api/app/api/v1/pathways.py`) |

The endpoints are read-only and touch no database. The loader validates every file
with `PathwayDefinition.model_validate_json` on first use and caches the result for the
life of the process.

## Definition shape

```json
{
  "id": "tnea",
  "name": "TNEA",
  "description": "...",
  "fields": [
    {
      "id": "category",
      "label": "Category",
      "input_type": "select",
      "required": true,
      "help_text": "...",
      "needs_verification": true
    }
  ]
}
```

`id` must match the file name (`tnea.json` defines pathway `tnea`) and field ids must be
unique within a pathway. Field ids are stable: they are the keys of the `answers`
object sent to the prediction endpoint, so renaming one is a contract change.

## Field attributes

| Attribute | Type | Meaning |
|---|---|---|
| `id` | string | Stable identifier, `^[a-z][a-z0-9_]*$`. Used as the answer key. |
| `label` | string | Human-readable label rendered by the client. |
| `input_type` | enum | `text`, `number`, `select`, `multiselect` or `checkbox`. |
| `required` | boolean | Whether the student must provide a value. Defaults to `true`. |
| `options` | array or null | Allowed values for `select`/`multiselect`. `null` means the values come from verified catalogue data that is not loaded yet. |
| `min` / `max` | number or null | Numeric bounds. Only applied to `number` fields. |
| `pattern` | string or null | Regular expression for `text` input. Validated at load time. |
| `unit` | string or null | Display unit, for example `marks`, `rank`, `percentile`, `year` or `INR`. |
| `help_text` | string or null | Guidance shown with the field. |
| `needs_verification` | boolean | The field's accepted values or eligibility rule depend on an official notification that has not been confirmed yet. |

`options` are only allowed on `select` and `multiselect` fields, option values must be
unique, and `min` must not exceed `max`.

## `needs_verification`

This flag means "do not rely on this yet". It is set when the accepted values or the
rule behind a field come from an official notification that has not been loaded and
confirmed: categories, nativity or domicile eligibility, counselling preference, active
exam years, scholarship rules, and similar. A flagged field is still rendered, but its
option list may be empty and the API must not invent values for it.

A field with `options: null` and no flag is catalogue-driven (districts, branches,
states, campuses, courses): the option list will be served from verified reference
tables once they are populated. Nothing is hard-coded in the meantime.

Nothing in these files contains a cutoff formula, a banding threshold, a probability or
a recommendation. The student never types a cutoff.

## Adding a pathway

1. Add `apps/api/app/config/pathways/<id>.json` with `id`, `name`, `description` and at
   least one field. The id must equal the file name.
2. Use only the fields the pathway actually needs; do not add speculative inputs.
3. Leave `options` out (or `null`) for anything driven by official category codes or the
   college/branch/campus catalogue, and set `needs_verification: true` when an official
   rule is unconfirmed.
4. Add the pathway id and its expected field ids to `apps/api/tests/test_pathways.py`.
5. Run `ruff check`, `ruff format --check`, `mypy` and `pytest` in `apps/api`.

No route or schema change is needed: the list endpoint and the form-schema endpoint
read whatever definitions are on disk. The web client builds the form from
`input_type` and the other attributes.

## Where official per-year rules will live

Not in these JSON files. Rules are versioned data in PostgreSQL, with a source document,
effective year, verification status and supersession chain, for example in
`eligibility_rules`, `category_codes`, `quota_codes`, `counselling_rounds`,
`admission_systems`, `examinations` and `branch_taxonomy`.

When a rule is loaded from an official notification it is marked `needs_verification`
until an admin confirms it. Only then may a pathway field drop its flag or receive an
option list. Cutoff calculation and banding live in the pure domain and engine code and
read that versioned rule data; they are never stored in a form definition.

## Current definitions

| Pathway | Fields | Flagged `needs_verification` |
|---|---|---|
| TNEA | 12 | exam year, category, nativity eligibility |
| JEE | 10 | category, exam year, college type |
| SRM | 8 | exam year, rank or score type, scholarship preference |
| VIT | 8 | exam year, rank or score type, scholarship preference |
| NEET | 9 | category, exam year, domicile state, counselling preference |
