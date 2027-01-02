import importlib.util
import json
import subprocess
import sys
from pathlib import Path

TESTS = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("repo_create_trpg_rag_base", TESTS / "test_create_repo.py")
assert SPEC is not None and SPEC.loader is not None
base = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = base
SPEC.loader.exec_module(base)
isolated_git = base.isolated_git

BOOK = {
    "id": "ALPHA",
    "title": "架空の基本ルール",
    "edition": None,
    "printing": None,
    "images": 120,
    "missing_pages": ["1-8", "57"],
    "missing_pages_basis": "file_names",
}


def _create(tmp_path: Path, visibility: str) -> tuple[int, dict[str, object], list[tuple[str, ...]], Path]:
    work = base.work_dir(tmp_path)
    (work / "trpg-rag.json").write_text(
        json.dumps({"version": 1, "system": "架空の遊戯", "books": [BOOK]}, ensure_ascii=False), encoding="utf-8"
    )
    gh = base.FakeGh()
    code, out = base.create_repo.execute(
        ["--name", "demo-rag", "--visibility", visibility, "--kind", "trpg-rag", "--work-dir", str(work)],
        gh=gh,
        push_url=str(base.bare_remote(tmp_path)),
        workspace_root=base.workspace(tmp_path),
    )
    return code, out, gh.calls, work / "repo"


def _verify(repo: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["./scripts/verify.sh"], cwd=repo, capture_output=True, text=True)


def test_public_repository_is_never_created(tmp_path: Path, isolated_git: None) -> None:
    code, out, calls, _ = _create(tmp_path, "public")
    assert [call for call in calls if "POST" in call] == []
    assert code == 1 and out["stage"] == "generate"


def test_force_added_page_image_fails_verification(tmp_path: Path, isolated_git: None) -> None:
    code, out, _, repo = _create(tmp_path, "private")
    assert code == 0, out
    before = _verify(repo)
    assert before.returncode == 0, before.stderr
    image = repo / "books/ALPHA/表紙.PNG"
    image.parent.mkdir(parents=True)
    image.write_bytes(b"\x89PNG\r\n\x1a\n")
    subprocess.run(["git", "add", "-f", str(image)], cwd=repo, check=True)
    after = _verify(repo)
    assert after.returncode != 0
    assert "books/ALPHA/表紙.PNG" in after.stderr
