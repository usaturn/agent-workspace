"""Issue の停止条件評価における秘密の除外を確かめる。"""

import json
import socket
from datetime import UTC, datetime
from typing import Any

import pytest

from tools.review_triage.issue_stop_eval import Collected, JudgmentPoint, Sentence, prepare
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
    token = "ghp_" + "A1" * 18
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
            sentences=(Sentence(id="body:0", speaker="author", text=text, truncated=False),),
        )

    secret_point = point(1, f"{sentinel} {token}")
    safe_point = point(2, "確認をお願いします。")
    collected = Collected(
        repository="usaturn/agent-workspace",
        collected_at=now,
        points=(secret_point, safe_point),
        excluded=(),
        untrusted_records=0,
    )
    prepared = prepare(collected, collected_version="test", model=DEFAULT_MODEL_ID)

    assert secret_point.point_id not in {item.point_id for item in prepared.points}
    assert any(
        item.point_id == secret_point.point_id and item.reason == "secret_suspected" for item in prepared.excluded
    )
    assert safe_point.point_id in {item.point_id for item in prepared.points}
    for item in prepared.points:
        for request in item.requests:
            payload = json.dumps(request.to_api_payload(), ensure_ascii=False)
            assert sentinel not in payload
            assert token not in payload
