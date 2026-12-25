# Organic electrode screening

Stage: complete
Accepted DFT labels: 11
Submission attempts: 12
Rejected attempts: 1
Algorithms: ridge, tanimoto_krr, random_forest, extra_trees
Active learning sizes: initial_samples=10, batch_size=2, max_rounds=1 (initial policy=auto_from_candidate_count, batch policy=auto_from_candidate_count)
Failure policy: global_shared_infeasible
Global cost: unique molecules attempted=11, unique attempts=12, accepted=11, failed=0, retried molecules=1

Shared feasible-domain condition: branches keep branch-local predictions and accepted-label training sets, but share deduplicated DFT attempts and the global terminal-failure (infeasible) set.
Finite AB models with NH/CH caps. Orbital gap is not a polymer band gap or measured electrode performance.
Frequency minima have not been verified. Predictions and measured labels are stored separately.

| ID | DFT gap (eV) |
| --- | --- |
| M-0045db755619647ace83 | 11.630691 |
| M-9eefe44e9434ee878c6b | 11.670147 |
| M-affa149f661229f5865c | 11.840218 |
| M-ac2fdfc6c0e24732e75e | 11.851103 |
| M-51b90b9d201a017df13d | 11.894369 |
| M-008bed536c6fcc1e813f | 11.923213 |
| M-53bcc7b6fb25c7fe6cd2 | 12.049474 |
| M-fb18e1c93ebda1b24cd8 | 14.222031 |
| M-865c2c963108f066ff0f | 14.258494 |
| M-1d6f476a695fd89535c3 | 14.295502 |
| M-17323aff94fd9368db5b | 14.380946 |

## Branch cost accounting

| Algorithm | Logical queries | Accepted owned | Failed owned | Shared successful labels |
| --- | --- | --- | --- | --- |
| ridge | 11 | 11 | 0 | 1 |
| tanimoto_krr | 11 | 11 | 0 | 1 |
| random_forest | 11 | 11 | 0 | 1 |
| extra_trees | 11 | 11 | 0 | 1 |

## Active learning rounds

| Algorithm | Round | Selected IDs (predicted gap eV) | Accepted | MAE (eV) | Lowest accepted gap (eV) |
| --- | --- | --- | --- | --- | --- |
| ridge | 1 | M-fb18e1c93ebda1b24cd8 (13.9782) | 1 | 0.2439 | 14.2220 |
| tanimoto_krr | 1 | M-fb18e1c93ebda1b24cd8 (9.4320) | 1 | 4.7900 | 14.2220 |
| random_forest | 1 | M-fb18e1c93ebda1b24cd8 (13.8910) | 1 | 0.3310 | 14.2220 |
| extra_trees | 1 | M-fb18e1c93ebda1b24cd8 (14.2678) | 1 | 0.0458 | 14.2220 |

Final per-branch retraining artifacts: `branches/<algorithm>/final/{metrics,predictions,training-labels}.json`.

## Rejected attempts

| ID | Attempt | Reason |
| --- | --- | --- |
| M-51b90b9d201a017df13d | 1 | opt_step_limit |
