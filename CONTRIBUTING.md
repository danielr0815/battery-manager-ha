# Contributing to Battery Manager

Thanks for your interest! This is a Home Assistant **custom integration** (not a
PyPI package): Home Assistant loads it from `custom_components/`. New here? Read
**[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)** first — it maps the code and
explains the shorthand used throughout the comments and design docs.

By participating you agree to the [Code of Conduct](CODE_OF_CONDUCT.md).

## Project layout in one minute

- `custom_components/battery_manager/core/` — the **pure planner**. No Home
  Assistant imports, no side effects: frozen dataclasses in, frozen dataclasses
  out. Runs on any Python (incl. Windows).
- `custom_components/battery_manager/` (the rest) — the **Home Assistant layer**:
  coordinator, config flow, entities, consumption learning, the bundled card.
- `tests/core/` — tests for the pure core (no Home Assistant needed).
- `tests/ha/` — tests for the HA layer (need Home Assistant test helpers).

## Dev setup

Two ways — pick one:

**A. Devcontainer** (VS Code / GitHub Codespaces): reopen the repo in the
[devcontainer](.devcontainer/) — its `postCreateCommand` installs the locked
dev environment (and the recommended extensions) automatically. The
devcontainer is **verified in CI** (the `devcontainer` job builds it and runs
the full suite inside) and locally via the
[devcontainer CLI](https://github.com/devcontainers/cli)
(`devcontainer up --workspace-folder .`, then `devcontainer exec
--workspace-folder . uv run pytest tests`).

The container also includes Node.js and Chromium for the project-scoped
Playwright MCP server. Codex starts it headlessly inside the container and
stores its login profile under the ignored `.playwright-mcp/` directory. After
the first container build, restart the Codex extension once so it reloads
`.codex/config.toml`.

**B. Local with [uv](https://docs.astral.sh/uv/):**

```bash
uv sync --locked --group dev  # fails instead of silently rewriting a stale lock
```

`uv.lock` is the single source of truth for every dev-tool version — CI runs
the same `uv sync`, and Dependabot keeps the pins current. The interpreter
floor is Python 3.14.2 (`.python-version`), matching homeassistant's own
requirement since HA 2026.3.

There are no runtime dependencies to install — the integration is pure Python
and ships `requirements: []` in its manifest. The dev group is only for
running the tests and the linters. Use the locked uv environment for tests.
Installing the dev group directly with pip bypasses the Pillow security
override and restores the older version pinned by the HA test fixture.

## Running the tests — note the split

For quick development feedback on Linux or WSL run
`uv run --locked python -m scripts.test_plan --dev` after a coherent change.
Add `--rule BM-LAST-098` to include a specific contract alongside the Git diff.
Use `--dev --shadow` to inspect the exact selection or `--area grid-charge` to
run an area on its own. Check background results with `--status`. Use `--full`
for the complete local profiles on a stable revision. See the
[development workflow](docs/TESTKONZEPT.md#6-bedienung) for setup and limits.

Preview file-based checks for local changes with `uv run --locked python -m scripts.test_plan`.
To run a focused selection, add a path or `--rule BM-LAST-098` and `--run`.
Unknown inputs select all three check profiles, which require the
[local runner](docs/CODEX_FRAMEWORK.md). See the [test plan](docs/TESTKONZEPT.md).
The full local and CI checks still run both coverage suites. Their scheduling
plugin starts long-running modules early and preserves each module's case order.
The serial devcontainer run remains independent.

The suite is split because the Home Assistant test helpers do not install on
Windows:

```bash
# Core suite — pure Python, runs ANYWHERE (Windows included).
# The -p no:homeassistant flag disables the HA pytest plugin.
uv run pytest tests/core -p no:homeassistant

# Full suite incl. the HA layer — Linux, WSL or the devcontainer.
uv run pytest tests -n 4 --dist=loadscope --no-loadscope-reorder -p scripts.pytest_order

# Exact CI coverage gates: core 100 %, every HA module >= 95 %.
uv run pytest tests/core -p no:homeassistant \
    --cov=custom_components/battery_manager/core --cov-fail-under=100
uv run pytest tests -n 4 --dist=loadscope --no-loadscope-reorder -p scripts.pytest_order --cov --cov-report=json
uv run python scripts/check_module_coverage.py
```

The full HA suite also requires Node.js 22+ to verify real backend payloads
against the bundled cards. CI and the devcontainer provide it. Run the standalone
frontend checks on Linux or WSL with the locked development environment.
The sidebar scenario starts a disposable Home Assistant on loopback with
synthetic states and temporary credentials. It uses the HA frontend pinned
for this HA release and does not connect to your installation.

```bash
uv sync --locked --group dev
npm ci
npm run lint
npm run format:check
npm run check:bundle
npm test
npx playwright install chromium
npm run test:browser
```

Edit `frontend/`, then run `npm run build` and commit both sources and bundle.
The browser suite serves a local fixture; it does not access a live HA system.
The pure core suite needs only Python. On a machine without Home Assistant use
`uv sync --locked --only-group core-test` and `uv run --no-sync pytest tests/core
-p no:homeassistant`; CI proves this on Linux and Windows.

HA tests replace the coordinator's production five-second entity debounce with
an immediate yield in `tests/ha/conftest.py`; a dedicated mock-based test keeps
the production delay covered without adding real wall-clock sleeps. Four xdist
workers keep each module and its HA fixtures together while combining coverage.
CI additionally runs the suite serially inside the devcontainer to detect
cross-module state leakage in one HA/Python process.
Never make a test wait through a production-scale seconds/minutes delay: mock or
advance the clock and cover the configured delay separately. Polling in tests
must stop on an observed state/publication, not assume that a fixed millisecond
sleep gave a background task enough CPU time.

(Without uv, activate `.venv` and call `python -m pytest …` instead.)

On Windows, develop and test the planner core natively; run the HA-layer tests
under WSL (or let CI run them on your PR).

The test-to-requirement traceability and the rules against coverage-only tests
are documented in [docs/TEST_QUALITY_AUDIT.md](docs/TEST_QUALITY_AUDIT.md).

## Requirements and test evidence

Follow the [contract maintenance guide](docs/anforderungen/pflege.md) for
stable test IDs, expectation review and migration. With Python and Node
dependencies installed, run `uv run python -m scripts.requirements build`
to refresh the derived views and `uv run python -m scripts.requirements check`
for read-only validation. The [execution guide](docs/anforderungen/nachweise.md)
explains how to reconcile collected cases and their runner reports.

## Linting, formatting & type checking

CI enforces [ruff](https://docs.astral.sh/ruff/) (the project moved off
black/isort/flake8 — see the CHANGELOG). Dev versions are **minimums**
(`>=`) in `pyproject.toml`; the exact ones live in `uv.lock` — updates
arrive via Dependabot or `uv lock --upgrade`, reviewed in a PR (new ruff
releases have broken this CI before, so read the changelog on bumps). The
one exception is `pytest-homeassistant-custom-component`, which stays
fully pinned: it pins homeassistant exactly itself and thus leads the HA
coupling (the comment in `pyproject.toml` has the details). Before pushing:

```bash
uv run ruff check custom_components tests scripts
uv run ruff format --check .    # or `uv run ruff format .` to apply
```

Optional but recommended: `uvx pre-commit install` — the hooks in
`.pre-commit-config.yaml` run the locked ruff on every commit.

[mypy](https://mypy.readthedocs.io/) checks **every integration module**,
including the Home Assistant layer. New code must keep this gate clean; do not
hide a missing type contract with blanket exclusions or error suppressions.

```bash
uv run mypy
```

Match the style of the surrounding code, and comment the **why** for anything
non-obvious — the existing code documents intent (often the incident or review
that motivated a piece of logic), please keep that up.

## Golden snapshots (planner behaviour)

`tests/core/test_golden_topology.py` freezes the planner's output for a set of
scenarios (`tests/core/golden_topology.json`) so any behaviour change is caught.
If you **intentionally** change planner behaviour:

```bash
uv run python scripts/gen_golden.py     # regenerates the golden file
git diff tests/core/golden_topology.json
```

Review the diff carefully — a good change touches only the scenarios you expect,
and no scenario should import more grid energy without a documented reason.
Explain the diff in your PR.

## Versioning & releases

- Prepare the release by running the **Release validation and preparation**
  workflow from the default branch with the exact target commit and intended
  `vX.Y.Z` tag. It checks the tag against the target commit and reuses
  successful quality checks for that SHA and the same validation workflow.
  It waits for a matching push run in progress and runs the full suite when
  no matching validation exists. Publish the tag only after preparation passes.
- On publication, the workflow checks the actual tag commit and can reuse
  validation from the push or release preparation. Tag pushes do not trigger
  the general validation suite. A failed or timed-out push validation blocks
  preparation until the same commit has a successful run.
- HACS uses immutable release tags, not an undocumented moving branch SHA.
- For every user-visible change, bump
  `custom_components/battery_manager/manifest.json` **and** `pyproject.toml` to
  the same version, and move the entry from `[Unreleased]` to `[x.y.z]` in
  [CHANGELOG.md](CHANGELOG.md) (Keep a Changelog + SemVer). CI rejects a
  version mismatch.
- The device `sw_version` and the dashboard card version are derived from the
  manifest at runtime; they need no separate hand-maintained version.

### Local cleanup after a release

The last release step runs on the developer machine. Finish publication
validation and save the release evidence in `.codex-artifacts/` first.
Clean up only the repository being released. Get its root with
`git rev-parse --show-toplevel` and its registered checkouts with
`git worktree list --porcelain` from that root. Resolve candidate paths
before deletion and require them to stay inside the corresponding checkout.
Skip nested repositories, paths that resolve outside the checkout, and
shared caches. Membership in a common parent directory is insufficient.

1. Check `git status --short --branch`, `git worktree list --porcelain` and
   `uv run --locked python -m scripts.test_plan --status` for each affected
   checkout. Check for directly started tests and builds as well, and let
   active jobs finish before touching their files. Use `df -h <path>` for
   each affected filesystem and `du -sh` to estimate candidate sizes.
2. Remove confirmed, reproducible byproducts of the finished release, such as
   extra copies of the verified public source ZIP, temporary source snapshots,
   or unused test caches. Leave staged and unstaged changes and untracked
   work intact. Delete ignored files only after verifying they are
   reproducible and contain no local work or unique evidence. Keep check logs,
   coverage and identity evidence, release verification reports, and private
   input archives. A commit does not preserve ignored files.
3. Consider only obsolete worktrees registered to the release repository.
   Skip worktrees with staged, unstaged or untracked changes. Confirm that the
   commit is reachable from a published branch or tag and no process or open
   task still uses the checkout. Check ignored files separately. Save any
   needed ignored files, including evidence, in a durable location in the
   primary checkout and verify those copies. Use `git worktree remove <path>`
   without force only after those checks pass.
4. Keep the active development environment. Before destructive cleanup, confirm the
   exact paths unless their removal has already been authorized. Check disk
   space again and record what was removed, skipped and how much space was
   recovered in the local release notes.

## Submitting a PR

1. Branch from `main`.
2. Make the change with a test that proves it.
3. Run the core suite (and the full suite under Linux/WSL if you touched the HA
   layer), plus `ruff check`/`ruff format`.
4. Update the CHANGELOG and any affected docs.
5. Open the PR and fill in the template.

Small, focused PRs are easiest to review. If you're planning something large,
open an issue first to discuss the approach.

## Coding contracts

Follow [Coding Guidelines](docs/CODING_GUIDELINES.md), the current
[behavior contracts](docs/CURRENT_CONTRACTS.md), and the
[risk matrix](docs/TEST_MATRIX.md). Branch coverage is a supplementary CI artifact;
line coverage remains the independent 100 % core / 95 % per-module gate.
