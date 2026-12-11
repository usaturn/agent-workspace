# ResoLoop（usaturn/resoloop）の規則

## 概要

ResoLoop CLI 本体のソース開発用の登録。`origin` は fork の `usaturn/resoloop`、`upstream` は `orange3134/resoloop`。制作プロジェクトの設定や公開版 CLI のインストールはこの登録では変えない。fork の作業ではソース側の `AGENTS.md` も読む。

## 準備と作業場所

ワークスペースの main worktree の root から実行する。

```bash
uv run --project tools/devenv --locked python -m tools.workspace prepare resoloop
uv run --project tools/devenv --locked python -m tools.workspace show resoloop
uv run --project tools/devenv --locked python -m tools.workspace which projects/resoloop
```

`prepare` は `projects/resoloop` に clone し、`upstream` を用意して branch を取得してから `dotnet restore ResoLoop.slnx` を実行する。Dev Container 作成時の名前なし `prepare` でも同じ登録を使う。既存の clean な clone でも restore を行う。未コミットの変更や未追跡のファイルがあって `skipped` になった場合は、人の作業を消さずに状態を確認する。SDK は Dev Container が導入し、選択はソースの `global.json` に従う。clone の root で `dotnet --version`、`git remote -v` で確認する。

clone 自身は編集せず、fork 宛ての作業は最新の `origin/main` から親の `.claude/worktrees/` の下に作った linked worktree で行う。上流宛ての起点は「上流宛ての変更」を参照。編集・検証・commit の前に、作業 worktree の root で `repository-ownership` の `assert_working_root resoloop` を実行する。fork の Issue・PR 操作は `--repo usaturn/resoloop` を指定する。

## 検証

作業 worktree の root で `projects.toml` の `[projects.resoloop].verify` のコマンド列を Bash で実行する。登録の値をそのまま実行する場合は、ワークスペースで `workspace_cli` を定義したうえで、作業 worktree の root から以下を実行する。

```bash
assert_working_root resoloop &&
  VERIFY=$(workspace_cli show resoloop | jq -er .verify) &&
  bash -c "$VERIFY" </dev/null
```

順にソリューションの restore、Release build、`RLoop.Tests` のローカルテスト、CLI パッケージの pack を実行する。最初の失敗で止まる。パッケージは作業 worktree の `artifacts/` に出る。pack は公開・インストールをしない。

- Dev Container の Linux 向け verify は実機テスト用の `RLoop.IntegrationTests` と、`RLoop.Tests` の Blender opt-in および Windows 専用ケースを除く。ソースの対象 SHA で `RESOLOOP_RUN_*` や OS 判定による早期 return が増えていないか確認する。verify と同じフィルタで `dotnet test` に `--list-tests` を追加すると選択対象を確かめられる。
- 検証の記録では実際に本体を実行したテストと未実行のケースを分ける。実機や Blender のフラグが無い場合に return するケースを合格に数えない。実機を使う検証が依頼されている場合は、ソース側の `AGENTS.md` の opt-in 条件・対象の安全条件に従い、ローカル verify とは別に記録する。
- `ci_required = true` は fork 宛て PR に適用する。fork の `ci.yml` の Windows CI が成功したことを確認する。上流宛ての PR は `issue-to-pr` の上流経路の扱いに従い、作成後に上流の CI は待たず、結果を未確認と記録する。fork・上流の CI 設定は登録作業では変更しない。

## CLI の版の識別・選択・復帰

Dev Container の既定の入口は `/usr/local/bin/resoloop` で、既定では usaturn/resoloop の `main` をビルドした版を起動する。`--published` で導入した場合は NuGet の公開版を起動する。ワークスペースの root で次を実行し、`resoloop` の行で出どころ（ref・commit・パッケージ版、または NuGet の公開版）を確かめる。

```bash
bash .devcontainer/install-resoloop-toolchain.bash --check
```

`--version` が示すのは CLI の版だけである。`main` のビルド、公開版、作業 worktree でビルドした source 版で同じ表示になることがあるため、出どころの区別には使わない。

- 既定の入口が起動する版は `bash .devcontainer/install-resoloop-toolchain.bash --ref <branch>` で切り替える。
- 引数なしで同じスクリプトを実行すると、その時点の `main` をビルドした版に戻る。`--published` では NuGet の公開版を入れる。
- 切り替えは同じコンテナで実行中のほかのセッションにも効く。
- 実行条件や注意点は `.devcontainer/README.md` の「ResoLoop CLI の切り替え」を参照する。

source 版は作業 worktree の root で、使う直前に Release を再ビルドし、成功した場合だけその Linux 実行ファイルを選ぶ。`git status` の差分がある場合、成果物を HEAD の commit だけに帰属させない。ソースや branch を変更したら同じ手順で再ビルドする。

```bash
unset RESOLOOP_SOURCE
TFM=$(dotnet msbuild src/RLoop.Cli/RLoop.Cli.csproj -getProperty:TargetFramework) &&
  CANDIDATE="$(pwd -P)/src/RLoop.Cli/bin/Release/$TFM/resoloop" &&
  git rev-parse HEAD && git status --short &&
  dotnet build src/RLoop.Cli/RLoop.Cli.csproj --configuration Release --no-incremental &&
  "$CANDIDATE" --version &&
  RESOLOOP_SOURCE="$CANDIDATE"
```

利用時も選んだ実行ファイルを絶対パスで指定する。world・item の studio worktree では `diff`・`apply` を直接呼ばず、既存の `studio_worktree.py run` の `--resoloop` にその絶対パスを渡す。既定の入口に戻すには、`/usr/local/bin/resoloop` を使う（studio helper でも同じ絶対パスを渡す）。グローバルツールの再インストール、PATH の変更、既存 shim の書き換えは不要。

## 上流宛ての変更

`usaturn/resoloop` の一般 Issue を指定して `issue-to-pr` の `--base upstream:main` を使う（例: `/skill:issue-to-pr usaturn/resoloop#123 --base upstream:main`。番号は対象に置き換える）。ボードの子にはこの指定を使えない。ボードの作業から上流向けの変更が必要になった場合は、一般 Issue に分けて対応を記録する。この手順はワークスペース側の登録変更には使わない。

上流向けの branch は取得した `upstream/main` の SHA を起点に作る。fork の `main` から作った既存 branch を上流向けに流用せず、fork の `main` を force push で上流に合わせない。push は fork の feature branch のみに行い、`orange3134/resoloop:main` 宛ての cross-repository PR にする。上流へ直接 push せず、上流 PR を自動マージしない。本文は上流の規則に合わせ、fork の Issue の close やローカルの作業記録を持ち込まない。

## 公開前の秘密検査

作業 worktree の root で、`repository-ownership` の関数を定義して使う。base の `.gitleaks.toml` がある場合は `scan_before_push resoloop <remote> <branch>` を使う。対象は fork 宛てなら `origin main`、上流宛てなら `upstream main`（別の base が指定されている場合は記録された remote・branch）。検証した HEAD と検査が返した SHA が一致する場合だけ push する。

base に `.gitleaks.toml` が無い場合は、`scan_base_sha` と `scan_commit_range` で同じ範囲を Dev Container に導入した Gitleaks の既定ルールで検査する。設定を読めなかっただけの場合は「無い」と扱わない。作業ツリーの `.gitleaks.toml`・`.gitleaksignore`（リンクを含む）があれば、既定ルールや除外が変わるため停止する。上流 `main` に設定が無い場合の例を示す。fork の base にも設定が無い場合は `upstream main` を記録された fork の base に置き換える。

```bash
# VERIFIED_SHA は正式検証に通った完全な commit SHA。
assert_working_root resoloop &&
  [[ -n "${VERIFIED_SHA:-}" && ! -e .gitleaksignore && ! -L .gitleaksignore &&
     ! -e .gitleaks.toml && ! -L .gitleaks.toml ]] &&
  BASE_SHA=$(scan_base_sha upstream main) &&
  BASE_CONFIG=$(git ls-tree --full-tree --name-only "$BASE_SHA" -- .gitleaks.toml) &&
  [[ -z "$BASE_CONFIG" ]] &&
  SCANNED_SHA=$(git rev-parse --verify HEAD) &&
  [[ "$SCANNED_SHA" == "$VERIFIED_SHA" ]] &&
  scan_commit_range "$BASE_SHA" "$SCANNED_SHA"
```

終了コードが 0 のときだけ、`SCANNED_SHA` を明示して fork の feature branch に push する。検出、検査の失敗、base が確認できない場合は push しない。現在の HEAD や未確認の ref を検査済み SHA の代わりに使わない。

## 同梱スキル

`skills sync` が配布する `resonite-*` は指定先の `.agents/skills/` に書かれる。ワークスペースの root にいる Claude Code・Pi は別 checkout のスキルを自動では読まない。制作 checkout を cwd にしたり、共有設定に登録したりせず、選んだ CLI と同じ版のスキルをセッション単位で読む。作業対象のデータや state を同期先に置かない。

ワークスペースの root で、空の専用ディレクトリに同期する。`RESOLOOP` は確認済みの実行ファイルの絶対パスに設定する（既定の入口の例）。Claude Code 用の相対リンクも同じ専用ディレクトリの中にだけ置く。

```bash
RESOLOOP=/usr/local/bin/resoloop
SKILL_ROOT=$(mktemp -d) &&
  "$RESOLOOP" skills sync "$SKILL_ROOT" --update &&
  mkdir -p "$SKILL_ROOT/.claude/skills" && (
    cd -- "$SKILL_ROOT" || exit
    for skill in .agents/skills/resonite-*/SKILL.md; do
        [[ -f "$skill" ]] || exit 1
        name=${skill%/SKILL.md}
        ln -s -- "../../$name" ".claude/skills/${name##*/}" || exit
    done
  )
```

同期とリンク作成が成功した場合だけ、同じワークスペースの root から使う方を起動する。

```bash
claude --add-dir "$SKILL_ROOT"
pi --skill "$SKILL_ROOT/.agents/skills"
```

Claude Code は `/context`、Pi は起動時の一覧または `/skill:` の補完で `resonite-*` が使えることを確認する。同名の既存スキルと取り違えないよう、Pi の RPC `get_commands` なら `sourceInfo.path` が `$SKILL_ROOT/.agents/skills/` 配下であることを照合する。Claude Code で名前だけでは由来を判定できない場合は、同じ cwd・設定で `--add-dir` を外した起動と比較し、追加先由来だと判定できない同名のスキルを使用しない。CLI の出どころを変えたときは、新しい専用ディレクトリに同期し直す。既定の入口が起動する CLI を `install-resoloop-toolchain.bash` で切り替えたときも同様である。リンク先はコピーではないので、セッション使用中は専用ディレクトリを消さない。

## Issue の対象領域

`area:` ラベルは最も具体的なものを 1 つ以上付ける。形式は `.agents/issue-format.md` に従う。

| ラベル | 色 | 説明 |
|---|---|---|
| `area: cli` | `1d76db` | CLI のコマンド、引数、出力 |
| `area: core` | `1d76db` | 宣言、モデル、変換、ワークフロー |
| `area: adapters` | `1d76db` | ResoniteLink・Flux との連携 |
| `area: resonite-blender` | `1d76db` | Resonite・Blender のワールド、モデル、ツール |
| `area: tests` | `1d76db` | ローカルテスト、実機テスト、fixture |
| `area: docs` | `1d76db` | README、利用・開発文書 |
| `area: skills` | `1d76db` | 同梱スキルと同期 |
| `area: ci` | `1d76db` | CI、ビルド、パッケージング |
