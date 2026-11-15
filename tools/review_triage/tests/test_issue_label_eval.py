import copy
import json
from pathlib import Path
from typing import Any

from tools.review_triage.issue_label_eval import build_record

FIXTURES = Path(__file__).parent / "fixtures" / "issue_label_eval"


def load_fixture(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def oldest_diff(node: dict[str, Any]) -> str:
    return min(node["userContentEdits"]["nodes"], key=lambda edit: edit["editedAt"])["diff"]


def with_latest_diff(node: dict[str, Any], diff: str) -> dict[str, Any]:
    result = copy.deepcopy(node)
    latest = max(result["userContentEdits"]["nodes"], key=lambda edit: edit["editedAt"])
    latest["diff"] = diff
    return result


def test_edited_issue_whose_latest_diff_differs_from_body_is_not_trusted() -> None:
    node = load_fixture("edited_issue_node.json")
    trusted = build_record(node)
    assert trusted.original_body == oldest_diff(node)

    record = build_record(with_latest_diff(node, "途中で切れた本文"))
    assert record.original_body is None
    assert record.exclusion == "original_body_unavailable"
