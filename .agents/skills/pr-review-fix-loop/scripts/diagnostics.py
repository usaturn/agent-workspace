"""停止済みレビュアーの安全なログ読み取りと、本文を保存しない失敗診断。"""

import json
import re
from collections.abc import Collection, Mapping
from pathlib import Path
from typing import Literal, cast

from pydantic import BaseModel, ConfigDict, Field

from tools.agent_runner import Attempt
from tools.agent_runner.diagnostics import (
    DIAGNOSTIC_READ_BYTES,
    Unavailable,
    valid_preparation_diagnostic,
)
from tools.agent_runner.diagnostics import (
    read_log_tail as _shared_read_log_tail,
)
from tools.agent_runner.models import PreparationDiagnostic


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_by_name=True, validate_by_alias=True, serialize_by_alias=True)


# 原因の分類（上から優先）。準備失敗は preparation_diagnostic から導き、モデル用パターンは照合しない
Cause = Literal[
    "preparation",
    "launcher_setup",
    "authentication",
    "approval",
    "rate_limit",
    "sandbox",
    "timeout",
    "connection",
    "runtime_error",
    "response_extraction",
    "review_tool_changed",
    "unknown",
]
DiagnosticItem = Literal["stdout", "stderr", "exit_code", "reported_state"]
Repair = Literal[
    "setup_pi_superagents",
    "install_opendesign_go_reasoning",
    "setup_provider",
    "forward_env",
    "refresh_pi_models",
]
NextAction = Literal[
    "run_setup",
    "forward_env",
    "provide_credential",
    "install_bwrap",
    "update_pi",
    "inspect_launcher",
    "refresh_pi_models",
]


class LauncherPreflight(StrictModel):
    """ランチャーが Pi を起動する前に止まった理由（列挙値と識別子だけ）。"""

    launcher: str
    kind: Literal["setup", "credential"]
    repair: Repair | None = None
    setup_script: str | None = None
    missing_env: str | None = None
    next_action: NextAction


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
    preparation_diagnostic: PreparationDiagnostic | None = None
    launcher_preflight: LauncherPreflight | None = None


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
# 旧 helper が SKILL.md の不一致で complete を止めたときの理由。reason_code を付ける前の記録も分類する
_LEGACY_SKILL_CHANGE_REASON = "loaded review skill changed during review"


def review_tool_changed(attempt: Attempt) -> bool:
    """失敗 payload が、固定したレビュー用 checkout の版の変化を示すか。"""
    payload = attempt.payload
    if not isinstance(payload, Mapping):
        return False
    data = cast(Mapping[str, object], payload)
    if data.get("reason_code") == "review_tool_changed":
        return True
    return data.get("reason") == _LEGACY_SKILL_CHANGE_REASON


# stdout が JSON のイベントの stream のランタイム。モデルの発言は JSON の文字列の中にだけあり、
# JSON でない行は CLI の出力である。Devin はモデルの発言を平文で stdout に書くため、
# 行の形ではランタイムの診断と区別できない。runtime 未確認の stdout も読まない
_EVENT_STREAM_RUNTIMES = frozenset({"claude-code", "codex", "cursor", "pi"})


def read_log_tail(path: Path | None, attempt: Attempt, output_dir: Path) -> tuple[str | None, Unavailable | None]:
    """``tools.agent_runner.diagnostics.read_log_tail`` へ委譲し、既存の安全条件と上限設定を保つ。"""
    return _shared_read_log_tail(path, attempt, output_dir, max_bytes=DIAGNOSTIC_READ_BYTES)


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


def _unobserved_log(path: Path | None, attempt: Attempt) -> Unavailable:
    if path is None:
        return "not_recorded"
    if not attempt.stop_confirmed:
        return "not_stopped"
    return "not_observed"


# 資格情報の不足は、環境変数の名前と不足の句の組、または共通ヘルパが明示した文言で判定する
_CREDENTIAL_ENV = re.compile(r"\b[A-Z][A-Z0-9_]*(?:_API_KEY|_TOKEN|_KEY)\b")
_CREDENTIAL_MISSING = re.compile(
    r"is not set|を設定してください|を export してください|環境変数が空|contains no visible characters"
)
_HELPER_CREDENTIAL_MISSING = "の資格情報がありません"
# 共通ヘルパ（pi-superagents-exec.zsh）の tier の確認の失敗の見出し（出力の最初の空でない行）。
# 見出しが一致する出力は、下の固定形式の行だけを根拠に分類する（_helper_repair）。
_HELPER_TIER_HEADER = "ERROR: pi-superagents の子 Pi が tier のモデルを使えません。"
# 共通ヘルパの tier guard の不足の見出し（tier の失敗の段落の後ろに続くことがある）。行全体で照合する。
_HELPER_GUARD_HEADER = "ERROR: pi-superagents の子 Pi で tier のモデルを確かめる拡張を、tier 設定が読み込みません。"
# 共通ヘルパの修復の記録の行（4 文字の空白で始まり、スクリプト名で終わる行全体）。スクリプト名は
# ヘルパの表の値だけで、tier 名・model の文字列などの自由記述を含まない。\n で区切った行に fullmatch で使う。
_HELPER_SETUP_RECORD = re.compile(r" {4}setup スクリプト: zsh scripts/(setup_pi(?:_[a-z_]+)?\.zsh)")
# 修復方法は、原因を確認できた既知の不足を述べる文言にだけ割り当てる。案内の行だけでは決めない。
# 共通ヘルパの出力は見出しで判別して固定形式の行だけを根拠にする（_helper_repair）
_TIER_SETUP_MESSAGES = (
    "tier 設定を読めないか",
    "tier のモデルを確かめる拡張を、tier 設定が読み込みません",
    "tier 設定を JSON として読み取れません",
    "superagents.modelTiers が object ではありません",
    "pi-superagents の設定が見つかりません",
    "pi-superagents-exec.zsh が見つかりません",
)
_EXTENSION_SETUP_MESSAGES = (
    "親 Pi 用の拡張が見つからないか",
    "子 Pi 用の拡張を読み込めません",
)
_MODELS_JSON_SETUP_MESSAGES = ("models.json の設定を確認してください", "is not defined in")
_MODELS_JSON_MISSING = re.compile(r"models\.json[^\n]*が見つかりません")
_HELPER_SETUP_MESSAGE = "setup が必要です"
_PROVIDER_SETUP_SCRIPT = re.compile(r"zsh\s+scripts/(setup_pi(?:_[a-z_]+)?\.zsh)\b")
_PROVIDER_SETUP_SCRIPT_NAME = re.compile(r"setup_pi_[a-z_]+\.zsh")
_NOT_PROVIDER_SETUP_SCRIPTS = frozenset({"setup_pi_superagents.zsh", "setup_pi_provider.zsh"})
# setup_pi.zsh は名前の形に合わないが、DeepInfra（pidid）の setup で DEEPINFRA_TOKEN が無いと止まる。
# 例外はランチャーと組でだけ許し、ほかのランチャーが同じ案内を出しても修復には使わない。
PROVIDER_SETUP_EXCEPTIONS: Mapping[tuple[str, str], tuple[str, ...]] = {
    ("pidid", "setup_pi.zsh"): ("DEEPINFRA_TOKEN",)
}


def is_provider_setup_script(name: str, *, launcher: str) -> bool:
    """provider の setup として実行してよいスクリプトか。ファイルの確認はしない。"""
    if (launcher, name) in PROVIDER_SETUP_EXCEPTIONS:
        return True
    return _PROVIDER_SETUP_SCRIPT_NAME.fullmatch(name) is not None and name not in _NOT_PROVIDER_SETUP_SCRIPTS


_BWRAP_MISSING = "bwrap (bubblewrap) が見つかりません"
_UPDATE_PI = "Pi を更新してください"
# 取り直せる provider の不足を述べる 1 行目（pi-superagents-exec.zsh の案内）にだけある語
_CATALOG_SHORTAGE = "保存済みのカタログ（models-store.json）にも"


def _helper_repair(lines: list[str], *, launcher: str, tool_root: Path) -> tuple[Repair | None, str | None]:
    """共通ヘルパの出力の修復。tier guard の不足の見出しと修復の記録の行だけを根拠にする。

    stderr のほかの場所（tier の model の文字列など）にある ``zsh scripts/...`` は使わない。
    記録の行は出てきた順に見て、既存の許可と実在の確認を満たす最初のスクリプトを採る。
    """
    if f"[{launcher}] {_HELPER_GUARD_HEADER}" in lines:
        return "setup_pi_superagents", None
    for line in lines:
        record = _HELPER_SETUP_RECORD.fullmatch(line)
        if record is None:
            continue
        name = record.group(1)
        script = tool_root / "scripts" / name
        if is_provider_setup_script(name, launcher=launcher) and script.is_file() and not script.is_symlink():
            return "setup_provider", name
    if _CATALOG_SHORTAGE in "\n".join(lines):
        return "refresh_pi_models", None
    return None, None


def launcher_preflight(
    stdout: str, stderr: str, *, launcher: str, tool_root: Path, agent_env: Collection[str]
) -> LauncherPreflight | None:
    """Pi を起動する前のランチャーと共通ヘルパの失敗だけを分類する。

    stdout にイベントや本文があれば Pi が起動しているので対象外。stderr の最初の空でない行の
    ``[<launcher>] `` 接頭辞は発信元の確認だけに使う。見出しが共通ヘルパの tier の確認と一致すれば
    修復は固定形式の行だけで決め、それ以外（個別ランチャー）は既知の不足を述べる文言でだけ決める。
    """
    if launcher == "pi" or stdout.strip():
        return None
    first = next((line for line in stderr.splitlines() if line.strip()), "")
    if not first.startswith(f"[{launcher}] "):
        return None
    names = set(agent_env)
    missing = _CREDENTIAL_ENV.search(stderr)
    if missing is not None and _CREDENTIAL_MISSING.search(stderr):
        name = missing.group(0)
        if name in names:
            return LauncherPreflight(
                launcher=launcher,
                kind="credential",
                repair=None,
                missing_env=name,
                next_action="provide_credential",
            )
        return LauncherPreflight(
            launcher=launcher,
            kind="credential",
            repair="forward_env",
            missing_env=name,
            next_action="forward_env",
        )
    if _HELPER_CREDENTIAL_MISSING in stderr:
        return LauncherPreflight(
            launcher=launcher,
            kind="credential",
            repair=None,
            next_action="provide_credential",
        )
    repair: Repair | None = None
    setup_script: str | None = None
    lines = stderr.split("\n")
    if first == f"[{launcher}] {_HELPER_TIER_HEADER}":
        repair, setup_script = _helper_repair(lines, launcher=launcher, tool_root=tool_root)
    elif any(message in stderr for message in _TIER_SETUP_MESSAGES):
        repair = "setup_pi_superagents"
    elif any(message in stderr for message in _EXTENSION_SETUP_MESSAGES):
        repair = "install_opendesign_go_reasoning"
    elif (
        any(message in stderr for message in _MODELS_JSON_SETUP_MESSAGES)
        or _MODELS_JSON_MISSING.search(stderr)
        or _HELPER_SETUP_MESSAGE in stderr
    ):
        for name in _PROVIDER_SETUP_SCRIPT.findall(stderr):
            script = tool_root / "scripts" / name
            if is_provider_setup_script(name, launcher=launcher) and script.is_file() and not script.is_symlink():
                repair, setup_script = "setup_provider", name
                break
    elif _CATALOG_SHORTAGE in stderr:
        repair = "refresh_pi_models"
    if repair is not None:
        next_action: NextAction = "refresh_pi_models" if repair == "refresh_pi_models" else "run_setup"
    elif _BWRAP_MISSING in stderr:
        next_action = "install_bwrap"
    elif _UPDATE_PI in stderr:
        next_action = "update_pi"
    else:
        next_action = "inspect_launcher"
    return LauncherPreflight(
        launcher=launcher,
        kind="setup",
        repair=repair,
        setup_script=setup_script,
        next_action=next_action,
    )


def preflight_cause(preflight: LauncherPreflight) -> Cause:
    """起動前確認の分類を、既存の診断の原因に写す。"""
    return "authentication" if preflight.kind == "credential" else "launcher_setup"


def diagnose_attempt(
    attempt: Attempt,
    output_dir: Path,
    *,
    runtime: str | None,
    launcher: str | None = None,
    tool_root: Path | None = None,
    agent_env: Collection[str] = (),
) -> AttemptDiagnostic:
    """1 回の試行の診断。ログは ``read_log_tail`` の条件でだけ読み、読んだ文は分類にだけ使う。

    ``runtime`` は担当の設定のランタイム（分からなければ None）。JSON のイベントの stream でない stdout は読まない。
    準備境界の診断（``preparation_diagnostic``）がある場合は ``cause="preparation"`` とし、モデル用
    ``CAUSE_PATTERNS`` を照合しない。``launcher`` は担当の ``command[0]`` の basename で、runtime が pi のときに
    起動前確認の失敗を分類する。
    """
    unavailable: dict[DiagnosticItem, Unavailable] = {}
    if attempt.exit_code is None:
        unavailable["exit_code"] = "not_observed"
    if attempt.reported_state is None:
        unavailable["reported_state"] = "not_observed"
    preparation = valid_preparation_diagnostic(attempt.preparation_diagnostic)
    if preparation is not None:
        unavailable["stdout"] = _unobserved_log(attempt.stdout_path, attempt)
        unavailable["stderr"] = _unobserved_log(attempt.stderr_path, attempt)
        return AttemptDiagnostic(
            agent_id=attempt.agent_id,
            state=attempt.state,
            reported_state=attempt.reported_state,
            exit_code=attempt.exit_code,
            stop_confirmed=attempt.stop_confirmed,
            elapsed_seconds=attempt.elapsed_seconds,
            cause="preparation",
            unavailable=unavailable,
            preparation_diagnostic=preparation,
        )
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
    # 両ログを丸ごと読めたときだけ、失敗の報告の有無を観測したとみなす。
    # partial のログは、切れた行に試行を終わらせた失敗が隠れうる。
    observed = "stdout" not in unavailable and "stderr" not in unavailable
    text, reported = diagnostic_text(stdout, stderr, runtime=runtime, successful=attempt.state == "success")
    cause = classify_cause(text, attempt, reported=reported, observed=observed)
    preflight: LauncherPreflight | None = None
    if (
        runtime == "pi"
        and launcher is not None
        and launcher != "pi"
        and attempt.stop_confirmed
        and attempt.exit_code not in (None, 0)
        and observed
    ):
        preflight = launcher_preflight(
            stdout or "",
            stderr or "",
            launcher=launcher,
            tool_root=tool_root if tool_root is not None else Path(),
            agent_env=agent_env,
        )
        if preflight is not None:
            cause = preflight_cause(preflight)
    # 版の変化は失敗 payload の分類で示す。ログの見かけの文言で上書きしない
    if review_tool_changed(attempt):
        cause = "review_tool_changed"
    return AttemptDiagnostic(
        agent_id=attempt.agent_id,
        state=attempt.state,
        reported_state=attempt.reported_state,
        exit_code=attempt.exit_code,
        stop_confirmed=attempt.stop_confirmed,
        elapsed_seconds=attempt.elapsed_seconds,
        cause=cause,
        unavailable=unavailable,
        launcher_preflight=preflight,
    )
