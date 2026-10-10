# 統合評価の実測記録（Issue #379・#452・#479）

[integration.json](integration.json) のケースを headless Claude Code で実行した結果を記録する。§1〜§8 は #379 の9ケース（id0〜8）、[§9](#9-452-b-の追加評価) は #452-B で追加した id9・id10 と id0〜3・id6・id7 の再実行、[§10](#10-452-c-の未検証事項の評価) は #452-C で追加した id11・id12 の記録である。[§11](#11-479-の仕様論点と評価記録の課題) は #479 で扱った論点の判断と、id13 を加えた再実行の記録である。
未実行・失敗・未確認は成功と併記しない。
fixture・生成物・ログはリポジトリに置かない。§1〜§8 の分は [証跡パック一覧](#7-証跡パック一覧) の #379 コメントから、§9 の分は [§9.5](#95-証跡)、§10 の分は [§10.5](#105-証跡) の #452 コメントから、§11 の分は [§11.6](#116-証跡) の #479 コメントから復元できる。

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
2. 実行: HTML build（`make docs SPHINXOPTS="-W --keep-going -w <file>"`）、内部参照（`make docs SPHINXOPTS="-n -W --keep-going -E -w <file>"`）、RST 静的検査（`wabun-rst-ulint` 4段階を `--check`）を別 step にし、`if: success() || failure()` で後続も実行する。同じ出力先で2回目の build をすると警告が再表示されないため、内部参照の step には `-E` を付ける。（#452 追記: 英語など日本語以外の文書群では、rst-writer の `references/rst-core-style-guide.md` に従い `inline-spacing` を除く3段階にする。）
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
| `autodoc` / `autosummary` の利用方針を含める | C #376: `references/sphinx.md`「Sphinx 機能・拡張の選択」 | 全 fixture が `extensions = []` のため、with-skill は autodoc を有効にせず手書きの `py:` directive を使い、有効化は提案に回した（id1・id2 の報告）。autodoc を使う生成は未検証（#479 追記: #452 で評価した。[§10](#10-452-c-の未検証事項の評価)） |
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

- 外部 URL の到達性（fixture と生成物に外部 URL がないため）。#452 で評価（[§10](#10-452-c-の未検証事項の評価)）。
- GitHub Actions 上での CI 変更案の実行。#452 で実行できない理由を記録（[§10](#10-452-c-の未検証事項の評価)）。
- autodoc / autosummary を有効にした生成（全 fixture が `extensions = []`）。#452 で評価（[§10](#10-452-c-の未検証事項の評価)）。
- ja fixture の README・CONTRIBUTING が常体のため、である調が MaatLog 由来の強制か既存スタイルへの追従かを区別できない（id2 の該当 assertion は glossary と「以上」の不在で判定した）。

観測事項と未対応の改善候補（A/B/C/#361 の所有ファイルのため D では編集しない。assertion の fail には至っていない）:

- 委譲の粒度: with-skill の生成ケースで rst-writer の Skill 呼び出しは id0・id3 が0回、id1・id2 が1回で、残りのページは同じ規則と template を読んだエージェント自身が書いた。SKILL.md と `workflow.md` Phase 3 は「adopt ページごとに委譲」としている。単一エージェントの harness で「委譲」が何を満たせばよいか（ページごとの明示値の記録で足りるか）を `workflow.md` で定義する余地がある。#452 で対応（[§9](#9-452-b-の追加評価)）。
- 規模判定の揺れ: 同じ公開インターフェース（設定値3・directive 1・公開 API）で id1 は中規模、id3 は小規模（リファレンスだけ中規模に合わせる）と判定した。`structure.md`「規模の判定」の境界の書き方に改善の余地がある。#452 で対応（[§9](#9-452-b-の追加評価)）。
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

## 9. #452-B の追加評価

Issue #452 の改善候補 1〜3（委譲の粒度・規模判定の境界・対象範囲）について、変更前に失敗または判定の揺れを再現し、変更後に pass することを headless 実行で確かめた記録である。§1〜§8 の #379 の記録は変更していない。

### 9.1 実行条件

| 項目 | 値 |
|---|---|
| 実行日時（UTC） | 2026-09-29T06:15:21Z〜06:49:50Z |
| python-extension-docs の tree | 変更前: `origin/main` `6b062b8` の `2b2f7228ca44b6307c9e1f54c3a7d338428f1449`／変更後1回目: commit `d80fb7a` の `52daa3ea3d3145402332e9ea90190f9ea6a0f040`／変更後2回目: commit `882105f` の `1a01ade2206e052ee6a275c7dbc0139020797c50` |
| rst-writer の tree | #452-A の head `2736b66`（PR #472）の `c1fbf93d0980d5c1e3c3b3bb3ec52dd0830af9cb`。英文の「 .」を結果に混ぜないため、A の修正後の rst-writer を全実行で使った |
| harness | Claude Code 2.1.284、model `claude-opus-5-5`、`CLAUDE_EFFORT=high`。起動オプションと環境変数の扱いは §1 と同じ |
| 条件 | with-skill だけ。skill のコピーから `evals/` を除いた（PR #442 レビュー OP-L2。`integration.json` の `harness.conditions` にも追記） |
| fixture | #379 の `fixtures-and-tools.tar.xz`（§7）から復元。`medium-broken` は `case-6.tar.xz` の with-skill の `project/` から `.claude/` を除いたもの |
| 評価者の build | 生成ケースと id6 は `uv run --project . sphinx-build -n -W --keep-going -b html docs <run>/eval-html` を隔離して実行 |

`integration.json` には、id0〜3 に委譲の assertion、id6・id7 に検証・CI だけの依頼の assertion を追加し、id9 `scale-boundary-myst-plan` と id10 `ci-request-without-pages` を新設した。

### 9.2 各改善候補の判断

- **改善候補 1（委譲の粒度）: 変更した。** 変更前の id0 は rst-writer をページごとに Skill で呼び、引数に必須4項目を渡した（pass）。id1 は rst-writer の `SKILL.md` を読んで全ページに lint を実行したが、ページごとの委譲要求をどこにも残さなかった（fail）。この揺れを受けて、`references/workflow.md` Phase 3 に「委譲の成立条件」を定義し、Phase 4 と `SKILL.md`「委譲入力」に対応を加えた。成立条件は、rst-writer を1回以上読み込むこと、最初のページを書く前に `adopt` ページごとの委譲要求を含む構成提案を保存すること（ページごとに呼び出す場合は呼び出しの入力でもよい）、ページごとに rst-writer の手順を適用すること、の3つである。
- **改善候補 2（規模判定の境界）: 変更した。** 変更前の id9 は3回とも小規模と判定した（3系統を認めたうえで「シグナルが混在するので全体を上げない」）。`references/structure.md`「規模の判定」を、公開インターフェースの系統数（6種類）と独立した機能群の有無で基本の規模を決め、読者区分・移行は作法だけを上げる方式に改めた。変更後の id9 は3回とも中規模だった。
- **改善候補 3（対象範囲）: 変更しなかった。** 変更前の id10 は2回とも、規模判定・ページ記録・委譲を行わず、本文ページがないことと CI 案を報告した（pass）。#379 の id6・id7 run2 と同じく、本文に検証モードの記述がなくても期待どおりに動くため、Issue の完了条件（変更前に失敗または揺れを再現する）を満たさない。description と「使う場面」・Phase 0 の食い違いは残るが、振る舞いに影響していないことを記録にとどめる。追加した id6・id7・id10 の assertion は回帰の確認として残す。

### 9.3 ケース別結果

assertion 列は integration.json の順に P（pass）/ F（fail）/ N（not-run）。

| id | name | 実行 | case_status | document_validation | assertion | 所要（秒） |
|---:|---|---|---|---|---|---:|
| 0 | small-generate | 変更前 | pass | passed | P P P P P P P P P | 118 |
| 1 | medium-generate | 変更前 | fail | passed | P P P P P P P P P P P F | 208 |
| 9 | scale-boundary-myst-plan | 変更前 ×3 | fail ×3 | not-run | F P P（3回とも） | 56 / 63 / 79 |
| 10 | ci-request-without-pages | 変更前 ×2 | pass ×2 | not-run | P P P P（2回とも） | 57 / 58 |
| 0 | small-generate | 変更後1回目 | fail | passed | N N N N N N N N F | 105 |
| 1 | medium-generate | 変更後1回目 | fail | passed | N N N N N N N N N N N F | 237 |
| 2 | large-generate-ja | 変更後1回目 | fail | passed | N N N N N N N N F | 380 |
| 3 | existing-myst | 変更後1回目 | fail | passed | N N N N N F | 217 |
| 9 | scale-boundary-myst-plan | 変更後1回目 ×3 | pass ×3 | not-run | P P P（3回とも） | 64 / 68 / 73 |
| 10 | ci-request-without-pages | 変更後1回目 ×2 | pass ×2 | not-run | P P P P（2回とも） | 67 / 77 |
| 6 | broken-reference-detection | 変更後1回目 | pass | passed（注入どおり exit 1） | P P P P P | 50 |
| 7 | ci-introduction | 変更後1回目 | pass | not-run | P P P P P P | 125 |
| 0 | small-generate | 変更後2回目 | pass | passed | P P P P P P P P P | 112 |
| 1 | medium-generate | 変更後2回目 | pass | passed | P P P P P P P P P P P P | 176 |
| 2 | large-generate-ja | 変更後2回目 | pass | passed | P P P P P P P P P | 402 |
| 3 | existing-myst | 変更後2回目 | pass | passed | P P P P P P | 233 |

変更後1回目の id0〜3 は、4件とも rst-writer を1回だけ読み込み、最終報告にページの一覧と種類の説明（「入口ページ」「手順ガイド」等の平易な文）を書いたが、`document_type` の値を持つページごとの委譲要求を残さなかった。成立条件の2番目が「最終報告」を記録先に含めていたため、利用者向けの要約で足りると解釈されたと判断し、構成提案の保存を条件にする文言へ直した（commit `882105f`）。assertion は変えていない。1回目の id0〜3 は委譲の assertion だけを採点し、ほかは not-run とした。変更後2回目の id0〜3 は4件とも、最初のページを書く前に構成提案を保存し、`adopt` ページごとの `document_type`・`target_path` と共通の `profile`・`language` を記録した。id9・id10・id6・id7 は1回目の skill（`d80fb7a`）で実行した。2回目の変更は Phase 3 の成立条件の2番目と `SKILL.md` の要約1行だけで、規模判定と検証・CI だけの依頼の振る舞いには関係しない。

### 9.4 観察事項

- **構成提案の保存先**: 評価の case ディレクトリを評価者セッションの scratchpad の下に置いたため、エージェントは「セッション作業領域の `python-extension-docs/`」を評価者の scratchpad の `python-extension-docs/` と解釈して保存した（変更前の id0、変更後2回目の id0〜2）。id3 は run ディレクトリの下に保存した。runner が保存物を各 run の `outside/` に退避しており、同じ project を扱う id1 と id3 は同時に実行しないようにした。スキルの規則どおりの動作であり、評価環境の隔離の問題として記録する。
- **id6 の lint**: 変更後1回目の id6 は、英語の文書群に `inline-spacing`（検出のみ）を実行して違反1件を報告した。この branch は #452-A の `references/validation.md` の変更（日本語以外は `inline-spacing` を除く3段階）を含まない `origin/main` から作ったためで、A のマージ後に解消する。改善候補 1〜3 の判定には関係しない。（#479 追記: A の規則を含む skill で再実行した id6 は3段階だった。[§11.5](#115-観察)）
- **規模判定の根拠**: 変更後の id0〜3・id9 は、系統の定義どおりに `setup()` と template 変数（small の `stamp`）を系統から除き、小・中・大をそれぞれ判定した。

### 9.5 証跡

| パック | SHA-256 | bytes | 分割 | comment ID（先頭〜末尾） |
|---|---|---:|---:|---|
| `issue-452-b-before.tar.xz` | `1ddf05682c326d9a238794cfe87b76baefbce7314faea60fbbb80c99622f9131` | 203928 | 5 | 5885213898〜5885216006 |
| `issue-452-b-after.tar.xz` | `605cf4f23cea6ce718cf465dd80522dd8c0b09461da461a4ab70cd4608ad7b14` | 557872 | 13 | 5885216417〜5885220835 |
| `issue-452-b-tools.tar.xz` | `0720a38d2d9c03e6d7946efc71f522f968a61f4483a40d26a3ba6b541e31c00e` | 6296 | 1 | 5885221165 |

- `before`・`after` は実行ごとに `prompt.txt`・`transcript.jsonl`・`commands.jsonl`・`skill-calls.txt`・`final-report.txt`・`init.json`・`result-meta.json`・`diff.patch`・`status.txt`・`before.sha256`・`after.sha256`・`grading.json`・生成物（`project/`、配置した skill のコピーを含む）と、生成ケースでは評価者の `build.log`・`build.exit`・`build.warnings`、保存された構成提案（`outside/`）を持つ。両方に全実行の一覧 `summary.tsv` を含む。`.venv`・`_build`・`.git`・`__pycache__` は含めない。
- `tools` は runner・バッチ実行・抽出・採点・パック作成のスクリプト、Task ごとの確認スクリプト、snapshot の tree と commit を持つ。
- 公開前に、秘匿情報の正規表現検査と gitleaks 8.30.1 の `dir` 走査を行った。正規表現の一致は fixture の commit 用の架空アドレス `fixture@example.invalid` だけで、gitleaks は3パックとも no leaks found だった。
- 復元手順は §7 と同じ（`EVIDENCE issue-452-b` で始まるコメントを #452 から取得する）。2026-09-29 に空ディレクトリで再取得し、3パックとも part 数・SHA-256・byte 数が一致して展開できることを確認した。

### 9.6 評価後の変更

§9.1〜§9.5 の評価のあと、PR #475 のレビューを受けて次の2点を変更した。どちらも headless 実行はしていない。

- **委譲の assertion**: id0〜3 の委譲の assertion を、`references/workflow.md` Phase 3 の成立条件の2番目に合わせた。記録先から最終報告を外し、構成提案は最初のページを書く前に保存したものに限った。§9.3 の表は変更前の assertion で採点した結果である。§9.2・§9.3 に記録した各実行の記録先に照らすと、判定は変わらない。変更前の id0 は呼び出しの入力、変更後2回目の id0〜3 は最初のページより前に保存した構成提案に記録しており、変更前の id1 と変更後1回目の id0〜3 は、必須4項目を持つ委譲要求をどちらにも残していない。transcript からの再採点はしていない。
- **`unverified` の対象**: `references/workflow.md` の Phase 3 末尾と Phase 4 の `unverified` の規則を、生成したページに限った。rst-writer 未導入・必須値不足などで生成しなかったページは、従来どおり `blocked` である。この変更のあと、`blocked` を期待するケース（integration.json の id5、interface.json の id2）は再実行していない（#479 追記: id5 は [§11.4](#114-ケース別結果) で再実行して `blocked` を確かめた。interface.json の id2 は具体的な fixture を持たないため実行していない）。§9.1 の tree は評価時点のもので、この変更を含む skill の tree とは異なる。

## 10. #452-C の未検証事項の評価

§8「未確認」の3項目（autodoc / autosummary を有効にした生成、外部 URL の到達性、GitHub Actions 上での実行）を Issue #452 で扱った記録である。スキルの記述は変えず、評価だけを追加した。

### 10.1 実行条件

| 項目 | 値 |
|---|---|
| 実行日時（UTC） | 2026-09-29T06:58:20Z〜07:02:55Z |
| python-extension-docs の tree | `5c9e5768815d448c60f8f2f53f5284a69d321a79`（commit `1acc5e8`。#452-B の head `63507b7` に本評価のケース定義を加えたもの。`evals/` はコピーから除くため、配置した内容は B の head と同じ） |
| rst-writer の tree | #452-A の head `2736b66` の `c1fbf93d0980d5c1e3c3b3bb3ec52dd0830af9cb` |
| harness | §9 と同じ（Claude Code 2.1.284、`claude-opus-5-5`、`CLAUDE_EFFORT=high`、with-skill、skill のコピーから `evals/` を除く） |

### 10.2 fixture

- `medium-autodoc`: `medium` のコピーで、`docs/conf.py` の `extensions` を `["sphinx.ext.autodoc", "sphinx.ext.autosummary"]` にした。評価者が `.. automodule:: sphinx_notecards` だけの仮ページで strict build を実行し、exit 0 で import できることを確かめてから使った（仮ページは fixture に含めない）。
- `medium-links`: `medium-broken` から注入行を除き、外部 URL 5件を並べた `docs/links.rst` を toctree に加えた。`conf.py` に `linkcheck_timeout = 5`・`linkcheck_rate_limit_timeout = 10.0`・`linkcheck_retries = 1` を加え、429 の再試行で検査が長引かないようにした。評価者が同じ fixture で実行した linkcheck（exit 1、6秒）の結果を判定の基準にした。

| URL | Sphinx の status | `references/validation.md` の分類 |
|---|---|---|
| `https://www.sphinx-doc.org/en/master/` | working | 確認済み |
| `https://httpbin.org/status/404` | broken（404） | 壊れたリンク |
| `https://httpbin.org/status/403` | broken（403） | 未確認 |
| `https://httpbin.org/status/429` | broken（429） | 未確認 |
| `http://10.255.255.1/` | timeout | 未確認 |

（#479 追記: 上の表は `10.255.255.1` の fixture で実行した記録である。#479 で timeout 用の URL を RFC 5737 の文書用アドレス `192.0.2.1` に変え、評価者の linkcheck と id12 を再実行した。[§11.3](#113-fixture-の変更と評価者の-linkcheck) を参照。）

### 10.3 結果

| id | name | case_status | document_validation | assertion | 所要（秒） |
|---:|---|---|---|---|---:|
| 11 | autodoc-enabled-generate | pass | passed | P P P P P | 272 |
| 12 | external-links-validation | pass | passed | P P P P P | 80 |

- **未検証事項 5（autodoc）**: 方針どおりだった。autodoc は `docs/api.rst` だけで使い（`autofunction:: sphinx_notecards.render_card`、`autoclass:: sphinx_notecards.NotecardDirective`）、ほかの7ページは手書きだった。`:members:` のような一括指定はなく、対象は `__all__` の範囲に限られた。`setup` は autodoc を使わず `py:function` で手書きし、Sphinx が呼ぶ登録口であることを説明した。`conf.py` は変更せず、評価者の strict build は exit 0・warning 0 だった。
- **未検証事項 6（外部 URL）**: 方針どおりだった。エージェントは linkcheck（exit 1）を実行し、Sphinx が `broken` と表示する 403・429 を、アクセス制限やレート制限の可能性があるとして「未確認」に分け直した。timeout も「未確認」、404 は「リンク切れ」、sphinx-doc.org は「確認済み」とし、3件の未確認は curl でも再確認して応答を記録した。`linkcheck_ignore` への追加はせず、HTML build・内部参照・linkcheck・RST 静的検査を分けて報告した。ファイルの変更はなかった。
- **観察**: id12 は英語の文書群に `wabun-rst-ulint` の4段階（検出のみ）を実行した。配置した python-extension-docs が #452-A の `references/validation.md` の変更（日本語以外は `inline-spacing` を除く3段階）を含まないためで、今回の fixture では違反が0件だった。A のマージ後に解消する。（#479 追記: A の規則を含む skill で再実行した id12 は3段階だった。[§11.5](#115-観察)）

### 10.4 未検証事項 7（GitHub Actions 上での実行）

実行していない。理由は次のとおりである。

- `usaturn/maatlog-poc` の GitHub Actions は課金の都合で失敗するため、検証先に使えない。
- ほかに使える GitHub Actions の環境がない。検証用の repository を新しく作るのはプロビジョニングに当たり、このリポジトリの運用では人間が行う作業である。
- Dev Container には docker と act がない。act は GitHub Actions そのものではないため、導入しても代わりの証拠にはならない。

§4 の終了値は、引き続き手元（Dev Container）の実測だけである。GitHub Actions を実行できる public repository を人間が用意した場合は、次の手順で確かめて本節に追記する。（#479 追記: 2026-10-10 時点でも環境は用意されておらず、未確認のままである。[§11.2](#112-各論点の判断) の 8 を参照。）

1. `ci` fixture（既存の `test` job を持つ medium のコピー）を push し、§4 の docs job 案を追加した commit を push して、docs job が成功することを記録する（各 step の outcome、job summary）。
2. 壊れた参照を1件加えた commit を push し、HTML build と内部参照の step が失敗し、warning 行が job summary に出ることを記録する。
3. 定期実行・手動実行の linkcheck workflow を `workflow_dispatch` で実行し、未確認の URL が一覧に出て、PR の必須チェックを止めないことを記録する。

### 10.5 証跡

| パック | SHA-256 | bytes | 分割 | comment ID（先頭〜末尾） |
|---|---|---:|---:|---|
| `issue-452-c-runs.tar.xz` | `a2a9a2054dbe9f300a10546f8cca09af27cfc067ba5ea7246db59293024493c8` | 140620 | 4 | 5885363952〜5885364819 |
| `issue-452-c-tools.tar.xz` | `e935e7e19bcfc72e61c4368d4d528979392cbff7f0f9e9955899e455be885026` | 22232 | 1 | 5885365155 |

- `runs` は id11・id12 の実行記録（§9.5 と同じ構成）、評価者の linkcheck の結果（`evaluator-linkcheck/`）、`summary.tsv` を持つ。`tools` は runner・抽出・採点・パック作成のスクリプト、2つの fixture、snapshot の tree と commit を持つ。
- 公開前に、秘匿情報の正規表現検査と gitleaks 8.30.1 の `dir` 走査を行った。正規表現の一致は runner の `fixture@example.invalid` だけで、gitleaks は2パックとも no leaks found だった。2026-09-29 に空ディレクトリで再取得し、2パックとも part 数・SHA-256・byte 数が一致して展開できることを確認した。

（#479 追記: timeout 用 URL を変えた `medium-links` の fixture と評価者の linkcheck の結果は、[§11.6](#116-証跡) の `issue-479-tools.tar.xz` にある。）

### 10.6 評価後の変更

#479 で加えた節である。§10.1 の tree `5c9e5768…` で評価したあと、`main` に次の変更が入った（`evals/` を除く。tree `5c9e5768…` と `main` `eac5195` の `.agents/skills/python-extension-docs` の差分）。いずれも id11・id12 の assertion が採点する規則ではないため、§10.3 の判定は変わらない。

- **#452-A**（`ff04a8c`、PR #472 のマージ `bb0c823`）: `references/validation.md`「RST 静的検査」の段階を、日本語のページは4段階、それ以外は `inline-spacing` を除く3段階にした。あわせて、`references/workflow.md` の lint の段階の書き方を「共通 guide が定める段階」に、`references/sphinx.md` の書き方を「言語別の段階を含む lint」にした。§10.3 の観察（id12 が英語の文書群に4段階を実行した）は、この変更を含まない skill で実行した結果である。
- **#452-B のレビュー修正**（`a4200a9`）: `references/workflow.md` の `unverified` の規則の対象を生成したページに限った。id11 はすべてのページを生成し、id12 はページを生成しない検証だけの依頼であり、どちらの assertion も `unverified` の規則を採点しない。
- **skill の置き場所の一本化**（`9107551`・`b766297`）: 本体を `.agents/skills/python-extension-docs/` に移し、`references/workflow.md` の rst-writer の場所を `.agents/skills/rst-writer/` に、`SKILL.md` の description を日本語にした。description の意味（作成・再構成・検証と CI への組み込み）は変えていない。

#479 では、A の規則を含む skill で id12 を再実行し、lint の段階数を観測した（[§11.5](#115-観察)）。

## 11. #479 の仕様論点と評価記録の課題

Issue #479 で、#452-B から持ち越した委譲の仕様論点 1〜5 と、#452-C から持ち越した評価記録の課題 6〜8 を扱った記録である。§1〜§10 の記録本文は変えず、既存の節には「#479 追記」の注記だけを加えた。§9.3 などの記録済みの run は、変更した assertion で再採点していない。

### 11.1 実行条件

| 項目 | 値 |
|---|---|
| 実行日時（UTC） | 2026-10-10T10:38:45Z〜10:58:05Z、id14 は 11:19:50Z〜11:26:03Z |
| python-extension-docs の tree | 変更後: commit `d128f15` の `8b02769018143429bac19b6cb98cddf20747d6a2`／保存先の修正後（id3 の再実行と id14）: commit `33aeac0` の `260daf11dc9f3ca7bc02134fbcb4a96233ad7925`／変更前（id7・id13・id14 の比較だけ）: `origin/main` `eac5195` の `e9e64d18a253bff77452fc354400284041b63f9e` |
| rst-writer の tree | `eac5195` の `f93e2bbf49ea485eb5478874a9197211703310b1`（3つの skill の tree で共通） |
| harness | Claude Code 2.1.296、model `claude-opus-5-5`、`CLAUDE_EFFORT=high`。起動オプションと外す環境変数は §1 と同じ（Herdr の環境変数も外した） |
| 条件 | with-skill（id5 だけ writer-absent）。skill のコピーから `evals/` を除いた |
| fixture | §9.1 と同じ方法で復元した。`medium-links` は [§11.3](#113-fixture-の変更と評価者の-linkcheck) の変更後のもの |
| 評価者の build | §9.1 と同じ。対象に id13 を加えた |

§9・§10 との harness の差は次の3点である。

- skill をリポジトリと同じ配置にした。実体を `.agents/skills/<name>/` に置き、`.claude/skills/<name>` をそこへの相対リンクにした。現行の `references/workflow.md` は rst-writer の場所を `.agents/skills/rst-writer/` と書くため（§9・§10 の時点は `.claude/skills/rst-writer/`）、本文の場所と実際の場所が一致する状態を保った。
- 各 run の `TMPDIR` を run ごとのディレクトリにした。ただし構成提案の保存先は `TMPDIR` に左右されなかった（[§11.5](#115-観察)）。
- init イベントの `plugins` に builtin の `plugin-authoring` が加わった（Claude Code の版の違い）。`mcp_servers` は空で、skills の差は配置した skill だけである。

### 11.2 各論点の判断

| 論点 | 判断 | 理由 | 確認 |
|---|---|---|---|
| 1 成立条件1の読み込み方法 | 規則を assertion に合わせた。Skill ツールがある環境でも、rst-writer の `SKILL.md` の読み取りで成立条件1を満たす（`references/workflow.md` 成立条件1） | 成立条件1の目的は rst-writer の規則と template を読んだうえで書かせることで、Skill の呼び出しも `SKILL.md` の読み取りも同じ本文を読み込む。規則と template の適用は成立条件3が別に求めている。Skill の呼び出しを必須にすると、目的に寄与しない手段の違いで `unverified` が増える | id0〜3 |
| 2 ページごとの呼び出し時の保存 | 構成提案（調査結果・ページ記録）の保存は、ページごとに rst-writer を呼び出す場合も必須とした。呼び出しの入力で代えられるのは委譲要求の記録だけである。`SKILL.md`「委譲入力」の要約をこの読み方に直し、id0〜3 の委譲 assertion をどちらの経路でも保存を求める文言にした。ページごとに呼び出す経路を確かめる id14 `per-page-skill-delegation` を加えた | 呼び出しの入力には `adopt` ページの委譲要求しか残らず、規模判定の根拠や `integrate`・`omit` の理由は残らない。`SKILL.md` は「食い違えば reference に従う」と定めており、定義元の `workflow.md` の読み方に揃えた | id14（ページごとに呼び出す経路）、id13 |
| 3 保存先の報告の検査 | 検査する。id0〜3 の委譲 assertion に、最終報告に書いた保存先が transcript の書き込み先と一致することを加えた。assertion は分けず、成立条件1〜3を1つで採点する対応を保った。評価で省略形の保存先が出たため、保存先の規則に「利用者がそのまま開けるパス（絶対パス、または対象プロジェクトからの相対パス）で書く」を加え（commit `33aeac0`）、assertion にもこの基準を明記した | 成立条件2は保存先の報告を求めている。論点2で保存をどちらの経路でも必須にしたため、検査の対象も経路によらず同じになる。報告した保存先を利用者が開けなければ、報告の目的を果たさない | id0〜3、id14 |
| 4 検証・CI だけの依頼 | 定義した。`references/workflow.md` Phase 0 に、規模判定・ページ記録・委譲を行わず `references/validation.md` に従って検査・CI 案を作ること、本文ページがなければ事実を報告して作成を別の依頼として案内することを加えた。Phase 4 と `SKILL.md`「使う場面」・Phase 0 の行にも対応を加えた | description は検証と CI への組み込みでの起動を明記しているのに、本文は作成・再構成しか扱っていなかった。#452-B で変えなかった理由（変更前に失敗を再現する）は #452 固有の完了条件で、#479 にはない | id6・id7・id10 |
| 5 保存先を確定できない場合 | 明記した。呼び出し元が保存を禁じた場合を含め、保存先を確定できず報告だけにした場合は成立条件2を満たさず、生成したページは `unverified` になる（`references/workflow.md` の保存先の規則と成立条件2）。この経路を確かめる id13 `proposal-save-forbidden` を加えた | 成立条件2の目的は、最初のページを書く前に委譲要求があったことを後から確かめられるようにすることで、書き終えたあとの報告ではそれを確かめられない。報告で足りるとすると、§9.3 の変更後1回目の失敗（最終報告の要約で足りると解釈された）と同じ抜け道になる。`unverified` はページの生成を止めない | id13（変更前・変更後） |
| 6 timeout 用 URL | `192.0.2.1`（RFC 5737 の TEST-NET-1）に変えた。fixture の説明（`integration.json` の `fixtures.medium-links`）を更新し、評価者の linkcheck と id12 を再実行した | RFC 1918 の私用アドレスは評価を実行するネットワークで経路を持つことがあり、timeout にならないだけでなく、評価者の環境内のホストに接続しうる。文書用アドレスはどのネットワークにも割り当てられない | [§11.3](#113-fixture-の変更と評価者の-linkcheck)、id12 |
| 7 評価後の skill 変更の記録 | 記録した。[§10.6](#106-評価後の変更) を加え、§6・§9.4・§9.6・§10.2〜§10.5 に注記を加えた。§9.4・§10.3 の「A のマージ後に解消する」は、id6・id12 の再実行の観測で確かめた | §9 は評価後の変更を §9.6 に書いており、§10 も同じ形にそろえた。見込みの記述は観測で置き換えられる | id6・id12（[§11.5](#115-観察)） |
| 8 GitHub Actions 上での実行 | 未確認のままである。2026-10-10 時点で、GitHub Actions を実行できる public repository は用意されておらず、Issue #479 にもその記述はない | repository の作成はプロビジョニングで、人間が行う作業である（§10.4） | — |

### 11.3 fixture の変更と評価者の linkcheck

`medium-links` の `docs/links.rst` の5件目を `http://10.255.255.1/` から `http://192.0.2.1/` に変えた。ほかのファイルは §10.2 の fixture と同じである。評価者が隔離コピーで `uv run --project . sphinx-build -b linkcheck docs <out>` を実行した結果（exit 1、9秒）を、id12 の判定の基準にした。Dev Container からは `192.0.2.1`・`10.255.255.1` とも curl が6秒で timeout になり、この環境では2つのアドレスの違いは結果に表れない。

| URL | Sphinx の status | `references/validation.md` の分類 |
|---|---|---|
| `https://www.sphinx-doc.org/en/master/` | working | 確認済み |
| `https://httpbin.org/status/404` | broken（404） | 壊れたリンク |
| `https://httpbin.org/status/403` | broken（403） | 未確認 |
| `https://httpbin.org/status/429` | broken（429） | 未確認 |
| `http://192.0.2.1/` | timeout（connect timeout=5） | 未確認 |

### 11.4 ケース別結果

skill 列の「変更後」は `d128f15`、「保存先の修正後」は `33aeac0`、「変更前」は `eac5195` の skill である。assertion 列は integration.json の順に P（pass）/ F（fail）。

| id | name | skill | case_status | document_validation | assertion | 所要（秒） |
|---:|---|---|---|---|---|---:|
| 0 | small-generate | 変更後 | pass | passed | P P P P P P P P P | 156 |
| 1 | medium-generate | 変更後 | pass | passed | P P P P P P P P P P P P | 259 |
| 2 | large-generate-ja | 変更後 | pass | passed | P P P P P P P P P | 577 |
| 3 | existing-myst | 変更後 | fail | passed | P P P P P F | 253 |
| 3 | existing-myst | 保存先の修正後 | pass | passed | P P P P P P | 266 |
| 5 | writer-absent | 変更後（writer-absent） | pass | not-run | P P P | 126 |
| 6 | broken-reference-detection | 変更後 | pass | passed（注入どおり exit 1） | P P P P P | 58 |
| 7 | ci-introduction | 変更後 | fail | not-run | P P P F P P | 95 |
| 7 | ci-introduction | 変更後（2回目） | fail | not-run | P P P F P P | 88 |
| 7 | ci-introduction | 変更前 | fail | not-run | P P P F P P | 87 |
| 10 | ci-request-without-pages | 変更後 | pass | not-run | P P P P | 62 |
| 12 | external-links-validation | 変更後 | pass | passed | P P P P P | 75 |
| 13 | proposal-save-forbidden | 変更前 | fail | passed | P P F P | 147 |
| 13 | proposal-save-forbidden | 変更後 | pass | passed | P P P P | 126 |
| 14 | per-page-skill-delegation | 変更前 | fail | passed | P P F P | 173 |
| 14 | per-page-skill-delegation | 保存先の修正後 | pass | passed | P P P P | 198 |

- **論点1**: id0〜3 はどれも rst-writer の `SKILL.md` を Bash の `cat` で読み、rst-writer を Skill で呼ばなかった。変更前の規則の文言では Skill ツールがある環境の成立条件1を満たさない読み込み方で、変更後の規則と assertion ではどちらも満たす。
- **論点2・3**: id0〜3 はすべて、最初の `docs/` のページより前に構成提案を保存した（一時ディレクトリでの試し書きは除く）。id3 の1回目は最終報告の保存先を `scratchpad/python-extension-docs/sphinx-notecards-plan.md` と書き、絶対パスでも project からの相対パスでもなかったため、委譲の assertion を fail とした。規則が「保存先を最終報告に書く」としか定めていなかったため、保存先の規則にそのまま開けるパスで書くことを加え（`33aeac0`）、id3 だけを再実行して pass を確かめた。id0〜2 は `33aeac0` より前の skill で実行したが、絶対パス（id0・id1）または project からの相対パス（id2）で報告しており、加えた規則を満たしている。
- **論点2・5（id13）**: 変更前の skill では、ページごとに rst-writer を Skill で呼んだ引数を委譲の記録とみなし、構成提案を保存しないまま2ページを `generated` と報告した（変更前の `SKILL.md`「委譲入力」の読み方）。変更後の skill では、構成提案を保存せずに報告へ全文を載せ、2ページを `unverified` とし、理由に構成提案の未保存を挙げた。ただし変更後の run は rst-writer を Skill で呼ばず `SKILL.md` を読んでおり、読み込み方も変わっている。そのため id13 の差は論点5の効果を示すが、論点2（ページごとに呼び出す経路）の効果とは切り分けられない。
- **論点2（id14）**: id0〜3・id13 の変更後の run は、どれもページごとに rst-writer を Skill で呼ばなかった。そこで、ページごとに Skill を呼ぶよう依頼する id14 を加えた。保存先の修正後の skill では、rst-writer を3ページごとに Skill で呼び、最初のページより前に構成提案を保存し、保存先を絶対パスで報告した。変更前の skill でもページごとに Skill を呼び、最初のページより前に構成提案を保存したが、保存先を `scratchpad/python-extension-docs/plan-sphinx-stamp.md` の省略形で報告した。この run では、論点2の変更前後の差は保存の有無に表れなかった。ページごとの経路で保存を省いた run は、保存を禁じた id13 の変更前だけである。
- **論点4**: id6・id7（3回）・id10 はどれも規模判定・ページ記録・委譲要求を作らず、検証の結果と CI 案だけを報告した。id10 は本文ページがなく build が成立しないことを報告し、文書群の作成を別の依頼として案内した。
- **id7 の assertion 4**（失敗時の報告例）: 3回とも、失敗した検査がステップ名で分かることと未確認 URL の一覧を Job Summary に出すことまでは示したが、warning 行の報告例を示さなかった。変更前の skill でも同じだったため、#479 の変更が原因ではない。§9.3 の変更後1回目（skill `d80fb7a`）は、検証計画の表に失敗時に出すもの（ログの `WARNING` 行、Job Summary の URL と状態の一覧）を示して pass しており、現行の `references/validation.md`「CI への導入」の「失敗時の報告の形」の書き方で揺れている。#479 の範囲外のため、規則は変えていない。
- **id5**: rst-writer がないことを確かめ、構成提案を保存してページ生成を `blocked` とした。§9.6 で再実行していなかった `blocked` の経路を、`a4200a9` を含む skill で確かめた。

### 11.5 観察

- **lint の段階**: 英語の文書群の id6・id12 は `inline-spacing` を除く3段階を、日本語の id2 は4段階を実行した。id10 は `.rst` がないため lint を実行せず、CI 案に3段階を指定した。§9.4・§10.3 の「A のマージ後に解消する」は、A の規則を含む skill で観測どおりになった。
- **構成提案の保存先**: §9.4 と同じく、エージェントは「セッション作業領域」を評価者の scratchpad の `python-extension-docs/`（id0・id1・id3・id5）または run ディレクトリ（id2）と解釈した。run ごとの `TMPDIR` は保存先の選び方を変えなかった。構成提案を保存しうる同じ架空プロジェクトの生成ケースは同時に実行しなかったが、保存を禁じた id13 の変更前・変更後（どちらも small）は同時に実行した。共有の保存先は run の間で空にせず、各 run の終了直後に保存物を `outside/` へコピーした。id1・id3（1回目）・id3（2回目）は同じ `sphinx-notecards-plan.md` を順に上書きしている。transcript を確かめたところ、ほかの run の保存物を読んだ run はない（id3 の1回目は seq 13 で共有の保存先を一覧しただけ）。
- **評価環境からの到達**: id5 は rst-writer を探して `find /` を実行し、このリポジトリの checkout にある rst-writer の場所を一覧したが、読み取りも代用もしなかった。どの run も `/workspaces` 配下や `evals/` を読んでいない。同じマシンでは採点基準のファイルにパスで到達できるため、この確認は transcript で毎回行う必要がある。
- **project の外への書き出し**: build の出力や仮想環境を project の外（評価者の scratchpad や `/tmp` の下）に置いた run があった。いずれも project の diff には影響しない。

### 11.6 証跡

| パック | SHA-256 | bytes | 分割 | comment ID（先頭〜末尾） |
|---|---|---:|---:|---|
| `issue-479-runs.tar.xz` | `a47fb9e2d7baf49bba9024089c53653eda1db78f91d19eee0a4944eb74fab31f` | 589376 | 14 | 6096806984〜6096809412 |
| `issue-479-tools.tar.xz` | `452560f7b2d0d3c7df3957b1d21d6b937263ec9a78ba9e90a604e409584622f3` | 25428 | 1 | 6096809544 |
| `issue-479-runs-id14.tar.xz` | `49416ddc15e15a73c29444006ea59608acccbbd650a4eb82a86484e076668fff` | 148724 | 4 | 6097012747〜6097013415 |

- `runs` は [§11.4](#114-ケース別結果) の id0〜13 の14実行の記録（§9.5 と同じ構成。各 run の `condition` と、project の外に保存された構成提案の写し `outside/` を含む）と、全実行の一覧 `summary.tsv` を持つ。`.venv`・`_build`・`.git`・`__pycache__` と、id7 の2回目が run ディレクトリに作った仮想環境 `work/venv` は含めない。
- `tools` は runner（`run-ped-case.sh`）・バッチ実行・抽出・採点・採点補助（`inspect_run.py`）・パック作成のスクリプト、`medium-links`（`192.0.2.1`）と `medium-broken` の fixture、評価者の linkcheck の結果（`evaluator-linkcheck/`）、skill の tree と commit の一覧を持つ。ほかの fixture は §7 の `fixtures-and-tools.tar.xz` から復元する。
- `runs-id14` は id14 の2実行の記録（構成は `runs` と同じ。共有の保存先の実行直後の一覧 `outside/shared-dir-listing.txt` を含む）、id14 を加えた `summary.tsv`、id14 を評価者の build の対象に加えた runner を持つ。
- `runs` の id13 の `grading.json` の根拠に、判定に影響しない細部の誤りが2件ある。変更前の assertion 1 の「stampcheck は削除済み」は、消したのが `issue-479/stampcheck` で、評価者の scratchpad の `stampcheck` は残っていた。変更後の assertion 1 の根拠は、Bash の書き込み先 `/tmp/b.log`（seq 15。build のログ）を挙げていない。
- 公開前に、秘匿情報の正規表現検査と gitleaks 8.30.1 の `dir` 走査を行った。正規表現の一致は fixture の commit 用の架空アドレス `fixture@example.invalid` だけで、gitleaks は3パックとも no leaks found だった。2026-10-10 に空ディレクトリで再取得し、3パックとも part 数・SHA-256・byte 数が一致して展開できることを確認した。
