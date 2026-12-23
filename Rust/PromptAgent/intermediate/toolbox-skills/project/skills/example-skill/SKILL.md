---
name: example-skill
description: Checks whether a meeting room booking is within the booking rules (length, group size, how far ahead). Use when someone gives a duration, a headcount or a date and asks whether a booking is allowed.
---
# Meeting room booking check

Use this skill when someone describes a concrete booking (a number of hours, a number of people, how many days ahead)
and asks whether it is allowed. For general questions about rooms, answer from your instructions instead.

1. Find the room type in `references/limits.md` (small, medium, large) and the rules that apply to every booking.
2. When the booking has numbers, run `scripts/check_booking.py` to compare it with the limits:
   `python scripts/check_booking.py --room <small|medium|large> --hours <hours> --people <people>`
   It prints JSON: `allowed`, `max_hours`, `max_people` and `problems`.
3. Answer in two or three sentences: allowed or not, the limit that applies (quote it as in `references/limits.md`),
   and what to change if it is not allowed.
4. If the booking is more than 30 days ahead, say it cannot be booked yet.

Never confirm a booking yourself: say whether it is within the rules; the booking tool or the office team decides.
