# 開発環境（devenv サブモジュール）

このリポジトリの開発環境ファイルは、OSS 本体（`maatlog`）とは別の
プライベートリポジトリ [maatlog-devenv](https://github.com/usaturn/maatlog-devenv)
で管理している。公開リポジトリの `devenv/` に **git サブモジュール**としてマウントし、
ルート直下の定位置（`.agents` `.claude` `.codex` `.devcontainer` `.mcp.json` `CLAUDE.md` `opencode.json`）は
`devenv/` 内の実体への**相対シンボリックリンク**にしている。

## 管理対象（names）

- `.agents/`
- `.claude/`
- `.codex/`
- `.devcontainer/`（このファイルを含む）
- `.mcp.json`
- `CLAUDE.md`
- `opencode.json`

これらは親リポジトリの `.gitignore` でシンボリックリンクごと無視されるため、
親に実体は入らない。親にコミットされるのは `.gitmodules` と gitlink `devenv` のみ。

## 操作方法

サブモジュールの作業ツリーは **常に `origin/main` へ detached** で置く。ローカル追跡ブランチ
`main` は作らない。

### 参照

detached のまま行う。ブランチへ切り替えない。

```bash
git -C devenv status
git -C devenv log --oneline -10
git -C devenv diff
```

### 変更（トピックブランチ経由）

`main` へ直接コミットしない。必ず `origin/main` からトピックブランチを切る。

```bash
git -C devenv switch -c <topic> origin/main
git -C devenv add <path>
git -C devenv commit -m "update dev environment"
git -C devenv push -u origin <topic>
# PR を作成し、マージ後:
git submodule update --remote devenv          # detached へ戻す
git -C devenv branch -D <topic>               # トピックブランチを削除
```

squash merge の場合、`git branch -d` は「未マージ」と判断して拒否することがある。内容が
`origin/main` に含まれることを確認したうえで `-D` を使う。

親で gitlink を進める（バンプ）は任意。復元の主経路は次節の detached 追従。

## 追従と確認

```bash
git submodule update --remote devenv
```

`.gitmodules` の `branch = main` を見て fetch し、その tip を detached でチェックアウトする。

detached HEAD では `git status` に behind 件数が出ない（`## HEAD (no branch)` のみ）ため、
追従漏れは SHA を直接比較して検知する。

```bash
git -C devenv fetch -q origin && \
  [ "$(git -C devenv rev-parse HEAD)" = "$(git -C devenv rev-parse origin/main)" ] \
  && echo "up to date" || echo "STALE: origin/main が進んでいます"
```

親 gitlink まで含めた 4 層のドリフト検知はスクリプトに任せる。SessionStart フックからも自動実行される。

```bash
./devenv/scripts/check-gitlink-drift.sh          # 同期していれば無音
./devenv/scripts/check-gitlink-drift.sh --fetch  # origin を取得してから判定
```

## gitlink のバンプ（任意）

`ignore = all` の下では **`git add devenv` は gitlink を無言でスキップする**（hint を出すだけで終了コードは 0）。
バンプするときは `--force` が必須。

```bash
git add --force devenv
git commit -m "chore: bump devenv submodule"
```

## 別マシン・コンテナ再作成時の復元手順

```bash
git clone --recurse-submodules <親リポジトリ URL>
cd <親リポジトリ>
git submodule update --remote devenv
./devenv/setup.sh
# その後 Dev Container を起動
```

`--recurse-submodules` 直後のサブモジュールは親 gitlink が指す SHA で detached になっている。
`git submodule update --remote devenv` で追跡ブランチ `main` の tip まで進める。

サブモジュール取得にはプライベートリポジトリの認証が必要（gh CLI または
git credential helper）。**ホスト上で** submodule 取得と `setup.sh` を済ませてから
Dev Container を起動する（ルートの `.devcontainer` は setup 後に揃う）。

`setup.sh` は冪等なので再実行しても安全。定位置に非リンクの実体がある場合は
上書きせず失敗する。手動退避後に再実行する。

## Dev Container 設定変更の反映

`postCreateCommand`（`install_beforehand.bash`）はコンテナ**作成時**にしか実行されない。
Reopen では走らないため、`.devcontainer/` 配下を変更しても既存コンテナには反映されない。

### 推奨: リビルド

コマンドパレットから **Dev Containers: Rebuild Container** を実行する。`~/.zshrc` が
作り直され、すべての変更が反映される。

### 暫定: 稼働中のコンテナへ手で反映する

リビルドせずに `zshrc.txt` の変更だけを取り込む場合は、`~/.zshrc` の該当箇所を直接
編集する。リビルド後の `~/.zshrc` は、oh-my-zsh の雛形、各 CLI インストーラの
追記、`zshrc.txt` の内容の順に連結される。この変更より前に作成したコンテナでは
`zshrc.txt` が CLI インストーラの追記より前にあるため、実ファイル上の位置を確認する。

```bash
cp ~/.zshrc ~/.zshrc.bak.$(date +%s)
# zshrc.txt 側で変更した関数を ~/.zshrc の対応箇所へ反映する
code ~/.zshrc /workspaces/maatlog/.devcontainer/zshrc.txt
zsh -n ~/.zshrc    # 構文を確認する
```

herdr のセッション状態が既にワークスペース外の cwd で保存されている場合は、herdr を
終了してから次を実行すると復元先を確認できる。

```bash
grep -E '"cwd"|identity_cwd' ~/.config/herdr/session.json
```

`devcontainer.json` の変更（`userEnvProbe` など）はコンテナの再作成が必要で、手動では
反映できない。

この手順だけでは、既に汚染された `session.json` は是正されないことがある。
既存コンテナで `userEnvProbe` が既定のままだと、Reopen 時のプローブが herdr
サーバを起動したまま残し、`herdr_repair_session_cwd` はサーバ稼働中として
スキップする。確実に直すには **Rebuild Container** を推奨する。暫定のまま
直す場合は herdr サーバを停止してから新しい対話ターミナルを開く。
