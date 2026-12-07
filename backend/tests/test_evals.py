"""The quality suites double as regression tests: a change that breaks them fails the build."""
import pytest

from evals import run


@pytest.mark.parametrize("suite,minimum", [
    (run.routing, 0.9), (run.figures, 1.0), (run.guardrails, 1.0), (run.follow_ups, 1.0), (run.safety, 1.0),
])
def test_quality_suite(suite, minimum):
    result = suite()
    failed = [f"{c['name']} -> {c['detail']}" for c in result["cases"] if not c["ok"]]
    score = 1 - len(failed) / len(result["cases"])
    assert score >= minimum, f"{result['name']}: {failed}"
