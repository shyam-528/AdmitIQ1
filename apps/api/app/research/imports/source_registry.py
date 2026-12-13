"""Domain-suffix matching against the source registry.

The source registry (``data_sources.domain``) records the registrable domain an
official website belongs to, so a document served from one of its subdomains
(``www``, ``static``, ``counselling`` ...) is still attributable to that source.

Matching is deliberately strict: a host matches a registered domain only when
the host *is* the domain or *ends with a dot plus* the domain. The dot boundary
means ``nottneaonline.org``, ``evil-tneaonline.org`` and
``tneaonline.org.evil.test`` never match ``tneaonline.org`` even though each
contains the registered domain as a substring. When several registered domains
match, the longest one wins, so a more specific registration overrides its
parent.

Hosts are normalised before matching: lower-cased, trimmed and stripped of one
trailing dot (the absolute fully-qualified form). Only one dot is stripped, so
``example.org..`` does not silently become ``example.org``.

This module is pure: no database, network or clock access.
"""

from __future__ import annotations

from collections.abc import Iterable


def normalize_host(host: str) -> str:
    """Lower-case a host and strip one trailing dot."""
    normalized = host.strip().lower()
    if normalized.endswith("."):
        return normalized[:-1]
    return normalized


def domain_matches(host: str, domain: str) -> bool:
    """Whether ``host`` is ``domain`` or a dot-boundary subdomain of it."""
    normalized_host = normalize_host(host)
    normalized_domain = normalize_host(domain)
    if not normalized_host or not normalized_domain:
        return False
    if normalized_host == normalized_domain:
        return True
    return normalized_host.endswith("." + normalized_domain)


def longest_matching_domain(host: str, domains: Iterable[str]) -> str | None:
    """Return the longest registered domain matching ``host``, normalized.

    ``None`` means no registered domain matched. The returned value is the
    normalized form, so the caller can use it as a dictionary key.
    """
    best: str | None = None
    for domain in domains:
        normalized = normalize_host(domain)
        if not domain_matches(host, normalized):
            continue
        if best is None or len(normalized) > len(best):
            best = normalized
    return best
