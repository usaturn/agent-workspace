from dataclasses import dataclass
from enum import IntEnum, StrEnum
from pathlib import Path, PurePosixPath


class Ownership(StrEnum):
    SHARED = "shared"
    PARENT = "parent"
    PUBLIC = "public"


class RepositorySide(StrEnum):
    PARENT = "parent"
    PUBLIC = "public"


class SyncState(StrEnum):
    SYNCHRONIZED = "synchronized"
    EXPORT_REQUIRED = "export-required"
    IMPORT_REQUIRED = "import-required"
    UNSAFE = "unsafe"


class ExitCode(IntEnum):
    OK = 0
    ACTION_REQUIRED = 2
    UNSAFE = 3
    ENVIRONMENT = 4


@dataclass(frozen=True)
class Manifest:
    version: int
    public_remote: str
    public_path: PurePosixPath
    shared: tuple[PurePosixPath, ...]
    parent: tuple[PurePosixPath, ...]
    public: tuple[PurePosixPath, ...]

    def classify(self, path: PurePosixPath, side: RepositorySide) -> Ownership | None:
        if any(path == root or root in path.parents for root in self.shared):
            return Ownership.SHARED
        owner = Ownership.PARENT if side is RepositorySide.PARENT else Ownership.PUBLIC
        roots = self.parent if side is RepositorySide.PARENT else self.public
        if any(path == root or root in path.parents for root in roots):
            return owner
        return None


@dataclass(frozen=True)
class PublicRefs:
    gitlink_oid: str
    checkout_oid: str
    remote_main_oid: str
    remote_url: str


@dataclass(frozen=True)
class StateReport:
    state: SyncState
    refs: PublicRefs | None
    parent_digest: str | None
    public_digest: str | None
    reason: str


@dataclass(frozen=True)
class PreparedWorktree:
    path: Path
    branch: str
    staged_paths: tuple[PurePosixPath, ...]
    base_oid: str
    target_oid: str


@dataclass(frozen=True)
class AckResult:
    public_oid: str
    staged_path: PurePosixPath


@dataclass(frozen=True)
class BootstrapResult:
    destination: Path
    staged_paths: tuple[PurePosixPath, ...]
