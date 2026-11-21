"""書き出した後の照合（PR マージ後）。手順は references/reconcile.md を参照。

使い方: python reconcile.py <PR 番号> <レビューディレクトリ> <結果の JSON>
リクエストの上限は 200（この照合だけで数える）。
"""

from __future__ import annotations

import glob
import itertools
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import TypedDict, cast

LIMIT = 200
SAME = {
    "same_defect": {
        "type": "noul",
        "instructions": (
            "Two code reviewers each reported a finding on the same pull request. "
            "Do finding A and finding B describe the same defect, "
            "so that a verifier should merge them into one finding?"
        ),
        "criteria": {
            "true": (
                "Both describe the same violated property (the same wrong behavior or missing guarantee) "
                "at the same place in the code, even if the wording, severity or suggested fix differ"
            ),
            "false": (
                "They describe different properties, different failure conditions, or different code paths, "
                "even if they touch the same file or function"
            ),
        },
    },
}


class PairInfo(TypedDict):
    verified: str
    a: str
    b: str
    group_a: object
    group_b: object
    merged: bool


class Pair(PairInfo):
    fa: dict[str, object]
    fb: dict[str, object]


class Row(PairInfo):
    same_defect: float | None
    signal: str | None
    error: object
    model: object


def view(finding: dict[str, object]) -> dict[str, object]:
    def cut(value: object, n: int = 1200) -> object:
        return value[:n] if isinstance(value, str) else value

    return {
        "title": finding.get("title"),
        "severity": finding.get("severity"),
        "locations": finding.get("locations"),
        "property": cut(finding.get("property")),
        "failure_scenario": cut(finding.get("failure_scenario")),
    }


def ask(state: object, counter: Path, log: Path, tag: str) -> dict[str, object]:
    used = int(counter.read_text()) if counter.exists() else 0
    if used >= LIMIT:
        raise RuntimeError("request limit reached")
    body = json.dumps({"model": "jev-latest", "state": state, "questions": SAME}).encode()
    req = urllib.request.Request(
        "https://api.typesafe.ai/v1/systemone",
        data=body,
        method="POST",
        headers={"Authorization": f"Bearer {os.environ['TYPESAFE_API_KEY']}", "Content-Type": "application/json"},
    )
    payload: dict[str, object] = {}
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                payload = cast(dict[str, object], json.loads(r.read()))
            break
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < 3:
                time.sleep(2 * (attempt + 1))
                continue
            payload = {"error": e.code, "body": e.read().decode(errors="replace")[:500]}
            break
    counter.write_text(str(used + 1))
    with open(log, "a") as f:
        f.write(json.dumps({"tag": tag, "response": payload}, ensure_ascii=False) + "\n")
    return payload


def main() -> None:
    pr, review_dir, out = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
    out.parent.mkdir(parents=True, exist_ok=True)
    counter = out.parent / f"request_count-pr-{pr}.txt"
    log = out.parent / f"raw_responses-pr-{pr}.jsonl"
    pairs: list[Pair] = []
    for vf in sorted(glob.glob(str(review_dir / "verified" / "*.json"))):
        base = os.path.basename(vf)
        if not re.fullmatch(r"[0-9a-f]{12}\.json", base):
            continue
        with open(vf) as vf_file:
            verified = cast(dict[str, object], json.load(vf_file))
        if verified.get("mode") != "cycle":
            continue
        head12 = base[:12]
        cands: dict[str, dict[str, object]] = {}
        for cf in sorted(glob.glob(str(review_dir / "findings" / f"*-{head12}.json"))):
            stem = os.path.basename(cf)[: -len(f"-{head12}.json")]
            with open(cf) as cf_file:
                candidates = cast(dict[str, list[dict[str, object]]], json.load(cf_file))
            for f in candidates.get("findings", []):
                detected_head = f.get("detected_head")
                candidate_head12 = detected_head[:12] if isinstance(detected_head, str) and detected_head else head12
                cands[f"{stem}#{f.get('id')}@{candidate_head12}"] = f
        group = {
            s: v["id"]
            for v in cast(list[dict[str, object]], verified.get("findings", []))
            for s in cast(list[str], v.get("sources", []))
        }
        for a, b in itertools.combinations(sorted(cands), 2):
            if a.split("#")[0] == b.split("#")[0]:
                continue
            pairs.append(
                {
                    "verified": base,
                    "a": a,
                    "b": b,
                    "group_a": group.get(a),
                    "group_b": group.get(b),
                    "merged": group.get(a) is not None and group.get(a) == group.get(b),
                    "fa": cands[a],
                    "fb": cands[b],
                }
            )
    rows: list[Row] = []
    for p in pairs:
        ans = ask(
            {"finding_a": view(p["fa"]), "finding_b": view(p["fb"])},
            counter,
            log,
            f"R:{pr}:{p['a']}:{p['b']}",
        )
        sd = cast(dict[str, dict[str, float]], ans.get("answers", {})).get("same_defect", {}).get("noul")
        signal = None
        if sd is not None:
            if not p["merged"] and sd > 0.5:
                signal = "missed_merge"
            elif p["merged"] and sd < 0.3:
                signal = "over_merge"
        rows.append(
            {
                "verified": p["verified"],
                "a": p["a"],
                "b": p["b"],
                "group_a": p["group_a"],
                "group_b": p["group_b"],
                "merged": p["merged"],
                "same_defect": sd,
                "signal": signal,
                "error": ans.get("error"),
                "model": ans.get("model"),
            }
        )
    result: dict[str, object] = {
        "pr": int(pr),
        "review_dir": str(review_dir),
        "pairs": len(rows),
        "merged_pairs": sum(r["merged"] for r in rows),
        "separated_pairs": sum(not r["merged"] for r in rows),
        "errors": sum(r["same_defect"] is None for r in rows),
        "signals": sum(r["signal"] is not None for r in rows),
        "requests": int(counter.read_text()) if counter.exists() else 0,
        "rows": rows,
    }
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n")
    print(json.dumps({k: v for k, v in result.items() if k != "rows"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
