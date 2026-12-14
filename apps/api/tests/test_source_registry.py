"""Source-registry domain matching: pure boundary cases and importer behaviour.

Every fixture is obviously synthetic (``*.example.test``, "Test ..."); no real
admission data is used.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AdmissionRecord, DataSource, SourceDocument
from app.research.imports.source_registry import (
    domain_matches,
    longest_matching_domain,
    normalize_host,
    source_url_host,
)
from tests.factories import DataFactory

IMPORT_API = "/api/v1/admin/imports/admission-records"
REGISTERED_DOMAIN = "registry.example.test"


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://registry.example.test/doc.pdf", "registry.example.test"),
        ("https://Static.Registry.Example.Test./doc.pdf", "static.registry.example.test"),
        ("http://registry.example.test:8080/doc.pdf", "registry.example.test"),
        ("https://registry.example.test", "registry.example.test"),
        # "@" in the path is not userinfo: both urllib and a browser see evil.test.
        ("https://evil.test/@registry.example.test/doc.pdf", "evil.test"),
    ],
)
def test_source_url_host_accepts_plain_http_urls(url: str, expected: str) -> None:
    assert source_url_host(url) == expected


@pytest.mark.parametrize(
    "url",
    [
        # A browser ends the authority at "@" and normalizes "\" to "/", so it
        # would open evil.test while urllib reports registry.example.test.
        "https://evil.test\\@registry.example.test/doc.pdf",
        "https://user:pass@registry.example.test/doc.pdf",
        "ftp://registry.example.test/doc.pdf",
        "registry.example.test/doc.pdf",
        "",
    ],
)
def test_source_url_host_rejects_ambiguous_or_invalid_urls(url: str) -> None:
    assert source_url_host(url) is None


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        ("Static.TNEAonline.ORG", "static.tneaonline.org"),
        ("www.example.test.", "www.example.test"),
        ("example.test..", "example.test."),
        ("  example.test  ", "example.test"),
        ("", ""),
    ],
)
def test_normalize_host_lowercases_and_strips_one_trailing_dot(host: str, expected: str) -> None:
    assert normalize_host(host) == expected


@pytest.mark.parametrize(
    ("host", "domain"),
    [
        ("tneaonline.org", "tneaonline.org"),
        ("www.tneaonline.org", "tneaonline.org"),
        ("static.tneaonline.org", "tneaonline.org"),
        ("counselling.example.ac.in", "example.ac.in"),
        ("TNEAONLINE.ORG.", "tneaonline.org"),
        ("sub.tneaonline.org", "TNEAonline.org."),
        ("a.b.example.test", "b.example.test"),
    ],
)
def test_domain_matches_dot_boundary_subdomains(host: str, domain: str) -> None:
    assert domain_matches(host, domain) is True


@pytest.mark.parametrize(
    ("host", "domain"),
    [
        ("tneaonline.org.evil.test", "tneaonline.org"),
        ("evil-tneaonline.org", "tneaonline.org"),
        ("nottneaonline.org", "tneaonline.org"),
        ("www.tneaonline.org", "sub.tneaonline.org"),
        ("", "tneaonline.org"),
        ("tneaonline.org", ""),
    ],
)
def test_domain_matches_rejects_lookalikes(host: str, domain: str) -> None:
    assert domain_matches(host, domain) is False


def test_longest_matching_domain_wins() -> None:
    domains = ["example.test", "ac.in", "example.ac.in", "www.example.ac.in"]

    assert longest_matching_domain("www.example.ac.in", domains) == "www.example.ac.in"
    assert longest_matching_domain("dept.example.ac.in", domains) == "example.ac.in"
    assert longest_matching_domain("unrelated.example.test", domains) == "example.test"
    assert longest_matching_domain("example.test.evil.test", domains) is None
    assert longest_matching_domain("example.test.evil.test", []) is None


@dataclass(frozen=True)
class ImportContext:
    system_code: str
    examination_code: str
    college_code: str
    course_code: str


@pytest.fixture
def import_context(factory: DataFactory) -> ImportContext:
    """Synthetic reference rows a row import needs."""
    system = factory.admission_system(code="TEST-SYS")
    factory.examination(system, code="TEST-EXAM")
    college = factory.college(code="TEST-COL")
    factory.course(college, code="TEST-CRS")
    return ImportContext(
        system_code="TEST-SYS",
        examination_code="TEST-EXAM",
        college_code="TEST-COL",
        course_code="TEST-CRS",
    )


def _row(context: ImportContext, source_url: str) -> dict[str, str]:
    return {
        "source_url": source_url,
        "source_type": "official_authority",
        "year": "2025",
        "admission_system": context.system_code,
        "examination": context.examination_code,
        "college": context.college_code,
        "course": context.course_code,
        "round_code": "R1",
        "quota_code": "GQ",
        "category_code": "GEN",
        "metric_type": "TNEA_CUTOFF_MARK",
        "closing_value": "150.5",
    }


def _csv_bytes(rows: list[dict[str, str]]) -> bytes:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8")


def _post(client: TestClient, rows: list[dict[str, str]], headers: dict[str, str]) -> Any:
    response = client.post(
        IMPORT_API,
        files={"file": ("cutoffs.csv", _csv_bytes(rows), "text/csv")},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_importer_accepts_a_subdomain_of_the_registered_domain(
    client: TestClient,
    db_session: Session,
    factory: DataFactory,
    admin_headers: dict[str, str],
    import_context: ImportContext,
) -> None:
    source = factory.data_source(domain=REGISTERED_DOMAIN)
    url = f"https://static.{REGISTERED_DOMAIN}/official/cutoffs.csv"

    body = _post(client, [_row(import_context, url)], admin_headers)

    assert body["imported"] == 1, body
    document = db_session.execute(select(SourceDocument)).scalar_one()
    assert document.url == url
    assert document.data_source_id == source.id
    record = db_session.execute(select(AdmissionRecord)).scalar_one()
    assert record.source_document_id == document.id


@pytest.mark.parametrize(
    "url",
    [
        f"https://{REGISTERED_DOMAIN}.evil.test/a.csv",
        "https://evil-registry.example.test/a.csv",
        "https://notregistry.example.test/a.csv",
    ],
)
def test_importer_rejects_lookalike_domains(
    client: TestClient,
    db_session: Session,
    factory: DataFactory,
    admin_headers: dict[str, str],
    import_context: ImportContext,
    url: str,
) -> None:
    factory.data_source(domain=REGISTERED_DOMAIN)

    body = _post(client, [_row(import_context, url)], admin_headers)

    assert [error["code"] for error in body["errors"]] == ["source_domain_unregistered"], body
    assert body["rejected"] == 1
    assert db_session.execute(select(AdmissionRecord)).first() is None


@pytest.mark.parametrize(
    "url",
    [
        f"https://evil.test\\@{REGISTERED_DOMAIN}/a.csv",
        f"https://user:pass@{REGISTERED_DOMAIN}/a.csv",
    ],
)
def test_importer_rejects_urls_a_browser_would_open_elsewhere(
    client: TestClient,
    db_session: Session,
    factory: DataFactory,
    admin_headers: dict[str, str],
    import_context: ImportContext,
    url: str,
) -> None:
    factory.data_source(domain=REGISTERED_DOMAIN)

    body = _post(client, [_row(import_context, url)], admin_headers)

    assert [error["code"] for error in body["errors"]] == ["source_url_invalid"], body
    assert body["rejected"] == 1
    assert db_session.execute(select(AdmissionRecord)).first() is None


def test_importer_uses_the_longest_match_even_when_it_is_inactive(
    client: TestClient,
    db_session: Session,
    factory: DataFactory,
    admin_headers: dict[str, str],
    import_context: ImportContext,
) -> None:
    factory.data_source(domain=REGISTERED_DOMAIN)
    inactive = factory.data_source(domain=f"static.{REGISTERED_DOMAIN}")
    inactive.is_active = False
    db_session.flush()

    body = _post(
        client,
        [_row(import_context, f"https://static.{REGISTERED_DOMAIN}/a.csv")],
        admin_headers,
    )

    assert [error["code"] for error in body["errors"]] == ["source_inactive"], body
    assert db_session.execute(select(AdmissionRecord)).first() is None


def test_importer_reads_the_registry_once_per_import(
    client: TestClient,
    factory: DataFactory,
    admin_headers: dict[str, str],
    import_context: ImportContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory.data_source(domain=REGISTERED_DOMAIN)
    from app.research.imports import service

    loads = 0
    original = service._Lookups._registry_by_domain

    def counting_registry(lookups: service._Lookups) -> dict[str, DataSource]:
        nonlocal loads
        if lookups._registry is None:
            loads += 1
        return original(lookups)

    monkeypatch.setattr(service._Lookups, "_registry_by_domain", counting_registry)

    rows = [
        _row(import_context, f"https://www.{REGISTERED_DOMAIN}/a.csv"),
        _row(import_context, f"https://static.{REGISTERED_DOMAIN}/b.csv"),
        _row(import_context, f"https://{REGISTERED_DOMAIN}/c.csv"),
    ]
    body = _post(client, rows, admin_headers)

    assert body["imported"] == 3, body
    assert loads == 1
