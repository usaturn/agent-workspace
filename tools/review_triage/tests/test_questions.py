import pytest

from tools.review_triage.models import DEFAULT_MODEL_ID, PreparedState, state_digest
from tools.review_triage.questions import NotAllowedStateError, build_request, question_set_for_finding

FINDING = "0123456789ab"


def _state(sections: dict[str, str], *, approved: bool = True, blocked_reasons: tuple[str, ...] = ()) -> PreparedState:
    """節から PreparedState を作る。blocked_reasons があれば送信不可（allowed=False）にする。"""
    digest, chars, size = state_digest(sections)
    return PreparedState.model_validate(
        {
            "purpose": "finding",
            "finding_ids": ["a/active/L-1"],
            "sections": sections,
            "content_sha256": digest,
            "char_count": chars,
            "byte_count": size,
            "allowed": not blocked_reasons,
            "allowed_by": [digest] if approved else [],
            "blocked_reasons": list(blocked_reasons),
        }
    )


def test_build_request_refuses_a_state_that_is_not_allowed() -> None:
    sections = {"finding": "x", "evidence": "y"}
    questions = question_set_for_finding(FINDING)
    build_request(_state(sections), questions=questions, model=DEFAULT_MODEL_ID)
    # 許可していない state も、許可した（allowed_by がある）が秘密の疑いで止めた state も request にしない
    not_approved = _state(sections, approved=False, blocked_reasons=("not_approved",))
    with pytest.raises(NotAllowedStateError):
        build_request(not_approved, questions=questions, model=DEFAULT_MODEL_ID)
    secret = _state(sections, blocked_reasons=("secret_suspected:evidence:github_token",))
    with pytest.raises(NotAllowedStateError):
        build_request(secret, questions=questions, model=DEFAULT_MODEL_ID)


def test_build_request_requires_referenced_sections() -> None:
    """根拠（evidence）の無い state は、質問が参照する節が欠けるので request にしない。"""
    questions = question_set_for_finding(FINDING)
    build_request(_state({"finding": "x", "evidence": "y"}), questions=questions, model=DEFAULT_MODEL_ID)
    with pytest.raises(ValueError) as raised:
        build_request(_state({"finding": "x"}), questions=questions, model=DEFAULT_MODEL_ID)
    assert type(raised.value) is ValueError
