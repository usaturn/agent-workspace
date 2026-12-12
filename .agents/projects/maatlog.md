# MaatLog（usaturn/maatlog）の規則

`projects.toml` の `[projects.maatlog]` に登録したリポジトリの規則。作業の前に `repository-ownership` が読ませる。

## 概要

MaatLog は Python 製ドキュメント生成ツール Sphinx のブログ拡張。

## 互換性の方針

- Theme API は開発安定まで後方互換を保証しない。既知の利用者がいない前提で破壊的変更を許容する

## 検証プロファイル

PR の検証は [AGENTS.md「PR の検証」](../../AGENTS.md#pr-の検証) に従う。`projects.toml` に `required_checks` があるため、push 前にローカルで全件の `verify` を実行する必要はない。代わりに登録の `local_verify` を実行する。CI の `verify` には Gitleaks がなく、そこで skip される `tests/integration/test_public_repository.py` の Gitleaks を使うテスト（`requires_gitleaks`）だけを実行し、通過が 1 件以上、skip が 0 件であることを確かめる。Gitleaks がなければ失敗する。

push 前は、下の [リリースの「検証と公開 CI」](#検証と公開-ci) にある手順で秘密検査を行い、検査した SHA を push する。PR の公開後と追加の push 後は、PR の最新 HEAD で `projects.toml` の `required_checks` がすべて成功したことを確かめる。

`secret-scan` は `required_checks` に登録していない。GitHub の公開リポジトリの既定の制限で、PR の `pull_request_target` の run が起動しない（usaturn/wabun-rst-ulint#19 と同じ現象）。`pull_request` の run では `if` でジョブが skip されるため、PR の HEAD に付く `secret-scan` は `SKIPPED` だけである。登録するまでは、push 前のローカルの秘密検査と、`main` への push で動く `secret-scan` で検査する。登録に加えるのは、`pull_request` の run で同名のジョブを skip せず、PR の HEAD に同名の `SKIPPED` が付かないように workflow を直し、実際の PR で `secret-scan` の成功を確かめた後とする。`pull_request_target` が動くようになっても、同名の `SKIPPED` が残れば必須チェックの判定は失敗する。

CI を手元で再現するときや失敗を切り分けるときは、公開リポジトリの作業対象 checkout（登録された clone `projects/maatlog` から作った worktree、または単独 clone）の root で `./scripts/ci/verify.sh <profile>` を実行する。開発中は個別のテストや静的検査を必要に応じて実行してよい。型検査を単独で実行するときは `uv run --locked ty check` を使う（対象は `pyproject.toml` の `[tool.ty.src].include` で、`verify.sh` と同じ）。以下のパスと収集対象はすべて公開側 root からの相対パスとする。

- 差分全体に次の基準を適用し、該当する最も重いプロファイルを選ぶ。優先順位は `full`、`quick`、`static` の順とする
- `full` — `pyproject.toml`、`uv.lock`、`package.json`、`package-lock.json`、`MANIFEST*`、`scripts/ci/verify.sh`、`src/maatlog/themes/`、`tests/acceptance/`、frontend ツールのルート設定(`.nvmrc`、`.prettierignore`、`eslint.config.mjs`、`prettier.config.mjs`、`stylelint.config.mjs`、`tsconfig.json`)の変更、またはリリース前の `version-export`
- `quick` — `full` と `static` のいずれにも該当しない変更。Python ロジック、`browser` マーカーのないテストの変更を含む
- `static` — 型注釈、docstring、コメント、フォーマット、文書だけの変更。pytest は実行しない
- `quick` は `browser` マーカー付きのテスト（アクセシビリティを含むブラウザ受け入れテスト）を実行しない。Python の静的検査（ruff / ty。npm 系は `full` / `static` だけ）のあと、`-n auto --dist loadgroup -m 'not browser'` の1回の並列実行で検査する。distribution テストもこの実行に含まれ、`xdist_group` で単一 worker に固定される
- `full` は静的検査、非browser・非distribution、browser・非distribution、配布物のbuildとdistributionの順に実行する。browserは `--dist loadscope`、既定2 workers。`VERIFY_BROWSER_WORKERS` で1〜4を指定できる
- 収集対象や件数の確認には、同じ公開側 root で次を使う。各実行区分は `-m 'not browser and not distribution'`、`-m 'browser and not distribution'`、`-m distribution` を付けて確認できる。件数は固定しない

```bash
uv sync --locked --all-groups
uv run --no-sync pytest tests --collect-only -q
```

## 静的 lint の自動修正の補足

- F401 は、Sphinx の `setup()` やプラグイン登録などの副作用 import を消していないと確認できた場合だけ autofix する

## テーマ開発

テーマ開発はアプリケーション側の作業であり、登録された clone（`projects/maatlog`）から作った worktree で行う。

- HTML/CSS の設計には `frontend-design`、実ブラウザ検証には `webapp-testing` と Python Playwright、品質監査には `web-quality-skills` を使う
- `example-skills`、`web-quality-skills`、`ripgrep`、Playwright chromium は Dev Container に導入済みのため再導入しない。詳細は `.devcontainer/install_beforehand.bash` と `.devcontainer/README.md` を参照する
- MaatLog テーマは `tests/acceptance/project` を `uv run sphinx-autobuild tests/acceptance/project tests/acceptance/project/_build/html` で配信して検証する。リファレンスドキュメント用の `docs/Makefile` の `serve` は使わない

## rst-writer の profile

`maatlog`

## リリース

`version-export` で登録名 `maatlog` とバージョンを指定する。通常リリースは `usaturn/maatlog` だけで完結し、ワークスペースの bump・同期 PR は作らない。

### バージョンの定義元と更新対象

定義元は公開リポジトリの `pyproject.toml` の `[project].version`。以下を実行時点の `origin/main` で読み、版固有の表現を検索して更新箇所を確定する。

| ファイル | 更新・確認する内容 |
|---|---|
| `pyproject.toml` | `[project].version` |
| `docs/conf.py` | `release` |
| `uv.lock` | `name = "maatlog"` の version。手編集せず `uv lock` |
| `tests/acceptance/test_distribution.py` | WHEEL_NAME / SDIST_NAME、project / package version、docs release、Version メタデータ、`maatlog-<版>/PKG-INFO`、_isolated_version 比較 |
| `tests/integration/test_distribution_fixture.py` | WHEEL_NAME / SDIST_NAME と fake uv build が作る同名成果物・manifest の期待値 |

実成果物との比較だけでなく、自己完結した fixture / stub と禁止文字列も対象にする。配布物テストは旧版が残っても個別に通る場合があるため、更新後に残存検索を再実行する。

```bash
rg -n '^version' pyproject.toml
rg -n '^release' docs/conf.py
rg -n -A1 '^name = "maatlog"' uv.lock
rg -nF "maatlog-$CURRENT_VERSION" tests -g '*.py'
rg -nF "Version: $CURRENT_VERSION" tests -g '*.py'
rg -n "def test_.*${CURRENT_VERSION//./_}" tests -g '*.py'
```

裸の版番号で全ファイルを置換しない。依存版や `docs/Makefile` の `0.0.0.0` などは無関係である。grep / rg の「一致なし」は検索として期待する結果であり、読み取りエラーと区別する。

版を含むテスト関数名は数を固定せず洗い出して更新する。`test_docs_release_matches_distribution_version` の肯定・否定アサートも確認する。新版が否定側の値と一致すると失敗するため、肯定側は新版、否定側は新版と異なる将来の版に更新する。実際のアサートとテストの意図を確認し、否定条件を削除しない。

### 検証と公開 CI

lock は `uv lock` で再生成し、worktree root の `./scripts/ci/verify.sh full` を通す。明示 stage 対象は上表の実際に変更したファイルだけ。

公開 PR では、PR の最新 HEAD で `projects.toml` の `required_checks` がすべて成功したことを確かめる。公開 main に secret scan job がある場合はその成功も必要。ワークスペースの CI 免除は適用しない。commit 後・push 前に、`repository-ownership` の `scan_before_push maatlog <base-remote> <base-branch>` を実行する。base の `.gitleaks.toml` で未公開の commit を検査し、検査済み SHA を push する。base の値は `repository-ownership` の「公開前の秘密検査」の決め方に従う。

### PR、タグ、公開確認

- PR のマージ方式: `MERGE_METHOD=squash`
- タグ: 注釈付き `v<version>`、注釈 `maatlog <version>`。merge SHA を固定し、共通 tag guard を通す
- 公開トリガー: 公開側 `.github/workflows/publish-to-pypi.yml` の `v*` push。GitHub Release 作成は再発火させない
- `PUBLISH_WORKFLOW="Publish Python distribution"`
- 配布サービス: PyPI、`PACKAGE_NAME=maatlog`
- 公開確認: 今回の tag / SHA に対応する workflow の completed / success、`https://pypi.org/pypi/maatlog/<version>/json` の成功、GitHub Release の tag / 本文

### リリースノート

英日を 1 対 1 で併記し、利用者から観測できる変更だけを影響単位でまとめる。Theme API は開発安定まで後方互換を保証しないが、公開 API の破壊的変更は `BREAKING` として明示し、必要な移行手順を書く。内部の bump / CI / test / lint の commit 列挙はしない。

## Issue の対象領域（area: ラベル）

このリポジトリの Issue に付ける `area:` の値。形と付け方は `.agents/issue-format.md`。1 Issue に 1 つ以上、最も具体的なものを付ける。

| ラベル | 色 | 説明 |
|---|---|---|
| `area: extension` | `1d76db` | Sphinx 拡張の本体（src/） |
| `area: theme` | `1d76db` | テーマ・テンプレート・CSS・JS |
| `area: docs` | `1d76db` | docs/・README の文書 |
| `area: release` | `1d76db` | バージョン・配布・リリース |
| `area: test-ci` | `1d76db` | テスト・検証・CI |
