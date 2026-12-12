# Eval summary (mock, mock-rules-v1)

| Metric | Result |
|---|---|
| Intent accuracy (120 labelled messages) | 75.8% |
| Exact match (intents, shifts, times) | 71.7% |
| Parse latency p50 / p95 | 0.1 / 0.1 ms |
| Hard-constraint violations (50 scenarios, 2,000 checks) | 0 |
| Top choice = scheduler pick / in top 3 | 73.0% / 97.3% |
| Fill rate, agent vs baseline (200 callouts) | 48.5% vs 40.0% |
| Fill rate when anyone is eligible, agent vs baseline | 62.6% vs 51.6% |
| Median time to fill, agent vs baseline | 6 vs 22 min |
| Escalation rate, agent vs baseline | 51.5% vs 60.0% |
| Messages to caregivers per fill, agent vs baseline | 11.3 vs 11.8 |
| Safety checks passed | 16 / 16 |
