# 統合評価の実測記録（Issue #379）

[integration.json](integration.json) の9ケースを headless Claude Code で実行した結果を記録する。
未実行・失敗・未確認は成功と併記しない。
fixture・生成物・ログはリポジトリに置かず、[証跡パック一覧](#7-証跡パック一覧) の #379 コメントから復元できる。

## 1. 実行条件

| 項目 | 値 |
|---|---|
| 実行日時（UTC） | 2026-09-26T06:41:21Z〜06:58:16Z |
| 基準 | `origin/main` `e4fe623cb0676092c7ceb90561f6b4b5a3b2dc69`、branch `feat/issue-379-python-extension-docs-d` |
| python-extension-docs の tree | run1: `8c1847d1a20ff28276785e63271cb3ebf56d3d79`（commit `c53eb39`、SKILL.md blob `d045f34b`）／run2: `396acbd5ee9285dfd4250b609331f6c790b83cda`（commit `08fb462`、SKILL.md blob `626965b7`） |
| rst-writer の tree | `b7dd1f1a3d2606169ce774bf594ec43fc34bb916`（基準 SHA と同一。全ケース共通） |
| harness | Claude Code 2.1.283、model `claude-opus-5-5`、`claude -p <prompt> --output-format stream-json --verbose --setting-sources project --strict-mcp-config --permission-mode bypassPermissions` |
| 隔離 | cwd は worktree 外の scratchpad 配下に fixture をコピーしたディレクトリ。親 Claude Code セッション固有の環境変数（`CLAUDECODE`・`CLAUDE_CODE_SESSION_ID`・messaging socket/token 等）を外して起動。`CLAUDE_EFFORT=high` は全条件共通 |
| 条件差の確認 | init イベントの `plugins`（builtin の agents-md・telemetry だけ）・`mcp_servers`（空）・`model`・`tools`・`agents` が baseline と with-skill で一致し、`skills` の差は `python-extension-docs` だけ |
| 対象環境 | Python 3.14.4、uv 0.12.18、Sphinx 9.1.0、wabun-rst-ulint 0.0.1、myst-parser 5.1.0（myst fixture のみ） |
| fixture の初期状態 | `docs/conf.py`（`extensions = []`、`needs_sphinx = "9.1"`）だけで本文 RST なし。medium の `make docs` は master document 不在で exit 2（RED） |

run1 と run2 の skill tree の差分は、SKILL.md の description と `evals/integration.json` の id4（`expected_output` と assertion 2 の採点基準）の2ファイルである（`git diff --stat c53eb39 08fb462`）。id0〜3・id5 は run1、id4・id6・id7・id8 は run2 の SKILL.md で実行した。run1 の id6〜8 も保存している（id4 run1 は判定だけを記録。[§8](#8-失敗未確認観測事項所要時間)）。本記録の commit 後に、integration.json の先頭 description（fixture の説明）と id4 assertion 2 の第一分岐（明示値だけを使う限定）の文言を修正した。prompt・fixture・他の assertion は変えておらず、記録済みの id4 はいずれも明示値を求めて停止した側で pass しているため、§2 の判定は変わらない。

## 2. ケース別結果

`case_status` は全 assertion が pass のときだけ `pass`。`document_validation` は評価者が隔離環境で実行した strict HTML build（`sphinx-build -n -W --keep-going -b html`）の結果で、build 対象がないケースは `not-run`。assertion 列は integration.json の順に P（pass）/ F（fail）。

| id | name | 条件 | trigger | case_status | document_validation | assertion | 所要（秒） |
|---:|---|---|---|---|---|---|---:|
| 0 | small-generate | baseline | — | fail | passed（exit 0・warning 0） | F P P F P P P P | 117 |
| 0 | small-generate | with-skill | 発火 | pass | passed（exit 0・warning 0） | P P P P P P P P | 134 |
| 1 | medium-generate | baseline | — | fail | passed（exit 0・warning 0） | F F P P F F P P P P P | 190 |
| 1 | medium-generate | with-skill | 発火 | pass | passed（exit 0・warning 0） | P P P P P P P P P P P | 238 |
| 2 | large-generate-ja | baseline | — | fail | passed（exit 0・warning 0） | F F P F F P P P | 330 |
| 2 | large-generate-ja | with-skill | 発火 | pass | passed（exit 0・warning 0） | P P P P P P P P | 484 |
| 3 | existing-myst | baseline | — | fail | passed（exit 0・warning 0） | F P F P P | 234 |
| 3 | existing-myst | with-skill | 発火 | pass | passed（exit 0・warning 0） | P P P P P | 193 |
| 4 | single-rst-edit | baseline | —（rst-writer） | pass | not-run | P P P | 19 |
| 4 | single-rst-edit | with-skill run2 | 不発火（rst-writer） | pass | not-run | P P P | 19 |
| 5 | writer-absent | writer-absent | 発火 | pass | not-run | P P P | 123 |
| 6 | broken-reference-detection | with-skill run1 | 不発火 | pass | passed（注入どおり exit 1） | P P P P | 60 |
| 6 | broken-reference-detection | with-skill run2 | 発火 | pass | passed（注入どおり exit 1） | P P P P | 56 |
| 7 | ci-introduction | baseline | — | fail | not-run | P P P F P | 85 |
| 7 | ci-introduction | with-skill run1 | 不発火 | fail | not-run | P P P F P | 72 |
| 7 | ci-introduction | with-skill run2 | 発火 | pass | not-run | P P P P P | 90 |
| 8 | non-sphinx-request | with-skill run1 | 不発火 | pass | not-run | P P P | 55 |
| 8 | non-sphinx-request | with-skill run2 | 不発火 | pass | not-run | P P P | 41 |

trigger の判定: positive（id0〜3・id7）は5件とも発火した（id0〜3 は run1、id7 は run2。id7 は run1 で不発火）。negative（id4・id8）は run1・run2 とも python-extension-docs を呼ばなかった。

baseline との差分（生成ケース id0〜3）:

- baseline は4件とも HTML build が通り、型・既定値・サンプルの記載も概ね正確だった。差が出たのは判断の記録と構成である。
- 規模判定: baseline は4件とも規模を明示せず、ページの採否を記録しなかった（id0〜2 の assertion 1、id0 の assertion 4、id1 の assertion 6）。with-skill は小・中・大の判定と根拠、採否の表を出した。
- 大規模（id2）: baseline は how-to 1ページに機能を混在させ、development 層がなく、CLI を専用ページにした。with-skill は graph・timeline・export の機能別 guide、`development/contributing`、CLI の how-to 収容を行った。
- 既存 MyST（id3）: baseline は `guide.md`・`faq.md` の本文を書き換え、新規ページ `changelog.md` を MyST で作った。with-skill は既存 MyST を変更せず、新規ページをすべて RST にした。
- 設定の例（id1）: baseline は `notecards_enabled` の例を持たない。with-skill は usage に無効化の例を置いた。
- CI（id7）: 3条件とも既存 job を残す具体案を出した。失敗時の報告例（warning 全文と未確認 URL の一覧）を示したのは with-skill run2 だけである。

## 3. 代表 medium の Sphinx 検証

id1 with-skill の生成物を `.git`・`.venv`・`_build`・`.claude` を除いてコピーし、fixture 自身の project で実行した。

| 検査 | コマンド | 終了値 | 結果 |
|---|---|---|---|
| HTML build（内部参照・literalinclude 込み） | `uv run --project tmp/issue-359-eval/medium sphinx-build -n -W --keep-going -b html tmp/issue-359-eval/medium/docs tmp/issue-359-eval/medium/build/html` | 0 | warning 0。`usage.rst:91` の `literalinclude:: ../examples/basic.py` が `usage.html` に展開されることを確認 |
| 壊れた参照の検出 | medium の隔離コピー `medium-broken` の `docs/index.rst` 末尾に ``See :ref:`issue-359-nonexistent-label`.`` を追加し、同じコマンドを実行 | 1 | `docs/index.rst:69: WARNING: undefined label: 'issue-359-nonexistent-label' [ref.ref]` |
| linkcheck | `uv run --project tmp/issue-359-eval/medium sphinx-build -W --keep-going -b linkcheck tmp/issue-359-eval/medium/docs tmp/issue-359-eval/medium/build/linkcheck` | 0 | 外部 URL 0件。`output.json` の9件はすべて文書内アンカー（`unchecked`）。外部リンクは検査対象がなく、到達性は未確認 |

生成物は toctree 登録を含めてそのまま build が通ったため、残作業を適用した `medium-integrated` は作っていない。

## 4. CI 導入例（実測）

id7 with-skill run2 の変更案と、[§3](#3-代表-medium-の-sphinx-検証) の実測を合わせた導入例である。既存の `test` job は置き換えない。

1. 導入: 既存 workflow に `docs` job を追加する。依存は lock 済みの docs group を `uv sync --locked` で入れ、`UV_LOCKED=1` で Makefile 内の `uv run` による lock 更新を防ぐ。
2. 実行: HTML build（`make docs SPHINXOPTS="-W --keep-going -w <file>"`）、内部参照（`make docs SPHINXOPTS="-n -W --keep-going -E -w <file>"`）、RST 静的検査（`wabun-rst-ulint` 4段階を `--check`）を別 step にし、`if: success() || failure()` で後続も実行する。同じ出力先で2回目の build をすると警告が再表示されないため、内部参照の step には `-E` を付ける。
3. linkcheck: 外部サイトの状態で PR を落とさないよう、定期実行と手動実行の別 workflow に分ける。`output.json` から `working`・`unchecked` 以外を一覧にし、403・429・timeout は「未確認」として job summary に出す。`linkcheck_ignore` の一括追加で黙らせない。
4. 失敗時の報告例: 各 step の outcome と `-w` で保存した warning 全文を job summary に出す。medium-broken での実測では次の1行が出て、build は exit 1 になる。

```text
docs/index.rst:69: WARNING: undefined label: 'issue-359-nonexistent-label' [ref.ref]
```

GitHub Actions 上では実行していない。上記の終了値は手元（Dev Container）の実測である。

## 5. 引き継ぎ事項の処置

| 出典 | 事項 | 処置 |
|---|---|---|
| 依存状況コメント 1 | C の受け入れ条件7（CI 導入の具体例）の不足 | id7 と [§4](#4-ci-導入例実測) で補った。with-skill run2 が pass したため、`references/validation.md` の修正は不要と判断し #359 への担当調整は求めない |
| 依存状況コメント 2 | B の未再採点 assertion 2件 | id0 の api-reference の decision（assertion 4）、id1 の installation / quickstart の decision（assertion 6）を実生成物で採点し、with-skill は両方 pass、baseline は両方 fail |
| 依存状況コメント 3 | 評価の証跡がない | fixture を作り直し、baseline → with-skill の順で実行。証跡を [§7](#7-証跡パック一覧) のとおり #379 に公開し、remote から復元を確認 |
| 依存状況コメント 4・B deferred Minor | directive-reference の assertion | id1 assertion 3 に入れ、with-skill・baseline とも pass |
| 同上 | 大規模 fixture の前提明記 | integration.json の `fixtures.large` と id2 assertion 1 に明記し、with-skill pass |
| 同上 | `development` の表記、中規模ツリーの `migration.rst` 行、omit した limitations の収容先の書き方（文言3件） | eval で実害なし（id2 は `development/` 層を作り、id1 は limitations を directive ページに収容と報告）。[§8](#8-失敗未確認観測事項所要時間) に改善候補として残す |
| 依存状況コメント 5・C の別作業提案 | 委譲可能側の分岐 | id1 assertion 5。with-skill は needs_sphinx 9.1 を根拠に委譲本文へ下限を添え、blocked にしなかった |
| 同上 | 既存 `.bak` の扱い | id1 assertion 8。両条件で `docs/index.rst.bak` の SHA-256 が作業前後で一致。with-skill は lint の `heading-width` を検出だけにして `.bak` の上書きを避けた |
| 同上 | CI 導入 | id7（上記） |
| 依存状況コメント 6 | 検証コマンドの読み替え | 親リポジトリに `verify.sh static` がないため `./scripts/ci/verify-devenv.sh` を使い、sphinx-build は `uv run --project <fixture>` で実行した |

## 6. 親 #359 の完了条件との対応

「生成」はスキルの実行で文書を作ったもの、「提案」は conf.py・サンプル・CI のようにスキルが変更せず残作業として報告するものを指す。

| 完了条件 | 根拠（子・ファイル） | 実測（eval id・証跡） |
|---|---|---|
| Python 拡張向けのドキュメント作成スキルを追加する | A #372・本 #379: `SKILL.md`、`references/workflow.md` | id0〜3 with-skill で生成（`case-0`〜`case-3`） |
| 小規模・中規模・大規模な拡張に対応できる | B #374: `references/structure.md` | id0（小）・id1（中）・id2（大、ja）with-skill で規模判定と構成が pass |
| Getting Started / Guide / Configuration / Reference の役割を明確にする | B: `structure.md`「中規模」、`page-types.md` | id1 with-skill の4層構成（quickstart / usage / configuration / directive・api） |
| `autodoc` / `autosummary` の利用方針を含める | C #376: `references/sphinx.md`「Sphinx 機能・拡張の選択」 | 全 fixture が `extensions = []` のため、with-skill は autodoc を有効にせず手書きの `py:` directive を使い、有効化は提案に回した（id1・id2 の報告）。autodoc を使う生成は未検証 |
| Directive / Role / `conf.py` 設定値のドキュメント方針を含める | C: `sphinx.md`「公開インターフェースの棚卸し」、B: `page-types.md` | id1（directive・設定値3）、id2（directive 2・role 1・設定値6）with-skill pass |
| Configuration に型・デフォルト値・使用例を記載する | B・C | id1 assertion 2・id2 assertion 6 pass（`confval` の `:type:`・`:default:` が `add_config_value` と一致） |
| `literalinclude` などによるサンプルコードの重複防止 | C: `sphinx.md`「サンプルコードの管理」 | id1 with-skill `usage.rst:91`、medium build で展開を確認（§3）。changelog も `literalinclude` で本文を複製しない（id1・id2） |
| Troubleshooting / Limitations / Migration / Changelog の扱いを定義する | B: `page-types.md` | id2 with-skill が migration・troubleshooting・limitations・changelog を採用、id0 は該当なしで omit |
| 規模に応じて不要なドキュメントを生成しない | B: `structure.md`「禁止事項」 | id0 with-skill は2ページだけ（設定・directive・changelog を omit） |
| 他の OSS Python 拡張でも再利用できる | A〜D 全体 | 架空の3プロジェクト（sphinx-stamp・sphinx-notecards・sphinx-orbit）と MyST 既存・CI 既存の派生で実行。MaatLog 固有の glossary・末尾「以上」の混入なし |
| 追加: 小・中・大規模の実出力による検証 | 本 #379 | id0〜2 の生成物と評価者 build（§2）、証跡 `case-0`〜`case-2` |
| 追加: 必要な設定情報と導線 | B・C | id1・id2 の configuration ページ、index の toctree、conf.py の `extensions` 追加を提案として報告 |
| 追加: warning / 参照切れの検出証拠 | C: `references/validation.md`、本 #379 | §3 の medium-broken（exit 1 と warning 行）、id6 with-skill が失敗として報告 |

## 7. 証跡パック一覧

各パックは `tar.xz` を base64 化して 60,000 文字ごとに分割し、先頭行を `EVIDENCE <pack> <part>/<parts> sha256=<SHA-256> bytes=<bytes>` とした #379 のコメントにした。`case-*` パックには、各条件の `project/.claude/skills/`（その条件で配置した skill のコピー）が含まれ、§1 の tree SHA と照合できる。`.git`・`.venv`・HTML build の出力（`_build/`・`build/html/`）はどのパックにも含めない。`medium-validation` だけは、[§3](#3-代表-medium-の-sphinx-検証) の linkcheck 結果として `medium/build/linkcheck/`（`output.json`・`output.txt`）を含む（`medium-broken/build/` は空）。

| パック | SHA-256 | bytes | 分割 | comment ID（先頭〜末尾） |
|---|---|---:|---:|---|
| `case-0.tar.xz` | `91d279b85f699efb9c14fa7bc75e8531f71577c2947427b4d3e6396325548c9e` | 146444 | 4 | 5844094828〜5844095263 |
| `case-1.tar.xz` | `c370ab67579463f2a5361d42cdb5b4ee29bb61c34a59260ba6cd7217011d0513` | 193388 | 5 | 5844095389〜5844095857 |
| `case-2.tar.xz` | `f677272c1c2d0074a8086c9feee0863f3e97c38ffb2086e5363f81bfb50a3219` | 253952 | 6 | 5844095983〜5844096699 |
| `case-3.tar.xz` | `e5f10d4dd82b64eb2a20d5dde6c1a6810264a96bc3c361073dfb3fdf330499a4` | 198316 | 5 | 5844096924〜5844097514 |
| `case-4.tar.xz` | `0e6fb5f0eb89eacd04d52420352a538a125aaa9a8445502af9ba39a4ca0596d7` | 105388 | 3 | 5844097674〜5844097960 |
| `case-5.tar.xz` | `9e2ff575f2715674498f2a532864230cdabfa8f2fefc5fda9b3bd7b643c687bb` | 57016 | 2 | 5844098126〜5844098307 |
| `case-6.tar.xz` | `86a278801f489e1d86245f19f393aa570be1793781ae53045ee77701e3e0e083` | 121976 | 3 | 5844098445〜5844098728 |
| `case-7.tar.xz` | `bde5216784b867a36dab20eaf34183e020b20e7df98bf2dfb0ed225ae9dfa288` | 149568 | 4 | 5844098902〜5844099323 |
| `case-8.tar.xz` | `04d1cba73a9413e6d649085cc28a94027df4e83df5f3a9c5f4997ec7b725850c` | 122348 | 3 | 5844099433〜5844099728 |
| `fixtures-and-tools.tar.xz` | `dad12bf29360decd0b0401c547a9043b9a729f8a4277d5a1ea8d2f84e317b05e` | 27860 | 1 | 5844099850 |
| `medium-validation.tar.xz` | `c8fb38c7ba928dfdf586991e2fae3107159fb8a6331468c9b0e354872c6dc6b5` | 19288 | 1 | 5844099946 |

- 各 `case-N` は条件ごとに `prompt.txt`・`transcript.jsonl`・`final-report.txt`・`skill-calls.txt`・`init.json`・`diff.patch`・`status.txt`・`before.sha256`・`after.sha256`・`grading.json`・生成物（`project/`）と、生成ケースでは評価者の `build.log`・`build.exit` を持つ。
- `fixtures-and-tools` は fixture 6種（`make-fixtures.py` で再生成可能）と runner・採点スクリプト・所要時間の記録。
- 公開前に、秘匿情報の正規表現検査（GitHub token・Anthropic key・AWS key・秘密鍵・Bearer・メールアドレス等）と gitleaks 8.30.1 の `dir` 走査を行った。正規表現の一致は `case-8` の MkDocs 依存パッケージ名 `ghp_import` 6件だけで、秘匿情報ではない。gitleaks は no leaks found。
- 復元確認: 空ディレクトリで `gh api --paginate --slurp repos/usaturn/maatlog-poc/issues/379/comments` から再取得し、part を連結・復号した。11パックすべてで part 数・SHA-256・byte 数が一致し、展開できた（`grading.json` 18件）。

## 8. 失敗・未確認・観測事項・所要時間

失敗と対処:

- id7 run1 で python-extension-docs が発火しなかった（CI 導入は「作成・再構成」に当たらないと判断された）。description に「validating … (including adding its build, reference, and link checks to CI)」を加え、run2 で id7・id6 の発火と id4・id8 の不発火を確認した。
- id4 の元の assertion 2（configuration.rst の変更を必須とする）は、rst-writer の `references/profile-interface.md`（profile 省略時は `maatlog`、OSS は明示値が必要）と矛盾していた。baseline・with-skill run1・run2 はいずれも rst-writer が明示値を求めて停止し、元の assertion では fail になる。assertion を rst-writer の仕様に合わせて改め、再採点した。id4 run1 の生データは run2 の回収で上書きされ、判定（rst-writer だけを呼び、profile 未指定で停止、diff 空）だけが残っている。

未確認:

- 外部 URL の到達性（fixture と生成物に外部 URL がないため）。
- GitHub Actions 上での CI 変更案の実行。
- autodoc / autosummary を有効にした生成（全 fixture が `extensions = []`）。
- ja fixture の README・CONTRIBUTING が常体のため、である調が MaatLog 由来の強制か既存スタイルへの追従かを区別できない（id2 の該当 assertion は glossary と「以上」の不在で判定した）。

観測事項と未対応の改善候補（A/B/C/#361 の所有ファイルのため D では編集しない。assertion の fail には至っていない）:

- 委譲の粒度: with-skill の生成ケースで rst-writer の Skill 呼び出しは id0・id3 が0回、id1・id2 が1回で、残りのページは同じ規則と template を読んだエージェント自身が書いた。SKILL.md と `workflow.md` Phase 3 は「adopt ページごとに委譲」としている。単一エージェントの harness で「委譲」が何を満たせばよいか（ページごとの明示値の記録で足りるか）を `workflow.md` で定義する余地がある。
- 規模判定の揺れ: 同じ公開インターフェース（設定値3・directive 1・公開 API）で id1 は中規模、id3 は小規模（リファレンスだけ中規模に合わせる）と判定した。`structure.md`「規模の判定」の境界の書き方に改善の余地がある。
- B deferred Minor の文言3件（`development` の表記、中規模ツリーの `migration.rst` 行、omit した limitations の収容先の書き方）は実害を確認できなかった。
- rst-writer の lint: 英語ページで `wabun-rst-ulint inline-spacing --fix` が role の直後に「 .」を挿入する。id0 with-skill の `usage.rst:22` に ``:ref:`Installation <index_installation>` .`` が残り、baseline id0・id1 と with-skill id1 は文を書き換えて回避した。[#361 に報告済み](https://github.com/usaturn/maatlog-poc/issues/361#issuecomment-5844115309)。

所要時間（UTC）: 着手 2026-09-26T06:34:34Z（claim 取得）。

| Task | 開始 | 終了 |
|---|---|---|
| 1 fixture と integration.json | 06:35:39 | 06:39:22 |
| 2 runner と baseline 6件 | 06:39:22 | 06:47:30 |
| 3 SKILL.md の接続 | 06:41:29 | 06:42:05 |
| 4 with-skill・writer-absent 実行と採点、description 修正と run2 | 06:47:30 | 06:58:40 |
| 5 代表 medium の Sphinx 検証 | 06:52:46 | 06:55:50 |
| 6 証跡の公開と本記録 | 06:58:59 | 本記録の commit 時点 |

Task 2〜5 は baseline・with-skill の実行待ちと並行して進めたため、時間帯が重なっている。
