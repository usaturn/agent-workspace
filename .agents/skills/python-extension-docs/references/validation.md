# 文書群の品質検証方針

`python-extension-docs` が文書群レベルの検査の分離・判定・結果集約と、対象プロジェクトの CI への導入方針を決めるときの判断基準を定義する。`workflow.md` の Phase 2（検証計画）と Phase 4（検証結果の集約）で参照する。

単一ページの lint・build は writer が実行・報告する。本ファイルはその規則を複製せず、文書群としての検査だけを定める。

## 3つの検査の分離

文書群の検査は次の3つに分けて実行・記録する。ある検査の失敗・未実行を別の検査結果で埋め合わせない。

1. **警告を失敗にする HTML build**: 対象プロジェクトの既存 docs build（Makefile・tox・nox・uv 等の wrapper）を優先し、`SPHINXOPTS` 等の既存の option 渡し方を使う。wrapper がない場合だけ、確認済みの Sphinx 環境で `sphinx-build -W --keep-going -b html SOURCE BUILD` を候補にする。
2. **内部参照検査**: `-n`（nitpicky）で未解決の `:ref:`・`:py:`・`:term:`・`:confval:` 等の内部参照を検出する。HTML build と分けて結果を記録する。
3. **外部 linkcheck**: `sphinx-build -b linkcheck` で外部 URL を検査する。

## 外部 linkcheck の判定

- 403・429・timeout・接続失敗は「未確認」として、対象 URL と観測した応答を記録する。
- `linkcheck_ignore` への全面追加で回避したり、未確認を成功として報告したりしない。
- 再試行しても解決しないものは未確認のまま残し、確認できた URL と区別して報告する。

## API import と警告の扱い

- autodoc の import 失敗（モジュール不在・import path 未設定等）は警告→失敗として残し、隠さない。
- 対象プロジェクト側に起因する問題は blocker として報告する。`conf.py`・依存・対象コードを検証側で直して回復しない。
- 対象の既存の警告抑制設定（`suppress_warnings`・`nitpick_ignore`・`linkcheck_ignore`）を把握し、新たな抑制を追加して成功に見せない。

## RST 静的検査

文書群側で RST の静的検査が必要な場合は、rst-writer の `references/rst-core-style-guide.md` が `language` に応じて定める `wabun-rst-ulint` の段階を指定順で使う。日本語のページは `inline-spacing` → `strong-spacing` → `sentence-breaks` → `heading-width` の4段階、それ以外のページは1段階目を `inline-spacing --syntax-only` にした4段階である（wabun-rst-ulint 0.0.2 以降）。英語の文書群の CI には `inline-spacing --syntax-only --check` を入れ、`--syntax-only` の無い `inline-spacing --check` を入れない。`LINT_PROJECT`（次の段落）の wabun-rst-ulint が 0.0.2 より古い（`--syntax-only` を付けると `unrecognized arguments: --syntax-only` を表示して終了コード 2 になる）場合は、CI 案に依存の更新（`wabun-rst-ulint>=0.0.2` への変更と lock の更新）を含める。その更新の前にローカルで行った検査では、1段階目を検査が行われなかったものとし、インライン記法の境界の空白を未検証として報告する（rst-writer の `references/rst-core-style-guide.md` の「`--syntax-only` を使えない lint project」に従う）。編集を伴う場合は実行する全段階に `--fix` を付け、最終段階のみ `--backup-suffix .bak` を付ける。`.bak` を含む作業前状態の記録と今回生成物の後始末は rst-writer の `SKILL.md`（作成・編集と検査の節）に従う。既存の `.bak` や対象外ファイルを上書き・削除するおそれがある場合は実行前に停止し、lint 未検証として報告する。

検査用 Python project（`LINT_PROJECT`）の確定は writer 仕様と同じ規則に従う: 対象プロジェクト自身が `wabun-rst-ulint` を提供するならそれを使い、呼び出し側の明示指定があればそれを使い、いずれも得られなければ lint 未検証として明示する。他の project を暗黙に借用せず、作業者側で一時的な検査環境を新設しても（`uv run --with` 等の一時実行を含む）`LINT_PROJECT` 確定の扱いにしない。確定規則は rst-writer の `references/profiles/oss-python-extension.md` に、順序・フラグの根拠と詳細は同 `references/rst-core-style-guide.md` に定義されている。

## CI への導入

- 対象プロジェクトの既存 CI・build を尊重し、既存ジョブの置き換えではなく docs 検査の追加・段階導入を提案する。
- 導入時は、実行方法（既存 wrapper の呼び出し方）と、失敗時の報告の形（どの検査がどう失敗したか・未確認 URL の一覧）を具体的に示す。
- 本ガイドは対象プロジェクト向けの方針であり、本リポジトリの `.github/workflows`・依存ファイルを変更しない。

## 検証結果の集約

- `workflow.md` Phase 4 のページ別状態（`generated` / `blocked` / `unverified`）に加え、文書群検査の3区分それぞれの実行コマンド・終了値・結果を記録する。
- 未実行の検査・未解決の参照・未確認の URL を成功として報告しない。
- toctree 登録や build 統合など writer 仕様外の作業は残作業として列挙し、ページの生成状態と混ぜない。
