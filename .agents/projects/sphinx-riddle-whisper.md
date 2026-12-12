# sphinx-riddle-whisper（usaturn/sphinx-riddle-whisper）の規則

`projects.toml` の `[projects.sphinx-riddle-whisper]` に登録したリポジトリの規則。作業の前に `repository-ownership` が読ませる。

## 概要と互換性

Sphinx の用語集（glossary）の定義を、用語の参照にホバー・クリックしたときのポップアップに全文で表示する Sphinx 拡張。PyPI で公開する。パッケージ本体・テスト・文書・JS の開発用ツールはこの公開リポジトリに置き、開発環境・エージェントの設定はワークスペースに置く。

- Python は Sphinx がサポートする範囲をサポートする。現在は `requires-python = ">=3.11"`、Sphinx 9 系
- ワークスペースは 3.14 未満の Python をローカルに入れない。ローカルの検証は Python 3.14 だけで行い、py311〜py313 は公開 CI の `test` ジョブ（tox）で確かめる。旧版で確かめる必要がある場合だけ、`.devcontainer/README.md` の「3.14 未満で互換性を確認する場合」に従う
- 依存の下限を上げるなど、サポートする Python・Sphinx の範囲を狭める変更は、Issue と PR で明示する
- 型検査は ty（`ty check`。対象と規則は `pyproject.toml` の `[tool.ty.*]`）を使う。ruff の `target-version` は `py311`

## 準備と作業場所

既定の clone は `projects/sphinx-riddle-whisper`。`prepare` の setup は `uv sync --locked --all-groups` と `yarn install --immutable`。clone 自身は編集せず、その最新の `origin/main` から親の `.claude/worktrees/` に作った worktree で作業する。新しい worktree には `.venv` と `node_modules` が無いので、下の「検証」の手順で作る。

編集・検証・commit の前に、worktree の root で `repository-ownership` の `assert_working_root sphinx-riddle-whisper` を実行する。Issue / PR は常に `--repo usaturn/sphinx-riddle-whisper`。

公開リポジトリなので、Issue・PR・commit message に、ワークスペースの非公開の内容（private な Issue の詳細、ローカルのパス、引き継ぎ資料）を書かない。ワークスペースの Issue は番号へのリンクだけにする。

`.gitignore` は AI 用の設定（`.agents`・`.claude`・`.mcp.json`・`CLAUDE.md`）と `.devcontainer` を無視している。これらをこのリポジトリに足さない。

## 検証

PR の検証は [AGENTS.md「PR の検証」](../../AGENTS.md#pr-の検証) に従う。`projects.toml` に `required_checks` があるため、push 前にローカルで全件の `verify` を実行する必要はない。push 前に下の [公開前の秘密検査と CI](#公開前の秘密検査と-ci) の手順で秘密検査を行い、検査した SHA を push する。PR の公開後と追加の push 後は、PR の最新 HEAD で `projects.toml` の `required_checks` がすべて成功したことを確かめる。

CI を手元で再現するときや失敗を切り分けるときは、worktree の root で `./scripts/ci/verify.sh full` を使う。登録の `verify`（`./scripts/ci/verify.sh`）と同じ検査で、引数を省くと `full` になる。以下の「最終の検証」は、手元で全件を確かめる場合を指す。開発中は個別のテストや静的検査を必要に応じて実行してよい。

```bash
./scripts/ci/verify.sh full
```

- 公開 CI の `lint`・`test`・`docs`・`audit-and-package` と同じ手順を、CI のジョブの順（`uv lock --check`・`uv sync --locked --all-groups` → ruff・`ty check` → `corepack yarn install --immutable`・`corepack yarn lint`・`corepack yarn test` → pytest → `sphinx-build -W docs` → `uv audit --locked` → `uv build`・`twine check --strict`）に実行し、最初に失敗した手順で止まる。すべて成功なら 0、失敗した手順があればその終了コードで終わる。受け付けるプロファイルは `full` だけで、ほかの名前・空文字列・2 つ以上の引数は、何も実行せずに 64 で終わる
- 新しい worktree の `.venv` と `node_modules` は、この中の `uv sync` と `corepack yarn install` が作る
- 標準入力を閉じ、`COREPACK_ENABLE_DOWNLOAD_PROMPT=0` を設定するので、端末から実行しても確認で止まらない。uv の Python の選択は呼び出し元の環境に従う（Dev Container は `UV_PYTHON_PREFERENCE=system`）
- `sphinx-build` と `uv build` の出力は一時ディレクトリに置き、終了時に消す。実行の前後で `git status --porcelain` が変わらないことを確かめる
- 含まない検査: py311〜py313（公開 CI の `test` ジョブの tox）、CodeQL・zizmor、`secret-scan`。これらは PR の公開 CI で確かめる（下の「公開前の秘密検査と CI」）
- 開発中の関連検査は `uv run --locked pytest <対象>`・`uv run --locked ruff check`・`uv run --locked ty check`・`yarn lint`・`yarn test`。最終の検証は `verify.sh full` の 1 回の実行で行い、個別のコマンドで代用しない
- tox を手で実行するときは `-x venv_redirect=false` を付ける。tox 4.66 以降は、`.venv` ディレクトリが無いと PEP 832 の `.venv` リダイレクトファイル（中身は `.tox/<env>`）を書く。このファイルは `.gitignore` の `.venv/` に一致せず未追跡として残り、後の `uv sync` を「ディレクトリのはずがファイル」で失敗させる

## 公開前の秘密検査と CI

commit 後・push 前に、`repository-ownership` の `scan_before_push sphinx-riddle-whisper <base-remote> <base-branch>` を実行する。公開 CI の `secret-scan` と同じ base の `.gitleaks.toml` と、Dev Container に導入済みの Gitleaks で、未公開の commit を検査する。base の値は `repository-ownership` の「公開前の秘密検査」の決め方に従う。作業ツリーの設定・環境変数・inline の allow コメントでは検査を緩められず、作業ツリーに `.gitleaksignore` があれば止まる。関数の定義と `TOOL_ROOT` は、`repository-ownership` の route check のブロックと同じ Bash 呼び出しで設定する。

検査に成功したときだけ、検査した commit の SHA が標準出力に出る。その SHA をそのまま、自分が作った新しい feature branch に push する。検査の後に変わった HEAD を push しない。検出・設定の取得・scanner の失敗を成功扱いしない。

```bash
SCANNED_SHA="$(scan_before_push sphinx-riddle-whisper <base-remote> <base-branch>)" && [[ -n "$SCANNED_SHA" ]] \
  && git push -u origin "${SCANNED_SHA}:refs/heads/<branch>"
```

公開 PR では、PR の最新 HEAD で `projects.toml` の `required_checks` がすべて成功したことを確かめる。ruleset `main-required-checks` も同じチェック（`secret-scan` を含む）を必須にしている。`secret-scan` は `pull_request_target` で base の定義と設定を使って動き、PR の head commit にチェックとして付く。登録したチェックが付かない場合や結果が成功以外の場合は、成功扱いにしない。ワークスペースの CI 免除（`ci_required = false`）は適用しない。

## 文書と JS

- 利用者向けの文書は英語と日本語の 2 つを作り、片方だけを更新しない（`README.rst` と `README.ja.rst`）。`docs/` は拡張のドキュメント兼デモで、CI の `docs` ジョブが `sphinx-build -W` でビルドする
- JS（`src/sphinx_riddle_whisper/static/`）の lint とテスト（`tests/js/`、`node --test` と jsdom）は開発用で、wheel には入らない。yarn は `package.json` の `packageManager`（yarn 4.17.0、SHA-512 付き）を corepack で使う。`nodeLinker` は `node-modules`。npm を使わず、`package-lock.json` を作らない

## rst-writer の profile

既定 profile は指定しない。`maatlog` は MaatLog の用語集・配置専用である。`oss-python-extension` は、依存の Sphinx 制約の下限が 9.1 未満のプロジェクトを対象外として停止する（`.agents/skills/rst-writer/references/profiles/oss-python-extension.md`）。このリポジトリは `sphinx>=9`（下限 9.0）なので使えない。RST の作業で profile が必要なら、その不足を報告して確認する。新しい profile の追加や Sphinx の下限の変更は別の変更とする。

## devenv から移した開発手順

usaturn/sphinx-riddle-whisper-devenv（`f6a183b`）にあったエージェント用のスキルとサブエージェントは移していない。この節には、それらが前提にしていたこのリポジトリ固有の事実だけを書いた（usaturn/agent-workspace#664）。devenv の 50 ファイルの処置の一覧は、同じ Issue のコメントにある。

### TDD の進め方

テストファーストの実装は superpowers の `test-driven-development` に従う。Task を分けて進める場合は `subagent-driven-development` か `executing-plans` を使う。devenv の `tdd`・`tdd-js` のドライバとサブエージェント（`tdd-*`・`tdd-js-*`）は無いので、それらを前提にしない。

### JS の TDD

- Green は `yarn test` と `yarn lint` の両方が成功したときとする。テストが通っても `yarn lint` が失敗すれば Green ではない。`yarn lint` は出荷する `src/sphinx_riddle_whisper/static` と `tests/js` の両方を検査し、危険な HTML の代入（no-unsanitized）、`javascript:` の URL（no-script-url）、`eval` 系を禁止する
- `tests/js` も lint の対象なので、Red でテストを書く時点で lint を通る形にする（理由は `eslint.config.mjs` のコメントにある）
  - 攻撃の HTML は、要素の `innerHTML` への代入で組まず、`new JSDOM("...")` に渡す文字列で組む。no-unsanitized は、引数や埋め込みのある template literal など、値を追跡できない `innerHTML` への代入を拒否する
  - `"javascript:..."` で始まる文字列リテラルは no-script-url に当たる。HTML の文字列の中（`<a href="javascript:...">`）に入れるか、lint の対象外の `tests/js/fixtures/` に置く
- jsdom は、フォーカス・computed style・画像の読み込みなどを再現しきれない。これらに関わる処理は、term-id の導出・位置の計算・状態の遷移などの純関数に分けて `export` し、純関数を jsdom の上で確かめる
- CSS は computed style ではなく、`node:fs` で `riddle.css` のソースを読み、文字列・正規表現でセレクタやプロパティを確かめる（例: `tests/js/riddle-css.test.mjs`）
- `riddle.js` の設計の制約（第三者のライブラリを同梱しない、CSP に反する `setAttribute('style', ...)`・`style.cssText` を使わない、再配置は `requestAnimationFrame` で間引く、など）は、README の Offline・Vanilla JS の項、`riddle.js` の JSDoc、`tests/js` のテストに書かれている。変更の前に読む

### yarn の取得の確認

`package.json` の `packageManager` の版が変わった後、まだ取得していない版の `yarn` を端末（TTY）で初めて実行すると、corepack がダウンロードの確認（`Do you want to continue? [Y/n]`）を出す。対話で使うときは、取得元の URL を確かめて `Y` で続ける。端末を割り当てたまま対話なしで実行するときは、そのコマンドにだけ `env COREPACK_ENABLE_DOWNLOAD_PROMPT=0` を付ける。標準入力が端末でなければ確認は出ない（`prepare` の setup は標準入力を `/dev/null` にする）。devenv の Dev Container が全体に設定していた `COREPACK_ENABLE_DOWNLOAD_PROMPT=0` は移していない。

## リリース

`version-export` で登録名 `sphinx-riddle-whisper` とバージョンを指定する。通常のリリースは `usaturn/sphinx-riddle-whisper` だけで完結し、ワークスペースの bump・同期 PR は作らない。

### バージョンの定義元と更新対象

定義元は `pyproject.toml` の `[project].version`。2026-10-16 時点で版を持つのは、`pyproject.toml` と、`uv.lock` の `name = "sphinx-riddle-whisper"` のエントリだけである。lock は手編集せず `uv lock` で再生成する。版固有の値（配布物名、`docs/conf.py` の `release` など）が足されていないか、実行時の `origin/main` でも確認する。

```bash
rg -n '^version' pyproject.toml
rg -n -A1 '^name = "sphinx-riddle-whisper"' uv.lock
rg -n '^(release|version) *=' docs/conf.py
rg -nF "sphinx_riddle_whisper-$CURRENT_VERSION" docs src tests
rg -nF "Version: $CURRENT_VERSION" tests
```

新版への更新後、上の版固有の検索を再実行し、旧版の残存を確認する。一致なしと読み取りエラーは区別する。裸の版番号の一括置換はしない。

### 検証と公開 CI

worktree の root で、上の「検証」のブロックを 1 回で実行して終了コード 0 を確かめ、`uv audit --locked` の結果を記録する。公開 PR では、PR の最新 HEAD で `projects.toml` の `required_checks` がすべて成功したことを確かめる。commit 後・push 前には上の秘密検査を行う。明示 stage 対象は、実際に更新した `pyproject.toml` と `uv.lock`。

### PR、タグ、公開確認

- PR のマージ方式: `MERGE_METHOD=squash`（v1.3.0 の #14 と v2.0.0 の #18 は squash）
- タグ: 注釈付き `v<version>`、注釈は `v<version>`（v1.3.0〜v2.0.0 と同じ）。merge SHA を固定し、共通 tag guard を通す
- 公開トリガー: `.github/workflows/publish-to-pypi.yml` の `v*` tag の push。`workflow_dispatch` は TestPyPI への予行で、通常の PyPI リリースとは区別する
- 本番の公開の承認: tag の push で動く `Publish distribution to PyPI` の job は `pypi` environment の承認を待ち、承認されるまで run は `waiting` のまま進まない。`pypi` の保護は必須レビュアー `usaturn`（`prevent_self_review: false`）。承認は利用者が行う（手順は `version-export` の「公開とノート保存の確認」）。`testpypi` environment は保護が無く、`workflow_dispatch` の予行の job（`Publish distribution to TestPyPI`）が使う。2026-10-17 に `GET /repos/usaturn/sphinx-riddle-whisper/environments` で確かめた。出典は usaturn/sphinx-riddle-whisper-devenv の branch `docs/release-runbook`（`8df5272`）の `docs/release.md`・`docs/pypi-trusted-publishing-setup.md`
- `PUBLISH_WORKFLOW="Publish Python distribution"`
- 配布サービス: PyPI、`PACKAGE_NAME=sphinx-riddle-whisper`
- 公開確認: 今回の tag / SHA に対応する workflow の completed / success、`https://pypi.org/pypi/sphinx-riddle-whisper/<version>/json` の成功、GitHub Release の tag / 本文

### リリースノート

GitHub Release の本文は、英語の全文の後に日本語の全文を置く（v2.0.0 と同じ形）。利用者から観測できる変更（`riddle_*` の設定値、ポップアップの挙動、HTML の出力）を影響単位でまとめる。互換性に影響する変更は、英語は `Breaking changes`、日本語は「互換性変更」の見出しで明示し、必要な移行手順を書く。動作環境（Python・Sphinx の範囲）と PyPI のリンクを入れる。内部の bump / CI / test / lint / 依存更新の commit は列挙しない。

## Issue の対象領域（area: ラベル）

このリポジトリの Issue に付ける `area:` の値。形と付け方は `.agents/issue-format.md`。1 Issue に 1 つ以上、最も具体的なものを付ける。

| ラベル | 色 | 説明 |
|---|---|---|
| `area: extension` | `1d76db` | Python の拡張本体 |
| `area: frontend` | `1d76db` | ポップアップの JS・CSS |
| `area: docs` | `1d76db` | README などの文書 |
| `area: release` | `1d76db` | バージョン・配布・リリース |
| `area: test-ci` | `1d76db` | テスト・検証・CI |
