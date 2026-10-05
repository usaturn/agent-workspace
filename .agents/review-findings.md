# review-findings v1: レビューの候補一覧・確認済みの一覧・工程の記録

レビューを「探す（pr-review）」「確かめてまとめる（review-verify）」「決めて直す（review-fix-planning）」の 3 つの工程に分けたときに、工程の間で受け渡す JSON の形式である（Issue #547）。形式の定義はこの文書にだけ書く。検査は `.agents/scripts/review_findings.py` が行う。

この文書では、レビュー修正ループの 1 回分を「サイクル」、レビューを行う 1 モデル分を「レビュアー」と書く。

## 1. 誰が何を書き、誰が読むか

| ファイル | 書く | 読む |
| --- | --- | --- |
| 候補一覧（`kind: "candidates"`） | pr-review（レビュアーごと） | review-verify |
| 確認済みの一覧（`kind: "verified"`） | review-verify | review-fix-planning、`stats` |
| 工程の記録（`kind: "planning"`） | review-fix-planning | `stats`、精度の改善の分析 |

- 指摘の欄（再現・利用経路・結果の種類・PR 起因・同種箇所・前回の修正との関係・見直しの根拠）の意味と値の決め方は、[review-records](review-records.md) 4.2 節に従う。この文書は、それを JSON で書くときの値の対応だけを定める。
- 採否（Fix・Skip など）と重大度の再評価は、どのファイルにも書かない。採否は review-fix-planning が判断の記録（review-records）に書く。
- 秘密の値（トークン、鍵、資格情報）を書かない。

## 2. 置き場所

レビューディレクトリ（親の PR は親の main worktree の `reviews/#<PR>-<ブランチ>/`、公開側の PR は `public/reviews/#<PR>-<ブランチ>/`）の中に置く。どれもコミットしない。

```text
reviews/#<PR>-<ブランチ>/
├── <model>.md                                  # レビューファイル（今までと同じ）
├── findings/
│   └── <model>-<HEAD 先頭 12 文字>.json          # 候補一覧
└── verified/
    ├── <HEAD 先頭 12 文字>.json                  # 確認済みの一覧（サイクルの確認）
    ├── <HEAD 先頭 12 文字>.md                    # その要約
    ├── <修正後 HEAD 先頭 12 文字>.fix-check.json  # 確認済みの一覧（修正の確認）
    ├── <修正後 HEAD 先頭 12 文字>.fix-check.md
    └── <HEAD 先頭 12 文字>.planning.json         # 工程の記録
```

- 保存先のパスは、短く書くとき `findings/<model>-<HEAD 先頭 12 文字>.json`、`verified/<HEAD 先頭 12 文字>.json`、`verified/<修正後 HEAD 先頭 12 文字>.fix-check.json`、`verified/<HEAD 先頭 12 文字>.planning.json` と書く。
- 直下には `<model>.md` 以外のファイルを置かない。PR 修正ループの成果物の監視（`tools/herdr_pr_review/artifacts.py`）と `tools/review_triage` は直下の `*.md` だけを読むので、`findings/`・`verified/` は loop の動きを変えない（`review_triage` は 2 つのディレクトリを読み飛ばした項目として数える）。
- 候補一覧はサイクルごとに別のファイルになる（HEAD が名前に入る）。レビューファイルは今までどおり上書きする。

## 3. 共通の項目と値

| キー | 値 |
| --- | --- |
| `schema` | `"review-findings/v1"`。知らない版は拒否する |
| `kind` | `"candidates"`・`"verified"`・`"planning"` |
| `pr` | `{"repository": "owner/name", "number": 1}` |
| HEAD | 40 文字（SHA-256 のリポジトリでは 64 文字）の小文字の hex。短い形は 12 文字か `unknown` |
| 指摘の参照 | `<レビューファイル>#<指摘 ID>@<検出 HEAD の 12 文字か unknown>`。判断の記録の `sources` と同じ書き方 |
| 時刻 | UTC の `YYYY-MM-DDTHH:MM:SSZ` |
| 文字列 | 空でなく、タブと改行以外の制御文字を含まない |

review-records 4.2 節のラベルとの対応:

| 欄（4.2 節） | JSON のキー | 値 |
| --- | --- | --- |
| 確度ラベル | `confidence` | 検証済み `verified`・確認推奨 `needs_check`・要設計判断 `needs_design_decision` |
| `再現` | `reproduction.status` | 実行した `executed`・実行しなかった `not_executed`・該当なし `not_applicable` |
| `利用経路` | `usage_path.value` | 通常 `normal`・限定的 `limited`・不明 `unknown`・該当なし `not_applicable` |
| `結果の種類` | `result_kind.value` | 機能停止 `stop`・誤った結果 `wrong_result`・安全性 `safety`・性能 `performance`・保守性 `maintainability`・文書 `documentation`・その他 `other` |
| `PR 起因` | `pr_relation.value` | 持ち込み `introduced`・顕在化 `surfaced`・既存 `preexisting`・不明 `unknown` |
| `同種箇所` | `same_kind` | `{"property", "range", "search", "result"}`、または `{"not_applicable": "<理由>"}` |
| `前回の修正との関係` | `prior_fix_relation.value` | 該当なし `not_applicable`・前回の修正が足した仕組み `added_mechanism`・規則の写し `rule_copy`・「同じ規則」の主張 `same_rule_claim`・不明 `unknown` |
| `見直しの根拠` | `review_basis` | 自由記述 |

## 4. 候補一覧（`kind: "candidates"`）

pr-review のレビュアーが、レビューファイルと同じ指摘を書く（`source: "reviewer"`）。`review_findings.py from-markdown` が旧形式のレビューファイルから読み取ったもの（`source: "markdown"`）も同じ種類で、そのときは下の「reviewer で必須」の項目を省ける。

| キー | 必須 | 内容 |
| --- | --- | --- |
| `source` | ○ | `"reviewer"` か `"markdown"` |
| `pr`・`reviewed_head` | ○ | 対象の PR と HEAD（`reviewer` では 40 文字） |
| `base` | reviewer で ○ | merge-base |
| `reviewer` | ○ | `{"model", "runtime", "review_file"}`。`review_file` は `<model>.md` |
| `skill` | reviewer で ○ | その実行で読んだ SKILL.md の `{"path"（リポジトリ相対）, "sha256"}`。レビュアーが自分で求める |
| `timing` | reviewer で ○ | `{"started_at", "finished_at", "seconds"}`。レビューファイルの `Review timing` と同じ値 |
| `coverage` | reviewer で ○ | `{"read": [読んだ範囲], "checks": [{"command", "result"}], "declined": [{"target", "reason"}]}`。`declined` は判断しなかったもの（読まなかった・確かめなかった範囲）で、無ければ空の配列（「無し」と明示したことになる） |
| `findings` | ○ | active な指摘（レビューファイルの Critical〜Info の節）。Decided・Pending・Resolved は入れない |
| `unverified_candidates` | ○ | `[{"id": "U-1", "summary"}]`。レビューファイルの Unverified candidates と同じ |

指摘（`findings[]`）:

| キー | 必須 | 内容 |
| --- | --- | --- |
| `id`・`severity`・`title`・`locations`・`detected_head` | ○ | レビューファイルの見出し・位置・検出時 HEAD と同じ |
| `confidence` | reviewer で ○ | 3 章の対応 |
| `pr_relation` | reviewer で ○ | `{"value", "basis"}` |
| `property` | reviewer で ○ | 守るべき性質を 1 文で |
| `variants` | reviewer で ○ | 同じ種類の別の入力。`[{"input", "result": "violates"|"holds"|"unchecked", "how"}]`。`how` は確かめた方法、確かめていなければその理由 |
| `statement_sites` | reviewer で ○ | 条件を述べている箇所（README・スキル・`interfaces.rst`・ヘルプ）。`[{"path", "claim", "result": "consistent"|"inconsistent"|"unchecked"}]` |
| `failure_scenario` | reviewer で、`result_kind.value` が `stop`・`wrong_result`・`safety`・`performance` のとき ○ | `{"entry", "input", "environment", "steps": [操作の順番], "expected", "actual"}` |
| `reproduction`・`usage_path`・`result_kind`・`same_kind`・`prior_fix_relation`・`review_basis` | 任意 | 3 章の対応。どの指摘で書くかは 4.2 節に従う。`reproduction.status` が `executed` なら `commands`・`place`・`conditions`・`result`、`not_executed` なら `reason` が必須 |
| `suggested_fix` | 任意 | 推奨の修正。仮説であり、review-fix-planning が採用の前に確かめる |
| `raw` | 任意 | `from-markdown` が読み取った指摘の本文 |

<!-- review-findings:example candidates -->

```json
{
  "schema": "review-findings/v1",
  "kind": "candidates",
  "source": "reviewer",
  "pr": {"repository": "usaturn/maatlog-poc", "number": 542},
  "reviewed_head": "30f27c22a4a27b84ecf43a2ef23a3b10f2ce421a",
  "base": "e342dc8b6cb7fdc1f2c1f9a3d2b8c46b5a0a1f23",
  "reviewer": {"model": "claude-opus-5-5", "runtime": "claude-code", "review_file": "claude-opus-5-5.md"},
  "skill": {"path": ".claude/skills/pr-review/SKILL.md", "sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"},
  "timing": {"started_at": "2026-10-04T01:00:00Z", "finished_at": "2026-10-04T01:40:00Z", "seconds": 2400},
  "coverage": {
    "read": ["PR の差分全体", "README.md の loop の節"],
    "checks": [{"command": "uv run --no-project python <SCRATCH>/repro.py", "result": "リンクの箇条書きを完了済みの checkbox と数える"}],
    "declined": [{"target": "tools/herdr_pr_review/interfaces.rst の全文", "reason": "時間切れ。loop の節だけ読んだ"}]
  },
  "findings": [
    {
      "id": "M-1",
      "severity": "Medium",
      "confidence": "verified",
      "title": "リンクの箇条書きを完了済みの checkbox と数える",
      "locations": ["tools/herdr_pr_review/loop_finalize.py:88"],
      "detected_head": "30f27c22a4a2",
      "reproduction": {
        "status": "executed",
        "commands": ["uv run --no-project python <SCRATCH>/repro.py"],
        "place": "PR head の隔離 worktree。repro.py は追加スクラッチに置いた",
        "conditions": "PR 本文に `- [x](https://example.com)` を含める",
        "result": "終了コード 0。未完了の checkbox を 0 件と数え、finalize が進む"
      },
      "usage_path": {"value": "normal", "detail": "loop の finalize。PR 本文に参照のリンクを箇条書きで書く"},
      "result_kind": {"value": "wrong_result", "detail": "未完了の項目があるのに完了として進む"},
      "pr_relation": {"value": "introduced", "basis": "1077b78 が入れた正規表現。base には無い"},
      "same_kind": {"property": "checkbox は `- [ ] ` か `- [x] ` で始まる行だけ", "range": "PR の差分", "search": "rg -n 'CHECKBOX' tools/herdr_pr_review", "result": "他に無し"},
      "failure_scenario": {
        "entry": "herdr-pr-review --loop の finalize",
        "input": "PR 本文の `- [x](https://example.com)`",
        "environment": "Dev Container",
        "steps": ["PR 本文を読む", "未完了の checkbox を数える"],
        "expected": "リンクの箇条書きは checkbox に数えない",
        "actual": "完了済みの checkbox として数える"
      },
      "property": "checkbox は `- [ ] ` か `- [x] ` で始まる行だけ",
      "variants": [
        {"input": "`- [x][ref]`（参照リンク）", "result": "violates", "how": "repro.py に同じ本文を渡した"},
        {"input": "`[x]: https://example.com`（リンクの定義）", "result": "unchecked", "how": "時間切れ"}
      ],
      "statement_sites": [
        {"path": "README.md:210", "claim": "未完了の checkbox があれば finalize しない", "result": "consistent"}
      ],
      "suggested_fix": "行頭の `- [ ] ` だけを未完了として数える"
    }
  ],
  "unverified_candidates": [{"id": "U-1", "summary": "復旧の初期化に失敗したとき owner が残る疑い"}]
}
```

## 5. 確認済みの一覧（`kind: "verified"`）

review-verify が書く。サイクルの確認（`mode: "cycle"`）は HEAD ごとに 1 つ、修正の確認（`mode: "fix_check"`）は試すたびに 1 つ。

| キー | 必須 | 内容 |
| --- | --- | --- |
| `mode` | ○ | `"cycle"` か `"fix_check"` |
| `pr`・`reviewed_head`・`base` | ○ | `fix_check` では `reviewed_head` は確かめたローカルの HEAD |
| `fix_check` | `fix_check` で ○ | `{"from": push 済みの PR head, "to": reviewed_head と同じ, "fix_ids": [確かめる Fix]}` |
| `verifier` | ○ | `{"model", "runtime"}` |
| `skill`・`timing` | ○ | 4 章と同じ |
| `inputs` | ○ | 入力にしたレビュアー。`[{"review_file", "model", "runtime", "input_kind": "json"|"markdown", "findings_file": パスか null, "reviewed_head": 12 文字か unknown, "stale": 真偽}]`。`input_kind` が `json` なら `findings_file` が必須。`stale` は対象と違う HEAD をレビューした古いレビュアー |
| `coverage` | ○ | `{"closed": [{"target", "how"}], "remaining": [{"target", "reason"}]}`。レビュアーが判断しなかった範囲を閉じたか、残ったか |
| `findings` | ○ | まとめた後の指摘（下） |
| `accuracy` | ○ | 精度の改善に使う記録（下） |

指摘（`findings[]`）:

| キー | 必須 | 内容 |
| --- | --- | --- |
| `id` | ○ | `V-1` からの連番 |
| `sources` | ○ | 元の指摘の参照すべて。`cycle` では 1 件以上。`fix_check` で確認担当が新たに見つけたものは空の配列 |
| `property`・`locations`・`basis` | ○ | 守るべき性質、位置、判定の根拠 |
| `verdict` | ○ | `confirmed`（再現した）・`not_reproduced`（再現しなかった・反証した）・`unverified`（確認できていない）。コマンドの失敗・環境の不足・時間切れ・未読は `not_reproduced` にしない |
| `reproduction` | `confirmed` で ○、それ以外では書かない | 確認担当の再現 `{"commands", "place", "conditions", "result"}` |
| `missing_checks` | `unverified` で ○、それ以外では書かない | 足りない確認 |
| `variants`・`statement_sites` | ○ | 4 章と同じ形。確認担当が実行・照合した結果 |
| `pr_relation` | ○ | base と比べた結果と根拠 |
| `reported_severities` | ○ | `[{"source": 参照, "severity"}]`。元の指摘の重大度。再評価はしない |
| `safety_path` | 任意 | 安全性の 3 項目に当たると主張する指摘だけ。`{"item": 1|2|3, "entry", "input", "environment", "destination", "confirmed": 真偽}` |
| `cause_commit`・`first_present_head`・`late_detection` | 任意 | 原因が入った commit、その欠陥が存在していた最初のサイクルの HEAD、前のサイクルの HEAD にすでにあったのに後で見つかったか |

精度の改善に使う記録（`accuracy`）:

| キー | 内容 |
| --- | --- |
| `reviewers` | レビュアーごとの `{"review_file", "model", "runtime", "skill_sha256": 文字列か null, "candidates", "confirmed", "not_reproduced", "unverified", "missed", "unique": [V-ID]}`。`missed` は、同じ HEAD をレビューしたほかのレビュアーが見つけて確認済みになった指摘のうち、このレビュアーが見つけなかったものの数。`unique` はこのレビュアーだけが見つけた確認済みの指摘 |
| `find_seconds` | `{review_file: 探すのにかかった秒数か null}` |
| `verify_seconds` | 確かめるのにかかった秒数 |

<!-- review-findings:example verified -->

```json
{
  "schema": "review-findings/v1",
  "kind": "verified",
  "mode": "cycle",
  "pr": {"repository": "usaturn/maatlog-poc", "number": 542},
  "reviewed_head": "30f27c22a4a27b84ecf43a2ef23a3b10f2ce421a",
  "base": "e342dc8b6cb7fdc1f2c1f9a3d2b8c46b5a0a1f23",
  "verifier": {"model": "claude-opus-5-5", "runtime": "claude-code"},
  "skill": {"path": ".claude/skills/review-verify/SKILL.md", "sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"},
  "timing": {"started_at": "2026-10-04T02:00:00Z", "finished_at": "2026-10-04T02:25:00Z", "seconds": 1500},
  "inputs": [
    {"review_file": "claude-opus-5-5.md", "model": "claude-opus-5-5", "runtime": "claude-code", "input_kind": "json", "findings_file": "findings/claude-opus-5-5-30f27c22a4a2.json", "reviewed_head": "30f27c22a4a2", "stale": false},
    {"review_file": "gpt-6.1-sol.md", "model": "gpt-6.1-sol", "runtime": "codex", "input_kind": "markdown", "findings_file": null, "reviewed_head": "30f27c22a4a2", "stale": false}
  ],
  "coverage": {
    "closed": [{"target": "tools/herdr_pr_review/interfaces.rst の全文", "how": "読んで、loop の条件を述べる箇所を照合した"}],
    "remaining": []
  },
  "findings": [
    {
      "id": "V-1",
      "sources": ["claude-opus-5-5.md#M-1@30f27c22a4a2", "gpt-6.1-sol.md#L-2@30f27c22a4a2"],
      "property": "checkbox は `- [ ] ` か `- [x] ` で始まる行だけ",
      "locations": ["tools/herdr_pr_review/loop_finalize.py:88"],
      "verdict": "confirmed",
      "basis": "隔離 worktree で、3 つの別の入力のうち 2 つで誤って数えた",
      "reproduction": {
        "commands": ["uv run --no-project python <SCRATCH>/repro.py"],
        "place": "30f27c2 の隔離 worktree。repro.py は一時ディレクトリに置いた",
        "conditions": "PR 本文に `- [x](https://example.com)` を含める",
        "result": "終了コード 0。未完了の checkbox を 0 件と数える"
      },
      "variants": [
        {"input": "`- [x][ref]`（参照リンク）", "result": "violates", "how": "repro.py"},
        {"input": "`[x]: https://example.com`（リンクの定義）", "result": "violates", "how": "repro.py"},
        {"input": "`- [ ] 未完了`", "result": "holds", "how": "repro.py"}
      ],
      "statement_sites": [
        {"path": "README.md:210", "claim": "未完了の checkbox があれば finalize しない", "result": "consistent"},
        {"path": ".agents/skills/pr-review-fix-loop/SKILL.md:40", "claim": "PR 本文の checkbox を完了条件にする", "result": "consistent"}
      ],
      "pr_relation": {"value": "introduced", "basis": "1077b78 が入れた。merge-base e342dc8 には無い"},
      "reported_severities": [
        {"source": "claude-opus-5-5.md#M-1@30f27c22a4a2", "severity": "Medium"},
        {"source": "gpt-6.1-sol.md#L-2@30f27c22a4a2", "severity": "Low"}
      ],
      "cause_commit": "1077b78",
      "first_present_head": "30f27c22a4a2",
      "late_detection": false
    }
  ],
  "accuracy": {
    "reviewers": [
      {"review_file": "claude-opus-5-5.md", "model": "claude-opus-5-5", "runtime": "claude-code", "skill_sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef", "candidates": 1, "confirmed": 1, "not_reproduced": 0, "unverified": 0, "missed": 0, "unique": []},
      {"review_file": "gpt-6.1-sol.md", "model": "gpt-6.1-sol", "runtime": "codex", "skill_sha256": null, "candidates": 1, "confirmed": 1, "not_reproduced": 0, "unverified": 0, "missed": 0, "unique": []}
    ],
    "find_seconds": {"claude-opus-5-5.md": 2400, "gpt-6.1-sol.md": null},
    "verify_seconds": 1500
  }
}
```

修正の確認の例（確認担当が、修正の差分で新しい問題を見つけた）:

<!-- review-findings:example fix_check -->

```json
{
  "schema": "review-findings/v1",
  "kind": "verified",
  "mode": "fix_check",
  "pr": {"repository": "usaturn/maatlog-poc", "number": 542},
  "reviewed_head": "d7b1085f0e1d2c3b4a5968778695a4b3c2d1e0f9",
  "base": "e342dc8b6cb7fdc1f2c1f9a3d2b8c46b5a0a1f23",
  "fix_check": {"from": "30f27c22a4a27b84ecf43a2ef23a3b10f2ce421a", "to": "d7b1085f0e1d2c3b4a5968778695a4b3c2d1e0f9", "fix_ids": ["claude-opus-5-5.md#M-1@30f27c22a4a2"]},
  "verifier": {"model": "claude-opus-5-5", "runtime": "claude-code"},
  "skill": {"path": ".claude/skills/review-verify/SKILL.md", "sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"},
  "timing": {"started_at": "2026-10-04T03:00:00Z", "finished_at": "2026-10-04T03:12:00Z", "seconds": 720},
  "inputs": [],
  "coverage": {"closed": [], "remaining": []},
  "findings": [
    {
      "id": "V-1",
      "sources": [],
      "property": "merge 復旧は、同じ HEAD で拒否されたときだけ行う",
      "locations": ["README.md:230", ".agents/skills/pr-review-fix-loop/SKILL.md:52"],
      "verdict": "confirmed",
      "basis": "修正は復旧の条件を限定したが、README と SKILL.md は条件なしで「MERGED 後も対応する」と書いたまま",
      "reproduction": {
        "commands": ["git show d7b1085:README.md | sed -n 225,235p"],
        "place": "d7b1085 のコミット済みの内容",
        "conditions": "修正後の条件と、文書の記述を比べた",
        "result": "README.md:230 は条件なしで復旧すると述べる"
      },
      "variants": [],
      "statement_sites": [
        {"path": "README.md:230", "claim": "MERGED 後も対応する", "result": "inconsistent"},
        {"path": "tools/herdr_pr_review/interfaces.rst:140", "claim": "同じ HEAD のときだけ復旧する", "result": "consistent"}
      ],
      "pr_relation": {"value": "introduced", "basis": "この修正の差分で条件が変わった"},
      "reported_severities": []
    }
  ],
  "accuracy": {"reviewers": [], "find_seconds": {}, "verify_seconds": 720}
}
```

## 6. 工程の記録（`kind: "planning"`）

review-fix-planning が、サイクルの最後（状況コメントの投稿の後）に書く。

| キー | 内容 |
| --- | --- |
| `pr`・`reviewed_head` | 対象の PR と、計画に使った HEAD |
| `planner` | `{"model", "runtime"}` |
| `verified_file` | 入力にした確認済みの一覧（`verified/<12 文字>.json`） |
| `stages` | `{"decide_seconds", "fix_seconds", "fix_check_seconds": [試すたびの秒数]}`。行っていない工程は null か空の配列 |
| `fix_checks` | `[{"file": 修正の確認の一覧, "blocking_fixes": push を止めた Fix の数}]` |
| `outcome` | 判断の記録と同じ値（`awaiting_approval`・`fixes_pushed`・`no_fix_needed`・`stopped_*`） |
| `comment_id` | 投稿した状況コメントの ID。投稿していなければ null |

採否と確認済みの一覧は、判断の記録の `sources` と確認済みの一覧の `sources`（同じ指摘の参照）で突き合わせる。判断の記録の形式に項目は足さない。

<!-- review-findings:example planning -->

```json
{
  "schema": "review-findings/v1",
  "kind": "planning",
  "pr": {"repository": "usaturn/maatlog-poc", "number": 542},
  "reviewed_head": "30f27c22a4a27b84ecf43a2ef23a3b10f2ce421a",
  "planner": {"model": "claude-opus-5-5", "runtime": "claude-code"},
  "verified_file": "verified/30f27c22a4a2.json",
  "stages": {"decide_seconds": 600, "fix_seconds": 1500, "fix_check_seconds": [720, 540]},
  "fix_checks": [
    {"file": "verified/d7b1085f0e1d.fix-check.json", "blocking_fixes": 1},
    {"file": "verified/9a8b7c6d5e4f.fix-check.json", "blocking_fixes": 0}
  ],
  "outcome": "fixes_pushed",
  "comment_id": 5987695309
}
```

## 7. 検査と集計のコマンド

親リポジトリの toplevel を `$TOPLEVEL` とする。どれも標準ライブラリだけで動く。問題があれば、場所付きで 1 行ずつ標準エラーに出し、終了コード 65（形式）か 66（読めない）で終わる。

```bash
# 検査
uv run --no-project python "$TOPLEVEL/.agents/scripts/review_findings.py" validate <ファイル>
# レビューファイル（Markdown）を候補一覧の形に読み取る（JSON の無いレビュアー）
uv run --no-project python "$TOPLEVEL/.agents/scripts/review_findings.py" from-markdown <model>.md \
  --review-file <model>.md --repo <owner/name> --pr <番号> --model <モデル> --runtime <ランタイム>
# レビューファイルと候補一覧の指摘（ID・重大度・位置・未確認の候補）が一致するか
uv run --no-project python "$TOPLEVEL/.agents/scripts/review_findings.py" check-pair <model>.md <候補一覧>
# PR をまたいだ集計（--records は review_records.py fold の出力）
uv run --no-project python "$TOPLEVEL/.agents/scripts/review_findings.py" stats <レビューディレクトリ>... [--records <ファイル>]
```

- `review_findings.py validate` は形式（キー・値・条件付きの必須）だけを確かめる。どの指摘で `再現` などを書くかの規則（4.2 節）は写さない。
- `review_findings.py check-pair` は、レビューファイルの Critical〜Info の節の指摘と、Unverified candidates の ID を比べる。JSON の `locations` の各値が、レビューファイルの `位置` の行に含まれることを確かめる。
- `review_findings.py stats` は、各ディレクトリの `verified/*.json` を検査してから、`mode: cycle` の一覧だけを集計する。誤った指摘の割合（再現しなかった数 ÷（再現した数＋再現しなかった数））、見逃しの数、遅れた発見の数（`late_detection` が真の確認済みの指摘を報告した数）、重大度のずれ（レビュアーの重大度と判断に使った重大度が違う件数）を、モデル・ランタイム・スキルの版ごとに出す。

## 8. 互換と、形式を変えるとき

- 候補一覧の無いレビュアー（旧形式、PR 修正ループ、JSON を保存できなかったとき）は、review-verify が `from-markdown` で読み、`inputs[].input_kind` を `markdown` にする。
- PR 修正ループ（`LOOP_CONTEXT_V1=`）は、このファイルを作らず、読まない。loop への組み込みは別の Issue で扱う。
- 互換の無い変更は `review-findings/v2` にする。`review_findings.py` は知らない版を拒否する。
- 記入例を変えたら `.agents/scripts/tests/test_review_findings.py` を実行する。
