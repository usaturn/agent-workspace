import re
from pathlib import Path

import pytest

from tools.herdr_pr_review.config import (
    CONFIG_ENV_VAR,
    CONFIG_TEMPLATE_PATH,
    DEFAULT_SKILL_SYNTAX_PATH,
    ConfigError,
    ConfigNotFoundError,
    load_config,
    load_skill_syntax,
    resolve_config_path,
)
from tools.herdr_pr_review.models import AgentEntry, HerdrPrReviewError

CONFIG_FIXTURES = Path(__file__).parent / "fixtures" / "config"
PACKAGE_DIR = Path(__file__).resolve().parents[1]
HOME = Path("/home/tester")
LAUNCHER_NAMES = re.compile(r"(?<![A-Za-z0-9_-])(?:ccd|dev|piccd|cur)(?![A-Za-z0-9_-])")


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({CONFIG_ENV_VAR: "/etc/review.toml", "XDG_CONFIG_HOME": "/xdg"}, Path("/etc/review.toml")),
        ({CONFIG_ENV_VAR: "~/review.toml"}, HOME / "review.toml"),
        ({CONFIG_ENV_VAR: "~"}, HOME),
        ({CONFIG_ENV_VAR: "~other/review.toml"}, Path("~other/review.toml")),
        ({CONFIG_ENV_VAR: "relative/review.toml"}, Path("relative/review.toml")),
        ({CONFIG_ENV_VAR: "", "XDG_CONFIG_HOME": "/xdg"}, Path("/xdg/herdr-pr-review/config.toml")),
        ({"XDG_CONFIG_HOME": "relative-xdg"}, HOME / ".config/herdr-pr-review/config.toml"),
        ({"XDG_CONFIG_HOME": ""}, HOME / ".config/herdr-pr-review/config.toml"),
        ({}, HOME / ".config/herdr-pr-review/config.toml"),
    ],
)
def test_resolve_config_path(env: dict[str, str], expected: Path) -> None:
    assert resolve_config_path(env, home=HOME) == expected


def test_load_minimal_config() -> None:
    config = load_config(CONFIG_FIXTURES / "minimal.toml")
    assert [entry.command for entry in config.reviewers] == ["ccd", "dev", "piccd", "cur"]
    assert config.planner == AgentEntry(command="ccd")
    assert (config.detect_timeout_seconds, config.review_timeout_seconds) == (120, 3600)


def test_load_config_without_loop_settings_uses_loop_defaults() -> None:
    config = load_config(CONFIG_FIXTURES / "minimal.toml")
    assert config.loop.max_iterations == 3
    assert config.loop.hold_action == "skip"
    assert config.loop.model_fields_set == set()


def test_load_config_with_overrides_and_timeouts() -> None:
    config = load_config(CONFIG_FIXTURES / "override.toml")
    assert config.reviewers[1] == AgentEntry(command="dev")
    assert config.reviewers[2].instruction == "/custom-{skill} {args}"
    assert config.planner.instruction == "/{skill} {args}"
    assert (config.detect_timeout_seconds, config.review_timeout_seconds) == (30, 5400)


def test_load_config_array_of_tables() -> None:
    config = load_config(CONFIG_FIXTURES / "array_of_tables.toml")
    assert [(entry.command, entry.instruction) for entry in config.reviewers] == [
        ("piccd", None),
        ("cur", "/{skill} {args}"),
    ]


def test_missing_config_names_template_and_env(tmp_path: Path) -> None:
    missing = tmp_path / "absent.toml"
    with pytest.raises(ConfigNotFoundError) as caught:
        load_config(missing)
    message = str(caught.value)
    assert str(missing) in message
    assert CONFIG_TEMPLATE_PATH in message
    assert CONFIG_ENV_VAR in message
    assert caught.value.path == missing
    assert isinstance(caught.value, HerdrPrReviewError)


@pytest.mark.parametrize(
    ("name", "fragment"),
    [("broken.toml", "TOML"), ("empty_reviewers.toml", "reviewers"), ("unknown_key.toml", "reviewer")],
)
def test_invalid_config_raises_config_error(name: str, fragment: str) -> None:
    with pytest.raises(ConfigError) as caught:
        load_config(CONFIG_FIXTURES / name)
    assert not isinstance(caught.value, ConfigNotFoundError)
    assert fragment in str(caught.value)
    assert caught.value.path == CONFIG_FIXTURES / name


def test_config_error_does_not_echo_input_values() -> None:
    with pytest.raises(ConfigError) as caught:
        load_config(CONFIG_FIXTURES / "control_character.toml")
    assert "reviewers.0" in str(caught.value)
    assert "do-not-echo-marker" not in str(caught.value)


def test_config_error_does_not_echo_unknown_placeholder_names(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text(
        'reviewers = [{ command = "launch-a", instruction = "/{skill} {args} {TOKEN=do-not-echo-marker}" }]\n'
        'planner = "launch-a"\n',
        encoding="utf-8",
    )
    with pytest.raises(ConfigError) as caught:
        load_config(path)
    assert "reviewers.0.instruction" in str(caught.value)
    assert "do-not-echo-marker" not in str(caught.value)


def test_same_reviewer_commands_are_config_error_without_the_commands(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text(
        'reviewers = ["TOKEN=do-not-echo-marker launch-a", " TOKEN=do-not-echo-marker  launch-a", "launch-b"]\n'
        'planner = "launch-a"\n',
        encoding="utf-8",
    )
    with pytest.raises(ConfigError) as caught:
        load_config(path)
    message = str(caught.value)
    assert message.startswith(f"{path}: ")
    assert "reviewers: " in message
    assert "（1・2 番目）" in message
    assert "do-not-echo-marker" not in message
    assert caught.value.path == path


@pytest.mark.parametrize("encoding", ["shift_jis", "utf-16"])
def test_non_utf8_config_is_config_error(tmp_path: Path, encoding: str) -> None:
    path = tmp_path / "config.toml"
    path.write_bytes('reviewers = ["起動"]\nplanner = "a"\n'.encode(encoding))
    with pytest.raises(ConfigError) as caught:
        load_config(path)
    assert not isinstance(caught.value, ConfigNotFoundError)
    assert "UTF-8" in str(caught.value)


def test_directory_path_is_config_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError) as caught:
        load_config(tmp_path)
    assert not isinstance(caught.value, ConfigNotFoundError)


def test_default_skill_syntax_matches_probe_kinds() -> None:
    assert DEFAULT_SKILL_SYNTAX_PATH == PACKAGE_DIR / "skill_syntax.toml"
    assert load_skill_syntax().formats == {
        "claude": "/{skill} {args}",
        "devin": "/devin:{skill} {args}",
        "pi": "/skill:{skill} {args}",
        "cursor": "/{skill} {args}",
    }


@pytest.mark.parametrize(
    "content",
    [
        '[skill_syntax]\nclaude = "/{skill}"\n',
        '[skill_syntax]\nclaude = "/{skill} {args}"\n\n[extra]\nx = 1\n',
        'skill_syntax = "/{skill} {args}"\n',
        "[skill_syntax]\n",
        'claude = "/{skill} {args}"\n',
        '[skill_syntax\nclaude = "/{skill} {args}"\n',
    ],
)
def test_invalid_skill_syntax_file(tmp_path: Path, content: str) -> None:
    path = tmp_path / "skill_syntax.toml"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ConfigError):
        load_skill_syntax(path)


def test_missing_skill_syntax_file_is_config_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        load_skill_syntax(tmp_path / "absent.toml")


def test_package_code_does_not_name_launch_commands() -> None:
    targets = [*sorted(PACKAGE_DIR.glob("*.py")), PACKAGE_DIR / "skill_syntax.toml"]
    assert PACKAGE_DIR / "config.py" in targets
    offenders = [
        f"{path.name}:{number}"
        for path in targets
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1)
        if LAUNCHER_NAMES.search(line)
    ]
    assert offenders == []
