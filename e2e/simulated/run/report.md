# Organic electrode screening

Stage: complete
Accepted DFT labels: 12
Submission attempts: 12
Rejected attempts: 0
Algorithms: ridge, tanimoto_krr, random_forest, extra_trees
Active learning sizes: initial_samples=10, batch_size=2, max_rounds=2 (initial policy=auto_from_candidate_count, batch policy=auto_from_candidate_count)
Failure policy: global_shared_infeasible
Global cost: unique molecules attempted=12, unique attempts=12, accepted=12, failed=0, retried molecules=0

Shared feasible-domain condition: branches keep branch-local predictions and accepted-label training sets, but share deduplicated DFT attempts and the global terminal-failure (infeasible) set.
Finite AB models with NH/CH caps. Orbital gap is not a polymer band gap or measured electrode performance.
Frequency minima have not been verified. Predictions and measured labels are stored separately.

| ID | DFT gap (eV) |
| --- | --- |
| M-e3abd0dcfbe340a11fec | 1.095276 |
| M-fca6dd06427f7d315225 | 1.162262 |
| M-41f4a1a0802e653840ce | 1.212784 |
| M-c8713221ed48f10cfcba | 1.415665 |
| M-e9f6ce18402dde6d3f65 | 1.690094 |
| M-2bc0c26c501f9974467f | 1.701615 |
| M-007842dd69ef5212afba | 1.753830 |
| M-1f17420acc0b61258273 | 1.772202 |
| M-eef0b347c1452dafd41c | 1.812012 |
| M-bea6f14ac78f44696d4e | 1.821671 |
| M-3632e7edc34dac18fc27 | 1.909973 |
| M-911ef1dc6415271442d2 | 1.986771 |

## Branch cost accounting

| Algorithm | Logical queries | Accepted owned | Failed owned | Shared successful labels |
| --- | --- | --- | --- | --- |
| ridge | 12 | 12 | 0 | 2 |
| tanimoto_krr | 12 | 12 | 0 | 2 |
| random_forest | 12 | 12 | 0 | 2 |
| extra_trees | 12 | 12 | 0 | 2 |

## Active learning rounds

| Algorithm | Round | Selected IDs (predicted gap eV) | Accepted | MAE (eV) | Lowest accepted gap (eV) |
| --- | --- | --- | --- | --- | --- |
| ridge | 1 | M-e9f6ce18402dde6d3f65 (1.5853), M-c8713221ed48f10cfcba (1.5945) | 2 | 0.1418 | 1.4157 |
| tanimoto_krr | 1 | M-e9f6ce18402dde6d3f65 (1.6871), M-c8713221ed48f10cfcba (1.6950) | 2 | 0.1412 | 1.4157 |
| random_forest | 1 | M-e9f6ce18402dde6d3f65 (1.6517), M-c8713221ed48f10cfcba (1.6893) | 2 | 0.1560 | 1.4157 |
| extra_trees | 1 | M-c8713221ed48f10cfcba (1.6810), M-e9f6ce18402dde6d3f65 (1.6874) | 2 | 0.1340 | 1.4157 |

Final per-branch retraining artifacts: `branches/<algorithm>/final/{metrics,predictions,training-labels}.json`.
