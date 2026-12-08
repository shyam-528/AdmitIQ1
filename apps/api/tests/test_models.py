"""Schema invariants for the SQLAlchemy models."""

import sqlalchemy as sa

from app.db.models import Base

REQUIRED_TABLES = {
    "admin_audit_logs",
    "admission_records",
    "admission_systems",
    "api_usage_logs",
    "branch_taxonomy",
    "campuses",
    "category_codes",
    "college_aliases",
    "colleges",
    "counselling_rounds",
    "courses",
    "coverage_snapshots",
    "data_conflicts",
    "data_gaps",
    "data_sources",
    "eligibility_rules",
    "examinations",
    "fee_structures",
    "placement_statistics",
    "quota_codes",
    "research_jobs",
    "saved_colleges",
    "saved_predictions",
    "seat_matrices",
    "source_documents",
    "students",
    "tracker_items",
    "users",
    "verification_logs",
}

SYNTHETIC_ENTITIES = {
    "admission_records",
    "campuses",
    "colleges",
    "counselling_rounds",
    "courses",
    "eligibility_rules",
    "fee_structures",
    "placement_statistics",
    "seat_matrices",
}


def test_required_tables_exist() -> None:
    assert set(Base.metadata.tables) == REQUIRED_TABLES


def test_every_table_has_a_primary_key() -> None:
    for table in Base.metadata.sorted_tables:
        assert table.primary_key.columns, table.name


def test_every_foreign_key_targets_an_existing_table() -> None:
    for table in Base.metadata.sorted_tables:
        for foreign_key in table.foreign_keys:
            assert foreign_key.column.table.name in Base.metadata.tables, (
                table.name,
                foreign_key.target_fullname,
            )


def test_synthetic_capable_entities_are_flagged() -> None:
    for table_name in SYNTHETIC_ENTITIES:
        assert "is_synthetic" in Base.metadata.tables[table_name].columns, table_name


def test_admission_record_keeps_provenance_and_versions() -> None:
    table = Base.metadata.tables["admission_records"]
    expected_columns = {
        "admission_system_id",
        "examination_id",
        "examination_year",
        "college_id",
        "campus_id",
        "course_id",
        "round_code",
        "quota_code",
        "quota_raw_label",
        "category_code",
        "category_raw_label",
        "metric_type",
        "opening_value",
        "closing_value",
        "seat_count",
        "source_document_id",
        "source_page",
        "source_table_reference",
        "extraction_method",
        "confidence",
        "verification_status",
        "verified_by_id",
        "verified_at",
        "supersedes_id",
        "raw_row",
        "natural_key_hash",
        "content_hash",
    }
    assert expected_columns <= set(table.columns.keys())

    natural_key_index = next(
        index for index in table.indexes if index.name == "ix_admission_records_natural_key"
    )
    assert tuple(column.name for column in natural_key_index.columns) == (
        "admission_system_id",
        "examination_year",
        "round_code",
        "quota_code",
        "category_code",
        "college_id",
        "course_id",
        "metric_type",
    )


def test_metric_type_enum_covers_every_pathway() -> None:
    column_type = Base.metadata.tables["admission_records"].c.metric_type.type
    assert isinstance(column_type, sa.Enum)
    assert column_type.native_enum is True
    assert {
        "TNEA_CUTOFF_MARK",
        "JEE_MAIN_PERCENTILE",
        "JEE_MAIN_RANK",
        "JOSAA_CLOSING_RANK",
        "SRMJEEE_RANK",
        "VITEEE_RANK",
        "NEET_AIR",
    } <= set(column_type.enums)


def test_verification_status_values() -> None:
    column_type = Base.metadata.tables["admission_records"].c.verification_status.type
    assert isinstance(column_type, sa.Enum)
    assert set(column_type.enums) == {
        "pending_review",
        "auto_verified",
        "approved",
        "rejected",
        "superseded",
    }


def test_user_role_values() -> None:
    column_type = Base.metadata.tables["users"].c.role.type
    assert isinstance(column_type, sa.Enum)
    assert set(column_type.enums) == {"student", "admin", "reviewer"}
