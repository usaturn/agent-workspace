# blog（usaturn/blog-site）の規則

`projects.toml` の `[projects.blog]` に登録したリポジトリの規則。作業の前に `repository-ownership` が読ませる。

## 概要

usaturn の個人ブログ（`https://blog.usaturn.net/`）。Sphinx と MaatLog で生成し、Cloudflare Pages で配信する。記事は `source/` の `.rst` に書く。

public リポジトリなので、非公開の情報（private のリポジトリの内容、認証情報、個人の環境の詳細）や、設計・調査・引き継ぎの記録を置かない。Spec / Plan / handoff は AGENTS.md のとおりワークスペースの `docs_draft/`・`tmp/` に置く。PR・Issue の本文とコメントも公開される。

Python は `requires-python = ">=3.14,<3.15"` で、コンテナの system Python 3.14 で満たす。Python は常に uv 経由で実行し、`python`・`pip` を直接呼ばない（blog-site の README の制約）。

## 準備と作業場所

既定の clone は `projects/blog`。`prepare` の setup は `uv sync --locked`、`npm ci`、`git config core.hooksPath .githooks` の順に実行する。最後の設定で `.githooks/pre-commit`（gitleaks で staged の差分を走査する）が有効になる。この設定は clone の `.git/config` にあるので、clone から作った worktree にも効く。

clone 自身は編集せず、その最新 `origin/main` から親の `.claude/worktrees/` に作った独立 worktree で作業する（repository-ownership の app worktree の手順）。clone の setup は worktree に及ばないので、`.venv` と `node_modules` は worktree ごとに作る。

編集・検証・commit の前に、worktree root で `repository-ownership` の `assert_working_root blog` を実行する。Issue / PR は常に `--repo usaturn/blog-site`。

blog-site の `.gitignore` には `reviews/`・`docs_draft/`・`tmp/` が無い。レビュー結果や下書きを worktree の中に作らない。pr-review の結果は親の `reviews/usaturn/blog-site/` に置かれる。

## 検証

worktree root で `bash scripts/build.sh` を実行する。Cloudflare Pages のビルドと同じスクリプトで、`uv sync --frozen --no-dev` のあと `uv run sphinx-build -b html source _build/html` を実行する。出力先は `_build/html`。

- `uv sync --frozen --no-dev` は dev group（`sphinx-autobuild`）を一度外すが、続く `uv run sphinx-build` は `--no-dev` を付けていないので、既定の dev group を入れ直す。このため build.sh の後も `.venv` に dev group がある（Dev Container の uv 0.13.1 で確認）
- blog-site には lint とテストの入口がまだ無い。blog-site に `scripts/ci/verify.sh` ができたら、`projects.toml` の `verify` とこの節を差し替える（ワークスペースの変更）

## CI とマージ

blog-site に GitHub Actions は無い。Cloudflare Pages の check run（`Cloudflare Pages`、app `cloudflare-workers-and-pages`）が PR と `main` の commit に付く。`ci_required = true` なので、この check run の成功を確かめる。ワークスペースの CI 免除は適用しない。

**`main` へのマージは `blog.usaturn.net` への本番公開になる。** AGENTS.md の「デプロイとプロビジョニングは人間が行う」に当たるので、エージェントは blog-site の PR をマージしない。`main` への直接の push もしない。

- review-fix-planning・pr-review-fix-loop を blog の PR に使うときは、依頼に「マージ禁止」を明示する。修正不要でも最終化でマージせず、結果は `stopped`（`permission:` の理由に、人間のマージ待ちであることを書く）になる
- `main` 以外のブランチへの push ではプレビューデプロイが作られ、その URL が PR にコメントされる。公開したくない下書きを push しない
- `release = false`。配布物のリリースは無く、version-export の対象外

## プレビュー

どちらも worktree root で実行する。執筆中のプレビュー（ポート 8000）:

```bash
uv sync
uv run sphinx-autobuild source _build/html --host 127.0.0.1 --port 8000
```

配信の挙動（拡張子の付いた URL から拡張子なしの URL への 308 での誘導、存在しないパスへの `404.html` の応答）は `sphinx-autobuild` では再現されない。確かめるときは Pages のローカル配信（ポート 8788）を使う。設定ファイルを置いていないので、配信するディレクトリを引数で渡す:

```bash
npm ci
bash scripts/build.sh
npx wrangler pages dev _build/html --ip 127.0.0.1 --port 8788
```

WSL mirrored と host network の構成では、Windows のブラウザーで `http://127.0.0.1:8000/` または `http://127.0.0.1:8788/` を開く。旧 bridge など直接開けない環境では、必要なポートだけ VS Code の Ports 画面で転送する。8787（Workers の `wrangler dev`）は使わない。

## 公開前の秘密検査

blog-site には `.gitleaks.toml` が無いので、repository-ownership の `scan_before_push`（base の `.gitleaks.toml` を使う）は使えない。代わりに、同じ安全条件で gitleaks の既定の規則を使う次の関数を、commit 後・push 前に実行する。base は `scan_before_push` と同じ形（`[<remote> <branch>]`）で渡し、値は `repository-ownership` の「公開前の秘密検査」の決め方に従う。base の取得には repository-ownership の `scan_base_sha` を使う。repository-ownership の関数（`assert_working_root`・`scan_base_sha`・`scan_commit_range`）と `TOOL_ROOT` を同じ Bash 呼び出しで定義してから使う。差分は `scan_commit_range` が作るので、git の属性・設定で差分を省かず、git log が失敗するか stderr に出力したら止まる扱いは `scan_before_push` と同じである。

```bash
# blog の公開前の秘密検査。成功時だけ検査済み commit SHA を出す
scan_before_push_blog() (
    set -euo pipefail
    [[ $# -eq 0 || $# -eq 2 ]] || { printf 'usage: scan_before_push_blog [<remote> <branch>]\n' >&2; return 1; }
    assert_working_root blog || return 1
    # gitleaks は対象パスの .gitleaks.toml を既定の規則より優先し、.gitleaksignore で検出を除外する
    for local_file in .gitleaks.toml .gitleaksignore; do
        if [[ -e "$local_file" || -L "$local_file" ]]; then
            printf 'blog: %s があると作業ツリーで検査の規則や除外が変わるので、push の前に止まる\n' "$local_file" >&2
            return 1
        fi
    done
    base_sha="$(scan_base_sha "${1-origin}" "${2-main}")" || return 1
    if git cat-file -e "$base_sha:.gitleaks.toml" 2>/dev/null; then
        printf 'blog: base に .gitleaks.toml があるので、repository-ownership の scan_before_push blog <remote> <branch> を使う\n' >&2
        return 1
    fi
    scanned_sha="$(git rev-parse --verify HEAD)" || return 1
    # --config を渡さないので、Gitleaks の既定の規則で検査する
    scan_commit_range "$base_sha" "$scanned_sha" || return 1
    printf '%s\n' "$scanned_sha"
)
```

検査した commit SHA をそのまま、自分が作った新しい feature branch に push する。検査後に変わった HEAD を push しない。

```bash
SCANNED_SHA="$(scan_before_push_blog <base-remote> <base-branch>)" && [[ -n "$SCANNED_SHA" ]] \
  && git push -u origin "${SCANNED_SHA}:refs/heads/<branch>"
```

検出・設定の取得・scanner の失敗を成功扱いしない。`.githooks/pre-commit` は commit のたびに staged の差分を走査するが、gitleaks が PATH に無いと走査を省き、`--no-verify` の commit も通す。push 前の検査はフックの代わりにならず、フックを `--no-verify` で迂回しない。blog-site の base に `.gitleaks.toml` が入ったら、関数は止まって `scan_before_push blog <remote> <branch>` を案内する。そのときはこの節を `scan_before_push blog <base-remote> <base-branch>` の手順に差し替える。

## 置かないファイルと消さない設定

blog-site の README のとおり、次のファイルを置かない。

- `.python-version`: 置くと Cloudflare 側が Python 3.14 をソースからコンパイルし、ビルドが 2 分ほど長くなる。Python の版は `pyproject.toml` の `requires-python` で決まる（`scripts/build.sh` は uv の無いビルド環境では uv を入れ、uv が Python 3.14 を取得する）
- `wrangler.jsonc`: 置くと Pages がビルド設定をそこから読み、ダッシュボードのビルド変数（`SKIP_DEPENDENCY_INSTALL` など）を無視する

`pyproject.toml` の `[tool.setuptools] packages = []` は消さない。Pages はビルドの前に `pip install .` を実行し、この指定が無いと setuptools が `source/` と `node_modules/` をパッケージとして探して中断する。`pip install .` は dependency-groups を入れない。ただし `scripts/build.sh` の `uv run` は `--no-dev` を付けていないので dev group を同期し、同じスクリプトを実行する本番のビルドにも dev group の依存が入る（`uv sync --frozen --no-dev` だけでは外れない）。本番のビルドから外すには、blog-site の `scripts/build.sh` の `uv run` に `--no-dev` を付けるか、`UV_NO_DEV=1` を設定する（usaturn/blog-site#3）。

## 記事の書式

記事などの `.rst` は wabun-rst-ulint のスタイル（インライン記法の前後のスペース、強調の前後のスペース、見出しの下線の幅、句点と改行）に従う。worktree root で 4 つのサブコマンドを `--check` で実行する。違反があると終了コード 1 になる。

```bash
uvx wabun-rst-ulint inline-spacing --check source/
uvx wabun-rst-ulint strong-spacing --check source/
uvx wabun-rst-ulint heading-width --check source/
uvx wabun-rst-ulint sentence-breaks --check source/
```

wabun-rst-ulint は blog-site の依存にまだ無いので、PyPI の版を `uvx` で使う。blog-site の dev group に入った後は、`uvx` を `uv run` に置き換えて worktree の `.venv` の版を使う。`--fix` は、`--check` の結果を確かめてから使う。

## rst-writer の profile

既定 profile は指定しない。`maatlog` は登録名が `maatlog` の `APP_ROOT` と用語集 `APP_ROOT/docs/glossary.rst` を前提にし、`oss-python-extension` は Sphinx 拡張の文書向けなので、どちらもブログの記事に使わない。rst-writer で記事を書くときに profile が必要になったら、その不足を報告して確認する。ブログ記事用の profile の追加は別の変更とする。

## Issue の対象領域（area: ラベル）

このリポジトリの Issue に付ける `area:` の値。形と付け方は `.agents/issue-format.md`。1 Issue に 1 つ以上、最も具体的なものを付ける。

| ラベル | 色 | 説明 |
|---|---|---|
| `area: articles` | `1d76db` | 記事（source/ の reST） |
| `area: site` | `1d76db` | Sphinx・MaatLog の設定、テーマ、ビルド |
| `area: deploy` | `1d76db` | Cloudflare Pages の配信 |
| `area: test-ci` | `1d76db` | テスト・検証・CI |
