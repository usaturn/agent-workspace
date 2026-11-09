"""Issue #870: issue_format.py の書き込みが、HTML コメントを途中で閉じる本文を投稿の前に止める仕様。"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "issue_format.py"
SPEC = importlib.util.spec_from_file_location("issue_format", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
fmt = importlib.util.module_from_spec(SPEC)
sys.modules["issue_format"] = fmt
SPEC.loader.exec_module(fmt)


def test_write_metadata_round_trips_text_that_would_close_the_comment() -> None:
    tricky = "1 行目\n`<!-- 例 -->` と --> と --!> を含む\n```python\nprint('<b>日本語</b>')\n```\n最後"
    metadata = fmt.IssueMetadata.model_validate_json(
        json.dumps(
            {
                "filed_on": "2026-11-09",
                "bases": [{"repository": "example-owner/example-repo", "branch": "main", "sha": "0" * 40}],
                "estimate": {"hours_low": 1, "hours_high": 2, "confidence": "low", "uncertainties": [tricky]},
                "baselines": [],
                "targets": [],
                "discovery": {"links": [], "note": tricky},
            }
        )
    )
    written = fmt.write_metadata("## 概要\n\n本文。\n", metadata)

    extracted = fmt.extract_block(written, "metadata")
    assert extracted.status == "ok"
    assert extracted.value == metadata
    assert extracted.line is not None and extracted.end_line is not None
    lines = written.split("\n")
    start = sum(len(line) + 1 for line in lines[: extracted.line - 1])
    first_close = written.index("-->", start)
    # ブロックの 1 行目から最初に出る --> が、ブロックの最後の行（-->）であること
    assert written.count("\n", 0, first_close) + 1 == extracted.end_line
    assert written[first_close:].strip() == "-->"


def test_check_issue_does_not_pass_a_block_closed_inside_its_json() -> None:
    rules = fmt.load_rules("usaturn/agent-workspace")
    sections = "\n\n".join(f"## {rule.heading}\n\n内容。" for rule in rules.sections if rule.required)
    labels = [next(label.name for label in rules.labels if label.family == family) for family in fmt.REQUIRED_FAMILIES]
    metadata = fmt.IssueMetadata.model_validate_json(
        json.dumps(
            {
                "filed_on": "2026-11-09",
                "bases": [{"repository": "usaturn/agent-workspace", "branch": "main", "sha": "0" * 40}],
                "estimate": {"hours_low": 1, "hours_high": 2, "confidence": "high", "uncertainties": []},
                "baselines": [],
                "targets": [],
                "discovery": {"links": [], "note": "メモ"},
            }
        )
    )
    body = fmt.write_metadata(sections, metadata)
    assert fmt.check_issue(body, labels, rules).complete  # 前提: 書式に合う本文は通る

    broken = body.replace('"メモ"', '"メモ -->"')  # 手で編集して、コメントが JSON の途中で閉じた
    result = fmt.check_issue(broken, labels, rules)
    assert not result.complete
    assert result.metadata.status == "broken"
    assert "block_broken" in {problem.code for problem in result.problems}
