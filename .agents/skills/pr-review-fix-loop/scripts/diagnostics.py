"""停止済みレビュアーの安全なログ読み取りと、本文を保存しない失敗診断。"""

import errno
import json
import os
import re
import stat
from pathlib import Path
from typing import Literal, cast

from pydantic import BaseModel, ConfigDict, Field

from tools.agent_runner import Attempt


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_by_name=True, validate_by_alias=True, serialize_by_alias=True)


# 原因の分類（上から優先）と、ログ・値を取得できなかった理由。どちらも固定の語彙で、ログの文字列を入れない
Cause = Literal[
    "authentication",
    "approval",
    "rate_limit",
    "sandbox",
    "timeout",
    "connection",
    "runtime_error",
    "response_extraction",
    "unknown",
]
Unavailable = Literal[
    "not_recorded",
    "not_stopped",
    "sensitive",
    "outside_output",
    "missing",
    "not_regular_file",
    "unreadable",
    "partial",
    "not_observed",
]
DiagnosticItem = Literal["stdout", "stderr", "exit_code", "reported_state"]


class AttemptDiagnostic(StrictModel):
    """runner の 1 回の試行の診断。値は列挙値・数値・識別子だけ。"""

    agent_id: str
    state: str
    reported_state: str | None
    exit_code: int | None
    stop_confirmed: bool
    elapsed_seconds: float
    cause: Cause
    unavailable: dict[DiagnosticItem, Unavailable] = Field(default_factory=dict[DiagnosticItem, Unavailable])


class ReviewerDiagnostic(StrictModel):
    """失敗した担当のいるレビュアーの診断（``cycle-<n>/diagnostics/<request_id>.json``）。"""

    schema_: Literal["pr-review-fix-loop/v1"] = Field(default="pr-review-fix-loop/v1", alias="schema")
    kind: Literal["diagnostic"] = "diagnostic"
    request_id: str
    role: str
    requested_agent: str
    actual_agent: str
    verdict: Literal["accepted", "rejected"]
    stage: Literal["runner", "payload", "binding", "head", "artifacts"] | None
    state: str
    attempts: list[AttemptDiagnostic]


# 各ログの末尾の読み取り上限。pi の agent_end は会話の履歴全体を 1 行に含み、1 MiB を超えるため、
# 大きな履歴の後の終端失敗も読み取れる大きさにする。
DIAGNOSTIC_READ_BYTES = 64 << 20
# HTTP の状態コードは、これらの語に続くときだけ数える（Traceback の行番号などを状態コードと取り違えない）
_STATUS = r"(?:\bhttp(?:/[\d.]+)?|\bstatus(?:[ _-]?code)?|\berror[ _-]code)\W{0,3}"
# 上から照合し、最初に当たった分類を採る。最初に取る手が決まる具体的なものを先に、結果としても出る例外を後に置く
CAUSE_PATTERNS: tuple[tuple[Cause, re.Pattern[str]], ...] = tuple(
    (cause, re.compile(pattern, re.IGNORECASE))
    for cause, pattern in cast(
        tuple[tuple[Cause, str], ...],
        (
            (
                "authentication",
                r"unauthori[sz]ed|\bforbidden\b|invalid[ _-]?(?:x-)?api[ _-]?key|(?:missing|no)[ _-]?api[ _-]?key"
                r"|api[ _-]?key[ _-]?is[ _-]?invalid|not (?:logged in|authenticated)|login required"
                r"|please (?:log|sign)[ -]?in|authentication[ _-]?(?:error|failed|required)"
                r"|(?:missing|invalid)_credential|credentials? (?:missing|invalid|expired)|token (?:has )?expired"
                r"|(?-i:\bAUTH\b)|" + _STATUS + r"40[13]\b",
            ),
            (
                "approval",
                r"approval[ _-]?required|requires? (?:user )?approval|(?:awaiting|waiting for) approval"
                r"|workspace trust|trust (?:this|the contents)|the user rejected (?:tool|escalating)",
            ),
            (
                "rate_limit",
                r"rate[ _-]?limit|too many requests|quotas?(?:\b|[ _-]?exceeded)"
                r"|insufficient[ _-](?:credits?|balance|funds|quota)|usage[ _-]limit|" + _STATUS + r"429\b",
            ),
            ("sandbox", r"\bbwrap:"),
            (
                "timeout",
                r"\btimed[ -]?out\b|deadline[ _-]exceeded|\bETIMEDOUT\b|\btimeout(?:error|exception)\b"
                r"|(?-i:\bTIMEOUT\b)|(?-i:\b[A-Z]\w*Timeout\b)"
                r"|\b(?:gateway|request|read|connect(?:ion)?|socket|operation) time[ -]?out\b"
                r"|" + _STATUS + r"(?:408|504)\b",
            ),
            (
                "connection",
                r"connection[ _-]?(?:reset|refused|closed|aborted|error|lost|failed)|connect[ _-]?error"
                r"|(?-i:\b(?:TRANSPORT|SERVER)\b)"
                r"|\bECONN(?:RESET|REFUSED|ABORTED)\b|\bENOTFOUND\b|\bEAI_AGAIN\b|\bE(?:HOST|NET)UNREACH\b|\bEPIPE\b"
                r"|broken pipe|remote ?disconnected|socket hang ?up|fetch failed|network (?:error|(?:is )?unreachable)"
                r"|\b(?:ssl|tls)[ _-]?(?:error|handshake|alert)|certificate verify failed|getaddrinfo|name resolution"
                r"|bad gateway|service unavailable|\boverloaded|internal server error"
                r"|" + _STATUS + r"5(?:00|02|03|29)\b",
            ),
            (
                "runtime_error",
                r"traceback \(most recent call last\)|\bpanic(?:ked)?\b|uncaught (?:exception|error)"
                r"|unhandled (?:exception|error|(?:promise )?rejection)|segmentation fault"
                r"|core dumped|\bfatal error\b",
            ),
        ),
    )
)
# JSON でない stdout の行のうち、CLI の診断として数える行（行頭のコロン付き・角括弧付きの診断）。字下げした引用や
# 「Error handling for ...」のような文は数えない
_DIAGNOSTIC_LINE = re.compile(
    r"(?:\[(?:error|fatal|panic|critical)\]|(?:fatal|panic|critical):|traceback \(most recent call last\)"
    r"|[\w.]*(?:error|exception):|bwrap:)",
    re.IGNORECASE,
)
_EXTRACTION_STATES = frozenset({"response_failed", "missing_result", "invalid_result"})
# stdout が JSON のイベントの stream のランタイム。モデルの発言は JSON の文字列の中にだけあり、
# JSON でない行は CLI の出力である。Devin はモデルの発言を平文で stdout に書くため、
# 行の形ではランタイムの診断と区別できない。grok-build と runtime 未確認の stdout も読まない
_EVENT_STREAM_RUNTIMES = frozenset({"claude-code", "codex", "cursor", "pi"})


def read_log_tail(path: Path | None, attempt: Attempt, output_dir: Path) -> tuple[str | None, Unavailable | None]:
    """試行のログの末尾（``DIAGNOSTIC_READ_BYTES`` まで）を読む。読まない・読めないときは (None, 理由)。

    停止を確認できない試行（生きた書き手が差し替えうる）、``sensitive_paths``、このレビューの runner の出力の外、
    symlink・特殊ファイルは読まない。上限を超えたら末尾だけを読み、理由に ``partial`` を返す。
    末尾の読み始めが行の途中なら、切れた最初の行を捨てる。
    """
    if path is None:
        return None, "not_recorded"
    if not attempt.stop_confirmed:
        return None, "not_stopped"
    path, output_dir = path.absolute(), output_dir.absolute()
    if ".." in path.parts or ".." in output_dir.parts or not path.is_relative_to(output_dir):
        return None, "outside_output"
    sensitive = [Path(os.path.abspath(item)) for item in attempt.sensitive_paths]
    if any(path == item or path.is_relative_to(item) for item in sensitive):
        return None, "sensitive"
    try:
        # 最終要素だけの O_NOFOLLOW では親ディレクトリの symlink を通ってしまう。
        # 各ディレクトリを fd で固定し、全要素を symlink をたどらずに開く。
        parent_fd = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            for component in path.parts[1:-1]:
                child_fd = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_fd)
                os.close(parent_fd)
                parent_fd = child_fd
            descriptor = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent_fd)
        finally:
            os.close(parent_fd)
    except FileNotFoundError:
        return None, "missing"
    except OSError as error:
        return None, "not_regular_file" if error.errno in (errno.ELOOP, errno.ENOTDIR) else "unreadable"
    try:
        with os.fdopen(descriptor, "rb") as stream:
            size = os.fstat(stream.fileno())
            if not stat.S_ISREG(size.st_mode):
                return None, "not_regular_file"
            partial = size.st_size > DIAGNOSTIC_READ_BYTES
            boundary = b"\n"
            if partial:
                # 読み始めの直前の 1 バイトで、末尾が行境界から始まるかを確かめる（分類には使わない）。
                stream.seek(size.st_size - DIAGNOSTIC_READ_BYTES - 1)
                boundary = stream.read(1)
            data = stream.read(DIAGNOSTIC_READ_BYTES)
            if boundary != b"\n":
                # 行の途中から始まる断片はモデル本文かもしれないので診断の行として扱わない。
                data = data.partition(b"\n")[2]
    except OSError:
        return None, "unreadable"
    return data.decode("utf-8", errors="replace"), "partial" if partial else None


def _failure_event(event: dict[str, object]) -> bool:
    """stdout の JSON のイベントが失敗の経路か。ツールの出力・モデルの本文のイベントは数えない。"""
    kind, subtype, reason = event.get("type"), event.get("subtype"), event.get("reason")
    return (
        (isinstance(kind, str) and ("error" in kind.lower() or "fail" in kind.lower()))
        or event.get("is_error") is True
        or (isinstance(subtype, str) and subtype.lower().startswith("error"))
        or bool(event.get("error"))
        or (isinstance(reason, dict) and cast(dict[str, object], reason).get("kind") == "error")
    )


def _retry_notice(event: dict[str, object]) -> bool:
    """自動の再試行の通知（Claude Code の system/api_retry、pi の auto_retry_start・auto_retry_end など）。"""
    names = (event.get("type"), event.get("subtype"))
    return any(isinstance(name, str) and "retry" in name.lower() for name in names)


def _latest_assistant(event: dict[str, object]) -> dict[str, object] | None:
    """pi の ``message``・``messages`` から最後の assistant メッセージを取る。"""
    messages = event.get("messages")
    latest: dict[str, object] | None = None
    for item in [event.get("message"), *(cast(list[object], messages) if isinstance(messages, list) else [])]:
        if isinstance(item, dict) and cast(dict[str, object], item).get("role") == "assistant":
            latest = cast(dict[str, object], item)
    return latest


def _event_error_text(event: dict[str, object], *, runtime: str | None) -> str:
    """確認できる CLI エラーフィールドだけを取る。result/content は失敗イベントでもモデル本文。"""
    kind = event.get("type")
    if kind != "error" and not (runtime == "codex" and kind == "turn.failed"):
        return ""
    error = event.get("error")
    if isinstance(error, dict):
        message = cast(dict[str, object], error).get("message")
    else:
        message = event.get("message")
    return message if isinstance(message, str) else ""


_RETRY_LINE = re.compile(r"\bretr(?:y|ying|ied|ies)\b", re.IGNORECASE)


def diagnostic_text(
    stdout: str | None, stderr: str | None, *, runtime: str | None, successful: bool
) -> tuple[str, bool]:
    """終端の失敗だけを返す。本文や回復前の失敗と区別できないものは原因にしない。

    成功した試行に失敗原因は付けない。失敗イベントは最後のものだけを使い、retry 開始・成功や
    最後の正常な assistant/result で過去の失敗を捨てる。pi は最後の errorMessage、再試行終了は
    finalError、ほかは runtime の確認できるエラーフィールドだけを読む。
    構造化された終端失敗があれば stderr と混ぜない。stderr に retry の記録がある場合や、正常な応答が
    過去の失敗を捨てた場合も、回復前後の行を確実に分離できないため照合せず unknown にする。
    過去の失敗が無い正常な応答だけでは stderr を捨てない。
    """
    if successful:
        return "", False
    terminal: str | None = None
    uncertain = False
    for line in (stdout or "").split("\n"):
        try:
            event: object = json.loads(line)
        except ValueError, RecursionError:
            if _RETRY_LINE.search(line):
                terminal = None
                uncertain = True
            elif _DIAGNOSTIC_LINE.match(line):
                terminal = line
            continue
        if not isinstance(event, dict):
            continue
        mapping = cast(dict[str, object], event)
        if _retry_notice(mapping):
            terminal = None
            uncertain = True
            if mapping.get("success") is False:
                error = mapping.get("finalError")
                terminal = error if isinstance(error, str) else ""
        elif runtime == "pi" and (message := _latest_assistant(mapping)) is not None:
            if message.get("stopReason") == "error":
                error = message.get("errorMessage")
                terminal = error if isinstance(error, str) else ""
            else:
                # 正常応答で過去の失敗を捨てた後は、古い stderr を再利用しない。
                uncertain |= terminal is not None
                terminal = None
        elif _failure_event(mapping):
            terminal = _event_error_text(mapping, runtime=runtime)
        elif (
            mapping.get("type") == "result"
            and runtime in {"claude-code", "cursor"}
            and mapping.get("subtype") == "success"
        ) or (runtime == "codex" and mapping.get("type") == "turn.completed"):
            uncertain |= terminal is not None
            terminal = None
    if terminal is not None:
        return terminal, True
    # stderr は stdout と時系列を対応付けられない。回復後や retry を含む場合は未確定として扱う。
    if uncertain or _RETRY_LINE.search(stderr or ""):
        return "", True
    return stderr or "", False


def classify_cause(text: str, attempt: Attempt, *, reported: bool, observed: bool) -> Cause:
    """診断の文を既知のパターンと上から照合した分類名。照合した文字列は返さない。

    どれにも当たらなければ、stdout・stderr を丸ごと観測でき（``observed``）、試行を終わらせた失敗の報告が無く
    （``reported`` が偽）、停止を確認でき、終了コード 0 なのに結果を得られず、adapter も成功と分類しておらず、
    秘密の残る保持物も無いときだけ ``response_extraction``（応答を取り出せなかった）、ほかは ``unknown``。
    報告された失敗や、観測できなかったログを、取り出しの失敗と推測しない。
    """
    for cause, pattern in CAUSE_PATTERNS:
        if pattern.search(text):
            return cause
    if (
        observed
        and not reported
        and attempt.stop_confirmed
        and attempt.exit_code == 0
        and attempt.state in _EXTRACTION_STATES
        and attempt.reported_state != "success"
        and not attempt.sensitive_paths
    ):
        return "response_extraction"
    return "unknown"


def diagnose_attempt(attempt: Attempt, output_dir: Path, *, runtime: str | None) -> AttemptDiagnostic:
    """1 回の試行の診断。ログは ``read_log_tail`` の条件でだけ読み、読んだ文は分類にだけ使う。

    ``runtime`` は担当の設定のランタイム（分からなければ None）。JSON のイベントの stream でない stdout は読まない。
    """
    unavailable: dict[DiagnosticItem, Unavailable] = {}
    stdout, missing = (
        read_log_tail(attempt.stdout_path, attempt, output_dir)
        if runtime in _EVENT_STREAM_RUNTIMES
        else (None, "not_observed")
    )
    if missing is not None:
        unavailable["stdout"] = missing
    stderr, missing = read_log_tail(attempt.stderr_path, attempt, output_dir)
    if missing is not None:
        unavailable["stderr"] = missing
    if attempt.exit_code is None:
        unavailable["exit_code"] = "not_observed"
    if attempt.reported_state is None:
        unavailable["reported_state"] = "not_observed"
    # 両ログを丸ごと読めたときだけ、失敗の報告の有無を観測したとみなす。
    # partial のログは、切れた行に試行を終わらせた失敗が隠れうる。
    observed = "stdout" not in unavailable and "stderr" not in unavailable
    text, reported = diagnostic_text(stdout, stderr, runtime=runtime, successful=attempt.state == "success")
    return AttemptDiagnostic(
        agent_id=attempt.agent_id,
        state=attempt.state,
        reported_state=attempt.reported_state,
        exit_code=attempt.exit_code,
        stop_confirmed=attempt.stop_confirmed,
        elapsed_seconds=attempt.elapsed_seconds,
        cause=classify_cause(text, attempt, reported=reported, observed=observed),
        unavailable=unavailable,
    )
