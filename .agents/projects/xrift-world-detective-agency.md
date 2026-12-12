# usaturn/xrift-world-detective-agency の規則

## 概要

- リポジトリ: [usaturn/xrift-world-detective-agency](https://github.com/usaturn/xrift-world-detective-agency)
- 種類: `xrift-world`、公開範囲: `public`
- 作成元: `repo-create` の `xrift-world` profile（XRift の公式テンプレートを `xrift create` で生成し、AW の verify と README・AGENTS.md の節を足したもの）
- テンプレートと版、XRift のプロジェクト名: リポジトリの `scripts/template-assets.json` の `template`・`cli`・`project_name`
- `.xrift/` は commit しない（テンプレート作者のワールド ID を持ち込まないため）。
- テンプレートの画像などのバイナリは初回 commit に入っていない。一覧は `scripts/template-assets.json` の `assets`。`node scripts/template-assets.mjs restore` で取り直し、commit して通常の PR で足す。

## 準備と作業場所

- `auto_prepare = false` のため、ワークスペースの main worktree から `uv run --project tools/devenv --locked python -m tools.workspace prepare xrift-world-detective-agency` を実行して clone する。
- `projects/xrift-world-detective-agency` は編集せず、同 clone の最新の `origin/main` からワークスペースの `.claude/worktrees/xrift-world-detective-agency-<topic>` に作業用 worktree を作る。
- 編集・検証・commit の前に、作業用 worktree の root で `repository-ownership` の `assert_working_root xrift-world-detective-agency` を実行する。
- Issue・PR の操作では、対象を `--repo usaturn/xrift-world-detective-agency` で明示する。
- 非公開リポジトリの fetch・push に HTTPS を使う場合は、`gh auth setup-git` で credential helper を設定する。

## 検証

作業用 worktree の root で `./scripts/verify.sh </dev/null` を実行する。

- 手順の中身: `git diff --check`（空白の検査）、`node scripts/template-assets.mjs check`（テンプレートの資産が作業ツリーにあり `HEAD` に commit されていること）、`npm ci`、`npm run typecheck`、`node --test scripts/check-report.test.mjs`、`dist/` を消して `npm run build`、`xrift check --json` を実行して結果を `scripts/check-report.mjs` で判定する。
- 種類（world / item）を書いた `xrift check <kind> --build` は使わない: CLI 0.26.0 でも種類を書くとビルドを省略して古い `dist/` を検査する（xrift-poc #57）。ビルドを verify の手順として分けている。
- 警告も失敗にする: CLI 0.26.0 は REVIEW（警告）だけなら終了コード 0 を返すため、`check-report.mjs` が JSON を読み、すべてのファイルが APPROVE でなければ失敗にする。
- `--ignore-warnings`・`--skip-check` は使わない。
- npm への接続が必要。XRift の認証は不要。

## CI とリリース

- GitHub Actions は無効で、`ci_required = false` のため公開 CI の確認は不要。上記のローカル検証を実行する。
- `release = false`。`true` の場合に限り `version-export` でタグの push や GitHub Release の作成を行える。`false` の場合は同スキルのリリース対象外。
- `ci_required = false` の理由: このリポジトリは `repo-create` で Actions を無効にして作られており、CI が無い。検証は worktree の verify の実行で行う。

## 公開前の秘密検査

`repository-ownership` の手順に従い、push 前に未公開の commit を検査する。

- 取り込み先の commit の root に `.gitleaks.toml` がある場合は、`scan_before_push xrift-world-detective-agency` を実行する。
- 無い場合は、`assert_working_root xrift-world-detective-agency` を通してから `git fetch --no-tags origin main` を実行し、`git rev-parse --verify refs/remotes/origin/main` と `git rev-parse --verify HEAD` で完全な SHA を得る。その順に `scan_commit_range <取り込み先の SHA> <HEAD の SHA>` へ渡し、設定ファイルを指定せずに検査する。
- 検査の失敗や秘密情報の検出があれば push しない。

## 開発サーバー

- worktree の root で `npm ci` の後に `npm run dev` を実行する。Vite が `127.0.0.1:5173` で待ち受け、使用中なら次の空き番号を選ぶ。
- 人が端末で起動したときは Ctrl-C で止める。
- エージェントが起動するときは `setsid bash -c 'echo $$ > <pgid のファイル>; exec npm run dev' </dev/null > <ログ> 2>&1 &` を使う。`setsid` が作ったセッションの中のシェルの `$$` がそのプロセスグループの番号（PGID）になる。外側のシェルの `$!` はジョブ制御の有無で別の番号になりうるので使わない。
- ログの `Local:` の行のポートを記録し、`ss -ltnp` でそのポートを待ち受けるプロセスの PGID が記録した番号と一致することを確かめる。一致しなければ止める対象を特定できないので、成功と扱わない。
- 止めるときは `kill -TERM -- -<PGID>` でそのプロセスグループごと止め、`pgrep -g <PGID>` が何も返さないこと、記録したポートをそのグループのプロセスが待ち受けていないことを確かめる。
- ほかの worktree で動いているプレビューは止めない。`npm` のプロセスだけを止めない（vite が残って待ち受け続ける）。
- ポートの扱いは `.devcontainer/README.md` の XRift のポートの節を参照する。5173〜5179 をプレビューに使い、`forwardPorts` には足さない。

## Spec・Plan と公開

- Spec・Plan は AW の `docs_draft/superpowers/` に保存し、このリポジトリに commit しない。
- `xrift upload` は利用者が対象を指定したときだけ行う。
- `xrift login` は利用者が行う。

## テンプレートの指示との優先順位

- AW の `AGENTS.md` とこの規則ファイルを、リポジトリの `AGENTS.md`・`CLAUDE.md` より優先する。
- world のテンプレートは `AGENTS.md`・`CLAUDE.md` を持ち、`repo-create` はその末尾に「agent-workspace での開発」の節を足している。item のテンプレートは持たないので、`repo-create` の AW 用のものが入っている。
- テンプレートの指示のうち、次は AW の規則と食い違う:
  - `npx skills add WebXR-JP/xrift-skills` は実行しない。XRift 公式スキルは AW の Dev Container が `.agents/skills/` に取得する。
  - `xrift upload` は利用者が対象を指定したときだけ（「Spec・Plan と公開」を参照）。
  - `xrift login` は利用者が行う。
- 食い違わない指示（`baseUrl` の使い方など制作の規則）はテンプレートの `AGENTS.md` に従う。

## Issue の対象領域（area: ラベル）

| ラベル | 色 | 説明 |
| --- | --- | --- |
| `area: code` | `1d76db` | ソースコード・設定 |
| `area: docs` | `1d76db` | README などの文書 |
| `area: test-ci` | `1d76db` | テスト・検証 |
