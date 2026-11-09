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
