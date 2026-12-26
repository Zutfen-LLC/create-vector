#!/usr/bin/env python3
"""Tests for scripts/ci-web-first-aggregate.py (run by the CI lint leg)."""
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location(
    "aggregate", Path(__file__).with_name("ci-web-first-aggregate.py"))
aggregate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(aggregate)

GOOD = {
    "GATE_RESULT": "success",
    "WEB_RESULT": "success",
    "PLATFORMS_RESULT": "success",
    "PLATFORMS_WEB": "true",
    "EVENT_NAME": "pull_request",
    "PR_ACTION": "synchronize",
    "PR_DRAFT": "false",
    "LIVE_PR_RESULT": "success",
    "FAST_RESULT": "skipped",
    "AFFINITY_RESULT": "skipped",
    "SCOPE": "full",
}


def evaluate(**overrides):
    env = dict(GOOD)
    env.update(overrides)
    return aggregate.evaluate(env)


class TestWebFirstAggregate(unittest.TestCase):
    def test_all_legs_success_passes(self):
        self.assertEqual(evaluate(), [])

    def test_docs_only_web_skip_passes(self):
        self.assertEqual(evaluate(GATE_RESULT="skipped", WEB_RESULT="skipped", PLATFORMS_WEB="false", SCOPE="docs", D7_RESULT="success"), [])

    def test_web_skipped_when_selected_fails(self):
        self.assertTrue(evaluate(WEB_RESULT="skipped"))

    def test_bad_selector_result_cannot_justify_web_skip(self):
        for result in (None, "", "skipped", "cancelled", "unknown"):
            with self.subTest(result=result):
                env = dict(GOOD, WEB_RESULT="skipped", PLATFORMS_WEB="false")
                if result is None:
                    del env["PLATFORMS_RESULT"]
                else:
                    env["PLATFORMS_RESULT"] = result
                self.assertTrue(aggregate.evaluate(env))

    def test_success_requires_valid_web_output_even_if_web_succeeded(self):
        for web in ("skipped", "success"):
            for output in (None, "", "yes", "False", " false "):
                with self.subTest(web=web, output=output):
                    env = dict(GOOD, WEB_RESULT=web)
                    if output is None:
                        del env["PLATFORMS_WEB"]
                    else:
                        env["PLATFORMS_WEB"] = output
                    self.assertTrue(aggregate.evaluate(env))

    def test_docs_only_result_requires_explicit_skip_or_web_success(self):
        self.assertTrue(evaluate(WEB_RESULT="", PLATFORMS_WEB="false"))
        self.assertTrue(evaluate(WEB_RESULT="unknown", PLATFORMS_WEB="false"))
        for event in ("push", "workflow_dispatch", "schedule", ""):
            with self.subTest(event=event):
                self.assertTrue(evaluate(EVENT_NAME=event, WEB_RESULT="skipped", PLATFORMS_WEB="false"))

    def test_main_d7_requires_proof_validation_and_only_expected_skips(self):
        for scope in ("docs", "ci-logic"):
            good = dict(EVENT_NAME="push", SCOPE=scope, PLATFORMS_WEB="false",
                        PUSH_TARGET_RESULT="success", GATE_RESULT="skipped", WEB_RESULT="skipped",
                        D7_RESULT="success")
            self.assertEqual(evaluate(**good), [])
            for key, values in {"D7_RESULT": (None, "failure", "skipped", "cancelled"),
                                "GATE_RESULT": (None, "success", "cancelled"),
                                "WEB_RESULT": (None, "success", "cancelled"),
                                "PUSH_TARGET_RESULT": (None, "failure", "skipped", "cancelled"),
                                "PLATFORMS_RESULT": (None, "failure", "skipped", "cancelled"),
                                "PLATFORMS_WEB": (None, "true", "False"),
                                "SCOPE": (None, "full", "unknown"),
                                "FAST_RESULT": (None, "success"), "AFFINITY_RESULT": (None, "success"),
                                "EVENT_NAME": ("schedule", "workflow_dispatch")}.items():
                for value in values:
                    with self.subTest(scope=scope, key=key, value=value):
                        self.assertTrue(evaluate(**(good | {key: value})))

    def test_vector_schedule_requires_web_and_selector(self):
        self.assertEqual(evaluate(EVENT_NAME="schedule", AFFINITY_RESULT="success"), [])
        self.assertTrue(evaluate(EVENT_NAME="schedule", AFFINITY_RESULT="success", PLATFORMS_RESULT="skipped",
                                 PLATFORMS_WEB="", WEB_RESULT="skipped"))

    def test_cold_full_requires_affinity(self):
        for event in ("schedule", "workflow_dispatch"):
            self.assertEqual(evaluate(EVENT_NAME=event, COLD_FULL="true", AFFINITY_RESULT="success"), [])
            for result in ("", "skipped", "failure", "cancelled"):
                with self.subTest(event=event, result=result):
                    self.assertTrue(evaluate(EVENT_NAME=event, COLD_FULL="true", AFFINITY_RESULT=result))

    def test_web_failure_fails(self):
        self.assertTrue(evaluate(WEB_RESULT="failure"))

    def test_web_cancelled_fails(self):
        self.assertTrue(evaluate(WEB_RESULT="cancelled"))

    def test_platforms_failure_with_widened_legs_passes(self):
        self.assertEqual(evaluate(PLATFORMS_RESULT="failure", PLATFORMS_WEB=""), [])

    def test_platforms_failure_with_web_skipped_fails(self):
        self.assertTrue(evaluate(PLATFORMS_RESULT="failure", PLATFORMS_WEB="", WEB_RESULT="skipped"))

    def test_gate_skipped_fails(self):
        self.assertTrue(evaluate(GATE_RESULT="skipped"))

    def test_gate_failure_fails(self):
        self.assertTrue(evaluate(GATE_RESULT="failure"))


    def test_only_live_ready_event_with_exact_head_can_qualify(self):
        self.assertEqual(evaluate(PR_ACTION="ready_for_review"), [])
        for kw in ({"PR_DRAFT": "true", "FAST_RESULT": "success"},
                   {"PR_DRAFT": ""}, {"PR_ACTION": "converted_to_draft"},
                   {"PR_ACTION": "labeled"}, {"LIVE_PR_RESULT": "failure"},
                   {"LIVE_PR_RESULT": "skipped"}, {"LIVE_PR_RESULT": "cancelled"},
                   {"LIVE_PR_RESULT": ""}, {"FAST_RESULT": "success"},
                   {"FAST_RESULT": ""}, {"SCOPE": "unknown"},
                   {"SCOPE": "docs", "PLATFORMS_WEB": "true"}):
            with self.subTest(**kw):
                self.assertTrue(evaluate(**kw))

    def test_docs_or_ci_logic_require_executed_d7_exact_skips_and_live_identity(self):
        for scope in ("docs", "ci-logic"):
            good = dict(SCOPE=scope, PLATFORMS_WEB="false", WEB_RESULT="skipped", GATE_RESULT="skipped", D7_RESULT="success")
            self.assertEqual(evaluate(**good), [])
            self.assertEqual(evaluate(**(good | {"PR_ACTION": "ready_for_review"})), [])
            for key, values in {"D7_RESULT": (None, "failure", "skipped", "cancelled"),
                                "GATE_RESULT": (None, "success", "failure"), "WEB_RESULT": (None, "success", "failure"),
                                "LIVE_PR_RESULT": (None, "failure"), "PR_DRAFT": ("true", None),
                                "PR_ACTION": ("converted_to_draft",), "EVENT_NAME": ("schedule", "push", "workflow_dispatch"),
                                "PLATFORMS_RESULT": ("failure", "skipped"), "SCOPE": ("full", "unknown")}.items():
                for value in values:
                    with self.subTest(scope=scope, key=key, value=value):
                        self.assertTrue(evaluate(**(good | {key: value})))


if __name__ == "__main__":
    unittest.main()
