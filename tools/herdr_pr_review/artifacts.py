"""レビュー成果物の書き込みの検出と、レビュアーへの帰属。

pr-review は成果物を <root>/#<番号>-<ブランチ>/<モデル名>.md に、一時ファイルからの os.replace で保存する。
root は親の PR が reviews/、公開側の PR が public/reviews/（いずれも親リポジトリの toplevel から）。
ここでは送信前の状態と比べた作成・更新を「書き込み」として検出し、書き込みをレビュアーへ1件ずつ帰属させる。
herdr の状態から帰属の候補を決めるのは orchestrator.py の責務である。規則の定義元は #450 の Spec。
"""

import os
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from tools.herdr_pr_review.models import HerdrPrReviewError, PullRequestTarget, Repository, StrictModel

PARENT_REVIEWS_DIR = PurePosixPath("reviews")
PUBLIC_REVIEWS_DIR = PurePosixPath("public/reviews")
ARTIFACT_SUFFIX = ".md"
_ROOTS = {Repository.PARENT: PARENT_REVIEWS_DIR, Repository.PUBLIC: PUBLIC_REVIEWS_DIR}


class ArtifactError(HerdrPrReviewError):
    """レビュー成果物のディレクトリやファイルを読めない。"""

    def __init__(self, path: Path, message: str) -> None:
        super().__init__(f"{path}: {message}")
        self.path = path


class ArtifactState(StrictModel):
    """成果物のファイルの状態。どれかが変われば書き込みとみなす。"""

    inode: int
    size: int
    mtime_ns: int
    ctime_ns: int


class ArtifactWrite(StrictModel):
    """検出した書き込み。observed_at は検出した観測の Clock.monotonic()。"""

    path: Path
    observed_at: float


def review_dir_prefix(target: PullRequestTarget) -> str:
    """成果物のディレクトリ名の接頭辞（#<番号>-）。"""
    return f"#{target.number}-"


def artifact_root(target: PullRequestTarget, repo_root: Path) -> Path:
    """対象の PR の成果物を置く root。親の PR は reviews/、公開側の PR は public/reviews/。"""
    return repo_root / _ROOTS[target.repository]


def _unreadable(path: Path, error: OSError) -> ArtifactError:
    return ArtifactError(path, f"レビュー成果物の場所を読めません: {error.strerror or type(error).__name__}")


def _entries(directory: Path) -> list[os.DirEntry[str]]:
    """directory 直下の項目（名前順）。directory が無ければ空。"""
    try:
        with os.scandir(directory) as entries:
            return sorted(entries, key=lambda entry: entry.name)
    except FileNotFoundError:
        return []
    except OSError as error:
        raise _unreadable(directory, error) from error


def _review_dirs(root: Path, prefix: str) -> list[Path]:
    directories: list[Path] = []
    for entry in _entries(root):
        if not entry.name.startswith(prefix):
            continue
        try:
            if entry.is_dir():
                directories.append(Path(entry.path))
        except OSError as error:
            raise _unreadable(Path(entry.path), error) from error
    return directories


def review_dirs_for_number(target: PullRequestTarget, repo_root: Path) -> tuple[Path, ...]:
    """reviews/ と public/reviews/ の直下で #<番号>- で始まるディレクトリ（review-fix-planning の解決範囲）。"""
    prefix = review_dir_prefix(target)
    roots = (PARENT_REVIEWS_DIR, PUBLIC_REVIEWS_DIR)
    return tuple(directory for root in roots for directory in _review_dirs(repo_root / root, prefix))


def snapshot_artifacts(target: PullRequestTarget, repo_root: Path) -> dict[Path, ArtifactState]:
    """対象の root の #<番号>-*/ 直下にある *.md（. で始まる名前を除く）の状態。"""
    states: dict[Path, ArtifactState] = {}
    for directory in _review_dirs(artifact_root(target, repo_root), review_dir_prefix(target)):
        for entry in _entries(directory):
            if entry.name.startswith(".") or not entry.name.endswith(ARTIFACT_SUFFIX):
                continue
            try:
                if not entry.is_file():
                    continue
                stat = entry.stat()
            except FileNotFoundError:
                continue
            except OSError as error:
                raise _unreadable(Path(entry.path), error) from error
            states[Path(entry.path)] = ArtifactState(
                inode=stat.st_ino, size=stat.st_size, mtime_ns=stat.st_mtime_ns, ctime_ns=stat.st_ctime_ns
            )
    return states


class ArtifactWatcher:
    """作成した時点の状態を基準に、成果物の作成・更新を検出する。削除は無視する。

    成果物の場所を読めなければ ArtifactError を送出し、基準は変えない（前回読めた状態を基準のまま保つ）。
    """

    def __init__(self, target: PullRequestTarget, repo_root: Path) -> None:
        self._target = target
        self._repo_root = repo_root
        self._states = snapshot_artifacts(target, repo_root)

    def rebase(self) -> None:
        """現在の状態を基準にする。"""
        self._states = snapshot_artifacts(self._target, self._repo_root)

    def poll(self, observed_at: float) -> tuple[ArtifactWrite, ...]:
        """前回の観測からの書き込み。同じ観測の書き込みは更新時刻・パスの順。"""
        current = snapshot_artifacts(self._target, self._repo_root)
        changed = sorted(
            (path for path, state in current.items() if self._states.get(path) != state),
            key=lambda path: (current[path].mtime_ns, str(path)),
        )
        self._states = current
        return tuple(ArtifactWrite(path=path, observed_at=observed_at) for path in changed)


@dataclass
class _PendingWrite:
    write: ArtifactWrite
    candidates: set[int]


class EvidenceLedger:
    """書き込みとレビュアー（1始まりの並び順）の帰属。

    書き込みは、記録した時点で帰属の候補になれるレビュアーの集合とともに保留する。
    レビュアーは claim で、自分が候補に入っている最も古い書き込みを1件だけ受け取る。
    1件の書き込みは1人にしか帰属せず、候補がいなくなった書き込みは捨てる。
    """

    def __init__(self) -> None:
        self._pending: list[_PendingWrite] = []

    @property
    def pending(self) -> tuple[ArtifactWrite, ...]:
        return tuple(item.write for item in self._pending)

    def record(self, writes: Sequence[ArtifactWrite], *, candidates: Collection[int]) -> None:
        """書き込みを保留する。候補が空の書き込みは、どのレビュアーにも帰属しないため捨てる。"""
        if not candidates:
            return
        self._pending.extend(_PendingWrite(write=write, candidates=set(candidates)) for write in writes)

    def claim(self, position: int) -> ArtifactWrite | None:
        """position が候補に入っている最も古い書き込みを取り出し、position を以後の候補から外す。"""
        for index, item in enumerate(self._pending):
            if position in item.candidates:
                del self._pending[index]
                self.retire(position)
                return item.write
        return None

    def retire(self, position: int) -> None:
        """position をすべての保留中の書き込みの候補から外し、候補が空になった書き込みを捨てる。"""
        for item in self._pending:
            item.candidates.discard(position)
        self._pending = [item for item in self._pending if item.candidates]


def planning_review_dir(target: PullRequestTarget, repo_root: Path, artifacts: Sequence[Path]) -> PurePosixPath | None:
    """review-fix-planning に渡すディレクトリ。

    #<番号>- のディレクトリが reviews/ と public/reviews/ を合わせて2件以上あり（#<番号> では一意に解決できない）、
    成果物が1つのディレクトリにまとまる場合だけ、そのディレクトリの repo_root からの相対パスを返す。
    """
    directories = {artifact.parent for artifact in artifacts}
    if len(directories) != 1 or len(review_dirs_for_number(target, repo_root)) < 2:
        return None
    (directory,) = directories
    return PurePosixPath(directory.relative_to(repo_root).as_posix())
