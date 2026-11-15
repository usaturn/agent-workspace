"""Issue の停止条件評価における秘密の除外を確かめる。"""

import json
import socket
from datetime import UTC, datetime
from typing import Any

import pytest

from tools.review_triage.issue_stop_eval import Collected, JudgmentPoint, Sentence, prepare, split_sentences
from tools.review_triage.models import DEFAULT_MODEL_ID


@pytest.fixture(autouse=True)
def no_external_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """名前解決を loopback だけに限る。"""
    real_getaddrinfo = socket.getaddrinfo

    def guarded(host: Any, *args: Any, **kwargs: Any) -> Any:
        if host not in ("127.0.0.1", "localhost"):
            raise AssertionError(f"external name resolution attempted: {host!r}")
        return real_getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", guarded)


def test_secret_point_is_excluded_from_payloads() -> None:
    tokens = (
        "ghp_" + "A1" * 18,
        "eyJ" + "a" * 12 + ".eyJ" + "b" * 12 + "." + "c" * 15,
        "Authorization: Bearer " + "d" * 16 + "." + "e" * 16,
        "sk_live_" + "f" * 24,
        "glpat-" + "g" * 24,
        "npm_" + "h" * 36,
        "password=" + "i" * 20,
        "token: " + "j" * 20,
        "aB3/" * 10,
        "aws_secret_access_key=" + "abcdef0123" * 4,
        "z" * 990 + " token=" + "k" * 24,
    )
    sentinel = "SECRET-SENTINEL-9c1"
    now = datetime.now(UTC)

    def point(number: int, text: str) -> JudgmentPoint:
        return JudgmentPoint(
            point_id=f"{number}-100",
            issue_number=number,
            judged_at=now,
            record_url="https://example.org/record",
            baseline="proceeded",
            baseline_match=None,
            candidate_reasons=(),
            sentences=tuple(
                Sentence(id=f"body:{index}", speaker="author", text=sentence, truncated=truncated)
                for index, (sentence, truncated) in enumerate(split_sentences(text))
            ),
        )

    secret_points = tuple(point(index, f"{sentinel} {token}") for index, token in enumerate(tokens, 1))
    comment_secret = "ghp_" + "Z9" * 18
    safe_points = (
        point(len(tokens) + 1, "コミット " + "abcdef0123" * 4 + " を確認。"),
        point(len(tokens) + 2, f"<!-- {comment_secret} --> 確認をお願いします。"),
        point(len(tokens) + 3, "認証のtoken: 取得後のリクエスト内容について確認をお願いします。"),
        point(len(tokens) + 4, "確認をお願いします。").model_copy(
            update={
                "sentences": (
                    Sentence(id="body:0", speaker="author", text="m" * 20, truncated=False),
                    Sentence(id="body:1", speaker="author", text="n" * 20, truncated=False),
                )
            }
        ),
    )
    collected = Collected(
        repository="usaturn/agent-workspace",
        collected_at=now,
        points=(*secret_points, *safe_points),
        excluded=(),
        untrusted_records=0,
    )
    prepared = prepare(collected, collected_version="test", model=DEFAULT_MODEL_ID)

    prepared_ids = {item.point_id for item in prepared.points}
    for secret_point in secret_points:
        assert secret_point.point_id not in prepared_ids
        assert any(
            item.point_id == secret_point.point_id and item.reason == "secret_suspected" for item in prepared.excluded
        )
    assert all(point.point_id in prepared_ids for point in safe_points)
    for item in prepared.points:
        for request in item.requests:
            payload = json.dumps(request.to_api_payload(), ensure_ascii=False)
            assert sentinel not in payload
            assert comment_secret not in payload
            assert all(token not in payload for token in tokens)
