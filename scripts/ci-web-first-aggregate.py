#!/usr/bin/env python3
"""Web-first aggregate gate (#57): fail unless every applicable Tier 1 leg succeeded.

Reads job results from the environment (wired in ci.yml's `web-first aggregate` job):
  GATE_RESULT, WEB_RESULT, PLATFORMS_RESULT, PLATFORMS_WEB, EVENT_NAME, RUN_CANCELLED

Only successful selection with valid outputs can authorize a docs-only
web skip. A failed selector must widen coverage, not excuse missing legs.
"""
import os
import sys


def evaluate(env):
    gate = env.get("GATE_RESULT")
    web = env.get("WEB_RESULT")
    platforms = env.get("PLATFORMS_RESULT")
    platforms_web = env.get("PLATFORMS_WEB")
    event = env.get("EVENT_NAME")

    problems = []
    if env.get("RUN_CANCELLED") != "false":
        problems.append("workflow is cancelled or cancellation status is missing/invalid")
    if gate != "success":
        problems.append(f"gate leg must succeed (result: {gate or 'missing'})")

    valid_selection = platforms == "success" and platforms_web in ("true", "false")
    if platforms == "success":
        if platforms_web not in ("true", "false"):
            problems.append(f"invalid selector web output: {platforms_web!r}")
        elif platforms_web == "false" and event != "pull_request":
            problems.append("documentation-only web selection is restricted to pull requests")
            valid_selection = False
    elif platforms != "failure":
        problems.append(f"selector unexpectedly {platforms or 'missing'}")

    web_skip_ok = valid_selection and platforms_web == "false"
    if web != "success" and not (web == "skipped" and web_skip_ok):
        problems.append(f"web leg unexpectedly {web or 'missing'}")

    return problems


def main():
    env = dict(os.environ)
    problems = evaluate(env)
    for key in ("GATE_RESULT", "WEB_RESULT", "PLATFORMS_RESULT", "PLATFORMS_WEB", "EVENT_NAME", "RUN_CANCELLED"):
        print(f"{key}={env.get(key, '')}")
    if problems:
        for problem in problems:
            print(f"::error::web-first aggregate: {problem}")
        return 1
    print("web-first aggregate: all applicable Tier 1 legs succeeded")
    return 0


if __name__ == "__main__":
    sys.exit(main())
