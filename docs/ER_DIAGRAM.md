# AdmitIQ Entity-Relationship Diagram

The diagram is hand-maintained from the SQLAlchemy models in
`apps/api/app/db/models/`. It shows every Phase 1 table and its foreign keys.
`PK` marks a primary key, `FK` a foreign key and `UK` a unique key.

```mermaid
erDiagram
    %% ------------------------------------------------------------------
    %% Accounts and student-owned data
    %% ------------------------------------------------------------------
    USERS {
        uuid id PK
        string external_subject_id UK
        string email UK
        enum role
        bool is_active
        timestamp last_seen_at
    }
    STUDENTS {
        uuid id PK
        uuid user_id FK
        timestamp last_active_at
    }
    SAVED_COLLEGES {
        uuid id PK
        uuid student_id FK
        uuid college_id FK
        uuid campus_id FK
        uuid course_id FK
        text note
    }
    SAVED_PREDICTIONS {
        uuid id PK
        uuid student_id FK
        uuid admission_system_id FK
        string pathway_code
        jsonb input_payload
        jsonb result_payload
        string methodology_version
        bool has_newer_data
    }
    TRACKER_ITEMS {
        uuid id PK
        uuid student_id FK
        uuid admission_system_id FK
        uuid counselling_round_id FK
        string title
        timestamp due_at
        enum status
    }

    USERS ||--o| STUDENTS : "has profile"
    STUDENTS ||--o{ SAVED_COLLEGES : "saves"
    STUDENTS ||--o{ SAVED_PREDICTIONS : "saves"
    STUDENTS ||--o{ TRACKER_ITEMS : "tracks"
    ADMISSION_SYSTEMS ||--o{ SAVED_PREDICTIONS : "scored by"
    ADMISSION_SYSTEMS |o--o{ TRACKER_ITEMS : "tracked for"

    %% ------------------------------------------------------------------
    %% Institutions, programmes and normalisation lookups
    %% ------------------------------------------------------------------
    ADMISSION_SYSTEMS {
        uuid id PK
        string code UK
        string name
        text official_url
        bool is_active
    }
    EXAMINATIONS {
        uuid id PK
        uuid admission_system_id FK
        string code
        string name
        string conducting_body
    }
    COLLEGES {
        uuid id PK
        string code UK
        string name
        string ownership
        string accreditation
        bool is_synthetic
        uuid source_document_id FK
        timestamp last_verified_at
    }
    CAMPUSES {
        uuid id PK
        uuid college_id FK
        string code
        string city
        string state
        bool hostel_available
        jsonb facilities
        bool is_synthetic
        uuid source_document_id FK
    }
    COURSES {
        uuid id PK
        uuid college_id FK
        uuid campus_id FK
        uuid branch_id FK
        uuid admission_system_id FK
        string code
        string name
        string degree_level
        bool is_synthetic
        uuid source_document_id FK
    }
    BRANCH_TAXONOMY {
        uuid id PK
        string code UK
        string name
        uuid parent_id FK
        int level
        jsonb aliases
    }
    CATEGORY_CODES {
        uuid id PK
        uuid admission_system_id FK
        string code
        string canonical_label
        jsonb aliases
    }
    QUOTA_CODES {
        uuid id PK
        uuid admission_system_id FK
        string code
        string canonical_label
        jsonb aliases
    }
    COLLEGE_ALIASES {
        uuid id PK
        uuid college_id FK
        string alias
        bool is_verified
    }
    PLACEMENT_STATISTICS {
        uuid id PK
        uuid college_id FK
        uuid course_id FK
        int year
        string statistic
        numeric value
        uuid source_document_id FK
    }

    ADMISSION_SYSTEMS ||--o{ EXAMINATIONS : "runs"
    ADMISSION_SYSTEMS ||--o{ CATEGORY_CODES : "defines"
    ADMISSION_SYSTEMS ||--o{ QUOTA_CODES : "defines"
    ADMISSION_SYSTEMS |o--o{ COURSES : "used by"
    COLLEGES ||--o{ CAMPUSES : "has"
    COLLEGES ||--o{ COURSES : "offers"
    CAMPUSES |o--o{ COURSES : "hosts"
    BRANCH_TAXONOMY |o--o{ COURSES : "classifies"
    BRANCH_TAXONOMY |o--o{ BRANCH_TAXONOMY : "parent of"
    COLLEGES ||--o{ COLLEGE_ALIASES : "known as"
    COLLEGES ||--o{ PLACEMENT_STATISTICS : "publishes"
    COURSES |o--o{ PLACEMENT_STATISTICS : "reports"
    SOURCE_DOCUMENTS ||--o{ PLACEMENT_STATISTICS : "supports"
    COLLEGES ||--o{ SAVED_COLLEGES : "bookmarked as"
    CAMPUSES |o--o{ SAVED_COLLEGES : "bookmarked at"
    COURSES |o--o{ SAVED_COLLEGES : "bookmarked for"

    %% ------------------------------------------------------------------
    %% Versioned admission data
    %% ------------------------------------------------------------------
    ADMISSION_RECORDS {
        uuid id PK
        uuid admission_system_id FK
        uuid examination_id FK
        int examination_year
        uuid college_id FK
        uuid campus_id FK
        uuid course_id FK
        string round_code
        string quota_code
        string quota_raw_label
        string category_code
        string category_raw_label
        enum metric_type
        numeric opening_value
        numeric closing_value
        int seat_count
        uuid source_document_id FK
        string source_page
        string source_table_reference
        enum extraction_method
        numeric confidence
        enum verification_status
        uuid verified_by_id FK
        timestamp verified_at
        uuid supersedes_id FK
        jsonb raw_row
        string natural_key_hash
        string content_hash
    }
    SEAT_MATRICES {
        uuid id PK
        uuid admission_system_id FK
        int examination_year
        uuid college_id FK
        uuid campus_id FK
        uuid course_id FK
        string round_code
        string quota_code
        string category_code
        int seat_count
        uuid source_document_id FK
        enum verification_status
        uuid supersedes_id FK
        uuid verified_by_id FK
    }
    FEE_STRUCTURES {
        uuid id PK
        uuid college_id FK
        uuid campus_id FK
        uuid course_id FK
        uuid admission_system_id FK
        int academic_year
        enum fee_type
        numeric amount
        uuid source_document_id FK
        enum verification_status
        uuid supersedes_id FK
        uuid verified_by_id FK
    }
    ELIGIBILITY_RULES {
        uuid id PK
        uuid admission_system_id FK
        int examination_year
        uuid college_id FK
        uuid course_id FK
        string rule_code
        jsonb rule_value
        uuid source_document_id FK
        enum verification_status
        uuid supersedes_id FK
        uuid verified_by_id FK
    }
    COUNSELLING_ROUNDS {
        uuid id PK
        uuid admission_system_id FK
        int examination_year
        string round_code
        string round_name
        string counselling_authority
        timestamp starts_at
        timestamp ends_at
        uuid source_document_id FK
        uuid supersedes_id FK
        uuid verified_by_id FK
    }

    ADMISSION_SYSTEMS ||--o{ ADMISSION_RECORDS : "groups"
    EXAMINATIONS ||--o{ ADMISSION_RECORDS : "measured by"
    COLLEGES ||--o{ ADMISSION_RECORDS : "appears in"
    CAMPUSES |o--o{ ADMISSION_RECORDS : "located at"
    COURSES ||--o{ ADMISSION_RECORDS : "offered in"
    CATEGORY_CODES |o--o{ ADMISSION_RECORDS : "normalises"
    QUOTA_CODES |o--o{ ADMISSION_RECORDS : "normalises"
    COUNSELLING_ROUNDS |o--o{ ADMISSION_RECORDS : "dated by"
    USERS |o--o{ ADMISSION_RECORDS : "verifies"
    ADMISSION_RECORDS |o--o{ ADMISSION_RECORDS : "supersedes"

    ADMISSION_SYSTEMS ||--o{ SEAT_MATRICES : "offers seats"
    COLLEGES ||--o{ SEAT_MATRICES : "has seats"
    CAMPUSES |o--o{ SEAT_MATRICES : "has seats"
    COURSES ||--o{ SEAT_MATRICES : "has seats"
    SOURCE_DOCUMENTS ||--o{ SEAT_MATRICES : "supports"
    USERS |o--o{ SEAT_MATRICES : "verifies"
    SEAT_MATRICES |o--o{ SEAT_MATRICES : "supersedes"

    ADMISSION_SYSTEMS |o--o{ FEE_STRUCTURES : "prices"
    COLLEGES ||--o{ FEE_STRUCTURES : "charges"
    CAMPUSES |o--o{ FEE_STRUCTURES : "charges"
    COURSES |o--o{ FEE_STRUCTURES : "charges"
    SOURCE_DOCUMENTS ||--o{ FEE_STRUCTURES : "supports"
    USERS |o--o{ FEE_STRUCTURES : "verifies"
    FEE_STRUCTURES |o--o{ FEE_STRUCTURES : "supersedes"

    ADMISSION_SYSTEMS ||--o{ ELIGIBILITY_RULES : "defines"
    COLLEGES |o--o{ ELIGIBILITY_RULES : "applies"
    COURSES |o--o{ ELIGIBILITY_RULES : "applies"
    SOURCE_DOCUMENTS ||--o{ ELIGIBILITY_RULES : "supports"
    USERS |o--o{ ELIGIBILITY_RULES : "verifies"
    ELIGIBILITY_RULES |o--o{ ELIGIBILITY_RULES : "supersedes"

    ADMISSION_SYSTEMS ||--o{ COUNSELLING_ROUNDS : "schedules"
    SOURCE_DOCUMENTS ||--o{ COUNSELLING_ROUNDS : "supports"
    USERS |o--o{ COUNSELLING_ROUNDS : "verifies"
    COUNSELLING_ROUNDS |o--o{ COUNSELLING_ROUNDS : "supersedes"
    COUNSELLING_ROUNDS |o--o{ TRACKER_ITEMS : "tracked in"

    %% ------------------------------------------------------------------
    %% Research engine and provenance
    %% ------------------------------------------------------------------
    DATA_SOURCES {
        uuid id PK
        string domain UK
        uuid admission_system_id FK
        enum source_type
        int reliability_tier
        enum crawl_policy
        enum fetch_method
        timestamp last_crawled_at
    }
    SOURCE_DOCUMENTS {
        uuid id PK
        uuid data_source_id FK
        text url
        string content_hash
        string mime_type
        text storage_key
        enum status
        enum robots_decision
        timestamp fetched_at
    }
    RESEARCH_JOBS {
        uuid id PK
        uuid admission_system_id FK
        int examination_year
        string scope
        string dedupe_key
        enum stage
        enum status
        uuid data_source_id FK
        uuid created_by_id FK
        int max_pages
        int max_depth
        int max_runtime_seconds
        numeric max_llm_spend_usd
        timestamp cooldown_until
        text last_error
    }
    VERIFICATION_LOGS {
        uuid id PK
        uuid research_job_id FK
        uuid source_document_id FK
        uuid admission_record_id FK
        uuid actor_id FK
        enum action
        enum previous_status
        enum new_status
        text reason
    }
    API_USAGE_LOGS {
        uuid id PK
        string provider
        string operation
        string model
        uuid research_job_id FK
        int total_tokens
        numeric cost_usd
        int latency_ms
    }

    ADMISSION_SYSTEMS |o--o{ DATA_SOURCES : "registers"
    DATA_SOURCES ||--o{ SOURCE_DOCUMENTS : "hosts"
    DATA_SOURCES |o--o{ RESEARCH_JOBS : "targets"
    ADMISSION_SYSTEMS |o--o{ RESEARCH_JOBS : "scopes"
    USERS |o--o{ RESEARCH_JOBS : "starts"
    RESEARCH_JOBS |o--o{ VERIFICATION_LOGS : "logs"
    SOURCE_DOCUMENTS |o--o{ VERIFICATION_LOGS : "evidences"
    ADMISSION_RECORDS |o--o{ VERIFICATION_LOGS : "reviewed in"
    USERS |o--o{ VERIFICATION_LOGS : "acts"
    RESEARCH_JOBS |o--o{ API_USAGE_LOGS : "spends"
    SOURCE_DOCUMENTS |o--o{ COLLEGES : "supports"
    SOURCE_DOCUMENTS |o--o{ CAMPUSES : "supports"
    SOURCE_DOCUMENTS |o--o{ COURSES : "supports"
    SOURCE_DOCUMENTS |o--o{ ADMISSION_RECORDS : "supports"

    %% ------------------------------------------------------------------
    %% Data quality, coverage and audit
    %% ------------------------------------------------------------------
    DATA_CONFLICTS {
        uuid id PK
        string natural_key_hash
        uuid admission_record_id FK
        uuid conflicting_record_id FK
        jsonb field_summary
        enum status
        uuid resolved_by_id FK
        timestamp resolved_at
    }
    DATA_GAPS {
        uuid id PK
        uuid admission_system_id FK
        int examination_year
        uuid college_id FK
        uuid course_id FK
        string scope
        enum status
        uuid research_job_id FK
        timestamp detected_at
    }
    COVERAGE_SNAPSHOTS {
        uuid id PK
        uuid admission_system_id FK
        string state
        uuid college_id FK
        uuid course_id FK
        int examination_year
        int verified_count
        int expected_count
        numeric coverage_ratio
    }
    ADMIN_AUDIT_LOGS {
        uuid id PK
        uuid actor_id FK
        string action
        string entity_type
        uuid entity_id
        jsonb before_state
        jsonb after_state
        string request_id
    }

    ADMISSION_RECORDS ||--o{ DATA_CONFLICTS : "primary record"
    ADMISSION_RECORDS ||--o{ DATA_CONFLICTS : "conflicting record"
    USERS |o--o{ DATA_CONFLICTS : "resolves"
    ADMISSION_SYSTEMS |o--o{ DATA_GAPS : "missing for"
    COLLEGES |o--o{ DATA_GAPS : "missing for"
    COURSES |o--o{ DATA_GAPS : "missing for"
    RESEARCH_JOBS |o--o{ DATA_GAPS : "queued for"
    ADMISSION_SYSTEMS |o--o{ COVERAGE_SNAPSHOTS : "measured for"
    COLLEGES |o--o{ COVERAGE_SNAPSHOTS : "measured for"
    COURSES |o--o{ COVERAGE_SNAPSHOTS : "measured for"
    USERS ||--o{ ADMIN_AUDIT_LOGS : "acts in"
```

## Notes

- Every admission record keeps its raw source row (`raw_row`), the source
  document and page/table reference, and the record it supersedes. History is
  append-only: rows are never overwritten or deleted.
- `natural_key_hash` is the SHA-256 of (system, examination year, round, quota,
  category, college, course, metric type); `content_hash` adds the measured
  values. Identical content from the same document is de-duplicated while
  conflicting values from different sources become `data_conflicts`.
- Category, quota, branch and college names keep both the raw label (on the
  record or alias) and the normalised code.
- `is_synthetic` marks development/test fixtures; they are excluded when
  `ENV=production`.
- No vector column exists yet. `pgvector` can be added later with a migration
  without changing the tables above.
