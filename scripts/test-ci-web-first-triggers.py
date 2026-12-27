#!/usr/bin/env python3
"""Guard the workflow-level required-check and native-release trigger contracts."""
from pathlib import Path
import re
import subprocess
import sys
import unittest

WORKFLOWS = Path(__file__).resolve().parents[1] / '.github' / 'workflows'


def block(text, label, indent=0):
    match = re.search(rf'^{" " * indent}{re.escape(label)}:[ \t]*\n', text, re.M)
    if not match:
        raise AssertionError(f'missing {label} block')
    return re.split(rf'^(?= {{0,{indent}}}\S)', text[match.end():], maxsplit=1, flags=re.M)[0]


class WorkflowTriggers(unittest.TestCase):
    def test_labels_and_dispatch_cannot_create_a_required_check(self):
        required = (WORKFLOWS / 'ci-qualification.yml').read_text()
        extended = (WORKFLOWS / 'ci.yml').read_text()
        triggers = block(required, 'on')
        self.assertEqual(re.findall(r'(?m)^  ([\w-]+):', triggers), ['pull_request'])
        pr = block(triggers, 'pull_request', 2)
        self.assertRegex(pr, r'(?m)^    types: \[opened, synchronize, reopened, ready_for_review, converted_to_draft\]$')
        self.assertNotIn('github.event.label', required + extended)
        self.assertNotRegex(extended, r'(?m)^    name: .*web-first aggregate')
        self.assertEqual(re.findall(r'(?m)^  ([\w-]+):', block(extended, 'on')),
                         ['push', 'schedule', 'workflow_dispatch'])
        if '  test-without-heif:' in extended:
            self.assertIn('      desktop:', block(extended, 'on'))
            self.assertIn('      full_sweep:', block(extended, 'on'))

    def test_main_push_gate_cold_build_input_is_always_boolean(self):
        # Regression: on push the inputs context is empty, so a bare `inputs.cold_full`
        # operand yields null for gate.yml's boolean-typed cold-build input; the reusable
        # call then never starts (no gate jobs, needs.gate.result == failure) and the
        # aggregate correctly fails closed. The operand must be a comparison so push,
        # schedule, dispatch and the generated PR view all yield a boolean.
        extended = (WORKFLOWS / 'ci.yml').read_text()
        gate = block(extended, 'gate', 2)
        cold_build = re.search(r'(?m)^      cold-build: (.*)$', gate)
        self.assertIsNotNone(cold_build)
        self.assertIn('inputs.cold_full == true', cold_build[1])
        required = (WORKFLOWS / 'ci-qualification.yml').read_text()
        pr_cold_build = re.search(r'(?m)^      cold-build: (.*)$', block(required, 'gate', 2))
        self.assertIsNotNone(pr_cold_build)
        self.assertIn('false == true', pr_cold_build[1])

    def test_pr_qualification_cannot_request_write_permissions(self):
        required = (WORKFLOWS / 'ci-qualification.yml').read_text()
        self.assertNotRegex(required, r'(?m)^ +[\w-]+: write(?:\s|$)')
        pr = block(required, 'gate', 2)
        self.assertNotIn('cache-replace: true', pr)
        self.assertNotIn('cold-cache-clear:', required)
        self.assertNotIn('cache-prune:', required)

    def test_only_draft_selector_uses_sparse_materialization(self):
        for name in ('ci.yml', 'ci-qualification.yml'):
            workflow = (WORKFLOWS / name).read_text()
            selector = block(workflow, 'platforms', 2)
            self.assertIn('fetch-depth: 0', selector)  # merge-base and exact integration still require history
            self.assertIn("sparse-checkout: ${{ github.event_name == 'pull_request' && "
                          "(toJSON(github.event.pull_request.draft) == 'true' || "
                          "github.event.action == 'converted_to_draft') && '/.gitignore' || '' }}", selector)
            self.assertIn('sparse-checkout-cone-mode: false', selector)
            self.assertNotIn('sparse-checkout:', block(workflow, 'fast-feedback', 2))

    def test_pr_aggregate_identity_is_selected_before_any_job_runs(self):
        required = (WORKFLOWS / 'ci-qualification.yml').read_text()
        aggregate = block(required, 'web-first', 2)
        # Exactly one aggregate job, with a total event-only name expression.
        # Two conditionally skipped jobs would still expose both check names.
        names = re.findall(r'(?m)^    name: .*web-first (?:aggregate|draft feedback).*$', required)
        self.assertEqual(len(names), 1)
        self.assertIn(names[0], aggregate)
        self.assertRegex(names[0], r"^    name: \$\{\{ toJSON\(github\.event\.pull_request\.draft\) == 'false' "
                         r"&& github\.event\.action != 'converted_to_draft' "
                         r"&& 'web-first aggregate' \|\| 'web-first draft feedback' \}\}$")

    def test_required_job_evaluates_failed_skipped_and_cancelled_dependencies(self):
        required = (WORKFLOWS / 'ci-qualification.yml').read_text()
        aggregate = block(required, 'web-first', 2)
        self.assertRegex(aggregate, r'(?m)^    if: \$\{\{ !cancelled\(\) \}\}$')
        self.assertIn('steps.live-pr.outcome', aggregate)
        self.assertIn('git show -s --format=%P HEAD', aggregate)
        self.assertIn('.state == "open" and .draft == false and .base.sha == $base and .head.sha == $head', aggregate)
        self.assertIn('$d7 != "success" or .merge_commit_sha == $integration', aggregate)
        self.assertIn("fetch-depth: ${{ github.event_name == 'push' && needs.platforms.outputs.web == 'false' && '0' || '2' }}", aggregate)
        self.assertIn('run: python3 scripts/ci-web-first-aggregate.py', aggregate)
        self.assertIn('run: python3 scripts/ci-generate-pr-workflow.py --check', aggregate)
        subprocess.run([sys.executable, str(WORKFLOWS.parents[1] /
                       'scripts/ci-generate-pr-workflow.py'), '--check'], check=True)

    def test_d7_projects_without_changing_non_pr_triggers_or_permissions(self):
        for name in ('ci.yml', 'ci-qualification.yml'):
            workflow = (WORKFLOWS / name).read_text()
            self.assertIn("!((github.event_name == 'pull_request' || github.event_name == 'push') && needs.platforms.result == 'success'", block(workflow, 'gate', 2))
            aggregate = block(workflow, 'web-first', 2)
            self.assertIn("if: github.event_name == 'pull_request' &&", aggregate)
            self.assertIn('D7_RESULT: ${{ steps.d7.outcome }}', aggregate)
            self.assertIn('python3 scripts/test-ci-fast-feedback.py', aggregate)
            self.assertIn('python3 scripts/ci-check-ready-docs.py', aggregate)
            selector = block(workflow, 'platforms', 2)
            self.assertIn('git show "$BASE:scripts/ci-d7-proof.py"', selector)
            self.assertIn('git show "$BASE:scripts/ci-change-scope.py"', selector)
            # The only checkout-based selector call is in the early push branch.
            self.assertEqual(re.findall(r'(?m)^.*python3(?: -I)? scripts/.*$', selector),
                             ['            scope=$(python3 -I scripts/ci-main-push-scope.py) || exit 1'])
            self.assertIn('if [ "$EVENT" = push ]; then\n'
                          '            scope=$(python3 -I scripts/ci-main-push-scope.py)', selector)
            self.assertIn('[[ "$audit" == "$scope" ]] || scope=full', selector)

    def test_main_push_verification_and_validation_feed_the_extended_verdict(self):
        workflow = (WORKFLOWS / 'ci.yml').read_text()
        aggregate = block(workflow, 'web-first', 2)
        self.assertIn('name: extended CI aggregate', aggregate)
        self.assertIn('needs: [fast-feedback, gate, platforms, web, affinity-full]', aggregate)
        self.assertRegex(aggregate, r'(?m)^    if: \$\{\{ !cancelled\(\) \}\}$')
        self.assertIn("id: push-target\n        if: github.event_name == 'push'\n"
                      '        run: python3 -I scripts/ci-main-push-scope.py --verify-target', aggregate)
        self.assertIn('PUSH_TARGET_RESULT: ${{ steps.push-target.outcome }}', aggregate)
        self.assertIn('D7_RESULT: ${{ steps.d7.outcome }}', aggregate)
        self.assertIn('python3 -I scripts/ci-main-push-scope.py --validate-d7 "$SCOPE"', aggregate)
        self.assertNotIn('continue-on-error:', aggregate)
        self.assertNotIn('paths-ignore:', block(workflow, 'on'))

    def test_only_obsolete_same_pr_runs_share_a_cancellation_group(self):
        pr = (WORKFLOWS / 'ci-qualification.yml').read_text()
        extended = (WORKFLOWS / 'ci.yml').read_text()
        self.assertIn('group: ci-pr-${{ github.ref }}\n  cancel-in-progress: true', block(pr, 'concurrency'))
        self.assertEqual(block(extended, 'concurrency').strip(), 'group: ci-${{ github.run_id }}')
        for workflow in (pr, extended):
            self.assertNotRegex(workflow, r'(?m)^    concurrency:')

    def test_affinity_caller_does_not_share_the_standalone_group(self):
        workflow = (WORKFLOWS / 'affinity-corpus.yml').read_text()
        concurrency = block(workflow, 'concurrency')
        self.assertIn("inputs.reusable && format('affinity-reusable-{0}', github.run_id)", concurrency)
        self.assertIn("format('affinity-standalone-{0}', github.ref)", concurrency)
        self.assertIn('cancel-in-progress: ${{ !inputs.reusable }}', concurrency)
        called = block((WORKFLOWS / 'ci.yml').read_text(), 'affinity-full', 2)
        self.assertIn('cold-build: true', called)
        self.assertIn('reusable: true', called)

    def test_native_release_needs_explicit_authorization(self):
        release = (WORKFLOWS / 'release.yml').read_text()
        signer = (WORKFLOWS / 'nightly-sign.yml').read_text()
        for workflow in (release, signer):
            with self.subTest(workflow=workflow.splitlines()[0]):
                triggers = block(workflow, 'on')
                self.assertEqual(re.findall(r'(?m)^  ([\w-]+):', triggers), ['workflow_dispatch'])
                opt_in = block(triggers, 'authorize_native_release', 6)
                self.assertIn('type: boolean', opt_in)
                self.assertIn('default: false', opt_in)
                jobs = block(workflow, 'jobs')
                for name in re.findall(r'(?m)^  ([\w-]+):$', jobs):
                    job = block(jobs, name, 2)
                    condition = re.search(r'(?m)^    if: (.*(?:\n      \S[^\n]*)*)', job)
                    self.assertIsNotNone(condition, name)
                    for guard in ("vars.NATIVE_RELEASE_ENABLED == 'true'", 'inputs.authorize_native_release'):
                        self.assertIn(guard, condition[1], name)


if __name__ == '__main__':
    unittest.main()
