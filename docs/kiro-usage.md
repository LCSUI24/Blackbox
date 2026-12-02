# Kiro usage log

Git has a single commit (2026-11-30, "Initial commit"), so dates below come
from that commit and from file modification times of the artifacts.

| Date | Activity | Artifact | Outcome |
|---|---|---|---|
| 2026-11-30 | Wrote the PRD and created the first spec, `capture-and-ingestion`, in requirements-first mode | `docs/PRD.md`, `.kiro/specs/capture-and-ingestion/` | Requirements, design and task list drafted |
| 2026-12-01 | Created steering docs: product, tech, structure, security, testing, ponytail (simplicity rules); UI skills added as manual-inclusion steering for later dashboard work | `.kiro/steering/*.md` | Every agent session picks up the same constraints |
| 2026-12-02 | Architecture review, then revised steering and the spec's requirements, design and tasks | `.kiro/steering/{product,tech,structure,security,testing}.md`, `.kiro/specs/capture-and-ingestion/{requirements,design,tasks}.md` | Separate replay orchestrator and sandbox, composite `project_id` keys, handled-5xx incident trigger, explicit safe-field schemas |
| 2026-12-02 | Executed tasks 1 to 15 through orchestrated sub-agents; each task wrote its own unit, property or integration tests before the checkpoint | `packages/`, `services/api/`, `examples/checkout-demo/`, `tests/` | 230 tests pass; mypy strict, ruff check and format clean |
| 2026-12-02 | Property test found that a NUL character in a payload or operation caused HTTP 500 (PostgreSQL rejects U+0000) | `services/api/api/schemas/events.py` | API now returns 422 `contains_nul`; the SDK drops string fields containing NUL and lists them in `missing_fields` |
| 2026-12-02 | SDK non-interference tests found that the middleware's trace setup was not guarded, so an SDK failure could break the request | `packages/blackbox-sdk/` | Trace setup wrapped; SDK failures are swallowed and counted |
| 2026-12-02 | Security test found that a bootstrap `IntegrityError` leaked the stored key hash in the error text | `services/api/api/bootstrap.py` | Error replaced by a fixed log message without the hash |
| 2026-12-02 | Final checkpoint: full suite, CI Hypothesis profile, Docker Compose smoke test of SDK → API → DB | `README.md`, this file | Normal checkout gives a complete trace and no incident; a posted handled-500 trace opens one `http_5xx` incident |

## Decisions

| Decision | Reason |
|---|---|
| SDK reads its config with the standard library, not `pydantic-settings` | Keeps the SDK's only runtime dependency `httpx` |
| Project keys hashed with SHA-256, not bcrypt | Keys are 256-bit random tokens; bcrypt targets low-entropy passwords and adds about 250 ms per batch |
| `ended_at` added to migration `0001` instead of a new migration | No deployment existed yet, so editing the first migration broke nothing |
| Separate test databases (`blackbox_test`, `blackbox_test_prop`, `blackbox_test_sec`) | Integration, property and security suites can run in parallel without truncating each other's tables |

## Open decisions

Model provider and key source, Coolify host, student eligibility.
