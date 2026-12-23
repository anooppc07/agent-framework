"""Compare a meeting room booking with the limits. Prints JSON; no network, no files."""
import argparse
import json

LIMITS = {   # seats and longest booking in hours, as in references/limits.md
    "small": (4, 2),
    "medium": (10, 4),
    "large": (30, 8),
}

parser = argparse.ArgumentParser()
parser.add_argument("--room", required=True, choices=sorted(LIMITS))
parser.add_argument("--hours", required=True, type=float)
parser.add_argument("--people", required=True, type=int)
args = parser.parse_args()

seats, max_hours = LIMITS[args.room]
problems = []
if args.hours > max_hours:
    problems.append(f"{args.hours:g} hours is over the {max_hours} hour limit for a {args.room} room")
if args.people > seats:
    problems.append(f"{args.people} people is over the {seats} seats of a {args.room} room")
print(json.dumps({"room": args.room, "allowed": not problems, "max_hours": max_hours, "max_people": seats,
                  "problems": problems}))
