# AI Agent Repository Instructions

## Branch and MR workflow for AI agents

Before starting any new audit, feature, or bug-fix task, check that all open merge requests/pull requests in this repository are merged or explicitly blocked by the user. If none are open, create a fresh branch from the repository's default branch (`main`, or `master` for Forge) with a descriptive name matching the work, such as `audit/feature-gap-review`, `fix/release-ruff`, or `docs/ai-agent-branch-workflow`.

Never push follow-up work to an already-merged feature branch; that hides changes from review and MR visibility. For cross-repository work, use the same descriptive branch name in each affected repository where possible, open a separate MR/PR for every repository, and include the audit scope plus verification evidence in each description.

These instructions apply to all AI-assisted changes in `jarvis-core`.

## Core release rule

Every change that affects public behavior, public APIs, runtime semantics, packaging, or user-facing documentation MUST include the corresponding release metadata in the same pull request.

For a release-worthy change:

1. Determine the next semantic version before implementation.
2. Update `pyproject.toml` to that version.
3. Add a matching top-level entry to `CHANGELOG.md`.
4. Update `README.md` when public behavior, installation, API surface, architecture, or examples change. The README is also the PyPI long description.
5. Update relevant files under `docs/` when architecture, contracts, or operational/release behavior changes.
6. Add or update tests for behavior changes.
7. Verify that the package version, changelog version, README current-release version, and PR description agree.

Do not merge a release-worthy Core change with stale version or documentation metadata.

## Versioning

- Follow the repository's pre-1.0 semantic-versioning policy.
- Patch releases are for compatible fixes or documentation-only changes that do not alter the public contract.
- Minor releases are required for new public capabilities or public-contract changes while the package is pre-1.0.
- Published versions are immutable; consumers must use a released PyPI version.

## Architecture boundary

`jarvis-core` is provider-neutral and dependency-free at runtime. Keep reusable contracts, policies, algorithms, accounting, calibration, evaluation primitives, and execution semantics here. Do not add provider SDKs, credentials, persistence backends, CLI/UI behavior, deployment code, or product-specific orchestration.

For empirical routing/calibration:

- Core owns the observation contract and calibration algorithm.
- AI Stack owns model execution, telemetry collection, persistence, and adapters into Core observations.
- Jarvis owns real workload definitions and task-level evaluation.

The intended production topology has independent sibling consumers:

`Jarvis CLI -> jarvis-inference -> model backend`

`AI Stack (optional remote control plane) -> jarvis-inference -> model backend`

Jarvis and AI Stack may both consume the published Core package, but neither application may depend on the other's internal modules. Core must never depend on either downstream application, the inference gateway, a provider SDK, or deployment infrastructure. Jarvis owns local agent orchestration and task-level evaluation; AI Stack owns its server-side orchestration, persistence and telemetry; `jarvis-inference` owns model execution and bounded scheduling.

## Required validation

Before opening or updating a PR, run the repository validation commands in `CONTRIBUTING.md`, including formatting, linting, type checks, tests, build, and package metadata validation.


## Local pre-commit/pre-push gate (required)

Before any commit or push, run local checks and do not push if they fail:

- `ruff format --check src tests`
- `ruff check src tests --select E9,F63,F7,F82`
- `mypy src`
- `pytest -q --cov=jarvis_core --cov-fail-under=85`
- `python scripts/check_release_consistency.py` (if present)

Also run any repo-specific CI parity checks affected by your change. CI must be expected green before push.
