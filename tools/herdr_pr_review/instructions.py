"""PR の指定・命名・スキルの args・送信する指示の組み立て（純粋関数）。"""

import re
from pathlib import PurePosixPath

from tools.herdr_pr_review.herdr import AGENT_NAME_PATTERN
from tools.herdr_pr_review.models import (
    UNKNOWN_KIND,
    AgentEntry,
    HerdrPrReviewError,
    PullRequestTarget,
    Repository,
    SkillSyntax,
    contains_control_character,
)

PR_REVIEW_SKILL = "pr-review"
REVIEW_FIX_PLANNING_SKILL = "review-fix-planning"
PUBLIC_PULL_URL_PREFIX = "https://github.com/usaturn/maatlog/pull/"
_SKILL_PATTERN = re.compile(r"^[a-z][a-z0-9-]*$")
_NUMBER = r"(?P<number>[1-9][0-9]*)"
_BARE_PATTERN = re.compile(rf"#?{_NUMBER}")
_SHORT_PATTERN = re.compile(rf"(?P<owner>[A-Za-z0-9_.-]+)/(?P<repo>[A-Za-z0-9_.-]+)#{_NUMBER}")
_URL_PATTERN = re.compile(rf"https://github\.com/(?P<owner>[^/?#\s]+)/(?P<repo>[^/?#\s]+)/pull/{_NUMBER}(?:[/?#].*)?")
_REPOSITORIES = {repository.value: repository for repository in Repository}
_PREFIXES = {Repository.PARENT: "pr", Repository.PUBLIC: "pub"}
_UNPARSEABLE = "PR の指定を解釈できません（番号、#番号、owner/repo#番号、PR の URL で指定してください）"
_UNSUPPORTED = "対象外のリポジトリです（受け付けるのは usaturn/maatlog-poc と usaturn/maatlog だけです）"


class TargetError(HerdrPrReviewError):
    """PR の指定を解釈できない、または対象外のリポジトリ。"""

    def __init__(self, spec: str, message: str) -> None:
        super().__init__(f"{message}: {spec!r}")
        self.spec = spec


class NamingError(HerdrPrReviewError):
    """生成した名前が herdr のエージェント名の規則に合わない。"""

    def __init__(self, name: str) -> None:
        super().__init__(f"herdr のエージェント名の規則 {AGENT_NAME_PATTERN.pattern} に合いません: {name!r}")
        self.name = name


class InstructionError(HerdrPrReviewError):
    """送信する指示を組み立てられない。起動コマンド・判定された種別・スキル名を示す。"""

    def __init__(self, message: str, *, command: str, kind: str, skill: str) -> None:
        super().__init__(f"{message}（起動コマンド: {command!r}、判定された種別: {kind!r}、スキル: {skill!r}）")
        self.command = command
        self.kind = kind
        self.skill = skill


def parse_target(spec: str) -> PullRequestTarget:
    """番号・#番号は親、owner/repo#番号と PR の URL は記載どおりのリポジトリと解釈する。"""
    text = spec.strip()
    if bare := _BARE_PATTERN.fullmatch(text):
        return PullRequestTarget(repository=Repository.PARENT, number=int(bare["number"]))
    match = _SHORT_PATTERN.fullmatch(text) or _URL_PATTERN.fullmatch(text)
    if match is None:
        raise TargetError(spec, _UNPARSEABLE)
    repository = _REPOSITORIES.get(f"{match['owner']}/{match['repo']}".lower())
    if repository is None:
        raise TargetError(spec, _UNSUPPORTED)
    return PullRequestTarget(repository=repository, number=int(match["number"]))


def tab_label(target: PullRequestTarget) -> str:
    return f"{_PREFIXES[target.repository]}#{target.number}"


def agent_name_prefix(target: PullRequestTarget) -> str:
    return f"{_PREFIXES[target.repository]}{target.number}-"


def _checked_name(name: str) -> str:
    if not AGENT_NAME_PATTERN.fullmatch(name):
        raise NamingError(name)
    return name


def reviewer_agent_name(target: PullRequestTarget, position: int, kind: str) -> str:
    if position < 1:
        raise ValueError(f"position must be 1 or greater: {position}")
    return _checked_name(f"{agent_name_prefix(target)}r{position}-{kind}")


def planner_agent_name(target: PullRequestTarget, kind: str) -> str:
    return _checked_name(f"{agent_name_prefix(target)}plan-{kind}")


def pr_review_args(target: PullRequestTarget) -> str:
    if target.repository is Repository.PUBLIC:
        return f"{PUBLIC_PULL_URL_PREFIX}{target.number}"
    return f"#{target.number}"


def pull_request_url(target: PullRequestTarget) -> str:
    return f"https://github.com/{target.repository.value}/pull/{target.number}"


def review_fix_planning_args(target: PullRequestTarget, *, review_dir: PurePosixPath | None = None) -> str:
    """通常は PR の URL（番号だけだと親の origin の PR になる。Issue #483）。

    対象のリポジトリに同じ番号のディレクトリが2件以上ある場合は、検出したディレクトリの相対パスを渡す。
    """
    if review_dir is None:
        return pull_request_url(target)
    text = str(review_dir)
    unsafe = any(char.isspace() for char in text) or contains_control_character(text)
    if review_dir.is_absolute() or ".." in review_dir.parts or text == "." or unsafe:
        raise ValueError(f"review_dir must be a relative path without '..' or whitespace: {text!r}")
    return text


def build_instruction(entry: AgentEntry, *, kind: str, skill: str, args: str, syntax: SkillSyntax) -> str:
    """上書き欄があればそれを、無ければ書式表の種別の書式を使い、{skill} と {args} を置換する。"""

    def fail(message: str) -> InstructionError:
        return InstructionError(message, command=entry.command, kind=kind, skill=skill)

    if not kind or kind == UNKNOWN_KIND:
        raise fail("herdr がエージェントの種別を判定できませんでした")
    if not _SKILL_PATTERN.fullmatch(skill):
        raise fail("スキル名が不正です")
    if not args.strip() or contains_control_character(args):
        raise fail("args が空か、制御文字を含みます")
    template = entry.instruction if entry.instruction is not None else syntax.formats.get(kind)
    if template is None:
        raise fail("書式表に無い種別です（skill_syntax.toml に追加するか、個人設定の instruction で指定してください）")
    return template.replace("{skill}", skill).replace("{args}", args)
