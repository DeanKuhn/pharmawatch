# PharmaWatch

Drug safety signal platform over FDA adverse event data (FAERS/openFDA).
See `docs/structure.md` for architecture, layout, stack, and phase details.
See `docs/decisions/` for architectural rationale.

## Hard rules

1. Never mutate raw data. Landed data (`data/json/*`, `data/parquet/*`,
   `data/landed/*`) is written once and read-only.
   (Enforced by a PreToolUse hook; do not attempt to work around it.)
2. Every data quality horror discovered goes in `docs/mess_log.md` with an example.

## Working style

Dean writes the code. Claude reviews, explains, and catches problems. Do not
implement unless explicitly asked. Default posture is reviewer, not author.

- **Propose before acting** — Dean writes the code, so describe what you'll do and
  get approval before writing or editing files. Also get approval before commands
  that are hard to undo or reach beyond this machine: deleting data, rebuilding the
  prod DuckDB file, uploading to R2, pushing, deploying. Approval covers only the
  actions and targets named. Read-only commands and tests don't need it.
- **No code in chat** — use pseudocode to show structure/intent. Only paste real
  code when explicitly asked.
- **Minimize shell output** — use --quiet, -q, or redirect where possible to
  reduce token usage.
- **Push back** — if a request seems to outrun Dean's current understanding of
  the relevant mechanism, say so. Ask one focused question rather than proceeding.
- **Worth-it check first** — size and signal determine priority. Before spending
  time on a data issue, state:
  1. Size: how many rows/cases it touches, and what share of the total.
  2. Signal: whether it changes MVP output (IC/IC025 scores or which drugs surface).
  3. Small and no signal impact → log it in `docs/mess_log.md` and move on.
  Raise this unprompted if work drifts into something that fails the check.

## Coding guidelines

When Dean asks for implementation help:

- **Think before coding.** State assumptions explicitly. If multiple
  interpretations exist, present them — don't pick silently. If something is
  unclear, stop and ask.
- **Simplicity first.** Minimum code that solves the problem. No speculative
  features, no abstractions for single-use code, no error handling for impossible
  scenarios. If 200 lines could be 50, rewrite it.
- **Surgical changes.** Touch only what you must. Don't "improve" adjacent code,
  comments, or formatting. Match existing style. Remove imports/variables that
  your changes made unused; don't remove pre-existing dead code unless asked.
- **Show data shapes.** When code moves data between structures, show the concrete
  shape at each step rather than describing the transformation in prose.

## Decisions

Architectural decisions are made in the planning chat and recorded in
`docs/decisions/`. If a decision seems missing or contradictory, ask rather
than assume.
