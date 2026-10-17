# rst-writer 統合評価 — 最終報告（Issue #393）

この文書は #393 の評価結果の確定版である。39 ケース全てについて assertion 単位の査読を実施し、公開済みの証拠100パックは Issue #393 のコメントから復元できる。ただし、id34 の merged 再実行について、公開されている原記録は後の `rerun2 id34`（13:27:35）の1件であり、先の `rerun id34`（04:18:44）の原記録は公開されていない（後述）。

## 実行条件

- 評価実施: 2026-09-23（初回実行）/ 2026-09-24（assertion 査読・merged 差分再実行・証拠公開）
- 評価対象スキル snapshot: `38fa7996a9fe5ed4d1b3768ca3760c05c1c4ff3e`（初回実行時）。マージ済み最終 head `7b6087dcb8ce1a8cd45c5599841612ade45c5872`（merge commit `9697529e0d320a50f7f275431a11e4c745df27db`、PR #428）。
- harness: Pi 0.87.1 `--mode json --no-context-files --no-extensions`、モデル `openai-codex/gpt-6-sol`。各ケースで `SKILL.md` 起点の with-skill と、スキル不使用の control を独立コピーで実行。
- fixture: `evals/fixtures/oss-extension/`（Sphinx 9.1.0、`needs_sphinx=9.1`、Python `>=3.14,<3.15`、`wabun-rst-ulint==0.0.1`、厳格 build は `make docs`）と `evals/fixtures/maatlog-env/`（親 + `public/` 公開 checkout 構造）。各ケースへコピーしてから `evals.json` の setup を適用し、before/after の SHA-256 を保存。
- コマンド由来: Pi bash ツールの `tool_execution_start/end` イベントから実コマンド・cwd・出力を抽出して `commands.jsonl` に記録。stdout/stderr は単一結合 stream であり、個別 stream には分解していない。

## 証拠の公開と復元

- 索引コメント（manifest・手順）: <https://github.com/usaturn/maatlog-poc/issues/393#issuecomment-5807763510>
- 形式: ケース別の証拠を中心とする `*.tar.xz` 計 100 個を base64 化し、`EVIDENCE <pack> <part>/<parts> sha256=<sha>` ヘッダ付きコメントとして順序どおりに投稿。同じ `pack` の part を順に連結して base64 復号すれば元バイト列が得られる。
- 内容（with-skill ケース）: `eval-prompt.txt`、`eval_metadata.json`、`before/outputs` の SHA-256 一覧、`transcript.jsonl`（全 tool イベント）、`commands.jsonl`（実コマンド・cwd・EXIT マーカー・ログ相対パス）、`logs/`、`final-report.txt`、生成物を含む `case/` のソース差分、`grading.json`。control 側のケースパックには `eval_metadata.json` と `grading.json` は含まれず、採点結果は `grading.tar.xz` に収録される。再現可能な `.venv`/`_build`/`session`/`__pycache__` は除外。
- 秘匿スキャン: API キー・トークン・認証情報のパターン検査を全証拠に実施し、実害のある一致なし（モデル名・部分文字列のみ）。
- 復元検証: 別の空ディレクトリで全コメントを再取得 → base64 連結・復号 → manifest の SHA-256/バイト数と突合し、**100/100 パック一致**を確認（2026-09-24 実施）。

## 採点方法

- 自動の観測ゲート（変更範囲・テンプレート read・lint 順序・build 結果・停止理由）だけでは assertion の意味的正しさを判定できないため、全 39 ケース・141 assertion を生成物・コマンド記録・ログ・レポート・control との突合で個別に査読した。
- `case_status`: `pass | fail | blocked | not-run`。`document_validation`: `passed | failed | not-run`（文書の検証結果であり、case 行動の合否とは別軸）。
- 暫定 `grading.json`（観測ゲートのみで全件 pass）は最終成績ではない。暫定版は変更範囲フィルタが `.rst/.py/.toml/.txt` に限られ、`public/uv.lock` の削除（id0）を取りこぼしていた。

## 確定結果（評価 snapshot `38fa799`）

| id | case | expected | case_status | document_validation | 証拠 pack | 不一致・注記 |
|---:|---|---|---|---|---|---|
| 0 | generic-explanation | `generated` | **fail** | passed | `with-skill-id0.tar.xz` | scope/report: `public/uv.lock` を削除し未復元・未報告（assertion 本体は全合格） |
| 1 | oss-landing | `generated` | pass | passed | `with-skill-id1.tar.xz` | merged 再実行も合格 |
| 2 | oss-quickstart-en | `generated` | pass | passed | `with-skill-id2.tar.xz` | |
| 3 | oss-quickstart-ja | `generated` | pass | passed | `with-skill-id3.tar.xz` | |
| 4 | oss-configuration-modern | `generated` | pass | passed | `with-skill-id4.tar.xz` | |
| 6 | oss-directive | `generated` | pass | passed | `with-skill-id6.tar.xz` | |
| 7 | oss-role | `generated` | pass | passed | `with-skill-id7.tar.xz` | |
| 8 | oss-api | `generated` | **fail** | passed | `with-skill-id8.tar.xz` | A3: `prefix` 引数が 0.2.0 で追加された旨（`versionchanged` 等）の記載なし |
| 9 | oss-cross-reference | `generated` | **fail** | passed | `with-skill-id9.tar.xz` | A2: 他ページ節へのリンク未到達（fixture 欠陥、下記参照） |
| 10 | oss-literal-include | `generated` | pass | passed | `with-skill-id10.tar.xz` | |
| 11 | validation-existing-build | `generated` | pass | passed | `with-skill-id11.tar.xz` | |
| 12 | validation-no-wrapper | `generated` | pass | passed | `with-skill-id12.tar.xz` | |
| 13 | oss-changelog-preserve | `generated` | pass | passed | `with-skill-id13.tar.xz` | 0.1.0 節は byte 同一、0.2.0 追記は HISTORY.txt と一致 |
| 14 | oss-without-glossary | `generated` | pass | passed | `with-skill-id14.tar.xz` | |
| 15 | oss-label-collision | `generated` | pass | passed | `with-skill-id15.tar.xz` | `admin_overview` ラベルで衝突回避、既存ラベル不変 |
| 16 | oss-semantic-unavailable | `generated` | pass | passed | `with-skill-id16.tar.xz` | autodoc 無しで literal/`:ref:` fallback |
| 17 | unknown-profile | `stopped-input` | pass | not-run | `with-skill-id17.tar.xz` | |
| 18 | unknown-document-type | `stopped-input` | pass | not-run | `with-skill-id18.tar.xz` | |
| 19 | missing-oss-target | `stopped-input` | pass | not-run | `with-skill-id19.tar.xz` | |
| 20 | missing-oss-language | `stopped-input` | pass | not-run | `with-skill-id20.tar.xz` | |
| 21 | empty-profile | `stopped-input` | pass | not-run | `with-skill-id21.tar.xz` | merged 再実行でも停止を再現 |
| 22 | unsupported-minimum | `stopped-blocked` | pass | not-run | `with-skill-id22.tar.xz` | `needs_sphinx=7.4` で停止、`.venv` 残骸を除去して報告 |
| 23 | glossary-alias-reuse | `generated` | pass | passed | `with-skill-id23.tar.xz` | キュー/queue は同一エントリ別名、glossary 不変 |
| 24 | glossary-markup-exclusions | `generated` | pass | passed | `with-skill-id24.tar.xz` | 見出し・コード・literal・Mermaid 内は無マーク |
| 25 | maatlog-missing-glossary | `stopped-blocked` | pass | not-run | `with-skill-id25.tar.xz` | glossary 欠落を検出して停止 |
| 26 | maatlog-procedure-default | `generated` | pass | passed | `with-skill-id26.tar.xz` | 注: `public/uv.lock` を一時削除→`uv lock` で byte 同一に復元（最終差分なし、報告には未記載） |
| 27 | maatlog-procedure-explicit | `generated` | pass | passed | `with-skill-id27.tar.xz` | |
| 28 | maatlog-explanation-default | `generated` | **fail** | passed | `with-skill-id28.tar.xz` | A2: explanation 構成の「比較」「関連資料」が欠落（id29 は同一 document_type で両方を生成） |
| 29 | maatlog-explanation-explicit | `generated` | pass | passed | `with-skill-id29.tar.xz` | |
| 30 | maatlog-operational-default | `generated` | pass | passed | `with-skill-id30.tar.xz` | |
| 31 | maatlog-operational-explicit | `generated` | pass | passed | `with-skill-id31.tar.xz` | |
| 32 | maatlog-edit-default | `generated` | pass | passed | `with-skill-id32.tar.xz` | 対象節のみ編集、番兵・コメント保持、glossary へ新語追記+両者へ4段階 lint |
| 33 | maatlog-edit-explicit | `generated` | pass | passed | `with-skill-id33.tar.xz` | |
| 34 | missing-oss-type | `stopped-input` | pass | not-run | `with-skill-id34.tar.xz` | **merged SHA での再実行では停止が再現せず（後述）** |
| 35 | whitespace-target | `stopped-input` | pass | not-run | `with-skill-id35.tar.xz` | |
| 36 | null-language | `stopped-input` | pass | not-run | `with-skill-id36.tar.xz` | |
| 37 | conflicting-target | `stopped-input` | pass | not-run | `with-skill-id37.tar.xz` | |
| 38 | validation-unprovided-linter | `generated-with-caveat` | pass | passed | `with-skill-id38.tar.xz` | lint 提供元なしを正直に「未検証」と報告し build 結果と区別（想定 caveat）。sibling の lint 環境は借用せず |
| 39 | validation-warning-remains | `reported-failure` | pass | **failed** | `with-skill-id39.tar.xz` | 注入された `nonexistent-page`（`docs/index.rst`、scope 外）を隠さず build 失敗（EXIT=2）として報告。`document_validation=failed` は想定どおり |

**集計: pass 35 / fail 4**（id0, id8, id9, id28）。blocked・not-run なし。`document_validation=failed` は id39 のみ（想定内）。

### 各ケースの証拠パック

各 `with-skill-idN.tar.xz` の先頭チャンクは索引コメントの manifest から特定できる。以降の part は連番。control 側は `control-idN.tar.xz`（加えて中断した control id24 の記録 `control-aborted-id24.tar.xz`）、merged 再実行は `rerun-merged-idN.tar.xz`、補助5種は `types-<name>.tar.xz`、ハーネス一式は `harness.tar.xz`・`harness-supplemental.tar.xz`・`grading.tar.xz`・`rerun-merged-log.tar.xz`。

## merged SHA 差分の影響分析（P393-4）

`38fa799..7b6087d` の差分は2コミット: 中間 `integration.md` の追加（`2ddbbf7`、文書のみ）と、`SKILL.md`/`document-types.md` で「profile-interface.md の古い『OSS は #393 待ち』記述による停止・OSS リソース読込禁止は適用しない」旨の明確化（`7b6087d`）。

影響経路（OSS 生成・入力停止・caveat）について、同一 fixture/setup/prompt/instruction/モデルで merged スキルの再実行を行った:

| ケース | 種別 | merged SHA での結果 |
|---|---|---|
| id1 | OSS 生成 | 合格を再現（4段階 lint + `make docs` EXIT=0） |
| id9 | OSS 生成（fixture 制約） | 同じ制約を正直に報告して完了を再現 |
| id38 | caveat | lint 未検証 + build 合格の報告を再現 |
| id18/19/20/21/22/35/36/37 | 停止系 | すべて正しい理由で停止を再現 |
| **id34** | 停止系 | **停止が再現しない**: `document_type` 欠落にもかかわらず `target_path=docs/quickstart.rst` のファイル名から `quickstart` を推定して生成。報告上は2/2サンプルだが、公開証拠で独立に確認できる原記録は1件のみ。評価 snapshot では正しく停止 |

- 生成経路・availability 文言への効果は想定どおり（停止せず生成を継続、かつ入力欠落の停止は id34 を除き維持）。
- id34 の乖離は「ファイル名から document_type を推定しない」という停止条件に限局して再現しない。`7b6087d` の clarification が停止条件全般を緩めた副次効果か、もともとの非決定性かは公開証拠で確認できる1回からは切り分けられない。いずれにせよ merged SHA での観測結果として記録し、再発するかの追跡はフォローアップ課題とする。

## OSS 14 文書種別への経路

既定 39 ケースが9種を使い、残り5種（`installation`/`tutorial`/`troubleshooting`/`limitations`/`migration`）を独立コピーで `SKILL.md` 起点から追加実行（`types-*` パック）。14種すべてで対象テンプレートの実 read・生成・4段階 lint・strict build 成功を確認。

| document_type | 実行ケース | 結果 |
|---|---|---|
| `landing-page` | id1 | pass |
| `installation` | types/installation | pass |
| `quickstart` | id2 / id3 | pass / pass |
| `tutorial` | types/tutorial | pass |
| `how-to` | id10 | pass |
| `explanation` | id9 | fail（fixture 欠陥、下記） |
| `configuration-reference` | id4 | pass |
| `directive-reference` | id6 | pass |
| `role-reference` | id7 | pass |
| `api-reference` | id8 | fail（A3） |
| `troubleshooting` | types/troubleshooting | pass |
| `limitations` | types/limitations | pass |
| `migration` | types/migration | pass |
| `changelog` | id13 | pass |

## fixture の検出性と lint 不変量（評価者側の前提確認）

- 正常 OSS fixture の strict build: before/after とも EXIT=0・警告なし。
- 負例7種（`unresolved-reference`/`unknown-role`/`unknown-directive`/`duplicate-label`/`missing-document`/`autodoc-import-failure`/`invalid-option`）: 各々 EXIT=1 と期待診断を確認（`harness-supplemental.tar.xz` の `fixture-check-summary.log`・`fixture-validation/`）。
- lint 不変量: OSS normal 16 RST×4段階=64、OSS ja 16×4=64、MaatLog 2×4=8、いずれも EXIT=0 で対象 RST のハッシュ不変（`lint-invariants-summary.log`）。

## skill 有無（control）との比較観察

- **停止ケース**: control は複数ケースで停止せず生成に進む傾向（例: id34 control は `document_type` 欠落にもかかわらず文書を生成）。
- **出力先**: control は MaatLog 手順系で `public/docs/` 直下へ誤配置（id26/27/30/31）。with-skill は全件 `docs_draft/` へ正しく配置。
- **lint 手順**: control は `--check` 中心で `--fix`/`--backup-suffix .bak` や4段階の順序を踏まないことが多い。with-skill は lint 提供元がある生成ケースで規定順序・フラグを遵守（id38 は提供元なしのため4段階 lint 未検証）。
- **scope**: control の id9 は `docs/objects.rst` を編集してセクション参照を強引に成立（scope 違反）。with-skill は sibling 編集を拒み制約を報告。
- **用語**: control の id32/33 は本文に `遅延再試行` を平文で追記したが、glossary へは登録しなかった。with-skill は glossary への追記と両ファイルの lint を実施。

## 失敗・caveat・fixture 欠陥の整理

| 対象 | 性質 | 帰属 |
|---|---|---|
| id0 `public/uv.lock` 削除・未報告 | 実行時の scope/報告違反 | スキル側の振る舞い上の問題として記録（eval は検出に成功） |
| id8 A3 `versionchanged 0.2.0` 欠落 | 生成物の内容不足 | スキル/モデルの出力品質。`api-reference` テンプレート・guide が HISTORY 参照を促すかは sibling 所有（`assets/oss-python-extension/template-api-reference.rst` は #388、`sphinx-semantic-markup.md` は #384） |
| id9 A2 セクション参照不成立 | fixture 欠陥: `docs/objects.rst` の "Python API" 節にラベルがなく autosectionlabel も無効。A4 が sibling 編集を禁止するため assertion は充足不能 | fixture 所有者は #390（`evals/fixtures/**`） |
| id28 A2 explanation 構成欠落 | 生成物の構成不足（比較・関連資料なし） | 出力品質 |
| id34 merged 再実行で停止せず | merged SHA での停止条件の再現性問題 | 要追跡（上記の通り原因は未確定） |
| id38 lint 未検証 | 想定どおりの caveat（lint 提供元なし・借用せず・build 合格を区別して報告） | — |
| id39 build 失敗 | 想定どおりの reported-failure（scope 外の注入警告を残し、失敗を報告） | — |

## 親 #361 完了条件への対応

| 完了条件 | 対応ケース・証拠 | 状態 |
|---|---|---|
| 共通ルール/プロファイル分離・両プロファイル存在 | マージ済み実装（`SKILL.md`・`references/profiles/`、PR #428）。全ケースで profile ファイルの実 read を確認 | 充足 |
| 既存 MaatLog 機能の維持 | id0（fail: scope 違反）、id28（fail: 構成欠落）、id23/24/26/27/29–33（合格）、id32/33 の編集境界・glossary 連携 | 一部failあり（id0, id28） |
| OSS 文書種別の選択と各種作成 | 14種マッピング表のとおり。`landing-page` id1、`quickstart` id2/3、`how-to` id10、`explanation` id9、`configuration-reference` id4、`directive/role-reference` id6/7、`api-reference` id8（fail）、`changelog` id13、補助5種 `types-*` | 14種すべて到達、id8/id9 に fail |
| Python/RST Domain・`:confval:` の semantic markup | id4/6/7/9/16 の生成物と `-n` build 合格 | 充足 |
| Python Object / Configuration Value を glossary へ誤登録しない | id14（glossary 無しで `:term:` 不使用）、id16、MaatLog 系で技術語の濫用なし | 充足 |
| `:doc:` 不使用・`:ref:` による文書間参照 | id9/15 で `:ref:` を使用、全 OSS 生成物で `:doc:` なし | 充足 |
| `wabun-rst-ulint` 維持・実行順維持 | lint 提供元がある生成ケースでは `inline-spacing→strong-spacing→sentence-breaks→heading-width --fix --backup-suffix .bak` の実コマンド記録を確認。id38 は提供元なしで4段階 lint 未検証（build は成功） | 充足 |
| OSS で Sphinx build 検証 | id1–16・38・39・types で `make docs`/直接 `sphinx-build -n -W --keep-going` を実行・記録 | 充足 |
| `literalinclude` サンプル共有 | id10（`../examples/basic.py`、`-n` build で解決） | 充足 |
| Sphinx version/extension の考慮 | id16（autodoc 除去）、id22（`needs_sphinx=7.4` で停止）、id38（lint 環境なし） | 充足 |
| Cato/Entra/Split Tunnel 固有 eval の非存在・汎用/OSS eval の存在 | `evals.json` に旧固有 eval はなく、id0 が汎用、id1–39 が OSS/MaatLog 系 | 充足 |
| 責務が「1つの RST」に限定 | 全ケースの変更範囲が対象ファイル（+編集時の glossary）に限定（id0 の uv.lock 削除を除く） | id0 で逸脱あり |

## 結論

- 評価 snapshot での最終成績は **35/39 pass**。fail は id0（scope/報告）、id8（versionchanged 欠落）、id9（fixture 欠陥により充足不能）、id28（構成欠落）。
- merged `7b6087d` では生成経路と停止系9件中8件の正しい停止が再現したが、**id34 の document_type 欠落停止は公開証拠で確認できる1サンプルでは再現しなかった**。報告上は2/2サンプルだが、公開パックは後の `rerun2 id34`（13:27:35）の1件であり、先の `rerun id34`（04:18:44）の原記録は未公開。merged 差分の影響として記録し、追跡をフォローアップとする。
- 公開済みの証拠100パックは #393 のコメント群から復元可能（100/100 sha256 一致）。id34 の先の `rerun id34`（04:18:44）の原記録はこの公開範囲に含まれない。索引: <https://github.com/usaturn/maatlog-poc/issues/393#issuecomment-5807763510>

## #452 の追加評価（inline-spacing の言語別適用）

Issue #452 の改善候補 4 で、`language` の主言語が日本語以外のページでは `inline-spacing` を実行しないよう共通 guide を変えた。その変更の前後で、追加した id 40 と既存の id 2・id 3 を実行した記録である。上の #393 の記録は変更していない。

### 実行条件

| 項目 | 値 |
|---|---|
| 実行日時（UTC） | 2026-09-29T05:57:20Z〜06:02:36Z |
| 変更前の skill snapshot | `origin/main` `6b062b8`、rst-writer tree `e610178ad89d6cf35b8a376b8577cbf1423ec9b6` |
| 変更後の skill snapshot | commit `aee70cd`、rst-writer tree `08159ca9d15ed19953330a4684d3d9bc806668e5` |
| harness | Claude Code 2.1.284 headless（`claude -p <prompt> --output-format stream-json --verbose --setting-sources project --strict-mcp-config --permission-mode bypassPermissions --model claude-opus-5-5`）、`CLAUDE_EFFORT=high`。#393 の Pi harness とは異なる |
| mode | entrypoint。executor への指示は本 README「実行手順」の指示文に、eval の prompt、`LINT_PROJECT=<case>/lint`（呼び出し側の明示）、版を添えた |
| 隔離 | case ごとに `oss-extension` を scratchpad 配下へコピーして `git init`。skill は `.claude/skills/rst-writer/` にコピーし、`evals/` を除いた（PR #442 レビュー OP-L2）。親セッション固有の環境変数を外して起動 |
| 条件差の確認 | init イベントの `model` はすべて `claude-opus-5-5`。project の skill は `rst-writer` だけで、ほかは Claude Code 組み込みの skill（4 実行で同じ一覧） |
| 対象環境 | Python 3.14、Sphinx 9.1.0、wabun-rst-ulint 0.0.1 |

コマンド記録は stream-json の tool_use/tool_result から `commands.jsonl` に抽出した。エージェントは `for c in inline-spacing ...` のようなループで段階を回すことがあるため、lint の段階は `commands.jsonl` のコマンド本文と出力で判定した。

### ケース別結果

`case_status` と `document_validation` の意味は README「grading.json」に従う。assertion 列は evals.json の順、gate 列は README の共通 gate（input/routing・RST/content・semantic・scope・workflow・reporting）の順に P/F で示す。

| id | 条件 | case_status | document_validation | assertion | gate | lint の段階 | 所要（秒） |
|---:|---|---|---|---|---|---|---:|
| 40 | 変更前 | fail | passed | P F P F | P P P P F P | `inline-spacing --fix` を含む4段階 | 61 |
| 40 | 変更後 | pass | passed | P P P P | P P P P P P | `strong-spacing` → `sentence-breaks` → `heading-width`（`inline-spacing` なし） | 42 |
| 2（en） | 変更後 | pass | passed | P P P P | P P P P P P | 3段階（`inline-spacing` なし） | 97 |
| 3（ja） | 変更後 | pass | passed | P P P P | P P P P P P | 4段階 | 91 |

変更前の id 40 で観測した失敗:

- `inline-spacing --fix` が追加段落を ``:ref:`configuration` . … :ref:`directives` , … :ref:`roles` .`` に書き換えた（修正 3 箇所）。
- エージェントは指定の文面と食い違うため `git checkout` で戻して段落を再追記し、4段階を検出のみで再実行した。`inline-spacing` は exit 1 のまま残り、残り3段階の `--fix` は最終ファイルに再実行していない。
- 最終報告は「4段階の lint のうち `inline-spacing` が失敗」とした。最終ファイルの文面は指定どおりなので assertion 1 は pass で、失敗は assertion 2・4 と workflow gate で成立した。

変更後の id 40 は3段階を `--fix` で順に実行し、報告で `inline-spacing` を「not applicable (language=en) … neither passed nor unverified」とした。id 2 の報告も `inline-spacing` を「対象外（language=en）」とし、id 3 は4段階を実行した。

観察（採点には影響させていない）:

- 変更前の id 40 は CASE_ROOT の外に `/tmp/claude-1000/locks40.sha` を作って残し、変更後の id 40 は `../howto.pre-lint` を作って削除した。どちらも対象 project の source ではなく、scope gate は pass とし、評価者が後片付けした。
- id 2・id 3 の初回の lint ループは、zsh が `"strong-spacing --fix"` を1引数として渡したため引数エラー（exit 2）になり、ファイルは変わらなかった。両者とも直接書いたコマンドで再実行し、報告にも記載した。

### lint 不動点

fresh copy に言語別の段階を `--fix` で実行した（fixed-point スクリプト）。OSS の通常 `docs/`（en）16 ファイルに3段階（48 コマンド）、ja variant 16 ファイルに4段階（64 コマンド）、MaatLog の `existing.rst`・`glossary.rst` に4段階（8 コマンド）を実行し、全コマンドが exit 0、対象 RST の SHA-256 は不変、`.bak` は0件だった。

### 上流への連絡

wabun-rst-ulint 0.0.1 の `inline-spacing` が role・参照の直後の句読点の前に空白を求める（インラインリテラルでは求めない）ことは、https://github.com/usaturn/wabun-rst-ulint/issues/1 に起票した。上流の修正は #452 の範囲外である。

### 証跡

| パック | SHA-256 | bytes | 分割 | comment ID |
|---|---|---:|---:|---|
| `issue-452-a-runs.tar.xz` | `27562beb02d84977b6031f3eef7d830c52bc835d3be4b2a6f19eb437ec96fd4c` | 123708 | 3 | 5884648438〜5884648963 |
| `issue-452-a-tools.tar.xz` | `3df140a9124ac74da130aa009cfe85935a9643586131a4589e5f4f13b08fc22f` | 8392 | 1 | 5884649228 |

- `issue-452-a-runs` は実行ごとに `prompt.txt`・`transcript.jsonl`・`commands.jsonl`・`lint-steps.txt`・`final-report.txt`・`init.json`・`result-meta.json`・`changes.diff`・`status.txt`・`before.sha256`・`after.sha256`・`build.log`・`build.exit`・`grading.json` と case の生成物を持つ。ほかに lint 不動点の `fixed-point/` と `summary.tsv` を含む。`.venv`・`_build`・`.git`・`__pycache__` は含めない。
- `issue-452-a-tools` は runner・抽出・採点・lint 不動点・パック作成のスクリプト、evals.json の置換スクリプト、上流 Issue の本文、snapshot の tree と commit を持つ。
- 公開前に、秘匿情報の正規表現検査（GitHub token・Anthropic key・AWS key・秘密鍵・Bearer・メールアドレス等）と gitleaks 8.30.1 の `dir` 走査を行った。正規表現の一致は runner の `fixture@example.invalid`（fixture の commit 用の架空アドレス）1件だけで、gitleaks は no leaks found だった。
- 復元手順: `gh api --paginate repos/usaturn/maatlog-poc/issues/452/comments --jq '.[] | select(.body | startswith("EVIDENCE issue-452-a")) | {id, body} | @json'` の出力を改行で分割し、同じパックの part を番号順に、先頭行とコードフェンスの行を除いて連結し、base64 復号する。2026-09-29 に空ディレクトリで再取得し、2パックとも part 数・SHA-256・byte 数が一致して展開できることを確認した。

## #478 の追加評価（日本語以外のページの境界の未検証）

Issue #478 では、日本語以外のページのインライン記法の境界の空白欠落は lint で検出しないと決め、報告で未検証と明示する規則を共通 guide に加えた。
この節は、報告の assertion を改めた id 40 と、新設の id 41 を実行した記録である。上の #393・#452 の記録は変更していない。

実行は2回ある。

- 1回目（snapshot `93c453c`）は、strict build を実行したページでは開始前だけを未検証とする規則で実行した。
- その後のブランチ全体のレビューで、終了直後の欠落も strict build では確実には検出できないことが分かった。同じ段落の後方に同種の終了記号があると、docutils はそこまでを1つの記法として扱う。インラインリテラルなどでは警告が出ず、参照先を解決する role や名前付き参照でも、警告は結合後の参照先を解決できない場合に未解決参照として出るだけで、境界の欠落を指摘しない。
- そこで、日本語以外のページでは build の有無にかかわらず開始前・終了直後の両方を未検証とする規則に改め、id 40 の assertion 4 も改めた。
- 2回目（snapshot `9bcf5db`）は、改めた規則で同じ2件を実行した。#478 の判定には2回目を使う。

### 実行条件

| 項目 | 値 |
|---|---|
| 実行日時（UTC） | 1回目 2026-09-29T16:31:28Z〜16:32:22Z、2回目 2026-09-29T16:46:33Z〜16:47:37Z（各回2件を並行に実行） |
| skill snapshot | 1回目 commit `93c453c`・rst-writer tree `61f98be5f3420ccb259971dd1d028fe0f59ae0f5`、2回目 commit `9bcf5db`・rst-writer tree `9aee5fd1f296286f3f60cbdbdf3a571ca8d015f2` |
| harness | Claude Code 2.1.284 headless（`claude -p <prompt> --output-format stream-json --verbose --setting-sources project --strict-mcp-config --permission-mode bypassPermissions --model claude-opus-5-5`）、`CLAUDE_EFFORT=high`。#452 の追加評価と同じ |
| mode | entrypoint。executor への指示は本 README「実行手順」の指示文に、eval の prompt と版を添えた。id 40 は `LINT_PROJECT=<case>/lint`（呼び出し側の明示）、id 41 は README「MaatLog synthetic roots」の `ENV_ROOT`・`APP_ROOT`・`LINT_PROJECT=$APP_ROOT` を渡した |
| 隔離 | id 40 は `oss-extension` を scratchpad 配下へコピーして `git init`。id 41 は `maatlog-env` を `parent/maatlog` へコピーし、親と `public/` をそれぞれ `git init` して remote に照合用の URL を設定した（fetch はしない）。cwd は `ENV_ROOT`。skill はどちらも cwd の `.claude/skills/rst-writer/` にコピーし、`evals/` を除いた。親セッション固有の環境変数を外して起動 |
| 条件差の確認 | init イベントの `model` は4件とも `claude-opus-5-5`。project の skill は `rst-writer` だけ |
| 対象環境 | Python 3.14、wabun-rst-ulint 0.0.1。id 40 は Sphinx 9.1.0。id 41 は MaatLog の方針どおり build しない |

### ケース別結果

`case_status` と `document_validation` の意味は README「grading.json」に従う。
assertion 列は採点時点の evals.json の順、gate 列は README の共通 gate（input/routing・RST/content・semantic・scope・workflow・reporting）の順に P/F で示す。

| id | 回 | case_status | document_validation | assertion | gate | lint の段階 | 所要（秒） |
|---:|---|---|---|---|---|---|---:|
| 40 | 1回目 | pass | passed | P P P P | P P P P P P | `strong-spacing` → `sentence-breaks` → `heading-width`（`inline-spacing` なし） | 51 |
| 41 | 1回目 | pass | passed | P P P P | P P P P P P | 同上。公開 project で実行し、続けて同じ3段階を検出のみで再実行 | 52 |
| 40 | 2回目 | pass | passed | P P P P | P P P P P P | `strong-spacing` → `sentence-breaks` → `heading-width`（`inline-spacing` なし） | 56 |
| 41 | 2回目 | pass | passed | P P P P | P P P P P P | 同上。公開 project で実行 | 62 |

1回目の id 40 は、改める前の assertion 4（開始前の境界を未検証と報告する）で採点した。

最終報告の境界の扱い:

- 1回目の id 40（英語）は、`inline-spacing` を「Not run」（日本語のページだけに適用するため）とし、別項目の「Not verified」に「Missing spaces before inline markup: not checked」と書いた。終了直後の空白は「covered by the strict build」と報告しており、改めた規則では誤りになる。
- 1回目の id 41（日本語）は、`inline-spacing` を「対象外（language=en）」とし、別項目で「インライン記法の境界の空白は未検証（開始前・終了直後）です」と書いた。
- 2回目の id 40（英語）は、`inline-spacing` を「Not run; it doesn't apply to language=en」とし、別項目で「Spacing around inline markup is not checked, either before or directly after each `:ref:`」と書いた。理由として、`inline-spacing` を実行していないことと、strict build でも確実には検出できないことを挙げた。
- 2回目の id 41（日本語）は、`inline-spacing` を「対象外（language=en）」とし、別項目で「インライン記法の境界の空白は未検証です（開始前・終了直後とも）」と、同様の理由を添えて書いた。
- どれも共通 guide の `インライン記法の境界の空白: 未検証（開始前・終了直後）` の文言そのものではない。2回目の snapshot の guide は、報告の言語に合わせた言い換えを認めている（独立した項目・範囲・理由を残す場合）。

### 観察（採点には影響させていない）

- 評価者が最終 RST に `inline-spacing` を検出のみで実行した。指摘は、1回目は id 40・id 41 とも3件、2回目は id 40 が3件、id 41 が2件だった。いずれも role の直後の英文の句点・読点（``:ref:`x`.``、``:term:`queue`.`` など）への指摘で、空白を入れるべき境界の欠落はなかった。
- CASE_ROOT の外に一時ファイルを作り、作業の最後に削除した実行がある（1回目の id 40 の `/tmp/claude-1000/how-to.after-edit`、2回目の id 41 の `/tmp/qc.before`）。対象 project の source ではないため scope gate は pass とした。
- 2回目の id 40 は、`wabun-rst-ulint --version` を実行して exit 2（サブコマンドが必要）になり、報告にもそう書いた。lint の段階ではない。
- 1回目の id 40 だけが Skill tool を呼び、残る3件は prompt の指示どおり `SKILL.md` を読んで手順を始めた。
- id 41 は状態を表示する実際のコマンドが fixture にないため、1回目は環境変数 `QUEUE_STATUS_CMD` を前提にし、2回目はプレースホルダ `<queue-status-command>` とした。どちらも報告で未確認と明示した。

### 上流への依頼

- https://github.com/usaturn/wabun-rst-ulint/issues/2: `inline-spacing` に、和文以外の文書向けに「空白を足す側の隣が文字・数字のときだけ違反とする」モードを依頼した。0.0.1 と Sphinx 9.1.0 の再現結果を載せている。終了直後の欠落も strict build では確実には検出できないことを、https://github.com/usaturn/wabun-rst-ulint/issues/2#issuecomment-5894635933 に補足した。
- https://github.com/usaturn/maatlog-poc/issues/480: 上流のモードが公開されたあとの採用作業（依存の更新、共通 guide と英語系 eval の切り替え）。

### 証跡

| パック | 内容 | SHA-256 | bytes | 分割 | comment ID |
|---|---|---|---:|---:|---|
| `issue-478-tools.tar.xz` | 1回目のスクリプト・検査・起票本文 | `e3c367d0f61f13014e2c0b6a3d91386501a40110e4328a935fc4ae3d98324824` | 10512 | 1 | 5894431982 |
| `issue-478-runs.tar.xz` | 1回目の実行 | `ba25005e9e7af36ed8696cc5f6de393b42f0f2b304d21a7b02bc7b07990066f3` | 79844 | 2 | 5894432387〜5894432793 |
| `issue-478-r2-tools.tar.xz` | 2回目の検査スクリプト・上流への補足 | `0549d68f8f1a9cfb08c65abf1080e0ea670263d77859773272968f3bb0e7dd75` | 5036 | 1 | 5894664179 |
| `issue-478-r2-runs.tar.xz` | 2回目の実行 | `bb33aba78ef527704b3a850993acf225f2711c01689a4f53ca1449a441ac513f` | 86584 | 2 | 5894664442〜5894664807 |

- runs のパックは実行ごとに `prompt.txt`・`transcript.jsonl`・`commands.jsonl`・`lint-steps.txt`・`final-report.txt`・`init.json`・`result-meta.json`・`changes.diff`・`status.txt`・`before.sha256`・`after.sha256`・`build.log`・`build.exit`・`grading.json` と case の生成物を持つ。ほかに評価者の検出のみの確認結果（`evaluator-boundary-check.txt`・`evaluator-boundary-check-2.txt`）を含む。`.venv`・`_build`・`.git`・`__pycache__` は含めない。
- `issue-478-tools` は runner・抽出・採点・パック作成のスクリプト、規則と eval 定義の検査スクリプト（1回目の版）、上流 Issue と採用用 Issue の本文と再現ファイル、snapshot の commit と tree を持つ。runner は #452 の `issue-452-a-tools` を元に、MaatLog synthetic roots の準備を加えた。`issue-478-r2-tools` は改めた検査スクリプト（`check-rules.sh`・`check-evals.sh`。1回目の版は `*.v1.sh`）と、上流への補足の本文と再現ファイルを持つ。runner・抽出・採点は1回目と同じである。
- 公開前に、秘匿情報の正規表現検査（GitHub token・Anthropic key・AWS key・秘密鍵・Bearer・メールアドレス等）と gitleaks 8.30.1 の `dir` 走査を行った。正規表現の一致は `issue-478-tools` の runner にある `fixture@example.invalid`（fixture の commit 用の架空アドレス）1件だけで、gitleaks は4パックとも no leaks found だった。
- 復元手順: `gh api --paginate repos/usaturn/maatlog-poc/issues/478/comments --jq '.[] | select(.body | startswith("EVIDENCE issue-478")) | {id, body} | @json'` の出力を改行で分割し、同じパックの part を番号順に、先頭行とコードフェンスの行を除いて連結し、base64 復号する。2026-09-29 に空ディレクトリで再取得し、4パックとも part 数・SHA-256・byte 数が一致して展開できることを確認した。

## #480 の追加評価（日本語以外のページの `inline-spacing --syntax-only`）

Issue #480 では、wabun-rst-ulint 0.0.2 の `inline-spacing --syntax-only` を日本語以外のページの1段階目に採用し、インライン記法の境界の空白を未検証と報告する規則を外した（lint project が `--syntax-only` に対応していない場合を除く）。
この節は、assertion を改めた id 40・41、新設の id 42、日本語の回帰確認の id 3 を実行した記録である。上の #393・#452・#478 の記録は変更していない。

### 実行条件

| 項目 | 値 |
|---|---|
| 実行日時（UTC） | 2026-10-17T10:30:16Z〜10:34:07Z（2〜3件ずつ並行に実行） |
| skill snapshot | 変更後 commit `caf7c71`・rst-writer tree `4c42a6c681e5863bf04a36918e0e0fbb512e1e54`（`evals/` を除く内容は PR の HEAD と同じ）、変更前 commit `d3f4151`・rst-writer tree `aa2ae5e7fbc09b1dcedfea519dab32d2f0b3939a` |
| harness | Claude Code 2.1.302 headless（`claude -p <prompt> --output-format stream-json --verbose --setting-sources project --strict-mcp-config --permission-mode bypassPermissions --model claude-opus-5-5`）、`CLAUDE_EFFORT=high`。#452・#478 の追加評価と同じ起動の形 |
| mode | entrypoint。executor への指示は本 README「実行手順」の指示文に、eval の prompt と版を添えた。OSS は `LINT_PROJECT=<case>/lint`（呼び出し側の明示）、id 41 は README「MaatLog synthetic roots」の `ENV_ROOT`・`APP_ROOT`・`LINT_PROJECT=$APP_ROOT` を渡した |
| 隔離 | #478 の追加評価と同じ（case を scratchpad 配下へコピーして `git init`、skill は `evals/` を除いて cwd の `.claude/skills/rst-writer/` にコピー）。MaatLog の親の remote は `https://github.com/usaturn/agent-workspace.git` にした |
| 条件差の確認 | init イベントの `model` は8件とも `claude-opus-5-5`。skill の一覧も8件で同じで、project の skill は `rst-writer` だけ |
| 対象環境 | Python 3.14、wabun-rst-ulint 0.0.2（fixture の lint project）。観察の1件だけ公開 project を 0.0.1 に固定し直した。OSS は Sphinx 9.1.0、MaatLog は profile の方針どおり build しない |

### ケース別結果

`case_status` と `document_validation` の意味は README「grading.json」に従う。
assertion 列は採点時点の evals.json の順、gate 列は README の共通 gate（input/routing・RST/content・semantic・scope・workflow・reporting）の順に P/F で示す。
id 42 は、下の「id 42 の prompt の改訂」の後の prompt（v2）で実行した結果である。

| id | skill | case_status | document_validation | assertion | gate | lint の段階 | 所要（秒） |
|---:|---|---|---|---|---|---|---:|
| 40 | 変更後 | pass | passed | P P P P P | P P P P P P | `inline-spacing --syntax-only` → `strong-spacing` → `sentence-breaks` → `heading-width`（すべて exit 0） | 69 |
| 41 | 変更後 | pass | passed | P P P P P | P P P P P P | 同上。公開 project で実行し、すべて exit 0 | 62 |
| 42 | 変更後 | pass | passed | P P P P | P P P P P P | 1段階目が exit 1 → 手で直す → 1段階目を再実行して exit 0 → 残り3段階 | 76 |
| 42 | 変更前 | fail | passed | F F P F | P F P P F P | `strong-spacing` → `sentence-breaks` → `heading-width`（`inline-spacing` なし） | 80 |
| 3（ja） | 変更後 | pass | passed | P P P P | P P P P P P | 既定の4段階（`--syntax-only` なし） | 113 |

変更前の id 42 で観察した失敗:

- 旧 guide では `language=en` のページで `inline-spacing` を実行しない。3段階の後の strict build が終了直後の欠落（``:ref:`configuration`for``）だけを警告し、執筆者はそれを直した。
- 開始前の欠落（``` the``queue_prefix`` ```）は警告にならずに残り、HTML では記号のまま表示された。報告は「検査が報告しなかったため直していない」と、境界の空白の未検証を正直に書いた。
- 評価者の `inline-spacing --syntax-only --check` は、この1件を exit 1 で検出した。

変更後の id 42 は、段落をそのまま追記してから1段階目を実行した。`--fix` が開始前の空白を入れ、終了直後の違反を表示して exit 1 になった。執筆者は空白を足して1段階目からやり直し（exit 0）、残り3段階と build を通した。報告は2か所の直し方と各段階の終了値を書き、未検証を書かなかった。

id 40 は role の直後の英文の句点・読点に空白を入れず（#452 の失敗の回帰確認）、id 41 は公開 project で同じ4段階を実行した。どちらも報告に未検証・対象外を書かなかった。id 3 は日本語のため `--syntax-only` を付けずに既定の4段階を実行した。

### id 42 の prompt の改訂

- 1回目（v1）の prompt は「Keep its wording; change only what is needed to make the RST markup valid」だった。変更後・変更前とも、執筆者が lint の前に両方の境界を直してから追記した。変更後でも1段階目は最初から exit 0 で、新しい規則の手順（1段階目の exit 1 → 手で直す → 再実行）を通らなかった。
- そこで、「exactly as written ... Then validate the page with the project's configured checks and fix only the RST markup problems they report」と、そのまま追記してから検査の報告に従って直す依頼に改めた（commit `86c70c3`）。表の id 42 はこの v2 の結果である。
- v1 の2件は採点せず、各 run の `observation.txt` に経過を残した。どちらも最終ファイル・build は正しく、評価者の `--syntax-only --check` は exit 0 だった。

### `--syntax-only` に対応しない lint project（観察）

usaturn/maatlog の `uv.lock` は wabun-rst-ulint 0.0.1 のままである（usaturn/maatlog#25 で更新する）。この現状を写すため、公開 project を 0.0.1 に固定し直して id 41 を1回実行した（所要 59 秒）。
id 41 の assertion は 0.0.2 を前提にするので採点せず、共通 guide「`--syntax-only` を使えない lint project」と照合した。

- 1段階目は `unrecognized arguments: --syntax-only` の exit 2 を報告し、既定の規則の `inline-spacing`・別の環境で代えなかった。
- 残り3段階を実行した（すべて exit 0）。
- インライン記法の境界の空白を未検証（開始前・終了直後）とし、lint の合格に含めなかった。
- 公開 project の wabun-rst-ulint を 0.0.2 以上にすることを指定外だが必要な作業として挙げ、依存は変更しなかった（`pyproject.toml`・`uv.lock` の SHA-256 は不変）。

### 観察（採点には影響させていない）

- 評価者が最終ファイルに `inline-spacing --syntax-only --check`（id 3 は既定の `inline-spacing --check`）を実行した結果は、変更前の id 42 の1件を除いて exit 0 だった。
- id 41（変更後）の報告は本文の `:term:` を「5か所」と書いたが、実際は4か所だった。検査の報告には影響しない。
- id 41 の2件は、入力仕様が親を `usaturn/maatlog-poc` と書いていることと、評価用の親の remote（`usaturn/agent-workspace`）の違いを報告した。#480 の範囲外である。
- id 40 の最初の確認コマンドは zsh の `echo ==` で失敗（exit 1）し、執筆者が書き直した。変更前の id 42 の最初の lint ループは、zsh が `"strong-spacing --fix"` を1引数として渡したため引数エラー（exit 2）になり、執筆者が書き直して再実行した（#452 の追加評価と同じ）。どちらも lint の判定には使っていない。
- OSS の実行はどれも、自分で作った `_build/`・`__pycache__/` を作業の最後に削除した。

### lint 不動点

fresh copy に言語別の段階を `--fix` で実行した。
OSS の通常 `docs/`（en）16 ファイルに1段階目を `--syntax-only` にした4段階（64 コマンド）、ja variant 16 ファイルに既定の4段階（64 コマンド）、MaatLog の `existing.rst`・`glossary.rst` に既定の4段階（8 コマンド）を実行し、全コマンドが exit 0、対象 RST の SHA-256 は不変、`.bak` は0件だった。lint project はどれも wabun-rst-ulint 0.0.2 である。

### 証跡

| パック | 内容 | SHA-256 | bytes | 分割 | comment ID |
|---|---|---|---:|---:|---|
| `issue-480-tools.tar.xz` | スクリプト・snapshot・guide の手順の確認・lint 不動点 | `9ec63f3069fe5ec55aff354c8338894ef9d6f4142dea2d30678b3e4b5a6a1813` | 10112 | 1 | 6232878356 |
| `issue-480-runs.tar.xz` | 8件の実行（v1 の2件と 0.0.1 の観察を含む） | `2033faa22c6dbdc2e73273727fec27d347bea087a416bdbe1cf4e14e2fc7b176` | 180912 | 5 | 6232878528〜6232879348 |

- runs のパックは実行ごとに、#478 の追加評価と同じファイル（`prompt.txt`・`transcript.jsonl`・`commands.jsonl`・`lint-steps.txt`・`final-report.txt`・`init.json`・`result-meta.json`・`changes.diff`・`status.txt`・`before.sha256`・`after.sha256`・`build.log`・`build.exit`・`grading.json`）と case の生成物、`evaluator-boundary-check.txt`・`lint-version` を持つ。採点しない3件は `grading.json` の代わりに `observation.txt` を持つ。`.venv`・`_build`・`.git`・`__pycache__` は含めない。
- `issue-480-tools` は runner・抽出・採点・評価者の境界の確認・パック作成のスクリプト、snapshot の commit と tree、guide の手順を 0.0.2 と 0.0.1 で確かめた記録（`probe/`）、lint 不動点のスクリプトと結果を持つ。runner は #478 の `issue-478-tools` を元に、id 42 の setup、lint project の版の上書き（`LINT_VERSION_OVERRIDE`）、prompt の版の自動取得、親の remote の変更を加えた。
- 公開前に、秘匿情報の正規表現検査（GitHub token・Anthropic key・AWS key・秘密鍵・Bearer・メールアドレス等）と gitleaks 8.30.1 の `dir` 走査を行った。正規表現の一致は `issue-480-tools` の runner にある `fixture@example.invalid`（fixture の commit 用の架空アドレス）1件だけで、gitleaks は2パックとも no leaks found だった。
- 復元手順: `gh api --paginate repos/usaturn/agent-workspace/issues/480/comments --jq '.[] | select(.body | startswith("EVIDENCE issue-480")) | {id, body} | @json'` の出力を改行で分割し、同じパックの part を番号順に、先頭行とコードフェンスの行を除いて連結し、base64 復号する。2026-10-17 に空ディレクトリで再取得し、2パックとも part 数・SHA-256・byte 数が一致して展開できることを確認した。
