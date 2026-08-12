import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


def test_both_submodule_contracts_are_recorded() -> None:
    assert git(ROOT, "config", "-f", ".gitmodules", "--get", "submodule.devenv.path") == "devenv"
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
    assert git(ROOT, "ls-tree", "HEAD", "devenv").startswith("160000 commit ")
    assert git(ROOT, "ls-tree", "HEAD", "public").startswith("160000 commit ")


def test_public_checkout_is_detached_at_parent_gitlink() -> None:
    checkout = ROOT / "public"
    assert (checkout / ".git").exists(), (
        "public submodule is not initialized; run: "
        "git submodule update --init public"
    )
    fields = git(ROOT, "ls-tree", "HEAD", "public").split()
    assert fields[:2] == ["160000", "commit"]
    assert git(checkout, "rev-parse", "HEAD") == fields[2]
    assert git(checkout, "branch", "--show-current") == ""
