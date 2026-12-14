# ADR 0007: Source-registry domain-suffix matching

- Status: Accepted
- Date: 2026-12-13
- Deciders: Product owner, engineering coordinator

## Context

The source registry (`data_sources.domain`) records the official website a
document belongs to, for example `tneaonline.org`. Official documents, though,
are commonly served from subdomains such as `www.tneaonline.org` or
`static.tneaonline.org`. The admission-record importer compared the URL
hostname with `data_sources.domain` for an exact match, so those subdomains were
rejected as unregistered even when the registrable domain was registered. The
college and course importer needs the same registry lookup next, so the policy
had to be defined once and shared.

The risk a suffix rule introduces is lookalike hosts: `tneaonline.org.evil.test`,
`evil-tneaonline.org` and `nottneaonline.org` all contain the registered domain
as a substring, and trusting any of them would launder an untrusted source into
the registry.

## Decision

- Normalise a host before matching: trim, lower-case and strip **one** trailing
  dot (the absolute fully-qualified form). Only one dot is removed, so
  `example.org..` stays distinct.
- A host matches a registered domain when it equals the domain, or when it ends
  with `"." + domain`. The dot boundary is mandatory.
- When several registered domains match, the **longest** one wins. A more
  specific registration (`static.tneaonline.org`) therefore overrides its parent
  (`tneaonline.org`).
- The existing rejections stay unchanged and apply to the longest match: an
  unregistered host, an inactive source, or a `source_type` that disagrees with
  the registry are still rejected. An inactive specific match is not rescued by
  an active parent registration.
- The source URL must be unambiguous: its host is taken only from an absolute
  http(s) URL without userinfo (`user:pass@`) and without backslashes. Browsers
  normalize `\` to `/` and end the authority at `@`, so
  `https://evil.test\@tneaonline.org` would be attributed to `tneaonline.org`
  by `urllib` but opened on `evil.test` by a browser. Such URLs are rejected
  with `source_url_invalid`; the helper is `source_url_host`.
- The source document keeps the **exact** URL from the upload. Only the registry
  lookup changes; the response and stored provenance are not rewritten.
- The pure matching helpers live in
  `app/research/imports/source_registry.py` and are shared by every importer
  (admission records now, colleges and courses later). The importer loads the
  registry once per import and matches every host in memory.

## Security boundary

- Matching is on the dot boundary, never on a plain substring or arbitrary
  suffix. `nottneaonline.org` does not end with `.tneaonline.org`, so it fails.
- The host is parsed only from URLs whose meaning is the same in a browser and in
  `urllib` (no userinfo, no backslashes), so a stored citation link cannot point
  at a different host than the one attributed to the source.
- A registered domain never matches a longer, unrelated host that merely starts
  with the same characters (`evil-tneaonline.org`) or continues after it
  (`tneaonline.org.evil.test`).
- The registry itself remains the trust decision: only an admin can add a
  domain, and adding a lookalike would require an explicit admin action, not a
  crafted URL.
- `source_type`, `reliability_tier` and the crawl policy continue to come from
  the registry row (tier 1/2 only can publish), never from the uploaded file.

## Consequences

- Documents on any subdomain of a registered official site import without an
  extra registry row, which matches how government and institution portals are
  actually hosted.
- A subdomain that must behave differently (for example a secondary site) can be
  registered as its own row; the longest-match rule applies its settings.
- Inactive and mistyped sources fail with the existing stable row codes
  (`source_domain_unregistered`, `source_inactive`, `source_type_mismatch`).
- No database migration is required.
- Tests cover the pure boundary cases and an end-to-end import from a subdomain
  plus a rejected lookalike.

## Alternatives considered

- Keep exact-host matching and register every subdomain separately: accurate but
  operationally fragile, because new portals and static CDNs appear without
  notice and every variant would need an admin action before an import can run.
- Strip all subdomains and match the registrable domain: simpler, but it would
  also match unrelated same-suffix hosts and hides which site actually served
  the document.
- Plain `endswith(domain)`: rejected because `nottneaonline.org` would match.
