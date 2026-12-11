r"""Issue #1071 の調査 probe。runner の後片付けが送る signal と、その周りのプロセスを記録する。

runner の CLI（``tools.agent_runner.cli.main``）を同じプロセスの中で呼ぶ。``os.kill`` を包む関数に
置き換えて、送信ごと（時刻・PID・signal・送る直前の ``/proc/<pid>/stat`` と exe・送信の結果）を記録する。
並行する daemon スレッドが ``--interval`` 秒ごとに ``/proc`` を読み、supervisor の子孫を identity
（PID, starttime）で追う。supervisor は、最初に見たときの親が probe 自身で、argv が
``-I -S <…/_supervisor.py>`` の形のプロセスである（runner が直接起動する）。ほかのセッションの runner の
supervisor や、引数に ``_supervisor.py`` を含むだけのコマンドは登録しない。fork から exec の間は cmdline が
probe のものなので、probe の直接の子は supervisor の印が確かまるまで毎回読み直す。親が消えた後も identity を
保持し、supervisor と同じ process group・session のプロセスも拾う。probe 自身は signal を送らない。
runner の対象の選び方と送る順は変えない。調査用の道具で、ワークスペースの処理の流れからは呼ばれない。

使い方（``--`` の前が probe の引数、後ろが runner の CLI の引数）:

    uv run --project tools/devenv --no-sync python -m tools.agent_runner.evals.issue_1071_probe \
        --output <JSON のパス> [--interval 0.01] [--linger 3] [--watch-exe <basename>]... \
        -- <runner の CLI の引数...>

陽性対照の例（修正前の adapter（092fd9c）の Devin の担当。API key が要るときは probe 全体を
``tools/agent_runner/with_keys.py`` で包む）:

    uv run --project tools/devenv --no-sync python tools/agent_runner/with_keys.py -- \
        uv run --project tools/devenv --no-sync python -m tools.agent_runner.evals.issue_1071_probe \
        --output tmp/agents/<観測のセッション>/devin-before.json --watch-exe devin \
        -- run --workflow <workflow> --repository <repository> --prompt-file <prompt> \
        --assign inspect=<修正前の Devin の agent>

終了コードは ``cli.main`` の戻り値。probe 自身の引数の誤りは 2。出力は ``--output`` の JSON 1 つで、
生ログ・環境変数・prompt の本文・生の argv は含めない。時刻はすべて UNIX epoch 秒（``time.time()``）。

出力のキー:

- ``probe``: ``interval``・``linger``・``started_at``・``ended_at``・``runner_exit_code``。
- ``supervisors``: supervisor ごと（worktree の準備の ``git``・担当の試行・after_run など）。
  ``pid``・``starttime``・``phase``（直接の子の最新の exe の basename。exec で exe が変わったら
  それに合わせる。``git`` なら worktree の準備）・
  ``cli``（直接の子の identity）・``cli_last_seen``（最後に見た時刻）。
- ``processes``: runner に関係する identity ごと。``first_parent``・``pgid``・``sid`` は初めて見たときの値。
  ``comm``・``exe``（basename）・``tokens``（起動の形を表す既知の語。生の argv は保存しない）・
  ``first_seen``・``last_seen``・``listen``（listen している unix の path と tcp の port。観測の間の和集合。
  不明は null）・
  ``supervisor``（属する supervisor の PID。supervisor 自身は自分の PID）・``category``。
  ``category`` は ``signaled``（runner の送信が成功した。``result`` が ``ok``）・
  ``exited``（送信が成功しないまま消えた。``ESRCH`` などの送信失敗を含む）・
  ``unobserved``（送信の記録にだけ出た。一度も観測していなければ送信の成否によらずこちら）・
  ``outside_runner``（送信が成功せず ``--linger`` の後も生きていた。``EPERM`` などの送信失敗を含む）。
- ``signals``: supervisor の後片付けに付けられた送信。runner の後片付け（``process._Tree.signal``）の送信は
  probe が観測したかどうかによらずここに入る。``stat`` は送る直前の値（読めなければ null）、``result`` は
  ``ok`` か errno 名、``phase`` は supervisor のフェーズ、``after_cli_exit`` は CLI の本体の終了の後の送信か。
  送る直前の CLI の本体の状態で決め、その送信で CLI が終わっても後にはならない（不明は null）。
- ``unattributed_signals``: 帰属を確かめられなかった送信（``workspace._git`` の
  ``subprocess.run(timeout=10)`` が期限を過ぎた ``git`` に送る signal など）。runner の後片付けの送信は
  ``signals`` に入る。ここに 1 件でもあれば、その run から「runner は送っていない」とは言えない。
- ``watched``: ``--watch-exe`` の basename のプロセスのうち runner の子孫の外のもの。``at_start``
  （開始時にいた）・``appeared``（観測の間に新しく現れた。相乗りの候補）・``at_end``（終了時にいた）・
  ``vanished``（開始時にいて終了時にいない。``last_seen`` 付き）。

限界: 観測の間隔より短い二重 fork・setsid は観測のスレッドが見逃すことがある。runner が signal を
送ったものは送信の記録に残るので、runner が止めるものは欠けない。runner の観測からも逃れた daemon は
runner に止められないので、この Issue の不具合の形にはならない。``/proc`` の読み取りの失敗（プロセスの
消滅・権限のない ``fd`` など）は、その identity の観測の終わり、または socket 不明として扱い、止まらない。
"""

from __future__ import annotations

import argparse
import errno
import inspect
import json
import os
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TypedDict, cast

from tools.agent_runner import cli

# argv から tokens に残す既知の語。この 1 か所の定数だけで定義する。
# 完全一致の語と、値ごと残す接頭辞（末尾が =）と、部分一致で残す supervisor の目印を含む。
# --process-model は完全一致の語にも置き、この語に限って次の要素を値として残す（--process-model <値> の形）。
# これ以外の要素（env KEY=VALUE・--api-key VALUE など）は保存しない。
_SUPERVISOR_MARKER = "_supervisor.py"
_ARGV_TOKENS: tuple[str, ...] = (
    "daemon",
    "app-server",
    "exec-server",
    "server",
    "exec",
    "acp",
    "mcp",
    "remote-control",
    "-p",
    "--print",
    "--process-model",
    "--process-model=",
    _SUPERVISOR_MARKER,
)

_Identity = tuple[int, int]


@dataclass(frozen=True, slots=True)
class _Stat:
    starttime: int
    parent: int
    pgid: int
    sid: int
    comm: str
    state: str


class _Listen(TypedDict):
    unix: list[str]
    tcp: list[int]


class _SignalStat(TypedDict):
    starttime: int
    parent: int
    pgid: int
    sid: int
    comm: str


class _Signal(TypedDict):
    time: float
    pid: int
    signal: int
    stat: _SignalStat | None
    exe: str | None
    result: str
    supervisor: int | None
    phase: str | None
    after_cli_exit: bool | None


@dataclass(slots=True)
class _Process:
    pid: int
    starttime: int
    first_parent: int | None
    pgid: int | None
    sid: int | None
    comm: str | None
    exe: str | None
    tokens: list[str]
    first_seen: float | None
    last_seen: float | None
    listen: _Listen | None
    supervisor: int | None
    observed: bool
    signaled: bool = False


@dataclass(slots=True)
class _Supervisor:
    pid: int
    starttime: int
    first_seen: float
    phase: str | None = None
    cli_pid: int | None = None
    cli_starttime: int | None = None
    cli_last_seen: float | None = None


@dataclass(slots=True)
class _Watched:
    pid: int
    starttime: int
    comm: str
    first_seen: float
    last_seen: float
    at_start: bool


def _read_stat(pid: int) -> _Stat | None:
    """/proc/<pid>/stat を読む。comm は括弧の中身。) の後ろで分割する（process.py と同じ読み方）。"""
    try:
        raw = Path(f"/proc/{pid}/stat").read_bytes()
        fields = raw.rsplit(b")", 1)[1].split()
        comm = raw[raw.index(b"(") + 1 : raw.rindex(b")")].decode("utf-8", errors="replace")
        state = fields[0].decode("ascii", errors="replace")
        return _Stat(int(fields[19]), int(fields[1]), int(fields[2]), int(fields[3]), comm, state)
    except OSError, ValueError, IndexError:
        return None


def _read_exe(pid: int) -> str | None:
    try:
        target = os.readlink(f"/proc/{pid}/exe")
    except OSError:
        return None
    if target.endswith(" (deleted)"):
        target = target[: -len(" (deleted)")]
    return os.path.basename(target) or None


def _read_argv(pid: int) -> list[str] | None:
    try:
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return None
    return [part.decode("utf-8", errors="replace") for part in raw.split(b"\0") if part]


def _supervisor_argv(argv: list[str]) -> bool:
    """runner が起動する supervisor の形（<python> -I -S <…/_supervisor.py> <fd> …）か。

    process.py の execute と同じ形に完全一致で合わせる。引数のどこかに目印を含むだけでは
    supervisor と判定しない（ほかのセッションの supervisor や rg の誤検出を防ぐ）。
    """
    return len(argv) >= 4 and argv[1] == "-I" and argv[2] == "-S" and os.path.basename(argv[3]) == _SUPERVISOR_MARKER


def _argv_tokens(argv: list[str]) -> list[str]:
    tokens: list[str] = []
    for index, argument in enumerate(argv):
        token: str | None = None
        if argument in _ARGV_TOKENS:
            token = argument
        elif "=" in argument:
            # = を含む要素は、一覧にある接頭辞のときだけ値ごと残す（--process-model=<値> など）。
            for word in _ARGV_TOKENS:
                if word.endswith("=") and argument.startswith(word):
                    token = argument
                    break
        if token is None and _SUPERVISOR_MARKER in argument:
            token = _SUPERVISOR_MARKER
        if token is not None and token not in tokens:
            tokens.append(token)
        if argument == "--process-model" and index + 1 < len(argv):
            # --process-model <値> の形は、この語に限って次の要素を値として残す。
            value = argv[index + 1]
            if value not in tokens:
                tokens.append(value)
    return tokens


def _read_socket_inodes(pid: int) -> set[int] | None:
    """fd の socket の inode。fd が読めなければ None（socket 不明）。"""
    inodes: set[int] = set()
    try:
        with os.scandir(f"/proc/{pid}/fd") as entries:
            for entry in entries:
                try:
                    target = os.readlink(entry.path)
                except OSError:
                    continue
                if target.startswith("socket:[") and target.endswith("]"):
                    try:
                        inodes.add(int(target[8:-1]))
                    except ValueError:
                        continue
    except OSError:
        return None
    return inodes


def _listen_tables() -> tuple[dict[int, str], dict[int, int]] | None:
    """listen している socket の inode → unix path / tcp port。表が読めなければ None。"""
    unix: dict[int, str] = {}
    tcp: dict[int, int] = {}
    try:
        unix_lines = Path("/proc/net/unix").read_text(encoding="utf-8", errors="replace").splitlines()[1:]
        tcp_lines = Path("/proc/net/tcp").read_text(encoding="utf-8", errors="replace").splitlines()[1:]
    except OSError:
        return None
    for line in unix_lines:
        parts = line.split(maxsplit=7)
        if len(parts) < 7:
            continue
        try:
            flags = int(parts[3], 16)
            inode = int(parts[6])
        except ValueError:
            continue
        # SO_ACCEPTCON（0x10000）が listen の状態。path の無いものは記録しない。
        if flags & 0x10000 and len(parts) == 8 and parts[7]:
            unix[inode] = parts[7]
    try:
        tcp6_lines = Path("/proc/net/tcp6").read_text(encoding="utf-8", errors="replace").splitlines()[1:]
    except OSError:
        tcp6_lines = []
    for line in [*tcp_lines, *tcp6_lines]:
        parts = line.split()
        if len(parts) < 10 or parts[3] != "0A":  # 0A = TCP_LISTEN
            continue
        try:
            port = int(parts[1].rsplit(":", 1)[1], 16)
            inode = int(parts[9])
        except ValueError, IndexError:
            continue
        tcp[inode] = port
    return unix, tcp


def _snapshot() -> dict[int, _Stat]:
    """生きている（Z・X でない）プロセスの stat。読めないものは飛ばす。"""
    snapshot: dict[int, _Stat] = {}
    try:
        with os.scandir("/proc") as entries:
            for entry in entries:
                if not entry.name.isdecimal():
                    continue
                pid = int(entry.name)
                stat = _read_stat(pid)
                if stat is not None and stat.state not in ("Z", "X"):
                    snapshot[pid] = stat
    except OSError:
        pass
    return snapshot


class _Options(argparse.Namespace):
    output: Path
    interval: float
    linger: float
    watch_exe: list[str]


class _Probe:
    def __init__(self, *, interval: float, linger: float, watch: tuple[str, ...]) -> None:
        self.interval = interval
        self.linger = linger
        self.started_at = time.time()
        self.ended_at: float | None = None
        self.runner_exit_code: int | None = None
        self._watch = frozenset(watch)
        self._watch_names = tuple(dict.fromkeys(watch))
        self._lock = threading.Lock()
        self._processes: dict[_Identity, _Process] = {}
        self._supervisors: dict[_Identity, _Supervisor] = {}
        self._signals: list[_Signal] = []
        self._watched: dict[tuple[str, int, int], _Watched] = {}
        # runner の子孫の外の identity も、exe・tokens・最初の stat を一度だけ読むために覚える。
        self._exe: dict[_Identity, str | None] = {}
        self._tokens: dict[_Identity, list[str]] = {}
        self._is_supervisor: dict[_Identity, bool] = {}
        self._argv_read: set[_Identity] = set()
        self._first: dict[_Identity, tuple[float, _Stat]] = {}
        self._last_comm: dict[_Identity, str] = {}
        self._final_alive: set[_Identity] = set()
        self._original_kill = os.kill

    def install(self) -> None:
        os.kill = self._recording_kill  # ty: ignore[invalid-assignment]  # 計測中だけシグナル送信を記録する

    def restore(self) -> None:
        os.kill = self._original_kill  # ty: ignore[invalid-assignment]  # 計測前の関数へ戻す

    def observe(self, stop: threading.Event) -> None:
        while not stop.is_set():
            self.scan()
            stop.wait(self.interval)

    def scan(self, *, initial: bool = False, final: bool = False) -> None:
        now = time.time()
        snapshot = _snapshot()
        with self._lock:
            refresh, fd_pids = self._plan(snapshot)
        # /proc の読み取りは lock の外で行い、送信の記録（runner の後片付け）を待たせない。
        details: dict[int, tuple[str | None, list[str], bool]] = {}
        for pid in refresh:
            argv = _read_argv(pid)
            exe = _read_exe(pid)
            if argv is None:
                details[pid] = (exe, [], False)
            else:
                details[pid] = (exe, _argv_tokens(argv), _supervisor_argv(argv))
        fds = {pid: _read_socket_inodes(pid) for pid in fd_pids}
        tables = _listen_tables() if fd_pids else None
        with self._lock:
            self._merge(snapshot, details, fds, tables, now, initial=initial, final=final)

    def _plan(self, snapshot: dict[int, _Stat]) -> tuple[list[int], list[int]]:
        """argv・exe を読み直す identity と、fd を読む runner 関係の identity を選ぶ。"""
        refresh: list[int] = []
        fd_pids: list[int] = []
        for pid, stat in snapshot.items():
            identity = (pid, stat.starttime)
            # probe の直接の子は、supervisor の印が確かまるまで毎回 cmdline を読み直す
            # （fork から exec の間は cmdline が probe のもので、comm も変わらないことがある）。
            unconfirmed_child = stat.parent == os.getpid() and identity not in self._supervisors
            if identity not in self._argv_read or self._last_comm.get(identity) != stat.comm or unconfirmed_child:
                refresh.append(pid)
            record = self._processes.get(identity)
            if record is not None and record.supervisor is not None:
                fd_pids.append(pid)
        return refresh, fd_pids

    def _merge(
        self,
        snapshot: dict[int, _Stat],
        details: dict[int, tuple[str | None, list[str], bool]],
        fds: dict[int, set[int] | None],
        tables: tuple[dict[int, str], dict[int, int]] | None,
        now: float,
        *,
        initial: bool,
        final: bool,
    ) -> None:
        for pid, stat in snapshot.items():
            identity = (pid, stat.starttime)
            self._first.setdefault(identity, (now, stat))
            self._last_comm[identity] = stat.comm
            if pid in details:
                exe, tokens, is_supervisor = details[pid]
                self._exe[identity] = exe
                self._tokens[identity] = tokens
                self._is_supervisor[identity] = is_supervisor
                self._argv_read.add(identity)
        for pid, stat in snapshot.items():
            record = self._processes.get((pid, stat.starttime))
            if record is None:
                continue
            record.last_seen = now
            if pid in details:
                # exec で comm が変わったら exe・tokens を更新する。
                record.comm = stat.comm
                record.exe = details[pid][0]
                record.tokens = details[pid][1]
        for pid, stat in snapshot.items():
            identity = (pid, stat.starttime)
            if identity in self._supervisors or not self._is_supervisor.get(identity, False):
                continue
            # 最初に見たときの親が probe 自身のものだけ登録する（ほかのセッションの supervisor を弾く）。
            if self._first[identity][1].parent != os.getpid():
                continue
            self._supervisors[identity] = _Supervisor(pid=pid, starttime=stat.starttime, first_seen=now)
        children: dict[int, list[int]] = {}
        for pid, stat in snapshot.items():
            children.setdefault(stat.parent, []).append(pid)
        alive = {(pid, stat.starttime) for pid, stat in snapshot.items()}
        for supervisor in sorted(self._supervisors.values(), key=lambda item: item.first_seen):
            self._attribute(supervisor, snapshot, children, now)
            if (supervisor.pid, supervisor.starttime) in alive:
                self._update_cli(supervisor, snapshot, children, now)
        self._update_listen(snapshot, fds, tables)
        self._update_watched(snapshot, now, initial=initial)
        if final:
            self._final_alive = alive

    def _attribute(
        self, supervisor: _Supervisor, snapshot: dict[int, _Stat], children: dict[int, list[int]], now: float
    ) -> None:
        """supervisor の子孫（親が消えた後も保持）と、同じ process group・session のプロセスを拾う。"""
        owned: set[int] = set()
        leader = snapshot.get(supervisor.pid)
        if leader is None or leader.starttime == supervisor.starttime:
            # PID が再利用されている（starttime が違う）ときは seed にしない。
            owned.add(supervisor.pid)
        for identity, record in self._processes.items():
            stat = snapshot.get(identity[0])
            if record.supervisor == supervisor.pid and stat is not None and stat.starttime == identity[1]:
                owned.add(identity[0])
        queue = list(owned)
        for pid, stat in snapshot.items():
            if pid not in owned and (stat.pgid == supervisor.pid or stat.sid == supervisor.pid):
                owned.add(pid)
                queue.append(pid)
        while queue:
            parent = queue.pop()
            for child in children.get(parent, ()):
                if child not in owned:
                    owned.add(child)
                    queue.append(child)
        for pid in owned:
            stat = snapshot.get(pid)
            if stat is None:
                # supervisor 自身が既に消えていても、子孫の attribution は続ける。
                continue
            identity = (pid, stat.starttime)
            record = self._processes.get(identity)
            if record is not None:
                if record.supervisor is None:
                    record.supervisor = supervisor.pid
                continue
            first_time, first_stat = self._first.get(identity, (now, stat))
            self._processes[identity] = _Process(
                pid=pid,
                starttime=stat.starttime,
                first_parent=first_stat.parent,
                pgid=first_stat.pgid,
                sid=first_stat.sid,
                comm=first_stat.comm,
                exe=self._exe.get(identity),
                tokens=list(self._tokens.get(identity, [])),
                first_seen=first_time,
                last_seen=now,
                listen=None,
                supervisor=supervisor.pid,
                observed=True,
            )

    def _update_cli(
        self, supervisor: _Supervisor, snapshot: dict[int, _Stat], children: dict[int, list[int]], now: float
    ) -> None:
        """直接の子（CLI の本体。git なら worktree の準備）の identity とフェーズを覚える。

        フェーズは、同じ identity の exe が exec で変わったら最新の exe に合わせる。
        """
        if supervisor.cli_pid is None:
            for pid in sorted(children.get(supervisor.pid, ())):
                stat = snapshot[pid]
                supervisor.cli_pid = pid
                supervisor.cli_starttime = stat.starttime
                supervisor.cli_last_seen = now
                supervisor.phase = self._exe.get((pid, stat.starttime))
                break
        if supervisor.cli_pid is not None and supervisor.cli_starttime is not None:
            stat = snapshot.get(supervisor.cli_pid)
            if stat is not None and stat.starttime == supervisor.cli_starttime:
                supervisor.cli_last_seen = now
                exe = self._exe.get((supervisor.cli_pid, stat.starttime))
                if exe is not None and exe != supervisor.phase:
                    # exec で同じ identity の exe が変わるので、phase も最新の exe に更新する。
                    supervisor.phase = exe

    def _update_listen(
        self,
        snapshot: dict[int, _Stat],
        fds: dict[int, set[int] | None],
        tables: tuple[dict[int, str], dict[int, int]] | None,
    ) -> None:
        if tables is None:
            return
        unix_table, tcp_table = tables
        for pid, inodes in fds.items():
            if inodes is None:
                continue
            stat = snapshot.get(pid)
            if stat is None:
                continue
            record = self._processes.get((pid, stat.starttime))
            if record is None:
                continue
            # graceful shutdown で socket を先に閉じても手掛かりが消えないよう、観測の間の和集合を残す。
            unix_paths = {unix_table[inode] for inode in inodes if inode in unix_table}
            tcp_ports = {tcp_table[inode] for inode in inodes if inode in tcp_table}
            if record.listen is not None:
                unix_paths.update(record.listen["unix"])
                tcp_ports.update(record.listen["tcp"])
            record.listen = {"unix": sorted(unix_paths), "tcp": sorted(tcp_ports)}

    def _update_watched(self, snapshot: dict[int, _Stat], now: float, *, initial: bool) -> None:
        if not self._watch:
            return
        for pid, stat in snapshot.items():
            identity = (pid, stat.starttime)
            if identity in self._processes:
                continue
            exe = self._exe.get(identity)
            if exe is None or exe not in self._watch:
                continue
            key = (exe, pid, stat.starttime)
            entry = self._watched.get(key)
            if entry is None:
                self._watched[key] = _Watched(
                    pid=pid, starttime=stat.starttime, comm=stat.comm, first_seen=now, last_seen=now, at_start=initial
                )
            else:
                entry.last_seen = now

    def _supervisor_by_pid(self, pid: int) -> _Supervisor | None:
        for supervisor in self._supervisors.values():
            if supervisor.pid == pid:
                return supervisor
        return None

    def _resolve_supervisor(self, pid: int, starttime: int | None, pgid: int | None, sid: int | None) -> int | None:
        """送信の相手を supervisor に付ける。(PID, starttime) で突き合わせ、PID だけでは結び付けない。"""
        identity: _Identity | None = None
        if starttime is not None:
            identity = (pid, starttime)
        else:
            # stat が読めないときは、その PID の観測済み identity が 1 つだけのときだけ使う。
            matches = [key for key in self._processes if key[0] == pid]
            if len(matches) == 1:
                identity = matches[0]
        if identity is not None:
            record = self._processes.get(identity)
            if record is not None and record.supervisor is not None:
                return record.supervisor
        if pgid is not None or sid is not None:
            for supervisor in sorted(self._supervisors.values(), key=lambda item: item.first_seen):
                if pgid == supervisor.pid or sid == supervisor.pid:
                    return supervisor.pid
        return None

    def _after_cli_exit(self, supervisor: int | None) -> bool | None:
        """送信の時点で、その supervisor の CLI の本体が終了していたか。不明は None。"""
        if supervisor is None:
            return None
        owner = self._supervisor_by_pid(supervisor)
        if owner is None or owner.cli_pid is None or owner.cli_starttime is None:
            return None
        stat = _read_stat(owner.cli_pid)
        if stat is not None and stat.starttime == owner.cli_starttime and stat.state not in ("Z", "X"):
            return False
        return True

    def _tree_supervisor(self) -> int | None:
        """os.kill の呼び出し元が runner の ``_Tree.signal`` なら、その ``self.group``（supervisor の PID）を返す。

        runner の ``_Tree`` は probe と独立に子孫を観測して送るので、probe が観測したかどうかによらず、
        送った tree の supervisor に帰属させる。``_Tree.signal`` 以外の呼び出し元では None を返す。
        """
        # currentframe() はこのメソッド。f_back が _recording_kill、その f_back が os.kill の呼び出し元。
        frame = inspect.currentframe()
        if frame is None:
            return None
        recording = frame.f_back
        if recording is None:
            return None
        caller = recording.f_back
        if caller is None:
            return None
        if caller.f_code.co_name != "signal" or caller.f_globals.get("__name__") != "tools.agent_runner.process":
            return None
        tree_type = caller.f_globals.get("_Tree")
        tree = caller.f_locals.get("self")
        if not isinstance(tree_type, type) or not isinstance(tree, tree_type):
            return None
        group = getattr(tree, "group", None)
        return group if isinstance(group, int) else None

    def _recording_kill(self, pid: int, sig: int) -> None:
        """os.kill の置き換え。送る直前に stat・exe・帰属・after_cli_exit を決め、送信後は結果だけを記録する。"""
        now = time.time()
        stat = _read_stat(pid)
        exe = _read_exe(pid)
        stat_payload: _SignalStat | None = None
        if stat is not None:
            stat_payload = {
                "starttime": stat.starttime,
                "parent": stat.parent,
                "pgid": stat.pgid,
                "sid": stat.sid,
                "comm": stat.comm,
            }
        with self._lock:
            # runner の後片付けの送信は、送った _Tree の supervisor に帰属させる（probe の観測の有無によらない）。
            supervisor = self._tree_supervisor()
            if supervisor is None:
                supervisor = self._resolve_supervisor(
                    pid,
                    stat.starttime if stat is not None else None,
                    stat.pgid if stat is not None else None,
                    stat.sid if stat is not None else None,
                )
            owner = self._supervisor_by_pid(supervisor) if supervisor is not None else None
            # after_cli_exit は送信の前に決める。その送信で CLI が終わっても「終了の後」にしない。
            after_cli_exit = self._after_cli_exit(supervisor)
            phase = owner.phase if owner is not None else None
        record: _Signal = {
            "time": now,
            "pid": pid,
            "signal": int(sig),
            "stat": stat_payload,
            "exe": exe,
            "result": "unknown",
            "supervisor": supervisor,
            "phase": phase,
            "after_cli_exit": after_cli_exit,
        }
        try:
            self._original_kill(pid, sig)
            record["result"] = "ok"
        except OSError as error:
            code = error.errno
            record["result"] = errno.errorcode.get(code, f"errno_{code}") if code is not None else "unknown"
            raise
        finally:
            with self._lock:
                self._signals.append(record)

    def _signal_identity(self, record: _Signal) -> _Identity | None:
        stat = record["stat"]
        if stat is not None:
            return (record["pid"], stat["starttime"])
        matches = [identity for identity in self._processes if identity[0] == record["pid"]]
        return matches[0] if len(matches) == 1 else None

    def build_output(self) -> dict[str, object]:
        with self._lock:
            # 送信の時点では観測が追いついていなかった相手を、最終的な観測で付け直す。
            for record in self._signals:
                stat = record["stat"]
                if record["supervisor"] is None:
                    record["supervisor"] = self._resolve_supervisor(
                        record["pid"],
                        stat["starttime"] if stat is not None else None,
                        stat["pgid"] if stat is not None else None,
                        stat["sid"] if stat is not None else None,
                    )
                if record["supervisor"] is not None:
                    owner = self._supervisor_by_pid(record["supervisor"])
                    record["phase"] = owner.phase if owner is not None else None
            for record in self._signals:
                identity = self._signal_identity(record)
                if identity is None:
                    continue
                process = self._processes.get(identity)
                if process is None:
                    stat = record["stat"]
                    process = _Process(
                        pid=identity[0],
                        starttime=identity[1],
                        first_parent=stat["parent"] if stat is not None else None,
                        pgid=stat["pgid"] if stat is not None else None,
                        sid=stat["sid"] if stat is not None else None,
                        comm=stat["comm"] if stat is not None else None,
                        exe=record["exe"],
                        tokens=[],
                        first_seen=None,
                        last_seen=None,
                        listen=None,
                        supervisor=record["supervisor"],
                        observed=False,
                    )
                    self._processes[identity] = process
                # 送信が成功したものだけ signaled に数える。失敗（ESRCH・EPERM など）は
                # 観測の記録どおりの分類にし、送信の記録そのものは signals に残す。
                if record["result"] == "ok":
                    process.signaled = True
            processes: list[dict[str, object]] = []
            ordered = sorted(
                self._processes.items(),
                key=lambda item: (item[1].first_seen if item[1].first_seen is not None else float("inf"), item[0]),
            )
            for identity, record in ordered:
                # 送信の記録にだけ出たものは、signal を受けていても unobserved（Spec の防御範囲 3）。
                if not record.observed:
                    category = "unobserved"
                elif record.signaled:
                    category = "signaled"
                elif identity in self._final_alive:
                    category = "outside_runner"
                else:
                    category = "exited"
                processes.append(
                    {
                        "pid": record.pid,
                        "starttime": record.starttime,
                        "first_parent": record.first_parent,
                        "pgid": record.pgid,
                        "sid": record.sid,
                        "comm": record.comm,
                        "exe": record.exe,
                        "tokens": record.tokens,
                        "first_seen": record.first_seen,
                        "last_seen": record.last_seen,
                        "listen": record.listen,
                        "supervisor": record.supervisor,
                        "category": category,
                    }
                )
            supervisors: list[dict[str, object]] = [
                {
                    "pid": supervisor.pid,
                    "starttime": supervisor.starttime,
                    "phase": supervisor.phase,
                    "cli": (
                        {"pid": supervisor.cli_pid, "starttime": supervisor.cli_starttime}
                        if supervisor.cli_pid is not None
                        else None
                    ),
                    "cli_last_seen": supervisor.cli_last_seen,
                }
                for supervisor in sorted(self._supervisors.values(), key=lambda item: item.first_seen)
            ]
            watched: dict[str, dict[str, list[dict[str, object]]]] = {
                name: {"at_start": [], "appeared": [], "at_end": [], "vanished": []} for name in self._watch_names
            }
            for (name, pid, starttime), entry in sorted(
                self._watched.items(), key=lambda item: (item[1].first_seen, item[0])
            ):
                identity = (pid, starttime)
                process = self._processes.get(identity)
                attributed = process is not None and process.supervisor is not None
                alive = identity in self._final_alive
                base: dict[str, object] = {"pid": pid, "starttime": starttime}
                if entry.at_start:
                    watched[name]["at_start"].append(base)
                    if not alive:
                        watched[name]["vanished"].append({**base, "last_seen": entry.last_seen})
                if not attributed:
                    if not entry.at_start:
                        watched[name]["appeared"].append({**base, "first_seen": entry.first_seen})
                    if alive:
                        watched[name]["at_end"].append(base)
            return {
                "probe": {
                    "interval": self.interval,
                    "linger": self.linger,
                    "started_at": self.started_at,
                    "ended_at": self.ended_at,
                    "runner_exit_code": self.runner_exit_code,
                },
                "supervisors": supervisors,
                "processes": processes,
                "signals": [record for record in self._signals if record["supervisor"] is not None],
                "unattributed_signals": [record for record in self._signals if record["supervisor"] is None],
                "watched": watched,
            }


def main(argv: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    runner_args: list[str] | None = None
    if "--" in arguments:
        split = arguments.index("--")
        probe_args = arguments[:split]
        runner_args = arguments[split + 1 :]
    else:
        probe_args = arguments
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--output", type=Path, required=True, help="結果 JSON の保存先")
    parser.add_argument("--interval", type=float, default=0.01, help="/proc の観測の間隔（秒。既定 0.01）")
    parser.add_argument("--linger", type=float, default=3.0, help="cli.main が戻ってから観測を続ける秒数（既定 3）")
    parser.add_argument(
        "--watch-exe",
        action="append",
        default=[],
        metavar="BASENAME",
        help="runner の外で追う exe の basename（複数可）",
    )
    try:
        options = cast(_Options, parser.parse_args(probe_args))
        if runner_args is None:
            parser.error("-- の後ろに runner の CLI の引数が必要です")
        if not options.interval > 0:
            parser.error("--interval は 0 より大きい値にしてください")
        if not options.linger >= 0:
            parser.error("--linger は 0 以上の値にしてください")
        if any(not name or name != os.path.basename(name) for name in options.watch_exe):
            parser.error("--watch-exe は basename（パスを含まない）にしてください")
    except SystemExit as exit_:
        return exit_.code if isinstance(exit_.code, int) else 2
    probe = _Probe(interval=options.interval, linger=options.linger, watch=tuple(options.watch_exe))
    probe.scan(initial=True)
    stop = threading.Event()
    thread = threading.Thread(target=probe.observe, args=(stop,), daemon=True)
    probe.install()
    thread.start()
    exit_code: int | None = None
    try:
        exit_code = cli.main(runner_args)
        return exit_code
    finally:
        probe.restore()
        probe.runner_exit_code = exit_code
        stop.wait(probe.linger)
        stop.set()
        thread.join(timeout=max(10.0, probe.interval * 10))
        probe.scan(final=True)
        probe.ended_at = time.time()
        payload = probe.build_output()
        options.output.parent.mkdir(parents=True, exist_ok=True)
        options.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
