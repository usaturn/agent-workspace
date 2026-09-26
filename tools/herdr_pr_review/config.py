"""個人設定と書式表の場所・読み込み。

起動コマンドの既定値は持たない。個人設定が無ければ雛形の場所を示して停止する。
エラーの表示には設定の値を含めない。
"""

import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from tools.herdr_pr_review.models import HerdrPrReviewError, ReviewConfig, SkillSyntax

CONFIG_ENV_VAR = "HERDR_PR_REVIEW_CONFIG"
XDG_CONFIG_HOME_ENV_VAR = "XDG_CONFIG_HOME"
CONFIG_RELATIVE_PATH = Path("herdr-pr-review/config.toml")
CONFIG_TEMPLATE_PATH = ".devcontainer/herdr-pr-review.toml"
DEFAULT_SKILL_SYNTAX_PATH = Path(__file__).resolve().with_name("skill_syntax.toml")


class ConfigError(HerdrPrReviewError):
    """個人設定または書式表を読めない、または内容が不正。"""

    def __init__(self, path: Path, message: str) -> None:
        super().__init__(f"{path}: {message}")
        self.path = path


class ConfigNotFoundError(ConfigError):
    """個人設定のファイルが無い。"""

    def __init__(self, path: Path) -> None:
        super().__init__(
            path,
            f"個人設定が見つかりません。雛形 {CONFIG_TEMPLATE_PATH} を参考にこの場所へ作成してください"
            f"（場所は環境変数 {CONFIG_ENV_VAR} で変更できます）",
        )


def resolve_config_path(env: Mapping[str, str], *, home: Path) -> Path:
    """個人設定の場所。HERDR_PR_REVIEW_CONFIG、絶対パスの XDG_CONFIG_HOME、home/.config の順に決める。"""
    explicit = env.get(CONFIG_ENV_VAR, "")
    if explicit == "~" or explicit.startswith("~/"):
        return home / explicit[2:]
    if explicit:
        return Path(explicit)
    xdg = env.get(XDG_CONFIG_HOME_ENV_VAR, "")
    if xdg and Path(xdg).is_absolute():
        return Path(xdg) / CONFIG_RELATIVE_PATH
    return home / ".config" / CONFIG_RELATIVE_PATH


def _read_toml(path: Path) -> dict[str, Any]:
    try:
        with path.open("rb") as stream:
            return tomllib.load(stream)
    except UnicodeDecodeError as error:
        raise ConfigError(path, f"UTF-8 のテキストとして読めません（{error.start} バイト目）") from error
    except tomllib.TOMLDecodeError as error:
        raise ConfigError(path, f"TOML として解釈できません: {error}") from error
    except OSError as error:
        raise ConfigError(path, f"読み込めません: {error.strerror or type(error).__name__}") from error


def _describe(error: ValidationError) -> str:
    parts: list[str] = []
    for detail in error.errors(include_url=False, include_context=False, include_input=False):
        location = ".".join(str(part) for part in detail["loc"]) or "(最上位)"
        parts.append(f"{location}: {detail['msg']}")
    return "; ".join(parts)


def load_config(path: Path) -> ReviewConfig:
    """個人設定を読む。ファイルが無ければ ConfigNotFoundError、不正なら ConfigError。"""
    if not path.exists():
        raise ConfigNotFoundError(path)
    data = _read_toml(path)
    try:
        return ReviewConfig.model_validate(data)
    except ValidationError as error:
        raise ConfigError(path, f"個人設定が不正です: {_describe(error)}") from error


def load_skill_syntax(path: Path = DEFAULT_SKILL_SYNTAX_PATH) -> SkillSyntax:
    """書式表を読む。最上位は [skill_syntax] の table だけを許す。"""
    data = _read_toml(path)
    if set(data) != {"skill_syntax"}:
        raise ConfigError(path, "最上位には [skill_syntax] の table だけを書いてください")
    try:
        return SkillSyntax.model_validate({"formats": data["skill_syntax"]})
    except ValidationError as error:
        raise ConfigError(path, f"書式表が不正です: {_describe(error)}") from error
