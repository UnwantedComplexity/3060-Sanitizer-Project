#!/usr/bin/env python3
"""Command-line interface to the pinned CTest study."""
from pathlib import Path
import subprocess
import sys


TOOLS = Path(__file__).resolve().parent / "tools"
COMMANDS = {
    "audit": ("audit.py", [], "qualify repositories in frozen draw order"),
    "run": ("batch.py", ["run"], "run the matched CTest experiments"),
    "status": ("batch.py", ["status"], "count completed and pending repositories"),
    "report": ("analysis.py", [], "summarize results and review coverage"),
    "barriers": ("barriers.py", [], "summarize RQ3 and verify the RQ4 draw"),
    "interventions": ("interventions.py", [], "run the frozen RQ4 comparisons"),
    "intervention-report": ("interventions_report.py", [], "summarize the frozen RQ4 trials"),
}


def main(arguments):
    if not arguments or arguments[0] in ("-h", "--help"):
        print("Usage: python3 study.py <command> [options]")
        for command, (_, _, help_text) in COMMANDS.items():
            print(f"  {command:8} {help_text}")
        return 0
    command, *options = arguments
    if command not in COMMANDS:
        print(f"Unknown command: {command}", file=sys.stderr)
        return 2
    script, prefix, _ = COMMANDS[command]
    return subprocess.call([sys.executable, "-B", str(TOOLS / script), *prefix, *options])


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
