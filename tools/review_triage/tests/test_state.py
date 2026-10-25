from collections.abc import Mapping
from pathlib import Path

import pytest

from tools.review_triage.inputs import load_reviews
from tools.review_triage.models import DEFAULT_MODEL_ID, PreparedState, ReviewBatch
from tools.review_triage.questions import build_request, question_set_for_finding
from tools.review_triage.state import prepare_state

SYNTHETIC = Path(__file__).parent / "fixtures" / "input" / "pr-901-synthetic"
REVIEWED_HEAD = "a" * 40
NOTHING_ALLOWED: frozenset[str] = frozenset()
L1 = "alpha-model/active/L-1"
BLOB_KEY = "blob:src/widget.py#L10-L12"
BLOB = "def ratio(total, count):\n    return total / count\n"
DIFF_KEY = "diff:src/widget.py"
TEMP_REVIEW_HEADER = "- 対象: PR #903 / head `aaaaaaaaaaaa` / 2026-09-22\n\n## Low\n\n"
PAIR_DIR = "pr-905-pair"
PAIR_ALPHA = "alpha/active/L-1"
PAIR_BETA = "beta/active/L-1"


def _batch(directory: Path = SYNTHETIC) -> ReviewBatch:
    return load_reviews(directory, repository="usaturn/maatlog-poc", reviewed_head=REVIEWED_HEAD)


def _low_finding(code: str, title: str, content: str) -> str:
    """箇条がそろった合成の指摘 1 件（`## Low` 節に置く）。content は `- 内容:` の値。"""
    return (
        f"### {code}: {title}\n\n- 位置: `a.py:1`\n- 検出時 HEAD: `aaaaaaaaaaaa`\n"
        f"- 内容: {content}\n- 根拠: 合成データ。\n- 推奨対応: 伏せる。\n"
    )


def _temp_batch(tmp_path: Path, dir_name: str, reviews: Mapping[str, str]) -> ReviewBatch:
    """tmp_path/<dir_name> に `<model>.md` を書いて読み込む。値は `## Low` 節の本文（_low_finding の連結）。"""
    directory = tmp_path / dir_name
    directory.mkdir()
    for model, low_section in reviews.items():
        (directory / f"{model}.md").write_text(TEMP_REVIEW_HEADER + low_section, encoding="utf-8")
    return _batch(directory)


def _pair_batch(tmp_path: Path, *, alpha: str, beta: str) -> ReviewBatch:
    """PAIR_DIR に、alpha と beta の 2 モデルが同じ code の L-1 を書いたレビューを作る。引数は `- 内容:` の値。"""
    title = "一時ファイルが残る"
    return _temp_batch(
        tmp_path, PAIR_DIR, {"alpha": _low_finding("L-1", title, alpha), "beta": _low_finding("L-1", title, beta)}
    )


def _state(
    batch: ReviewBatch,
    finding_ids: list[str],
    context: dict[str, str] | None = None,
    allowed: frozenset[str] = NOTHING_ALLOWED,
) -> PreparedState:
    return prepare_state(
        batch, finding_ids=finding_ids, committed_context=context or {}, allowed_source_hashes=allowed
    )


def _approved(batch: ReviewBatch, finding_ids: list[str], context: dict[str, str]) -> PreparedState:
    """その state 自身の content_sha256 を許可して作り直す（許可だけでは送れない理由を確かめる）。"""
    draft = _state(batch, finding_ids, context)
    return _state(batch, finding_ids, context, allowed=frozenset({draft.content_sha256}))


def test_approval_is_bound_to_the_exact_state_hash() -> None:
    batch = _batch()
    context = {BLOB_KEY: BLOB}
    draft = _state(batch, [L1], context)
    assert (draft.allowed, draft.blocked_reasons) == (False, ("not_approved",))
    approved = _state(batch, [L1], context, allowed=frozenset({draft.content_sha256}))
    assert approved.allowed
    # 許可した後に 1 文字でも変わった state も、出典ごとの hash で許可した state も許可されない
    changed = _state(batch, [L1], {BLOB_KEY: BLOB + "# edited\n"}, allowed=frozenset({draft.content_sha256}))
    assert (changed.allowed, changed.blocked_reasons) == (False, ("not_approved",))
    per_source = frozenset(source.sha256 for source in draft.sources)
    by_source = _state(batch, [L1], context, allowed=per_source)
    assert (by_source.allowed, by_source.blocked_reasons) == (False, ("not_approved",))
    # 送る request は、許可した state の本文と hash をそのまま持つ
    questions = question_set_for_finding(batch.finding(L1).finding_key)
    request = build_request(approved, questions=questions, model=DEFAULT_MODEL_ID)
    assert (request.state, request.state_sha256) == (approved.sections, approved.content_sha256)


def test_secret_in_a_pair_body_blocks_the_pair(tmp_path: Path) -> None:
    token = "ghp" + "_" + "w" * 36
    batch = _pair_batch(tmp_path, alpha="alpha の本文。", beta=f"ログに `{token}` が出る。")
    approved = _approved(batch, [PAIR_ALPHA, PAIR_BETA], {})
    [section] = [key for key, text in approved.sections.items() if token in text]
    assert (approved.allowed, approved.blocked_reasons) == (False, (f"secret_suspected:{section}:github_token",))


def _secret_cases() -> dict[str, tuple[str, str]]:
    """検出器の表記ごとの偽の値（ラベル → (検出器, 値)）。token 形式のリテラルを置かないため、実行時に連結で作る。

    正規表現の選択肢を外す・省略可能な部分を外すか必須にする・量指定の下限を上げる・大文字小文字のフラグを外す・
    後読みの文字の範囲を日本語の文字まで広げる書き換えのそれぞれで、どれかの値を検出しなくなる組にしてある。
    文字クラスの要素（gho・xoxa など）は代表 1 つだけを置くので、要素を 1 つ外す書き換えは検出しない。
    """
    cases = {
        "private_key_pkcs8": ("private_key", "-----BEGIN " + "PRIVATE KEY-----"),
        "private_key_pgp_block": ("private_key", "-----BEGIN " + "PGP PRIVATE KEY BLOCK-----"),
        "aws_asia": ("aws_access_key_id", "ASIA" + "QRSTUVWXYZ234567"),
        "github_token": ("github_token", "token " + "ghp" + "_" + "a" * 36),
        "bearer_token": ("bearer_token", "Authorization: " + "Bearer " + "g" * 20),
        "bearer_compact_dict_lowercase": ("bearer_token", "{'authorization':'" + "bearer " + "g" * 16 + "'}"),
        "assigned_secret": ("assigned_secret", "api_key = " + '"' + "h" * 16 + '"'),
        "assigned_apikey": ("assigned_secret", "apikey: " + "'" + "e" * 12 + "'"),
        "assigned_quoted_name": ("assigned_secret", '"client_secret": ' + '"' + "v" * 12 + '"'),
        "assigned_secret_key_upper": ("assigned_secret", "SECRET_KEY = " + '"' + "h" * 12 + '"'),
        "assigned_aws_secret_access_key": ("assigned_secret", "aws_secret_access_key = " + "'" + "h" * 12 + "'"),
        "assigned_secret_access_key_camel": ("assigned_secret", "secretAccessKey: " + '"' + "h" * 12 + '"'),
        "assigned_token_colon_single_quotes": ("assigned_secret", "token: " + "'" + "t" * 12 + "'"),
        "assigned_password_equals": ("assigned_secret", "password=" + "'" + "u" * 12 + "'"),
        "assigned_passwd": ("assigned_secret", "passwd=" + '"' + "e" * 12 + '"'),
    }
    # 最小長ちょうどの値を日本語の直後に置く。後読みを \w にすると、日本語の文字が直前にある値を検出しなくなる
    minimal = {
        "aws": ("aws_access_key_id", "AKIA" + "ABCDEFGHIJKLMNOP"),
        "github_pat": ("github_token", "github" + "_pat_" + "k" * 22),
        "slack": ("slack_token", "xox" + "b-" + "k" * 10),
        "sk": ("sk_api_key", "sk-" + "k" * 20),
        "google": ("google_api_key", "AI" + "za" + "k" * 35),
        "jwt": ("jwt", "eyJ" + "k" * 10 + "." + "eyJ" + "k" * 10 + "." + "k" * 10),
    }
    for label, (detector, token) in minimal.items():
        cases[f"{label}_next_to_japanese"] = (detector, "値は" + token + "です")
    return cases


@pytest.mark.parametrize("label", sorted(_secret_cases()))
def test_detected_secret_blocks_an_approved_state(label: str) -> None:
    detector, secret = _secret_cases()[label]
    approved = _approved(_batch(), [L1], {BLOB_KEY: BLOB + secret + "\n"})
    assert (approved.allowed, approved.blocked_reasons) == (False, (f"secret_suspected:evidence:{detector}",))


def test_secret_in_each_finding_section_blocks_the_state(tmp_path: Path) -> None:
    token = "ghp" + "_" + "y" * 36
    clean = _temp_batch(tmp_path, "pr-904-clean", {"m": _low_finding("L-1", "秘密は無い", "本文に秘密は無い。")})
    leaky = _temp_batch(tmp_path, "pr-906-leaky", {"m": _low_finding("L-1", "秘密が残る", f"`{token}` が残る。")})
    cases = {
        "finding": (leaky, {BLOB_KEY: BLOB}, "github_token"),
        "evidence": (clean, {BLOB_KEY: BLOB + "AKIA" + "ABCDEFGHIJKLMNOP" + "\n"}, "aws_access_key_id"),
        "diff": (clean, {BLOB_KEY: BLOB, DIFF_KEY: "-----BEGIN " + "EC PRIVATE KEY-----\n"}, "private_key"),
    }
    for section, (batch, context, detector) in cases.items():
        approved = _approved(batch, ["m/active/L-1"], context)
        expected = (False, (f"secret_suspected:{section}:{detector}",))
        assert (approved.allowed, approved.blocked_reasons) == expected, section
