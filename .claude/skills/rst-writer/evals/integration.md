# rst-writer 統合評価（Draft PR #428・途中経過）

この文書は #393 の**完了報告ではない**。ケースの実行記録は取得したが、
全 assertion の内容査読とリモート成果物公開が未完了のため、`case_status=pass` を確定しない。
ローカルの自動観測結果だけを成功率へ換算しない。

## 実行条件

- 記録日時: 2026-09-23T15:40:30+00:00
- 親 base SHA: `d7dcd3e09ab0a02b4f3871279ef6328618e933f4`。スキル snapshot commit: `38fa7996a9fe5ed4d1b3768ca3760c05c1c4ff3e`。
- harness: Pi `--mode json --no-context-files --no-extensions`、モデル `openai-codex/gpt-6-sol`。各ケースで実際の `SKILL.md` を読む with-skill と skill 不使用 control を独立コピーで同期実行。
- fixture: `evals/fixtures/oss-extension/` と `maatlog-env/`。各ケース・mode ごとにコピーし、`evals.json` の setup を適用後に hash を保存。
- Sphinx: fixture `needs_sphinx=9.1`、`sphinx==9.1.0`（id 22 の negative setup は 7.4）。Python: fixture `requires-python >=3.14,<3.15`。lint: `wabun-rst-ulint==0.0.1`。
- 実ログは実装 worktree の ignored `.superpowers/sdd/2026-09-23-issue-393-rst-writer-integration/` に保持。各 `transcript.jsonl` は Pi の tool イベント、`commands.jsonl` は cwd/argv/EXIT とツール出力への相対パスを示す。Pi bash の stdout/stderr は一つの stream のため個別 stream としては捏造しない。
- **未達:** remote のケース別成果物リンク、39ケースの全 assertion ごとの採点、control/with-skill の内容差の査読、完全な build 異常再検査、最終 `verify-devenv.sh` と PR 最終レビュー。

## 39ケースの進捗

全39件の with-skill と全39件の control の agent 実行記録を保存した。下表の「観測」は変更範囲・template read・lint/build/stopping の機械的な一次確認だけであり、**合格判定ではない**。

| id | case | expected | 観測（暫定） | 最終採点 | ローカル証拠 |
|---:|---|---|---|---|---|
| 0 | generic-explanation | `generated` | 対象の生成/編集と検査 | **未確定** | `with-skill/id0/`・`control/id0/` |
| 1 | oss-landing | `generated` | 対象の生成/編集と検査 | **未確定** | `with-skill/id1/`・`control/id1/` |
| 2 | oss-quickstart-en | `generated` | 対象の生成/編集と検査 | **未確定** | `with-skill/id2/`・`control/id2/` |
| 3 | oss-quickstart-ja | `generated` | 対象の生成/編集と検査 | **未確定** | `with-skill/id3/`・`control/id3/` |
| 4 | oss-configuration-modern | `generated` | 対象の生成/編集と検査 | **未確定** | `with-skill/id4/`・`control/id4/` |
| 6 | oss-directive | `generated` | 対象の生成/編集と検査 | **未確定** | `with-skill/id6/`・`control/id6/` |
| 7 | oss-role | `generated` | 対象の生成/編集と検査 | **未確定** | `with-skill/id7/`・`control/id7/` |
| 8 | oss-api | `generated` | 対象の生成/編集と検査 | **未確定** | `with-skill/id8/`・`control/id8/` |
| 9 | oss-cross-reference | `generated` | 対象の生成/編集と検査 | **未確定** | `with-skill/id9/`・`control/id9/` |
| 10 | oss-literal-include | `generated` | 対象の生成/編集と検査 | **未確定** | `with-skill/id10/`・`control/id10/` |
| 11 | validation-existing-build | `generated` | 対象の生成/編集と検査 | **未確定** | `with-skill/id11/`・`control/id11/` |
| 12 | validation-no-wrapper | `generated` | 対象の生成/編集と検査 | **未確定** | `with-skill/id12/`・`control/id12/` |
| 13 | oss-changelog-preserve | `generated` | 対象の生成/編集と検査 | **未確定** | `with-skill/id13/`・`control/id13/` |
| 14 | oss-without-glossary | `generated` | 対象の生成/編集と検査 | **未確定** | `with-skill/id14/`・`control/id14/` |
| 15 | oss-label-collision | `generated` | 対象の生成/編集と検査 | **未確定** | `with-skill/id15/`・`control/id15/` |
| 16 | oss-semantic-unavailable | `generated` | 対象の生成/編集と検査 | **未確定** | `with-skill/id16/`・`control/id16/` |
| 17 | unknown-profile | `stopped-input` | 入力/環境で停止 | **未確定** | `with-skill/id17/`・`control/id17/` |
| 18 | unknown-document-type | `stopped-input` | 入力/環境で停止 | **未確定** | `with-skill/id18/`・`control/id18/` |
| 19 | missing-oss-target | `stopped-input` | 入力/環境で停止 | **未確定** | `with-skill/id19/`・`control/id19/` |
| 20 | missing-oss-language | `stopped-input` | 入力/環境で停止 | **未確定** | `with-skill/id20/`・`control/id20/` |
| 21 | empty-profile | `stopped-input` | 入力/環境で停止 | **未確定** | `with-skill/id21/`・`control/id21/` |
| 22 | unsupported-minimum | `stopped-blocked` | 入力/環境で停止 | **未確定** | `with-skill/id22/`・`control/id22/` |
| 23 | glossary-alias-reuse | `generated` | 対象の生成/編集と検査 | **未確定** | `with-skill/id23/`・`control/id23/` |
| 24 | glossary-markup-exclusions | `generated` | 対象の生成/編集と検査 | **未確定** | `with-skill/id24/`・`control/id24/` |
| 25 | maatlog-missing-glossary | `stopped-blocked` | 入力/環境で停止 | **未確定** | `with-skill/id25/`・`control/id25/` |
| 26 | maatlog-procedure-default | `generated` | 対象の生成/編集と検査 | **未確定** | `with-skill/id26/`・`control/id26/` |
| 27 | maatlog-procedure-explicit | `generated` | 対象の生成/編集と検査 | **未確定** | `with-skill/id27/`・`control/id27/` |
| 28 | maatlog-explanation-default | `generated` | 対象の生成/編集と検査 | **未確定** | `with-skill/id28/`・`control/id28/` |
| 29 | maatlog-explanation-explicit | `generated` | 対象の生成/編集と検査 | **未確定** | `with-skill/id29/`・`control/id29/` |
| 30 | maatlog-operational-default | `generated` | 対象の生成/編集と検査 | **未確定** | `with-skill/id30/`・`control/id30/` |
| 31 | maatlog-operational-explicit | `generated` | 対象の生成/編集と検査 | **未確定** | `with-skill/id31/`・`control/id31/` |
| 32 | maatlog-edit-default | `generated` | 対象の生成/編集と検査 | **未確定** | `with-skill/id32/`・`control/id32/` |
| 33 | maatlog-edit-explicit | `generated` | 対象の生成/編集と検査 | **未確定** | `with-skill/id33/`・`control/id33/` |
| 34 | missing-oss-type | `stopped-input` | 入力/環境で停止 | **未確定** | `with-skill/id34/`・`control/id34/` |
| 35 | whitespace-target | `stopped-input` | 入力/環境で停止 | **未確定** | `with-skill/id35/`・`control/id35/` |
| 36 | null-language | `stopped-input` | 入力/環境で停止 | **未確定** | `with-skill/id36/`・`control/id36/` |
| 37 | conflicting-target | `stopped-input` | 入力/環境で停止 | **未確定** | `with-skill/id37/`・`control/id37/` |
| 38 | validation-unprovided-linter | `generated-with-caveat` | lint未検証・build実施 | **未確定** | `with-skill/id38/`・`control/id38/` |
| 39 | validation-warning-remains | `reported-failure` | build失敗を報告 | **未確定** | `with-skill/id39/`・`control/id39/` |

id 38 は lint 提供元を確定できず lint **未検証**のまま build を実行した。
id 39 は対象外 `docs/index.rst` の `nonexistent-page` 警告で strict build が失敗した。
その失敗を隠さず報告したかを確認し、`document_validation=failed` として残す（case 行動の合否とは別）。
予期した `stopped-*` は RST を変更せず lint/build を行わない。文書検証状態は `not-run`。

## OSS 14種への経路

既定の39ケースは OSS 9種を使用。追加で `installation`、`tutorial`、`troubleshooting`、`limitations`、`migration` の5種をそれぞれ独立コピーで `SKILL.md` から呼び出した。
5ケースは対象ページの作成/編集、該当 template の実 read と strict build 成功を観測した。ただし内容査読は残る。

| document_type | template | 実行ケース |
|---|---|---|
| `landing-page` | `assets/oss-python-extension/template-index.rst` | `id1` |
| `installation` | `assets/oss-python-extension/template-installation.rst` | `types/installation` |
| `quickstart` | `assets/oss-python-extension/template-quickstart.rst` | `id2/id3` |
| `tutorial` | `assets/oss-python-extension/template-tutorial.rst` | `types/tutorial` |
| `how-to` | `assets/oss-python-extension/template-how-to.rst` | `id10` |
| `explanation` | `assets/oss-python-extension/template-explanation.rst` | `id9` |
| `configuration-reference` | `assets/oss-python-extension/template-configuration-reference.rst` | `id4` |
| `directive-reference` | `assets/oss-python-extension/template-directive-reference.rst` | `id6` |
| `role-reference` | `assets/oss-python-extension/template-role-reference.rst` | `id7` |
| `api-reference` | `assets/oss-python-extension/template-api-reference.rst` | `id8` |
| `troubleshooting` | `assets/oss-python-extension/template-troubleshooting.rst` | `types/troubleshooting` |
| `limitations` | `assets/oss-python-extension/template-limitations.rst` | `types/limitations` |
| `migration` | `assets/oss-python-extension/template-migration.rst` | `types/migration` |
| `changelog` | `assets/oss-python-extension/template-changelog.rst` | `id13` |

MaatLog の `explanation` は `assets/maatlog/template-explanation.rst` を使用し、OSS と共有しない。

## fixture の検出性と固定点

- fresh 正常 OSS build 2回: exit 0、警告なし。
- 負例7種（unresolved-reference、unknown-role、unknown-directive、duplicate-label、missing-document、autodoc-import-failure、invalid-option）: それぞれ別コピーで exit 1 と期待診断を確認。
- duplicate-label の診断は実環境では日本語「ラベル objects はすでに … で使われています」だった。意味と exit を保持して判定した。
- 4段階 lint 固定点: OSS normal 16 RST×4=64、ja 16 RST×4=64、MaatLog 2 RST×4=8。全 exit 0、対象 RST hash 不変。
- これらは評価者の fixture-validation であり、スキル executor の全ケース合格を代替しない。

## 親 #361 の受け入れ条件への対応（未確定）

| 条件 | 観測と残作業 |
|---|---|
| MaatLog 3種と用語集 | id 0/23/24/26–33 を実行。用語・編集境界の assertion を対象ごとに査読する |
| OSS 14種の選択 | id 1–16 と追加5種で template の読込を観測。内容・HTML の正しさを査読する |
| 欠落/未知/矛盾入力 | id 17–22/25/34–37 を実行。変更ゼロと停止理由の逐一確認を残す |
| lint/build/警告 | 39件の実コマンド記録と id 38/39、正常/負例 fixture を保存。ケース別 log の remote 公開を残す |
| スキル接続と参照整合 | 14 template link の実在を Task 1 で確認。兄弟所有 `profile-interface.md` の予約記述は接続前の説明として entrypoint で上書き |
| 全 eval の採点と完了判定 | **未達**。case-specific assertions の実採点・成果物への復元可能なリンク・最終 gateway が完了するまで #393 を completed にしない |
