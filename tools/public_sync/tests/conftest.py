from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import pytest

from tools.public_sync.model import Manifest


@dataclass
class RepoPair:
    parent: Path
    parent_remote: Path
    public_remote: Path
    public_author: Path
    public_checkout: Path
    public_oid: str

    def git(self, repo: Path, *args: str) -> str:
        return subprocess.run(["git", *args], cwd=repo, check=True, text=True, capture_output=True).stdout.strip()

    def parent_head(self) -> str:
        return self.git(self.parent, "rev-parse", "HEAD")

    def remote_refs(self) -> str:
        return self.git(self.public_remote, "show-ref")

    def commit_public(self, relative: str, text: str) -> str:
        path = self.public_author / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        self.git(self.public_author, "add", relative)
        self.git(self.public_author, "commit", "-m", f"public: change {relative}")
        self.git(self.public_author, "push", "origin", "HEAD:main")
        return self.git(self.public_author, "rev-parse", "HEAD")

    def commit_parent(self, relative: str, text: str) -> str:
        path = self.parent / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        self.git(self.parent, "add", relative)
        self.git(self.parent, "commit", "-m", f"parent: change {relative}")
        return self.parent_head()


def _configure_identity(repo: Path) -> None:
    subprocess.run(
        ["git", "config", "user.name", "Test User"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "config", "user.email", "test@example.com"],
        cwd=repo,
        check=True,
        capture_output=True,
    )


@pytest.fixture
def repo_pair(tmp_path: Path) -> RepoPair:
    public_remote = tmp_path / "public.git"
    subprocess.run(
        ["git", "init", "--bare", "--initial-branch=main", str(public_remote)],
        check=True,
        capture_output=True,
    )

    public_author = tmp_path / "public_author"
    subprocess.run(
        ["git", "init", "--initial-branch=main", str(public_author)],
        check=True,
        capture_output=True,
    )
    _configure_identity(public_author)
    (public_author / "README.rst").write_text("public initial\n")
    subprocess.run(
        ["git", "add", "README.rst"],
        cwd=public_author,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "commit", "-m", "public: initial"],
        cwd=public_author,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "remote", "add", "origin", public_remote.as_uri()],
        cwd=public_author,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "push", "-u", "origin", "HEAD:main"],
        cwd=public_author,
        check=True,
        capture_output=True,
    )
    public_oid = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=public_author,
        check=True,
        text=True,
        capture_output=True,
    ).stdout.strip()

    parent = tmp_path / "parent"
    subprocess.run(
        ["git", "init", "--initial-branch=main", str(parent)],
        check=True,
        capture_output=True,
    )
    _configure_identity(parent)

    # Parent-owned scanner config: prepare_import / prepare_export fail closed
    # without it, mirroring the real repository layout.
    gitleaks_config = parent / "sync" / "gitleaks.toml"
    gitleaks_config.parent.mkdir(parents=True)
    gitleaks_config.write_text('title = "maatlog public sync"\n\n[extend]\nuseDefault = true\n')
    subprocess.run(
        ["git", "add", "sync/gitleaks.toml"],
        cwd=parent,
        check=True,
        capture_output=True,
    )

    public_checkout = parent / "public"
    subprocess.run(
        ["git", "clone", public_remote.as_uri(), str(public_checkout)],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "checkout", "--detach", public_oid],
        cwd=public_checkout,
        check=True,
        capture_output=True,
    )

    subprocess.run(
        [
            "git",
            "update-index",
            "--add",
            "--cacheinfo",
            f"160000,{public_oid},public",
        ],
        cwd=parent,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "commit", "-m", "parent: add public gitlink"],
        cwd=parent,
        check=True,
        capture_output=True,
    )

    parent_remote = tmp_path / "parent.git"
    subprocess.run(
        ["git", "init", "--bare", "--initial-branch=main", str(parent_remote)],
        check=True,
        capture_output=True,
    )
    pair = RepoPair(
        parent=parent,
        parent_remote=parent_remote,
        public_remote=public_remote,
        public_author=public_author,
        public_checkout=public_checkout,
        public_oid=public_oid,
    )
    pair.git(parent, "remote", "add", "origin", parent_remote.as_uri())
    pair.git(parent, "push", "-u", "origin", "HEAD:main")
    assert pair.git(parent, "rev-parse", "HEAD") == pair.git(parent, "rev-parse", "origin/main")
    return pair


@pytest.fixture
def manifest(repo_pair: RepoPair) -> Manifest:
    """Manifest matching the repository contract with the fixture public remote."""
    return Manifest(
        version=1,
        public_remote=repo_pair.public_remote.as_uri(),
        public_path=PurePosixPath("public"),
        shared=(
            PurePosixPath("src"),
            PurePosixPath("tests"),
            PurePosixPath("docs"),
            PurePosixPath("README.rst"),
            PurePosixPath("README.ja.rst"),
            PurePosixPath("pyproject.toml"),
            PurePosixPath("uv.lock"),
            PurePosixPath("LICENSE"),
            PurePosixPath("scripts/ci/verify.sh"),
            PurePosixPath(".nvmrc"),
            PurePosixPath(".prettierignore"),
            PurePosixPath("eslint.config.mjs"),
            PurePosixPath("package-lock.json"),
            PurePosixPath("package.json"),
            PurePosixPath("prettier.config.mjs"),
            PurePosixPath("stylelint.config.mjs"),
            PurePosixPath("tsconfig.json"),
        ),
        parent=(
            PurePosixPath(".agents"),
            PurePosixPath(".claude"),
            PurePosixPath(".codex"),
            PurePosixPath(".devcontainer"),
            PurePosixPath(".github"),
            PurePosixPath(".gitignore"),
            PurePosixPath(".gitmodules"),
            PurePosixPath(".mcp.json"),
            PurePosixPath(".superpowers"),
            PurePosixPath("CLAUDE.md"),
            PurePosixPath("opencode.json"),
            PurePosixPath("devenv"),
            PurePosixPath("public"),
            PurePosixPath("docs_draft"),
            PurePosixPath("reviews"),
            PurePosixPath("sync"),
            PurePosixPath("tools"),
        ),
        public=(
            PurePosixPath(".github"),
            PurePosixPath(".gitignore"),
            PurePosixPath(".gitattributes"),
            PurePosixPath("CODE_OF_CONDUCT.md"),
            PurePosixPath("CONTRIBUTING.md"),
            PurePosixPath("SECURITY.md"),
        ),
    )
