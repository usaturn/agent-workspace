# sphinx-riddle-whisper（usaturn/sphinx-riddle-whisper）の規則

`projects.toml` の `[projects.sphinx-riddle-whisper]` に登録したリポジトリの規則。作業の前に `repository-ownership` が読ませる。

## 概要と互換性

Sphinx の用語集（glossary）の定義を、用語の参照にホバー・クリックしたときのポップアップに全文で表示する Sphinx 拡張。PyPI で公開する。パッケージ本体・テスト・文書・JS の開発用ツールはこの公開リポジトリに置き、開発環境・エージェントの設定はワークスペースに置く。

- Python は Sphinx がサポートする範囲をサポートする。現在は `requires-python = ">=3.11"`、Sphinx 9 系
- ワークスペースは 3.14 未満の Python をローカルに入れない。ローカルの検証は Python 3.14 だけで行い、py311〜py313 は公開 CI の `test` ジョブ（tox）で確かめる。旧版で確かめる必要がある場合だけ、`.devcontainer/README.md` の「3.14 未満で互換性を確認する場合」に従う
- 依存の下限を上げるなど、サポートする Python・Sphinx の範囲を狭める変更は、Issue と PR で明示する
- 型検査は Pyright ではなく mypy（strict、`mypy src`）を使う。ruff の `target-version` は `py311`

## 準備と作業場所

既定の clone は `projects/sphinx-riddle-whisper`。`prepare` の setup は `uv sync --locked --all-groups` と `yarn install --immutable`。clone 自身は編集せず、その最新の `origin/main` から親の `.claude/worktrees/` に作った worktree で作業する。新しい worktree には `.venv` と `node_modules` が無いので、下の「検証」の手順で作る。

編集・検証・commit の前に、worktree の root で `repository-ownership` の `assert_working_root sphinx-riddle-whisper` を実行する。Issue / PR は常に `--repo usaturn/sphinx-riddle-whisper`。

公開リポジトリなので、Issue・PR・commit message に、ワークスペースの非公開の内容（private な Issue の詳細、ローカルのパス、引き継ぎ資料）を書かない。ワークスペースの Issue は番号へのリンクだけにする。

`.gitignore` は AI 用の設定（`.agents`・`.claude`・`.mcp.json`・`CLAUDE.md`）と `.devcontainer` を無視している。これらをこのリポジトリに足さない。

## 検証

暫定の手順である。公開リポジトリに `scripts/ci/verify.sh` が入ったら、`projects.toml` の `verify` とこの節を差し替える（usaturn/agent-workspace#667）。

worktree の root で、登録の `verify` と、公開 CI の残りの手順を実行する。次のブロックは 1 回で実行し、ブロックの終了コードで判定する。

```bash
# 登録の verify（tox の py314 = pytest、lint = ruff check・ruff format --check・mypy src）の後に、
# 公開 CI の残りの手順（docs・audit-and-package の build と twine check・JS）を実行する。
# 最初に失敗した手順で止まり、一時ディレクトリを消してから、その終了コードでブロックの成否を返す
if out="$(mktemp -d)"; then
    uvx --with tox-uv tox run -e py314,lint -x venv_redirect=false </dev/null \
      && uv sync --locked --all-groups \
      && uv run --no-sync sphinx-build -W docs "$out/html" \
      && uv build --out-dir "$out/dist" --clear \
      && uvx twine check --strict "$out"/dist/* \
      && yarn install --immutable \
      && yarn lint \
      && yarn test
    rc=$?
    rm -rf -- "${out:?}"
else
    rc=1
fi
[[ $rc -eq 0 ]]
```

公開 CI の `audit-and-package` の監査は、上のブロックとは別に実行する。

```bash
uv audit --locked
```

- 上のブロックの終了コードが 0 以外なら、検証は失敗である。失敗した手順を直したら、ブロック全体を実行し直す
- `uv audit --locked` は、usaturn/sphinx-riddle-whisper#50 が入るまで既知の脆弱性で失敗する。そのため上のブロックの判定に含めない。#50 以外の作業では、失敗した事実を記録し、公開 CI の結果で判断する
- 開発中の関連検査は `uv run --locked pytest <対象>`・`uv run --locked ruff check`・`uv run --locked mypy src`・`yarn lint`・`yarn test`。最終の検証は上のブロックの 1 回の実行と `uv audit --locked` で行い、個別のコマンドで代用しない
- 実行の前後で `git status --porcelain` が変わらないことを確かめる
- tox 4.66 以降は、`.venv` ディレクトリが無いと PEP 832 の `.venv` リダイレクトファイル（中身は `.tox/py314`）を書く。このファイルは `.gitignore` の `.venv/` に一致せず未追跡として残り、後の `uv sync` を「ディレクトリのはずがファイル」で失敗させる。tox を呼ぶときは `-x venv_redirect=false` を付ける

## 公開前の秘密検査と CI

暫定の手順である。公開リポジトリの `main` に `.gitleaks.toml` が入ったら（usaturn/sphinx-riddle-whisper#52）、`repository-ownership` の `scan_before_push sphinx-riddle-whisper` に差し替える（usaturn/agent-workspace#667）。

base に `.gitleaks.toml` が無いので、`scan_before_push` は使えない。代わりに、commit 後・push 前に次の関数で未公開の commit を検査する。`scan_before_push` と同じく、作業ツリーの設定・環境変数・inline の allow コメントで検査を緩めず、作業ツリーに `.gitleaksignore` があれば止まり、Dev Container に導入済みの approved pin の Gitleaks を使う。違いは、base の `.gitleaks.toml` の代わりに、Gitleaks の既定の規則だけを使う設定（`[extend]` の `useDefault = true`）を一時ファイルに書いて `--config` で渡す点と、base に `.gitleaks.toml` が現れたら `scan_before_push` を案内して止まる点である。作業ツリーの `.gitleaks.toml` は設定として使わないので、`.gitleaks.toml` を足す commit（usaturn/sphinx-riddle-whisper#52）もこの関数で検査する。関数は `repository-ownership` の route check のブロック（`TOOL_ROOT`・`assert_working_root` など）と同じ Bash 呼び出しで定義して使う。

```bash
# sphinx-riddle-whisper の暫定の秘密検査。成功時だけ検査した commit の SHA を出す
scan_before_push_srw() (
    set -euo pipefail
    assert_working_root sphinx-riddle-whisper || return 1
    # Gitleaks は走査対象の .gitleaksignore を読むので、作業ツリーにあれば止まる。
    # 作業ツリーの .gitleaks.toml は、下で --config に渡す設定が優先されるので読まれない
    if [[ -e .gitleaksignore || -L .gitleaksignore ]]; then
        printf 'scan_before_push_srw: .gitleaksignore in the working tree would change the rules; stop before push\n' >&2
        return 1
    fi
    git fetch --no-tags origin main >&2 || return 1
    base_sha="$(git rev-parse --verify origin/main)" || return 1
    if git cat-file -e "${base_sha}:.gitleaks.toml" 2>/dev/null; then
        printf 'scan_before_push_srw: origin/main has .gitleaks.toml; use scan_before_push sphinx-riddle-whisper instead\n' >&2
        return 1
    fi
    scanned_sha="$(git rev-parse --verify HEAD)" || return 1
    scan_dir="$(mktemp -d)" || return 1
    trap 'rm -rf -- "${scan_dir:?}"' EXIT
    # base の設定の代わりに、Gitleaks の既定の規則だけを使う設定を渡す
    printf '[extend]\nuseDefault = true\n' > "$scan_dir/config.toml" || return 1
    printf '' > "$scan_dir/ignore" || return 1
    env -u GITLEAKS_CONFIG -u GITLEAKS_CONFIG_TOML \
        gitleaks git --redact --ignore-gitleaks-allow --config "$scan_dir/config.toml" \
        --gitleaks-ignore-path "$scan_dir/ignore" --log-opts="${base_sha}..${scanned_sha}" . >&2 || return 1
    printf '%s\n' "$scanned_sha"
)
```

検査した commit の SHA をそのまま、自分が作った新しい feature branch に push する。検査の後に変わった HEAD を push しない。

```bash
SCANNED_SHA="$(scan_before_push_srw)" && [[ -n "$SCANNED_SHA" ]] \
  && git push -u origin "${SCANNED_SHA}:refs/heads/<branch>"
```

公開 CI の必須チェックは、ruleset `main-required-checks` の `lint`・`test`・`docs`・`audit-and-package`・`Analyze (python)`・`Analyze (javascript-typescript)`・`Analyze (actions)`・`zizmor`。PR ではそのすべての成功を確かめる。ワークスペースの CI 免除（`ci_required = false`）は適用しない。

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

登録の `verify` は暫定で、公開 CI の一部しか含まない。`./scripts/ci/verify.sh` に差し替える（usaturn/agent-workspace#667）までリリースしない。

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

worktree の root で、上の「検証」のブロックを 1 回で実行して終了コード 0 を確かめ、`uv audit --locked` の結果を記録する。公開 PR の必須チェックすべての成功を確認する。commit 後・push 前には上の秘密検査を行う。明示 stage 対象は、実際に更新した `pyproject.toml` と `uv.lock`。

### PR、タグ、公開確認

- PR のマージ方式: `MERGE_METHOD=squash`（v1.3.0 の #14 と v2.0.0 の #18 は squash）
- タグ: 注釈付き `v<version>`、注釈は `v<version>`（v1.3.0〜v2.0.0 と同じ）。merge SHA を固定し、共通 tag guard を通す
- 公開トリガー: `.github/workflows/publish-to-pypi.yml` の `v*` tag の push。`workflow_dispatch` は TestPyPI への予行で、通常の PyPI リリースとは区別する
- `PUBLISH_WORKFLOW="Publish Python distribution"`
- 配布サービス: PyPI、`PACKAGE_NAME=sphinx-riddle-whisper`
- 公開確認: 今回の tag / SHA に対応する workflow の completed / success、`https://pypi.org/pypi/sphinx-riddle-whisper/<version>/json` の成功、GitHub Release の tag / 本文

### リリースノート

GitHub Release の本文は、英語の全文の後に日本語の全文を置く（v2.0.0 と同じ形）。利用者から観測できる変更（`riddle_*` の設定値、ポップアップの挙動、HTML の出力）を影響単位でまとめる。互換性に影響する変更は、英語は `Breaking changes`、日本語は「互換性変更」の見出しで明示し、必要な移行手順を書く。動作環境（Python・Sphinx の範囲）と PyPI のリンクを入れる。内部の bump / CI / test / lint / 依存更新の commit は列挙しない。
