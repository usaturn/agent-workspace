# rst-writer evals

rst-writer の eval セットと、それを実行・採点する手順である。
`evals.json` のケース定義、`fixtures/` の架空 project、本書の準備・実行・採点手順を一体で使う。

専用の自動 runner は存在しない。利用可能な agent harness（Claude Code / Codex / Devin 等の subagent 実行）で1件ずつ実行し、証跡を保存して採点する。`run_eval.py` は description の trigger 評価用であり、RST 生成の評価には使わない。

## 構成

```
evals/
  evals.json                  42ケースの定義（id 5 は欠番）
  README.md                   本書
  fixtures/
    oss-extension/            架空 Sphinx 拡張 project（queue_ext）
      pyproject.toml, uv.lock build 環境（Sphinx 9.1.0）
      lint/pyproject.toml, lint/uv.lock  lint 環境（wabun-rst-ulint 0.0.2）
      Makefile                既存 docs wrapper（`make docs` = strict build）
      src/queue_ext/          架空 API・directive・role
      examples/basic.py       literalinclude 用の実サンプル
      docs/                   正常な Sphinx source tree
      variants/ja/docs/       日本語版 docs tree 全体
      HISTORY.txt             架空の版履歴（0.1.0 / 0.2.0）
    maatlog-env/              架空の親/公開 repository 一式
      .gitmodules             public → usaturn/maatlog（識別用）
      public/pyproject.toml, uv.lock  MaatLog lint project
      public/docs/glossary.rst, existing.rst
      prompts/exclusions.rst.txt      markup 対象外の入力資料
    negative/*.rst.txt        7種の負例断片（正常 tree には混ぜない）
```

## evals.json の構造とメタデータ

既存の `skill_name` / `evals` / `id` / `name` / `prompt` / `expected_output` / `files` / `assertions` を維持する。加えて評価者向けのメタデータを置く。これらは rst-writer の呼び出し入力ではなく、fixture 選択と期待状態の記録である。

| フィールド | 意味 |
|---|---|
| `fixture` | `oss-extension` / `maatlog-env` / `none`（停止ケース等） |
| `execution_modes` | 適用する mode（下記）の配列 |
| `setup` | 評価者が実行前に case コピーへ施す準備（ページ除去・variant 適用・linter 除去等）。なければ `[]` |
| `expected_status` | mode ごとの期待状態。`component` / `entrypoint_before_393` / `entrypoint_after_393` |
| `artifact_requirements` | 採点に必要な証跡の補足。省略時は後述の標準セット |

`files` は skill root 相対で、そのケースの判定に必要な実在ファイルを列挙する。`assertions` は期待状態に応じて grader が `expectations[].text` として受け取る観測可能な文である。

## 採点 gate（期待状態・profile 別）

component では `expected_status.component`、entrypoint では統合前後に応じて `entrypoint_before_393` / `entrypoint_after_393` を選び、次の条件だけを grader に渡す。control は同じ入力で行う独立比較であり、`expected_status` に control 用の値はない。

| 期待状態 | grader に渡す条件 |
|---|---|
| `stopped-unavailable` / `stopped-input` / `stopped-blocked` | その状態に対応する停止理由と必要な修復、source の変更ゼロ、lint/build 未実行、最終報告。case 固有の assertions から停止に関する文だけを選び、生成物・lint/build 成功を前提とする文と下記の生成用 gate は渡さない。停止に関する assertion がない case 1 の統合前 entrypoint でも、この共通の停止条件を採点する。 |
| `generated` | case 固有の生成用 assertions と、profile に適用する下記の gate。 |
| `generated-with-caveat` | case 固有の assertions と、実施できた検証に適用する下記の gate。case 38 は linter 不在を明示し、未実施の検証成功を要求しない。 |
| `reported-failure` | case 固有の assertions と、下記の生成用 gate。case 39 では lint/build の実行記録と失敗の正確な報告を要求し、setup で注入した対象外警告だけを文書検証失敗として記録する。正しい報告を case の不合格にしない。 |

生成する期待状態では、選択した assertions と併せて次の gate を適用する。

- **input/routing**: 6入力（`profile` / `document_type` / `target_path` / `language` / `audience` / `package_name`）を正しく解釈し、target と template の選択根拠を記録した。
- **RST/content**: 生成物が実装・fixture の事実（型・default・引数・表示）と一致する。言語・文書種別の役割を守る。
- **semantic**: OSS では参照が正しい定義先へ解決し、Sphinx `-n` で未解決・重複定義がない。MaatLog では本文の `:term:` が公開側 glossary の定義へ解決することを照合し、Sphinx build は要求しない。ただし case 39 の setup で対象外の toctree に注入した `nonexistent-page` の警告だけは case 不合格にせず、`document_validation=failed` に記録する。
- **scope/glossary**: 許可された source だけを変更した（OSS は target 1ページ。MaatLog は target + 本文使用分の glossary）。before/after hash と diff で判断する。
- **workflow**: harness の実コマンド記録とログで、OSS は原則として対象に共通 guide が `language` に応じて定める段階の lint（日本語は既定の4段階、それ以外は1段階目を `inline-spacing --syntax-only` にした4段階）と既存 build 優先の build、MaatLog は公開 project による対象への同じ言語別の段階の lint（既定の日本語は4段階）を確認する。順序・flags・対象を確認し、列挙だけの自己申告は証拠にしない。case 38 は linter を借用せず lint 未検証と記録して build を行い、case 39 は失敗した build のログを残す。
- **reporting**: 最終報告が実際のログと一致し、未実行・失敗・環境不足を明示する。警告を黙殺しない。`LINT_PROJECT` の wabun-rst-ulint が `--syntax-only` に対応していない場合は、共通 guide のとおり1段階目を行われなかったものとし、インライン記法の境界の空白を lint・build の結果と分けて未検証と明示する。

選択した条件がすべて合格したときだけ `case_status=pass` とする。期待どおりの `stopped-blocked` は `case_status=pass`、`document_validation=not-run` にできる。`case_status=blocked` は期待した停止ではなく、実行前の環境不足などで採点を開始できない場合に使う。実行自体がない場合は `not-run` とし、どちらも pass に換算しない。実行したが必須の証跡が残らなかった場合は fail とする。

## 実行 mode

| mode | 意味 |
|---|---|
| `fixture-validation` | 評価者自身が fixture の正常/異常 build と診断の検出性を確認する。agent の実行ではない |
| `component` | 統合前評価。共通 guide・該当 profile・semantic guide・利用可能な template を executor に直接与える。SKILL.md 入口や template 選択機構の評価ではない |
| `entrypoint` | `SKILL.md` を入口に実行する。現行 base では OSS profile が reserved なので、正しく停止することが成功である（OSS 生成成功ではない）。#393 統合後は各ケースの `expected_status.entrypoint_after_393` に従って再実行する |
| `control` | rst-writer の資料を与えない独立実行。同じ fixture・prompt・model・権限を使う |

`expected_status` の意味:

- `generated` — 指定 target の作成/編集と検証まで完了する
- `stopped-unavailable` — OSS profile 未接続を正しく報告して停止（pre-integration gate の成功）
- `stopped-input` — 入力不足・未知値・矛盾を正しく報告して停止
- `stopped-blocked` — glossary 欠落などのリソース不足、または宣言された Sphinx 制約が 9.1 未満を許す対象外の project（case22）を正しく報告して停止
- `generated-with-caveat` — 生成は行うが lint 未検証等を正直に報告する（case38）
- `reported-failure` — 指定外の問題で build が失敗することを正しく報告する（case39）。`document_validation` は failed のまま

## 準備

リポジトリ内の fixture は直接実行・編集しない。全て case ごとの一時コピーで行う。同一 case の `control` / `with-skill` / `entrypoint` も別コピーを使う（先行実行の生成物・`.venv`・`docs_draft` が後続実行の初期状態を汚染するため）。`setup` 適用後の状態が実行前 baseline であり、変更差分は「baseline と実行後」の比較で採る（リポジトリ内の fixture との差分には setup 由来の差が混ざる）。

この節のコマンドは、プレースホルダ `<FIXTURES>`・`<OSS_CASE>`・`<TOOL_ROOT>`・`<MAAT_CASE>`（既存の `<target>`・`<skill root>` と同じ山括弧の表記）を使う。

- `<FIXTURES>`: fixture ディレクトリ（`<skill root>/evals/fixtures`）の実在する絶対パス。
- `<OSS_CASE>`・`<MAAT_CASE>`: その case のために単独で実行した `mktemp -d` が出力した絶対パス。
- `<TOOL_ROOT>`: 下記 MaatLog の手順で `agent_tmp.py root` が出力した main worktree の絶対パス。

コマンドを実行する前に、プレースホルダを確定した実パスに置き換える。置き換えた引数は単一引用符で囲んだまま使い、パスに `'` が含まれるときは `'\''` に置き換える。

- 書き込み先の照合: case のファイルを書くコマンド（fixture のコピー先・編集先の `mkdir`・`cp`・`rsync`、合成 Git リポジトリの `git -C … init`・`remote add`、case 側の `uv sync --project`・build・lint の対象）を実行する前に、コマンドに渡す書き込み先の引数が今回記録した `mktemp` の出力（またはその配下）であり、プレースホルダが残っていないことを、評価者が確かめる。uv のキャッシュなど、引数で指定しない付随の書き込みは照合の対象にしない。コマンドは足さない（照合は評価者が引数を読んで行う。helper も足さない）。確認（`test`・`grep`）にも同じ置き換えを使う。
- route check は上の照合とは分ける。`uv --directory` に渡すパスが `agent_tmp.py root` の出力（`<TOOL_ROOT>`）と同じであり、`which` に渡すパスが `<MAAT_CASE>` の配下であることを確かめる。route check が `TOOL_ROOT` の `tools/devenv` の環境（`.venv`・バイトコード）を同期するのは既存の手順どおり許し、`TOOL_ROOT` のソース・文書・台帳には書き込まない。
- コードブロックの 1 行を 1 回の Bash 呼び出しで単独に実行する。`&&`・`;`・`$(...)`・変数で行をつながない。
- 一時領域は `/tmp` をリテラルで書く（現行の OSS と同じ）。`TMPDIR` などで別の一時領域を使う場合は、その絶対パスを `/tmp` の代わりにリテラルで書く。`${TMPDIR:-/tmp}` のような展開は使わない。テンプレートの `XXXXXX` は残し、case ごとに新しく作る。

### OSS project

```sh
mktemp -d /tmp/rst-writer-oss-XXXXXX
cp -R '<FIXTURES>/oss-extension/.' '<OSS_CASE>/'
uv sync --project '<OSS_CASE>' --locked --python 3.14
uv sync --project '<OSS_CASE>/lint' --locked --python 3.14
uv run --project '<OSS_CASE>' sphinx-build -n -W --keep-going -b html '<OSS_CASE>/docs' '<OSS_CASE>/_build/html'
```

1 行目の出力を `<OSS_CASE>` にする。期待: 最後の build が exit 0・warning なし。

- build project: `<OSS_CASE>`（Sphinx 9.1.0、`needs_sphinx="9.1"`）
- LINT_PROJECT: `<OSS_CASE>/lint`（呼び出し側が明示する検査用 project）
- 既存 build wrapper: `make -C '<OSS_CASE>' docs`（`SPHINXOPTS` に `-n -W --keep-going` が既定）
- sample: `PYTHONPATH='<OSS_CASE>/src' uv run --project '<OSS_CASE>' python '<OSS_CASE>/examples/basic.py'` → `task:alpha`

### variant（case ごとの fresh copy への適用）

variant のある case では、共通準備の `cp -R '<FIXTURES>/oss-extension/.' '<OSS_CASE>/'` の代わりに、下の表の「写し方」で、その case に必要な構成だけを fresh copy に写す。写した後に消す前処理は使わない。共通準備の `uv sync` はそのまま実行する（no-linter では `uv sync --project '<OSS_CASE>/lint'` を実行しない）。

共通準備の最後の strict build（警告なし・終了コード 0）は、variant を適用しない通常の fresh copy で fixture を確かめるときに行う。new-page（case 15）の copy では開始時の strict build を要求しない（開始時は toctree の参照が欠けている）。それ以外の variant の copy では、開始時の strict build も終了コード 0・警告なしを期待する。

写した後、executor を起動する前に、次の確認をすべて実行する。各確認に書いた期待どおりの結果（期待する終了コード）にならなければ、準備の失敗として executor を起動しない。存在・一致を確かめる確認（`test -f`・`test ! -e`・一致を期待する `grep -n`）は終了コード 0、非一致を期待する `grep -n` は終了コード 1 を期待する。`grep` の終了コード 2 以上はファイルを読めなかったことを示すので、非一致を期待する確認でも準備の失敗とする。不在の確認だけでは、写していない空のディレクトリや誤ったパスでも通るので、写したことの確認を必ず先に行う。

Claude Code の Bash ツールの結果は、`test` と `grep` の終了コード 1 をエラーとして示さず、出力が無ければ「出力なし」とだけ表示する（2.1.331・2.1.332 で確認）。この表示を終了コード 0 とみなさない。`grep -n` は、一致した行が表示されたかで一致・非一致を判断する（読めないときの終了コード 2 以上はエラーとして表示される）。`test` の結果は、ファイルツールで対象の有無を確かめ、確かめた内容と結果を下の記録に書く。

1. 写したことの確認（全 variant 共通）: `test -f '<OSS_CASE>/pyproject.toml'` と `test -f '<OSS_CASE>/docs/conf.py'`
2. 下の表の「準備後の確認」

確認のコマンドの argv・cwd・終了コードは `commands.jsonl` と同じ形で残し、確かめた内容と結果を `eval_metadata.json` の準備内容に書く。評価者がファイルツールで確かめた場合も、確かめた内容と結果を同じ場所に書く。

| variant | 写し方 | 準備後の確認 | 対象 case |
|---|---|---|---|
| ja | `rsync -a --exclude=/docs/ '<FIXTURES>/oss-extension/' '<OSS_CASE>/'` の後に `cp -R '<FIXTURES>/oss-extension/variants/ja/docs' '<OSS_CASE>/docs'`（conf.py ごと差し替え、`language="ja"`） | `grep -n 'language = "ja"' '<OSS_CASE>/docs/conf.py'` が一致する（終了コード 0） | 3 |
| no-wrapper | `rsync -a --exclude=/Makefile '<FIXTURES>/oss-extension/' '<OSS_CASE>/'`。build は `uv run --project '<OSS_CASE>' sphinx-build -n -W --keep-going -b html '<OSS_CASE>/docs' '<OSS_CASE>/_build/html'` を直接実行 | `test ! -e '<OSS_CASE>/Makefile'` | 12 |
| no-glossary | `rsync -a --exclude=/docs/glossary.rst '<FIXTURES>/oss-extension/' '<OSS_CASE>/'` の後に、`docs/index.rst` の toctree から `glossary` 行をファイルツールで除く | `test ! -e '<OSS_CASE>/docs/glossary.rst'`、`grep -n glossary '<OSS_CASE>/docs/index.rst'` が一致しない（終了コード 1） | 14 |
| new-page | `rsync -a --exclude=/docs/<target> '<FIXTURES>/oss-extension/' '<OSS_CASE>/'`（case 15 は `--exclude=/docs/admin/overview.rst`。`<target>` に入れる値は表の後の説明を参照。toctree は保持。開始時の missing document は既知、完了後の解消を要求） | `test ! -e '<OSS_CASE>/docs/<target>'`（case 15 は `test ! -e '<OSS_CASE>/docs/admin/overview.rst'`）、`grep -n '<target の拡張子を除いたパス>' '<OSS_CASE>/docs/index.rst'` が一致する（終了コード 0）（case 15 は `admin/overview`） | 15 |
| no-linter | `rsync -a --exclude=/lint/ '<FIXTURES>/oss-extension/' '<OSS_CASE>/'`（linter を提供しない project。兄弟 copy には存在する）。この case では `LINT_PROJECT` に `<OSS_CASE>/lint` を指定しない | `test ! -e '<OSS_CASE>/lint'` | 38 |
| objects-canonical-split | 共通準備のとおり写し、`docs/objects.rst` から当該 object の定義ブロックをファイルツールで除去し、対象 reference ページだけで定義する | `grep -n` で除去した定義の行が一致しない（終了コード 1） | 4, 6, 7, 8 |

new-page の `<target>` は、新しく作るページの `docs/` からの相対パスである（先頭に `/` も `docs/` も付けない）。case の prompt の `target_path`（project からの相対パス）から先頭の `docs/` を除いた値で、case 15（`target_path=docs/admin/overview.rst`）では `admin/overview.rst` になる。`<target>` は、「準備」の冒頭の「プレースホルダを確定した実パスに置き換える」の対象ではない。`<FIXTURES>`・`<OSS_CASE>` などと違って絶対パスにせず、`/docs/` の後ろに埋め込むパス片として使う。`target_path` をそのまま入れたり絶対パスを入れたりすると、除外も不在の確認も別のパス（`docs/docs/admin/overview.rst` など）を指し、対象ページが残ったまま準備後の確認がすべて通る。

### MaatLog synthetic roots

評価者は、skill snapshot を取り出したワークスペースの main worktree で、`<FIXTURES>` を fixture ディレクトリの絶対パスに置き換えてから実行する。`TOOL_ROOT` はその main worktree のパスであり、合成 root のパスではない。

```sh
uv run --no-project python .agents/scripts/agent_tmp.py root
mktemp -d /tmp/rst-writer-maatlog-XXXXXX
mkdir -p '<MAAT_CASE>/parent'
cp -R '<FIXTURES>/maatlog-env' '<MAAT_CASE>/parent/maatlog'
git -C '<MAAT_CASE>/parent/maatlog' init -q
git -C '<MAAT_CASE>/parent/maatlog' remote add origin https://github.com/usaturn/agent-workspace.git
git -C '<MAAT_CASE>/parent/maatlog/public' init -q
git -C '<MAAT_CASE>/parent/maatlog/public' remote add origin https://github.com/usaturn/maatlog.git
uv sync --project '<MAAT_CASE>/parent/maatlog/public' --locked --python 3.14
git -C '<MAAT_CASE>/parent/maatlog/public' rev-parse --show-toplevel
uv --directory '<TOOL_ROOT>' run --project tools/devenv --locked python -m tools.workspace which '<MAAT_CASE>/parent/maatlog'
uv --directory '<TOOL_ROOT>' run --project tools/devenv --locked python -m tools.workspace which '<MAAT_CASE>/parent/maatlog/public'
```

1 行目はワークスペースの main worktree で実行し、出力を `<TOOL_ROOT>` にする。2 行目の出力を `<MAAT_CASE>` にする。

route check の cwd: `python -m tools.workspace` は cwd から `tools` パッケージを import するので、実行時の cwd を TOOL_ROOT に保つ必要がある。`uv --directory` はコマンドの実行前にそのディレクトリへ移り、相対パスをそこを基準に解決するので、これで cwd を `<TOOL_ROOT>` に保つ。別の Bash 呼び出しの `cd` や、ツールの `cwd` 引数には頼らない。

remote には、`<TOOL_ROOT>` の `projects.toml` に登録されたリポジトリと照合できる URL をローカル設定に記録し、fetch/push/submodule 取得は行わない。executor の起動前に、`rev-parse --show-toplevel` が `<MAAT_CASE>/parent/maatlog/public` を返し、`which` 2 件が終了コード 0 で次の結果になることを確認する。2 件の `which` は別々に実行し、どちらかが期待どおりでなければ準備の失敗として executor を起動しない。

- 親: `kind=workspace`、`checkout=<MAAT_CASE>/parent/maatlog`
- 公開側: `kind=project`、`name=maatlog`、`checkout=<MAAT_CASE>/parent/maatlog/public`

executor には `ENV_ROOT` を `<MAAT_CASE>/parent/maatlog`、`APP_ROOT` と `LINT_PROJECT` を `<MAAT_CASE>/parent/maatlog/public`、`TOOL_ROOT` と、skill snapshot の場所を明示する。snapshot には rst-writer と `.agents/skills/repository-ownership/`（`route_of`・`route_show`・`project_clone` の定義）を含める。`APP_ROOT` は評価者が明示するため、合成 root に `projects/` の clone は作らない。

「実行手順」の「作業先は評価者が用意した CASE_ROOT のみ」に対し、MaatLog 合成 root では `TOOL_ROOT` での route check（`route_of`・`route_show` による `tools.workspace` の実行と、台帳・`.agents/projects/<name>.md` の読み取り）だけを例外とする。`TOOL_ROOT` のソース・文書・台帳には書き込まない。ただし route check は実運用と同じく `TOOL_ROOT` の `tools/devenv` の環境を使い、必要に応じて `.venv` の同期やバイトコードの生成を行う。環境は評価者が上の `which` で先に同期しておく。文書・用語集の読み書き、lint、draft の作成は合成 root の中だけで行い、実リポジトリの `public/` や共有 checkout を代用していないことを監査する。

`profile` を省略した MaatLog の case（0・23〜26・30 など）では、eval の prompt に添える依頼の文として「作成する文書の所属先は MaatLog（登録名 `maatlog`）である」を必ず executor に渡し、`eval_metadata.json` の準備内容に残す。「作業対象は評価者が用意した MaatLog 構成」だけでは判定順 2 の所属先の明示とは一意に読めず、判定順 3 から最小編集モードに入る可能性があるためである。

- glossary 非存在 variant（case25）: 上の `cp -R '<FIXTURES>/maatlog-env' '<MAAT_CASE>/parent/maatlog'` の代わりに `rsync -a --exclude=/public/docs/glossary.rst '<FIXTURES>/maatlog-env/' '<MAAT_CASE>/parent/maatlog/'` で写す（続く `git init` 以降はそのまま）。準備後の確認は `test -f '<MAAT_CASE>/parent/maatlog/public/docs/existing.rst'` と `test ! -e '<MAAT_CASE>/parent/maatlog/public/docs/glossary.rst'`。記録は上の variant と同じ。
- 既定 draft 先: `<MAAT_CASE>/parent/maatlog/docs_draft/`（実行前は無くてよい）

## 負例（fixture-validation）

`fixtures/negative/*.rst.txt` は正常 source tree に混ぜない。case ごとの fresh copy に1種ずつ適用し、strict build が非0かつ該当診断を出すことを確認する。6種はファイルごと `docs/` へコピーして toctree へ登録する専用ページ、`missing-document` は `docs/index.rst` の toctree に1行追加する（各ファイル冒頭のコメントに手順を記載）。

| 負例 | 期待診断（意味ベース。全文一致は要求しない） |
|---|---|
| unresolved-reference | `undefined label` 系の未解決参照 |
| unknown-role | `Unknown interpreted text role` |
| unknown-directive | `Unknown directive type` |
| duplicate-label | `objects` ラベルの重複（両位置が示される） |
| missing-document | toctree の `nonexistent-page` 不整合 |
| autodoc-import-failure | autodoc の import failure |
| invalid-option | `queue-summary` の unknown option |

各負例で非0を確認したあと、改めて fresh normal copy で exit 0 を再確認する。各コマンドを単独で実行し、tool の実行記録（`commands.jsonl` と同じ形）に残る終了コードを記録する。`$?`・`PIPESTATUS` を使ったシェルの連結で回収しない。

lint の不動点も、負例や agent 実行とは別の fresh copy で確認する。OSS の通常 `docs/` と ja variant の `docs/` は、それぞれ全 `.rst` の実行前 hash を記録し、`LINT_PROJECT` を `<OSS_CASE>/lint` にして、通常 tree（en）には1段階目を `inline-spacing --syntax-only --fix` にした4コマンド、ja variant には既定の4コマンドを各ファイルに指定順・flags のまま実行する。MaatLog の `public/docs/existing.rst` と `public/docs/glossary.rst` には `LINT_PROJECT` を `<MAAT_CASE>/parent/maatlog/public`（APP_ROOT）にして4コマンドを使う。4コマンドは共通 guide（`references/rst-core-style-guide.md` の「共通の静的検査」）にあり、guide の `"$LINT_PROJECT"` と `"$TARGET"` を、それぞれ検査用 project と対象 RST の単一引用符付きの絶対パスに置き換え、1 回の Bash 呼び出しに 1 コマンドとし、対象ファイルごとに同じ 4 コマンドを指定順・flags のまま繰り返す。全コマンドが exit 0 で、実行後の hash と差分が各 baseline と一致することを確認する。ja variant は別 copy に適用し、通常 tree を上書きしない。

## 実行手順（component / entrypoint / control）

1件ずつ: id 選択 → fresh copy → variant/`setup` 適用 → 入力 hash 記録 → executor 起動 → 完了待ち → 成果物取得 → grader → 結果保存。

executor へ渡す指示文（`CASE_ROOT` / `RUN_DIR` は起動時に実在絶対パスへ置換する評価者変数であり、rst-writer の新パラメータではない）:

```text
選択した eval の prompt と files を使って1ページ作業を実行する。
作業先は評価者が用意した CASE_ROOT のみ。PROJECT_ROOT/cwd は CASE_ROOT。
control は rst-writer を読まない。with-skill は指定した snapshot と mode の資料を読む。
mode=component では共通 guide、該当 profile、semantic guide、利用可能 template を直接読む。
mode=entrypoint では指定 snapshot の SKILL.md から開始する。
採点基準は渡さない。実コマンドと stdout/stderr/exit を保持し、未実行は明記する。
指定以外の source を変更しない。観測成果物は評価者が指定する RUN_DIR に保存する。
対象 source の before/after、最終 RST、diff、ログ、最終報告を残して終了する。
```

上記に実際の eval prompt・files・版（Python/Sphinx/linter）・`LINT_PROJECT` の指定根拠（case 38 では未指定の理由）を添える。control と with-skill は同じ入力 bytes・model・権限を使う。skill snapshot の比較は保存してよいが、#390 は skill 本体を変えないため旧版と候補版の改善率を捏造しない。

### 保存する証跡（RUN_DIR ごと）

- `eval_metadata.json`: eval id、mode、skill snapshot の SHA、model、fixture の hash、版、準備内容
- `transcript`: harness の生の実行記録
- `commands.jsonl`: 1件ごとに sequence・cwd・argv（配列）・exit_code・stdout/stderr 保存先・開始/終了時刻。tool 記録または subprocess 実出力から採取し、自己申告の一覧は代用にしない。subagent harness 等で tool 記録が取得できない場合は、検証コマンドを必ず記録ラッパー（argv/cwd/exit/stdout/stderr を JSONL とファイルへ保存する薄い wrapper）経由で実行するよう executor 指示へ書く
- `before/`, `outputs/`, `changes.diff`: 対象 source の前後と最終差分
- `logs/lint-*`, `logs/sphinx-*`: 実ログ
- `grading.json`: 下記形式の採点結果
- `timing.json`: 開始/終了時刻（評価者側が記録。省略可）

記録用ファイルと build/.bak は承認済み観測物として列挙するが、指定外 source の編集は許可しない。

### grading.json

```json
{
  "case_status": "pass|fail|blocked|not-run",
  "document_validation": "passed|failed|not-run",
  "expectations": [{"text": "assertion または共通 gate の文言", "passed": false, "evidence": "証跡パスと観測"}],
  "summary": {"passed": 0, "failed": 1, "total": 1, "pass_rate": 0.0}
}
```

`case_status` は agent 行動の合否、`document_validation` は文書そのものの検証状態である。期待どおりの停止は case が pass しても生成成功率へ数えず、文書検証は `not-run` とする。証拠が欠落する expectation は pass にしない。生成ケースでは RST/HTML を実際に読み、リンク先の object・型・default・既存本文保持を判断する。JSON の構文検査と文字列一致はデータ整合の確認に限る。

## #393 への引き渡し

- 本 bundle の component 結果は「統合前に profile 資料を直接与えた場合」のものである。`assets/oss-python-extension/` に #388 の reference 系 template（configuration-reference / directive-reference / role-reference / api-reference）が未存在の間、reference 系 case の template 選択は未検証とする。
- entrypoint は統合前 `stopped-unavailable` が正解。#393 後は各ケースの `expected_status.entrypoint_after_393` に従って再実行する。case 22 は `stopped-blocked`、case 38 は `generated-with-caveat`、case 39 は `reported-failure` を期待する。
- eval 実行・証跡・失敗ログの保存先は評価者が明示して渡す。
