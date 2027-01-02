"""The CI workflow: pinned actions, and a job that stops changes to saved records."""

import os
import re
import subprocess
import textwrap

import pytest
from conftest import ROOT

WORKFLOW = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
JOB = WORKFLOW.partition("\n  saved-records:\n")[2]
# The job's own script, so the test can't drift from what CI runs. It is the last step.
SCRIPT = textwrap.dedent(JOB.partition("        run: |\n")[2])
FOLDERS = ("data/locked", "data/snapshots", "data/forecasts")


@pytest.fixture
def git(tmp_path):
    """A repo whose `origin/main` holds one saved file in each folder, on a new branch."""

    def run(*args):
        command = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args]
        subprocess.run(command, cwd=tmp_path, check=True, capture_output=True)

    run("init", "-q", "-b", "work")
    for folder in FOLDERS:
        saved = tmp_path / folder / "old/calls.csv"
        saved.parent.mkdir(parents=True)
        saved.write_text("saved\n" * 20)
    (tmp_path / "README.md").write_text("one\n")
    run("add", ".")
    run("commit", "-qm", "base")
    run("update-ref", "refs/remotes/origin/main", "HEAD")
    return run


def check(repo, base="origin/main"):
    """Run the script as Actions does, from the repo root with BASE set."""
    return subprocess.run(
        ["bash", "-e", "-c", SCRIPT],
        cwd=repo,
        env=os.environ | {"BASE": base},
        capture_output=True,
        text=True,
    )


def commit(git):
    git("add", "-A")
    git("commit", "-qm", "change")


def test_new_records_and_other_changes_pass(git, tmp_path):
    for folder in FOLDERS:
        new = tmp_path / folder / "new/calls.csv"
        new.parent.mkdir()
        # The same text as a saved file, so a copy isn't taken for a rename.
        new.write_text("saved\n" * 20)
    (tmp_path / "README.md").write_text("two\n")
    commit(git)
    done = check(tmp_path)
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")


@pytest.mark.parametrize("folder", FOLDERS)
@pytest.mark.parametrize("change", ["edit", "delete", "rename", "move out", "type"])
def test_changed_records_fail(git, tmp_path, folder, change):
    saved = tmp_path / folder / "old/calls.csv"
    if change == "edit":
        saved.write_text("saved\n" * 20 + "more\n")
    elif change == "rename":
        saved.rename(saved.with_name("renamed.csv"))
    elif change == "move out":
        saved.rename(tmp_path / "calls.csv")
    else:
        saved.unlink()
        if change == "type":
            saved.symlink_to(tmp_path / "README.md")
    commit(git)
    done = check(tmp_path)
    letter = {"edit": "M", "type": "T"}.get(change, "D")
    assert done.returncode == 1
    assert done.stdout == f"{letter}\t{folder}/old/calls.csv\n"


def test_changes_already_on_main_are_not_blamed_on_the_branch(git, tmp_path):
    git("checkout", "-qb", "newer")
    (tmp_path / "data/locked/old/calls.csv").write_text("main moved on\n")
    commit(git)
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    git("checkout", "-q", "work")
    (tmp_path / "README.md").write_text("two\n")
    commit(git)
    assert check(tmp_path).returncode == 0


def test_bad_base_fails(git, tmp_path):
    done = check(tmp_path, "origin/no-such-branch")
    assert done.returncode not in (0, 1)
    assert "no-such-branch" in done.stderr


def test_script_gets_the_base_through_env():
    assert SCRIPT.startswith("set -euo pipefail\n")
    assert "          BASE: origin/${{ github.base_ref }}\n" in JOB
    for script in re.findall(r"run: (?:\|\n(?:          .*\n)+|.*\n)", WORKFLOW):
        assert "${{" not in script


def test_job_runs_on_pull_requests_with_full_history():
    assert "          fetch-depth: 0\n" in JOB
    assert "      - if: github.event_name == 'pull_request'\n" in JOB


def test_actions_are_pinned_and_keep_no_credentials():
    actions = re.findall(r"uses: (.*)", WORKFLOW)
    assert len(actions) == 3
    for action in actions:
        assert re.fullmatch(r"[\w-]+/[\w-]+@[0-9a-f]{40} # v7", action)
    checkouts = WORKFLOW.split("uses: actions/checkout@")[1:]
    assert len(checkouts) == 2
    for rest in checkouts:
        assert "persist-credentials: false" in rest.partition("      - ")[0]
