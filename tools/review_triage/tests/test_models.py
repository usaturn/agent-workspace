import json

import pytest
from pydantic import ValidationError

from tools.review_triage import models
from tools.review_triage.models import (
    CHOICE_MAX_OPTIONS,
    ChoiceQuestion,
    NoulQuestion,
    ScoreQuestion,
    SystemOneRequest,
)


def test_package_imports() -> None:
    assert models.API_ENDPOINT == "https://api.typesafe.ai/v1/systemone"


SHA64 = "0" * 64


def _finding_request() -> SystemOneRequest:
    return SystemOneRequest(
        model="jev-latest",
        state={"finding": "指摘本文", "evidence": "抜粋"},
        questions={
            "applies_0123456789ab": NoulQuestion(instructions="Is the claim in `finding` true?"),
            "proposal_0123456789ab": ChoiceQuestion(
                instructions="Which handling does `finding` deserve?",
                criteria={"fix_now": "fix", "reject": "reject"},
            ),
        },
        state_sha256=SHA64,
        question_set_version="1",
        purpose="finding",
        finding_ids=("claude-opus-5/active/L-1",),
    )


def test_choice_question_rejects_one_or_too_many_options() -> None:
    with pytest.raises(ValidationError):
        ChoiceQuestion(instructions="x", criteria={"only": None})
    too_many: dict[str, str | None] = {f"o{i}": None for i in range(CHOICE_MAX_OPTIONS + 1)}
    with pytest.raises(ValidationError):
        ChoiceQuestion(instructions="x", criteria=too_many)
    assert len(ChoiceQuestion(instructions="x", criteria={"a": None, "b": "B"}).criteria) == 2


def test_score_question_rejects_one_or_eleven_levels() -> None:
    with pytest.raises(ValidationError):
        ScoreQuestion(instructions="x", criteria=("one",))
    with pytest.raises(ValidationError):
        ScoreQuestion(instructions="x", criteria=tuple(f"l{i}" for i in range(11)))
    assert len(ScoreQuestion(instructions="x", criteria=("a", "b")).criteria) == 2


def test_request_rejects_bad_question_id_empty_state_and_version_2() -> None:
    good = _finding_request()
    bad_id = {"Bad-Id": {"type": "noul", "instructions": "q"}}
    with pytest.raises(ValidationError):
        SystemOneRequest.model_validate({**good.model_dump(), "questions": bad_id})
    with pytest.raises(ValidationError):
        SystemOneRequest.model_validate({**good.model_dump(), "state": {}})
    with pytest.raises(ValidationError):
        SystemOneRequest.model_validate({**good.model_dump(), "state": {"Bad Key": "v"}})
    with pytest.raises(ValidationError):
        SystemOneRequest.model_validate({**good.model_dump(), "version": 2})
    with pytest.raises(ValidationError):
        SystemOneRequest.model_validate({**good.model_dump(), "purpose": "pair"})


def test_request_payload_shape_and_bytes() -> None:
    request = _finding_request()
    payload = request.to_api_payload()
    assert set(payload) == {"state", "model", "questions"}
    assert payload["model"] == "jev-latest"
    assert payload["state"] == {"finding": "指摘本文", "evidence": "抜粋"}
    questions = payload["questions"]
    assert questions["applies_0123456789ab"] == {"type": "noul", "instructions": "Is the claim in `finding` true?"}
    assert questions["proposal_0123456789ab"] == {
        "type": "choice",
        "instructions": "Which handling does `finding` deserve?",
        "criteria": {"fix_now": "fix", "reject": "reject"},
    }
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    assert request.payload_bytes() == len(encoded)


def test_models_are_frozen() -> None:
    request = _finding_request()
    with pytest.raises(ValidationError):
        request.model = "other"  # type: ignore[misc]
