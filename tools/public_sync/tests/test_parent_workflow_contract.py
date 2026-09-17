import re
from pathlib import Path

import pytest

from tools.public_sync.cli import status_exit_code
from tools.public_sync.model import ExitCode, SyncState

ROOT = Path(__file__).resolve().parents[3]
APPROVED_GITLEAKS_PIN = (
    "8.30.1",
    "551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb",
)
SETUP_NODE_ACTION = "actions/setup-node@820762786026740c76f36085b0efc47a31fe5020"


def _job_body(workflow: str, name: str) -> str:
    match = re.search(
        rf"(?ms)^  {re.escape(name)}:\n(?P<body>.*?)(?=^  [a-z][a-z0-9-]*:\n|\Z)",
        workflow,
    )
    assert match is not None, name
    return match.group("body")


def _named_step(job: str, name: str) -> str:
    match = re.search(
        rf"(?ms)^      - name: {re.escape(name)}\n(?P<body>.*?)(?=^      - |\Z)",
        job,
    )
    assert match is not None, name
    return match.group("body")


def _one(pattern: str, text: str) -> str:
    matches = re.findall(pattern, text, flags=re.MULTILINE)
    assert len(matches) == 1, pattern
    return matches[0]


def test_parent_workflow_assigns_each_test_family_to_one_job() -> None:
    workflow = (ROOT / ".github/workflows/ci.yml").read_text()
    quality = _job_body(workflow, "quality")
    private = _job_body(workflow, "private-contract")
    candidate = _job_body(workflow, "public-candidate")
    assert "profile: [full, minimum, latest]" in quality
    for profile in ("full", "minimum", "latest"):
        assert profile in quality
    assert quality.count("git submodule update --init public") == 1
    assert (
        quality.index("actions/checkout@")
        < quality.index("git submodule update --init public")
        < quality.index('./scripts/ci/verify.sh "${{ matrix.profile }}" ci-shared')
    )
    assert "git submodule update --init devenv" not in workflow
    assert "ruff check tools .agents" in private
    assert "ruff format --check tools .agents" in private
    assert "pyright tools .agents" in private
    assert "pytest tools/devenv_migration/tests tools/public_sync/tests .agents" in private
    assert "tools/public_sync/tests" not in quality
    assert ".agents" not in quality
    assert "python -m tools.public_sync status --ci" in candidate
    assert "python -m tools.public_sync export" in candidate
    assert "./scripts/ci/verify.sh full" in candidate
    assert candidate.count("./scripts/ci/verify.sh full") == 1
    assert (
        candidate.index("python -m tools.public_sync status --ci")
        < candidate.index("python -m tools.public_sync export")
        < candidate.index("./scripts/ci/verify.sh full")
    )
    assert "working-directory: ${{ steps.export.outputs.path }}" in candidate


def test_gitleaks_installer_and_parent_ci_share_approved_pin() -> None:
    installer = (ROOT / ".devcontainer/install_beforehand.bash").read_text()
    workflow = (ROOT / ".github/workflows/ci.yml").read_text()
    installer_pin = (
        _one(r'^readonly GITLEAKS_VERSION="([^"]+)"$', installer),
        _one(r'^readonly GITLEAKS_ARCHIVE_SHA256="([0-9a-f]{64})"$', installer),
    )
    assert installer_pin == APPROVED_GITLEAKS_PIN

    for job_name in ("quality", "private-contract", "public-candidate"):
        install_step = _named_step(_job_body(workflow, job_name), "Install Gitleaks")
        ci_pin = (
            _one(r'^\s+GITLEAKS_VERSION: "([^"]+)"$', install_step),
            _one(r'^\s+GITLEAKS_ARCHIVE_SHA256: "([0-9a-f]{64})"$', install_step),
        )
        assert ci_pin == APPROVED_GITLEAKS_PIN
        assert "v${GITLEAKS_VERSION}/gitleaks_${GITLEAKS_VERSION}_linux_x64.tar.gz" in install_step
        assert '"$GITLEAKS_ARCHIVE_SHA256"' in install_step


def test_parent_full_jobs_pin_node_and_prepare_chromium() -> None:
    workflow = (ROOT / ".github/workflows/ci.yml").read_text()

    quality = _job_body(workflow, "quality")
    node = _named_step(quality, "Set up Node.js")
    chromium = _named_step(quality, "Install Chromium")
    assert "if: matrix.profile == 'full'" in node
    assert f"uses: {SETUP_NODE_ACTION}" in node
    assert 'node-version-file: ".nvmrc"' in node
    assert 'cache-dependency-path: "package-lock.json"' in node
    assert "if: matrix.profile == 'full'" in chromium
    assert "uv sync --locked --all-groups" in chromium
    assert "uv run playwright install --with-deps chromium" in chromium
    assert quality.index("Set up Node.js") < quality.index("Install Chromium") < quality.index("verify.sh")

    candidate = _job_body(workflow, "public-candidate")
    candidate_node = _named_step(candidate, "Set up Node.js")
    candidate_chromium = _named_step(candidate, "Install Chromium")
    assert f"uses: {SETUP_NODE_ACTION}" in candidate_node
    assert 'node-version-file: ".nvmrc"' in candidate_node
    assert "uv run playwright install --with-deps chromium" in candidate_chromium
    assert (
        candidate.index("Set up Node.js") < candidate.index("Install Chromium") < candidate.index("public_sync export")
    )


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        (SyncState.SYNCHRONIZED, ExitCode.OK),
        (SyncState.EXPORT_REQUIRED, ExitCode.OK),
        (SyncState.IMPORT_REQUIRED, ExitCode.ACTION_REQUIRED),
        (SyncState.UNSAFE, ExitCode.UNSAFE),
    ],
)
def test_ci_status_exit_mapping(state: SyncState, expected: ExitCode) -> None:
    assert status_exit_code(state, ci=True) is expected
