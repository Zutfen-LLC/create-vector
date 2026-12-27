#!/usr/bin/env python3
"""Fail-closed ready/main or extended verdict. Draft fast feedback is informational.

Reads job results from the environment (wired in the event-specific workflow's aggregate job):
  GATE_RESULT, WEB_RESULT, PLATFORMS_RESULT, PLATFORMS_WEB, EVENT_NAME

Only successful selection with valid outputs can authorize an audited docs/CI-logic-only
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

    if event == "workflow_dispatch" and env.get("FAST_DISPATCH") == "true":
        # This run has a distinct, non-required check name. Never credit a partial heavy run.
        heavy = [gate, web]
        if platforms == "success" and env.get("FAST_RESULT") == "success" and all(
                result == "skipped" for result in heavy):
            return []
        return ["informational dispatch failed or has unexpected heavy jobs"]
    if event == "pull_request":
        if env.get("PR_ACTION") not in {"opened", "synchronize", "reopened", "ready_for_review"}:
            return ["this PR activity cannot qualify a merge"]
        if env.get("PR_DRAFT") != "false":
            return ["draft fast feedback is not merge qualification"]
        if env.get("LIVE_PR_RESULT") != "success":
            return ["missing or stale exact PR qualification"]
    elif event not in {"push", "schedule", "workflow_dispatch"}:
        return ["unrecognized qualification event"]
    if event == "push" and env.get("PUSH_TARGET_RESULT") != "success":
        return ["missing or incorrect main push target"]

    problems = []
    cold_full = event == "schedule" or (event == "workflow_dispatch" and env.get("COLD_FULL") == "true")
    if env.get("AFFINITY_RESULT") != ("success" if cold_full else "skipped"):
        problems.append("cold full qualification requires the exact-source Affinity corpus; otherwise it is separate")
    if env.get("FAST_RESULT") != "skipped":
        problems.append("full qualification must not use the informational job")
    scope = env.get("SCOPE")
    d7 = event in {"pull_request", "push"} and platforms == "success" and scope in {"docs", "ci-logic"}
    expected_web = {"docs": "false", "ci-logic": "false", "native": "true", "web": "true", "full": "true"}
    if platforms == "success" and (scope not in expected_web or expected_web[scope] != platforms_web):
        problems.append("missing or contradictory selector scope")
    if platforms == "success" and event != "pull_request" and not d7 and scope != "full":
        problems.append("extended qualification without D7 must use full scope")
    if d7:
        if gate != "skipped" or web != "skipped" or env.get("D7_RESULT") != "success":
            problems.append("docs/CI qualification requires executed D7 checks and only the expected heavy skips")
    else:
        if gate != "success":
            problems.append(f"gate leg must succeed (result: {gate or 'missing'})")
        if env.get("D7_RESULT", "skipped") != "skipped":
            problems.append("D7 step is restricted to positively proved ready or main scopes")

    valid_selection = platforms == "success" and platforms_web in ("true", "false")
    if platforms == "success":
        if platforms_web not in ("true", "false"):
            problems.append(f"invalid selector web output: {platforms_web!r}")
        elif platforms_web == "false" and not d7:
            problems.append("web selection may narrow only for proved D7 scopes")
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
    for key in ("GATE_RESULT", "WEB_RESULT", "PLATFORMS_RESULT", "PLATFORMS_WEB", "EVENT_NAME"):
        print(f"{key}={env.get(key, '')}")
    if problems:
        for problem in problems:
            print(f"::error::web-first aggregate: {problem}")
        return 1
    print("web-first aggregate: all applicable checks succeeded")
    return 0


if __name__ == "__main__":
    sys.exit(main())
