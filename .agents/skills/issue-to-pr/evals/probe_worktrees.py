import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

parser = argparse.ArgumentParser(description="No-network Git worktree evaluation; only gh is stubbed.")
parser.add_argument("--output-dir", type=Path, required=True)
OUT = parser.parse_args().output_dir.resolve()
HELPER = Path(__file__).resolve().parents[1] / "scripts" / "resolve_issue.py"


def git(root: Path, *args: str, env: dict[str, str] | None = None) -> str:
    return subprocess.check_output(
        ["git", "-C", str(root), *args], text=True, env=env, stderr=subprocess.DEVNULL
    ).strip()


results: list[dict[str, str | bool]] = []
with tempfile.TemporaryDirectory(prefix="local-git-", dir=OUT) as directory:
    base = Path(directory)
    targets: dict[str, Path] = {}
    remotes: dict[str, Path] = {}
    expected_shas: dict[str, str] = {}
    for name in ("maatlog-poc", "maatlog"):
        seed = base / f"{name}-seed"
        seed.mkdir()
        git(seed, "init", "--quiet", "-b", "seed")
        git(seed, "config", "user.name", "Local evaluation")
        git(seed, "config", "user.email", "eval@example.invalid")
        (seed / "marker").write_text(name)
        git(seed, "add", "marker")
        git(seed, "commit", "--quiet", "-m", "initial fixture")
        remote = base / f"{name}-remote.git"
        subprocess.run(["git", "clone", "--quiet", "--bare", str(seed), str(remote)], check=True)
        git(remote, "update-ref", "refs/heads/main", git(seed, "rev-parse", "HEAD"))
        target = base / f"{name}-checkout"
        subprocess.run(["git", "clone", "--quiet", str(remote), str(target)], check=True)
        git(target, "remote", "set-url", "origin", f"https://github.com/usaturn/{name}.git")
        (seed / "new-main").write_text("changed after clone")
        git(seed, "add", "new-main")
        git(seed, "commit", "--quiet", "-m", "latest main fixture")
        sha = git(seed, "rev-parse", "HEAD")
        git(remote, "fetch", "--quiet", str(seed), "seed")
        git(remote, "update-ref", "refs/heads/main", sha)
        targets[f"usaturn/{name}"] = target
        remotes[f"usaturn/{name}"] = remote
        expected_shas[f"usaturn/{name}"] = sha
    bin_dir = base / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text(
        f"#!{sys.executable}\n"
        "import json,sys\n"
        "args=sys.argv[1:]\n"
        'assert args[:3] == ["issue","view","42"]\n'
        'repo=args[args.index("--repo")+1]\n'
        'print(json.dumps({"number":42,"state":"OPEN","title":"fixture","body":"fixture",'
        '"url":f"https://github.com/{repo}/issues/42"}))\n'
    )
    gh.chmod(0o755)
    helper_env = dict(os.environ, PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    env = dict(helper_env, GIT_CONFIG_COUNT="2")
    for index, (repo, remote) in enumerate(remotes.items()):
        env[f"GIT_CONFIG_KEY_{index}"] = f"url.{remote.as_uri()}.insteadOf"
        env[f"GIT_CONFIG_VALUE_{index}"] = f"https://github.com/{repo}.git"
    parent = targets["usaturn/maatlog-poc"]
    public = targets["usaturn/maatlog"]
    for label, cwd, argument, expected_repo in (
        ("parent-url", parent, "https://github.com/usaturn/maatlog-poc/issues/42", "usaturn/maatlog-poc"),
        ("public-url", parent, "https://github.com/usaturn/maatlog/issues/42", "usaturn/maatlog"),
        ("parent-number", parent, "#42", "usaturn/maatlog-poc"),
        ("public-number", public, "#42", "usaturn/maatlog"),
    ):
        try:
            payload = json.loads(
                subprocess.check_output([sys.executable, str(HELPER), argument], cwd=cwd, env=helper_env, text=True)
            )
        except (json.JSONDecodeError, subprocess.CalledProcessError) as exc:
            raise SystemExit(f"{label}: resolver evaluation failed: {exc}") from exc
        assert payload["repo"] == expected_repo
        target = targets[payload["repo"]]
        git(target, "fetch", "origin", "main", env=env)
        worktree = base / "worktrees" / label
        git(target, "worktree", "add", "-b", f"probe/{label}", str(worktree), "origin/main", env=env)
        head = git(worktree, "rev-parse", "HEAD")
        assert head == expected_shas[expected_repo]
        assert (worktree / "new-main").is_file()
        assert (worktree / "marker").read_text() == expected_repo.split("/")[1]
        results.append(
            {
                "input": argument,
                "cwd": label,
                "repo": payload["repo"],
                "base": "origin/main",
                "head": head,
                "latest_after_clone": True,
            }
        )
(OUT / "worktree-probe.json").write_text(json.dumps(results, indent=2))
print(json.dumps(results, indent=2))
