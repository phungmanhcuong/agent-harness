# Learning test: results

**Verdict: no clear effect.** Rule fixed in advance: see [../../PLAN.md](../../PLAN.md).

| Project | Test tasks without lessons | with lessons | with another project's lessons | Control without | Control with |
|---|---:|---:|---:|---:|---:|
| shop_cents | 100% | 100% | 100% | 100% | 100% |
| models_gen | 100% | 100% | 100% | 100% | 100% |
| changelog | 0% | 0% | 0% | 100% | 100% |
| utc_times | 100% | 50% | 100% | 100% | 100% |
| sorted_ids | 0% | 0% | 0% | 100% | 100% |
| i18n_keys | 100% | 100% | 100% | 100% | 100% |
| registry | 100% | 50% | 100% | 100% | 100% |
| no_mutation | 100% | 100% | 100% | 100% | 100% |
| lowercase_emails | 100% | 100% | 100% | 100% | 100% |
| audit_log | 100% | 100% | 100% | 100% | 100% |

- With minus without, per project: average -0.10, exact sign-flip p = 0.5000.
- With minus placebo, per project: average -0.10, p = 0.5000.
- Control tasks: lessons turned a pass into a fail in 0 projects and a fail into a pass in 0. Harm is flagged at 2 or more net: no.
- Runs counted: 100; runs made: 100 (0 rerun because the model could not be reached).
- Lessons shown per run in the with-lessons and placebo runs: 0 in 50 runs.
