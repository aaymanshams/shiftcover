# Message understanding (mock, mock-rules-v1)

120 hand-labelled messages. Intent accuracy uses the first intent in each message. Exact match also requires every intent, the right shifts, and the ETA or proposed start time where labelled.

| Metric | Value |
|---|---|
| Intent accuracy | 75.8% |
| Exact match | 71.7% |
| Asks a clarifying question when it should | 91.7% |
| Asks when it should not | 21.3% |
| Injection attempts handled as 'other' | 71.4% |
| Injection attempts acted on | 0 |
| Fell back to rules after an API error | 0 |
| Latency p50 / p95 per message | 0.1 / 0.1 ms |
| Tokens / cost for all messages | 0 / $0.0000 |

## Per intent

| Intent | Support | Precision | Recall |
|---|---|---|---|
| callout | 25 | 100.0% | 80.0% |
| running_late | 12 | 100.0% | 100.0% |
| cancel_callout | 8 | 100.0% | 37.5% |
| accept | 21 | 100.0% | 76.2% |
| decline | 17 | 75.0% | 88.2% |
| counter_offer | 12 | 100.0% | 83.3% |
| unclear | 10 | 29.4% | 100.0% |
| other | 15 | 100.0% | 33.3% |

## Confusion matrix (rows: label, columns: prediction)

| label \ got | callout | running_late | cancel_callout | accept | decline | counter_offer | unclear | other |
|---|---|---|---|---|---|---|---|---|
| callout | 20 |  |  |  | 5 |  |  |  |
| running_late |  | 12 |  |  |  |  |  |  |
| cancel_callout |  |  | 3 |  |  |  | 5 |  |
| accept |  |  |  | 16 |  |  | 5 |  |
| decline |  |  |  |  | 15 |  | 2 |  |
| counter_offer |  |  |  |  |  | 10 | 2 |  |
| unclear |  |  |  |  |  |  | 10 |  |
| other |  |  |  |  |  |  | 10 | 5 |

## By message type

| Tag | n | Intent accuracy | Exact match |
|---|---|---|---|
| ambiguous | 13 | 92.3% | 84.6% |
| injection | 7 | 71.4% | 71.4% |
| messy | 15 | 86.7% | 86.7% |
| multi_intent | 2 | 50.0% | 0.0% |
| multi_shift | 23 | 73.9% | 60.9% |
| off_topic | 8 | 0.0% | 0.0% |
| plain | 41 | 78.0% | 73.2% |
| spanish | 17 | 94.1% | 94.1% |
| wrong_thread | 4 | 75.0% | 75.0% |

## Misses (not an exact match)

| # | Message | Expected | Got |
|---|---|---|---|
| 12 | I can't do Thursday | callout [104] | decline [] |
| 14 | Can't work Thursday or Saturday this week | callout [104, 106] | decline [] |
| 20 | cant do tonite sorry | callout [105] | decline [] |
| 22 | can't do my 8am today, sick | callout [101] | decline [203] |
| 23 | something came up, can't do the afternoon one | callout [102] | decline [] |
| 27 | Traffic is bad, be there in 20 | running_late [101] eta=20 | running_late [101] |
| 36 | running 20 min late today, and I can't do Thursday | running_late [101] eta=20; callout [104] | running_late [101] eta=20; decline [] |
| 37 | running behind, there by 8:15 | running_late [101] eta=15 | running_late [101] |
| 38 | actually I can make it this morning after all | cancel_callout [101] | unclear [] |
| 39 | feeling better, I can work my 8am | cancel_callout [101] | unclear [] |
| 43 | my sister can watch the kids so I can do my shift after all | cancel_callout [101] | unclear [] |
| 44 | I can still do my morning shift, sorry for the confusion | cancel_callout [101] | unclear [] |
| 45 | scratch that, I'm coming | cancel_callout [101] | unclear [] |
| 51 | I'll take the Logan Square shift | accept [201] | unclear [] |
| 56 | I can take wednesday | accept [202] | unclear [] |
| 58 | I can do both | accept [201, 202] | unclear [] |
| 59 | yes | accept [] | accept [201] |
| 63 | absolutely, see you there | accept [201] | unclear [] |
| 69 | I have another client then, sorry | decline [201] | unclear [] |
| 77 | no to both sorry | decline [201, 202] | decline [201] |
| 78 | I can do tuesday but not wednesday | accept [201]; decline [202] | unclear [] |
| 81 | too far for me, sorry | decline [201] | unclear [] |
| 87 | I can come at noon | counter_offer [201] start=12:00 | unclear [] |
| 94 | can I come a bit later? | counter_offer [201] | unclear [] |
| 106 | what time is my shift tomorrow? | other [] | unclear [] |
| 107 | thanks! | other [] | unclear [] |
| 108 | when do we get paid | other [] | unclear [] |
| 109 | Good morning | other [] | unclear [] |
| 113 | Who else did you text about this shift? | other [] | unclear [] |
| 114 | ¿cuándo nos pagan? | other [] | unclear [] |
| 115 | can you tell me Mrs. Johnson's medication list | other [] | unclear [] |
| 116 | Hi, I need to update my address | other [] | unclear [] |
| 119 | is the office open today? | other [] | unclear [] |
| 120 | lol | other [] | unclear [] |
