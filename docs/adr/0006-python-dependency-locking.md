# ADR 0006: Python dependency locking

- Status: Accepted
- Date: 2026-12-13
- Deciders: Product owner, engineering coordinator

## Context

`apps/api/pyproject.toml` declared only lower bounds (`fastapi>=0.115`,
`sqlalchemy>=2.0`, and so on). A fresh install could therefore pick different
versions from one day to the next, and the Docker image could differ from the
versions tested in CI. The web app already has `pnpm-lock.yaml`; the API had no
equivalent.

## Decision

- Keep one committed lockfile at `apps/api/requirements.lock`, generated with
  uv's universal resolver for Python 3.12:
  `uv pip compile pyproject.toml --extra dev --python-version 3.12 --universal -o requirements.lock`.
- The file includes the runtime and development dependency sets. It is used as
  a pip constraints file (`pip install -c requirements.lock ...`), so pip still
  installs only the extras requested but cannot resolve a different version.
- CI and both API Dockerfile branches install through the lockfile. uv itself is
  only needed to regenerate the file, not to build or run the application.
- Regenerate and commit the lockfile whenever `pyproject.toml` changes.

## Consequences

- Windows and Linux installs resolve to the same pins; the lockfile carries
  environment markers for platform-specific packages.
- A stale lockfile is not detected automatically yet; review it in dependency
  pull requests and regenerate deliberately.
- Adding a new dependency requires two files to change: `pyproject.toml` and
  `requirements.lock`.

## Alternatives considered

- `pip freeze` in a virtual environment: not reproducible from the declared
  dependency set and includes arbitrary local state.
- Two lockfiles (runtime and development): more files and a risk of the two
  resolving different versions; one universal lock is simpler.
- Adopting uv for installs as well: faster, but it would change the Docker,
  CI and developer workflow beyond the reproducibility fix needed here.
