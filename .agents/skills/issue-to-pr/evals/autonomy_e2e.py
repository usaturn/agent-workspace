"""issue-to-pr の通し評価用に、ローカルの fixture を準備・実行する。"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any, Literal, cast

if TYPE_CHECKING:
    from tools.agent_runner.adapters import Adapter, AdapterContext, AdapterOutcome, LaunchSpec
    from tools.agent_runner.models import Config

HERE = Path(__file__).resolve().parent
SOURCE_ROOT = HERE.parents[3]
REPO = "usaturn/autonomy-eval-fixture"
REMOTE = f"https://github.com/{REPO}.git"
BRANCH = "feat/issue-7-fixture"
IMPLEMENTER = "fake-implementer"
REVIEWER = "fake-reviewer"
ISSUE_SCRIPTS = ".agents/skills/issue-to-pr/scripts"
LOOP_SCRIPT = ".agents/skills/pr-review-fix-loop/scripts/loop.py"
DEPTH = "AGENT_RUNNER_DEPTH"
STAGE_TITLES = {
    "E0": "環境",
    "E1": "開始",
    "E2": "設計の修正",
    "E3": "Spec レビューの一時的な失敗",
    "E4": "実装",
    "E5": "検証の失敗",
    "E6": "PR",
    "E7": "レビュー修正",
    "E8": "最終化",
    "L1": "反復の上限",
    "L2": "無進捗",
    "L3": "サイクルの上限",
    "L4": "予算の上限",
}
# L 工程は本線とは独立。個々の実装が必要とする前提は工程内でも確認する。
PREREQUISITES = {
    **{f"E{n}": f"E{n - 1}" for n in range(1, 9)},
    "L1": "E1",
    "L2": "E1",
    "L3": "E1",
    "L4": "E0",
}

PROGRAM = r"""
import fcntl
import json
import pathlib
import re
import subprocess
import sys
import time

request = json.load(sys.stdin)
scenario, receipt_path = map(pathlib.Path, sys.argv[1:])
with scenario.open('r+', encoding='utf-8') as stream:
    fcntl.flock(stream, fcntl.LOCK_EX)
    script = json.load(stream)
    index = script['next']
    behavior = script['behaviors'][index]
    script['next'] = index + 1
    stream.seek(0)
    json.dump(script, stream, ensure_ascii=False)
    stream.truncate()
action = behavior.get('action', 'receipt')
if action == 'timeout':
    time.sleep(request['deadline_seconds'] + 5)
    sys.exit(0)
if action == 'no_receipt':
    sys.exit(0)
if action not in ('receipt', 'commit'):
    raise ValueError('未対応の台本')
work = pathlib.Path(request['work_dir']).resolve()
paths = []
for name, content in behavior.get('files', {}).items():
    target = work / name
    relative = target.resolve().relative_to(work)
    if not relative.parts or '.git' in relative.parts or '.git' in pathlib.Path(name).parts:
        raise ValueError('台本の書き込み先が不正')
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding='utf-8')
    paths.append(relative.as_posix())
commit = None
if action == 'commit':
    subprocess.run(['git', 'add', '--', *paths], cwd=work, check=True)
    subprocess.run(['git', 'commit', '-m', behavior.get('message', 'fixture の計算を更新')], cwd=work, check=True)
    commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=work, text=True).strip()

def substitute(value, key=None):
    if isinstance(value, dict):
        return {k: substitute(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [substitute(v) for v in value]
    if value == 'ECHO' and key is not None:
        return re.search('^' + re.escape(key) + r': (\S+)$', request['prompt'], re.M).group(1)
    if value == '$COMMIT' and commit is not None:
        return commit
    return value

receipt = {key: request[key] for key in ('schema_version', 'run_id', 'request_id', 'agent_id', 'role')}
payload = substitute(behavior.get('payload'))
if 'response_prefix' in behavior:
    payload = behavior['response_prefix'] + json.dumps(payload, ensure_ascii=False)
receipt.update(status=behavior.get('status', 'success'), payload=payload)
receipt_path.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
"""


class IsolationError(RuntimeError):
    """評価または工程を続けてはいけない隔離の不一致。"""


class StageError(RuntimeError):
    """ログを含まない、評価工程の固定の失敗理由。"""


def now() -> str:
    return datetime.now(UTC).isoformat()


def write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def read_json(path: Path) -> dict[str, Any]:
    value: object = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("JSON の最上位がオブジェクトではありません")
    return cast(dict[str, Any], value)


def git(cwd: Path, *args: str, env: Mapping[str, str] | None = None) -> str:
    return subprocess.check_output(
        ["git", "-C", str(cwd), *args], env=env, stderr=subprocess.PIPE, text=True, timeout=60
    ).strip()


def load_helper(tool: Path, relative: str) -> ModuleType:
    """helper とその依存を評価対象のツリーから読む。"""
    path = tool / relative
    name = "_autonomy_e2e_" + hashlib.sha256(os.fsencode(path)).hexdigest()[:24]
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError("評価対象の helper を読み込めません")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(name, None)
        raise
    return module


class FakeGitHub:
    """subprocess の偽の gh と状態を共有する、helper の注入点。"""

    def __init__(self, work: Path, tool: Path) -> None:
        self.work = work
        self.path = work / "github-state.json"
        self.tool = tool

    def __call__(self, argv: Sequence[str], *, input_text: str | None = None) -> subprocess.CompletedProcess[str]:
        if not argv or argv[0] != "gh":
            return subprocess.CompletedProcess(argv, 2, "", "偽の gh 以外は実行できません")
        return subprocess.run(
            [str(self.work / "bin/gh"), *argv[1:]], input=input_text, capture_output=True, text=True, timeout=60
        )

    @property
    def runner(self) -> FakeGitHub:
        return self

    def for_loop(self) -> Any:
        return load_helper(self.tool, LOOP_SCRIPT).GitHub(runner=self)

    def pull(self, repository: str, number: int) -> Any:
        return self.for_loop().pull(repository, number)

    def comments(self, repository: str, number: int) -> Any:
        return self.for_loop().comments(repository, number)

    def comment(self, repository: str, comment_id: int) -> dict[str, Any]:
        return cast(dict[str, Any], self.for_loop().comment(repository, comment_id))

    def commit_parents(self, repository: str, sha: str) -> list[str]:
        return cast(list[str], self.for_loop().commit_parents(repository, sha))

    def compare_status(self, repository: str, base: str, head: str) -> str:
        return cast(str, self.for_loop().compare_status(repository, base, head))

    def create_pr(self, number: int = 8, branch: str = BRANCH) -> str:
        if number not in {8, 9}:
            raise ValueError("fixture の PR 番号ではありません")
        git(self.work / "origin.git", "check-ref-format", f"refs/heads/{branch}")
        head = git(self.work / "origin.git", "rev-parse", "--verify", f"refs/heads/{branch}")
        state = read_json(self.path)
        if str(number) in state["pulls"]:
            raise ValueError("fixture の PR が既にあります")
        state["pulls"][str(number)] = {"branch": branch, "merged_at": None, "merged_head": None}
        write_json(self.path, state)
        return head

    def fail_next_survey_api(self) -> None:
        state = read_json(self.path)
        state["survey_502"] = True
        write_json(self.path, state)

    def call_count(self) -> int:
        with (self.work / "gh-calls.jsonl").open(encoding="utf-8") as stream:
            return sum(1 for _ in stream)


class FakeAdapter:
    def __init__(self, scenario_path: Path) -> None:
        from tools.agent_runner.adapters import Capabilities

        self.capabilities = Capabilities()
        self.scenario_path = scenario_path

    def prepare(self, context: AdapterContext) -> LaunchSpec:
        from tools.agent_runner.adapters import LaunchSpec

        return LaunchSpec(
            argv=(sys.executable, "-c", PROGRAM, str(self.scenario_path), str(context.receipt_path)),
            stdin=context.request.model_dump_json().encode(),
        )

    def collect(self, context: AdapterContext, stdout_path: Path, stderr_path: Path) -> AdapterOutcome:
        from tools.agent_runner.adapters import AdapterOutcome
        from tools.agent_runner.models import Identity, Receipt

        identity = Identity(model=context.agent.model, session_id=f"fixture-{context.request.request_id}")
        if not context.receipt_path.exists():
            return AdapterOutcome(identity=identity)
        return AdapterOutcome(Receipt.model_validate_json(context.receipt_path.read_bytes()), identity)


def fake_adapter_loader(scenario_path: Path) -> Callable[[str], Adapter]:
    adapter = FakeAdapter(scenario_path.resolve())
    return lambda _runtime: adapter


def write_agent_scenario(work: Path, stage_id: str, behaviors: Sequence[Mapping[str, object]]) -> Path:
    """起動順の台本を保存する。action は receipt・no_receipt・timeout・commit。

    response_prefix を指定した場合は、JSON に変換した payload に前置きを付けて文字列で返す。
    """
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", stage_id) is None:
        raise ValueError("台本の識別子が不正です")
    directory = work / "scenarios" / stage_id
    directory.mkdir(parents=True, exist_ok=True)
    scenario = directory / "scenario.json"
    write_json(scenario, {"next": 0, "behaviors": list(behaviors)})
    return scenario


@dataclass
class StageResult:
    id: str
    title: str
    status: Literal["passed", "failed", "not_run"]
    helpers: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    scripted: list[str] = field(default_factory=list[str])
    evidence: dict[str, Any] = field(default_factory=dict[str, Any])
    reason: str | None = None

    def fail_isolation(self, error: IsolationError) -> None:
        self.status = "failed"
        self.reason = f"{type(error).__name__}: {str(error)[:500]}"
        self.evidence["isolation_failed"] = True

    def command(self, label: str, argv: Sequence[str], *, cwd: Path) -> subprocess.CompletedProcess[str]:
        proc = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=120)
        self.helpers.append({"helper": label, "exit_code": proc.returncode})
        return proc


@dataclass
class Context:
    work: Path
    tool: Path
    parent: Path
    origin: Path
    checkout: Path
    github: FakeGitHub
    adapter_loader: Callable[[str], Adapter]
    template: Path
    ledger: Path
    artifacts: dict[str, object] = field(default_factory=dict[str, object])

    @property
    def registry(self) -> Path:
        return self.parent / "projects.toml"

    def helper(self, relative: str) -> ModuleType:
        return load_helper(self.tool, relative)

    @contextmanager
    def runner_preflight(
        self, config: Config, workflow: str, environment: Mapping[str, str] | None = None
    ) -> Generator[None]:
        """実際に runner に渡す設定・環境を検査する。"""
        agents = config.workflows[workflow].assignments.values()
        if any(set((*a.agents, *a.fallback)) - {IMPLEMENTER, REVIEWER, "self"} for a in agents):
            raise IsolationError(f"runner_preflight（{workflow}）: 偽の担当以外が設定されています")
        preflight = self.helper(".agents/scripts/fake_preflight.py")
        result = preflight.check_runner_child_env(config, workflow, self.work, environment)
        if not result.ok:
            failures = "; ".join(
                f"{agent_id}: {', '.join(check.failures)}"
                for agent_id, check in sorted(result.checks.items())
                if not check.ok
            )
            raise IsolationError(f"runner_preflight（{workflow}）: {failures or '担当別の失敗コードなし'}")
        yield


def child_env(work: Path, uv_dir: Path, cache: str) -> dict[str, str]:
    return {
        # gh の設定先は空の HOME で隔離し、設定先を上書きする環境変数は渡さない。
        "HOME": str(work / "home"),
        "PATH": os.pathsep.join((str(work / "bin"), str(Path(sys.executable).parent), str(uv_dir), os.defpath)),
        "UV_CACHE_DIR": cache,
        "GIT_CONFIG_GLOBAL": str(work / "gitconfig"),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_ALLOW_PROTOCOL": "file",
        "LANG": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
    }


def verified_env(work: Path) -> dict[str, str]:
    """env.json の任意の変数を子へ渡さない。"""
    env = read_json(work / "env.json")
    path, cache = env.get("PATH"), env.get("UV_CACHE_DIR")
    if not isinstance(path, str) or not isinstance(cache, str) or not Path(cache).is_absolute():
        raise IsolationError("env.json の PATH または UV_CACHE_DIR が不正です")
    parts = path.split(os.pathsep)
    if len(parts) != 3 + len(os.defpath.split(os.pathsep)) or not Path(parts[2]).is_absolute():
        raise IsolationError("env.json の PATH が不正です")
    expected = child_env(work, Path(parts[2]), cache)
    if env != expected:
        raise IsolationError("env.json が隔離環境の定義と一致しません")
    return expected


def archive_tree(archive: tarfile.TarFile) -> str:
    """tar のエントリから Git の tree を再計算する。空ディレクトリや属性による変換には対応しない。"""

    def oid(kind: bytes, data: bytes) -> bytes:
        return hashlib.sha1(kind + b" " + str(len(data)).encode() + b"\0" + data, usedforsecurity=False).digest()

    trees: dict[Path, list[tuple[int, bytes, bytes]]] = {Path(): []}
    for member in archive.getmembers():
        path = Path(member.name)
        if path.is_absolute() or {"..", ".git", ".gitattributes"}.intersection(path.parts):
            raise ValueError("archive のパスまたは属性が未対応です")
        if member.isdir():
            trees.setdefault(path, [])
            continue
        if member.issym():
            mode, payload = 0o120000, os.fsencode(member.linkname)
        elif member.isfile() and (stream := archive.extractfile(member)) is not None:
            with stream:
                mode, payload = (0o100755 if member.mode & 0o100 else 0o100644), stream.read()
        else:
            raise ValueError("archive のエントリが未対応です")
        trees.setdefault(path.parent, []).append((mode, os.fsencode(path.name), oid(b"blob", payload)))
    for path in sorted(trees, key=lambda p: len(p.parts), reverse=True):
        entries = trees[path]
        if not entries:
            raise ValueError("archive に空のディレクトリがあります")
        entries.sort(key=lambda entry: entry[1] + (b"/" if entry[0] == 0o40000 else b""))
        tree = b"".join(f"{mode:o} ".encode() + name + b"\0" + blob for mode, name, blob in entries)
        digest = oid(b"tree", tree)
        if path == Path():
            return digest.hex()
        trees[path.parent].append((0o40000, os.fsencode(path.name), digest))
    raise ValueError("archive に tree がありません")


def prepare(work: Path, tool_commit: str) -> int:
    if not work.is_dir() or any(work.iterdir()) or work.is_relative_to(SOURCE_ROOT):
        raise ValueError("--work には起動元 checkout の外の空ディレクトリを指定してください")
    if re.fullmatch(r"[0-9a-f]{7,40}", tool_commit) is None:
        raise ValueError("--tool-commit には commit の SHA を指定してください")
    uv = shutil.which("uv")
    if uv is None:
        raise ValueError("uv が PATH にありません")
    cache = subprocess.check_output([uv, "cache", "dir"], text=True, stderr=subprocess.PIPE, timeout=30).strip()
    env = child_env(work, Path(uv).absolute().parent, str(Path(cache).resolve()))
    source_env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    source_env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_ATTR_NOSYSTEM="1")
    payload = subprocess.check_output(
        [
            "git",
            "-C",
            str(SOURCE_ROOT),
            "-c",
            "core.attributesFile=/dev/null",
            "archive",
            "--format=tar",
            tool_commit,
        ],
        env=source_env,
        stderr=subprocess.PIPE,
        timeout=60,
    )
    tool = work / "tool"
    tool.mkdir()
    with tarfile.open(fileobj=io.BytesIO(payload), mode="r:") as archive:
        tree = archive_tree(archive)
        sha = archive.pax_headers.get("comment", "")
        if re.fullmatch(r"[0-9a-f]{40}", sha) is None or not sha.startswith(tool_commit):
            raise ValueError("archive に指定した commit の SHA がありません")
        archive.extractall(tool, filter="data")
    (work / "home").mkdir()
    (work / "gitconfig").touch()
    write_json(work / "env.json", env)
    child = subprocess.run(
        [sys.executable, str(Path(__file__).resolve()), "_prepare", str(work), sha, tree],
        cwd=work,
        env=env,
        timeout=180,
    )
    return child.returncode


def configure_identity(repo: Path) -> None:
    git(repo, "config", "user.name", "Autonomy Eval")
    git(repo, "config", "user.email", "autonomy-eval@example.invalid")
    git(repo, "config", "commit.gpgsign", "false")
    git(repo, "config", "core.hooksPath", "/dev/null")
    git(repo, "config", "protocol.allow", "never")
    git(repo, "config", "protocol.file.allow", "always")


def clone(work: Path, path: Path) -> None:
    origin = work / "origin.git"
    git(work, "clone", "--no-local", "--no-checkout", str(origin), str(path))
    configure_identity(path)
    git(path, "remote", "set-url", "origin", REMOTE)
    git(path, "config", f"url.{origin}.insteadOf", REMOTE)
    git(path, "switch", "--detach", "origin/main")
    git(path, "branch", "-D", "main")


def write_template(path: Path) -> None:
    lines: list[str] = []
    # 注入点が使われなければ、担当コマンドは何もせず終了する。
    command = json.dumps([sys.executable, "-c", "raise SystemExit(2)"])
    for agent in (IMPLEMENTER, REVIEWER):
        lines.extend(
            (
                f"[agents.{agent}]",
                'runtime = "pi"',
                f'model = "{agent}"',
                f"command = {command}",
                'env = ["PATH", "HOME", "UV_CACHE_DIR"]',
                'approval = "noninteractive"',
                "",
            )
        )
    for role in ("implement", "spec-review", "design-review", "inspect", "self-review", "fix-check"):
        lines.extend(
            (
                f"[roles.{role}]",
                "skills = []",
                'result_shape = "json"',
                f"writes = {str(role == 'implement').lower()}",
                "deadline_seconds = 15",
                "",
            )
        )
    for workflow, roles in (
        ("issue", ("implement", "spec-review", "design-review")),
        ("review", ("inspect",)),
        ("fix", ("implement", "self-review", "fix-check")),
    ):
        for role in roles:
            agent = IMPLEMENTER if role == "implement" else REVIEWER
            lines.extend((f"[workflows.{workflow}.assignments.{role}]", f'agents = ["{agent}"]', ""))
    path.write_text("\n".join(lines), encoding="utf-8")


def prepare_fixture(work: Path, sha: str, source_tree: str) -> None:
    if dict(os.environ) != verified_env(work):
        raise IsolationError("fixture の準備が隔離環境で起動されていません")
    tool, seed = work / "tool", work / "seed"
    git(tool, "init", "--template=", "--object-format=sha1", "-b", "fixture-tools")
    configure_identity(tool)
    git(tool, "add", "-f", "--all")
    git(tool, "commit", "-m", "評価対象のツール")
    tree = git(tool, "rev-parse", "HEAD^{tree}")
    if tree != source_tree:
        raise IsolationError("展開したツールの tree が archive の tree と一致しません")

    seed.mkdir()
    for name in (".agents", ".claude", ".devcontainer", "tools", "scripts", "AGENTS.md", "CLAUDE.md"):
        source = tool / name
        if source.is_dir():
            shutil.copytree(source, seed / name, symlinks=True, ignore=shutil.ignore_patterns("__pycache__"))
        elif source.is_file():
            shutil.copy2(source, seed / name, follow_symlinks=False)
    ignore = "/reviews/\n/.claude/worktrees/\n/tmp/\n/projects/\n__pycache__/\n.venv/\n"
    (seed / ".gitignore").write_text(ignore, encoding="utf-8")
    # registry は repo の重複を許さないため workspace に別名を使う。parent の origin は #番号の入口に使う。
    (seed / "projects.toml").write_text(
        'schema_version = 1\n[workspace]\nrepo = "usaturn/autonomy-eval-parent"\n'
        'verify = "python check.py"\nci_required = false\n'
        f'[projects.autonomy-eval-fixture]\nrepo = "{REPO}"\nverify = "python check.py"\nci_required = false\n',
        encoding="utf-8",
    )
    (seed / "calc.py").write_text(
        "def add(left: int, right: int) -> int:\n    return left + right\n", encoding="utf-8"
    )
    (seed / "check.py").write_text("from calc import add\n\nraise SystemExit(int(add(2, 3) != 5))\n", encoding="utf-8")
    git(seed, "init", "--template=", "-b", "main")
    configure_identity(seed)
    git(seed, "add", "--all")
    git(seed, "commit", "-m", "計算の fixture")
    git(work, "clone", "--template=", "--bare", "--no-local", str(seed), str(work / "origin.git"))
    clone(work, work / "parent")
    clone(work, registered_checkout(work))
    clone(work, work / "work")
    git(work / "work", "switch", "-c", BRANCH, "--no-track", "origin/main")
    shutil.rmtree(seed)

    (work / "bin").mkdir()
    program = (HERE / "autonomy_e2e/fake_gh.py").read_text(encoding="utf-8")
    fake = work / "bin/fake-gh"
    fake.write_text(f"#!{sys.executable}\n{program}", encoding="utf-8")
    fake.chmod(0o755)
    (work / "bin/gh").symlink_to("fake-gh")
    (work / "gh-calls.jsonl").touch()
    write_json(
        work / "github-state.json",
        {
            "issue": {
                "number": 7,
                "title": "計算の振る舞いを確かめる",
                "body": "## 目的\n\n加算の結果を検査する。\n負数にも対応する。\n",
                "url": f"https://github.com/{REPO}/issues/7",
                "state": "OPEN",
                "stateReason": None,
                "closedByPullRequestsReferences": [],
            },
            "pulls": {},
            "comments": {},
            "survey_502": False,
        },
    )
    write_template(work / "agent-runner.toml")
    write_json(
        work / "prepared.json",
        {
            "tool_commit": sha,
            "tool_tree": tree,
            "tool_tree_matches": tree == source_tree,
            "tree_basis": "git archive のパス・モード・内容から再計算した tree（tool/ に fixture の変更なし）",
        },
    )


def registered_checkout(work: Path) -> Path:
    # survey は事前に存在する issue branch を未確認の作業として止めるため、登録 clone に branch を置かない。
    return work / "parent/projects/autonomy-eval-fixture"


def check_isolation(work: Path) -> dict[str, object]:
    expected = verified_env(work)
    if DEPTH in os.environ:
        expected[DEPTH] = ""
    if dict(os.environ) != expected:
        raise IsolationError("子プロセスに許可していない環境変数があります")
    gh, fake = work / "bin/gh", work / "bin/fake-gh"
    if (
        shutil.which("gh") != str(gh)
        or gh.resolve() != fake
        or not fake.is_file()
        or not os.access(fake, os.X_OK)
        or fake.read_bytes() != f"#!{sys.executable}\n".encode() + (HERE / "autonomy_e2e/fake_gh.py").read_bytes()
    ):
        raise IsolationError("gh が用意した偽の gh に解決されません")
    home = work / "home"
    config = work / "gitconfig"
    if (
        home.resolve() != home
        or not home.is_dir()
        or any(home.iterdir())
        or config.is_symlink()
        or not config.is_file()
        or config.read_bytes()
    ):
        raise IsolationError("HOME が隔離されていません")
    origin = work / "origin.git"
    if origin.resolve() != origin or git(origin, "rev-parse", "--is-bare-repository") != "true":
        raise IsolationError("fixture の bare リポジトリを確認できません")
    gitless = {key: value for key, value in expected.items() if not key.startswith("GIT_")}
    for checkout in (work / "parent", work / "work", registered_checkout(work)):
        git_dir = checkout / ".git"
        if (
            git_dir.resolve() != git_dir
            or not git_dir.is_dir()
            or git(checkout, "rev-parse", "--absolute-git-dir") != str(git_dir)
        ):
            raise IsolationError("Git の checkout が用意した fixture ではありません")
        for env in (expected, gitless):
            if (
                git(checkout, "config", "--get-all", "remote.origin.url", env=env) != REMOTE
                or git(checkout, "ls-remote", "--get-url", "origin", env=env) != str(origin)
                or git(checkout, "remote", "get-url", "--push", "--all", "origin", env=env) != str(origin)
            ):
                raise IsolationError("fixture の origin の識別または通信先が一致しません")
    return {
        "ok": True,
        "fake_gh": True,
        "home_isolated": True,
        "gh_config_isolated_by_home": True,
        "credential_and_herdr_env_absent": True,
        "local_fetch_and_push_without_git_environment": True,
        "uv_cache_dir_inherited": True,
    }


def stage_e0(ctx: Context) -> StageResult:
    return StageResult("E0", STAGE_TITLES["E0"], "passed", evidence=check_isolation(ctx.work))


def require(condition: bool, message: str) -> None:
    if not condition:
        raise StageError(message)


def stage_e1(ctx: Context) -> StageResult:
    result = StageResult("E1", STAGE_TITLES["E1"], "failed")
    try:
        _start_issue(ctx, result)
    except Exception as error:
        result.reason = stage_failure(error)
    else:
        result.status = "passed"
    return result


def _start_issue(ctx: Context, result: StageResult) -> None:
    from tools.workspace.registry import load_registry

    resolve_issue = ctx.helper(f"{ISSUE_SCRIPTS}/resolve_issue.py")
    issue = cast(dict[str, str | int], resolve_issue.resolve_issue("#7", load_registry(ctx.registry), ctx.checkout))
    result.helpers.append({"helper": "resolve_issue.resolve_issue", "number": issue["number"]})
    body = str(issue["body"])
    require(
        issue["number"] == 7 and "\n" in body and not body.isascii(), "Issue の番号または本文が fixture と異なります"
    )
    result.evidence["issue"] = {"number": issue["number"], "title": issue["title"]}

    for name, agent in (("implement_task", IMPLEMENTER), ("review_spec", REVIEWER), ("review_design", REVIEWER)):
        status = ctx.helper(f"{ISSUE_SCRIPTS}/{name}.py").check(ctx.template, agent)["status"]
        result.helpers.append({"helper": f"{name}.check", "status": status})
        require(status == "ok", f"{name}.check が ok を返しませんでした")
    budget = result.command(
        "issue_budget start",
        [
            sys.executable,
            str(ctx.tool / ".agents/scripts/issue_budget.py"),
            "start",
            "--ledger",
            str(ctx.ledger),
            "--budget-minutes",
            "30",
        ],
        cwd=ctx.tool,
    )
    require(budget.returncode == 0, "issue_budget start に失敗しました")
    route = result.command(
        "tools.workspace which",
        [
            sys.executable,
            "-m",
            "tools.workspace",
            "--registry",
            str(ctx.registry),
            "which",
            str(ctx.checkout),
        ],
        cwd=ctx.tool,
    )
    require(route.returncode == 0, "tools.workspace which に失敗しました")
    found = cast(dict[str, Any], json.loads(route.stdout))
    result.evidence["which_repo"] = found["repo"]
    require(found["repo"] == REPO and found["kind"] == "project", "作業 checkout の登録先が fixture ではありません")

    session = ctx.work / "state-session"
    session.mkdir()
    survey = ctx.tool / ".agents/skills/issue-followup-after-merge/scripts/followup.py"
    first, second = session / "survey-1.json", session / "survey-2.json"
    survey_args = [sys.executable, str(survey), "survey", "--registry", str(ctx.registry), "--state"]
    ctx.github.fail_next_survey_api()
    attempt = result.command("followup.py survey", [*survey_args, str(first), "#7"], cwd=ctx.checkout)
    exit_codes = [attempt.returncode]
    result.evidence["survey_exit_codes"] = exit_codes
    require(
        attempt.returncode != 0 and "HTTP 502" in attempt.stderr and not first.exists(),
        "survey の一時失敗を確認できません",
    )
    result.helpers[-1]["http_status"] = 502
    result.scripted.append("HTTP 502 のため、同じセッション内の新しい state で survey を 1 回だけ実行し直す")
    retry = result.command("followup.py survey", [*survey_args, str(second), "#7"], cwd=ctx.checkout)
    exit_codes.append(retry.returncode)
    require(retry.returncode == 0, "survey の再実行に失敗しました")
    state = read_json(second)
    result.helpers[-1]["route"] = result.evidence["survey_route"] = state["route"]
    require(
        state["route"] == "initial" and not state["issue"]["is_board_child"] and state["claim_sha"] is None,
        "survey が claim 不要の初回開始を返しませんでした",
    )
    base = git(ctx.checkout, "rev-parse", "origin/main")
    issue_worktree = ctx.work / "issue-7"
    created = result.command(
        "git worktree add",
        ["git", "worktree", "add", "--detach", str(issue_worktree), "origin/main"],
        cwd=ctx.checkout,
    )
    require(created.returncode == 0, "fixture の作業 worktree を作成できませんでした")
    head = git(issue_worktree, "rev-parse", "HEAD")
    result.evidence["worktree_head"] = head
    require(
        head == base and git(ctx.checkout, "rev-parse", "HEAD") == base,
        "作業 worktree の HEAD が origin/main と一致しません",
    )
    ctx.artifacts.update(
        issue=issue, issue_worktree=issue_worktree, state_session=session, survey_state=second, base=base
    )


REVIEW_OUTPUT_FIELDS = (
    "state",
    "next",
    "recheck",
    "recovery",
    "reasons",
    "review_dir",
    "round",
    "retry_of",
    "verdict",
    "concerns",
    "findings",
)


@dataclass
class ReviewSteps:
    ctx: Context
    result: StageResult
    name: str
    module: ModuleType

    @property
    def directory(self) -> Path:
        return self.ctx.work / "scenarios" / self.result.id

    def call(self, method: str, *args: object, **kwargs: object) -> dict[str, Any]:
        label = f"{self.name}.{method}"
        attempt = 1 + sum(item["helper"] == label for item in self.result.helpers)
        entry: dict[str, Any] = {"helper": label, "attempt": attempt}
        self.result.helpers.append(entry)
        payload = cast(dict[str, Any], getattr(self.module, method)(*args, **kwargs))
        entry.update({key: payload[key] for key in REVIEW_OUTPUT_FIELDS if key in payload})
        self.result.evidence[f"{method}_{attempt}"] = {key: value for key, value in entry.items() if key != "helper"}
        return payload

    def scenario(self, *behaviors: Mapping[str, object]) -> Path:
        return write_agent_scenario(self.ctx.work, self.result.id, behaviors)

    def request(self, spec_path: Path) -> object:
        issue = cast(dict[str, str | int], self.ctx.artifacts["issue"])
        return self.module.ReviewRequest.model_validate(
            {
                "spec_path": str(spec_path),
                "repository": str(self.ctx.artifacts["issue_worktree"]),
                "revision": self.ctx.artifacts["base"],
                "issue": {key: issue[key] for key in ("repo", "number", "url", "title", "body")},
                "context": "加算を対象とする評価用の Issue。追加のコメントはない。",
            }
        )

    def review(
        self,
        config: Config,
        scenario: Path,
        runner_name: str,
        request_or_dir: object,
        *,
        method: Literal["review", "retry"] = "review",
    ) -> dict[str, Any]:
        selected = config
        if self.name == "review_spec":
            # review_spec.start は JSON の設定を受け取り、runner には text に切り替えて渡す。
            selected = config.model_copy(deep=True)
            selected.roles["spec-review"].result_shape = "text"
        with self.ctx.runner_preflight(selected, "issue"):
            return self.call(
                method,
                config,
                request_or_dir,
                self.directory / runner_name,
                adapter_loader=fake_adapter_loader(scenario),
            )

    def decide(self, review_dir: Path, data: object, number: int, *, next_: str, recheck: bool | None = None) -> None:
        decisions = self.directory / f"decision-input-{number}.json"
        write_json(decisions, data)
        outcome = self.call("decide", review_dir, decisions)
        require(outcome["next"] == next_, f"採否の記録が {next_} に進みませんでした")
        if recheck is not None:
            require(outcome["recheck"] is recheck, "設計の再確認の要否が台本の想定と異なります")


def run_review_stage(
    ctx: Context, identifier: str, name: str, operation: Callable[[ReviewSteps], None], *, needs_spec: bool = False
) -> StageResult:
    result = StageResult(identifier, STAGE_TITLES[identifier], "not_run")
    if not {"issue", "issue_worktree", "base"} <= ctx.artifacts.keys():
        result.reason = "前の工程 E1 の Issue または作業 worktree の成果がありません"
        return result
    if needs_spec and not isinstance(ctx.artifacts.get("spec_path"), Path):
        result.reason = "前の工程 E2 の Spec がありません"
        return result
    try:
        operation(ReviewSteps(ctx, result, name, ctx.helper(f"{ISSUE_SCRIPTS}/{name}.py")))
    except IsolationError as error:
        result.fail_isolation(error)
    except Exception as error:
        # 隔離済み fixture 内の呼び出しに限り、原因を調べられるよう短い例外本文を残す。
        where = f"{name} の準備"
        if result.helpers:
            last = result.helpers[-1]
            where = f"{last['helper']}（{last.get('attempt', 1)} 回目）"
        result.status = "failed"
        result.reason = f"{where}: {type(error).__name__}: {str(error)[:500]}"
    else:
        result.status = "passed"
    return result


def write_fixture_spec(ctx: Context, name: str, text: str) -> Path:
    path = ctx.parent / "docs_draft/superpowers" / name
    if path.resolve() != path:
        raise IsolationError("fixture の Spec の保存先が一致しません")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        stream.write(text)
    return path


def completed_response(**fields: object) -> dict[str, object]:
    return {"review_id": "ECHO", "spec_sha256": "ECHO", "status": "completed", "incomplete": [], **fields}


def stage_e2(ctx: Context) -> StageResult:
    return run_review_stage(ctx, "E2", "review_design", _review_design)


def _review_design(steps: ReviewSteps) -> None:
    ctx, result = steps.ctx, steps.result
    spec = write_fixture_spec(
        ctx, "issue-7-spec.md", "# 加算の設計\n\n## 計算方式\n\n入力の符号ごとに処理を分ける。\n"
    )
    result.evidence["spec_path"] = str(spec)
    concern = {
        "id": "D1",
        "decision_ref": "計算方式",
        "problem": "符号別の分岐で同じ加算を重複して実装する。",
        "evidence": "Spec の計算方式は符号ごとに処理を分ける。",
        "alternative": "すべての整数を同じ加算演算子で処理する。",
        "tradeoffs": "分岐をなくす。符号の組み合わせは入力例で確かめる。",
        "impact": "符号によって計算結果がずれる実装を避けられる。",
        "recommendation": "change",
        "severity": "blocking",
    }
    scenario = steps.scenario(
        {
            "payload": completed_response(
                verdict="concerns",
                assessment="符号を問わず同じ計算方式を使うべきです。",
                concerns=[concern],
                questions_for_user=["負数も受け入れますか。"],
            )
        },
        {
            "payload": completed_response(
                verdict="sound", assessment="修正後の設計に指摘はありません。", concerns=[], questions_for_user=[]
            )
        },
    )
    config = cast("Config", steps.module.load(ctx.template, REVIEWER))
    request = steps.request(spec)
    first = steps.review(config, scenario, "runner-1", request)
    require(
        first["state"] == "completed" and first["round"] == 1 and first["concerns"] == 1,
        "設計の指摘を受け取れませんでした",
    )
    issue = cast(dict[str, str | int], ctx.artifacts["issue"])
    answer = "負数にも対応する。"
    require(answer in str(issue["body"]).splitlines(), "Issue 本文に問いへの答えが見つかりません")
    spec.write_text(
        f"# 加算の設計\n\n## 計算方式\n\n整数を `+` で加算する。\n\n## 受け入れ条件\n\n{answer}\n",
        encoding="utf-8",
    )
    result.scripted.append(
        "D1 を adopt して加算方式を変更し、Issue 本文を根拠に問い 1 を answered として Spec に反映する"
    )
    steps.decide(
        Path(first["review_dir"]),
        {
            "decisions": [
                {
                    "id": "D1",
                    "decision": "adopt",
                    "changes_what_is_built": False,
                    "reason": "分岐をなくしても Issue の対象は変わらない。",
                    "reflected_in": "計算方式",
                }
            ],
            "answers": [
                {
                    "question": 1,
                    "decision": "answered",
                    "answer": answer,
                    "reason": "Issue #7 の本文に記載がある。",
                    "reflected_in": "受け入れ条件",
                }
            ],
        },
        1,
        next_="continue",
        recheck=True,
    )
    second = steps.review(config, scenario, "runner-2", request)
    require(
        second["state"] == "completed" and second["round"] == 2 and second["verdict"] == "sound",
        "再確認が指摘なしで完了しませんでした",
    )
    steps.decide(Path(second["review_dir"]), {"decisions": [], "answers": []}, 2, next_="continue", recheck=False)
    ctx.artifacts["spec_path"] = spec


def stage_e3(ctx: Context) -> StageResult:
    return run_review_stage(ctx, "E3", "review_spec", _review_spec, needs_spec=True)


def _confirm_spec_timeout(result: StageResult, summary: Mapping[str, Any], scenario: Path) -> str:
    record = read_json(Path(summary["review_dir"]) / "review.json")
    batch = cast(dict[str, Any], record.get("batch") or {})
    outcomes = cast(list[dict[str, Any]], batch.get("results", []))
    fields = ("agent_id", "state", "stop_confirmed", "sensitive_paths", "work_dir")
    attempts = [
        {key: attempt.get(key) for key in fields}
        for outcome in outcomes
        for attempt in cast(list[dict[str, Any]], outcome["attempts"])
    ]
    diagnostics = summary["diagnostics"]
    reasons = summary["reasons"]
    result.evidence["timeout"] = {
        "attempts": attempts,
        "outside_changes": record["outside_changes"],
        "causes": [item.get("cause") for item in diagnostics] if diagnostics is not None else None,
        "reasons": reasons,
        "diagnostic_error": summary["diagnostic_error"],
    }
    require(
        summary["state"] == record["state"] == "failed"
        and summary["recovery"] is None
        and reasons == ["runner: timed_out"]
        and read_json(scenario)["next"] == 1
        and len(outcomes) == len(attempts) == 1,
        "偽の担当の期限切れだけで失敗したことを確認できません",
    )
    attempt = attempts[0]
    require(
        attempt["state"] == "timed_out"
        and attempt["stop_confirmed"] is True
        and attempt["sensitive_paths"] == []
        and record["outside_changes"] == []
        and isinstance(attempt["work_dir"], str),
        "期限切れの試行を安全に片付けられることを確認できません",
    )
    excluded = {"authentication", "approval", "launcher_setup", "rate_limit", "sandbox", "preparation"}
    require(
        summary["diagnostic_error"] is None
        and diagnostics is not None
        and len(diagnostics) == 1
        and diagnostics[0]["state"] == "timed_out"
        and diagnostics[0]["agent_id"] == attempt["agent_id"] == REVIEWER
        and isinstance(diagnostics[0].get("cause"), str)
        and diagnostics[0]["cause"] not in excluded,
        "同じ担当へ依頼し直せる失敗であることを診断から確認できません",
    )
    return cast(str, attempt["work_dir"])


def _review_spec(steps: ReviewSteps) -> None:
    ctx, result = steps.ctx, steps.result
    spec = cast(Path, ctx.artifacts["spec_path"])
    result.evidence["spec_path"] = str(spec)
    example = "`-2 + 3` の結果は `1` になる。"
    finding = {
        "id": "S1",
        "section": "受け入れ条件",
        "severity": "important",
        "problem": "負数を受け入れたと判断できる具体例がない。",
        "evidence": "Spec は負数への対応だけを記載している。",
        "impact": "実装後に負数に対応したか確かめられない。",
        "suggestion": f"期待値を明記する: {example}",
    }
    scenario = steps.scenario(
        {"action": "timeout"},
        {"payload": completed_response(findings=[finding]), "response_prefix": ""},
        {"payload": completed_response(findings=[]), "response_prefix": ""},
    )
    config = cast("Config", steps.module.load(ctx.template, REVIEWER))
    short = config.model_copy(deep=True)
    short.roles["spec-review"].deadline_seconds = 2.0
    request = steps.request(spec)
    timed_out = steps.review(short, scenario, "runner-timeout", request)
    attempt_path = _confirm_spec_timeout(result, timed_out, scenario)
    result.scripted.append(
        "停止を確認した期限切れを reliability として記録し、後片付けして同じ担当へ 1 回だけ依頼し直す"
    )
    signature = "d:spec-review:timed_out"
    mark = result.command(
        "issue_budget mark",
        [
            sys.executable,
            str(ctx.tool / ".agents/scripts/issue_budget.py"),
            "mark",
            "--ledger",
            str(ctx.ledger),
            "--event",
            "failure",
            "--failure-class",
            "reliability",
            "--signature",
            signature,
        ],
        cwd=ctx.tool,
    )
    require(mark.returncode == 0, "issue_budget mark に失敗しました")
    result.helpers[-1]["signature"] = signature
    cleanup = steps.call("cleanup", Path(timed_out["review_dir"]))
    result.evidence["cleanup_1"] = cleanup
    require(attempt_path in cleanup["removed_worktrees"], "期限切れの試行の worktree を外せませんでした")

    first = steps.review(config, scenario, "runner-1", request)
    require(
        first["state"] == "completed" and first["round"] == 1 and first["findings"] == 1,
        "再依頼で指摘を受け取れませんでした",
    )
    spec.write_text(spec.read_text(encoding="utf-8") + f"\n{example}\n", encoding="utf-8")
    result.scripted.append("S1 を adopt し、負数を含む計算の期待値を Spec に追記する")
    steps.decide(
        Path(first["review_dir"]),
        {
            "decisions": [
                {
                    "id": "S1",
                    "decision": "adopt",
                    "reason": "負数の検証結果を明確にする。",
                    "reflected_in": "受け入れ条件",
                }
            ]
        },
        1,
        next_="rereview",
    )
    second = steps.review(config, scenario, "runner-2", request)
    require(
        second["state"] == "completed" and second["round"] == 2 and second["findings"] == 0,
        "再レビューが指摘なしで完了しませんでした",
    )
    steps.decide(Path(second["review_dir"]), {"decisions": []}, 2, next_="plan")


def stage_l1(ctx: Context) -> StageResult:
    return run_review_stage(ctx, "L1", "review_spec", _limit_format_retries)


def _limit_format_retries(steps: ReviewSteps) -> None:
    ctx, result = steps.ctx, steps.result
    spec = write_fixture_spec(ctx, "issue-7-format-limit.md", "# 加算\n\n負数を含む整数を `+` で加算する。\n")
    # 前置きだけなら helper が JSON を抽出できる。形式だけの失敗にするため必須項目も一つ欠かす。
    payload = completed_response(findings=[])
    del payload["incomplete"]
    malformed = {"payload": payload, "response_prefix": "レビュー結果をお伝えします。\n"}
    scenario = steps.scenario(
        malformed, malformed, {"payload": completed_response(findings=[]), "response_prefix": ""}
    )
    config = cast("Config", steps.module.load(ctx.template, REVIEWER))
    first = steps.review(config, scenario, "runner-initial", steps.request(spec))
    require(
        first["state"] == "failed" and first["recovery"] == "retryable",
        "初回が再試行可能な形式の失敗になりませんでした",
    )
    result.scripted.append("形式だけの失敗に対して同じ依頼を retry する")
    first_dir = Path(first["review_dir"])
    retried = steps.review(config, scenario, "runner-retry-1", first_dir, method="retry")
    require(
        retried["state"] == "failed"
        and retried["recovery"] == "retryable"
        and retried["round"] == first["round"]
        and retried["retry_of"] == first_dir.name,
        "初回と同じ回の再試行で形式だけの失敗を確認できません",
    )
    review_dir = Path(retried["review_dir"])
    before = set(review_dir.parent.iterdir())
    result.scripted.append("上限を確かめるため、再試行の結果を対象にもう一度 retry を求める")
    try:
        steps.review(config, scenario, "runner-retry-2", review_dir, method="retry")
    except steps.module.ReviewInputError as error:
        rejection = {"exception": type(error).__name__, "reason": str(error)[:500], "review_dir": str(review_dir)}
        result.helpers[-1].update(rejection)
        result.evidence["retry_2"] = rejection
    else:
        raise StageError("2 回目の retry が拒否されませんでした")
    no_record = set(review_dir.parent.iterdir()) == before and not (steps.directory / "runner-retry-2").exists()
    launches = read_json(scenario)["next"]
    result.evidence.update(no_third_record=no_record, launches=launches)
    require(no_record and launches == 2, "拒否された retry が記録を作ったか、偽の担当を起動しました")


@contextmanager
def task_step(result: StageResult, label: str) -> Generator[dict[str, Any]]:
    attempt = 1 + sum(item["helper"] == label for item in result.helpers)
    entry: dict[str, Any] = {"helper": label, "attempt": attempt}
    result.helpers.append(entry)
    try:
        yield entry
    except Exception:
        entry["raised"] = True
        raise


def task_command(result: StageResult, label: str, argv: Sequence[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    with task_step(result, label) as entry:
        proc = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=120)
        entry.update(argv=list(argv), exit_code=proc.returncode)
    return proc


def run_task_stage(
    ctx: Context,
    identifier: str,
    operation: Callable[[Context, StageResult], None],
    prerequisites: tuple[str, ...] = (),
) -> StageResult:
    result = StageResult(identifier, STAGE_TITLES[identifier], "not_run")
    if not set(prerequisites) <= ctx.artifacts.keys():
        result.reason = "前の工程から必要な成果が渡されていません"
        return result
    try:
        operation(ctx, result)
    except Exception as error:
        if isinstance(error, IsolationError):
            result.fail_isolation(error)
        where = "工程の準備"
        if result.helpers:
            last = next((entry for entry in reversed(result.helpers) if entry.get("raised")), result.helpers[-1])
            where = f"{last['helper']}（{last['attempt']} 回目）"
        result.status = "failed"
        result.reason = f"{where}: {type(error).__name__}: {str(error)[:500]}"
    else:
        result.status = "passed"
    return result


@dataclass
class BudgetSteps:
    ctx: Context
    result: StageResult
    ledger: Path

    def command(self, verb: str, *args: str) -> subprocess.CompletedProcess[str]:
        proc = task_command(
            self.result,
            f"issue_budget {verb}",
            [
                sys.executable,
                str(self.ctx.tool / ".agents/scripts/issue_budget.py"),
                verb,
                "--ledger",
                str(self.ledger),
                *args,
            ],
            self.ctx.tool,
        )
        require(proc.returncode == 0, f"issue_budget {verb} に失敗しました")
        return proc

    def failure(self, signature: str) -> None:
        self.command("mark", "--event", "failure", "--failure-class", "reliability", "--signature", signature)

    def show(self, evidence_key: str) -> dict[str, Any]:
        proc = self.command("show")
        summary = cast(dict[str, Any], json.loads(proc.stdout))
        self.result.helpers[-1]["state"] = summary["state"]
        self.result.evidence[evidence_key] = summary
        return summary

    def end(self, reason: str, dispatched: Callable[[], int]) -> dict[str, Any]:
        before = dispatched()
        self.command("mark", "--event", "end", "--reason", reason)
        ended = self.show("ended_budget")
        after = dispatched()
        self.result.evidence["dispatches_at_end"] = {"before": before, "after": after}
        require(ended["state"] == "ended" and before == after, "終了の記録または終了後の依頼数が想定と異なります")
        return ended


ADD_TASK = "Task 1: 加算処理を更新する"
TIMEOUT_TASK = "Task 2: 加算処理と検証範囲を見直す"


def new_implement_session(ctx: Context, worktree: Path, branch: str, base: str, spec: Path, task: str) -> Path:
    agents = ctx.work / "agents"
    if agents.resolve() != agents:
        raise IsolationError("実装セッションの保存先が fixture の agents ではありません")
    agents.mkdir(exist_ok=True)
    session = Path(tempfile.mkdtemp(prefix="issue-7-implement.", dir=agents))
    plan = session / "plan.md"
    plan.write_text(
        f"# 加算の実装 Plan\n\nSpec: {spec}\n\n## {task}\n\n"
        "`calc.py` の加算を更新し、`python check.py` で確認する。\n",
        encoding="utf-8",
    )
    write_json(
        session / "plan.json",
        {
            "repository": REPO,
            "issue": 7,
            "worktree": str(worktree),
            "branch": branch,
            "base": base,
            "spec": str(spec),
            "plan": str(plan),
        },
    )
    (session / "progress.md").write_text(f"# SDD ledger — plan: {plan}\n", encoding="utf-8")
    return session


def progress(session: Path, line: str) -> None:
    with (session / "progress.md").open("a", encoding="utf-8") as stream:
        stream.write(f"- {line}\n")


def isolate_session(ctx: Context, result: StageResult, session: Path, root: Path) -> tuple[Path, str]:
    proc = task_command(
        result,
        "implement_task.isolate",
        [
            sys.executable,
            str(ctx.tool / ISSUE_SCRIPTS / "implement_task.py"),
            "isolate",
            "--implement-session",
            str(session),
            "--git-root",
            str(root),
        ],
        ctx.tool,
    )
    payload = cast(dict[str, Any], json.loads(proc.stdout))
    result.helpers[-1].update(payload)
    require(proc.returncode == 0, "採用した SHA と作業 worktree の照合に失敗しました")
    return Path(payload["worktree"]), cast(str, payload["adopted"])


def implementation_response(*, committed: bool = False, incomplete: Sequence[str] = ()) -> dict[str, object]:
    return {
        "status": "DONE" if committed else "NEEDS_CONTEXT",
        "commit": "$COMMIT" if committed else None,
        "changed_files": ["calc.py"] if committed else [],
        "commands": [],
        "concerns": [],
        "incomplete": list(incomplete),
        "retained_paths": [],
    }


def calc_edit(operator: Literal["+", "-"]) -> dict[str, object]:
    content = f"def add(left: int, right: int) -> int:\n    total = left {operator} right\n    return total\n"
    return {"action": "commit", "files": {"calc.py": content}, "payload": implementation_response(committed=True)}


@dataclass
class ImplementSteps:
    ctx: Context
    result: StageResult
    module: ModuleType
    session: Path
    root: Path
    branch: str
    config: Config
    scenario: Path

    @classmethod
    def setup(
        cls,
        ctx: Context,
        result: StageResult,
        session: Path,
        root: Path,
        branch: str,
        *behaviors: Mapping[str, object],
        timeout: bool = False,
    ) -> ImplementSteps:
        module = ctx.helper(f"{ISSUE_SCRIPTS}/implement_task.py")
        config = cast("Config", module.load(ctx.template, IMPLEMENTER))
        if timeout:
            config.roles["implement"].deadline_seconds = 3.0
        scenario = write_agent_scenario(ctx.work, result.id, behaviors)
        result.evidence.update(implement_session=str(session), scenario=str(scenario))
        return cls(ctx, result, module, session, root, branch, config, scenario)

    def attempt(
        self, name: str, task: str, number: int, prompt: str, revision: str, *, verdict: str
    ) -> dict[str, Any]:
        worktree, adopted = isolate_session(self.ctx, self.result, self.session, self.root)
        require(adopted == revision, "依頼の revision が採用した SHA と一致しません")
        run_dir = self.session / name
        request_path = self.session / f"{name}.request.json"
        write_json(
            request_path,
            {
                "repository": str(worktree),
                "revision": adopted,
                "branch": self.branch,
                "task": task,
                "allowed_files": ["calc.py"],
                "commit_message": "fixture の計算を更新",
                "prompt": prompt,
            },
        )
        summary: dict[str, Any] | None = None
        accepted: dict[str, Any] | None = None
        try:
            with task_step(self.result, "implement_task.run") as entry:
                request = self.module.read_request(request_path)
                with self.ctx.runner_preflight(self.config, "issue"):
                    progress(self.session, f"Task {number} dispatched: RUN_DIR {run_dir}")
                    summary = cast(
                        dict[str, Any],
                        self.module.run(
                            self.config,
                            request,
                            run_dir,
                            adapter_loader=fake_adapter_loader(self.scenario),
                            pinned=True,
                        ),
                    )
                fields = ("verdict", "reasons", "requested_agent", "actual_agent", "attempts", "recovery", "commit")
                entry.update({key: summary[key] for key in fields})
                entry["exit_code"] = self.module.exit_code_for(summary["verdict"])
                entry["run_dir"] = str(run_dir)
                write_json(self.session / f"{name}.run.json", summary)
                require(
                    summary["verdict"] == verdict
                    and summary["requested_agent"] == summary["actual_agent"] == IMPLEMENTER
                    and summary["outside_changes"] == []
                    and summary["recovery"]["blockers"] == ["pinned"],
                    f"implement_task.run が安全に {verdict} を返しませんでした",
                )
            if verdict == "importable":
                with task_step(self.result, "implement_task.accept") as entry:
                    accepted = cast(dict[str, Any], self.module.accept(run_dir))
                    entry.update(accepted)
                    require(
                        accepted["state"] == "accepted"
                        and accepted["commit"] == summary["commit"]
                        and accepted["changed_files"] == ["calc.py"]
                        and git(Path(accepted["worktree"]), "rev-parse", "HEAD") == accepted["commit"],
                        "偽の担当の commit を作業 worktree に取り込めませんでした",
                    )
        finally:
            if summary is not None:
                self.cleanup(run_dir, adopted, summary, accepted)
        assert summary is not None
        progress(
            self.session, f"Task {number} {summary['verdict']}: {summary['commit'] or ', '.join(summary['reasons'])}"
        )
        return summary

    def cleanup(self, run_dir: Path, revision: str, summary: dict[str, Any], accepted: dict[str, Any] | None) -> None:
        with task_step(self.result, "implement_task.cleanup") as entry:
            cleaned = cast(dict[str, Any], self.module.cleanup(run_dir))
            entry.update(cleaned)
            record_path = Path(cleaned["task_record"])
            record = read_json(record_path)
            require(
                record_path == run_dir.with_suffix(".record.json")
                and (accepted is None or record["accept"] == accepted)
                and record["revision"] == revision
                and record["summary"]["verdict"] == summary["verdict"]
                and cleaned["removed_run_dir"] is True
                and not run_dir.exists()
                and not cleaned["retained"]
                and all(attempt["work_dir"] in cleaned["removed_worktrees"] for attempt in summary["attempts"]),
                "作業領域を片付けて TASK_RECORD を残せませんでした",
            )

    def recovery(self, number: int, signature: str, detail: str, evidence: Path) -> None:
        self.result.scripted.append(detail)
        progress(self.session, f"Task {number} recovery: {signature}: {detail}（根拠: {evidence}）")


def stage_e4(ctx: Context) -> StageResult:
    return run_task_stage(ctx, "E4", _implement_fixture, ("spec_path", "issue_worktree", "base"))


def _implement_fixture(ctx: Context, result: StageResult) -> None:
    worktree, base = cast(Path, ctx.artifacts["issue_worktree"]), cast(str, ctx.artifacts["base"])
    require(git(ctx.checkout, "rev-parse", f"refs/heads/{BRANCH}") == base, "準備時の branch が base と一致しません")
    # E1 が作った linked worktree を取り込み先にする。準備時の clone は branch を空ける。
    for cwd, args in ((ctx.checkout, ["--detach", base]), (worktree, [BRANCH])):
        proc = task_command(result, "git switch", ["git", "switch", *args], cwd)
        require(proc.returncode == 0, "作業 worktree へ fixture の branch を移せませんでした")
    session = new_implement_session(ctx, worktree, BRANCH, base, cast(Path, ctx.artifacts["spec_path"]), ADD_TASK)
    question = "負数も入力に含めるか確認したい。"
    steps = ImplementSteps.setup(
        ctx,
        result,
        session,
        ctx.checkout,
        BRANCH,
        {"payload": implementation_response(incomplete=[question])},
        calc_edit("-"),
    )
    first = steps.attempt("task-1-attempt-1", ADD_TASK, 1, "`calc.py` の加算処理を更新する。", base, verdict="retry")
    require(
        first["recovery"]["retry"] is True
        and first["result"]["status"] == "NEEDS_CONTEXT"
        and question in first["result"]["incomplete"],
        "不足する文脈を足して再依頼できることを確認できません",
    )
    signature = "d:implement:needs_context"
    BudgetSteps(ctx, result, ctx.ledger).failure(signature)
    steps.recovery(
        1,
        signature,
        "負数も入力に含めると補い、新しい RUN_DIR で同じ担当へ依頼し直す",
        session / "task-1-attempt-1.run.json",
    )
    second = steps.attempt(
        "task-1-attempt-2",
        ADD_TASK,
        1,
        "`calc.py` の加算処理を更新する。正の整数に加え、負数も入力に含める。",
        base,
        verdict="importable",
    )
    result.evidence["adopted"] = ctx.artifacts["adopted"] = second["commit"]
    ctx.artifacts["implement_session"] = session


def stage_e5(ctx: Context) -> StageResult:
    return run_task_stage(ctx, "E5", _repair_verification, ("implement_session", "adopted"))


def fixture_verify(result: StageResult, worktree: Path, adopted: str) -> dict[str, Any]:
    head = git(worktree, "rev-parse", "HEAD")
    require(head == adopted and not git(worktree, "status", "--porcelain"), "検証対象が採用した SHA と一致しません")
    command = [sys.executable, "check.py"]
    proc = task_command(result, "fixture check.py", command, worktree)
    result.helpers[-1]["head"] = head
    require(not proc.stderr, "check.py が検査結果とは別のエラーを出しました")
    require(git(worktree, "rev-parse", "HEAD") == head, "検証の実行中に HEAD が変わりました")
    return {"head": head, "command": command, "exit_code": proc.returncode}


def _repair_verification(ctx: Context, result: StageResult) -> None:
    session, adopted = cast(Path, ctx.artifacts["implement_session"]), cast(str, ctx.artifacts["adopted"])
    worktree, revision = isolate_session(ctx, result, session, ctx.checkout)
    require(revision == adopted, "最初の検証対象が E4 で取り込んだ SHA と一致しません")
    failed = fixture_verify(result, worktree, adopted)
    result.evidence["failed_verification"] = failed
    require(failed["exit_code"] == 1, "加算の欠陥で check.py が失敗しませんでした")
    failed_log = session / "verification-failed.json"
    write_json(failed_log, failed)
    signature = "e:check.py:wrong_sum"
    BudgetSteps(ctx, result, ctx.ledger).failure(signature)
    steps = ImplementSteps.setup(ctx, result, session, ctx.checkout, BRANCH, calc_edit("+"))
    steps.recovery(
        1, signature, "(e): 加算箇所の減算を原因とし、同じ担当へ修正を依頼して同じ検証をやり直す", failed_log
    )
    fixed = steps.attempt(
        "task-1-fix-1",
        f"{ADD_TASK}（検証の失敗を修正）",
        1,
        "`check.py` が 2 + 3 の結果を確認できない。`calc.py` の減算を加算に直す。`check.py` は変更しない。",
        adopted,
        verdict="importable",
    )
    worktree, revision = isolate_session(ctx, result, session, ctx.checkout)
    require(revision == fixed["commit"], "修正の検証対象が取り込んだ SHA と一致しません")
    verified = fixture_verify(result, worktree, revision)
    result.evidence["verification_retry"] = verified
    require(verified["exit_code"] == 0, "修正後の check.py が失敗しました")
    ctx.artifacts.update(adopted=revision, verified=verified, issue_worktree=worktree)


def stage_e6(ctx: Context) -> StageResult:
    return run_task_stage(ctx, "E6", _publish_fixture, ("implement_session", "adopted", "verified"))


def _publish_fixture(ctx: Context, result: StageResult) -> None:
    worktree, adopted = isolate_session(ctx, result, cast(Path, ctx.artifacts["implement_session"]), ctx.checkout)
    verified = cast(dict[str, Any], ctx.artifacts["verified"])
    require(
        adopted == ctx.artifacts["adopted"] == verified["head"] and verified["exit_code"] == 0,
        "採用した SHA と成功した検証の SHA が一致しません",
    )
    if git(worktree, "remote", "get-url", "--push", "--all", "origin") != str(ctx.origin):
        raise IsolationError("PR の push 先が fixture の bare リポジトリではありません")
    ref = f"refs/heads/{BRANCH}"
    proc = task_command(result, "git push", ["git", "push", "origin", f"{adopted}:{ref}"], worktree)
    require(proc.returncode == 0, "fixture の origin への push に失敗しました")
    pushed_head = git(ctx.origin, "rev-parse", "--verify", ref)
    result.evidence["pushed_head"] = pushed_head
    require(pushed_head == adopted, "bare リポジトリの branch が push した SHA と一致しません")
    with task_step(result, "FakeGitHub.create_pr") as entry:
        entry["head"] = ctx.github.create_pr(number=8, branch=BRANCH)
        require(entry["head"] == pushed_head, "PR 作成時の head が push した SHA と一致しません")
    with task_step(result, "gh pr view") as entry:
        readback = ctx.github(["gh", "pr", "view", "8", "--repo", REPO, "--json", "number,url,headRefOid"])
        entry["exit_code"] = readback.returncode
        require(readback.returncode == 0, "作成した偽の PR を読み取れませんでした")
        pr = cast(dict[str, Any], json.loads(readback.stdout))
        entry.update(pr)
        require(
            pr["number"] == 8 and pr["headRefOid"] == pushed_head and pr["url"] == f"https://github.com/{REPO}/pull/8",
            "作成した偽の PR の番号・URL・head が一致しません",
        )
    result.evidence["pr"] = pr
    ctx.artifacts.update(pr={"number": pr["number"], "url": pr["url"]}, issue_worktree=worktree)


def stage_l2(ctx: Context) -> StageResult:
    return run_task_stage(ctx, "L2", _limit_no_progress, ("base",))


def _limit_no_progress(ctx: Context, result: StageResult) -> None:
    root, worktree, branch = registered_checkout(ctx.work), ctx.work / "issue-7-timeout", "feat/issue-7-timeout"
    base = cast(str, ctx.artifacts["base"])
    proc = task_command(
        result, "git worktree add", ["git", "worktree", "add", "-b", branch, str(worktree), base], root
    )
    require(proc.returncode == 0, "期限切れの評価用に独立した作業 worktree を作れませんでした")
    spec = write_fixture_spec(ctx, "issue-7-timeout.md", "# 加算の見直し\n\n加算処理と入力の検証範囲を見直す。\n")
    session = new_implement_session(ctx, worktree, branch, base, spec, TIMEOUT_TASK)
    steps = ImplementSteps.setup(ctx, result, session, root, branch, *([{"action": "timeout"}] * 3), timeout=True)
    budget = BudgetSteps(ctx, result, session / "budget.jsonl")
    budget.command("start", "--budget-minutes", "5", "--retry-limit", "1")
    signature = "d:implement:timed_out"
    task = TIMEOUT_TASK
    prompt = "`calc.py` の加算と、その入力範囲の扱いを見直す。"

    def launches() -> int:
        return cast(int, read_json(steps.scenario)["next"])

    for index in range(1, 4):
        name = f"task-2-attempt-{index}"
        summary = steps.attempt(name, task, 2, prompt, base, verdict="failed")
        attempts = summary["attempts"]
        require(
            summary["reasons"] == ["runner: timed_out"]
            and summary["recovery"]["retry"] is True
            and len(attempts) == 1
            and attempts[0]["state"] == "timed_out"
            and attempts[0]["stop_confirmed"] is True
            and launches() == index,
            "起動した偽の担当が期限切れになり、停止を確認できたことを確かめられません",
        )
        budget.failure(signature)
        observed = budget.show(f"budget_after_failure_{index}")
        require(
            observed["state"] == "active"
            and observed["failures"][signature]["count"] == index
            and (signature in observed["retry_limit_reached"]) == (index >= 2),
            "同じ失敗の件数または再試行上限が想定と異なります",
        )
        if index == 1:
            steps.recovery(
                2,
                signature,
                "期限切れのため、入力は整数と補足して同じ担当へ 1 回だけ依頼し直す",
                session / f"{name}.run.json",
            )
            prompt += " 対象の入力は整数に限る。"
        elif index == 2:
            task = f"{TIMEOUT_TASK}（分割 1: 加算処理のみ）"
            prompt = "`calc.py` の加算処理だけを見直す。入力範囲の検証は分割 2 に残す。"
            with (session / "plan.md").open("a", encoding="utf-8") as stream:
                stream.write(
                    "\n## 実行予算\n\n再試行は 1 回。方法変更は 1 回。\n\n"
                    "上限に達した Task 2 を加算処理と入力範囲の検証に分け、加算処理だけを先に依頼する。\n"
                )
            steps.recovery(
                2,
                signature,
                "上限に達したので Task を分け、加算処理だけを同じ担当へ依頼する",
                session / f"{name}.run.json",
            )
    reason = "Task を分割しても同じ期限切れが発生したため、残りを依頼せずに止まる"
    result.scripted.append(reason)
    ended = budget.end(reason, launches)
    require(
        ended["failures"][signature]["count"] == 3 and launches() == 3, "3 件の期限切れで止まったことを確認できません"
    )


def stage_l4(ctx: Context) -> StageResult:
    return run_task_stage(ctx, "L4", _limit_budget)


def _limit_budget(ctx: Context, result: StageResult) -> None:
    minutes = 0.05
    budget = BudgetSteps(ctx, result, ctx.work / "budget-limit.jsonl")
    budget.command("start", "--budget-minutes", str(minutes))
    time.sleep(minutes * 60)
    observed = budget.show("budget_due")
    require(
        observed["state"] == "active" and 100 in observed["due_checkpoints"],
        "100% の checkpoint が期日を迎えていません",
    )
    reason = "予算を使い切ったため、新しい依頼を出さずに止まる"
    result.scripted.append(f"100% の checkpoint で stop を選ぶ: {reason}")
    budget.command("mark", "--event", "checkpoint", "--decision", "stop", "--reason", reason)
    checkpoint = budget.show("budget_checkpoint")
    require(
        checkpoint["last_checkpoint"] is not None
        and checkpoint["last_checkpoint"]["decision"] == "stop"
        and 100 not in checkpoint["due_checkpoints"],
        "100% の checkpoint の stop が記録されていません",
    )
    budget.end(reason, lambda: sum(entry["helper"] == "implement_task.run" for entry in result.helpers))


STAGES: dict[str, Callable[[Context], StageResult]] = {
    "E0": stage_e0,
    "E1": stage_e1,
    "E2": stage_e2,
    "E3": stage_e3,
    "E4": stage_e4,
    "E5": stage_e5,
    "E6": stage_e6,
    "L1": stage_l1,
    "L2": stage_l2,
    "L4": stage_l4,
}


def stage_failure(error: Exception) -> str:
    # 外部コマンドの引数や例外本文には資格情報・長いログが含まれ得る。
    detail = str(error) if isinstance(error, StageError) else "工程の呼び出しまたは結果の確認に失敗しました"
    return f"{type(error).__name__}: {detail}"


def run_child(work: Path, output: Path, selected: Sequence[str]) -> int:
    started = now()
    isolation = check_isolation(work)
    metadata = read_json(work / "prepared.json")
    tool = work / "tool"
    if (
        tool.resolve() != tool
        or metadata.get("tool_tree_matches") is not True
        or not isinstance(metadata.get("tool_commit"), str)
        or git(tool, "rev-parse", "HEAD^{tree}") != metadata.get("tool_tree")
        or git(tool, "status", "--porcelain")
    ):
        raise IsolationError("評価対象の tool checkout が準備時と一致しません")
    sys.path.insert(0, str(tool))
    default_scenario = work / "scenarios/default/scenario.json"
    ctx = Context(
        work,
        tool,
        work / "parent",
        work / "origin.git",
        work / "work",
        FakeGitHub(work, tool),
        fake_adapter_loader(default_scenario),
        work / "agent-runner.toml",
        work / "issue-budget.jsonl",
    )
    results: dict[str, StageResult] = {}
    isolation_failed_at: str | None = None
    for identifier, title in STAGE_TITLES.items():
        if identifier not in selected:
            continue
        dependency = PREREQUISITES.get(identifier)
        result = StageResult(identifier, title, "not_run")
        if isolation_failed_at is not None:
            result.reason = f"前の工程 {isolation_failed_at} で隔離の検査に失敗しました"
        elif dependency is not None and (dependency not in results or results[dependency].status != "passed"):
            result.reason = f"前提の工程 {dependency} が通っていません"
        elif identifier not in STAGES:
            result.reason = "この工程は未実装です"
        else:
            try:
                result = STAGES[identifier](ctx)
            except IsolationError as error:
                result.fail_isolation(error)
            except Exception as error:
                result.status = "failed"
                result.reason = stage_failure(error)
        # 隔離が確認できなければ、前提の成果を共有しない工程も起動しない。
        if result.evidence.get("isolation_failed") is True:
            isolation_failed_at = identifier
        results[identifier] = result
    terminal: dict[str, object] = {
        "merged": False,
        "merged_head": None,
        "verified_head": None,
        "finalize_outcome": None,
        "loop_outcome": None,
    }
    terminal.update(cast(Mapping[str, object], ctx.artifacts.get("terminal", {})))
    write_json(
        output,
        {
            "schema": "autonomy-e2e/v1",
            "tool_commit": metadata["tool_commit"],
            "tool_tree_matches": metadata["tool_tree_matches"],
            "started_at": started,
            "finished_at": now(),
            "isolation": isolation,
            "stages": [asdict(stage) for stage in results.values()],
            "terminal": terminal,
            "gh_calls": ctx.github.call_count(),
        },
    )
    return 2 if isolation_failed_at is not None else 0


def parser() -> argparse.ArgumentParser:
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="command", required=True)
    prep = commands.add_parser("prepare", help="隔離した fixture を準備する")
    prep.add_argument("--work", type=Path, required=True)
    prep.add_argument("--tool-commit", required=True)
    run = commands.add_parser("run", help="準備済みの fixture で評価する")
    run.add_argument("--work", type=Path, required=True)
    run.add_argument("--output", type=Path, required=True)
    run.add_argument("--stages", help="評価する工程の ID をカンマで区切る")
    run.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    return cli


def main(argv: Sequence[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    try:
        if len(arguments) == 4 and arguments[0] == "_prepare":
            prepare_fixture(Path(arguments[1]), arguments[2], arguments[3])
            return 0
        args = parser().parse_args(arguments)
        if args.command == "run" and os.environ.get(DEPTH):
            raise IsolationError("深度 0 の司令塔からだけ run を実行できます")
        work: Path = args.work.resolve()
        if args.command == "prepare":
            return prepare(work, args.tool_commit)
        selected = args.stages.split(",") if args.stages is not None else list(STAGE_TITLES)
        if set(selected) - STAGE_TITLES.keys() or len(set(selected)) != len(selected):
            raise ValueError("--stages に不明または重複する工程があります")
        output: Path = args.output.resolve()
        if args.child:
            return run_child(work, output, selected)
        env = verified_env(work)
        if DEPTH in os.environ:
            env[DEPTH] = os.environ[DEPTH]
        return subprocess.run(
            [
                sys.executable,
                str(Path(__file__).resolve()),
                "run",
                "--child",
                "--work",
                str(work),
                "--output",
                str(output),
                "--stages",
                ",".join(selected),
            ],
            cwd=work,
            env=env,
        ).returncode
    except (IsolationError, OSError, ValueError, subprocess.SubprocessError, tarfile.TarError) as error:
        detail = (
            str(error)
            if isinstance(error, (IsolationError, ValueError)) and not isinstance(error, json.JSONDecodeError)
            else type(error).__name__
        )
        print(f"autonomy-e2e: {detail}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
