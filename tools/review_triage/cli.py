"""レビュートリアージ PoC の CLI（#389 cli）。

input（#383）・client（#385）・policy（#387）を 1 つのコマンドで結線する。
既定は通信しない dry-run で、送信候補の state と内容ハッシュを書き出す。
``--live`` は許可ファイルに書いたハッシュの state だけを Jev へ送る。
``--response-file`` は保存した outcome を再生する。
書き込むのは新規作成した出力ディレクトリの中だけで、git は読み取り専用のサブコマンドだけを使う。
使い方の定義元は ``README.rst``、型と署名の定義元は ``interfaces.rst``。
"""

import os
import re
import shutil
import subprocess
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

from pydantic import BaseModel, ConfigDict

from tools.review_triage.models import ReviewFinding

__all__ = [
    "EvidenceNote",
    "FindingEvidence",
    "GitError",
    "GitSource",
    "LocationRef",
    "build_evidence",
    "candidate_pairs",
    "location_refs",
]

CONTEXT_LINES = 5  # 抜粋で参照の前後に足す行数
PAIR_LINE_GAP = 5  # 重複候補とみなす、同じパスの参照の間の最大行数
MAX_EXCERPTS_PER_FINDING = 6
BLOB_BYTE_LIMIT = 1_000_000  # 読む blob と差分の上限（バイト）
GIT_TIMEOUT_S = 30.0

_SPAN = re.compile(r"`([^`\n]+)`")
# `path:481`–`483` のように、終わりの行が別のバッククォートにある形
_SPLIT_RANGE = re.compile(r"`([^`\n]*:L?[1-9][0-9]{0,8})`\s*[-–~〜]\s*`L?([1-9][0-9]{0,8})`")
# 行番号は 9 桁まで。巨大な値で int() の桁数上限に当たらないようにする
_REF = re.compile(r"(?P<path>[^\s:`]*):L?(?P<start>[1-9][0-9]{0,8})(?:\s*[-–~〜]\s*L?(?P<end>[1-9][0-9]{0,8}))?")
_HEAD = re.compile(r"[0-9a-f]{7,40}")
_FULL_HEAD = re.compile(r"[0-9a-f]{40}")
# パスに含めない文字の一般カテゴリ（input のパス逸脱と同じ）。端末と Markdown の表示でもエスケープする
_HIDDEN_CATEGORIES = frozenset({"Cc", "Cf", "Cs", "Zl", "Zp"})
_REGULAR_MODES = frozenset({"100644", "100755"})


class LocationRef(NamedTuple):
    """``location`` の 1 つの参照。``path`` が空文字なら、直前に解決したパスを指す。"""

    path: str
    start: int
    end: int


def location_refs(location: str) -> tuple[LocationRef, ...]:
    """``location`` のバッククォートで囲んだ ``path:行`` の参照を出現順に返す純粋関数。

    ``path:12``・``path:10-12``・``path:L10-L20``・``:586``（直前のパス）と、
    終わりの行が別のバッククォートにある ``path:481``–``483`` を読む。``end < start`` の参照は捨てる。
    """
    text = _SPLIT_RANGE.sub(lambda match: f"`{match.group(1)}-{match.group(2)}`", location)
    refs: list[LocationRef] = []
    for span in _SPAN.findall(text):
        match = _REF.fullmatch(span.strip())
        if match is None:
            continue
        start = int(match.group("start"))
        end = int(match.group("end") or start)
        if end >= start:
            refs.append(LocationRef(match.group("path"), start, end))
    return tuple(refs)


# --- git の読み取り ---------------------------------------------------------------


class GitError(Exception):
    """git の読み取りに失敗した。メッセージは短い英語で、ファイルの本文を含めない。"""


def _usable_path(path: str) -> bool:
    """リポジトリ root からの正規化された POSIX パスで、``committed_context`` のキーに使えるか。

    input のパス逸脱の規則に、キー文法の区切りと衝突する ``#`` を加えたもの。
    """
    if not path or path.startswith(("/", "~")) or "\\" in path or "#" in path:
        return False
    if any(unicodedata.category(char) in _HIDDEN_CATEGORIES for char in path):
        return False
    return all(part not in ("", ".", "..") for part in path.split("/"))


def _git_env(environ: Mapping[str, str]) -> dict[str, str]:
    """``GIT_`` で始まる変数を除き、読み取り専用で通信しない設定を足す。"""
    env = {name: value for name, value in environ.items() if not name.startswith("GIT_")}
    env.update(
        GIT_LITERAL_PATHSPECS="1",  # パスをパターンとして解釈しない
        GIT_NO_LAZY_FETCH="1",  # partial clone で不足した object を取りに行かない（通信しない）
        GIT_OPTIONAL_LOCKS="0",  # index の更新などの任意の書き込みをしない
        GIT_TERMINAL_PROMPT="0",
    )
    return env


def _ls_tree_entry(listing: bytes, path: str) -> tuple[str, str, str, int] | None:
    """``git ls-tree -z -l`` の出力から ``path`` の (mode, type, object, size) を取り出す。無ければ ``None``。"""
    wanted = path.encode("utf-8")
    for record in listing.split(b"\0"):
        meta, tab, name = record.partition(b"\t")
        if not tab or name != wanted:
            continue
        fields = meta.decode("ascii", "replace").split()
        if len(fields) != 4:
            return None
        mode, kind, oid, size = fields
        return mode, kind, oid, int(size) if size.isdigit() else -1
    return None


class GitSource:
    """git の作業ツリーから、対象 commit の committed 内容を読み取り専用のサブコマンドで読む。

    使うサブコマンドは ``rev-parse``・``ls-tree``・``cat-file``・``diff``（commit 同士）だけで、
    作業ツリー・index・refs へ書き込まない。パスはリポジトリ root からの相対として扱う。
    """

    def __init__(self, repo: Path) -> None:
        git = shutil.which("git")
        if git is None:
            raise GitError("git is not available")
        self._git = git
        self._env = _git_env(os.environ)
        self._root = repo
        top = self._run("rev-parse", "--show-toplevel").strip()
        if not top:
            raise GitError("git rev-parse did not report a work tree")
        self._root = Path(os.fsdecode(top))
        self._blobs: dict[tuple[str, str], tuple[str, ...] | str] = {}

    @property
    def root(self) -> Path:
        """作業ツリーの root。"""
        return self._root

    def _run(self, *args: str) -> bytes:
        try:
            completed = subprocess.run(
                [self._git, "-C", os.fspath(self._root), *args],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                env=self._env,
                timeout=GIT_TIMEOUT_S,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise GitError(f"git {args[0]} failed ({type(exc).__name__})") from exc
        if completed.returncode != 0:
            raise GitError(f"git {args[0]} exited with status {completed.returncode}")
        return completed.stdout

    def resolve_commit(self, sha: str) -> str:
        """7〜40 桁の小文字 hex を 40 桁の commit に解決する。解決できなければ ``GitError``。"""
        if not _HEAD.fullmatch(sha):
            raise GitError("a commit must be 7 to 40 lowercase hex characters")
        full = self._run("rev-parse", "--verify", "--quiet", "--end-of-options", f"{sha}^{{commit}}")
        text = full.decode("ascii", "replace").strip()
        if not _FULL_HEAD.fullmatch(text):
            raise GitError("only SHA-1 object names are supported")
        return text

    def blob_lines(self, commit: str, path: str) -> tuple[str, ...] | str:
        """``commit`` の通常ファイル ``path`` の行（行末の ``\\r`` を除く）。使えなければ理由の短文を返す。"""
        key = (commit, path)
        if key not in self._blobs:
            self._blobs[key] = self._load_blob(commit, path)
        return self._blobs[key]

    def _load_blob(self, commit: str, path: str) -> tuple[str, ...] | str:
        if not _usable_path(path):
            return "unusable path"
        try:
            entry = _ls_tree_entry(self._run("ls-tree", "-z", "-l", "--full-tree", commit, "--", path), path)
            if entry is None:
                return "not found at reviewed head"
            mode, kind, oid, size = entry
            if kind != "blob" or mode not in _REGULAR_MODES:
                return "not a regular file at reviewed head"
            if size > BLOB_BYTE_LIMIT:
                return f"larger than {BLOB_BYTE_LIMIT} bytes"
            data = self._run("cat-file", "blob", oid)
        except GitError as exc:
            return str(exc)
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            return "not valid UTF-8"
        if not text:
            return ()
        # splitlines() は \x0c や U+2028 でも分けるため、エディタや git と行番号がずれる
        lines = text.split("\n")
        if text.endswith("\n"):
            lines.pop()
        return tuple(line.removesuffix("\r") for line in lines)

    def diff(self, base: str, head: str, path: str) -> str | None:
        """``base`` から ``head`` への ``path`` の差分。空・読めない・UTF-8 でない・上限超過なら ``None``。

        利用者の git 設定で見出しや形式が変わらないよう、prefix・色・外部 diff・textconv・rename を固定する。
        """
        if not _usable_path(path):
            return None
        try:
            data = self._run(
                "diff",
                "--no-color",
                "--no-ext-diff",
                "--no-textconv",
                "--no-renames",
                "--no-relative",
                "--src-prefix=a/",
                "--dst-prefix=b/",
                "--unified=3",
                base,
                head,
                "--",
                path,
            )
        except GitError:
            return None
        if not data or len(data) > BLOB_BYTE_LIMIT:
            return None
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            return None


# --- evidence と重複候補 ------------------------------------------------------------


class EvidenceNote(BaseModel):
    """1 指摘の evidence の記録（``run.json`` に書く）。参照のキーと理由だけで、本文を持たない。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    finding_id: str
    context_keys: tuple[str, ...] = ()
    unresolved: tuple[str, ...] = ()


@dataclass(frozen=True)
class FindingEvidence:
    """``prepare_state`` に渡す ``committed_context`` と、組の選択に使う参照（前後に広げる前の範囲）。"""

    context: dict[str, str]
    anchors: tuple[LocationRef, ...]
    note: EvidenceNote


def build_evidence(
    finding: ReviewFinding, source: GitSource, *, head: str, diff_base: str | None = None
) -> FindingEvidence:
    """``finding.location`` の行番号付き参照から、対象 HEAD の抜粋を ``committed_context`` にする。

    抜粋は参照の前後 ``CONTEXT_LINES`` 行を含み、各行に行番号を付ける。
    同じパスで重なるか隣接する範囲は 1 つにし、1 指摘あたり ``MAX_EXCERPTS_PER_FINDING`` 件までにする。
    使えない参照は飛ばし、理由を ``note.unresolved`` に残す。
    ``diff_base`` を渡すと、抜粋したパスごとに ``diff:<path>`` を足す。
    """
    files: dict[str, tuple[str, ...]] = {}  # 解決したパスの行（最初の出現順）
    anchors: list[LocationRef] = []
    unresolved: list[str] = []
    last: str | None = None
    for ref in location_refs(finding.location or ""):
        shown = f"{ref.path}:{ref.start}-{ref.end}"
        resolved = _resolve(ref.path, last, list(files), source, head)
        if isinstance(resolved, str):
            unresolved.append(f"{shown}: {resolved}")
            continue
        path, lines = resolved
        if ref.start > len(lines):
            unresolved.append(f"{shown}: line out of range")
            continue
        files[path] = lines
        last = path
        anchors.append(LocationRef(path, ref.start, min(ref.end, len(lines))))
    excerpts = _excerpts(anchors, files)
    if len(excerpts) > MAX_EXCERPTS_PER_FINDING:
        unresolved.append(f"excerpt limit reached: {len(excerpts) - MAX_EXCERPTS_PER_FINDING} excerpt(s) dropped")
        excerpts = excerpts[:MAX_EXCERPTS_PER_FINDING]
    context: dict[str, str] = {}
    for path, start, end in excerpts:
        numbered = (f"{number:>6}  {files[path][number - 1]}" for number in range(start, end + 1))
        context[f"blob:{path}#L{start}-L{end}"] = "\n".join(numbered)
    if diff_base is not None:
        for path in dict.fromkeys(path for path, _, _ in excerpts):
            text = source.diff(diff_base, head, path)
            if text:
                context[f"diff:{path}"] = text
    note = EvidenceNote(finding_id=finding.finding_id, context_keys=tuple(context), unresolved=tuple(unresolved))
    return FindingEvidence(context=context, anchors=tuple(anchors), note=note)


def _resolve(
    path: str, last: str | None, seen: Sequence[str], source: GitSource, head: str
) -> tuple[str, tuple[str, ...]] | str:
    """参照のパスを解決して (パス, 行) を返す。解決できなければ理由の短文を返す。

    空のパスは直前に解決したパス。対象 HEAD に無い短いパスは、同じ位置欄で解決済みのパスとの後方一致が
    1 件だけのときに、そのパスとみなす。
    """
    if not path:
        if last is None:
            return "bare line reference without a preceding path"
        path = last
    lines = source.blob_lines(head, path)
    if not isinstance(lines, str):
        return path, lines
    matches = [candidate for candidate in seen if candidate.endswith("/" + path)]
    if len(matches) > 1:
        return "ambiguous short path"
    if matches:
        found = source.blob_lines(head, matches[0])
        if not isinstance(found, str):
            return matches[0], found
    return lines


def _excerpts(anchors: Sequence[LocationRef], files: Mapping[str, tuple[str, ...]]) -> list[tuple[str, int, int]]:
    """参照を前後に広げ、同じパスで重なるか隣接する範囲を 1 つにする（パスの出現順・開始行の順）。"""
    spans: dict[str, list[tuple[int, int]]] = {}
    for anchor in anchors:
        count = len(files[anchor.path])
        spans.setdefault(anchor.path, []).append(
            (max(1, anchor.start - CONTEXT_LINES), min(count, anchor.end + CONTEXT_LINES))
        )
    merged: list[tuple[str, int, int]] = []
    for path, ranges in spans.items():
        for start, end in sorted(ranges):
            if merged and merged[-1][0] == path and start <= merged[-1][2] + 1:
                merged[-1] = (path, merged[-1][1], max(merged[-1][2], end))
            else:
                merged.append((path, start, end))
    return merged


def candidate_pairs(
    findings: Sequence[ReviewFinding], anchors: Mapping[str, Sequence[LocationRef]]
) -> tuple[tuple[str, str], ...]:
    """別のレビューファイルの指摘で、同じパスの参照の間が ``PAIR_LINE_GAP`` 行以内の組を ``findings`` の順に返す。"""
    pairs: list[tuple[str, str]] = []
    for index, first in enumerate(findings):
        for second in findings[index + 1 :]:
            if first.source_file == second.source_file:
                continue
            if _near(anchors.get(first.finding_id, ()), anchors.get(second.finding_id, ())):
                pairs.append((first.finding_id, second.finding_id))
    return tuple(pairs)


def _near(first: Sequence[LocationRef], second: Sequence[LocationRef]) -> bool:
    return any(
        a.path == b.path and max(a.start, b.start) - min(a.end, b.end) <= PAIR_LINE_GAP for a in first for b in second
    )
