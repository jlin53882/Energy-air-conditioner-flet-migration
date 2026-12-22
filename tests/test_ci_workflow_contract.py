"""Regression checks for event-specific CI whitespace ranges."""

import copy
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).parents[1]
SELF_CHECK = "uv run pytest -q tests/test_ci_workflow_contract.py"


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



def _jobs() -> dict:
    text = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    return yaml.safe_load(text)["jobs"]


def _selected(name: str, group: list[str]) -> bool:
    """此測試檔是否會被一組 pytest 參數（路徑與 --ignore=）選到。"""

    def inside(path: str) -> bool:
        return name == path or name.startswith(path + "/")

    ignored = [arg.removeprefix("--ignore=") for arg in group if arg.startswith("--ignore=")]
    wanted = [arg for arg in group if not arg.startswith("-")]
    return any(map(inside, wanted)) and not any(map(inside, ignored))


def _problems(jobs: dict) -> list[str]:
    """拆組後會讓測試漏跑、或失敗卻仍是綠燈的設定；空清單表示沒有問題。"""
    problems = []
    gate, groups_job = jobs["tests"], jobs["test-groups"]

    # 分支保護看的是「Tests」：任何分組失敗、取消或略過，它都不能是綠的。
    if gate.get("name") != "Tests" or gate.get("needs") != "test-groups" or "always()" not in str(gate.get("if")):
        problems.append("Tests 必須保留原名、依賴 test-groups，並以 always() 執行")
    step = gate["steps"][0]
    if len(gate["steps"]) != 1 or step.get("env") != {"GROUPS_RESULT": "${{ needs.test-groups.result }}"} or (
            step["run"].strip().splitlines()[-1].strip() != 'test "$GROUPS_RESULT" = "success"'):
        problems.append("Tests 必須以分組結果等於 success 作為最後判斷")
    if set(step) != {"name", "env", "run"}:
        problems.append("Tests 的判斷步驟不可加上 if 等會略過或改變結果的設定")
    # 本檔若被分組的 --ignore 排除就擋不住漏跑，因此 Quality 也要獨立執行一次。
    if not any(part.get("run") == SELF_CHECK and set(part) == {"name", "run"} for part in jobs["quality"]["steps"]):
        problems.append(f"Quality 必須執行：{SELF_CHECK}")
    for job in (gate, groups_job):
        if any("continue-on-error" in part for part in (job, *job["steps"])):
            problems.append("測試工作不可使用 continue-on-error")
    if "if" in groups_job or any("if" in part for part in groups_job["steps"]):
        problems.append("測試分組不可有條件略過")

    runs = [part["run"].strip() for part in groups_job["steps"] if "pytest" in part.get("run", "")]
    if runs != ["uv run pytest -q -rs --durations=15 ${{ matrix.paths }}"]:
        problems.append(f"分組必須只以 matrix.paths 執行 pytest：{runs}")

    matrix = groups_job["strategy"]["matrix"]
    if set(matrix) != {"include"}:
        problems.append("matrix 只能用 include 列出分組")
    groups = [entry["paths"].split() for entry in matrix["include"]]
    for arg in (arg for group in groups for arg in group):
        if arg.startswith("-") and not arg.startswith("--ignore="):
            problems.append(f"分組只能用路徑與 --ignore=：{arg}")
        elif not (ROOT / arg.removeprefix("--ignore=")).exists():
            problems.append(f"分組路徑不存在：{arg}")
    files = {path for pattern in ("test_*.py", "*_test.py") for path in (ROOT / "tests").rglob(pattern)}
    for name in sorted(path.relative_to(ROOT).as_posix() for path in files):
        count = sum(_selected(name, group) for group in groups)
        if count != 1:
            problems.append(f"{name} 在 {count} 個分組執行（必須剛好 1 個；0＝漏跑）")
    return problems


def test_every_test_file_runs_once_and_failures_block_the_gate() -> None:
    """拆組後漏掉的測試檔不會讓 CI 變紅，因此在這裡擋下。"""
    assert _problems(_jobs()) == []


def _drop_group(jobs):
    jobs["test-groups"]["strategy"]["matrix"]["include"].pop()


def _fixed_path(jobs):
    jobs["test-groups"]["steps"][-1]["run"] = "uv run pytest -q tests/engineering"


def _swallow_exit_code(jobs):
    jobs["test-groups"]["steps"][-1]["run"] += " || true"


def _continue_on_error(jobs):
    jobs["test-groups"]["steps"][-1]["continue-on-error"] = True


def _conditional_groups(jobs):
    jobs["test-groups"]["if"] = "github.event_name == 'push'"


def _gate_accepts_skipped(jobs):
    jobs["tests"]["steps"][0]["run"] = 'test "$GROUPS_RESULT" != "failure"'


def _gate_step_skipped(jobs):
    jobs["tests"]["steps"][0]["if"] = "needs.test-groups.result == 'success'"


def _no_self_check(jobs):
    jobs["quality"]["steps"] = [part for part in jobs["quality"]["steps"] if part.get("run") != SELF_CHECK]


def _gate_without_groups(jobs):
    del jobs["tests"]["needs"]


@pytest.mark.parametrize("weaken", [
    _drop_group, _fixed_path, _swallow_exit_code, _continue_on_error, _conditional_groups, _gate_accepts_skipped,
    _gate_without_groups, _gate_step_skipped, _no_self_check,
])
def test_weakened_workflow_is_rejected(weaken) -> None:
    jobs = copy.deepcopy(_jobs())
    weaken(jobs)
    assert _problems(jobs)
