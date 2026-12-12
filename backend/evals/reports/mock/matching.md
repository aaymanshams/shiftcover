# Matching

50 scenarios from seeded shifts (including overnight shifts, the 2026-03-08 DST change, and credentials that expire during the second week). Every caregiver in every scenario is checked against an independent oracle.

| Metric | Value |
|---|---|
| Caregiver checks | 2,000 |
| Hard-constraint violations (eligible but breaks a rule) | 0 |
| Wrongly excluded (oracle finds no rule broken) | 0 |
| Excluded, but for different reasons than the oracle | 0 |
| Top choice = scheduler pick (37 scenarios) | 73.0% |
| Scheduler pick in engine's top 3 | 97.3% |
| Both agree nobody is eligible (13 scenarios) | 100.0% |

The scheduler pick is a written rule of thumb (preferred caregiver, then someone who knows the client, then the closest person not already near 40 hours), not real scheduler data. See `build_matching.py`.
