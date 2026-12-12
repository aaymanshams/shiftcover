# AI_NOTES.md

This project was built with an AI coding tool (Claude Code). This file records places where the
tool got something wrong, how the mistake was caught, and how it was fixed. Entries are added as
they happen, not reconstructed afterwards.

## 1. Test helper broke on the DST day it was meant to test around

**What went wrong:** The overtime tests used a helper that booked 8-hour blocks starting at
local midnight across 2026-03-04 to 2026-03-08. The last block landed on Sunday 2026-03-08, the
US spring-forward day, so "00:00 to 05:00" was only 4 real hours. The helper meant to book 37h
but booked 36h, and `test_over_forty_hours_fails` failed.

**How it was caught:** The test failed on the first run. Reading the dates showed the block fell
on the DST night. The engine was right (it counts real elapsed hours); the test data was wrong.

**Fix:** Blocks now start at 08:00, so no block crosses 02:00 on a transition night. Separate,
explicit tests cover the DST cases on purpose (`test_fall_back_overnight_counts_real_hours`,
`test_spring_forward_overnight_counts_real_hours`).
