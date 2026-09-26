import hashlib
from pathlib import Path

import pytest

from tools.review_triage.inputs import load_reviews
from tools.review_triage.models import DEFAULT_MODEL_ID, PreparedState, Repository, ReviewBatch, state_digest
from tools.review_triage.questions import (
    NotAllowedStateError,
    build_request,
    question_set_for_finding,
    question_set_for_pair,
)
from tools.review_triage.state import prepare_state

SYNTHETIC = Path(__file__).parent / "fixtures" / "input" / "pr-901-synthetic"
REVIEWED_HEAD = "a" * 40
NOTHING_ALLOWED: frozenset[str] = frozenset()
L1 = "alpha-model/active/L-1"
BLOB_KEY = "blob:src/widget.py#L10-L12"
BLOB = "def ratio(total, count):\n    return total / count\n"
DIFF_KEY = "diff:src/widget.py"
DIFF = "@@ -10,2 +10,2 @@\n-    return 0\n+    return total / count\n"


def _batch() -> ReviewBatch:
    return load_reviews(SYNTHETIC, repository=Repository.PARENT, reviewed_head=REVIEWED_HEAD)


def _state(
    batch: ReviewBatch,
    finding_ids: list[str],
    context: dict[str, str] | None = None,
    allowed: frozenset[str] = NOTHING_ALLOWED,
) -> PreparedState:
    return prepare_state(
        batch, finding_ids=finding_ids, committed_context=context or {}, allowed_source_hashes=allowed
    )


def test_finding_state_sections_sources_and_digest() -> None:
    batch = _batch()
    finding = batch.finding(L1)
    state = _state(batch, [L1], {DIFF_KEY: DIFF, BLOB_KEY: BLOB})
    assert (state.purpose, state.finding_ids) == ("finding", (L1,))
    assert state.sections == {
        "finding": finding.body,
        "evidence": f"--- {BLOB_KEY}\n{BLOB}",
        "diff": f"--- {DIFF_KEY}\n{DIFF}",
    }
    assert list(state.sections) == ["finding", "evidence", "diff"]
    assert (state.content_sha256, state.char_count, state.byte_count) == state_digest(state.sections)
    assert [(source.kind, source.path, source.line_start, source.line_end) for source in state.sources] == [
        ("review", "pr-901-synthetic/alpha-model.md", finding.line_start, finding.line_end),
        ("blob", "src/widget.py", 10, 12),
        ("diff", "src/widget.py", None, None),
    ]
    assert state.sources[0].sha256 == hashlib.sha256(finding.body.encode("utf-8")).hexdigest()
    assert state.sources[1].sha256 == hashlib.sha256(BLOB.encode("utf-8")).hexdigest()
    assert state.sources[1].byte_count == len(BLOB.encode("utf-8"))
    assert (state.allowed, state.allowed_by, state.blocked_reasons) == (False, (), ("not_approved",))


def test_context_order_does_not_change_the_state() -> None:
    batch = _batch()
    context = {
        "blob:src/b.py": "b\n",
        "blob:src/a.py#L3": "a3\n",
        "blob:src/a.py#L3-L3": "a3 again\n",
        "blob:src/a.py#L1-L2": "a12\n",
    }
    forward = _state(batch, [L1], context)
    backward = _state(batch, [L1], dict(reversed(list(context.items()))))
    assert forward == backward
    assert forward.sections["evidence"] == (
        "--- blob:src/a.py#L1-L2\na12\n\n"
        "--- blob:src/a.py#L3\na3\n\n"
        "--- blob:src/a.py#L3-L3\na3 again\n\n"
        "--- blob:src/b.py\nb\n"
    )


def test_approval_is_bound_to_the_exact_state_hash() -> None:
    batch = _batch()
    key = batch.finding(L1).finding_key
    context = {BLOB_KEY: BLOB}
    draft = _state(batch, [L1], context)
    assert draft.blocked_reasons == ("not_approved",)
    approved = _state(batch, [L1], context, allowed=frozenset({draft.content_sha256}))
    assert (approved.allowed, approved.allowed_by, approved.blocked_reasons) == (True, (draft.content_sha256,), ())
    assert approved.sections == draft.sections
    changed = _state(batch, [L1], {BLOB_KEY: BLOB + "# edited\n"}, allowed=frozenset({draft.content_sha256}))
    assert (changed.allowed, changed.allowed_by, changed.blocked_reasons) == (False, (), ("not_approved",))
    per_source = frozenset(source.sha256 for source in draft.sources)
    assert not _state(batch, [L1], context, allowed=per_source).allowed
    request = build_request(approved, questions=question_set_for_finding(key), model=DEFAULT_MODEL_ID)
    assert (request.state, request.state_sha256) == (approved.sections, approved.content_sha256)
    with pytest.raises(NotAllowedStateError):
        build_request(draft, questions=question_set_for_finding(key), model=DEFAULT_MODEL_ID)


def test_pair_state_is_independent_of_argument_order() -> None:
    batch = _batch()
    first, second = "alpha-model/active/L-1", "beta-model/active/L-1"
    forward = _state(batch, [first, second])
    backward = _state(batch, [second, first])
    assert forward == backward
    ordered = sorted((batch.finding(first), batch.finding(second)), key=lambda finding: finding.finding_key)
    assert forward.purpose == "pair"
    assert forward.finding_ids == tuple(finding.finding_id for finding in ordered)
    assert forward.sections == {"finding_a": ordered[0].body, "finding_b": ordered[1].body}
    assert [source.kind for source in forward.sources] == ["review", "review"]
    approved = _state(batch, [first, second], allowed=frozenset({forward.content_sha256}))
    assert approved.allowed
    questions = question_set_for_pair(ordered[0].finding_key, ordered[1].finding_key)
    request = build_request(approved, questions=questions, model=DEFAULT_MODEL_ID)
    assert (request.purpose, request.finding_ids) == ("pair", forward.finding_ids)


def test_rejects_caller_errors() -> None:
    batch = _batch()
    with pytest.raises(ValueError):
        _state(batch, [])
    with pytest.raises(ValueError):
        _state(batch, [L1, L1])
    with pytest.raises(ValueError):
        _state(batch, [L1, "alpha-model/active/I-1", "alpha-model/active/I-2"])
    with pytest.raises(KeyError):
        _state(batch, ["nobody/active/L-1"])
    for inactive in ("alpha-model/resolved/I-1", "beta-model/pending/I-3"):
        with pytest.raises(ValueError, match="only active findings"):
            _state(batch, [inactive])
    for key in (
        "evidence",
        "blob:",
        "tree:src/a.py",
        "blob:src/a.py#L0",
        "blob:src/a.py#L01",
        "blob:src/a.py#L5-L3",
        "diff:src/a.py#L1",
        "blob:src/a#b.py",
    ):
        with pytest.raises(ValueError, match="committed_context"):
            _state(batch, [L1], {key: "x"})
    with pytest.raises(ValueError, match="pair"):
        _state(batch, [L1, "beta-model/active/L-1"], {BLOB_KEY: BLOB})
