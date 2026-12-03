# usaturn/bcdice の規則

## 概要

- リポジトリ: [usaturn/bcdice](https://github.com/usaturn/bcdice)
- 公開範囲: `private`
- 作成元: xrift-poc の `items/bcdice` から移した既存のリポジトリ。`repo-create` で作成しておらず、同スキルの profile は使っていない。`tmp/agents/repo-create.*/state.json` にも作成の記録は無い。
- 内容の種類: XRift のアイテム
- 用途: BCDice の全システムに対応する、GM と参加者向けのダイスパネル。
- リポジトリの root の `LICENSE` は MIT で、`licenses/` と `vendor/bcdice-xrift/` に同梱物のライセンス通知がある。この登録では `LICENSE` を追加しない。

## 準備と作業場所

- `auto_prepare = false` のため、ワークスペースの main worktree で `uv run --project tools/devenv --locked python -m tools.workspace prepare bcdice` を実行して clone する。
- `projects/bcdice` は編集せず、その clone の最新の `origin/main` からワークスペースの `.claude/worktrees/bcdice-<topic>` に作業用 worktree を作る。
- 編集・検証・commit の前に、作業用 worktree の root で `repository-ownership` の `assert_working_root bcdice` を実行する。
- Issue・PR の操作では、対象を `--repo usaturn/bcdice` で明示する。
- 非公開リポジトリのため、HTTPS での fetch・push には `gh auth setup-git` で credential helper を設定する。

## 検証

ワークスペースの main worktree で `uv run --project tools/devenv --locked python -m tools.workspace show bcdice` を実行し、出力から `jq -er '.verify'` で `projects.toml` の `verify` を取り出す。その文字列を `verify` 変数に入れ、作業用 worktree の root で `bash -c "$verify" </dev/null` を実行する。

- `npm ci --no-audit --no-fund` で依存を入れ、`npm run typecheck`、`npm run typecheck:tests`、`npm test`、`npm run test:regression` の順に実行する。次に `dist/` を削除し、`npm run build` の後に `xrift check --json` を実行する。
- 種類（`item`）を指定した `xrift check <kind> --build` は使わない。種類を指定するとビルドを省略して古い `dist/` を検査するため、`dist/` を消してからビルドを別に実行する。
- `pipefail` で `xrift check` の失敗を検出する。終了コードが 0 でも、検査対象が 1 件以上あり、全件が APPROVE で、`hasReject`・`hasReview` がともに `false` のときだけ成功にする。REVIEW（警告）も失敗にする。
- `xrift check --json` の報告は `mktemp` で作った一時ファイルに書き、終了コードにかかわらず全文を標準エラーに出してログに残す。`xrift check` の終了コードは直接確認し、非 0 なら検証は失敗する。一時ファイルは終了時に `trap` で削除する。判定時は、そのファイルから新しい版があるときの更新通知（`━` で始まる区切り行に囲まれたブロック）だけを `sed` で除き、`jq` に渡す。ほかに JSON でない出力があれば検証は失敗する。CLI 0.26.0 は報告を書いた直後に終了するため、標準出力をパイプに直接つなぐと、バッファ（64 KiB）を超えた分が捨てられることがある（bcdice の報告は約 83 KB）。
- `--ignore-warnings`・`--skip-check` は使わない。npm への接続は必要だが、XRift の認証は不要。
- `git diff --check` は verify に含めない。bcdice の `vendor/` の生成物に行末の空白があり、3 件の検証手順をそろえるため。
- `tools/check_browser.py`・`test:browser` は verify に含めない。移行元のブラウザ検査は `$XRIFT_POC_ROOT/tools/devenv`（Playwright・Chromium）を前提とする。AW の `tools/devenv` に Playwright は無いため、エージェントは `XRIFT_POC_ROOT` を設定して実行しない。AW で使えるようにするかは、そのリポジトリの Issue で扱う。

## CI とリリース

- GitHub Actions の workflow が無く、CI が無いため `ci_required = false`。上の検証を実行する。Actions は有効のままとし、リポジトリの設定は変えない。
- `release = false` のため、`version-export` のリリース対象外。

## 公開前の秘密検査

`repository-ownership` の手順に従い、push 前に未公開の commit を検査する。現在の `main` に `.gitleaks.toml` は無い。

- 取り込み先の commit の root に `.gitleaks.toml` がある場合は、`scan_before_push bcdice` を実行する。
- 無い場合は、`assert_working_root bcdice` を通してから `git fetch --no-tags origin main` を実行する。`git rev-parse --verify refs/remotes/origin/main` と `git rev-parse --verify HEAD` で完全な SHA を得て、その順に `scan_commit_range <取り込み先の SHA> <HEAD の SHA>` へ渡し、設定ファイルを指定せずに検査する。
- 検査が失敗したり秘密情報が検出されたりした場合は push しない。

## 開発サーバー

- 作業用 worktree の root で `npm ci` の後に `npm run dev` を実行する（Vite）。
- エージェントが起動・停止する手順、ポート、ホストでの確認は、[hand-deck-kit01.md](hand-deck-kit01.md) の「開発サーバー」と [.devcontainer/README.md](../../.devcontainer/README.md) の「ポート（#1205）」「ホストでの確認（#1208）」に従う。

## Spec・Plan と公開

- Spec・Plan は AW の `docs_draft/superpowers/` に置き、このリポジトリに commit しない。
- verify の `xrift check` は手元の検査だけで、XRift には何も送らない。
- `xrift upload` は利用者が対象を指定したときだけ行う。upload すると XRift の審査を経て公開まで進む。`--skip-check` は使わない。
- `xrift login` は利用者が行う。認証の状態の確かめ方は [hand-deck-kit01.md](hand-deck-kit01.md) の「Spec・Plan と公開」に従う。
- `npm run login:headless` と `scripts/xrift-login-headless.bash` は、`xrift login` を代わりに進めるため、エージェントは実行しない。`npm run test:login` は偽の CLI を使い、実際の認証を始めないので verify に含めてよい。
- check・upload・公開の区別と認証の扱いは [.devcontainer/README.md](../../.devcontainer/README.md) の「運用（#1208）」を参照する。

## リポジトリ内の手順との優先順位

- AW の `AGENTS.md` とこの規則ファイルを、リポジトリの README の手順より優先する。このリポジトリに `AGENTS.md`・`CLAUDE.md` は無い。
- README の `$XRIFT_POC_ROOT/items/bcdice` を前提にした手順（`cd`、`uv run --project "$XRIFT_POC_ROOT/tools/devenv" ...`、`xrift-link`・`project_link.py`）は移行元のもので、AW では使わない。作業場所は上の作業用 worktree の root に読み替える。
- README・`package.json` はこの登録では書き換えない。
- `npx skills add WebXR-JP/xrift-skills` は実行しない。XRift 公式スキルは AW の Dev Container が取得する。

## Issue の対象領域（area: ラベル）

| ラベル | 色 | 説明 |
| --- | --- | --- |
| `area: code` | `1d76db` | ソースコード・設定 |
| `area: docs` | `1d76db` | README などの文書 |
| `area: test-ci` | `1d76db` | テスト・検証 |
