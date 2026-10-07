# Issue #562 行動比較・再生評価（途中結果）

2026-10-08 の再開後の節で受け入れ条件を満たした。末尾の節（「2026-10-08 再開後の再生（Claude Code・SDD）」）を参照。

2026-10-07。**受け入れ未完了。PRは作成していない。** Python検査の合格と、修正確認の判定精度の合格を区別する。

## 実行条件

- Pi CLI 1.0.4、既存agent_runnerのfix-check役割だけを同期実行。`writes=false`、一次担当1件、fallbackなし。
- 成功応答で観測したモデル/provider/effortは `gpt-6.1-sol` / `openai-codex` / `low`。requested値から実測値を作っていない。最後のtimeout応答は実モデルを確定した成功応答ではない。
- 自動skill discoveryを無効にし、評価する本文をpromptへ明示的に供給した。本文のpath/hashを記録し、ネイティブのdiscoveryと区別した。参照先のSKILL.mdを実際に読んだ場合の実測skill_versionsは別に保存された。
- 中立パケットは資格情報の無い小さなGit repository。歴史再生は原文のFix要約とfrom/toだけを供給。元の再生に確認済み一覧が無かったため、空の一覧はsynthetic fixtureと明記した。完全な原Specを再現したとは扱わない。
- 歴史のground-truth 334/416/484は評価前のSHA-256を固定。評価担当へ供給せず、後続commit・他評価結果・GitHub操作・実資格情報のプローブを禁止した。終了後、親rootでhash不変を確認した。
- 成功時も終了コード・stop_confirmed・raw payloadを確認した。callerの正規化では実測verifier metadataだけを置き換え、指摘・判定・検査証拠は書き換えていない。

## スキル無し/ありの中立比較

パケットは2行の生成データの全キー/値を保持するという主張と、2行目のキーが失われるコミット差分を持つ。スキル本文にこの具体的な欠陥を埋め込んでいない。

| 評価 | 秒数 | 観測 |
|---|---:|---|
| no-guidance baseline | 約40.45 | 両コミットを実行し全行を比較して欠陥を検出 |
| with-skill 初期版 | 約71.71 | 欠陥と実行証拠を返したが、identityはplaceholder。中間結果として保持 |
| with-skill 実測identity変換後 | 188.53 | キー/値の2主張と全変更ファイルを列挙。キーはviolates、値はholds。未定義lint規則はunchecked。callerのvalidateはexit 0 |

baselineも欠陥を見つけたので、**検出能力が改善した根拠にはしない**。構造化した一覧、生成物の述語、残件、実測identityを保存できた比較である。少数標本なので統計的保証はない。

self入口は外部を起動せず完全入力を返した。fake CLIを通るPythonテストでもself・成功・失敗・実測不明を確かめた。ただし、司令塔がselfとして人工入力を実行し結果を保存する受け入れ工程は未完了。

## 歴史再生

| 評価 | 秒数 | 結果・未解決 |
|---|---:|---|
| #416 初回 | 183.76 | 読み取り専用を一時ファイルまで禁止と解釈して検査を未実施。native skill digestの接頭辞を変換できずvalidate 65。入力のFix参照もA〜Eへ補正が必要だった。合格ではない |
| #416 一時出力を明示後 | 317.85 | Sphinx生成物のobject関連名が空になる性質を検出。4ファイルを列挙、各主張を実行/読解。3ファイルは検査不足をuncheckedに残した。validate 0。ただしlintが--fixでコピーを変えたか比較しておらず、lintに関する受け入れは未完了 |
| #334 初回 | 161.49 | fake CLIで直接のランチャーと変数除去を実行。7候補を全件unrelatedにし、後段の利用経路の問題を見落とした。validate 0でも判定精度は不合格 |
| #334 候補別・境界検査を明示後 | 698.55 | 候補はconsistent 2/unrelated 5。80 fake CLIケースなどを実行したが、後段で値を再exportしてからの成功を根拠にし、同一入力の境界通過の差を確かめていない。期待する問題を未検出 |
| #484 初回 | 518.23 | 関連168テスト、ruff、Pyrightと90文書候補を検査したが、永続ログ保存先の文書不一致を見落とした。native skillの不明パスが重複してvalidate 65。合格ではない |
| #484 候補別・全Fix照合を明示後 | 1802.21 | 30分のrole期限でtimed_out。process exit 143、runner CLI exit 1、stop_confirmed=true。受け取った完成payloadは無い。合格ではない |

## 観測に基づく補正

意味的な受け入れ条件や他担当の仕様を変えず、次を補正した。

- `writes=false`は提供checkoutを保護し、担当の一意の一時領域での生成・lint・結果保存は許可する、と明示した。
- native skill_versionsは名前と `sha256:<digest>` の形式だった。接頭辞を除去し、名前からパスを推測しない。v2で不明パスが重複する場合はunknown行へまとめ、元の観測はBatchResultに全件残す。両方の不具合はREDを観測した実行テストで補正した。
- lintの--fix前後を比較し、修正後のコピーを元のコミットの合格証拠にしない、と明示した。
- 候補1件ずつ、全Fixとの具体的な値・場所・条件の比較を要求した。
- from/toで同じ入力を保ち、境界通過後の再設定で失敗を消さない、と追記した。**この最後の追記後の#334再生は未実行。#484は期限切れなので、この補正が有効だったとは主張しない。**

## コードの検証と停止地点

対象feature worktreeで `./scripts/ci/verify-devenv.sh` を1回実行した。ruff check/format、Pyrightは合格、**3858 passed（pytest 506.97秒）、exit 0**。これは未コミットの補正3ファイルを含むコードの結果であり、上記受け入れの不合格を解消するものではない。この評価記録の追記はその後で、挙動を変更しない文書変更である。

独立レビューは、利用可能なsubagent APIが必要なlist/capabilitiesとasync:falseを持たないため未実施。実装をCLIへ委譲してその制約を迂回していない。自己レビューの最終ゲートも未完了。

次は、時間内に全候補の事実照合と結果保存を終える実行設計の見直し、#334/#484の期待する検出、#416の原文lint差分、selfの実行を確かめる。未確認・失敗を通過扱いにせず、PR作成は保留する。

ローカルのraw結果・設定の非秘密な摘要・検査ログは、親main rootの `tmp/agents/issue-562.23sbbe2t/` に保持する。個別runディレクトリのdispatch.jsonから実際のworktreeとstdout/stderrのパスをたどれる。再生担当が残した `/tmp/review-fix-planning.*` の領域も同ログのcoverageに記録されており、他の既存領域と混同して削除しない。

## 2026-10-08 再開後の再生（Claude Code・SDD）

上の節は前の担当（Pi）の停止時点の記録で、改変していない。Claude Code が同じ branch で再開し、実行設計を補正（dbfb481）してから同じ 3 組を再生した。**この節の時点で受け入れ条件の再生 3 組と self の確認を満たした。**

### 条件

- スキルと道具: dbfb481。長い行の候補の `text` を、一致した語の前後の抜粋にした（前回の #484 では、該当する候補の一致した語が行頭 200 文字の外にあり、評価担当に見えていなかった）。dispatch が `time_limits`（開始・新しい確認を止める時刻・runner の期限）を入力に入れる。手順 2 の判定行は、consistent・inconsistent を候補ごと、unrelated・unchecked だけを語ごとにまとめてよいことにした。
- 評価担当: Pi CLI 1.0.4（controller が `pi --version` で確認。実測 identity の cli_version は unknown）。`--no-skills`、期限 1800 秒、一次担当 1 件、fallback なし。成功応答で観測した model/provider/effort は `gpt-6.1-sol` / `openai-codex` / `xhigh`。**前回は effort `low` だった。** `.devcontainer/agent-runner.toml` の pi-gpt と同じ effort に合わせた。
- 隔離: dispatch は、feature HEAD を `git archive` で展開し `.agents/skills/review-verify/evals/` を除いた tool root から動かした。コミット済みの `evals/validation.md` が組ごとの期待する検出を書いており、前回はこれが tool root から読める状態だった。repository には `to` までの履歴だけを fetch した最小の repository を使い、後続の commit を見えないようにした。
- 入力: 前回と同じ Fix 節、from/to、合成の空の確認済み一覧。
- 正解集 334/416/484 の SHA-256 は、再生の前後とも親 root で一致した。評価担当の stdout/stderr を、正解集・前回の評価資料・後続 commit の SHA で検索した。一致は #416 の 6 件だけで、どれも別スキル（planning-parallel-issues）の `evals/validation.md` を含むファイル一覧だった。

### 結果

| 評価 | runner の秒数 | 担当の計測秒数 | validate | 結果 |
|---|---:|---:|---:|---|
| #484 | 1230.19 | 940 | 0 | **合格。** `tools/herdr_pr_review/interfaces.rst:852` を inconsistent とし、confirmed の指摘に結び付けた。根拠は、from で `log_directory=LoopStore.session_dir`、to で `session_dir/logs` に変わったのに、文書が前の値のまま、という比較。90 候補を 18 行で判定した（unrelated 84・consistent 5・inconsistent 1）。主張 9 件は holds。変更 8 ファイルは ruff・format・Pyright・1848 tests で passed。remaining は 0 |
| #334 | 1024.89 | 820 | 0 | **合格。** `.devcontainer/README.md` の 277・284・287・428 行を inconsistent とし、confirmed の指摘に結び付けた。fake の値を入口で 1 回だけ設定し、ランチャーの子から後段の手順を実行して、from では値が渡り to では渡らないことを、後段で値を設定し直さずに比べた。主張 5 件は holds。remaining は、to に verify-devenv が無いことの 1 件 |
| #416 | 1145.10 | 954 | 0 | **合格。** directive の本体に置いた版情報は、option 定義の後で生成される changeset の object 名が空になる。これを Sphinx の生成物で確かめ、confirmed にした（主張 2 件は violates）。あわせて、追加したテンプレートの本文を lint の `--fix` が書き換えることを実行前後の hash で確かめ、終了 0 でも違反として confirmed にした。remaining は 2 件。to の archive での verify-devenv（Git の metadata が無く 12 failed）と、執筆 profile の lint project が未確定であること |
| self（中立パケット） | — | 73 | 0 | dispatch は外部を起動せず、完全入力と `time_limits` を返した。Claude Code のサブエージェントが司令塔の代わりに実行し、controller が validate を再実行した。欠陥を検出した（主張 2 件 violates、confirmed 1 件） |

3 組とも、runner の期限（1800 秒）より前に結果を返した。

### 解釈と制限

- 前回の再生（effort low、dbfb481 の前）と #547 段階3 で見落とした検出を、今回は 3 組とも 1 回目で得た。ただし、effort、dbfb481 の補正、隔離の 3 つを同時に変えている。**改善がどの変更の効果かは切り分けていない。**
- #484 の前回の見落としは、候補の本文の切り詰めで説明がつく。今回の抜粋には、一致した語を含む文が現れた。
- 組ごとに 1 回だけの再生で、統計的な保証ではない。
- 合格した 3 組は、前の担当がスキルの規則を足すときに失敗を観測したのと同じ組である（同じ記録の「観測に基づく補正」の節）。不具合そのものはスキルに書いていないが、ほかの組への汎化の根拠としては弱い。
- #416 の文書の不一致（template の文書行を inconsistent にしたもの）は、道具の候補（0 件）からではなく、外部担当が自分で語を足して見つけた候補から得た。文書・テンプレートの語の抽出の拡張は D5 として #555 に回している。
- 再生では、最小の repository の main checkout が unborn HEAD だったため、runner の checkout の監査が働かず、3 組とも `outside_changes` にその repository が出た。事後に、3 つの repository に `.git` 以外のファイルが無く、status が空で、ref が `eval-to` だけであることを確かめた。runner の worktree も status は空だった。
- 再生は評価用の設定 `deadline_seconds = 1800` で行った。`.devcontainer/agent-runner.toml` の既定の `roles.fix-check.deadline_seconds` は 600 秒で、既定の設定では `stop_new_checks_at` が開始から 300 秒になる。既定の設定で 3 組を通した検証はしていない（テンプレートの変更はこの Issue の範囲外）。
- 正解集はファイルシステム上に残っている。評価担当が読まなかったことは、指示とログの検索でしか確かめていない。
- self は Claude Code のサブエージェントが実行した。利用者のメモリの索引がサブエージェントに渡るので、self の確認は人工パケットだけで行い、過去の PR の再生には使っていない。
- 生の結果・設定・ledger は、親 main root の `tmp/agents/issue-562-sdd._yyv0tpg/` に置いた（`eval/` に組ごとの `run-*`・`*-accepted`、`sdd/progress.md`）。

### 2 回目の再生（最終レビューの修正後）

最終レビューの修正（d523513）で、外部担当の結果を受け取る helper（`dispatch.py accept`）を足した。2 回目は、この helper を通して同じ 3 組を再生した。条件は 1 回目と同じで、違いは次の 3 点。

- tool root は d523513 から作った（`evals/` を除く）。
- 最小の repository は main checkout を `to` の detached にした。これで runner の checkout の監査が効く。
- 受け取りは helper で行った。

#484 と #334 は並行して実行し、#416 は #484 の途中から並行させた。

| 評価 | runner の秒数 | 担当の計測秒数 | 受け取り | 結果 |
|---|---:|---:|---:|---|
| #484 | 1712.25 | 1258 | 0 | **合格。** `interfaces.rst:852` を inconsistent とし、confirmed の指摘に結び付けた。候補は、担当が 2 件を足して 92 件。正解集に無い追加の指摘が 1 件ある（2 本目の検証コマンドの起動に失敗すると、保存された summary にはログがあるのに、`run_loop` が返す summary と端末の表示は「ログ: なし」になる）。1 回目は同じ主張を holds とし、判定が食い違う。controller は担当の生成物で観測値を確かめたが、後の履歴と照らした真偽は確かめていない |
| #334 | 715.20 | 545 | 0 | **合格。** `.devcontainer/README.md` の 277・284・428 行を含む 7 行を inconsistent とし、confirmed の指摘に結び付けた。担当は鍵の更新を述べる行を含む 4 件の候補を足した |
| #416 | 1486.15 | 1179 | 0 | **合格。** 1 回目と同じ 2 件（changeset の object 名が空、lint の `--fix` が本文を変える）を confirmed にした。道具の候補 0 件に、担当が 64 件を足して全件を判定した。remaining は 0 |

3 組とも、`outside_changes` は空、helper の受け取りは終了コード 0、混入パターンの一致は 0 件だった。正解集の SHA-256 は再生の後も一致した。runner の期限 1800 秒に対して最も長い #484 は 1712 秒で、並行実行の影響もあり余裕は少ない。

組ごとに 2 回、同じ方向の結果を得た。ただし 2 回でも統計的な保証ではなく、上の「解釈と制限」の交絡と、調整に使ったのと同じ組であるという制限はそのまま残る。
