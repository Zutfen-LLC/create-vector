#!/usr/bin/env python3
"""Web-first aggregate gate (#57): fail unless every applicable Tier 1 leg succeeded.

Reads job results from the environment (wired in ci.yml's `web-first aggregate` job):
  GATE_RESULT, WEB_RESULT, PLATFORMS_RESULT, PLATFORMS_WEB, EVENT_NAME

Rules (fail closed):
- gate must succeed whenever this aggregate runs (its `if` mirrors the gate's).
- a failed or cancelled web leg always fails the aggregate.
- web is expected when platform selection ran and chose it, or when selection
  itself failed (fail-safe: selection failure must widen, never narrow, coverage);
  an expected-but-not-successful web leg fails.
Selection failure alone does not fail the aggregate: it is the fail-safe path
and the widened legs (gate tests everything, web runs) are what is checked.
"""
import os
import sys


def evaluate(env):
    def get(key, default=""):
        return (env.get(key) or default).strip()

    gate = get("GATE_RESULT")
    web = get("WEB_RESULT")
    platforms = get("PLATFORMS_RESULT")
    platforms_web = get("PLATFORMS_WEB")

    problems = []

    if gate != "success":
        problems.append(f"gate leg must succeed (result: {gate or 'missing'})")

    web_expected = (platforms == "success" and platforms_web == "true") or platforms == "failure"
    if web in ("failure", "cancelled"):
        problems.append(f"web leg {web}")
    elif web_expected and web != "success":
        problems.append(
            f"web leg expected but result is {web or 'missing'} "
            f"(platforms={platforms}, web={platforms_web})"
        )

    return problems


def main():
    env = dict(os.environ)
    problems = evaluate(env)
    for key in ("GATE_RESULT", "WEB_RESULT", "PLATFORMS_RESULT", "PLATFORMS_WEB", "EVENT_NAME"):
        print(f"{key}={env.get(key, '')}")
    if problems:
        for problem in problems:
            print(f"::error::web-first aggregate: {problem}")
        return 1
    print("web-first aggregate: all applicable Tier 1 legs succeeded")
    return 0


if __name__ == "__main__":
    sys.exit(main())
