# Documentation

- [`migration-approach.md`](migration-approach.md) — proposed Gen 1 to Gen 2
  migration architecture, controls, verification strategy, and rollout plan.

- [`production-run.md`](production-run.md) — how long the production run takes,
  the batches and workers it needs, and the numbering settings for the window.

- [`quality-assessment/`](quality-assessment/README.md) — how the quality of the
  migrated data is assessed and signed off: strategy, sample check and
  acceptance test.

Generated reports, logs, local fixtures, and archives are intentionally
excluded from Git history, except the invented examples in
`quality-assessment/examples/`.
