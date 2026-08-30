import subprocess
from pathlib import Path

from tools.public_sync.model import Manifest
from tools.public_sync.operations import prepare_ack
from tools.public_sync.tests.conftest import RepoPair

ROOT = Path(__file__).resolve().parents[3]


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


def test_public_submodule_contract_is_recorded() -> None:
    assert git(ROOT, "config", "-f", ".gitmodules", "--get", "submodule.public.path") == "public"
    assert (
        git(ROOT, "config", "-f", ".gitmodules", "--get", "submodule.public.url")
        == "https://github.com/usaturn/maatlog.git"
    )
    assert git(ROOT, "config", "-f", ".gitmodules", "--get", "submodule.public.branch") == "main"
    ignored = subprocess.run(
        ["git", "config", "-f", ".gitmodules", "--get", "submodule.public.ignore"],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    assert ignored.returncode == 1
    assert git(ROOT, "ls-tree", "HEAD", "public").startswith("160000 commit ")


def test_skill_and_agent_worktree_roots_are_ignored() -> None:
    # Worktree directories that skills and agents create under the repository
    # must not dirty `git status`: tools.public_sync.git.ensure_clean gates
    # every import/export/ack on a clean parent tree.
    for relative in (".worktrees/any", ".claude/worktrees/any"):
        result = subprocess.run(
            ["git", "check-ignore", "-q", relative],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, f"{relative} is not covered by .gitignore"


def gitlink_oid_from_index(parent: Path, public_rel: str) -> str:
    """Gitlink recorded in the parent index.

    Equals the HEAD gitlink when nothing is staged, and the staged P1 during the
    ack window, so it stays stable for the whole window.
    """
    fields = git(parent, "ls-files", "-s", "--", public_rel).split()
    assert fields[0] == "160000"
    return fields[1]


def test_public_checkout_is_detached_at_parent_gitlink() -> None:
    checkout = ROOT / "public"
    assert (checkout / ".git").exists(), "public submodule is not initialized; run: git submodule update --init public"
    assert git(checkout, "rev-parse", "HEAD") == gitlink_oid_from_index(ROOT, "public")
    assert git(checkout, "branch", "--show-current") == ""


def test_public_checkout_contract_holds_during_ack_window(repo_pair: RepoPair, manifest: Manifest) -> None:
    """The contract must stay green between prepare_ack and the human gitlink commit."""
    repo_pair.commit_public(".github/workflows/ci.yml", "name: changed\n")
    prepare_ack(repo_pair.parent, manifest)

    recorded = gitlink_oid_from_index(repo_pair.parent, "public")
    assert git(repo_pair.public_checkout, "rev-parse", "HEAD") == recorded
    assert git(repo_pair.public_checkout, "branch", "--show-current") == ""
    # The gitlink is staged but not committed yet: the old ls-tree HEAD comparison is red in this window.
    assert git(repo_pair.parent, "ls-tree", "HEAD", "public").split()[2] != recorded
