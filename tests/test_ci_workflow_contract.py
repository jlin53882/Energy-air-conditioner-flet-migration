"""Regression checks for event-specific CI whitespace ranges."""

from pathlib import Path

ROOT = Path(__file__).parents[1]


def test_whitespace_gate_covers_pull_request_push_and_manual_ranges() -> None:
    """Keep each GitHub event on its intended complete and valid revision range."""
    workflow = (
        Path(__file__).parents[1] / ".github" / "workflows" / "ci.yml"
    ).read_text(encoding="utf-8")
    whitespace_step = workflow.split(
        "      - name: Check revision whitespace\n", maxsplit=1
    )[1].split("\n  tests:\n", maxsplit=1)[0]

    assert "fetch-depth: 0" in workflow
    assert 'case "$EVENT_NAME" in' in whitespace_step
    assert "pull_request)" in whitespace_step
    assert 'PR_BASE_SHA: ${{ github.event.pull_request.base.sha || \'\' }}' in workflow
    assert 'PR_HEAD_SHA: ${{ github.event.pull_request.head.sha || \'\' }}' in workflow
    assert 'git diff --check "${PR_BASE_SHA}...${PR_HEAD_SHA}"' in whitespace_step
    assert 'PUSH_BEFORE: ${{ github.event.before || \'\' }}' in workflow
    assert '[[ -z "$PUSH_BEFORE" ]]' in whitespace_step
    assert 'git diff --check "${PUSH_BEFORE}..${CURRENT_SHA}"' in whitespace_step
    assert '[[ "$PUSH_BEFORE" =~ ^0+$ ]]' in whitespace_step
    assert 'git rev-list --reverse "$CURRENT_SHA"' in whitespace_step
    assert "workflow_dispatch)" in whitespace_step
    assert 'git diff --check "${CURRENT_SHA}^1" "$CURRENT_SHA"' in whitespace_step
    assert 'git diff-tree --check --root -r "$CURRENT_SHA"' in whitespace_step
    assert "git diff --check HEAD^1 HEAD" not in whitespace_step


def _workflow() -> str:
    return (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")


def test_every_test_file_runs_in_exactly_one_group() -> None:
    """拆組後漏掉的測試檔不會讓 CI 變紅，因此在這裡擋下。"""
    groups = [
        line.split("paths:", maxsplit=1)[1].split()
        for line in _workflow().splitlines()
        if line.strip().startswith("paths:")
    ]
    assert groups, "ci.yml 找不到測試分組（paths:）"

    def selected(name: str, group: list[str]) -> bool:
        def inside(path: str) -> bool:
            return name == path or name.startswith(path + "/")

        ignored = [arg.removeprefix("--ignore=") for arg in group if arg.startswith("--ignore=")]
        wanted = [arg for arg in group if not arg.startswith("-")]
        return any(map(inside, wanted)) and not any(map(inside, ignored))

    for group in groups:
        for arg in group:
            assert not arg.startswith("-") or arg.startswith("--ignore="), f"分組只能用路徑與 --ignore=：{arg}"
            assert (ROOT / arg.removeprefix("--ignore=")).exists(), f"分組路徑不存在：{arg}"

    files = [path for pattern in ("test_*.py", "*_test.py") for path in (ROOT / "tests").rglob(pattern)]
    assert files
    counts = {
        name: sum(selected(name, group) for group in groups)
        for name in (path.relative_to(ROOT).as_posix() for path in files)
    }
    wrong = {name: count for name, count in counts.items() if count != 1}
    assert not wrong, f"每個測試檔必須剛好在 ci.yml 的一個分組執行（0＝漏跑，2＝重複）：{wrong}"


def test_required_tests_check_depends_on_every_group() -> None:
    """分支保護看的是「Tests」；分組失敗、取消或略過時它都不能是綠的。"""
    gate = _workflow().split("\n  tests:\n", maxsplit=1)[1].split("\n  test-groups:\n", maxsplit=1)[0]
    assert "name: Tests\n" in gate
    assert "needs: test-groups" in gate
    assert "if: ${{ always() }}" in gate
    assert "${{ needs.test-groups.result }}" in gate
    assert 'test "$GROUPS_RESULT" = "success"' in gate
