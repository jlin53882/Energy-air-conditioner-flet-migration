"""Record failed piping checks without editing tracked tests or copying tracebacks."""

import os
from html import escape
from pathlib import Path

import pytest

_FAILURES = pytest.StashKey[set[str]]()
_HISTORY = "piping_design/failures"


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    report = yield
    if report.failed:
        item.config.stash.setdefault(_FAILURES, set()).add(report.nodeid)
    return report


def pytest_sessionfinish(session):
    config = session.config
    failed = config.stash.get(_FAILURES, set())
    if not failed:
        return
    # Keep recurrence counts even after pytest clears its own lastfailed list.
    cache = getattr(config, "cache", None)
    if cache is not None:
        counts = cache.get(_HISTORY, {})
        for node in failed:
            counts[node] = counts.get(node, 0) + 1
        cache.set(_HISTORY, counts)

    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with Path(summary).open("a", encoding="utf-8") as out:
            print(f"### Piping design · {len(failed)} failed checks", file=out)
            for node in sorted(failed)[:20]:
                print(f"- <code>{escape(node)}</code>", file=out)
            if len(failed) > 20:
                print("See pytest output for the remaining checks.", file=out)
