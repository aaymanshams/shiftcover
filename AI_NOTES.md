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

## 2. Scripted edits that silently did nothing

**What went wrong:** Several small edits were made with a Python snippet doing
`text.replace(old, new)`. After `ruff format` had reflowed the target lines, the `old` string no
longer matched, `replace` changed nothing, and no error was raised. Two fixes were believed to be
in place but were not: the mock parser's "cancel callout prefers the shift you called out of"
rule, and the test helper that widens the VIP shift search to a full week.

**How it was caught:** The agent tests kept failing with the same symptom after the "fix".
Printing the parse context showed the data was right, so the code had to be the problem;
grepping the file showed the old code still there.

**Fix:** Re-applied both edits with an exact-match edit tool that fails loudly when the old text
is not found, and added `assert old in text` to any remaining scripted edits.

## 3. Keyword argument collision that only fires on the real-LLM path

**What went wrong:** The outbound dispatcher logged blocked LLM drafts with
`audit(session, now, "safety_block", ..., kind=out.kind)`. But `audit()` already takes `kind` as
its own positional parameter (the event type), so this call would raise `TypeError` at runtime.
It only runs when a real LLM writes a draft that fails the safety filter, so none of the tests
using the mock provider exercised it.

**How it was caught:** `mypy` reported "audit gets multiple values for keyword argument kind".

**Fix:** Renamed the field to `message_kind`, and added
`test_unsafe_llm_draft_is_replaced_by_template`, which uses a fake provider that writes a leaky
draft, so this path now runs in CI.

## 4. A caregiver who called out sick was offered another shift the same morning

**What went wrong:** The hard constraints covered everything in the original spec (skills,
availability, overlap, do-not-send, credentials, gender, language, pets, overtime), but none of
them knew that a caregiver had just called out. Once Ruth's 8 AM shift was reassigned, her
calendar looked free, so 13 minutes after texting "sick, can't make my 8 AM shift" she was
offered, and accepted, a 10 AM shift for another client. Every test passed, because each test
looked at one callout at a time.

**How it was caught:** Watching the dashboard after triggering two random callouts in a row,
not by any test.

**Fix:** New hard constraint `not_called_out_same_day` in `matching/constraints.py`, fed by the
caregiver's callouts for that local date (callouts they took back do not count). Unit tests
cover the plain case and an overnight shift that touches the called-out day; an agent test
checks the rule against real seeded data.
