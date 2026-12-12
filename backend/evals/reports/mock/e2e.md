# End to end: 200 simulated callouts (mock, mock-rules-v1)

Agent: waves of 3 every 15 minutes, best score first, first valid yes wins. Baseline: one caregiver at a time in seniority order, 10 minutes per attempt. Same hard constraints, same simulated caregivers, same deadline (escalate 60 minutes before the shift). VIP shifts excluded.

| Metric | agent | baseline |
|---|---|---|
| Fill rate (before the shift starts) | 48.5% | 40.0% |
| Fill rate when at least one caregiver is eligible | 62.6% | 51.6% |
| Median time to fill | 6 min | 22 min |
| 90th percentile time to fill | 18 min | 54 min |
| Escalation rate | 51.5% | 60.0% |
| Offers sent per fill | 5.35 | 5.70 |
| Messages to caregivers per fill | 11.32 | 11.75 |

Escalation reasons: agent: deadline 11, exhausted 47, no_candidates 45; baseline: deadline 26, exhausted 49, no_candidates 45

Run time: 199.8 s.
