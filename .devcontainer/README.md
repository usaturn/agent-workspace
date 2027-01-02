# 個人開発環境

このディレクトリとルートのエージェント設定は、private な親リポジトリで
実ファイルとして管理する。環境構築に旧 `devenv` サブモジュールや
`setup.sh` は使用しない。

開発するリポジトリ（アプリ本体の `usaturn/maatlog` など）は `projects.toml` に登録し、
`projects/<name>/` に通常の clone として置く（`projects/` は gitignore）。
`install_beforehand.bash` の `prepare` は、一覧の各プロジェクトを clone し、clone の
root で `setup`（MaatLog では、clone の locked な依存を使った Playwright の導入）を実行する。
その後、コンテナの作成時だけ `install-resoloop-toolchain.bash` で ResoLoop の開発ツールを導入し、
続いてサインイン済みなら agy の superpowers プラグインを導入する。
登録された clone を通常の開発作業ツリーにはしない（作業は clone から作った worktree で行う）。

`postCreateCommand` は `/bin/bash .devcontainer/install_beforehand.bash --after-create` である。
`--after-create` はコンテナの作成直後だけの片付け（下の
「コンテナの作り直しで本体が消えた `/tmp` の worktree の登録（#1087）」を参照）と、
ResoLoop の開発ツールの導入を有効にする。`install_beforehand.bash` が受け付ける引数は
これだけで、手で再実行するときは付けない。
`.devcontainer/` を変更した場合は Dev Containers: Rebuild Container を実行する。
Herdr の復元手順は `.devcontainer/docs/herdr-session-cwd-restore.md` を参照する。

### イメージで導入する CLI（#1511）

`.devcontainer/Dockerfile` は Blender の後の層で Claude Code、Antigravity CLI（agy）、
Muse Code、uv、Starship、Herdr を入れる。Starship は `/usr/local/bin`、他の 5 件は
コンテナ利用者の `~/.local/bin` から起動する。インストーラーが管理する本体と
ランチャーもイメージに入る。postCreate では起動を確認し、プラグインやユーザー設定を
準備する。Cursor CLI と Devin は、引き続き postCreate で bind mount 先へ導入する。

同じ構成で 2 回目のリビルドを行い、ビルドログで CLI の `RUN` が `CACHED` になり、
postCreate で 6 件の `Checking` ステップが通ることを確認する。短縮時間を比較するときは
step 5〜28 の合計を使い、Herdr の起動確認は step 33 で見る。
イメージの CLI を取り直すときは **Dev Containers: Rebuild Container Without Cache** を実行する。

## Google Cloud CLI / AWS CLI v2（#827）

CLI 本体は次の導入元を使う。VS Code 拡張を入れるだけの設定ではない。

| CLI | 導入元・採用理由 |
| --- | --- |
| AWS CLI v2 | [Dev Containers 公式 AWS CLI Feature](https://github.com/devcontainers/features/tree/main/src/aws-cli)（`ghcr.io/devcontainers/features/aws-cli:1`）。Dev Container Spec Maintainers が管理する Feature で、AWS 自身が提供する Feature ではない。[導入処理](https://github.com/devcontainers/features/blob/main/src/aws-cli/install.sh)は [AWS 公式 Linux インストーラーと GPG 署名検証](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html)を使う。`pip install awscli` や Ubuntu の `awscli` パッケージは使わない。 |
| Google Cloud CLI | [Google 公式 Debian / Ubuntu 向け APT 手順](https://docs.cloud.google.com/sdk/docs/install-sdk#deb)。[Feature 一覧](https://containers.dev/features)の掲載だけでは公式と判断せず、Google / Dev Containers が提供する gcloud Feature を確認できなかったため、Google の APT リポジトリを使う。 |

AWS Feature は `AmazonWebServices.aws-toolkit-vscode`（AWS Toolkit）も追加する。
これはエディター拡張であり、CLI 本体の導入確認は別途 `aws --version` で行う。
Google Cloud CLI は `postCreateCommand` の `install_beforehand.bash` から
`install-google-cloud-cli.bash` を root で実行して導入する。公式の公開鍵を
`/usr/share/keyrings/cloud.google.gpg` に置き、`signed-by` を使った専用の
`/etc/apt/sources.list.d/google-cloud-sdk.list` を配置する。`apt-key` は使わない。
鍵変換は非対話で行い、source は追記せず置き換えるため、再実行で重複しない。
手動で別名のファイルへ同じ source を登録済みの場合は、重複を確認してから実行する。

postCreate からは `--apt-index-fresh` を付けて実行する。`install_beforehand.bash` が直前に
apt の一覧を更新済みなので、前提パッケージの導入前の `apt-get update` を省く。
引数なしで実行すると従来どおり先に一覧を更新する。Google の source を追加した後の更新は常に行う。

`install_beforehand.bash` は、最初の apt の前に `.devcontainer/apt-network.conf` を
`/etc/apt/apt.conf.d/80agent-workspace-network` へ置く（#1508）。HTTP・HTTPS の `Timeout` を
30 秒にし、`APT::Update::Error-Mode "any"` で一時的なものを含む一覧の取得エラーを `apt update` の失敗にする。
`Timeout` は接続・データ待ちの上限で、`apt update`・`apt install` 全体の実行時間の上限ではない。
設定はコンテナ内のすべての apt（Playwright の `--with-deps` を含む）に効く。
`.devcontainer/Dockerfile` では、Blender を入れるとき（#1509）と CLI の取得前に
CA 証明書を更新するとき（#1511）に、同じファイルをそれぞれの `RUN` の間だけ使う。

Ubuntu 26.04 ベースと Python 3.14 以上の方針は変えない。
実装時に確認した Google 公式資料（CLI 591.0.0）の対応 Python は 3.10–3.15 で、
Python 3.14 はその範囲に入る。gcloud のために旧版 Python を追加しない。

### 再作成と導入確認

1. この変更を main に取り込んだ後、利用者が **Dev Containers: Rebuild Container** を実行する。
   設定ファイルの保存やエージェントの再起動だけでは AWS Feature は追加されない。
2. 通常ユーザーのターミナルで `command -v gcloud aws`、`gcloud --version`、
   `aws --version` を実行する。両方が成功し、AWS CLI の出力が `aws-cli/2.` で始まることを確認する。
3. 次のコマンドで、空の認証設定と非対話シェルからの起動も確認する。

   ```bash
   (
       set -eu
       CHECK_DIR="$(mktemp -d)"
       trap 'rm -rf -- "${CHECK_DIR:?}"' EXIT
       env -u GOOGLE_APPLICATION_CREDENTIALS -u AWS_ACCESS_KEY_ID -u AWS_SECRET_ACCESS_KEY \
           -u AWS_SESSION_TOKEN -u AWS_PROFILE -u AWS_DEFAULT_PROFILE \
           HOME="$CHECK_DIR" CLOUDSDK_CONFIG="$CHECK_DIR/gcloud" CLOUDSDK_CORE_DISABLE_PROMPTS=1 \
           AWS_CONFIG_FILE="$CHECK_DIR/aws-config" AWS_SHARED_CREDENTIALS_FILE="$CHECK_DIR/aws-credentials" \
           AWS_EC2_METADATA_DISABLED=true \
           /bin/bash -c 'gcloud --version && aws --version'
   )
   ```

導入スクリプト内の version 確認も、一時的な `CLOUDSDK_CONFIG` を使い、
既存の `~/.config/gcloud` を参照・更新しない。導入や確認では `gcloud init`、
ログイン、`aws configure`、クラウドのリソース操作を行わない。
既存の gcloud bind mount と `genv()` はそのまま使う。新しい認証情報の mount は追加しない。

### 更新・Google 側の再実行

- Google Cloud CLI: `sudo apt-get update && sudo apt-get install --only-upgrade -y google-cloud-cli`。
  APT 管理なので `gcloud components update` は使わない。
  導入処理だけをやり直す場合は、ワークスペースの root で
  `sudo bash .devcontainer/install-google-cloud-cli.bash` を実行する。
  共有のエージェント設定を更新する `install_beforehand.bash` 全体の再実行は不要。
- AWS CLI: Feature の `version` は既定の `latest`。
  新しい版を取り込むときは **Dev Containers: Rebuild Container Without Cache** を実行する。
  Feature のメジャー番号 `:1` は AWS CLI のメジャー番号ではない。
- 更新後も上記の version 確認を行う。構築・更新結果と、実際の CLI の版を記録する。

実コンテナの Rebuild と導入確認は main の環境で利用者が行う。
実機での確認結果と、隔離した fixture によるテスト結果は区別して記録する。

## ワークスペースの名前と状態の移行（#630）

旧 `usaturn/maatlog-poc` / `/workspaces/maatlog` から
`usaturn/agent-workspace` / `/workspaces/agent-workspace` へ切り替える。
GitHub のリネーム、ホストのフォルダ移動、コンテナ再構築、状態移行の実行は
**利用者が行う**。エージェントは実 HOME を変更しない。
実装 PR は、以下の人の受け入れ確認まで Draft のままにする。

### 1. 移行前の確認と dry-run

- 全てのコーディングエージェントを終了し、記憶・設定・セッションへの書き込みを止める。
  migration の lock は移行コマンド同士の排他であり、生きたエージェントを停止する機能ではない。
- main と登録された clone の `git status --porcelain` / `git worktree list` を確認し、
  作業中の worktree や未保存の成果物を記録する。他者の worktree を消さない。
- この PR の feature worktree の root で、Python 3.14 以上を使って次を実行する。
  依存は `tools/devenv` の既存 lock を使う。`plan` は HOME とバックアップに書かず、
  内容ではなく変更するパスと未対応の候補を JSON で表示する。

```bash
uv run --project tools/devenv --locked python -m tools.devenv_migration.workspace_state plan
```

対象は標準配置の `~/.claude/projects/`（記憶・記録）、`~/.claude.json` の projects、
`~/.codex/config.toml` の project trust、`~/.pi/agent/trust.json`、
`~/.pi/agent/sessions/` の既定セッション（下の階層に保存されたサブエージェントの子セッションを含む）
である。旧キー・旧記録は残す。
false / null / untrusted を許可に変換せず、Pi の session header の cwd 以外の会話本文も変えない。
Pi のセッションフォルダの移行先は、直下のセッションの cwd で決める。子セッションの cwd は
旧 root 配下のものだけを新パスに書き換え、旧 root の外（`/tmp` の作業ディレクトリや
似た名前の別フォルダなど）を指す cwd は変えない。直下にセッションが無いフォルダは、
旧 root 自体のフォルダを除いて対応を推測せずにコピーを見送り、`notices` に出す。
Claude の記録は内容をそのままコピーする。Codex の履歴・セッション本文は移行しない。

Claude の符号化名では子パスと似た名前の別フォルダを区別できない。
root と設定から対応が確認できた子パスだけをコピーし、不明な候補は `notices` に出す。
元のパスが確認できた候補だけ、次のように指定して plan をやり直す。
似た名前の別リポジトリを旧 root 配下だと推測して指定しない。

```bash
uv run --project tools/devenv --locked python -m tools.devenv_migration.workspace_state plan \
  --project-path /workspaces/maatlog/.claude/worktrees/example
```

`--old-root` / `--new-root` も明示できる。正規化された絶対 Linux パスを使う。
同一・包含関係・符号化の衝突・symlink・special file・異なる移行先・不正な設定では停止する。
Codex の inline `projects = {...}` など、元の本文を保持した追記ができない TOML も停止する。
この場合はバックアップを取って利用者が通常の `[projects."..."]` 形式に直してからやり直す。

カスタム `CLAUDE_CONFIG_DIR` / `CODEX_HOME` / `PI_CODING_AGENT_DIR` /
`PI_CODING_AGENT_SESSION_DIR` は自動対応しない。設定ファイルや CLI の sessionDir / memory
保存先の変更は環境変数だけでは検知できないため、利用者が別途確認する。
標準配置の成功をカスタム配置の移行成功とは扱わない。

### 2. 結果確認後の適用とバックアップ

dry-run のパスと notices を確認し、必要な project-path があれば apply にも同じ引数を渡す。
新しい絶対パスのバックアップ先を指定する。既存のバックアップは上書きしない。
バックアップはエージェントの状態ディレクトリの外に置き、以下の実パスを控える。

```bash
BACKUP="${HOME:?}/agent-workspace-state-backup-$(date -u +%Y%m%dT%H%M%SZ)"
printf '%s\n' "$BACKUP"
uv run --project tools/devenv --locked python -m tools.devenv_migration.workspace_state apply \
  --backup-dir "$BACKUP"
```

バックアップ directory は 0700、ファイルは 0600。変更する元ファイル・コピー元の記録と
復元用の `manifest.json` を保存する。**認証設定や会話を含み得るため、commit・Issue・PR・
共有ログへ添付しない**。apply の JSON は内容を表示しない。同じ状態への再適用は no-op。
途中失敗ではバックアップを残し、成功とは表示しない。原因を解消するまで繰り返さない。

### 3. リネームと登録値の切替（人の操作）

1. GitHub の Settings でリポジトリを `agent-workspace` にリネームする。新しいリポジトリを
   作らず、Issue・PR の履歴を引き継ぐ。旧 URL は履歴の参照に使えるが、origin は新名へ更新する。
2. コンテナと Herdr の利用を止め、ホストのワークスペースのフォルダを変更する。
   Dev Container を開き直し、必要な再構築を人が行う。コンテナ内の root が
   `/workspaces/agent-workspace` になったことを確認する。
3. main worktree と各 clone の既存 linked worktree は、移動前の絶対パスを `.git` に持つ
   場合がある。各リポジトリの main checkout から、所有者が移動後の各 worktree を指定して
   `git worktree repair <移動後のworktreeパス>` を個別に行い、一覧と両方向の接続を確かめる。
   実行前に、移動先の `.git`、管理側 `.git/worktrees/<管理名>/gitdir`、`commondir` の対応と、
   対象 run の所有・停止を照合する。HEAD と tracked/untracked/ignored の内容・モード・symlink を
   前後で比較し、dirty な資源も失わないことを確認する。登録されたアプリの origin は変えない。
   **`prunable` は登録パスに接続できないという情報であり、本体の消失や削除許可の証明ではない。**
   移動先に本体が残る場合も表示されるため、repair 前に一括 `git worktree prune` をしない。
4. ワークスペースの origin を利用者が更新する。

```bash
git remote set-url origin https://github.com/usaturn/agent-workspace.git
git remote get-url origin
```

`projects.toml` の `[workspace].repo` と origin は同じタイミングで切り替える。
**この PR をリネーム前の main に取り込むと、旧 origin が一覧に一致せず routing が止まる**。
切替中は通常のエージェント作業を再開せず、人の確認だけを行う。
main に取り込む前の確認には、移動・repair 済みの feature worktree にある候補の registry を
明示する（`CANDIDATE_ROOT` は利用者が実在する root に設定する）。

```bash
uv run --project tools/devenv --locked python -m tools.workspace \
  --registry "${CANDIDATE_ROOT:?}/projects.toml" which /workspaces/agent-workspace
```

結果が workspace と新 repo / main checkout を示すこと、Claude Code の記憶・trust、
Codex の trust、Pi の trust と既存セッションが新パスから使えることを人が確認する。
実施者・日時・dry-run のパス・実行結果・未対応の配置を #630 / PR に記録する。
バックアップや会話の内容は投稿しない。

確認後の Ready 化と PR のマージは利用者が判断する。マージ後、main worktree を新 origin/main
の detached HEAD に更新し、通常の `python -m tools.workspace which .` と
`./scripts/ci/verify-devenv.sh` を確認してからエージェント作業を再開する。
この手順は、コードのテスト成功と人の実環境の確認を別々に記録する。

### worktree 接続の受け入れと通常の復旧

リネーム後だけでなく、role/fix-check の入口が `category=environment` と `checkout_audit` を返した場合も、
全登録の接続を確認する。`unavailable_before` は開始前からの監査不能、`unavailable_after` は実行中の
監査不能、`content_changed` は内容の変化、`removed` は実行中に登録ごと回収されたことを示す。
いずれも worker が変更したという帰属ではない。`protected` は runner が保護する checkout（依頼の
`repository` の checkout。対象が分からないときは全登録。main worktree は対象でなければ監査しない）
かどうか、`target` は識別した対象自身の所見かどうか、`locked`/`prunable` は観測した登録の情報であり、
ロック理由や Git stderr は出力しない。保護対象でない登録は、パスのエントリが無いだけなら
不在として記録され、`checkout_audit` では止まらない。

- 本体が移動済みなら、上の所有・停止・metadata 照合と資源保全を行って個別に repair する。
- 親ディレクトリが消失していても Git 登録が残る場合は、回収済みとはしない。loop は残存登録を
  `retained` として報告する。保存済み run/result と実プロセスの停止、登録と所有資源の対応を確認し、
  所有者が対象パスだけの回収を判断する。ディレクトリ不在や `prunable` だけを根拠に削除しない。
  コンテナの作成直後の片付けが外す `/tmp` の登録は、この章の後の
  「コンテナの作り直しで本体が消えた `/tmp` の worktree の登録（#1087）」の節の条件で
  本体の消失を示した場合に限る。
- locked、権限不足、壊れた gitdir、未知の所有、別 run の登録は保護する。監査範囲や sandbox を
  狭めて進めず、照合できない対象は残存パスと理由を記録する。

復旧後の**新しい snapshot**で、監査対象の repository の全 checkout を読み取れることを確認する。
診断を実行する場所と監査対象は別に指定する。診断は、ワークスペースの checkout の root
（`tools/devenv` と `tools/agent_runner` がある場所）で実行する。main に取り込む前は、この手順を含む
候補の feature worktree の root を使う。アプリの root には `tools/devenv` が無いため、そこでは実行できない。
監査対象は、`category=environment` を返した role/fix-check の依頼に指定した `repository`
（修正の worktree。同じ repository のどの checkout を指定しても、全登録を診断する）である。
利用者がその絶対パスをシェル変数 `TARGET_REPOSITORY` に設定する。
ワークスペース自身を確かめる場合も、その checkout の絶対パスを設定する。コマンドはこのパスを
引用して 1 つの引数で渡すので、空白や改行を含むパスもそのまま使える。
実環境の接続修復・回収はこの診断コマンドでは行わない。

```bash
uv run --project tools/devenv --locked python - "${TARGET_REPOSITORY:?}" <<'PY'
import json
import sys
from pathlib import Path

from tools.agent_runner.workspace import CheckoutAuditError, require_auditable_checkouts

try:
    snapshot = require_auditable_checkouts(Path(sys.argv[1]))
except CheckoutAuditError as error:
    print(json.dumps({"category": "environment", "checkout_audit": [item.model_dump() for item in error.findings]},
                     ensure_ascii=False))
    raise SystemExit(1)
print(json.dumps({"auditable_checkouts": len(snapshot)}))
PY
```

成功した場合だけ、新しい run で role/fix-check を再実行する。開始時に監査不能だった古い run の
警告は、途中で接続が回復しても無変更として追認せず、停止記録や消費済みのレビュー予約を上書きしない。
汎用 runner の子の成功と監査警告は別であり、厳格な受け取り入口は識別した対象以外の監査できない登録を拒否する。
対象とそれ以外の checkout の内容の変化・登録ごとの回収と、対象自身の監査の失敗
（`unprotected_changes`。多くはほかのセッションの worktree）は拒否の理由にしない（`tools/agent_runner/interfaces.rst`）。

### 4. 元に戻す場合

移行後に新しい記憶・trust・設定を書いた場合、restore は全件の変更後 hash の不一致で止まり、
一部だけを戻さない。新しい成果を別に保存して内容を比較し、無条件上書きや手動削除で
確認を省略しない。次は、同じ HOME の復元 manifest を使う dry-run と明示適用である。
実際に控えたバックアップの絶対パスを `BACKUP` に設定する。

```bash
uv run --project tools/devenv --locked python -m tools.devenv_migration.workspace_state restore \
  --backup-dir "${BACKUP:?}"
uv run --project tools/devenv --locked python -m tools.devenv_migration.workspace_state restore \
  --backup-dir "${BACKUP:?}" --apply
```

元ファイルの bytes と mode を戻し、この移行で追加した記録ディレクトリだけを消す。
旧記録は apply でも残してある。途中失敗からの復元も、未変更 / 適用済みの hash を確認する。
バックアップの破損、異なる HOME、許可範囲外の manifest、symlink / special file では停止する。
ホストのフォルダ名・GitHub 名・origin・registry の切替はこの CLI では戻さない。
それらを戻す場合も人が順序を確認し、origin と registry を揃える。

## `/tmp` の残骸の定期の片付け（#1617）

`cleanup-workspace.bash` は、`/tmp` に残ったレビュー用の一時 clone やエージェントの中間出力のうち、
下の「残す条件」に当たらないと確かめられたものだけをディレクトリごと消す。当たるものと確かめられない
ものは、理由とパスをログに出して残す。条件の細目は `.devcontainer/cleanup-workspace.bash` の冒頭の説明に定義する。

zsh を開いたとき、前回から 24 時間たっていればバックグラウンドで動く。ログは
`~/.cache/agent-workspace/cleanup-workspace.log` で、実行のたびに上書きする。
コンテナの作成時と `install_beforehand.bash` の再実行でも動くが、その出力はこのログには書かれず、
`install_beforehand.bash` の出力の中に出る。

手で動かすときは、ワークスペースの main worktree で次を実行する（出力は端末に出る）。1 つ目は何も消さず、
消す予定のものと残す理由だけを表示する。2 つ目は、定期の実行と同じく、下の対象のほかに yarn の
キャッシュ（`~/.cache/yarn`）も消す。

```bash
AGENT_WORKSPACE_CLEANUP_DRY_RUN=1 bash .devcontainer/cleanup-workspace.bash
bash .devcontainer/cleanup-workspace.bash
```

### 対象

| ログの種類 | パス |
| --- | --- |
| `pr-review` | `/tmp/pr-review-*` |
| `review-fix-planning` | `/tmp/review-fix-planning.*` |
| `muse` | `/tmp/muse-<12 桁の 16 進数>` |
| `claude-code` | `/tmp/claude-<uid>/<プロジェクト>/<セッション ID>` と `/tmp/claude-<uid>/s/<番号>` |

`pr-review` のうち `session.json` のあるものは、レビューが保存済みか、担当の停止を確認済みで未着手のまま
失敗したかのどちらかだと pr-review の helper が確かめられたときに、helper が消す（下の
「`session.json` のある pr-review のセッション」）。無いものは、準備の途中で止まったと分かる形（直下が
clone した `repo/` と空の `review-backup/` だけ）のときだけ消す。`claude-code` は自分の uid のものだけを
対象にし、`CLAUDE_CODE_TMPDIR` で `/tmp` の外を指定したセッションの中間出力は対象にしない。

### 残す条件

どの種類も、次のどれかに当たれば残す。

- シンボリックリンクである
- 実行中のプロセスが中を cwd にしているか、中のファイルを開いている
- 中に、最後の書き込みから 1 日たっていないものがある（日数は `AGENT_WORKSPACE_CLEANUP_MIN_AGE_DAYS` で
  変えられる）。中を読み切れず、確かめられないときも残す

`session.json` のある pr-review のセッションで片付けスクリプトが調べるのは、この 3 つだけである。その先は
helper の検査に従うので、この節の残りは当てはまらない。ほかは、次のどれかに当たるときも残す。

- 中を読み切れない、または権限が無くて中身を消し切れない
- 中に pr-review のセッションがある
- 中の Git に、消すと失うものがある。中の `.git` を全階層で探し、次のどれかがあればディレクトリ全体を残す
  - ローカルにしか無い commit（reflog と stash を含む）。外のリポジトリから作った worktree では、
    外すとどの branch からも辿れなくなる commit
  - 未コミットの変更（追跡していないファイルを含む）
  - locked な worktree、studio worktree
  - 一時 clone と、そこから作った worktree が、別々のディレクトリにある
  - 状態を読めない `.git`

`/tmp` の外のリポジトリ（ワークスペースや `projects/<name>` など）から作った worktree は、上のどれにも
当たらなければ、`git worktree remove --force` で登録を外してから消す。登録を外せなければディレクトリを残す。

次のものは調べず、ディレクトリと一緒に消える。残したいものは `/tmp` の外へ移す。worktree なら
`git worktree lock` でも守れる。

- `.gitignore` で無視されたファイルと、Git の外に置いたファイル
- `.git` が対象のディレクトリから数えて 4 階層以上深い所にある一時 clone の、未コミットの変更（commit は調べる）
- `.git` という名前を持たない bare リポジトリ（`git clone --bare` で作ったものなど）。そこにしか無い commit も消える

### `session.json` のある pr-review のセッション

helper は、次のどちらかだと確かめられたセッションだけを消す。

- レビューが保存済みである（`review-backup/` の下書きと、`reviews/` の保存先の内容が一致する）
- 未着手のまま失敗した（実行の記録から担当の停止を確かめられ、下書きや候補一覧に成果が無い）

どちらの場合も、`worktree/` の HEAD がレビュー対象の commit のままで、未コミットの変更、`.gitignore` で
無視されたファイル、helper の知らないファイルがどれも無いことを求める。確かめられなければ、
`skip (unverifiable pr-review session): <パス>: <詳細>` と出して残す。

一方、ローカルにしか無い commit は調べない。`worktree/` で commit を作っても、HEAD を元の commit に戻して
あれば検査に通る。このとき reflog や、一時 clone の stash・branch にだけある commit は、セッションと一緒に
消える。要るものは、先に push しておく。

### 動作中の Claude Code と Muse の見分け方

待機中の Claude Code と Muse は、自分の中間出力を cwd にも開いたファイルにも持たないことがある。
そこで `.devcontainer/agent-tmp-in-use.py` が、動作中のプロセスごとに使うディレクトリを調べる。

- Claude Code: `~/.claude/sessions/<pid>.json` の記録をプロセスの開始時刻と照合してセッション ID を得る。
  `s/<番号>` は、そのセッションの会話の記録から得る
- Muse: プロセスが開いているセッションの記録からセッション ID を得る。ディレクトリ名の 12 桁は、
  その SHA-256 の先頭である

使うディレクトリを特定できない動作中のプロセスがあれば、それが使っている可能性のあるものをまとめて残す。

| 特定できない場合 | 残す範囲 |
| --- | --- |
| Claude Code の記録が無い、または読めない | `claude-code` のすべて |
| Claude Code が起動・再開・`/clear` の後、まだ発言の無いまま待機している | その起動・再開・`/clear` の 10 分前より後に書き込まれた `s/<番号>` |
| Claude Code が `/clear` の後で、起動時のセッションの中間出力を開いていない | そのプロセスの起動の 10 分前より後に書き込まれた `claude-code` |
| Muse がセッションの記録を開いていない | `muse` のすべて |

どちらの記録の形式も公式の文書に無く、Claude Code 2.1.358 と Muse 1.5.5 で確かめたものである。
更新で形式が変わって読めなくなると、消さずに残す側に倒れる。エージェントの動作中に
`cannot identify every directory ...` が並んで何も消えない状態が続くときは、これを疑う。

### ログの読み方

- `removed <種類> debris: <パス>`: 消したもの。dry-run では `dry-run: would remove <種類> debris: <パス>`
- `skip (<理由>): <パス>`: 残したもの。helper が残したものには、パスの後ろに `: <詳細>` が付く（複数行になることがある）
- `<種類> cleanup: removed=<N> skipped=<M>`: 種類ごとの件数。dry-run の `removed` は消す予定の件数

よく出る理由と対処は次のとおりである。残ったものは次の片付けでもう一度調べるので、理由が無くなれば消える。
不要な commit や変更が理由のものは、そのままでは残り続けるので、中身を確かめてから手で消す（表の下の手順）。

| 理由 | 意味と対処 |
| --- | --- |
| `younger than 1d` | 1 日以内に書き込みがあった。何もしなくてよい |
| `in use by a running process`、`used by running process <pid>` | 使用中。そのプロセスが終わるのを待つ |
| `cannot identify every directory used by running process <pid>: ...` | 上の「特定できない場合」に当たる。発言の無い待機中なら、そのセッションで発言するか終了すると解消する |
| `commit exists only in this repository: <SHA> in <パス>` | push していない commit がある（reflog や stash にだけあるものを含む。表示するのは 1 件だけ）。`git -C <パス> show <SHA>` で確かめ、要るなら `git -C <パス> branch <名前> <SHA>` で branch を作って push する |
| `commit is referenced only by this worktree: <SHA> in <パス>` | worktree を外すと辿れなくなる commit がある（表示するのは 1 件だけ）。要るなら `git -C <パス> branch <名前> <SHA>` で branch を作る。push はしなくてよい |
| `uncommitted changes: <パス>` | `git -C <パス> status` で確かめ、要るなら commit して push するか、別の場所へ移す |
| `locked worktree: <パス>` | `git -C <パス> worktree list --verbose` でロックの理由を確かめ、不要なら `git worktree unlock` する |
| `repository has a worktree outside this directory: <パス>` | 一時 clone から作った worktree が外にある。不要なら、その worktree を先に `git worktree remove` で外す |
| `pr-review session inside: <パス>` | 中に pr-review のセッションがある。レビューが保存済みかを確かめ、`session.json` があれば、表の下の helper の `cleanup` で先にそのセッションを消す |
| `unverifiable pr-review session` | helper の検査に通らなかった。`<詳細>` が helper の挙げた理由である。中身が不要なら、表の下の helper の `cleanup` で消す |
| `no permission to remove the contents of: <パス>` | 書き込みか検索の権限が無いディレクトリがある。中身が不要なら権限を付ける |

使用中でなく、中身が不要だと確かめたものは、利用者が手で消してよい。中に外のリポジトリから作った
worktree があれば、先に `git worktree remove` で登録を外す。

ただし、`session.json` のある pr-review のセッションは、ほかのディレクトリの中にあるものも含めて、手で消さない。
worktree の登録を外すだけでは、元のリポジトリに `refs/pr-review/<PR 番号>` が残る。ワークスペースの
main worktree で helper の `cleanup` を実行すると、登録・ref・ディレクトリをまとめて片付ける。

```bash
python3 .agents/skills/pr-review/scripts/pr_review_workspace.py cleanup --state '<パス>/session.json'
```

このコマンドは、レビューが保存済みなら、`worktree/` の未コミットの変更や無視されたファイルも一緒に消す。
消すのはセッションのディレクトリ全体なので、その直下や `review-backup/` にある helper の知らないファイルと、
一時 clone の stash・branch も消える。
保存済みだと確かめられなければ拒否する。拒否されたもの（保存する前に失敗したセッションなど）は、
`.agents/skills/repo-cleanup-after-merge/SKILL.md` の手順 5 に従って扱う。

使うディレクトリを調べる処理そのものが失敗すると、その種類は 1 件も消さず、
`cannot list the directories used by running processes` を理由に出し、終了コードを 1 にする。
定期の実行では終了コードが表示されないので、ログで確かめる。失敗の内容はその直前に出る。

## コンテナの作り直しで本体が消えた `/tmp` の worktree の登録（#1087）

pr-review・review-fix-planning・PR 修正ループなどの使い捨て worktree は `/tmp` の下に作る。
コンテナの作り直しでは、`/tmp` を置く overlay の書き込み層が初期化されて本体は消えるが、
管理側の登録（`<repo>/.git/worktrees/<id>/`）はワークスペースの bind mount に残る。
残った登録は `git worktree list` に `prunable` として現れ続ける。`postCreateCommand`
（`install_beforehand.bash --after-create`）から `cleanup-workspace.bash --after-create`
が走り、作り直し直後の一度だけこの登録を外す。zshrc の定期実行と引数なしの手動実行では
この段階は動かず、skipped の 1 行だけを出す。`install_beforehand.bash` を手で再実行するときも
`--after-create` を付けない（stop/start の後の再実行を作成直後と取り違えて `/tmp` の
登録を外さないため。stop/start では overlay の書き込み層が残り `/tmp` は消えない）。

対象は `projects.toml` の各登録先（ワークスペースの main worktree と `projects/<name>`
の clone）の管理側ディレクトリ `<common-dir>/worktrees/<id>/` を 1 つずつ調べる。
clone の無い・git の checkout として読めないプロジェクトの登録先は 1 行出して飛ばす。
登録先のパスにある checkout の origin が `projects.toml` のその登録先の repo と
一致するかは `tools.workspace which`（route check と同じ origin の解析）で照合し、
一致しない checkout（別のリポジトリ・origin 未設定）の登録には触れずに飛ばす。
ワークスペースの main worktree を読めないとき、または origin が一致しないときは
飛ばさず、この段階の失敗とする。
外すのは次の条件をすべて満たす登録だけである。

- `/tmp`（`AGENT_WORKSPACE_CLEANUP_TMP_ROOT` で差し替え可）が `overlay` か `tmpfs` にある。
  それ以外（ホストの bind mount・volume など、作り直しで消えないもの）なら段階全体を
  理由を出して実行しない
- 登録パス（管理側の `gitdir` が指す先）が `/tmp` の物理パスの下にあり、登録パスにも
  `/tmp` 直下の最上位のエントリ（`/tmp/pr-review-1061-7655bd6b/worktree` なら
  `/tmp/pr-review-1061-7655bd6b`）にもエントリが無い。最上位のエントリが残る登録は、
  本体が同じセッションの中で移動したか今のコンテナで作り直されたものなので外さない
  （`git worktree repair <移動先>` で戻せる）
- locked でない
- 管理側のディレクトリ（中身を含む）に、今のコンテナ（PID 1）の起動より新しいものが無い。
  同じコンテナで作って消した・移動した登録を、同じコンテナでの手動の再実行が外さない
  ための条件である

これらがそろった登録は「作り直しで本体が消えた」とみなし、
`git -C <repo> worktree remove -- <登録パス>` で 1 件ずつ外す。
force・`git worktree prune`・管理側ディレクトリの `rm` は使わない。
本体が残る登録、ワークスペースの中（`.claude/worktrees/`・`tmp/agents/` など
bind mount の上）の本体の無い登録、`gitdir` が正規化された絶対パスとして読めない登録は
対象外である。本体の無いまま残す登録には理由を出す。

「ワークスペースの名前と状態の移行（#630）」の章の「ディレクトリ不在や `prunable` だけを根拠に
削除しない」と矛盾しない。`prunable` は登録パスに接続できないという情報にすぎないが、
ここでは overlay/tmpfs の初期化・最上位のエントリの不在・管理側の更新時刻という
別の事実で本体の消失を示した場合に限って外す。

作り直しでは、`/tmp` の下に一時的に作ったものは消える前提である。作り直しの前に
`git worktree move` を使わずに永続的な場所へ手で移して repair していない本体は保護せず、
その登録は外れる（移動先は探さない）。残したい worktree は作り直しの前に
`git worktree move` で移すか、移した直後に `git worktree repair` する。また、
ワークスペースは bind mount なので、WSL の host 側や同じ bind mount を開いた別のコンテナで
`git worktree add /tmp/...` した登録は、このコンテナからは本体の有無を区別できず
外されうる。残したい登録は `git worktree lock` で守る（locked な登録は外さない）。

出力の行は次のとおりである。

- `removed stale worktree registration: <登録パス> (repository: <repo>)`: 外した登録
- `dry-run: would remove stale worktree registration: <登録パス> (repository: <repo>)`:
  dry-run で外す予定の登録
- `kept worktree registration without its directory: <登録パス> (repository: <repo>): <理由>`:
  本体が無いが外さなかった登録と理由。管理側の `gitdir` から登録パスを取り出せない登録は、
  `<登録パス>` の位置に管理側のディレクトリ（`<common-dir>/worktrees/<id>`）が出る
- `stale worktree registration cleanup: removed=<N> kept=<M>`: 段階の要約
- `stale worktree registration cleanup: skipped (<理由>)`: 段階を実行しなかった
  （`--after-create` なし、`/tmp` が overlay・tmpfs 以外）

段階の失敗（`/tmp`（`AGENT_WORKSPACE_CLEANUP_TMP_ROOT`）を解決できない、登録先の一覧・
コンテナの起動時刻・fstype を取れない、ワークスペースの main worktree を読めない、
ワークスペースの main worktree の origin が `projects.toml` の `[workspace]` の repo と
一致しない、`git worktree remove` の失敗）は残りの片付けを続けたうえで
`cleanup-workspace.bash` の終了コードを 1 にし、`install_beforehand.bash` は WARN にして
続ける。
手で確かめるときは次を実行する（`AGENT_WORKSPACE_CLEANUP_DRY_RUN=1` は全段階で
削除せず、対象だけを表示する）。

```bash
AGENT_WORKSPACE_CLEANUP_DRY_RUN=1 bash .devcontainer/cleanup-workspace.bash --after-create
```

## WSL2 から Windows の ResoniteLink に接続する（#1193・#1318）

Dev Container は `--network=host` で起動し、WSL 上の Docker ホストとネットワーク名前空間を共有する。
この構成の前提は Windows 11 22H2 以降、mirrored networking に対応する WSL2、および WSL 内で動く
Docker Engine である。Docker Desktop、WSL NAT、リモート Docker で同じ経路は保証しない。
Docker の既定の bridge からは届かなかった記録がある（[#1193](https://github.com/usaturn/agent-workspace/issues/1193#issuecomment-7067143114)）。

Windows の `%UserProfile%\.wslconfig` の既存の `[wsl2]` 節に、次の設定を入れる。
Windows 側の PowerShell で `wsl --version` と `wsl -l -v` を実行し、対象が WSL2 であることを確認する。
詳細は [Microsoft の WSL ネットワークの説明](https://learn.microsoft.com/en-us/windows/wsl/networking) を参照する。

```ini
[wsl2]
networkingMode=mirrored
```

変更の反映には Windows 側で `wsl --shutdown` を実行して WSL を起動し直す。**実行すると全 WSL ディストリビューションが停止する。**
作業中のセッションがないときにホスト側で行う。既存の bridge コンテナは **Dev Containers: Rebuild Container** で作り直すまで bridge のままである。
コンテナの作成や通常の開発に Resonite の起動は不要で、接続を確認するときだけ Windows 側で Resonite を起動する。

### ResoniteLink の接続先と確認

Windows 側で対象の Resonite セッションの ResoniteLink を有効にし、画面に表示されるポートを確認する。
Resonite または WSL を再起動した後は、同じポートだと仮定せず表示を確認し直す。コンテナ内で次を実行する。

```bash
resoloop --version
resoloop discover --json --discovery-seconds 25
printf 'ResoniteLink port: '
read -r port
url="ws://localhost:${port}/"
resoloop status --url "$url" --json
resoloop doctor --url "$url" --json
```

`discover` の候補が複数なら、対象セッションと実際に表示されたポートを照合する。候補が 0 件でも、明示 URL の接続とは別に判定する。
`--url` の代わりに `RESONITE_LINK_URL` に同じ URL を設定できる。固定ポートや固定 WSL IP は不要。
`doctor` は終了コードだけでなく接続項目の結果を読み、CLI の導入確認とは区別する。
`RESOLOOP_TEXTURE_TRANSFER=data` や写真・DLL の mount は画像やファイルの受け渡し用で、接続経路を変更しない。

接続できないときは次の順に確認する。

1. Windows 側: ResoniteLink が有効か確認する。PowerShell で `Get-NetTCPConnection -LocalPort <port> -State Listen` を使い、表示されたポートで対象が待ち受けているか調べる。
2. WSL 側: mirrored が有効か確かめ、まず WSL のシェルから IPv4 の `127.0.0.1` と対象ポートへの TCP 到達を調べる。IPv6 の `::1` は Windows へのこの経路では使わない。
3. Docker ホスト側: `docker inspect --format '{{.HostConfig.NetworkMode}}' <container>` が `host` になっているか確認する。
4. コンテナ内: ResoniteLink 画面と明示 URL のポートを照合し、`status` と `doctor` を確認する。
5. 名前解決: `getent ahostsv4 localhost` で IPv4 loopback を確認する。`host.docker.internal` の追加だけでは Windows の loopback への到達は保証されない。
6. Firewall: Windows と WSL の Hyper-V ファイアウォールの適用規則を確認する。ファイアウォールを全面的に無効化しない。
7. 転送競合: Windows 側の VS Code の **Ports** と WSL の `ss -ltn` を確認する。旧ウィンドウが同じポートを転送している場合は、その転送の所有者を確かめる。使用中のプロセスは勝手に終了しない。

### プレビューと待受範囲

WSL mirrored と host network の組み合わせでは、loopback で待ち受けるプレビューを Windows から同じポートで開く。
`forwardPorts` は空にする。Docker の `-p` は host network では効かず、VS Code の自動・手動転送とは別の設定である。
旧 bridge などプレビューを直接開けない環境では、必要なポートだけ VS Code の **Ports** 画面から転送する。
この転送は ResoniteLink への経路を作るものではない。

| ポート | 用途 |
|---|---|
| 8000 | blog の `sphinx-autobuild`、nova-parser-regional の既定ポート |
| 8788 | blog の `wrangler pages dev`（#661） |
| 9200 | nova の HTML プレビュー（#818） |
| 起動時に選択 | Plannotator の loopback レビュー画面 |

host network のコンテナと WSL 上のプロセスはポートを共有する。Windows 側の待受や別ウィンドウの転送も
mirrored 環境ではポート競合の原因になる。LAN に公開しないサービスは `127.0.0.1` に bind する。
`0.0.0.0` に bind すると WSL の全インターフェースで待ち受け、規則によっては LAN から到達できる。
既存の localhost relay の待受設定は変更しない。

## uv の Python 実行環境（#561）

通常の開発・検証では、uv で使う・入れる Python を **3.14 以上**に揃える。
`projects/maatlog/pyproject.toml` と `tools/devenv/pyproject.toml` の要件も
`requires-python = ">=3.14"` である。PR レビュー helper は Python 3.14 の
構文を使うため、旧版で起動すると処理を始める前に SyntaxError になる。

uv は既定では uv 管理の Python をシステムの Python より優先する。
旧版を一度導入すると、上位に `.venv` が無い `/tmp` の worktree などで
`uv run --no-project python` が旧版を選ぶことがある。これを防ぐため、
`devcontainer.json` の `containerEnv` に次を設定している。

```json
{
  "UV_PYTHON_PREFERENCE": "system",
  "UV_PYTHON_DOWNLOADS": "manual"
}
```

- `system`: uv 管理の旧版があっても、通常の探索ではシステムの Python を優先する。
  このコンテナの `/usr/bin/python3` は 3.14 以上であることが前提。
- `manual`: 必要な版が見つからないとき、`uv run` などが自動で Python を
  ダウンロードしない。明示的な `uv python install` は許可する。

`containerEnv` を使うので、cwd に関係なく、Herdr のペインや各エージェントを含む
コンテナ内のプロセスに同じ設定が渡る。ユーザー別の `uv.toml` や
プロジェクトの設定、`install_beforehand.bash` に同じ設定を重複して置かない。
Dev Container 外の環境や CI の Python 選択は変えない。

これは版番号の強制フィルターではない。`--python` / `UV_PYTHON` による明示指定、
有効な仮想環境や探索された `.venv`、システム側の別の Python は別途確認する。
既に 3.12 が入っていれば `--python 3.12` は使えるため、通常環境では
旧版を使う・入れる操作をしない。設定だけでは既存の旧版 venv も更新されない。
uv の仕様は [Python versions](https://docs.astral.sh/uv/concepts/python-versions/) を参照する。

### 既存コンテナの移行

1. `uv python list --only-installed` と、利用中の venv の `pyvenv.cfg` にある
   `home` / `version_info` を確認する。旧版に依存する処理を終了し、
   旧版を参照するプロジェクトの venv があれば、要件に合う Python で作り直してから削除する。
   他の作業者が利用中の interpreter は削除しない。
2. 不要な uv 管理の 3.12 とキャッシュを整理する。

   ```bash
   uv python uninstall 3.12
   uv cache prune
   ```

   他の 3.14 未満の版があれば、同じ確認をしてから個別に uninstall する。
3. **人間が Dev Containers: Rebuild Container を実行する。**
   `containerEnv` はコンテナ作成時に反映される。設定ファイルの保存、
   installer の再実行、エージェントの再起動だけでは既存コンテナ全体に反映されない。
   Rebuild 後に Herdr とエージェントを起動し直す。
4. Herdr のペインで起動したエージェントのシェルでも、次を実行する。
   上位に venv が無い一時ディレクトリで、通常実行は 3.14 以上、
   未導入の 3.12 の明示指定は `No interpreter found` と
   download が `manual` である旨を表示して失敗することを確認する。

   ```bash
   (
       set -eu
       CHECK_DIR="$(mktemp -d)"
       trap 'rm -rf -- "${CHECK_DIR:?}"' EXIT
       cd -- "$CHECK_DIR"
       printf 'preference=%s downloads=%s\n' "${UV_PYTHON_PREFERENCE-}" "${UV_PYTHON_DOWNLOADS-}"
       uv run --no-project python -c 'import sys; print(sys.version); assert sys.version_info >= (3, 14)'
       if uv run --no-project --python 3.12 python -c 'import sys; print(sys.version)'; then
           printf 'Unexpected: Python 3.12 is still available\n' >&2
           exit 1
       fi
   )
   ```

   通常実行が旧版なら `UV_PYTHON`、`VIRTUAL_ENV`、PATH と venv の参照先を確認する。
   3.12 の明示指定が成功するなら、まだ探索先に 3.12 がある。
   なお、同じ環境変数を渡した子シェルでの検証は、実際の Rebuild と新しい
   Herdr ペインでの確認の代わりにはならない。

### 3.14 未満で互換性を確認する場合

必要な場合に限り、一意な一時ディレクトリへ interpreter とキャッシュを隔離する。
次は 3.12 の確認例。`--no-bin` により通常の `~/.local/bin` に executable を残さず、
終了時（失敗時を含む）に一時領域を削除する。必要なパッケージを `--with` で
追加する場合も、同じ `UV_CACHE_DIR` を使う。

```bash
(
    set -eu
    PYTHON_CHECK_DIR="$(mktemp -d)"
    trap 'rm -rf -- "${PYTHON_CHECK_DIR:?}"' EXIT
    cd -- "$PYTHON_CHECK_DIR"
    env -u UV_PYTHON -u VIRTUAL_ENV \
        UV_PYTHON_INSTALL_DIR="$PYTHON_CHECK_DIR/python" \
        UV_CACHE_DIR="$PYTHON_CHECK_DIR/cache" \
        UV_PYTHON_DOWNLOADS=manual \
        uv python install --no-bin 3.12
    env -u UV_PYTHON -u VIRTUAL_ENV \
        UV_PYTHON_INSTALL_DIR="$PYTHON_CHECK_DIR/python" \
        UV_CACHE_DIR="$PYTHON_CHECK_DIR/cache" \
        UV_PYTHON_DOWNLOADS=manual \
        uv run --no-project --python 3.12 python -c 'import sys; print(sys.version)'
)
```

これらの変数を通常のシェルへ export しない。互換性確認に使う旧版で
リポジトリの helper を実行せず、確認が済んだら通常の 3.14 以上へ戻る。

## プロジェクトの準備（`prepare`）

`install_beforehand.bash` の「Preparing the projects (clone and setup)」は、
`uv run --project tools/devenv --locked python -m tools.workspace prepare` を実行する。
その後、コンテナの作成時だけ ResoLoop の開発ツールを導入する。続く agy のステップでは、
サインイン済みなら superpowers プラグインを導入する。

`prepare` は一覧（`projects.toml`）の各プロジェクトを次のように扱う。

- `path`（既定は `projects/<name>`）が無い、または空のディレクトリなら、
  `https://github.com/<repo>.git` を clone し、`origin/HEAD` の detached HEAD にして
  local の branch を消す
- 同じリポジトリの clean な clone があれば、fetch も checkout もせずにそのまま使う
- origin が違う、未コミットの変更がある、clone ではないファイルがある場合は、
  警告して触らない（setup も実行しない）
- clone・setup に使える場合は、clone の root で `setup` の argv を順に実行する

1 件が失敗しても残りのプロジェクトは続け、最後に失敗した登録先をまとめて報告して
ERROR で止まる。結果は標準出力の JSON（`name`・`path`・`state`・`detail`）に出る。
何度実行しても同じ結果になるので、Dev Container の外や、警告を解消した後に、
同じコマンドを手で実行してよい。プロジェクトを指定するときは名前を足す
（`... prepare maatlog`）。

スクリプト側には force / reset / clean の経路を用意しない。

PR のレビューで作る一時 clone は、ここで用意した clone の Git データを借りる
（`.agents/scripts/review_target.py` の `clone`）。clone を消す・移す、または
`git gc --prune=now` で掃除すると、その時点で残っている一時 clone は読めなくなるので、
レビューが動いていないときに行う。clone が無い、または壊れているときは、GitHub から全体を clone する。

## ダウンロードキャッシュの保持（#1510）

WSL2 ホストの `${HOME}/.local/share/agent-workspace/cache` を、コンテナの
`/mnt/agent-workspace-cache` に読み書き可能な bind mount として接続する。
ホスト側のディレクトリが無ければ `initialize.bash` が作り、その下のディレクトリは各ツールが作る。
キャッシュが空の初回は従来どおりダウンロードし、同じホストでの 2 回目以降のリビルドでは
取得済みのブラウザやパッケージを再利用する。

| `containerEnv` の環境変数 | コンテナ内のパス | 対象 |
| --- | --- | --- |
| `PLAYWRIGHT_BROWSERS_PATH` | `/mnt/agent-workspace-cache/ms-playwright` | Playwright のブラウザ |
| `npm_config_cache` | `/mnt/agent-workspace-cache/npm` | npm のキャッシュ |
| `YARN_GLOBAL_FOLDER` | `/mnt/agent-workspace-cache/yarn-berry` | Yarn Berry の global folder（`enableGlobalCache` が既定の `true` なら、このフォルダーの `cache/` にキャッシュを置く） |
| `COREPACK_HOME` | `/mnt/agent-workspace-cache/corepack` | Corepack が取得する Yarn 本体 |
| `NUGET_PACKAGES` | `/mnt/agent-workspace-cache/nuget/packages` | NuGet のグローバルパッケージ |
| `NUGET_HTTP_CACHE_PATH` | `/mnt/agent-workspace-cache/nuget/http-cache` | NuGet の HTTP キャッシュ |
| `UV_CACHE_DIR` | `/mnt/agent-workspace-cache/uv` | uv のキャッシュ |

表の変数は postCreate（`prepare` と各プロジェクトの setup を含む）、対話シェル、
エージェントの親環境に設定される。Yarn classic の `YARN_CACHE_FOLDER` は設定せず、
そのキャッシュを postCreate で消す既存の方針（#913）は変えない。

agent runner が全 agent の子プロセスへ渡すのは、表のうち `PLAYWRIGHT_BROWSERS_PATH` だけである。
ほかのツールは runner の子プロセスでは既定の場所（uv なら `~/.cache/uv`）を使い、必要なら取り直す。
sandbox 内で `/mnt/agent-workspace-cache` に書き込めるかは agent ごとに異なり、
ほかの 6 変数を渡すと書き込みが拒否され、ツールが失敗することがあるためである。
RED の確認で実行する pytest は runner とは別経路で `PLAYWRIGHT_BROWSERS_PATH` を受け取る。
この経路では従来から `UV_CACHE_DIR` も渡すため、uv は表のパスを使う。

uv のキャッシュと `projects/` 配下の `.venv` は、ホストで同じファイルシステム上にあっても、
コンテナでは別の mount point にある。`link(2)` は mount point をまたげない（`EXDEV`）ため、
uv はハードリンクを作れず、既定のフォールバックでファイルをコピーして導入する。
ハードリンクの警告が出ても導入には支障がない。`UV_LINK_MODE` は設定しない。

この bind mount 上のキャッシュは、ワークスペースのスクリプトでは自動で掃除しない。
容量が大きくなったら、コンテナを停止してから、利用者がホスト側のキャッシュのうち
不要なツールのディレクトリを削除する。次のリビルドでは必要なものを取り直す。

### リビルド後に再利用されることを確認する

1. ホスト側のキャッシュが空の状態から、同じホストで **Dev Containers: Rebuild Container** を 2 回実行する。
   どちらも postCreate と `prepare` が最後まで通ることを確認する。比較の間はキャッシュを削除しない。
2. 各リビルドの完了後、コンテナ内で次を実行する。`printenv` の値を表と照合し、
   `du` の結果を控えて 2 回目もキャッシュの容量が保たれていることを確認する。

   ```bash
   printenv PLAYWRIGHT_BROWSERS_PATH npm_config_cache YARN_GLOBAL_FOLDER COREPACK_HOME NUGET_PACKAGES NUGET_HTTP_CACHE_PATH UV_CACHE_DIR
   du -sh /mnt/agent-workspace-cache/*
   ```

   runner の子プロセスでも `printenv PLAYWRIGHT_BROWSERS_PATH` を実行し、
   `/mnt/agent-workspace-cache/ms-playwright` が表示されることを確認する。

3. postCreate のログで、2 回目は Chromium や npm・Yarn・NuGet の取得済みパッケージが
   再ダウンロードされていないことを確認する。各ログから `prepare` の開始・終了時刻を記録し、
   1 回目と 2 回目の所要時間を比較する。

## ResoLoop の開発ツール（#1184）

Dev Container に次のツールを入れる。

- **.NET SDK**: `ghcr.io/devcontainers/features/dotnet:2` が `10.0.2xx`、10.0 系の最新、`11.0.1xx` の順に入れる。
  Flux-SDK 1.11 対応版の ResoLoop は `global.json` で 11.0.1xx を選ぶ。以前の ref は 10.0.2xx でビルドできる。
  11.0.1xx SDK に付属する .NET 11 ランタイムで Flux-SDK と Resonite の managed DLL を読み込む。
- **Blender**: Dev Container のイメージ（`.devcontainer/Dockerfile`）で、Ubuntu の apt から `blender`、`python3-numpy`、
  `libegl1`、`libgl1` を入れる（#1509）。パッケージ集合の定義は Dockerfile だけにある。
  Docker の build キャッシュが層を再利用するので、2 回目以降のリビルドでは取得しない。
  Blender の実行ファイルは `/usr/bin/blender` にある。
  層を作り直すまで Blender とその依存は更新されない。更新するときは
  **Dev Containers: Rebuild Container Without Cache** で層を作り直す。
- **ResoLoop CLI**: 既定では usaturn/resoloop の `main` を `~/.cache/resoloop-toolchain/` 配下の
  一時ディレクトリに浅く clone し、その時点の commit をビルド・pack して .NET の global tool として入れる。
  スクリプトの終了時に一時ディレクトリは削除される。登録された clone `projects/resoloop` は使わない。
  NuGet パッケージの版だけを `<CLI の版>-dev.g<commit の先頭 12 文字>.h<ref と commit の組の SHA-256>` にする。
  `resoloop --version` が示す CLI の版はプラグインの互換性判定に使われるため、取得した ref の
  `RLoop.Cli.csproj` の `Version` のままにする。
  `/usr/local/bin/resoloop` は、`~/.dotnet/tools/resoloop` を
  `DOTNET_ROLL_FORWARD=LatestMajor` で起動するラッパーである。
- **Flux-SDK**: 導入のたびに NuGet.org で `Papaltine.FluxSDK` の最新正式版を選び、`--framework net11.0` を指定して global tool に入れる。
  `/usr/local/bin/flux-sdk` は、`~/.dotnet/tools/flux-sdk` を同じく
  `DOTNET_ROLL_FORWARD=LatestMajor` で起動するラッパーである。

Flux-SDK 1.11.0 とこれに対応した ResoLoop のソース版は `net11.0` を対象とする。公開版 ResoLoop 0.2.0 は `net10.0` 向けで、ラッパーから起動すると `DOTNET_ROLL_FORWARD=LatestMajor` を引き継いで .NET 11 の managed DLL を読み込める。

このツール一式の起動に必要な環境変数は `HOME` と `PATH` だけで、agent runner の `env` は
変えない。.NET は既定の `/usr/share/dotnet` にあるので `DOTNET_ROOT` は渡さなくてよい。
`/usr/local/bin` と `/usr/bin` はイメージの `PATH` に含まれる。
ResoLoop が読む次の変数も、この導入手順では設定しない。

- `RESONITE_MANAGED_DATA_PATH`、`RESOLOOP_TEXTURE_TRANSFER`、`RESOLOOP_SCREENSHOTS_DIR`、
  `RESONITE_LINK_URL`、`RESONITE_LOG_PATH` は `host-assets` と `net-probe` が扱う。
- `RESOLOOP_BLENDER_EXECUTABLE`、`RESOLOOP_FLUX_EXECUTABLE`、`RESOLOOP_FLUX_DEPLOYER` は、
  必要なツールが `PATH` 上にあるため設定不要である。

### 導入に失敗したとき

.NET SDK はイメージの作成時に feature で入れる。Blender もイメージ（`.devcontainer/Dockerfile`）の作成時に apt で入れる。
apt のパッケージ一覧の更新、または Blender とその依存パッケージのダウンロードに失敗した場合は、
警告を出し、Blender の無いイメージで Dev Container の作成と `prepare` を続ける。
Blender が無いことは postCreate のツール確認で `blender: FAILED` として通知され、最後にも `ERROR` が出る。
Blender の無い層もキャッシュされるため、取得し直すには **Dev Containers: Rebuild Container Without Cache** を実行する。
パッケージの展開・設定に失敗した場合はイメージのビルドが止まる。feature の失敗時も Dev Container の作成は止まる。

`install_beforehand.bash` の
「Installing the ResoLoop toolchain (checking Blender / ResoLoop CLI from usaturn/resoloop main / Flux-SDK)」では、
ResoLoop CLI と Flux-SDK を入れ、Blender は確認だけを行う。
このステップが動くのは `--after-create` が付くコンテナの作成時だけである。
`install_beforehand.bash` を手で再実行しても導入しない。

このステップが失敗しても、作成時の `prepare` はすでに完了している。`WARN` を出して
後続の agy のステップに進み、最後に `ERROR` を出して非 0 で終了する。
失敗したツールと理由は、先に出る `[resoloop-toolchain]` の `FAILED` 行で確認できる。

ResoLoop の取得・ビルド・導入に失敗しても、公開版には切り替えず、導入記録も書き換えない。
指定した branch が存在しない、同名のタグしかない、Flux-SDK の系列が合わない、
`global.json` が指定する .NET SDK が入っていないといった場合は、`resoloop: FAILED` の行に理由が出る。
必要な SDK が無いときは、この失敗への対処として `devcontainer.json` を変更せず、
作業を続けられない理由として Issue #1484 に書く。

`blender: FAILED` のときは、スクリプトの再実行では直らない。Blender はイメージで入るので、
**Dev Containers: Rebuild Container Without Cache** でコンテナを作り直す。
postCreate の最後の `ERROR` も同じことを案内する。

ResoLoop CLI や Flux-SDK の導入をやり直すには、利用者が bwrap の sandbox の外の端末で、
ワークスペースの root から次を実行する。スクリプトが `/usr/local/bin` の入口のラッパーの作成に `sudo` を使うので、
コマンド自体には `sudo` を付けない。

```bash
bash .devcontainer/install-resoloop-toolchain.bash
```

引数なしで再実行すると、ResoLoop は既定の ref（`main`）のその時点の commit をビルドした版に、
Flux-SDK はその時点の NuGet.org の最新正式版に更新する。取得・更新に失敗した場合は非 0 で終了する。

### ResoLoop CLI の切り替え

ワークスペースの root から、bwrap の sandbox の外の端末で、`sudo` を付けずに実行する。

```bash
bash .devcontainer/install-resoloop-toolchain.bash --ref <branch>   # usaturn/resoloop の branch の build に切り替える
bash .devcontainer/install-resoloop-toolchain.bash                  # 既定（main）に戻す
bash .devcontainer/install-resoloop-toolchain.bash --published      # NuGet の公開版 0.2.0 を入れる
```

- `--ref` が受け付けるのは usaturn/resoloop に push 済みの branch 名だけである。
  タグや commit の SHA を指定すると `FAILED` になる。
- 切り替えると `/usr/local/bin/resoloop` が起動する global tool が変わり、同じコンテナで実行中の
  ほかのセッションにも効く。ほかの ResoLoop の作業や Dev Container の作り直しと同時に行わない。
- 切り替えた後、同梱スキルを使うセッションでは `skills sync` をやり直す。
  手順は `.agents/projects/resoloop.md` の「同梱スキル」を参照する。
- 導入した CLI の出どころは `$HOME/.local/state/resoloop-toolchain/resoloop` に記録される。

### 確認と更新

導入せずに確認するには `--check` を使う。agent runner の担当に渡す環境と同様に、
`HOME` と `PATH` だけでも動くことを 2 行目で確かめられる。どちらにも `sudo` を付けない。

```bash
bash .devcontainer/install-resoloop-toolchain.bash --check
env -i HOME="$HOME" PATH="$PATH" bash .devcontainer/install-resoloop-toolchain.bash --check
```

結果はツールごとの `OK` または `FAILED` 行に出る。`--check` は配布元に問い合わせず、インストール済み Flux-SDK のパッケージ版とラッパーから取得した実版を照合する。ソース版の導入記録に対応系列があればその major.minor も照合し、系列が記録されていない旧形式の場合は警告を出す。`--check` は導入済みのパッケージ版と CLI の版を
記録と照合する。一致すれば `resoloop` の行に `OK <CLI の版> ref <ref> commit <commit> package <パッケージ版>`、
公開版なら `OK 0.2.0 published (NuGet)` と出る。記録が無い、またはパッケージ版か CLI の版が記録と違う場合は
`FAILED` になる。ソース版の記録のまま公開版 0.2.0 が入っている場合も、パッケージ版が違うため `FAILED` になる。
記録との照合に通っても、既定と違う ref や公開版が入っているときは `WARN` を出す。
別の `resoloop` や `flux-sdk` が `PATH` の先にある場合も `WARN` を出す。

.NET 11 のランタイムは `dotnet-runtime-11` の行で確かめる。無ければ `FAILED` になる。
`/usr/local/bin` の入口は、何も無い場所にだけラッパーを置き、既存のファイルや
シンボリックリンクは置き換えない。#1373 より前に作ったコンテナの入口は
`~/.dotnet/tools/<name>` へのシンボリックリンクで、`FAILED`（.NET 11 で動かない）になる。
.NET 11 のランタイムと同じく、Dev Containers: Rebuild Container でラッパーに替わる。

Rebuild Container の後、Resonite 2026.11.24.1272 以降の managed DLL を受け口から参照できるようにしたら、
次で .NET と Flux の読み込みを確かめる。

```bash
dotnet --list-sdks
dotnet --list-runtimes
/usr/local/bin/resoloop doctor
(cd "$(mktemp -d)" && /usr/local/bin/resoloop flux node search DynamicImpulse --refresh --json)
```

- `dotnet --list-sdks` に `10.0.2xx` と `11.0.1xx` があり、`dotnet --list-runtimes` に
  `Microsoft.NETCore.App 11.0.x` が出る。
- `doctor` は終了コードも `ready` の行も managed DLL の読み込みの成否を表さない
  （`resonite-managed-data` は必須の確認ではない）。`[pass] resonite-managed-data:` の
  行が出ることで判定する。
- `flux node search` はキャッシュの鍵が DLL の内容を見ないので、`--refresh` を付けて
  新しい一時ディレクトリで実行する。終了コード 0 で、結果に `DynamicImpulse` を含む
  ノードがあれば読めている。

- branch から ResoLoop を導入するたびに、`install-resoloop-toolchain.bash` が ref の
  `FluxCompatibility.SupportedSeries` と導入する Flux-SDK の版の系列を照合し、違えば `FAILED` にする。
  系列が異なる場合は期待する系列と導入した実版を表示して終了し、ResoLoop の入れ替えと記録更新を行わない。
  `--published` でも Flux-SDK は最新正式版を使う。公開版 ResoLoop の更新先は `RESOLOOP_PUBLISHED_VERSION` で指定し、ソースブランチの系列検査は対象外となる。
- 既定の ResoLoop が指定する .NET 11 SDK の feature band が変わったら、`devcontainer.json` の dotnet feature の
  `additionalVersions` にある `11.0.1xx` を合わせる。`version` の `10.0.2xx` は以前の ref、`additionalVersions` の
  `10.0` は .NET 10 のツールに使う。ソース版の導入では、取得した ref の `global.json` に合う SDK があることを pack の前に確認する。
  `--published` と `--check` はソースをビルドしないため、.NET 10 SDK と .NET 11 ランタイムを導入した既存コンテナでも実行できる。
- apt で必要な版の Blender を入れられなくなったら、公式の tarball への切り替えを検討する。
  切り替える場合は `.devcontainer/Dockerfile` を変更する。

#1184 より前に作ったコンテナには、Dev Containers: Rebuild Container で導入する。
.NET SDK は feature で、Blender はイメージ（#1509）で入れるため、スクリプトの再実行だけでは入らない。

## Resonite 資材の読み取り専用 mount（#1194）

Windows で動く Resonite の写真と、利用者の Resonite インストールと同じ版の managed DLL を、
WSL2 ホストの専用ディレクトリからコンテナへ読み取り専用で公開する。対象は次の 2 ディレクトリだけで、
Windows のユーザーフォルダ全体や Steam ライブラリ全体は公開しない。受け口は、Windows 側の写真フォルダと
`FrooxEngine.dll` のあるフォルダへの symlink にする（コピーしない）。

| 用途 | WSL ホスト側 | コンテナ側 | 環境変数 |
|---|---|---|---|
| 写真の読み取り元 | `$HOME/.local/share/agent-workspace/resonite/photos` | `/mnt/resonite/photos` | `RESOLOOP_SCREENSHOTS_DIR=/mnt/resonite/photos` |
| managed DLL | `$HOME/.local/share/agent-workspace/resonite/managed` | `/mnt/resonite/managed` | `RESONITE_MANAGED_DATA_PATH=/mnt/resonite/managed` |
| data モードのテクスチャ転送 | — | — | `RESOLOOP_TEXTURE_TRANSFER=data` |

`devcontainer.json` の `mounts` は Docker の `type=bind,readonly` でこの 2 本だけを足し、
`containerEnv` が表の 3 変数を常に設定する。`initialize.bash` は WSL ホストで通常ユーザーとして
`setup-resonite-assets.bash auto` を呼び、受け口を分類する。使えない受け口（ディレクトリへ解決しない symlink、
ディレクトリでも symlink でもないもの）は変えずに理由を出して非 0 で止める。未作成・空の受け口だけを探索してリンクし、
見つからなくても空の受け口を用意して続ける（下の「自動設定と配置スクリプト（#1376・#1403）」）。
既存のリンク・非空のディレクトリ・mount とリンク先の中身は変えない。
資材のコピー・ダウンロード・削除・権限変更・`mount`・`umount`・特権操作はしない。
`initialize.bash` やほかの導入スクリプトを `sudo` で起動しない。`sudo` を使うのは、旧方式の bind から
移行するときの利用者の `umount` だけである。

ホストが空でもコンテナは作成でき、通常の開発と別の登録プロジェクトの `prepare` / `verify` は続く。
資材が必要な操作だけは、その時点で CLI の診断が出る（下の「資材が足りないとき」）。
防御範囲は Docker の通常の読み取り専用 bind までで、特権を得たプロセスに対する強制隔離はしない。
remote Docker daemon、ネットワーク、CLI 導入、Resonite 実機との往復（#1196）は対象外。
既存の mount・導入設定・接続先は変えない。

### 自動設定と配置スクリプト（#1376・#1403）

Dev Containers の作成・起動（`initializeCommand`）のたびに、`initialize.bash` が
`.devcontainer/setup-resonite-assets.bash auto` を呼ぶ。写真と managed を別々に、次の順で扱う。
片方が見つからなくても、もう片方の設定は続く。

1. **受け口の分類**: 有効なリンク・非空の実ディレクトリ・mount はそのまま使い、探索しない。
   使えない受け口は変えずに止まる（下の「写真未設定と、リンクが壊れたとき」）。
2. **明示設定**: `$HOME/.local/share/agent-workspace/resonite/assets.conf` の `photos=`・`managed=`。
   設定したパスが使えなければ警告し、別の場所を探さない。`off` はその資材の自動設定を止める（既存のリンクや中身は消さない）。
3. **速い探索**（WSL の interop で `powershell.exe` を使えるとき）: 写真はピクチャフォルダ（OneDrive・別ドライブへ移した場所を含む）、
   OneDrive の `Pictures`、ユーザーの `Pictures` の下の `Resonite` フォルダ。managed は Steam と `libraryfolders.vdf` に登録したライブラリの
   `steamapps/common/Resonite` の下で `FrooxEngine.dll`（通常ファイル）が直下にあるフォルダ。インストール直下でもよい。
   interop を使えないときは、managed の既定の `/mnt/c/Program Files (x86)/Steam/steamapps/common/Resonite` だけを見る。
   `powershell.exe` は PATH にあるものを使い、PATH に無いときだけ Windows 標準の `C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe` を
   `wslpath` で変換して使う。ほかの場所の PowerShell は探さない。その場合は PowerShell のフォルダを PATH に足すか、下の手動の操作を使う
   （設定だけなら `set photos <パス>`、対象のコンテナを停止してその場でリンクするなら `photos <パス>`）。
4. **初回の全ドライブ探索**: 速い探索で見つからず、前回の全探索の記録が無い資材だけ。ローカルの固定ドライブを 1 回だけ走査し、
   直下に `Resonite_*.png`・`.jpg`・`.jpeg`・`.webp` があるフォルダ（写真）と、`FrooxEngine.dll` があるフォルダ（managed）を探す。
   symlink・ジャンクションはたどらず、ドライブ直下の `Windows`・`$Recycle.Bin`・`System Volume Information` には降りない。
   読めないフォルダと、WSL から見えない・一覧できない固定ドライブ（automount されていないドライブなど）、WSL のパスに変換できないドライブは警告して飛ばす。1 台も走査できなかったときは全探索をしたことにせず、記録を残さない（次の起動でもう一度探す）。

候補が 1 つに決まればリンクする。候補が複数ある、見つからない、または探索全体の上限（60 秒）で打ち切る場合は、
その資材の候補を選ばず、警告して空の受け口のまま続ける。全探索で選べなかった結果は `<資材>.full-scan` に残り、その資材は次の起動から全ドライブ探索をしない（明示設定と速い探索は毎回確かめる）。
全ドライブ探索をやり直すときは `rescan` する。
ドライブ・ユーザー・ピクチャ・OneDrive・Steam ライブラリのフォルダそのものと判定した場所は、探索でも明示設定でも手動の指定でもリンクしない。
interop で起点を取得できないときはパスの形で判定するため、指定先が資材専用のサブフォルダであることを利用者が確かめる。

手動の操作は WSL ホストの通常ユーザーのターミナルで、この checkout から行う（コンテナの中・`sudo` では実行しない）。
パスは WSL の絶対パス（`/mnt/c/...` など）を単一引用符で囲む。アポストロフィを含むパスは `"..."` で囲む。

```bash
cd /path/to/agent-workspace   # この checkout（WSL ホスト側）
# 場所を指定する（設定を書くだけ。受け口が空なら次の Rebuild Container でリンクされる）
bash .devcontainer/setup-resonite-assets.bash set photos '/mnt/d/Pictures/Resonite'
bash .devcontainer/setup-resonite-assets.bash set managed '/mnt/d/SteamLibrary/steamapps/common/Resonite'
# 自動設定を止める / 自動に戻す
bash .devcontainer/setup-resonite-assets.bash set photos off
bash .devcontainer/setup-resonite-assets.bash set photos auto
# 全ドライブ探索で選べなかった記録を消して、次の起動でもう一度探す
bash .devcontainer/setup-resonite-assets.bash rescan photos
# その場でリンクする（対象のコンテナを停止してから。終わったら Rebuild Container）
bash .devcontainer/setup-resonite-assets.bash photos  '/mnt/c/Users/<user>/Pictures/Resonite'
bash .devcontainer/setup-resonite-assets.bash managed '/mnt/c/Program Files (x86)/Steam/steamapps/common/Resonite/<FrooxEngine.dll のあるディレクトリ>'
```

- `photos`・`managed`: 受け口が未作成か空の実ディレクトリなら、指定したフォルダの実パスへの symlink にする。
  同じ実ディレクトリへのリンクが既にあれば何も変えずに成功する。別のリンク先・切れたリンク・非空のディレクトリ・
  ファイル・受け口自身の mount（旧方式の bind）は変えずに止まる。受け口自身・その中・その祖先（HOME など）の指定は拒否する。
  `managed` は直下に通常ファイルの `FrooxEngine.dll` があるディレクトリだけを受け付ける。写真・DLL はコピーせず、中身も変えない。
- 設定を変えても、既存のリンクはそのまま使われる。リンク先を変える・使うのをやめるときは、コンテナを停止し、
  `set <資材> <新しいパス>` か `set <資材> off` を実行してから、リンクだけを外し（`rm -- "$HOME/.local/share/agent-workspace/resonite/<資材>"`。末尾に `/` を付けない。
  リンク先は消えない）、Rebuild Container で作り直す。`off` にせずにリンクだけを外すと、次の起動で自動設定がまたリンクする。

初期化の所要時間は、受け口がすべて設定済みのときは、ほとんど増えない。空の受け口が残る間は、起動のたびに Windows から起点を読む（数秒）。
上限の 60 秒は実ホストの測定で見直す（変えたときはこの節と PR に理由を残す）。

### 写真の受け口を Windows フォルダへの symlink にする

通常は上の自動設定か `photos` コマンドで足りる。この節は、リンクを手で作る・確かめるときの手順である。

写真をライブで読む利用者は、WSL ホストの受け口 `$HOME/.local/share/agent-workspace/resonite/photos` を、
Windows の実際の写真フォルダへの symlink にする。設定は初回だけで、WSL の再起動やコンテナの作り直しの後に
`mount --bind` もリンクの張り直しも要らない。Docker の bind は読み取り専用のまま、コンテナ内の参照先
`/mnt/resonite/photos` と `RESOLOOP_SCREENSHOTS_DIR` も変わらない。
前提は、Windows のドライブが WSL の automount などでコンテナの起動前に手動操作なしで見えることと、
Docker daemon が同じ WSL の中で動き、同じパスを参照できることである（`/mnt/c` は一例で、別ドライブでもよい）。
Windows のパスは空白や日本語を含みうるので、変数は常に引用する。

1. Windows 側で実際の写真の保存先を確認する。PowerShell の `[Environment]::GetFolderPath('MyPictures')` で
   ピクチャフォルダの場所（OneDrive に移動していればその場所）を調べ、Resonite の手動撮影時の出力先表示や
   新しいファイルの場所で、Resonite が書き出すフォルダ（通常は `Pictures\Resonite`）を特定する。
   フォルダがまだ無ければ、先に Resonite で写真を 1 枚保存する。公開するのはこの写真フォルダだけで、
   ユーザーフォルダやピクチャフォルダ全体にリンクしない。
2. WSL の通常ユーザーのターミナルで、その保存先が見えることを確かめる。作業対象のコンテナは停止してから受け口を変える。

   ```bash
   windows_photos='/mnt/c/Users/<user>/Pictures/Resonite'   # 確認した実際のパスに置き換える（OneDrive・別ドライブでもよい）
   photos="$HOME/.local/share/agent-workspace/resonite/photos"
   test -d "$windows_photos" && ls -- "$windows_photos" | head
   mkdir -p -- "$(dirname -- "$photos")"   # 新しいホストでは受け口の親だけを作る
   ```

   `test -d` が失敗しても次の行は実行されるので、失敗したらここで止め、パスやドライブのマウントを
   確かめてからやり直す。単一引用符で囲むため、パスに空白や日本語があっても問題ないが、
   アポストロフィ（`'`）を含むと代入が壊れる（「利用者が行う確認」の項目 3 の `known_photo` の代入も同じ）。

3. 旧方式（`sudo mount --bind`）を使っていた場合は、受け口自身が mount point かを確かめる。

   ```bash
   findmnt --mountpoint "$photos"   # 何も出なければ bind は残っていない
   ```

   意図した写真の bind が残っているときだけ `sudo umount -- "$photos"` で外す。WSL の再起動で既に
   消えていれば不要である。`-f`・`-l` の強制・遅延 unmount や、ほかの mount の解除はしない。
4. 受け口の実体を確かめる。

   ```bash
   ls -ld -- "$photos"
   ```

   - 存在しない: 5 へ進む。
   - 目的の保存先への symlink（`[ "$(realpath -- "$photos")" = "$(realpath -- "$windows_photos")" ]` が成功する）: 作り直さず 6 へ進む。
     配置スクリプト（上の「自動設定と配置スクリプト（#1376・#1403）」）はリンク先を実パスで保存するので、`readlink` の文字列ではなく実パスで比べる。
   - 実ディレクトリ: 空なら `rmdir -- "$photos"` で外して 5 へ進む。`rmdir` は空でなければ失敗して
     止まるので、空かどうかは `rmdir` の成否で分かる。中身があれば作業を止め、bind で隠れていた既存の
     データを確かめて退避する。自動で削除しない。
   - それ以外（別のリンク先への symlink、ファイル）: 何であるかを確かめてから利用者が判断する。
5. リンクを作る。`-T` は、受け口が残っていた場合にその配下へリンクを作らず失敗させるためである。

   ```bash
   ln -sT -- "$windows_photos" "$photos" &&
     [ "$(realpath -- "$photos")" = "$(realpath -- "$windows_photos")" ] &&
     test -d "$photos" && echo "リンク先: $windows_photos"
   ```

   途中で失敗するとブロック全体が失敗し、受け口は元のまま残る。失敗したら 6 へ進まず、4 から受け口の実体を確かめてやり直す。

6. 初回の切り替えの後はコンテナを作り直す（Dev Containers: Rebuild Container）。以降の WSL 再起動では
   リンクの張り直しも手動の bind もせず、通常どおり起動する。リンク先を変えたとき・写真の利用をやめたときも
   作り直して反映する。
7. 撮影を試す前に、Windows から書いた既知のファイルをコンテナから読めることを確認する（下の「利用者が行う確認」）。

#### 写真未設定と、リンクが壊れたとき

受け口が空の実ディレクトリ（または未作成）なら「写真未設定」で、コンテナは作成でき、#1194 の資材なしの運用と同じく
写真を読む操作の時点で対象ファイルが無いと分かる。受け口が symlink なのにディレクトリへ解決できない
（Windows のドライブが見えない、保存先が移動・削除された、ファイルへのリンク、権限が無い）場合は、
写真の設定不良として `initialize.bash` が受け口とリンク先を示して止まる。リンクもリンク先も変えず、
空のディレクトリで黙って置き換えない。

- ドライブのマウント・保存先の存在・アクセス権を確かめ、直したらコンテナを作り直す。
- 保存先を直せない、または写真の利用をやめるときは、コンテナを停止してから、自動設定を止め、リンク自身だけを外して空の受け口に戻し、
  コンテナを作り直す。リンク先の写真は消えない。`set photos off` を先に実行しないと、次の起動で自動設定がまたリンクする。

  ```bash
  photos="$HOME/.local/share/agent-workspace/resonite/photos"
  bash .devcontainer/setup-resonite-assets.bash set photos off &&
    test -L "$photos" && rm -- "$photos" &&
    mkdir -- "$photos" && echo '空の受け口に戻した'
  ```

  リンクを外す前に失敗した場合はリンクが残る。`mkdir` に失敗した場合はリンクが外れたままになる。
  いずれもコンテナの作り直しに進まず、受け口と親ディレクトリの権限・所有者を確かめてから、失敗した手順をやり直す。
  managed も同じ手順で扱う（`photos` を `managed` に読み替える）。

この事前の診断は、`initializeCommand` を実行する Dev Containers の作成・起動の経路だけで働く。
`docker start` など初期化を通らない操作では診断されない。壊れたリンクのままなら、Docker 自身が
bind source が無いというエラーで失敗しうる。

### 読み取り元と書き出し先

両 mount は読み取り専用で、コンテナからの新規作成・変更は `Read-only file system` で拒否される。
ホスト側の中身の管理は利用者が行う。撮影は Windows の Resonite が行い、`resoloop capture --output` の
保存先はワークスペースなどの書き込み可能な別パスにする。閲覧だけなら対象ファイルのコピーでもよい。
DLL や写真をリポジトリ・runner の素材・Git / PR・公開ログに入れない。受け口は `~/.local/share` 配下で
ワークスペースの外にあり、資材をワークスペースへコピーしない。

### managed DLL の配置と更新

managed の受け口は、実際にプレイするユーザー自身の Resonite インストールの、`FrooxEngine.dll` が直下にあるフォルダへの symlink にする
（自動設定か `managed` コマンド）。DLL はコピーしないので、同じフォルダの中の更新はコンテナからそのまま見える。
Steam の更新でフォルダ自体が置き換わり、起動中のコンテナが古いフォルダを見ている場合は、Rebuild Container を 1 回行う。
インストール先を移したときは、上の手順で設定を変えてリンクを作り直す。Steam の更新中に読むと版の混ざった一式を読むことがあるので、
更新が終わってから使う。`resoloop flux check` / `resoloop flux build` は `--library-path /mnt/resonite/managed` で参照する。

以前の方式（#1376 の `managed` コマンド）で DLL をコピーした受け口は、非空の実ディレクトリとしてそのまま使われ、自動では移行しない
（初期化が警告を出す）。リンクへ移るときは、コンテナを停止し、旧一式を受け口の外へ退避してから
（例: `mv -- "$HOME/.local/share/agent-workspace/resonite/managed" "$HOME/resonite-managed-old"`）Rebuild Container で作り直す。
退避した旧一式は確認の後に利用者が片付ける。

### 環境変数の届く範囲

- ツール導入そのものは引き続き `HOME` / `PATH` で起動する（「ResoLoop の開発ツール（#1184）」の手順は変わらない）。
- `containerEnv` に設定した Resonite 用の 3 変数は、対話シェル・各エージェント・同じコンテナのローカル agent runner の親環境に常に設定される。
- 全 agent の `env` 許可リストには、Resonite 用の 3 変数と「ダウンロードキャッシュの保持（#1510）」の
  `PLAYWRIGHT_BROWSERS_PATH` が入っている。runner は親環境にある値だけを子プロセスへ渡す。
  値がない実行環境に値を作らない。保証範囲はローカル runner の子プロセスまでで、mount や値を外部ホストへ転送しない。
- `RESOLOOP_TEXTURE_TRANSFER=data` は、Windows 側からコンテナのファイルパスを開けない構成に合わせた
  転送モードの指定で、接続経路は変えない（「WSL2 から Windows の ResoniteLink に接続する」を参照）。

### 資材が足りないとき

受け口が空でも通常起動は続き、不足はそれを使う操作の時点で分かる。`resoloop flux check` / `resoloop flux build` は
DLL が無いとライブラリ不足の診断を出し、写真の読み取りは対象ファイルが無いことを報告する。
コンテナの作成や `prepare` / `verify` の成否を資材の有無では判定しない。

### 利用者が行う確認

このリポジトリの自動検証は構成と runner の環境伝播までで、Docker / Dev Containers CLI とホスト資材を必要とする
実測は利用者が同じ WSL2 ホストで行う。コマンド・終了コード・出力を記録する。

1. **空のホスト**: 両受け口を空のままコンテナを作成し、別の登録プロジェクトの prepare / verify を実行する。

   ```bash
   uv run --project tools/devenv --locked python -m tools.workspace prepare <name>
   ```

   続いて `projects.toml` と `.agents/projects/<name>.md` の手順でそのプロジェクトの `verify` を実行し、
   空の mount でも通ることを記録する。
2. **mount と環境変数**: 資材を参照できるコンテナ内で、両ディレクトリが mount で `ro` であることを確認する。

   ```bash
   findmnt -T /mnt/resonite/photos    # TARGET が /mnt/resonite/photos、OPTIONS に ro
   findmnt -T /mnt/resonite/managed   # TARGET が /mnt/resonite/managed、OPTIONS に ro
   printenv RESOLOOP_SCREENSHOTS_DIR RESONITE_MANAGED_DATA_PATH RESOLOOP_TEXTURE_TRANSFER
   ```

3. **読み書きの実測**: Windows から書いた既知のサンプルを読めることを確認し、両 mount への書き込みが拒否されることを確認する。

   ```bash
   ls -l /mnt/resonite/photos
   # 画像は内容を表示せず、読み取りが成功することだけ確かめる
   known_photo='/mnt/resonite/photos/<Windows から書いた既知のファイル>'   # <...> を実際のファイル名に置き換える（単一引用符は残す。空白を含んでもよい）
   head -c 64 -- "$known_photo" > /dev/null
   touch /mnt/resonite/photos/.ro-probe    # Read-only file system で失敗すること
   touch /mnt/resonite/managed/.ro-probe   # Read-only file system で失敗すること
   ```

   書き込みが成功したら読み取り専用になっていないので、そこで止めて構成を直す。
4. **Flux の check / build**: 専用の一時ディレクトリで、登録済み ResoLoop の `examples/flux/ResoLoopHello.pg` と
   同等の入力を使う。`RESONITE_MANAGED_DATA_PATH` に頼らず mount を明示するため、検証のコマンドだけ環境変数を外す。

   ```bash
   tmp="$(mktemp -d)" &&
   printf '%s\n' \
     'module ResoLoopHello' \
     'where {' \
     '    "Hello from resoloop!"->display' \
     '}' > "$tmp/ResoLoopHello.pg" &&
   (
     cd "$tmp" &&
     env -u RESONITE_MANAGED_DATA_PATH resoloop flux check ResoLoopHello.pg --project "$tmp" --library-path /mnt/resonite/managed &&
     env -u RESONITE_MANAGED_DATA_PATH resoloop flux build ResoLoopHello.pg --project "$tmp" --library-path /mnt/resonite/managed --out "$tmp/out.brson" &&
     test -s "$tmp/out.brson"
   )
   ```

   コマンドが失敗すると、それ以降のコマンドは実行されず、ブロックは失敗したコマンドの終了コードを返す。
   両コマンドの終了コードと出力を記録する。成功は、両方が 0 で、build の後に `.brson` が空でなく、
   DLL が mount 内から使われていることを条件にする（`findmnt` でその場が mount であると確認済みであること）。
   指定した mount を使わず DLL の自動検出だけで通過した場合は成功に数えない。
5. **対照（可能なら）**: 空の受け口で同じ入力を実行し、DLL 不足の診断が出ることを記録する。
6. **写真のリンクの 3 場面（#1347）**: 受け口を symlink にした構成で、次の 3 場面を分けて記録する。
   各場面で、Windows 側で新しく保存した写真か検証用ファイルをこの一覧の 3 の手順で読み（コピーの残骸ではなく
   ライブの参照であることを確かめる）、コンテナの通常ユーザーの `touch` が `Read-only file system` で
   拒否されることを確かめる。単なる権限不足を読み取り専用の合格に数えない。どの場面でも手動の `mount --bind` をしない。

   | 場面 | 確認すること |
   |---|---|
   | 初回の自動設定の後 | 受け口を空にした状態から Rebuild Container を 1 回行い、パスを入力せずにリンクされ、既知の写真を読める |
   | WSL 再起動の後 | `wsl --shutdown` などで WSL を実際に止めて起動し、通常の Dev Containers の起動で既存のコンテナを再開して読める。再起動の前にホストの `docker ps -a` でコンテナ ID を記録し、再開後に同じ ID であることを確認する（再起動直後の停止中コンテナは `docker ps` では見えない）。作り直した結果と混同しない |
   | 明示的な作り直しの後 | 同じリンクを残したまま Rebuild Container で新しいコンテナを作り、読める |

   再開に失敗したときは、作り直しの成功で代用せず、原因と未確認の点を記録する。
   対象 commit、WSL・Docker の構成、操作、結果を残す。

## XRift CLI と認証ディレクトリのマウント（#1203）

対象は WSL の同じホストで Docker を動かす構成（この Dev Container の既定）である。
ホストの `~` が Docker daemon から見え、コンテナの `vscode` がホストの利用者と同じ uid で
動くことを前提にする。リモートの Docker daemon など、ホストの `~` が daemon のホストに無い
構成は対象外である。

### CLI の導入と版の更新

`install_beforehand.bash --after-create` が `.devcontainer/install-xrift.bash` を実行し、
npm の公開レジストリで `@xrift/cli` の `latest` を調べ、その版を入れる。失敗しても `WARN` を出してコンテナ作成は続ける。
導入をやり直す入口は、ワークスペースの root で次を実行する。

```bash
bash .devcontainer/install-xrift.bash
```

インストーラは毎回レジストリに問い合わせ、`xrift --version` がその時点で選んだ版と完全一致することを確かめる。
`xrift --version` は HOME 配下の更新確認キャッシュ（`~/.xrift/version-cache.json`）を読み、
新しい版があると版の前に更新通知を出力する。完全一致を守るため、版照合だけは空の一時 HOME で
実行し、その一時 HOME は照合の成否にかかわらず削除する。利用者の `~/.xrift`（キャッシュ・
認証情報）は読み書きしない。
更新の反映は Dev Containers: Rebuild Container で行う（`--after-create` の導入は
コンテナ作成時だけ走る）。

### 認証情報の保存先

- **ホスト:** `~/.xrift`（実ディレクトリ）。無いときは `initialize.bash` が 0700 で作る。
  既存の実ディレクトリは内容・モードとも変えない。
- **コンテナ:** `/home/vscode/.xrift`。`devcontainer.json` の mounts が
  `${localEnv:HOME}/.agent-workspace-xrift-mount` をここへ bind する。
- **管理リンク:** `~/.agent-workspace-xrift-mount` は `initialize.bash` が準備する symlink で、
  参照先は `${HOME}/.xrift`（正常）と `${HOME}/.agent-workspace-xrift-fallback`（異常）の
  2 つの絶対パスだけを使う。既知の参照先の切り替えは一時リンクの rename で行い、
  中途半端な参照先を残さない。最終的な参照先が選んだ実ディレクトリであることも確かめる。

`initialize.bash` はコンテナの作成・リビルドのたびにホストで実行される（initializeCommand）。
マウントの準備だけをやり直す入口は、ワークスペースの root で `bash .devcontainer/initialize.bash`
を実行する。bind の反映にはコンテナの再作成が必要である。

### 異常時の fallback と復旧

`~/.xrift` が通常ファイル・symlink（切れたリンク・実ディレクトリ向けリンクを含む）の場合、
それをたどらず・上書きせず、管理リンクを `~/.agent-workspace-xrift-fallback` へ振り替えて
続行する。fallback は空の 0500 の実ディレクトリで、所有者に書込権が無いため、コンテナ内の
`xrift` のログインは認証情報をそこへ保存できない。元のファイル・リンクとその参照先は
ホストに残る。既存の fallback は、空・0500 の実ディレクトリであるときだけ使う。

補助パスの衝突は上書きせず、理由と復旧の案内を stderr に出して非 0 で止める
（コンテナ作成は続かない）。管理リンクが未知の参照先を向いている・リンク以外の実体である、
fallback がリンクやファイル・空でない・モードが 0500 でない、といった場合である。
固定 mount が未知の参照先を開かないようにするためである。

復旧は利用者が行う。

1. ホストの `~/.xrift` の通常ファイル・symlink を取り除き、実ディレクトリにする
   （無くせば `initialize.bash` が 0700 で作る）。管理リンク・fallback が未知の実体と
   衝突している場合も、利用者が解消する。
2. Dev Containers: Rebuild Container を実行する（マウントの準備だけなら
   `bash .devcontainer/initialize.bash`）。管理リンクが `~/.xrift` へ戻り、コンテナの
   `/home/vscode/.xrift` はホストの認証情報を再び共有する。fallback は空の 0500 のまま
   残り、削除もモード変更もしない。

### 公式スキル（#1204）

`install-xrift.bash` は CLI の導入に成功した後、`.devcontainer/install-xrift-skills.bash` で
XRift 公式スキル（`xrift-world`・`xrift-sdk`・`xrift-public-api`）を
`https://github.com/WebXR-JP/xrift-skills` の既定ブランチのその時点の最新版へ更新する。
コンテナの新規作成と通常の Rebuild Container（no-cache の指定は不要）のたびに走り、
取得には npm の公開レジストリで選んだ `skills@<最新の版>` を使う。実行時のログには CLI の版、`xrift-skills-lock.json` にはスキル本体のコミットが残る。

- **置き場所:** 本体は `.agents/skills/<name>/`、Claude Code 用のリンクは
  `.claude/skills/<name>`（`../../.agents/skills/<name>` への相対リンク）。取得した版の記録は
  ワークスペースの root の `xrift-skills-lock.json`。どれも Git で無視する。ユーザー全体（`-g`）には入れない。
- **扱い:** 上流の原文のまま使い、編集・翻訳しない。次の更新で上書きされる。
- **更新の流れ:** 使い捨ての作業ディレクトリで取得し、3 スキルがそろったことを確かめてから、
  ワークスペースの取得物を置き換える。前回の取得物や記録は更新を妨げず、次の取得の版も固定しない。
  利用者が別に `skills add` した `skills-lock.json` には触れない。
- **失敗時:** 上流への接続・取得の失敗、3 スキルがそろわない、反映先が Git で無視されていない・
  追跡されている、のどれかでは、成功の行を出さず理由と再実行の方法を表示する。既存の取得物は
  残るが、最新化されてはいない。コンテナ作成は続く。CLI の導入が失敗したときは、入口がそこで
  終わるので公式スキルの更新も走らない。
- **手動で更新する:** ワークスペースの root で次を実行する。

  ```bash
  bash .devcontainer/install-xrift-skills.bash
  ```

  成功すると `[install-xrift-skills] Updated ... at <commit>` を出す。取得した版は
  `xrift-skills-lock.json` の各スキルの `commit` でも確かめられる。

### 読み込みの確認（2026-11-24）

取得した版 `8ff899a1746e8e027cdd5ef908342bcaa55f241e` で、ワークスペースの linked worktree
（`.claude/worktrees/` の下。取得物を置いた、ワークスペースの checkout の代用）と、その中に作った
一時の Git リポジトリ（取得物を置かない、world・item の clone の代用）およびその linked worktree
から、各ランタイムを非対話で起動して確かめた。

| 起動した場所 | Claude Code 2.1.331 | Pi 1.6.0 | Codex 0.172.0 |
|---|---|---|---|
| ワークスペースの checkout | 読める | 読める | 読める |
| world・item の clone（`projects/<name>`） | 未対応 | 未対応 | 未対応 |
| その clone の linked worktree | 未対応 | 未対応 | 未対応 |

- 確かめ方: Claude Code は `claude -p --output-format stream-json --verbose` の init の `skills`、
  Pi と Codex は利用できるスキルの名前をモデルに答えさせた（Pi は `read` ツールが有効な状態で一覧に出る）。
- 未対応の経路では、ワークスペースの checkout から起動する。子のリポジトリへのリンクの配置では補わない（子のリポジトリへの配布は対象外）。
- コンテナの新規作成・通常の Rebuild Container の実機での実行は未確認である。

### 実機での確認

この変更は実機の Docker・WSL での bind mount 確認は未実施である。導入後、利用者が
実機で次を確かめる。

- `~/.xrift` が無い状態でコンテナを作成し、ホストに `~/.xrift`（0700）と管理リンクが
  できること。
- コンテナ内で `xrift` にログインし、ダミーの `config.json` がホストの `~/.xrift` に
  保存され、Rebuild Container 後も残ること。
- `~/.xrift` を通常ファイル・切れたリンクに置き換えてリビルドし、fallback へ振り替わって
  コンテナ内の `/home/vscode/.xrift` への書込が失敗すること。元のファイル・リンクが
  残ること。
- `~/.xrift` を実ディレクトリへ戻してリビルドし、認証情報の共有が復帰すること。

2 つ目（ログインの保存と Rebuild Container 後の保持）は、ダミーではなく実際のログインで
2026-11-25 に確かめた（「ホストでの確認（#1208）」の段 2・5）。ほかの 3 つは未確認である。

### ポート（#1205）

XRift のプレビュー（Vite）と `xrift login` のコールバックで使うポートの扱いである。

**前提と設定:** この Dev Container は host network + WSL mirrored で動く
（[WSL2 から Windows の ResoniteLink に接続する（#1193・#1318）](#wsl2-から-windows-の-resonitelink-に接続する11931318)）。
XRift のポートも `forwardPorts`・`portsAttributes` に足さず（`forwardPorts` は `[]` のまま）、
Windows のブラウザから `http://localhost:<番号>/` で開く。足すと VS Code が Windows 側で
同じ番号を待ち受け、コンテナがその番号に bind できなくなる（同じ節の
「[プレビューと待受範囲](#プレビューと待受範囲)」）。旧 bridge のコンテナでは、その節のとおり
必要な番号だけ VS Code の **Ports** から転送する。

**使うポート:**

| ポート | 用途 | 番号を決めるもの |
|---|---|---|
| 5173 | 1 つ目のプレビュー（ワールド・アイテムの `npm run dev`） | Vite の既定 |
| 5174〜5179 | 同時に起動した 2 つ目以降のプレビュー | Vite が空き番号を順に選ぶ |
| 3000 | `xrift login` のコールバック（`http://localhost:3000/callback`） | `@xrift/cli` 0.26.0 が固定していて変えられない |

5173〜5179 は xrift-poc と同じ範囲にそろえた運用上の範囲である。

**2 つ目以降のプレビューの起動:** 別のワールド・アイテムの worktree で `npm run dev` を起動すると、
使用中の番号は `Port 5173 is in use, trying another one...` と表示して次の空き番号へ移る。
開く URL は Vite が表示する `Local:` の行で確かめる。番号を決めて起動したいときは
`npm run dev -- --port 5174 --strictPort` とする（使用中なら `Port 5174 is already in use` で
起動せずに終了する）。8 つ目以降は 5180 以降になる。host network では転送の範囲の制限が無いので
表示された番号で開けるが、運用上の範囲を越えたら使っていないプレビューを止める。

**待受範囲:** `npm run dev` は Vite の既定の `localhost`（このコンテナでは `127.0.0.1`）で
待ち受ける。world の `npm run dev:vr` は `--host` で全アドレス・HTTPS で待ち受ける
（ヘッドセットから LAN 越しに開くため）ので、LAN に公開しない作業では `npm run dev` を使う。
`xrift login` のコールバックは CLI がホストを指定せずに待ち受けるので全アドレス（`*:3000`）になり、
変えられない。全アドレスの待受には、ネットワークの節の
「[プレビューと待受範囲](#プレビューと待受範囲)」の注意（`0.0.0.0` への bind は規則によっては
LAN から到達できる）が当てはまる。コールバックの待受は認証が終わるまで（最大 5 分）続くので、
ログインを始めたら終えるまで放置しない。

**衝突したとき:**

- プレビュー: エラーにならず次の番号へ移る。表示された URL を開く。意図しないサーバーが応答するときは、
  コンテナ・WSL で `ss -ltnp`、Windows で `Get-NetTCPConnection -LocalPort <番号> -State Listen`、
  VS Code の **Ports** で待受の持ち主を確かめる。
- コールバック: 3000 が使用中だと `xrift login` は
  `Error: listen EADDRINUSE: address already in use :::3000` で直ちに終了する（終了コード 1。
  別の番号へ移らない）。上と同じ手段で 3000 の持ち主を確かめ、持ち主が止めてから `xrift login` を
  やり直す。使用中のプロセスを勝手に終了しない。

**xrift-poc と同時に起動しない運用:** このワークスペースと xrift-poc の Dev Container は
同じホストで同時に起動しない（2026-11-21 の利用者の決定。
[#1188](https://github.com/usaturn/agent-workspace/issues/1188) の「決定済みの事項」）。
2026-11-25 に、利用者は xrift-poc の利用をやめると決めた（[#1208](https://github.com/usaturn/agent-workspace/issues/1208)）。
xrift-poc の Dev Container を起動しなければ、この段落の衝突は起こらない。このため、同時に起動したときの
ホストでの確認（「ホストでの確認（#1208）」の段 4）は行わないことにした。以下は、誤って xrift-poc を
起動したときのための推定であり、Windows 側の転送との競合は実測していない。認証情報の共有は実測した:
このワークスペースで保存した `~/.xrift` を、止めた後に起動した xrift-poc の CLI 0.25.0 がそのまま読めた
（同じ節の段 3）。場合分けは起動順ではなく、
Windows 側の各番号を実際にどの待受・転送が確保しているかで行う（起動順だけでは、どちらがどの番号を
確保したかは決まらない）。同じ番号の待受を見つけただけでは、ブラウザがどちらに届くか、もう一方の
bind や転送がどうなるかまでは分からないので、結果は断定せず次の項目で確かめる。

- 確かめる項目: 番号だけでなく待受アドレスも見る。Windows で
  `Get-NetTCPConnection -LocalPort <番号> -State Listen`（待受アドレスと持ち主のプロセス）、
  各ウィンドウの VS Code の **Ports**（転送のローカルアドレス。希望した番号と違う番号に
  振り替わっていないか）、このワークスペースのコンテナ・WSL で `ss -ltnp`（直接の待受アドレス）。
- このワークスペースの Vite の起動結果: `Local:` の番号が 5173 のままか、
  `Port … is in use, trying another one...` を出して別の番号へ移ったかを見る。プレビューは
  Vite が表示した URL で開き、表示が意図したものと違えば上の項目で持ち主を確かめる。
- xrift-poc の転送の結果: **Ports** のローカルアドレスが希望した番号のままか、別の番号へ
  振り替わったか、転送できていないかを分けて見る。xrift-poc のプレビューは Vite の表示ではなく
  **Ports** のローカルアドレスで開く（同じ番号をこのワークスペースの Vite が使っていると、
  その番号ではこのワークスペースのプレビューが表示されうる）。
- 3000（ログインのコールバック）: コールバックの URL は `http://localhost:3000/callback` に
  固定されている。このワークスペースの `xrift login` は 3000 で待ち受けられなければ `EADDRINUSE` で
  終了する（コンテナ内の待受との競合で実測）。xrift-poc 側の `requireLocalPort` は希望した番号を
  使えないときに警告を出す設定で、別の番号への転送を禁止するものではない。3000 が使えなければ
  別の番号へ転送されうるが、その場合もブラウザの `localhost:3000` が login を実行した CLI に
  届かなければログインは完了しない。
- 戻し方: どちらかのウィンドウを閉じて Dev Container を止め、残した側でプレビューと login を
  やり直す。開く URL は、このワークスペースでは Vite の表示、xrift-poc では **Ports** で確かめる。
  認証情報はどちらもホストの `~/.xrift` を共有する（「認証情報の保存先」）ので、login は
  どちらか一方で 1 回行えばよい（このワークスペースの管理リンクが fallback に振り替わっている
  ときを除く。「異常時の fallback と復旧」）。
- 19432〜19441 はこのワークスペースでは使わないので、xrift-poc のその範囲の転送とは衝突しない
  （Plannotator は起動時に空きポートを選ぶ。ネットワークの節の表）。

### 運用（#1208）

**リポジトリの扱い:** XRift のワールド・アイテムは、ほかのプロジェクトと同じく独立したリポジトリとして
`projects.toml` に登録し、`.agents/projects/<name>.md` に規則を書く（例: `hand-deck-world01`・
`hand-deck-kit01`）。新しく作るときは `repo-create` の `xrift-world`・`xrift-item` の profile と
`repo-register` を使う。worktree はワークスペースの `.claude/worktrees/` の下に作る。

**world・item 以外の XRift 関連リポジトリ:** プラグイン・外部ツールなども、種類を問わない通常の経路
（`repo-create` の汎用の profile、`repo-register`、`.agents/projects/<name>.md`）で扱う。XRift 専用の
雛形は無い。作品のアップロードを支援するツールは `@xrift/sdk`（公式スキル `xrift-sdk`）、XRift の
データを読むだけのツールは Public API（公式スキル `xrift-public-api`、API キーで読む）と、使う仕組みが
違うので、どちらを使うかを規則ファイルに書く。

**エージェントの起動場所:** エージェントはワークスペースの checkout（main worktree か
`.claude/worktrees/` の下の worktree）から起動する。world・item の clone やその worktree から直接
起動すると、AW の規則と XRift 公式スキルを読めない（「読み込みの確認（2026-11-24）」）。

**check・upload・公開の区別:**

| 段階 | コマンド | 何が起こるか | 誰が行うか |
|---|---|---|---|
| ローカルの check | 各リポジトリの `./scripts/verify.sh`（中で `npm run build` と `xrift check --json`） | 手元のビルド成果物を XRift の規則で検査するだけ。XRift には何も送らない。認証は不要 | エージェントが通常の検証で行う |
| XRift への upload | `xrift upload world`・`xrift upload item` | ビルドした成果物を利用者のアカウントへ送る。認証が要る。送った時点では公開されない | 利用者が対象（リポジトリ・ワールドかアイテムか）を指定したときだけ。エージェントは指定なしに実行しない。`--skip-check` は使わない |
| 審査と公開 | （操作なし。XRift 側で自動で進む） | upload の後に XRift がコードを審査し、通れば公開される（通常数分）。落ちたときは、最後に審査を通った版が公開されたまま残る | XRift が行う。upload を指示した時点で公開まで進むと考える |

審査と公開の流れは [CLI コマンド](https://docs.xrift.net/cli/commands) と
[アイテムを作る](https://docs.xrift.net/item/create-first-item) の記載による（2026-11-25 に確認）。
公開範囲（誰に見えるか）の設定は公式の資料に記載が無く、確かめていない。

**認証:** `xrift login` は利用者が行う（ホストのブラウザで認証し、コールバックは `localhost:3000`）。
認証情報はホストの `~/.xrift` に保存され、Dev Container を作り直しても残る（「認証情報の保存先」）。

- **ブラウザが開かないとき:** CLI 0.26.0 はブラウザを開く処理（`xdg-open`）が起動できたときは URL を
  表示しない。このコンテナには `xdg-open` が無く、`BROWSER` は VS Code の統合ターミナル（Herdr を
  経由しないもの）にだけ設定されるので、Herdr の pane や Claude Code の `!` から実行すると、ブラウザも
  開かず URL も出ないまま、3000 で最大 5 分待ち続ける（2026-11-25 に確認）。その場合は Ctrl-C で止めて、
  URL を一時ファイルに書き出させてから自分で開く。

  ```bash
  t=$(mktemp -d); printf '#!/bin/sh\nprintf "%%s\\n" "$1" > "%s/url"\n' "$t" > "$t/b"; chmod 700 "$t/b"; BROWSER="$t/b" xrift login & sleep 3; cat "$t/url"; wait; rm -rf -- "${t:?}"
  ```

- **状態の確かめ方:** CLI 0.26.0 の `xrift whoami` は、未ログイン（`Not logged in`）やトークンが無効
  （`Token is invalid`）でも終了コード 0 で終わる（2026-11-25 に空の HOME で確認）。終了コードでは判定せず、
  次のように判定の行だけを取り出す。アカウント名などの行は出さず、記録・ログ・PR に写さない。

  ```bash
  xrift whoami 2>&1 | grep -o -E 'Not logged in|Token is invalid|Failed to fetch user info|Logged in' | head -1
  ```

  `Logged in` ならログイン済み。

### ホストでの確認（#1208）

コンテナの中の確認（HTTP 200、ヘッドレスの描画）は、ホストのブラウザでの表示の成功に数えない。
次の順に行う。セッションを止める操作（コンテナの停止・作り直し）は最後にまとめてある。

1. **プレビュー 2 つ（エージェント → 利用者）:** world・item の確認用リポジトリの、`node_modules` の無い
   新しい worktree で `npm ci` の後、規則ファイル（`.agents/projects/hand-deck-*.md`）の「開発サーバー」の
   手順で `npm run dev` を 2 つとも起動したままにする。各ログの `Local:` の番号を記録し、利用者が Windows の
   ブラウザで `http://localhost:<番号>/` を 2 つ同時に開いて、表示と基本操作（視点の移動、アイテムの表示）を
   確かめる。確かめた後、プロセスグループごと止める。
2. **ログイン（利用者）:** このコンテナの端末で `xrift login` を実行し、ホストのブラウザで認証する
   （ブラウザが開かないときは「運用（#1208）」の「認証」）。続けて `xrift whoami` の判定の行が
   `Logged in` であることを確かめる（同じ箇所の「状態の確かめ方」）。
3. **xrift-poc の CLI 0.25.0（利用者）:** このワークスペースのウィンドウを閉じて Dev Container を止め、
   xrift-poc の Dev Container を起動して、その端末で `xrift whoami` の判定の行を見る（`Logged in` か）。xrift-poc の側では npm の
   コマンド・プレビュー・`xrift login` を実行しない（`worlds/`・`items/` に書き込まない）。
4. **誤って同時に起動したとき（不要。2026-11-25 に xrift-poc の利用をやめたため行わない。手順は、
   xrift-poc を再び使うことになったときのために残す）:** xrift-poc を起動したまま、このワークスペースの
   Dev Container を起動する。Windows の PowerShell で次を実行し、待受アドレスと持ち主を記録する。

   ```powershell
   Get-NetTCPConnection -State Listen |
     Where-Object { ($_.LocalPort -ge 5173 -and $_.LocalPort -le 5179) -or $_.LocalPort -eq 3000 -or ($_.LocalPort -ge 19432 -and $_.LocalPort -le 19441) } |
     Sort-Object LocalPort |
     Select-Object LocalAddress, LocalPort, OwningProcess, @{n='Process';e={(Get-Process -Id $_.OwningProcess).ProcessName}}
   ```

   両方のウィンドウの **Ports** の一覧（ローカルアドレスが希望した番号のままか）も記録する。
   このワークスペースの端末で次を順に実行し、結果を見たら Ctrl-C で止める（`xrift login` の認証は終えない）。
   `<world の worktree>` は、段 1 と同じく world の確認用リポジトリから作った `node_modules` の無い新しい
   worktree（`npm ci` 済み）の絶対パスに置き換える。段 1 の worktree は確認の後に片付けたので残っていない。

   ```bash
   ss -ltnp | grep -E ':(517[3-9]|3000|1943[2-9]|1944[01])\b'
   cd '<world の worktree>' && npm run dev
   xrift login
   ```

   `npm run dev` は `Local:` の番号、`xrift login` は 3000 で待ち受けたか `EADDRINUSE` で終了したかを見る。
5. **作り直した後の認証（利用者）:** xrift-poc の Dev Container を止め、このワークスペースで
   Dev Containers: Rebuild Container を実行する。作り直した後、`xrift whoami` の判定の行が `Logged in` であることを確かめる。

`xrift whoami` の出力は、どの段でも判定の行だけを見て、アカウント名などは記録に写さない。終了コードは判定に使わない（未ログインでも 0）。

**結果:**

| 段 | 日付 | 実ディレクトリ・起動コマンド | ホスト側の URL・観測 | 結果 |
|---|---|---|---|---|
| 1 | 2026-11-25 | world: `.claude/worktrees/hand-deck-world01-acceptance-1208`（`fd9dcf0`、新しい worktree で `npm ci`）で `npm run dev`。item: `.claude/worktrees/hand-deck-kit01-acceptance-1208`（`675e6d2`）で `npm run dev`。2 つとも起動したまま（どちらの worktree も確認の後に片付けた） | world は `http://localhost:5173/`、item は 5173 が使用中のため `Port 5173 is in use, trying another one...` を出して `http://localhost:5174/`。Windows のブラウザで 2 つを同時に開いた | 成功（利用者の目視で、両方とも表示・操作できた） |
| 2 | 2026-11-25 | このコンテナの Herdr の pane で `xrift login`。Claude Code の `!` と Herdr の pane では URL が出ずに待ち続けた（「認証」のブラウザが開かないとき）ので、URL を書き出す方法で実行した | URL を Windows のブラウザで開いて認証した。コールバックは 3000 で届いた | 成功（`whoami` の判定の行が `Logged in`。`~/.xrift` は 0700 のまま、`config.json` ができた） |
| 3 | 2026-11-25 | このワークスペースを止め、xrift-poc の Dev Container（CLI 0.25.0）の端末で `xrift whoami` の判定の行だけを見た。npm・プレビュー・`xrift login` は実行していない | 段 2 でこのワークスペースが保存したホストの `~/.xrift` を、xrift-poc の CLI が読んだ | 成功（判定の行が `Logged in`） |
| 4 | — | — | — | 不要（2026-11-25 に利用者が xrift-poc の利用をやめると決めたため、行わない） |
| 5 | 2026-11-25 | xrift-poc を止め、このワークスペースを Dev Containers: Rebuild Container で作り直した（コンテナの起動 15:20 JST、作成時の公式スキルの取得 15:21 JST）。作り直した後、エージェントが `xrift whoami` の判定の行を見た | `~/.xrift/config.json` は段 2 の時刻（14:15 JST）のまま残り、`~/.xrift` は 0700 のまま | 成功（判定の行が `Logged in`） |

**未実施の項目（通常利用へ切り替える前に確かめる）:** 無い。段 4 は不要とした（上の表）。xrift-poc を
再び使うときは、同時に起動する前に段 4 を行う。ワークスペース側でポートが使用中のときの挙動は、段 1
（Vite が次の番号へ移る）と「ポート（#1205）」（`xrift login` が `EADDRINUSE` で終了する）で確かめてある。

### xrift-poc からの移植の記録（#1208）

移植元は [usaturn/xrift-poc](https://github.com/usaturn/xrift-poc) の
`6e034572f5cba067f7d5270557af9348a558a31e`（2026-11-09）で、読むだけにした。xrift-poc での過去の
成功は、AW での成功として扱わない。「AW での確認」の列は AW で実際に確かめたことだけを書く。

| 機能 | 移植元のファイル | AW での扱い | 理由 | AW の変更 | AW での確認 |
|---|---|---|---|---|---|
| CLI の導入と版の固定 | `.devcontainer/install_beforehand.bash` の `install_xrift_cli`（0.25.0） | 調整して採用: 別のスクリプト `install-xrift.bash` に分け、0.26.0 に固定。版の照合は空の一時 HOME で行う | 導入の失敗で AW の作成全体を止めない（移植元は `fail` で止める）。`xrift --version` が `~/.xrift` の更新通知を出して照合を崩すため | [#1346](https://github.com/usaturn/agent-workspace/pull/1346)（#1203） | 「CLI の導入と版の更新」。作り直した後も 0.26.0（段 5） |
| 認証ディレクトリの保持 | `.devcontainer/initialize.bash`・`devcontainer.json` の `~/.xrift` の bind | 調整して採用: 管理リンクと fallback を介して bind する | 移植元は `~/.xrift` が symlink・通常ファイルのときにコンテナを起動させない。AW では警告して続ける | #1346（#1203） | 段 2・5（作り直しても `Logged in` のまま）、段 3（xrift-poc の 0.25.0 と共有できた） |
| ポート | `devcontainer.json` の `forwardPorts`（5173〜5179・3000・19432〜19441）と 3000 の `requireLocalPort` | 不採用: 転送の設定に足さない。README に運用を書いた | AW は host network + WSL mirrored で、転送を足すと VS Code が同じ番号を Windows 側で待ち受けて bind を妨げる | [#1349](https://github.com/usaturn/agent-workspace/pull/1349)（#1205） | 「ポート（#1205）」はコンテナ内の実測。ホストでは段 1（2 つのプレビュー）が成功。xrift-poc と同時に起動したとき（段 4）は、xrift-poc の利用をやめたので不要 |
| 公式スキルの取得 | `scripts/install_xrift_skills.bash` | 調整して採用: `install-xrift-skills.bash` で作成・リビルドのたびに最新版へ更新し、版を固定しない。取得物は Git で無視する | 利用者の決定（#1204）。AW のスキル配置の検査と両立させるため | [#1350](https://github.com/usaturn/agent-workspace/pull/1350)（#1204） | 「読み込みの確認（2026-11-24）」（版 `8ff899a1`） |
| 制作物の置き場所 | `worlds/`・`items/`（環境のリポジトリの中） | 不採用: 作品ごとに独立したリポジトリを登録する | AW の登録の仕組み（`projects.toml`）で扱い、親の Git に混ぜない | [#1361](https://github.com/usaturn/agent-workspace/pull/1361)（#1206） | 確認用の `hand-deck-world01`・`hand-deck-kit01` の verify |
| `xrift check` のビルド省略の回避（xrift-poc #57） | README・verify の手順（種類を書かない `xrift check --build`） | 調整して採用: verify で `npm run build` を分けて実行し、`xrift check --json` の結果を `check-report.mjs` で判定する（警告も失敗） | 0.26.0 でも種類を書くとビルドを省略し、警告だけなら終了コード 0 を返す | #1361・[#1365](https://github.com/usaturn/agent-workspace/pull/1365)（#1207） | 確認用リポジトリの verify |
| 操作先の判定 | `.agents/scripts/route_target.py` | 不採用 | AW の `tools.workspace`（route check）と並立させない | — | — |
| 制作物からの起動のためのリンク | `.agents/scripts/project_link.py`（`xrift-link`）、環境変数 `XRIFT_POC_ROOT` | 不採用 | エージェントは AW の checkout から起動する。子のリポジトリへのリンクの配置は対象外 | — | 直接起動は未対応と記録（#1204） |
| 新規作成の雛形 | （移植元は `xrift create` を直接使う） | AW で新設: `repo-create` の `xrift-world`・`xrift-item` の profile | AW の作成と登録の仕組み（`repo-create`・`repo-register`）に接続するため | #1365（#1207） | profile のテスト |

**使った版:** XRift CLI 0.26.0（AW）・0.25.0（xrift-poc）、公式スキル `8ff899a1746e8e027cdd5ef908342bcaa55f241e`
（2026-11-24 の取得）、ワールドのテンプレート `WebXR-JP/xrift-world-template` の `21af15df`、アイテムの
テンプレート `WebXR-JP/xrift-item-template` の `e4719e06`。

**確認できていない範囲:** xrift-poc と同時に起動したときのポートとログイン（「ホストでの確認（#1208）」の段 4）。xrift-poc の利用をやめたので確かめない。

## 旧 `public/` の撤去（段階 2、#628）

`public/` submodule を使っていた main worktree を新しい `origin/main` へ checkout すると、
`public/`（gitfile）・`.git/modules/public`・`.git/config` の `submodule.public` が残る。
`/public/` は gitignore してあるので、親の `git status` には出ない。main worktree を手で
更新するときは、利用者設定の `submodule.recurse` で中身を消されないよう、次のように
`--no-recurse-submodules` を付ける。

```bash
git fetch origin && git checkout --no-recurse-submodules --detach origin/main
```

`install_beforehand.bash` は `prepare` の前に、次をすべて満たす場合だけ `public/` と
その git ディレクトリと `submodule.public` の設定を消す。満たさない場合は理由を
`WARN` で出して残す。

- ワークスペースの index に `public` の gitlink が無い
- `public/` が自分の checkout の root である（空のディレクトリならそれだけを消す）
- `public` から作った worktree が無い
- 未コミットの変更（untracked を含む）と stash が無い
- どの remote-tracking branch にも無い commit（未 push の commit）が無い
- ignore の規則に一致したパスが、作り直せるもの（`.venv`・`__pycache__`・`.ruff_cache`・
  `.pytest_cache`・`node_modules` を含むもの）だけである

旧配置のレビュー結果（`public/reviews/`）や `public/docs_draft/` があると残る。利用者が
次で中身を確かめ、必要なファイルを退避してから手で消す。

```bash
git -C public worktree list
git -C public status --short --untracked-files=all
git -C public stash list
git -C public rev-list HEAD --branches --tags --not --remotes
git -C public status --porcelain --ignored=matching --untracked-files=normal
# 中身を確かめ、必要なファイルを退避した後で、ワークスペースの root で実行する
rm -rf -- public .git/modules/public
git config --remove-section submodule.public
```

この変更を含むコンテナの実 rebuild は `Dev Containers: Rebuild Container` で
人間が行い、実施者・日時・結果は H の受け入れ証跡へ記録する。

## npm への一本化（#147）と既存環境の移行

リポジトリのタスクおよび Codex CLI の導入・更新は npm に一本化した
（`npm install -g @openai/codex@latest`）。yarn は使わない。`devcontainer.json`
の Node feature も `installYarnUsingApt` を既定の `false`（corepack 経由）に戻し、
apt 経由での yarn 常駐インストールをやめた。`npm prefix -g` の `bin`（nvm feature が
入れる Node の `bin`）は既定で PATH 上にあるため、Codex CLI 用に PATH を追加設定
する必要はない。

この変更は `$HOME` を再作成する Rebuild Container で完全に反映される
(`$HOME` は `devcontainer.json` の `mounts` で明示している一部のディレクトリのみ
ホスト側と共有し、それ以外は再作成のたびに作り直される)。**Rebuild していない
既存のコンテナ**では、旧 `install_beforehand.bash` / `zshrc.txt` の内容が
`~/.zshrc` に焼き込まれたままのため、以下のいずれかで手動移行する。

1. 推奨: Dev Containers: Rebuild Container を実行する。
2. リビルドしない場合は、次を手動で実行する。

   ```bash
   npm install -g @openai/codex@latest
   rm -f ~/.yarn/bin/codex   # yarn 経由の古い codex シンボリックリンクを削除する
   ```

   合わせて `~/.zshrc` 内の yarn 関連 PATH 設定と `update()` 内の
   `yarn global add @openai/codex@latest` を、最新の `.devcontainer/zshrc.txt`
   の内容に置き換える（またはシェルを再作成する）。

## Codex で `CLAUDE.md` を指示ファイルとして読む

Codex は標準では `CLAUDE.md` を自動で読まない。
`~/.codex/config.toml` の最初の `[projects...]` などのテーブルより前に、次のトップレベル設定を追加する。
既存の設定は残し、同じキーがある場合はその配列に `CLAUDE.md` を加える。

```toml
project_doc_fallback_filenames = ["CLAUDE.md"]
```

保存後に Codex を再起動し、新しいセッションで「読み込んだ指示ファイルを列挙して」と尋ね、リポジトリ直下の `CLAUDE.md` が含まれることを確認する。
同じディレクトリに `AGENTS.override.md` または `AGENTS.md` がある場合はそちらが優先される。
この設定は Dev Container に bind mount された `~/.codex` に保存される。
詳しくは [Codex の指示ファイルの説明](https://learn.chatgpt.com/docs/agent-configuration/agents-md)を参照する。

## Herdr 内の cod で起動元の環境を保つ（#963）

Codex の共有デーモン（app-server）はクライアント別の環境を分離しない。Herdr のペインで
`cod` を起動して稼働中の共有デーモンへ接続すると、デーモンを起動した古いペインの環境
（`HERDR_PANE_ID` / `HERDR_ENV` など）がツールへ渡り、エラーなしに別ペインの操作へ進みうる。

このため `.devcontainer/zshrc.txt` の `cod` は、起動元に Herdr のマーカーがあるときだけ
`--no-daemon` を補い、共有デーモンへ接続せず起動元の環境で Codex を起動する。

- 適用条件は `HERDR_ENV=1`、または `HERDR_SOCKET_PATH` / `HERDR_PANE_ID` のいずれかが空でないこと。
  Herdr のペイン内で `HERDR_ENV=0` にしても起動元の socket / pane マーカーは残るので適用される。
  マーカーの ID で別ペインを選んだり補正したりはしない
- Herdr のマーカーが無い起動は従来どおり共有デーモンを使う。`HERDR_ENV=0` だけの Herdr 外のシェルも変わらない
- `--` より前に明示 `--remote` / `--remote=...` がある場合は補わない（Codex は `--no-daemon` との
  同時指定を拒否する）。`--remote-auth-token-env` 単独は remote 指定ではない。
  元からある `--no-daemon` は重複して補わない。`--` 以降の自由記述は走査せず、元の引数をそのまま渡す
- 通常起動・`resume` のどちらでも同じように扱う

### 適用方法

変更は `cod` の新しい起動にだけ効く。現在動いているエージェントの環境は変わらず、
新しく起動・再開してから有効になる。適用は人が次のいずれかで行う。

1. Dev Containers: Rebuild Container を実行する。
2. リビルドしない場合は、既存の `~/.zshrc` の `cod` の定義だけを最新の
   `.devcontainer/zshrc.txt` の内容に置き換え、新しいシェルを開く。

共有デーモンの停止・再起動や環境 ID の手動補正は対策にならない（次のペインで再発し、
他セッションを巻き込むため）。既存の `CODEX_HOME` や永続設定は変更しない。

### 既存セッションの再開

既存のセッションは終了した後、対象を取り違えないよう同じセッション ID を明示して再開する。
`--last` は使わない。

```bash
cod resume <session-id>
```

`cod` を通さず `codex` を直接使う場合は、自分で `--no-daemon` を付ける。

```bash
codex --no-daemon resume <session-id>
```

`<session-id>` は対象のセッションの ID を明示する。

### 対象外の経路

Herdr の自動再開や `herdr agent start --kind codex` は `cod` を通らないため、
今回の自動適用の対象外。上の `cod` または `codex --no-daemon` で手動再開する。
`codex` の PATH ラッパーや Herdr の起動定義は変更しない。

## Herdr サイドバーの設定移行

`install_beforehand.bash` は `~/.config/herdr/config.toml` が存在しないときだけ
`.devcontainer/herdr.toml` をコピーする。既に config を持っている環境では、
`.devcontainer/herdr.toml` の変更は自動では反映されない。

反映するには次を実行する。

```bash
cp ~/.config/herdr/config.toml ~/.config/herdr/config.toml.bak
cp .devcontainer/herdr.toml ~/.config/herdr/config.toml
herdr config check
herdr server reload-config
```

`herdr config check` が `config: ok` を返さない場合は適用せず、バックアップへ戻す。
個別に手を入れた設定がある場合は、`.devcontainer/herdr.toml` と既存 config の
差分を既存 config へ移す。

各エージェントは PATH 上の `herdr-agent-task` でタスク名を投稿する。
使い方は `.agents/skills/herdr-agent-task/SKILL.md` を参照する。

## エージェントの起動時間を計測する

新しい zsh で `agent-time -- codex --version` のように起動すると、そのセッションの経過時間を記録できる。Issue・runner・直接起動・PR レビューの集計手順は[エージェントの計測ガイド](../.agents/agent-metrics.md)を参照する。

## 汎用の非対話エージェント実行器（agent-runner）

端末 UI を操作せず、agent（起動方法）・role（仕事）・workflow（割り当て）の
3 層設定から CLI を起動し、同期で結果を回収する。
共通仕様は [tools/agent_runner/interfaces.rst](../tools/agent_runner/interfaces.rst) に定義する。
新しい CLI を追加するときは[コーディングエージェントの導入チェックリスト](../.agents/agent-onboarding.md)を参照する。
#560 は基盤だけを提供し、ランタイムの具体的な adapter と agent 定義は
#565 / #566、PR レビューの接続は #568 が追加する。基盤だけの状態では
ランタイムは「未対応」と表示される。別モデルや Herdr への暗黙の代替はしない。

### 設定と確認

設定は雛形 `.devcontainer/agent-runner.toml`（または `--template` に渡した設定）だけから読む。
個人設定は #1139 で廃止しており、`AGENT_RUNNER_CONFIG`・`XDG_CONFIG_HOME`・`~/.config/agent-runner/config.toml` は読まない。
既存環境に残った `~/.config/agent-runner/config.toml`・`keys.env`（絶対パスの `XDG_CONFIG_HOME` を使っている場合はその下の同名の 2 ファイル）は、導入処理（`postCreateCommand` の Rebuild・手での再実行）が消す（symlink はリンク自身だけを消し、ディレクトリやほかのファイルには触れない）。
`agent-runner` のディレクトリが symlink のとき、または削除対象の 2 つの名前に通常ファイル・symlink 以外のパス（ディレクトリなど）があるときは、対象を消さずにエラーで止まる。
`XDG_CONFIG_HOME` は導入処理を実行した環境の値を使うので、`~/.zshrc` だけで設定しているなら、値を export したシェルから導入処理を手で再実行する。
雛形に定義された agent・role・workflow は、`.devcontainer/agent-runner.toml` で確認する。

設定は雛形（または `--template`）< `--assign role=agent1,agent2` の順で上書きする。
`--assign role=agent1,agent2` はその役割の `agents` を置換し、設定済みの `fallback` は保つ。割り当てに `self` だけを指定すると外部起動しない。
同じ役割での agent 名の重複（`duplicate_agent`）、`exclude_same_model_as` を明示した役割間のモデル重複（`duplicate_model`）、未知キー・版、不正な参照を拒否する。同じ役割に同じモデルを使う別の agent は並べられる。
fallback は設定に列挙した場合だけ試し、役割内で一つの候補を複数の担当に重複使用しない。
候補切れは fallback_exhausted と元の失敗を返す。権限設定は非対話実行だけに限定する。
資格情報の値は書かず、`env` に変数の名前を指定する。

親リポジトリの作業対象 root で実行する。

```bash
uv run --project tools/devenv python -m tools.agent_runner check
uv run --project tools/devenv python -m tools.agent_runner list
# 雛形の workflow は review・fix・issue だけなので、例の workflow audit を足した設定を作って --template で渡す
d="$(mktemp -d)"
cat .devcontainer/agent-runner.toml > "$d/audit.toml"
cat >> "$d/audit.toml" <<'TOML'

[workflows.audit.assignments.inspect]
agents = ["claude-code_opus_xhigh"]
TOML
uv run --project tools/devenv --locked python tools/agent_runner/with_keys.py -- \
  python -m tools.agent_runner --template "$d/audit.toml" run --workflow audit \
  --repository /path/to/repository --revision HEAD \
  --prompt-file /path/to/prompt.txt --concurrency 2 --assign inspect=devin_swe2_max
```

`--template` はサブコマンドの前に置く。
未対応でも妥当な設定なら check/list は成功するが、run は unsupported で返す。
プロンプトはファイルから読み、adapter が stdin または依頼ファイルで渡す。
コマンド引数へ本文を埋め込まない。

### ランチャー起動セッションから使う（#927）

ランチャー（`ccdd`・`ccddg`・`ccdgo`・`ccdgok`・`ccda`・`ccdol`・`ccdodg`・`ccdfw`）で起動したセッションは、
`cc_launcher_unsets` により親シェルの認証情報が外れている。このセッションから runner を
起動するときは、上の例のように `tools/agent_runner/with_keys.py` を経由させる。wrapper は
雛形設定の全 agent の `env` から補う名前を決め、未設定・空のものだけを `~/.zshrc` の `export`
から補ってから、`--` の後ろのコマンドを起動する。ランチャーを使わない通常のシェルからでも、
補うものが無いだけで同じコマンドが動く。

読み元・補う名前・条件・解析のしかたは
「API トークン」節の「ランチャー起動セッションから runner を使う（#927）」を参照する。
`run` を起動するスキル（issue-to-pr・pr-review-fix-loop・review-fix-planning・review-verify）
の helper も、同じ wrapper を経由する。

### agent の命名規則

雛形の agent 名は `<runtime>_<provider>_<model>_<effort>` とする。段の区切りは `_`、
段の中は `-` を使う。

- runtime は設定の `runtime` の値をそのまま使う。
- provider は設定されているときだけ、その値をそのまま使う。未指定なら段を省く。
- model は系列名＋メジャー版＋tier を小文字で書く（`gpt6-sol`・`deepseek4-flash` など）。
  マイナー版・ベンダー接頭辞・日付は省き、それらの更新時は `model` の値だけを変える。
  メジャー版が変わったら別の agent を追加する。Claude Code の `opus`・`sonnet` は
  CLI の別名が最新モデルを指すため、そのまま使う。
  tier はモデルの種類（`sol`・`flash` など）を指す。slug に含まれる effort の軸の tier
  （Devin の `swe-2-1-max` の `max`、Cursor の `grok-4.7-xhigh` の `xhigh`）は model の段に入れず、effort の段に置く。
- effort は設定値を使う。設定値が無く、model の値（slug）に実効の effort が含まれる場合は
  その値を使う（Cursor の `grok-4.7-xhigh`、Devin の `swe-2-1-max` など）。
  どちらも無ければ `default`（runtime の既定値に任せる）とする。

たとえば `claude-code_opus_xhigh` は Claude Code / Opus / xhigh、
`codex_openai_gpt6-sol_default` は Codex / OpenAI / GPT-6 Sol / effort 未指定、
`devin_swe2_max` は Devin / SWE-2.1 / max（`model = "swe-2-1-max"` の slug の実効値。マイナー版は名前に含めない）を表す。
`devin_swe2-flash_max` は Devin / SWE-2 Flash / max（`model = "swe-2-flash-max"` の slug の実効値）を表す。
tier の `flash` はモデルの種類なので model の段に入れる。
effort だけが違う agent は名の effort の段で区別する（`pi_opencode-go_deepseek4-flash_high` と
`pi_opencode-go_deepseek4-flash_max`、`devin_swe2_max`・`devin_swe2_high`・`devin_swe2_medium`）。
effort を後から指定する場合は、名の effort の段も合わせて改名する。

同一モデルかの比較には、agent の任意項目 `model_key` を使える。
比較値は `model` と、指定があれば `model_key` の両方で、2 つの agent の比較値が
1 つでも同じなら同じモデルとする。`model_key` は比較値を足すだけで `model` の比較を外さないので、
`model` が同じ agent は `model_key` の有無にかかわらず同じモデルになる。
同じ役割の `agents`・`fallback` では同じ agent 名の重複だけを拒否し（`duplicate_agent`）、同じモデルの別 agent は並べられる。
同一モデルの比較は `exclude_same_model_as` を明示した役割間の `agents`・`fallback` の全候補に適用する（`duplicate_model`）。
provider ごとの表記を自動では正規化しない。雛形では DeepSeek V4.1 Flash の
commandcode・opencode-go・deepinfra の agent、OpenDesign Go の Pi・Claude Code の agent、
Ollama Cloud 経由の `claude-code_ollama_opus_high`・`claude-code_ollama_sonnet_high`、
Fireworks AI 経由の `claude-code_fireworks_deepseek4-flash_high` にも同じ `model_key` を設定している。
effort だけが違う `_high` と `_max`（commandcode・opencode-go・opendesign-go の Pi）も同じ `model_key` を持つ。
SWE-2.1 の `devin_swe2_max`・`devin_swe2_high`・`devin_swe2_medium` にも同じ `model_key`（`swe-2-1`）を設定している。
`devin_swe2-flash_max` は SWE-2.1 と別のモデル族なので、`model_key` を `swe-2-flash` に分けている。
`exclude_same_model_as` を指定した役割間でも、SWE-2.1 の agent と同一モデルとして拒否されない。
`model_key` は比較専用で、CLI に渡すモデルや実行結果の観測値は変えない。

### 旧 agent 名の変更（経緯）

雛形 `.devcontainer/agent-runner.toml` の agent 名は、上の命名規則に合わせて改名済みで、
下の表の旧名は雛形に無い（alias も無い）。

| 旧名 | 新名 |
|---|---|
| `claude-opus` | `claude-code_opus_xhigh` |
| `claude-code_opus_default` | `claude-code_opus_xhigh` |
| `claude-code_sonnet_default` | `claude-code_sonnet_xhigh` |
| `devin-swe` | `devin_swe2_max` |
| `devin_swe2-max_default` | `devin_swe2_max` |
| `pi-deepseek` | `pi_commandcode_deepseek4-flash_high` |
| `pi-gpt` | `pi_openai-codex_gpt6-sol_xhigh` |
| `pixg` | `pi_xai_grok4_xhigh` |
| `pi-go-glmf` | `pi_opencode-go_glm5-flash_max` |
| `pigod` | `pi_opencode-go_deepseek4-flash_high` |
| `claude-code_ollama_opus_max` | `claude-code_ollama_opus_high` |
| `claude-code_ollama_sonnet_max` | `claude-code_ollama_sonnet_high` |
| `claude-code_opendesign-go_deepseek4-flash_max` | `claude-code_opendesign-go_deepseek4-flash_high` |
| `pi-gemf` | `pi_google-vertex_gemini3-flash_high` |
| `codex` | `codex_openai_gpt6-sol_default` |
| `cursor` | `cursor_auto_default` |
| `cursor-grok47` | `cursor_grok4_xhigh` |
| `agy_gemini4-hydrogen_high` | `agy_gemini-helium_high` |

`agh` と runner で使うモデルを Gemini 4 Hydrogen から Gemini Helium (High) に切り替えた。
`--assign` などで Hydrogen を指定していた場合は、担当名を `agy_gemini-helium_high` に変更する。
`agh` のコマンド名は変わらない。既存のコンテナをリビルドせずに切り替える場合は、
`~/.zshrc` の `agh` の定義を最新の `.devcontainer/zshrc.txt` に合わせ、新しいシェルを開く。

`pi_commandcode_deepseek4-flash_max`・`pi_opencode-go_deepseek4-flash_max`・
`pi_opendesign-go_deepseek4-flash_max` は、#1069 で `_high` に改名した後、#1082 で
`effort = "max"` の定義として雛形に戻した（上の表には載せない）。

ランチャーのコマンド名（`pixg`・`pigod` など）は変更しない。
過去のレビュー・実行記録・runtime の観測記録の agent 名も書き換えない。

### DeepSeek V4.1 Flash の推論強度（#1069）

DeepSeek V4.1 Flash を既定で使う経路は、すべて既定の推論強度を `high` にする。
対象は runner の 7 定義（`pi_commandcode_deepseek4-flash_high`・
`pi_opencode-go_deepseek4-flash_high`・`claude-code_ollama_opus_high`・
`claude-code_ollama_sonnet_high`・`pi_opendesign-go_deepseek4-flash_high`・
`claude-code_opendesign-go_deepseek4-flash_high`・`claude-code_fireworks_deepseek4-flash_high`）と
`pi_deepinfra_deepseek4-flash_high`、
親 Pi の `piccd`・`pigod`・`piodg`、子 Pi の DeepSeek の tier、Claude Code の 3 関数と 3 ラッパーである。

`ccdd`・`ccddg`・`ccdgo` は、他のモデルを `max` に保つため `--effort max` で起動し、
`--settings` の `modelSettings.<DeepSeek の ID>.maxEffortLevel = "high"` で DeepSeek だけを
`high` に抑える。DeepSeek の ID は、`ccdd`・`ccddg` が `deepseek-ai/DeepSeek-V4.1-Flash`、
`ccdgo` が `[1m]` を外した `deepseek-v4.1-flash` である。`--effort`・`/effort` は効き、
上限より下の値はそのまま、上の値は `high` に丸められる。DeepSeek を `high` より上にするには、
利用者が後ろに `--settings '{"modelSettings":{"<DeepSeek の ID>":{"maxEffortLevel":"max"}}}'`
を書いて上限を外す（例: `ccdd --settings '{"modelSettings":{"deepseek-ai/DeepSeek-V4.1-Flash":{"maxEffortLevel":"max"}}}'`）。
`ccdol`・`ccdodg`・`ccdfw` と runner の Claude Code の 3 ラッパー（`claude-ollama-exec`・
`claude-opendesign-go-exec`・`claude-fireworks-exec`）は `--effort high` が既定で、後ろに書いた `--effort` が効く。

Pi の親でセッション中に `/model` で切り替えたときの thinking は、Pi のユーザ設定と
セッションの値で決まる（ランチャーの `--thinking` は起動時の既定モデルにだけ効く）。
DeepSeek を常に `high` にしたい場合は、`~/.pi/agent/settings.json` の
`modelThinkingLevels` に次のキーで `"high"` を書く。リポジトリはユーザ設定を書き換えない。

- `commandcode/deepseek/deepseek-v4.1-flash`
- `opencode-go/deepseek-v4.1-flash`
- `opendesign-go/deepseek-v4.1-flash`
- `deepinfra/deepseek-ai/DeepSeek-V4.1-Flash-1017`

既存環境の更新:

- `zshrc.txt` の関数、`install_beforehand.bash` が配置する実行ラッパーと Pi のランチャー
  （`pigod`・`piodg` など）は Rebuild Container で更新する。Rebuild しない場合は、
  「エージェント向けツールの導入」にある `install` の手順で置き直す
- `piccd`・`piccg` は `install_beforehand.bash` が配置しないため、Rebuild では更新されない。
  `zsh scripts/setup_pi_commandcode_goat.zsh` を再実行する
- 子 Pi の tier 設定は Rebuild では更新されない（`--if-absent` が既存の設定を残す）。
  `zsh scripts/setup_pi_superagents.zsh` を実行し、既存の設定をバックアップして置き直す
- agent-runner は雛形 `.devcontainer/agent-runner.toml` だけを読むため、個別の再設定は不要である（雛形に戻した pi の `_max` 3 名は、下の「`max` の agent（#1082）」を参照）

#### `max` の agent（#1082）

既定の推論強度は `high` のままにし、`max` で動かす agent を別に用意している。
`pi_commandcode_deepseek4-flash_max`・`pi_opencode-go_deepseek4-flash_max`・
`pi_opendesign-go_deepseek4-flash_max` は、同じ provider の `_high` と `effort` だけが違う
（`effort = "max"`。runner は `--thinking max` を渡す）。既定の割り当てには入っていないので、
`run` の `--assign`（または `--template` で渡す設定の `workflows.*.assignments.*`）で選ぶ。
`_high` と同じ `model_key`（`deepseek-v4.1-flash`）だが、同じ役割へのモデル重複が許可されているため、同じ役割に `_high` と並べて割り当てられる（#986。`exclude_same_model_as` を明示した役割間では同じモデルとして拒否される）。

DeepInfra には `_max` を置かない。DeepInfra の資料では `reasoning_effort` の上限が `high` で、
`pi-models.json` の `thinkingLevelMap` は `max` を `null` にしている。Pi は未対応のレベルを
対応する最大のレベルへ丸めるので、`max` の定義を作っても送られるのは `high` になる
（「DeepInfra の DeepSeek V4.1 Flash 1017 ランチャー（#748）」を参照）。

### Grok Build の撤去

Grok Build（`grok` コマンド、runtime `grok-build`）の導入・更新・対応は撤去し、雛形にも定義は無い。
旧 runtime の互換処理は無く、`--template` で渡す設定に `runtime = "grok-build"` が残っていると
設定の読み込みが `invalid_value` で失敗する。
Pi の `pi_xai_grok4_xhigh` と Cursor CLI の `cursor_grok4_xhigh` は Grok のモデルを使う別経路として残っている。

Dev Container の導入処理と bind mount の変更は、利用者が Rebuild Container を実行して反映する。
Rebuild 前の `~/.zshrc` には旧 `update()` の `grok update` が残るため、Rebuild しない場合はその行を手動で外す。
ホストの `~/.grok` は利用者のデータなので自動削除しない。不要な場合だけ利用者が手動で削除する。

### レビュアーの選び方

PR レビュー（workflow `review` の role `inspect`）のレビュアーは固定しない。
雛形の `[workflows.review.assignments.inspect]` は、指定が無いときの既定値であり、
性能を評価して決めた順位ではない。
runtime が `agy` の担当は、[利用範囲](#agy-の利用範囲)の条件（明示モデル・同じ attempt の識別照合）付きで
`inspect` と外部 `self-review` に割り当てられる。割り当て前に確認する。

- その回だけ変える: `run --workflow review` に `--assign inspect=claude-code_opus_xhigh,devin_swe2_max` を付ける
- いつも使う構成を変える: 雛形 `.devcontainer/agent-runner.toml` の同じ節の `agents` を PR で書き換える
  （一時的に別構成で試す場合は、その内容を含めた設定ファイルを `--template` に渡す）

```toml
[workflows.review.assignments.inspect]
agents = ["claude-code_opus_xhigh", "devin_swe2_max"]
```

同じ役割の `agents`・`fallback` に、比較値（`model` と、指定があれば `model_key`）が同じ別の agent を並べられる（#986 で同じ役割のモデル重複を許可）。
ただし同じ agent 名を同じ役割の `agents`・`fallback` に重複して書くと、`check` が `duplicate_agent` で拒否する。
比較値による同一モデルの判定は `exclude_same_model_as` を明示した役割間で効き、両役割の `agents`・`fallback` に比較値が 1 つでも同じ agent があると `check` が `duplicate_model` で拒否する。
たとえば `codex_openai_gpt6-sol_default` と `pi_openai-codex_gpt6-sol_xhigh`（どちらも `model = "gpt-6.2-sol"`。effort の違いでは別モデルにせず、`--template` や雛形に `model_key` を書かなくても `model` が同じなら同一モデル）、DeepSeek V4.1 Flash の provider 別 agent、effort だけが違う `_high` と `_max`、OpenDesign Go の Pi・Claude Code の agent（共通の `model_key`）、`claude-code_alibaba_opus_max` と `claude-code_opus_xhigh`・`claude-code_ollama_opus_high`（`model = "opus"`）は、同じ役割には並べられるが `exclude_same_model_as` を指定した役割間では同一モデルとして拒否される。

`devin_swe2-flash_max`（SWE-2 Flash Max）は、`review` の `inspect` の既定の割り当てに入っている。
2026-11-23 に `devin_swe2_max` から入れ替えた（#1279）。
`devin_swe2_max`（SWE-2.1 Max）・`devin_swe2_high`（SWE-2.1 High）・`devin_swe2_medium`（SWE-2.1 Medium）は既定の割り当てに入っておらず、`--assign` で選べる。
3 つは同じ `model_key`（`swe-2-1`）なので、同じ役割に並べられる一方、`exclude_same_model_as` を指定した役割間では同一モデルとして扱われる。
`devin_swe2-flash_max` は SWE-2.1 の 3 定義と `model_key` が違うので、同じ役割にも `exclude_same_model_as` を指定した役割間にも並べられる。

雛形に無い agent を使う場合は、雛形に `[agents.<name>]` を PR で追加するか、その定義を含めた設定ファイルを `--template` に渡して指定する。

runtime が `codex` の担当（雛形の `codex_openai_gpt6-sol_default` など）は、PR レビューの `inspect` と、
レビュー修正の `self-review`・`fix-check` に、一次担当にも fallback にも割り当てられない（#731）。
codex は `writes = false` の役割を `-s read-only` の sandbox で起動し、uv のキャッシュや
一時ディレクトリにも書けないので、pr-review・review-verify の helper を起動できない。
PR 修正ループの `start`・`check-options`、`run_roles.py`、review-verify の `dispatch.py` は、
この割り当てを起動の前に終了コード 2 で拒否する。`implement`（`workspace-write`）には使える。
agent-runner の CLI はこの割り当てを拒否しない（workflow の名前に意味を持たせない汎用の実行ツールである）。
`run --workflow review` で PR レビューを依頼するときは、codex を選ばない。

runtime が `cursor` の担当（雛形の `cursor_auto_default`・`cursor_grok4_xhigh`）は、`writes = false` の役割
（`inspect`・`self-review`・`fix-check`）を `-f --sandbox disabled` で起動する（#752。`writes = true` の役割は
今までどおり `-f` だけ）。シェルを使えるので、PR レビューの役割でも pr-review・review-verify の helper を実行できる。
`writes = false` は claude-code・devin・pi と同じく runner の指示であって sandbox ではない。
ほかの checkout の変更は、runner が報告する（識別した対象以外の監査できない登録は `outside_changes`、
対象とそれ以外の checkout の内容の変化・登録ごとの回収と対象自身の監査の失敗は `unprotected_changes`）。
Cursor の sandbox の範囲と実機の確認は `tools/agent_runner/runtimes/cursor.rst` に記録している。

### Issue の実装の担当

issue-to-pr は、Plan の Task を workflow `issue` の role `implement` に割り当てた担当へ 1 つずつ実装させる（#679）。
雛形の既定は `self` で、issue-to-pr を実行しているセッション（司令塔）が自分で実装し、runner を起動しない。

- 外部の担当に任せる: その回だけなら `/issue-to-pr #123 --implement claude-code_sonnet_xhigh` のように指定する（`fallback` は保つ）。
  いつも使う構成を変えるなら、雛形 `.devcontainer/agent-runner.toml` の `[workflows.issue.assignments.implement]` の `agents` を PR で書き換える。`agents` は 1 つだけ書ける。
- `--implement self` は雛形の既定と同じで、司令塔が自分で実装する。

`/issue-to-pr` の `--template` は、`--merge` と一緒のときだけ受け付けるループ用オプションで、PR 修正ループ（`loop.py` の `check-options` と `start`）にだけ渡り、Issue の実装・Spec レビュー・設計レビュー・Plan レビューの担当には効かない（`--merge` が無いと拒否される）。

```toml
[workflows.issue.assignments.implement]
agents = ["claude-code_sonnet_xhigh"]
```

この節は Plan の実装の担当で、PR レビュー修正の `[workflows.fix.assignments.implement]` とは別の設定である。

### Issue の Spec レビューの担当

issue-to-pr は、引数 `--spec-review AGENT` を書いた run でだけ、Spec を保存した後、Plan を書く前に、workflow `issue` の role `spec-review` で Spec をレビューさせる（#848・#853）。
例: `/issue-to-pr #123 --spec-review claude-code_opus_xhigh`。
`--spec-review` を書かない run では Spec レビューを行わず、brainstorming 自身の確認（builder check）を brainstorming の手順どおり行う。

- 値は agent-runner の設定にある agent 名か `self`（issue-to-pr を実行しているセッション（司令塔）が自分でレビューし、runner を起動しない）
- 値はその run の一次担当（`agents`）を置き換えるだけで、設定ファイルは書き換えない（設定の `fallback` は保つ）。
  Plan の実装の担当（`--implement`）、PR 修正ループのレビュアー・修正の担当（`--assign`）とは別に選ぶ

雛形に `[workflows.issue.assignments.spec-review]` の割り当ては無い（`[roles.spec-review]` だけがある）。
雛形にこの節を書いても、それだけでは Spec レビューは有効にならない。
いつも使う構成として外部 agent の代わりの候補（`fallback`）を使うときは、雛形のこの節を PR で追加し、`agents` と `fallback` を両方書く（`self` は `fallback` に書けない）。
`agents` は `--spec-review` の値で置き換わるが、省けない。

```toml
[workflows.issue.assignments.spec-review]
agents = ["claude-code_opus_xhigh"]
fallback = ["devin_swe2_max"]
```

`agents` の無い節があると、issue-to-pr は `--spec-review`・`--implement` の有無にかかわらず、どの run でも worktree を作る前の検査
（SKILL.md の 2 章で `review_spec.py check` より前に毎回実行する `implement_task.py check`。`--merge` のときはその前の `check-options`）で
`invalid_type` になって止まる。理由に `spec-review` の節とは出ない。
`python -m tools.agent_runner check` など、設定全体を読み込むほかの処理も同じ理由で止まる。
`review_spec.py check` だけを実行すると、`agents` を引数で補うので通る。
`fallback` が動いたときは、issue-to-pr が指定した担当と実際の担当の両方を Spec の決定記録と PR 本文に書く。

Spec レビューの期限は役割 `spec-review` の `deadline_seconds` で決まり、雛形の値は 2700 秒（45 分）である（#1136）。

### Issue の設計レビューの担当

issue-to-pr は、引数 `--design-review AGENT` を書いた run でだけ、Spec と決定記録を保存した後、Spec レビュー（`--spec-review`）・builder check・Plan の前に、workflow `issue` の role `design-review` で設計の妥当性と別案をレビューさせる（#861）。
例: `/issue-to-pr #123 --design-review pi_openai-codex_gpt6-sol_xhigh`。
`--design-review` を書かない run では設計レビューを行わない。

- 値は agent-runner の設定にある agent 名か `self`（issue-to-pr を実行しているセッション（司令塔）が自分でレビューし、runner を起動しない）
- 値はその run の一次担当（`agents`）を置き換えるだけで、設定ファイルは書き換えない（設定の `fallback` は保つ）。
  `--spec-review`、Plan の実装の担当（`--implement`）、PR 修正ループのレビュアー・修正の担当（`--assign`）とは別に選ぶ

雛形に `[workflows.issue.assignments.design-review]` の割り当ては無い（`[roles.design-review]` だけがある）。
雛形にこの節を書いても、それだけでは設計レビューは有効にならない。
いつも使う構成として外部 agent の代わりの候補（`fallback`）を使うときは、雛形のこの節を PR で追加し、`agents` と `fallback` を両方書く（`self` は `fallback` に書けない）。
`agents` は `--design-review` の値で置き換わるが、省けない。

```toml
[workflows.issue.assignments.design-review]
agents = ["pi_openai-codex_gpt6-sol_xhigh"]
fallback = ["claude-code_opus_xhigh"]
```

`agents` の無い節があると、Spec レビューの節と同じく、どの run でも worktree を作る前の検査で `invalid_type` になって止まる。
`review_design.py check` だけを実行すると、`agents` を引数で補うので通る。
`fallback` が動いたときは、issue-to-pr が指定した担当と実際の担当の両方を Spec の決定記録と PR 本文に書く。

### Issue の Plan レビューの担当

issue-to-pr は、引数 `--plan-review AGENT` を書いた run でだけ、Plan を保存して実行方式を記録した後、実装の作業領域を作る前に、workflow `issue` の role `plan-review` で Plan と、それが参照する Spec の組をレビューさせる（#1424）。
例: `/issue-to-pr #123 --plan-review pi_openai-codex_gpt6-sol_xhigh`。
`--plan-review` を書かない run では Plan レビューを行わない。

- 値は agent-runner の設定にある agent 名か `self`（issue-to-pr を実行しているセッション（司令塔）が自分でレビューし、runner を起動しない）
- 値はその run の一次担当（`agents`）を置き換えるだけで、設定ファイルは書き換えない（設定の `fallback` は保つ）。
  `--spec-review`、`--design-review`、Plan の実装の担当（`--implement`）、PR 修正ループのレビュアー・修正の担当（`--assign`）とは別に選ぶ

雛形に `[workflows.issue.assignments.plan-review]` の割り当ては無い（`[roles.plan-review]` だけがある）。
雛形にこの節を書いても、それだけでは Plan レビューは有効にならない。
いつも使う構成として外部 agent の代わりの候補（`fallback`）を使うときは、雛形にこの節を PR で追加し、`agents` と `fallback` を両方書く（`self` は `fallback` に書けない）。
`agents` は `--plan-review` の値で置き換わるが、省けない。

```toml
[workflows.issue.assignments.plan-review]
agents = ["pi_openai-codex_gpt6-sol_xhigh"]
fallback = ["claude-code_opus_xhigh"]
```

`agents` の無い節があると、どの run でも worktree を作る前の検査で `invalid_type` になって止まる。
`review_plan.py check` だけを実行すると、`agents` を引数で補うので通る。
`fallback` が動いたときは、issue-to-pr が指定した担当と実際の担当の両方を PR 本文に書く。

Plan レビューの期限は役割 `plan-review` の `deadline_seconds` で決まり、雛形の値は 2700 秒（45 分）である。
担当が結果を返せないときは、復旧を試したうえで、レビューを見送ったことを記録して実装へ進む。run は止めない。

### レビューの後処理

雛形の workflow `review` は、run の終了後に `after_run` で
`review_run.py attach-runner --result <result.json>` を呼ぶ。
各レビュアーの実行記録（`reviews/<owner>/<repo>/#<PR>-<branch>/runs/`）に、
ランナーが観測した model・effort・session・CLI の版と試行の結果を書く（#601）。
後処理が失敗・期限切れになっても run の終了コード・プロセスの実測 state は変わらず、
標準出力の JSON summary の `after_run` に結果とログのパスが出る。
観測値の追記を止めるときは、雛形を複製した設定ファイルで、既存の `[workflows.review]` にある `after_run` の値を次のように `[]` へ置き換えて `--template` に渡す（末尾へ追記すると表の重複で TOML エラーになる）。

```toml
[workflows.review]
after_run = []
```

### 完了・停止・保持

run は各担当の独立した detached worktree を確定済み commit から作り、
同時実行数を制限して終了まで待つ。書き込み制限の sandbox は設けず、
worktree 内で作業する指示と、既存 checkout の内容の前後比較を行う。
外部の変更は警告として返し、止めない。ignored 資源や Git 外の任意のパスは監査範囲外。

結果は `result.json`、stdout/stderr は担当別ログに保存する。
標準出力は run ID・状態・実際の保存先の JSON summary。
終了コードは成功/self=0、失敗/部分成功=1、設定/引数=2、SIGINT=130。
終了コードだけでなく、現在の依頼の識別子と receipt の payload を検証する。

試行ごとの監督プロセスが独立 process group の所有を保持し、CLI が即時終了しても
通常の子孫の停止処理が終わるまで残る。結果の終了コードは元の CLI の実測値であり、
標準出力とは別の制御 channel で受け取る。
期限切れ・中断・異常終了だけでなく、通常終了でも残る所有子孫を止めて確認する。
`stop_confirmed=false` なら成功にせず、fallback も起動しない。
停止確認後は receipt ファイルも秘密値を redact する。
停止未確認・書き換え失敗で秘密が残る可能性のあるファイルは sensitive_paths に報告する。
その内容は転載せず、停止確認と安全な回収を優先する。
ログと worktree は成功時を含め自動で削除しない。
停止確認と成果保存の後、対象 repository の `git worktree remove <work_dir>` で
登録を外し、自分が所有する成果物領域だけを回収する。変更が残る worktree や
停止未確認の領域を勝手に force で消さない。
待ち方は [.agents/monitoring-runtimes.md](../.agents/monitoring-runtimes.md) を参照する。

## herdr-pr-review からの移行（#571）

旧 `herdr-pr-review`（Herdr のタブとペインを操作して PR レビューを起動する仕組み）は撤去した。
`tools/herdr_pr_review/`、`herdr-pr-review` と `herdr-pr-review-launch` のラッパー、個人設定の雛形 `herdr-pr-review.toml` は、リポジトリにも導入処理にも無い。
PR レビューは agent-runner と `pr-review`、修正ループは `pr-review-fix-loop` に移った。
使い方は「汎用の非対話エージェント実行器（agent-runner）」の節と各スキルを参照する。ここには写さない。

### 設定の対応

旧個人設定 `~/.config/herdr-pr-review/config.toml` の値は、次のように新しい設定へ移す。
値の自動変換はしない。旧設定の起動コマンドはペインのシェルに入力する文字列で、新しい agent 定義（`runtime`・`command`・`model`）と 1 対 1 に対応しないためである。

| 旧個人設定 | 新しい設定 |
|---|---|
| `reviewers = [...]` | 実行ごとに変えるときは `--assign inspect=agent-a,agent-b`（または `--template` に渡す設定の `[workflows.review.assignments.inspect]` の `agents`）。既定値は雛形 `.devcontainer/agent-runner.toml` に定義済み |
| `planner = "..."` | 雛形（または `--template` の設定）の `[workflows.fix.assignments.implement]` の `agents` |
| `detect_timeout_seconds` / `review_timeout_seconds` | 雛形（または `--template` の設定）の `[roles.<role>]` の `deadline_seconds` |
| `[loop]` の `max_iterations` / `hold_action` | `pr-review-fix-loop` のオプション `--max-cycles` / `--hold-action` |
| 起動コマンド（`ccdo`・`dev`・`piccd`・`pigs` など） | `[agents.<id>]`。雛形に `claude-code_opus_xhigh`・`devin_swe2_max`・`pi_commandcode_deepseek4-flash_high`・`pi_openai-codex_gpt6-sol_xhigh` などが定義済み |

### 移行の手順

1. agent-runner は雛形 `.devcontainer/agent-runner.toml` だけを読む。既定の構成のままでよければ、変えるものは無い。
2. 旧個人設定のレビュアーの構成を引き継ぎたいときは、実行ごとに `--assign inspect=agent-a,agent-b` で選ぶか、上の表に対応する節を書いた設定ファイルを `--template` に渡す（いつも使う構成を変えるなら雛形 `.devcontainer/agent-runner.toml` を PR で書き換える）。同じ役割には同じ agent 名を重複して書けない（`duplicate_agent`）。`model` や `model_key` が同じ別の agent は同じ役割に並べられ、`exclude_same_model_as` を明示した役割間だけで同一モデルの重複を拒否する（`duplicate_model`）。詳しくは「レビュアーの選び方」を参照する。
3. 雛形（または `--template` に渡した設定）で足りることを確かめる。`uv run --project tools/devenv python -m tools.agent_runner check` が成功し、`list` で使う agent が見える。
4. 旧個人設定のディレクトリ `~/.config/herdr-pr-review/` は、導入処理も移行手順も上書きも削除もしない。不要になったら自分で消す。
5. 旧ラッパーの symlink は、導入処理が作らなくなっただけで、既存のものは消えない。リンク先が無くなっているので、不要なら次で消す。

   ```bash
   rm -- ~/bin/herdr-pr-review ~/bin/herdr-pr-review-launch
   ```

6. 旧ループの実行中の残り（`<親の main worktree>/.git/herdr-pr-review/locks/`、`tmp/agents/herdr-pr-review-*`、`/tmp/maatlog-pr-loop-*` のうち旧 run のもの）は自動では消えない。実行中の旧 run が無いことを確かめてから、中身を確認して手で片付ける。`tmp/agents/` のセッションの削除には AGENTS.md「一時ファイル・ディレクトリの削除」のガード手順（`agent_tmp.py rm`）を使う。

## エージェント向けツールの導入

`install_beforehand.bash` は Claude Code のプラグインを導入し、プロジェクトの準備
（`prepare`。MaatLog では Playwright chromium の導入）を行う。Dev Container を使う限り手動実行は不要で、リビルド時も自動で再実行される。

Dev Container を使わないローカル環境のみ、以下を手動で順に実行する。

1. `claude plugin marketplace add dashed/claude-marketplace`
2. `claude plugin install example-skills@anthropic-agent-skills`
3. `claude plugin install web-quality-skills@addy-web-quality-skills`
4. `claude plugin install ripgrep@alberto-marketplace`
5. `uv run --project tools/devenv --locked python -m tools.workspace prepare maatlog`
6. `mkdir -p ~/.pi/agent && cp .devcontainer/pi-models.json ~/.pi/agent/models.json`
7. `mkdir -p ~/.local/bin && install -m 0755 .devcontainer/pigo ~/.local/bin/pigo`
8. `install -m 0755 .devcontainer/pigod .devcontainer/pigok ~/.local/bin/`
9. `install -m 0755 .devcontainer/pidid ~/.local/bin/pidid`
10. `install -m 0755 .devcontainer/piaq ~/.local/bin/piaq`
11. `install -m 0755 .devcontainer/piga ~/.local/bin/piga`
12. `install -m 0755 .devcontainer/pigt ~/.local/bin/pigt`
13. `install -m 0755 .devcontainer/pigs ~/.local/bin/pigs`
14. `install -m 0755 .devcontainer/pigl ~/.local/bin/pigl`
15. `install -m 0755 .devcontainer/pixg ~/.local/bin/pixg`
16. `install -m 0755 .devcontainer/pigemf ~/.local/bin/pigemf`
17. `install -m 0755 .devcontainer/pigemp ~/.local/bin/pigemp`
18. `install -m 0755 .devcontainer/claude-ollama-exec .devcontainer/claude-opencode-go-kimi-exec .devcontainer/claude-fireworks-exec ~/.local/bin/`
19. `install -m 0755 .devcontainer/claude-alibaba-exec ~/.local/bin/claude-alibaba-exec`
20. `install -m 0644 .devcontainer/claude-launcher-env.sh ~/.local/bin/claude-launcher-env.sh`
21. `zsh scripts/setup_pi_superagents.zsh`
22. Antigravity CLI は次の「Antigravity CLI（agy）」節の導入・サインイン・plugin 確認を行う。

OpenDesign Go（`piodg`・`claude-opendesign-go-exec`）を使う場合は、続けて「OpenDesign Go の DeepSeek V4.1 Flash」の「導入とキー」の手順を行う。

Command Code GOAT は契約停止中のため、`piccg`・`piccd` は通常の手順では配置しない。
再契約し、有効な `COMMANDCODE_API_KEY` を用意したら、別途
`zsh scripts/setup_pi_commandcode_goat.zsh` を実行してランチャーと provider 定義を配置する。

`--with-deps` は sudo を使うため、エージェントではなく人間が実行する。
OS 依存を省くと `libglib-2.0.so.0` が見つからず起動に失敗する
（Dev Container では `libglib2.0-0t64` を apt で導入済み）。

プラグインの有効化は `.claude/settings.json` の `extraKnownMarketplaces` と
`enabledPlugins` で行う。設定の反映には Claude Code の再起動が必要である。

## yomiyasu（日本語の推敲スキル）のユーザーレベル導入（#856）

[yomiyasu](https://github.com/nanaism/yomiyasu) は AI が生成した日本語を推敲するスキルである。
Claude Code・pi・Codex・Cursor・Devin の 5 つの CLI からユーザーレベルで使い、プロジェクト単位には入れない。
版は固定せず、Rebuild と zsh の `update` のたびに上流の既定ブランチの最新を取り直す。

導入・更新は `~/.local/bin/user-skills`（`.devcontainer/user-skills.py` をセットアップが毎回上書きで置く）の
`install-yomiyasu` が行い、セットアップ（`install_beforehand.bash`）と `update()` の両方から呼ばれる。
セットアップの herdr・find-skills の導入（`skills add`）も `user-skills guard` を通り、同じ事前確認と導入記録の保護を受ける。

### 配置とホストとの共有

実体は共通の配置先 `~/.agents/skills/yomiyasu` の 1 か所だけに置く。`install-yomiyasu` は skills CLI で次を実行する。

```bash
npx -y skills@latest add nanaism/yomiyasu --skill yomiyasu -g -y -a pi -a codex -a cursor -a claude-code --json
```

- Claude Code 向けには `~/.claude/skills/yomiyasu` から実体への相対リンク（`../../.agents/skills/yomiyasu`）を張る。
- pi・Codex・Cursor・Devin は共通の配置先 `~/.agents/skills` を直接読む。Devin も同じ配置先から読むため
  （`devin skills list` で確認済み）、導入コマンドに `-a devin` は付けない。
- 配置先は通常の HOME に固定する。`CLAUDE_CONFIG_DIR`・`CODEX_HOME` を設定した環境は対象外。

`~/.agents` 全体はホストと共有する。`initialize.bash` がホスト側で `mkdir -p ~/.agents` を行い、
`devcontainer.json` の `mounts` がコンテナの `/home/vscode/.agents` へ bind mount する。
このため導入・更新は、ホストと同じ HOME を使うほかのコンテナにも反映される。
mount を足した最初の Rebuild ではホスト側の `~/.agents` がコンテナ内の内容を覆うが、既存の herdr・find-skills は
同じセットアップの中で入れ直されるので、移行の処理は無い。この入れ直しは `guard` の事前確認を通り、
ホスト側の同名のスキル・導入記録を壊さない（管理元を確かめられない同名のパスがあれば、上書きせずに止まる）。

### 確認の方法

実体とリンク・導入記録は次で確かめる。

```bash
ls -ld ~/.agents/skills/yomiyasu ~/.claude/skills/yomiyasu
readlink ~/.claude/skills/yomiyasu
ls ~/.agents/skills/yomiyasu
jq -r '.skills.yomiyasu.source, .skills.yomiyasu.commit' ~/.agents/.skill-lock.json
git ls-remote https://github.com/nanaism/yomiyasu.git HEAD
```

実体は symlink でない実ディレクトリで `SKILL.md`・`scripts/`・`references/` があること、Claude Code 向けは実体への
相対リンクであること、導入記録の `source` が `nanaism/yomiyasu` で `commit` が上流の最新（`git ls-remote` の HEAD）と
一致することを確かめる。

各 CLI での確認は、yomiyasu をプロジェクト側に置いていない作業ディレクトリから行う。次に挙げるのは PR の確認で実際に使えた方法である。

- **Claude Code:** `claude -p '…' --output-format stream-json --verbose` の `system`/`init` イベントの `skills` と
  `slash_commands` に `yomiyasu` が 1 つだけ出ることを確かめる（プラグイン由来の `yomiyasu:yomiyasu` は無い）。
  明示の呼び出しは、依頼の文に「yomiyasu スキルを使って」と書いて推敲を頼み、`Skill` ツールでの読み込みと付属の検査の実行、
  作業ディレクトリの `.yomiyasu/runs/<実行ID>/` の記録を確かめる。
- **Devin:** `devin skills list` に `/yomiyasu [user,model] (~/.agents/skills/yomiyasu)` が 1 つだけ出ること、
  `devin skills show yomiyasu` の Base directory が `~/.agents/skills/yomiyasu` であることを確かめる。明示の呼び出しは
  `devin -p '…' --permission-mode dangerous --respect-workspace-trust false` で、出力の SKILL.md の読み込みと検査の実行、
  `.yomiyasu/runs/<実行ID>/` の記録を確かめる。
- **Codex:** 一覧の専用のコマンドは使っていない（実体は共通の配置先の 1 か所だけ）。
  `codex exec --json --skip-git-repo-check --dangerously-bypass-approvals-and-sandbox '…'` で明示に呼び出し、
  ログの `~/.agents/skills/yomiyasu/SKILL.md` の読み込みと `yomiyasu_check.py` の実行、`.yomiyasu/runs/<実行ID>/` の記録を確かめる。
- **pi:** 一覧の専用のコマンドは使っていない。`pi -p --mode json --no-session '…'`（provider と model は環境の設定に従う）で
  明示に呼び出し、ログの SKILL.md の読み込みと検査の実行、`.yomiyasu/runs/<実行ID>/` の記録を確かめる。
- **Cursor:** 未確認。このコンテナでは `agent -p` が `Authentication required. Please run 'agent login' first` で止まる
  （ログインは人の操作）。ログインした後の確認の候補は、`agent -p` で明示に呼び出し、作業ディレクトリの `.yomiyasu/runs/` の
  記録を見ること（未確認）。

付属の検査は `python3` と `uv run --no-project python` のどちらでも実行できる。

```bash
python3 ~/.agents/skills/yomiyasu/scripts/yomiyasu_check.py run --source 原文.md --final 最終稿.md
python3 ~/.agents/skills/yomiyasu/scripts/yomiyasu_check.py verify --final 最終稿.md
uv run --no-project python ~/.agents/skills/yomiyasu/scripts/yomiyasu_check.py run --source 原文.md --final 最終稿.md
uv run --no-project python ~/.agents/skills/yomiyasu/scripts/yomiyasu_check.py verify --final 最終稿.md
```

実行の記録は状態フォルダ（既定は git の最上位、git の外では作業ディレクトリの `.yomiyasu/`）の `runs/<実行ID>/` に残る。
検査を実行できたことと、推敲が意味を保っていることは別である。

### 手での更新とシェルへの反映

- 手での更新は `user-skills install-yomiyasu`、または zsh の `update`（ほかのツールの更新の最後に yomiyasu を更新する）。
- 更新の有無だけを確認するなら `npx -y skills@latest check yomiyasu -g` を使う。更新があると終了コード 1 を返すが、
  導入の失敗ではない（確認だけで、導入はしない）。
- 更新した `update()` を使うには Rebuild が必要である。Rebuild しない場合は、次の順に行う。
  1. ワークスペースの root で `install -m 0755 .devcontainer/user-skills.py ~/.local/bin/user-skills` を実行して
     helper を置く。これが無いと `update()` は `~/.local/bin/user-skills` が無くて失敗する。
  2. `~/.zshrc` の `update()` の定義を最新の `.devcontainer/zshrc.txt` の内容に置き換え、新しいシェルを開く。

  `~/.agents` の bind mount は Rebuild するまで効かない。それまではコンテナの中の `~/.agents` に入る。

### プラグインから移る手順

プラグイン `yomiyasu@yomiyasu` を手で入れた環境では、次で外す。

```bash
claude plugin uninstall yomiyasu@yomiyasu
claude plugin marketplace remove yomiyasu   # マーケットプレイスも消す場合
```

呼び方は、プラグインの `yomiyasu:yomiyasu` から、ユーザーレベルスキルの `/yomiyasu`、または依頼の文に「yomiyasu で」と書く
呼び方に変わる。`install-yomiyasu` はプラグインが残っていれば警告を出すだけで、自動では外さない（終了コードも変えない）。

### 失敗したときの再実行

失敗のメッセージには取得元・失敗した処理・対象のパス・再実行の方法が出る。yomiyasu は `user-skills install-yomiyasu`、
セットアップの herdr・find-skills は `bash .devcontainer/install_beforehand.bash` で再実行する。

- **同名のパスで止まったとき:** 事前確認は、実体 `~/.agents/skills/<NAME>` が symlink やファイルのとき、導入記録の
  `skills.<NAME>.source` が導入元と違うとき、`~/.claude/skills/<NAME>` が実ディレクトリ・ファイル・別の場所へのリンクのときに、
  上書きせずに止まる。対象のパスの中身を確かめ、管理元を確かめられないものは skills の配置先の外へ退かしてから再実行する。
  例として実体を退かすには次を使う。

  ```bash
  mv ~/.agents/skills/yomiyasu ~/.agents/yomiyasu.moved-away
  ```

- **導入記録が読めないとき:** `~/.agents/.skill-lock.json` が symlink だったり通常のファイルでなかったりすると、事前確認で
  止まる（herdr・find-skills の `guard` も同じ）。`ls -l ~/.agents/.skill-lock.json` と `readlink` でリンク先を確かめ、
  通常のファイルにしてから再実行する。JSON として読めない・`skills` が object でないときも止まる。CLI がほかのスキルの記録を
  空として書き戻すのを防ぐためである。中身を手で確かめ、必要なら退かしてから再実行する。
- **記録が消えたと止まったとき:** CLI が元の記録を引き継げなかった（ほかのスキルの記録が消えた・変わった）とき、実行中に共有の
  記録が変わっていたときは、共有の記録を変えずに止まる。記録が失われた可能性があるため、ホスト側の導入済みスキルと記録の中身を
  手で確かめる。消えた記録は、そのスキルの `skills add` を再実行するなどして手で戻す。
- **途中の失敗からの再実行:** skills CLI が途中で失敗しても、CLI が書いた記録はほかのスキルの記録が保たれていれば共有の記録に
  反映される（実体と記録の食い違いを防ぐ）。通常の再実行で最新を取り直せる。実体だけ残って記録が無いなど管理元を確かめられない
  状態は、事前確認がパスと手での確認・復旧の方法を案内して止まる。記録の自動書き換え・ロールバックはしない。

### 独自の語や指示の置き場所

独自の語（直さない語・見直す語）や指示は、インストール先 `~/.agents/skills/yomiyasu` の中に置かない。インストール先は更新のたびに
置き換わるためである。上流が案内するスキルの外で管理する。

- 作業フォルダの git の最上位（git の外では作業フォルダ）の `.yomiyasu-words/`（`allow.txt`・`flag.txt`・`flag-patterns.txt`）。
- `AGENTS.md` など、エージェントが読む指示ファイル。

## Modern Web Guidance のユーザーレベル導入（#921）

[Modern Web Guidance](https://github.com/GoogleChrome/modern-web-guidance) は、モダンな Web プラットフォームのベストプラクティスをエージェントに渡すスキル（`modern-web-guidance`）である。
herdr・find-skills・yomiyasu と並ぶ共有スキルで、Claude Code・pi・Codex・Cursor・Devin の 5 つの CLI からユーザーレベルで使い、プロジェクト単位には入れない。
上流のリポジトリにある `chrome-extensions` は入れない。

### 導入と配置

セットアップ（`install_beforehand.bash`）が、yomiyasu の導入に続けて `user-skills install-modern-web-guidance` を実行する。実行されるコマンドは次のとおりである。

```bash
npx -y skills@latest add GoogleChrome/modern-web-guidance --skill modern-web-guidance -g -y -a pi -a codex -a cursor -a claude-code --json
```

- 実体は共通の配置先 `~/.agents/skills/modern-web-guidance` の 1 か所だけに置く。
- Claude Code 向けには `~/.claude/skills/modern-web-guidance` から実体への相対リンクを張る。
- pi・Codex・Cursor・Devin は共通の配置先 `~/.agents/skills` を直接読む。Devin も同じ配置先から読むため、導入コマンドに `-a devin` は付けない。
- 事前確認・導入記録（`~/.agents/.skill-lock.json`）の保護・事後確認は、yomiyasu と同じ処理を通る。事後確認では、実体の `SKILL.md` と `guides/`
  （在って中身があること）、Claude Code 向けが相対リンクであることを確かめる。
- `npx skills add` が失敗したときと、配置が一部でも欠けたときは、セットアップが非 0 で止まる。失敗のメッセージの読み方と、同名のパスや導入記録で止まったときの対処は、
  yomiyasu の「失敗したときの再実行」と同じである（再実行は `user-skills install-modern-web-guidance`）。
- `~/.agents` のホストとの共有と、配置先を通常の HOME に固定すること（`CLAUDE_CONFIG_DIR`・`CODEX_HOME` を設定した環境は対象外）も、yomiyasu と同じである。

### 確認の方法

実体とリンク・導入記録・実行時の動作は次で確かめる。

```bash
ls -ld ~/.agents/skills/modern-web-guidance ~/.claude/skills/modern-web-guidance
readlink ~/.claude/skills/modern-web-guidance
ls ~/.agents/skills/modern-web-guidance
jq -r '.skills["modern-web-guidance"].source, .skills["modern-web-guidance"].commit' ~/.agents/.skill-lock.json
git ls-remote https://github.com/GoogleChrome/modern-web-guidance.git HEAD
npx -y modern-web-guidance@latest search "css nesting"
```

実体は symlink でない実ディレクトリで `SKILL.md` と `guides/` があること、Claude Code 向けは実体への相対リンクであること、導入記録の `source` が
`GoogleChrome/modern-web-guidance` であることを確かめる。再実行（`user-skills install-modern-web-guidance`）の後は、導入記録の `commit` が
上流の最新（`git ls-remote` の HEAD）と一致することも確かめる。最後の `npx … search` は、実行時にスキルが使うコマンドで、案内の一覧（JSON）が返れば動作している。

各 CLI での確認は、スキルをプロジェクト側に置いていない作業ディレクトリから行う。次に挙げるのは、実機で実際に使えた方法である。

- **Claude Code:** `claude -p '…' --output-format stream-json --verbose` の `system`/`init` イベントの `skills` と
  `slash_commands` に `modern-web-guidance` が 1 つだけ出ることを確かめる。
- **Devin:** `devin skills list` に `/modern-web-guidance [user,model] (~/.agents/skills/modern-web-guidance)` が 1 つだけ出ることを確かめる。
- **Codex:** 一覧の専用のコマンドは使っていない。`codex exec --skip-git-repo-check '…'` で、ツールを使わずに名前に `modern-web` を含むスキルの名前と
  パスを答えさせ、`~/.agents/skills/modern-web-guidance/SKILL.md` の 1 件だけが返ることを確かめる。
- **pi:** 一覧の専用のコマンドは使っていない。`pi -p --no-session '…'` で Codex と同じ問いをし、
  `~/.agents/skills/modern-web-guidance/SKILL.md` の 1 件だけが返ることを確かめる。
- **Cursor:** 一覧の専用のコマンドは使っていない。`agent -p --trust '…'` で同じ問いをし、1 件だけが返ることを確かめる。
  パスは `~/.claude/skills/modern-web-guidance/SKILL.md` と出るが、共通の実体への相対リンクなので同じ実体である。
  `--trust` が無いと、作業ディレクトリの信頼の確認で止まる。

### 更新

- Rebuild（セットアップの再実行）のたびに、上流の既定ブランチの最新を取り直す。導入済みの `modern-web-guidance` がある状態でも飛ばさず、取り直す。
- 版は固定しない。上流のタグ・commit や skills CLI の版は指定しない。
- 手での更新は `user-skills install-modern-web-guidance`。zsh の `update` には含めない。
- Rebuild していない既存の環境では、`~/.local/bin/user-skills` が古くこのサブコマンドが無い。ワークスペースの root で
  `install -m 0755 .devcontainer/user-skills.py ~/.local/bin/user-skills` を実行してから使う。

### 実行時の前提

スキルは実行時に `npx -y modern-web-guidance@latest search`・`retrieve` で案内を取得する。このため、外向きのネットワークと Node.js が要る。
sandbox でネットワークを閉じる CLI では、スキルが承認を求める。このワークスペースの sandbox・権限の設定は変えない。

上流の `SKILL.md` が実行時のコマンドに書く `--skill-version <値>` は、上流のスキル本体が持つ値である。このリポジトリでは固定も書き換えもしない。
Rebuild でスキルを取り直すと、一緒に新しくなる。

### プラグインと併用しない

上流は Claude Code・Codex・Cursor などのプラグイン（`/plugin install modern-web-guidance@googlechrome` など）も配っているが、使わない。
併用すると同じスキルが 2 つ並ぶ。プラグインを入れた場合は、プラグインのほうを外す。`install-modern-web-guidance` は、yomiyasu と違い、
プラグインが残っていても警告を出さず、自動でも外さない。

## gomi（ゴミ箱付きの削除）（#922）

Dev Container では `install_beforehand.bash` が `gomi` を `~/.local/bin/gomi` に導入する。
エージェントは AGENTS.md「一時ファイル・ディレクトリの削除」に従い、`rm` の代わりに `gomi` を使う。
`gomi` はゴミ箱の中身・設定・ログを HOME に書くため、自分で `mktemp -d` で作った一時ディレクトリの後片付けには使わず、agent-runner が起動した担当など書き込みの範囲を指示された担当も使わない。

- **版の更新:** コンテナの作成・リビルドと `bash .devcontainer/install-gomi.bash` の実行時に GitHub の最新正式リリースを取得する。同じリリースの `gomi_<版>_checksums.txt` と照合してから Linux x86_64 アーカイブを展開する。取得・照合に失敗すると導入は停止する。
- **ゴミ箱の場所:** `~/.local/share/Trash` はコンテナ内にあり、コンテナを再構築すると消える。`/workspaces/agent-workspace` はゴミ箱とは別のデバイスにあるため、ワークスペース内のファイルはゴミ箱にコピーしてから元を削除する。大きなディレクトリを移すと時間とディスク容量を使う。
- **`rm` との違い:** `-i` を付けても確認は表示されず、`-r` を付けなくてもディレクトリを中身ごと移す。実行前に対象のパスと、それがファイルかディレクトリかを確かめる。
- **復元:** `gomi -b` の TUI で対象を選んで戻す。TUI を使えない場合は、ゴミ箱の `info/<名前>.trashinfo` にある `Path=` の値を URL デコードして元のパスを確かめる。元のパスにファイル・ディレクトリ・リンク（壊れたリンクを含む）があれば、そこには戻さない。`gomi -b` で別名を付けるか、利用者が別の復元先を決める。元のパスに何もなければ、`mv -nT -- "<files/名前>" "<元のパス>"` の各引数に実際のパスを指定して戻す。`mv -n` は上書きを見送っても終了コード 0 を返すことがあるので、元のパスに復元された項目があり、`files/<名前>` が無くなったことを確かめてから、利用者が対応する `info/<名前>.trashinfo` を削除する。
- **ゴミ箱の掃除:** 利用者が `gomi --prune=<期間>` を実行する。削除は取り消せないので、先に `gomi --dry-run --prune=<期間>` で対象を確かめる。
- **エイリアス:** `rm` を `gomi` に置き換えるエイリアスは設定しない。`rm` の `-i` による確認や `-r` なしではディレクトリを消さない歯止めが、利用者に分からないまま外れるうえ、この方式が効くエージェントは Claude Code に限られるためである。

## Antigravity CLI（agy）（#958・#959・#960）

### 導入・認証・plugin の保持

`initialize.bash` は**ホスト側**で `mkdir -p ~/.gemini` を行う。
`devcontainer.json` はその全体をコンテナの `/home/vscode/.gemini` へ bind mount する。
認証・設定は `~/.gemini/antigravity-cli`、plugin は `~/.gemini/config/plugins` に保存される。
一部のファイルだけでなく、この親ディレクトリ全体を Rebuild 後も引き継ぐ。
認証情報をリポジトリや評価ログへコピーしない。

`install-image-clis.bash` はイメージのビルド時に [公式 bootstrap](https://antigravity.google/cli/install.sh) を
`--dir "$HOME/.local/bin"` で実行する。ビルドと postCreate の両方で `agy --version` を確認する。
Dev Container では自動導入される。コンテナ外で手動導入する場合も、ワークスペースの
root で次を実行する（Python は 3.14 以上）。一時領域は `agent_tmp.py` のガードで削除する。

```bash
(
    set -eu
    INSTALL_SESSION="$(uv run --no-project python .agents/scripts/agent_tmp.py mkdir agy-install)"
    trap 'uv run --no-project python .agents/scripts/agent_tmp.py rm "${INSTALL_SESSION:?}"' EXIT
    mkdir -p "$HOME/.gemini" "$HOME/.local/bin"
    curl -fsSL https://antigravity.google/cli/install.sh -o "$INSTALL_SESSION/install.sh"
    bash "$INSTALL_SESSION/install.sh" --dir "$HOME/.local/bin" </dev/null
    "$HOME/.local/bin/agy" --version
)
```

`~/.local/bin` を PATH に含める。初回は**利用者が**通常のターミナルで `agy` を起動し、
サインインを完了して終了する。下の6モデルすべての実機評価は **Google AI Ultra** を前提とする。
契約・プランの変更やサインインをエージェントに代行させない。契約の前提を満たすことと、
そのアカウントで各モデルが実際に提供されることは別である。

セットアップは `agy models` で認証を確認する。exit 1 かつ CLI の明示的な未サインイン診断の
場合だけ、警告して superpowers plugin 導入を skip する。timeout・通信障害・未知の診断などは
未認証と決めつけず、セットアップ失敗にする。認証前に plugin 操作はしない。
サインイン後に plugin 導入だけを再試行するには、root の Bash で次を実行する。
既存の superpowers は **disabled のものも含めて**保持し、未導入のときだけ非対話で追加する。
共有設定を更新する `install_beforehand.bash` 全体の再実行は不要である。

```bash
(
    set -eu
    timeout 30s agy models </dev/null
    plugins="$(timeout 30s agy plugin list --json </dev/null)"
    plugin_state="$(printf '%s' "$plugins" | uv run --no-project python -c '
import json
import sys

plugins = json.load(sys.stdin)
if not isinstance(plugins, list) or any(
    not isinstance(plugin, dict) or not isinstance(plugin.get("name"), str)
    for plugin in plugins
):
    raise SystemExit(1)
print("installed" if any(plugin["name"] == "superpowers" for plugin in plugins) else "missing")
')"
    if [ "$plugin_state" = missing ]; then
        timeout 120s agy --dangerously-skip-permissions plugin install \
            https://github.com/obra/superpowers </dev/null
    else
        printf '%s\n' '既存の superpowers（有効・無効とも）を保持します。'
    fi
)
```

### ステータスライン

`scripts/setup_agy_statusline.py` は、`~/.gemini/antigravity-cli/statusline-command.sh` を置き、
同じディレクトリの `settings.json` の `statusLine` だけを書き換える（ほかのキーは残す）。
`~/.gemini` は bind mount なので、Rebuild 後も設定は残る。別のホストで作り直したときは、
agy を終了してから、ワークスペースの root で `python3 scripts/setup_agy_statusline.py` を実行する。
settings.json が JSON として壊れているときは、何も書かずに終了コード 1 で止まる。

```text
Google AI Pro | Gemini 4 Hydrogen | effort medium | ctx 0% | -
Gemini 5h 15% (06:31) | 週間 6% (11/26(木) 18:27) | Argon 週間 0% (11/26(木) 05:04)
3p 5h 0% (07:51) | 週間 0% (11/27(金) 02:51)
```

1 行目は契約プラン・モデル・effort・コンテキスト使用率・コスト（定価からの見積もり）、
2〜3 行目は Gemini と 3p（他社モデル）の利用制限の使用率とリセット日時である。
今のモデルに関係なく両系統の枠を出す。枠の ID（`gemini-5h` など）は公式文書に無く、
agy 1.5.12 の実機で確かめたもの。ほかの ID の枠が届いたときは、4 行目に「その他」として ID のまま出す。
agy 標準のステータスラインは置き換えるので、標準の行にあるモード（auto・plan）の表示は消える。

### 登録モデル・選択値の根拠・比較値

雛形 `.devcontainer/agent-runner.toml` の6件はすべて `runtime = "agy"`、
`command = ["agy"]`、`approval = "noninteractive"` で、`HOME`・`PATH` などを引き継ぐ。
`provider` と `skill_sources` は未設定で、既存 agent・roles・workflows の割り当ては変えない。
`effort` は Neon が `xhigh`、Orchestrator が未設定、残り 4 件が `high`。adapter は `--effort` を生成せず、
表の完全な slug を `--model` へ渡し、常に `--dangerously-skip-permissions` を付ける。

| agent | model（要求 slug） | model_key（追加の比較値） | effort |
| --- | --- | --- | --- |
| `agy_gemini4-neon_xhigh` | `gemini-4-neon-xhigh` | `gemini-4-neon` | `xhigh` |
| `agy_gemini-helium_high` | `gemini-helium-high` | `gemini-helium` | `high` |
| `agy_orchestrator-argon_default` | `gemini-pro-orchestrator-g1-pro` | 未設定 | 未設定 |
| `agy_claude5-opus_high` | `claude-opus-5-5-high` | `opus` | `high` |
| `agy_claude5-sonnet_high` | `claude-sonnet-5-5-high` | `sonnet` | `high` |
| `agy_gemini4-carbon_high` | `gemini-4-carbon-high` | `gemini-4-carbon` | `high` |

`issue-to-pr` では次のように各工程の担当を個別に指定できる。使う前に上記の手順で
`agy` にサインインする。対話用の `agn` が起動するのは Neon High である。

```text
$issue-to-pr #123
--design-review agy_gemini4-neon_xhigh
--spec-review agy_gemini4-neon_xhigh
--plan-review agy_gemini4-neon_xhigh
--implement agy_gemini4-neon_xhigh
```

省略したレビューは追加されず、`--implement` の既定は `self` のまま。
旧担当 `agy_gemini4-argon_high` と `pi_google-vertex_gemini4-argon_high` は起動前に拒否される。
Neon xhigh を使う場合は、旧担当名を `agy_gemini4-neon_xhigh` に変更する。
Pi の Vertex ランチャーの移行は「Vertex AI の Gemini ランチャー」を参照。

2026-12-19 に CLI 1.6.1 の `agy models` で、Gemini Helium (High) の識別子が
`gemini-helium-high` であることを確認した。

**2026-11-13、CLI 1.5.8 の証拠:** 実 `agy models` が返した対象は Argon high・Hydrogen high・
Opus 5.5 high・Sonnet 5.5 high・Orchestrator (Argon) の5モデル。
Orchestrator は実一覧の `gemini-pro-orchestrator-g1-pro` を指定し、日本語・改行を含む
単発 stream-json 入力で `init.model` の一致、`permission_mode=always-proceed`、
`SUCCESS`、exit 0 を確認した。`gemini-pro-orchestrator-argon` へ読み替えない。

Carbon high の選択値は、[公式 headless 文書の Select a model, effort, or agent](https://antigravity.google/docs/cli/headless/#select-a-model-effort-or-agent)
の `agy models` 出力例が `Gemini 4 Carbon (High)` と `gemini-4-carbon-high` を
明示的に対応付け、その slug を `--model` に渡すよう説明していることを根拠とする
（同日取得・照合）。一方、**現アカウントの一覧には Carbon は無く、実行は未知モデルで exit 1**
だった。設定への登録は利用可能性の証明ではなく、未掲載理由をプラン不足と断定しない。
公式配布物と導入済みバイナリの一致も確認済みだが、バイナリ内の文字列だけを根拠にはしない。

提供範囲と Orchestrator の共同動作・effort 固定は [Models](https://antigravity.google/docs/models)、
Claude high の識別子と Carbon の CLI/API 系列名は [Enterprise](https://antigravity.google/docs/enterprise)、
版の情報は [CLI 1.5.8](https://github.com/google-antigravity/antigravity-cli/releases/tag/1.5.8) と
[Carbon 追加の 1.5.5](https://github.com/google-antigravity/antigravity-cli/releases/tag/1.5.5) を参照する。
上の実機観測は単発 CLI の証拠であり、6件すべての runner 評価や Rebuild 後の認証維持の合格ではない。

同一モデルの判定は `model` と、設定されていれば `model_key` の集合に共通要素があるかで行い、
`exclude_same_model_as` を明示した役割間で重複を拒否する（同じ役割では別 agent であれば並べられる）。
provider・effort は区別に使わない。Neon xhigh は比較値に `gemini-4-neon` も使う。
Claude は現在の Claude Code の `opus` / `sonnet` 別名と同一として扱う。
別名が将来も同じ世代を指す保証はないので、Claude Code の世代更新時に対応を見直す。
既存 Ollama / Alibaba wrapper も `model = "opus"` / `"sonnet"` を使うため、
`exclude_same_model_as` を指定した役割間では実際の接続先が異なっても保守的な重複拒否が及ぶ。既存 agent の比較値は変更しない。
Orchestrator は Argon と Hydrogen の共同動作で、Argon 単体とは別モデル扱いである。
これは別モデルへの自動 fallback を意味しない。

設定は雛形（または `--template` に渡した設定）だけから読み、**雛形 < `--assign`** の順で
上書きする。雛形 `.devcontainer/agent-runner.toml` の確認は、ワークスペース root で次のとおり。

```bash
uv sync --project tools/devenv --locked
uv run --project tools/devenv --no-sync python -m tools.agent_runner \
    --template .devcontainer/agent-runner.toml check
uv run --project tools/devenv --no-sync python -m tools.agent_runner \
    --template .devcontainer/agent-runner.toml list
```

### agy の利用範囲

pr-review の helper は runtime `agy` に対応している（#971）。agy agent は PR レビュー
（workflow `review` の `inspect`。PR 修正ループからの割り当ても含む）と、
review-fix-planning の外部 `self-review` に割り当てられる。条件は次のとおり。

- 担当は明示モデルで起動する（雛形の6件は `model` 設定済み）。prepare は `--request` が必須で、
  model と会話 ID は同じ attempt の stdout 先頭 `init`（`init.model` と top-level `conversation_id`）から
  helper が観測する。`--model-name` は通常省略し、明示する場合は観測値と一致しなければ拒否される。
  呼び出しの手順は `.agents/skills/pr-review/references/noninteractive.md` を参照する。
- 受け入れの前に必須の照合がある。loop の `verify_reviewer` と外部 self-review の `run_roles.py`（caller 返却前）が、
  runner の成功・停止・exit 0 と、同じ attempt の観測・成果の帰属を照合する。不一致・観測欠落は工程を止め、
  保存済み Markdown・findings は書き換え・自動削除しない。
- 保存済み agy 成果の再利用は、同じ成果を指す実行記録の `runner` 欄に停止確認済みの成功観測があり、
  model/session が一致することを要求する。未照合の成果は、再利用でも `--fresh-review` の全件収集でも工程を止める。
- `inspect` と外部 `self-review` は、一次担当・fallback（`self` の後ろも含む）について、
  起動・予約の前に pr-review の prepare 対応を検査する。Muse Code の指定方法は
  [Muse Code の agent-runner 担当](#agent-runner-の担当)を参照する。
  codex の read-only 拒否（「レビュアーの選び方」を参照）は独立して維持される。

既定の割り当て・fix-check の対応範囲・汎用 runner での利用は変えない。
6件の agy agent は、汎用 runner での単発利用・評価にも使える。
以下の独立した `agy-eval` workflow はそのための手順であり、PR レビューの経路とは別に評価する。

### 単発利用・6件各1回の評価

以下は**利用者が実機評価するとき**の手順で、課金され得る。上のサインイン後、
ワークスペース root の同じ Bash セッションで順に実行する。既定の `review` は
`after_run` フックで PR レビュー記録を処理するため流用せず、雛形の写しに独立した workflow と role を
足した設定ファイルを作る。`fallback = []`、`writes = false`、期限180秒で1件ずつ起動する。
未提供・認証不足・観測欠落は未達として記録し、別 slug や別 agent で代替しない。

```bash
SESSION="$(uv run --no-project python .agents/scripts/agent_tmp.py mkdir agy-eval)"
printf '評価保存先: %s\n' "$SESSION"
REPOSITORY="$(git rev-parse --show-toplevel)"
cat > "${SESSION:?}/prompt.txt" <<'PROMPT'
日本語と改行を含む入力の確認です。
ファイル変更やコマンド実行はせず、「受信しました」と一行で答えてください。
PROMPT
cat .devcontainer/agent-runner.toml > "$SESSION/eval.toml"
cat >> "$SESSION/eval.toml" <<'TOML'

[roles.agy-eval]
skills = []
writes = false
deadline_seconds = 180
result_shape = "text"

[workflows.agy-eval.assignments.agy-eval]
agents = ["agy_gemini4-neon_xhigh"]
fallback = []
TOML
uv run --project tools/devenv --no-sync python -m tools.agent_runner \
    --template "$SESSION/eval.toml" check

run_agy_eval() {
    local agent="$1" label="$2" output run_exit
    output="${SESSION:?}/$label-$agent"
    # output は未作成の新しいパス。失敗した run も上書きしない。
    if uv run --project tools/devenv --no-sync python -m tools.agent_runner \
        --template "$SESSION/eval.toml" \
        run --workflow agy-eval --repository "$REPOSITORY" --revision HEAD \
        --prompt-file "$SESSION/prompt.txt" --concurrency 1 --output-dir "$output" \
        --assign "agy-eval=$agent"; then
        run_exit=0
    else
        run_exit=$?
    fi
    printf '%s\n' "$run_exit" > "$SESSION/$label-$agent.cli-exit"
    uv run --project tools/devenv --no-sync python - "$agent" "$output/result.json" "$run_exit" <<'PY'
import json
import sys
import tomllib
from pathlib import Path

agent, result_path, run_exit = sys.argv[1:]
with open(".devcontainer/agent-runner.toml", "rb") as stream:
    expected = tomllib.load(stream)["agents"][agent]["model"]
try:
    batch = json.loads(Path(result_path).read_text(encoding="utf-8"))
    [result] = batch["results"]
    [attempt] = result["attempts"]
    observed = attempt["identity"]["model"]
    ok = (
        run_exit == "0" and batch["state"] == result["state"] == attempt["state"] == "success"
        and not batch["outside_changes"]
        and result["requested_agent"] == result["actual_agent"] == attempt["agent_id"] == agent
        and attempt["exit_code"] == 0 and attempt["stop_confirmed"] is True
        and observed == expected
    )
    print(json.dumps({"agent": agent, "evaluation": "met" if ok else "unmet",
                      "runner_exit": int(run_exit), "state": attempt["state"],
                      "exit_code": attempt["exit_code"], "stop_confirmed": attempt["stop_confirmed"],
                      "requested_model": expected, "identity.model": observed}, ensure_ascii=False))
except (OSError, ValueError, KeyError, TypeError):
    ok = False
    print(json.dumps({"agent": agent, "evaluation": "unmet", "reason": "観測欠落・不正な結果"},
                     ensure_ascii=False))
sys.exit(0 if ok else 1)
PY
}

# 単発利用。失敗時は未達とし、別モデルで再試行しない。
if run_agy_eval agy_gemini4-neon_xhigh single; then :; else printf '%s\n' '単発評価: 未達'; fi

# 6件評価。単発とは別の新規 output-dir で各 agent を1回だけ選ぶ。
for agent in \
    agy_gemini4-neon_xhigh \
    agy_gemini-helium_high \
    agy_orchestrator-argon_default \
    agy_claude5-opus_high \
    agy_claude5-sonnet_high \
    agy_gemini4-carbon_high
do
    if run_agy_eval "$agent" catalog; then :; else printf '未達: %s\n' "$agent"; fi
done
```

各新規 output-dir の `result.json` で `state`、CLI と attempt の exit code、
`stop_confirmed`、要求 slug と `identity.model` の完全一致を確認する。
上の判定は失敗時も6件を続け、未達を表示する。最後のシェル終了コードだけで全件成功と判断しない。
結果・実際の CLI 版・日時・未達理由を記録し、再評価は新しい `SESSION` で行う。
今回の登録作業の完了条件と、実機評価で6件すべてが成功する条件は分けて扱う。

### Rebuild 後の認証維持と再評価・後片付け

1. **サインイン済みの状態で**上の評価結果と SESSION の絶対パスを控えて、利用者が
   **Dev Containers: Rebuild Container** を実行する。実 Rebuild は登録作業では未評価である。
2. Rebuild 後は**再サインインせず** `command -v agy`、`agy --version`、`agy models` を実行する。
   再認証が必要なら認証維持は未達と記録する。再サインインしてからの成功を認証維持の合格に数えない。
3. 認証を維持したまま、上の check/list、単発利用、6件評価のブロックを新しい Bash セッションで
   再実行する（新しい SESSION・config・output-dir）。同じ6 slug の runner/headless 成功を
   同じ判定で確認し、Rebuild 前後を区別して記録する。未提供や失敗は未達のまま残す。
4. 記録が不要になったら、`result.json` の各 attempt の `work_dir` と `git worktree list` を照合する。
   対象プロセスの停止・所有・未保存の成果物が無いことを確かめ、**自分の評価が作った worktree だけ**を
   `git worktree remove -- <確認したwork_dirの絶対パス>` で個別に削除する（force や一括 prune はしない）。
   拒否されたものは残して絶対パスを報告する。全登録の削除を確認してから、作成時に控えた SESSION を
   そのまま指定し、`uv run --no-project python .agents/scripts/agent_tmp.py rm "${SESSION:?}"` で
   一時領域を削除する。Rebuild 前の SESSION も同じ手順で扱い、手書きの `rm -rf` は使わない。

観測と制約の詳細は [agy runtime](../tools/agent_runner/runtimes/agy.rst) を参照する。
各 run の `identity.provider` / `effort` / `cli_version` は観測できず null、`skill_versions` は空 map。
`skill_sources` 未設定は CLI の native skill 探索に任せるが、読込みの完了・版は証明しない。
`writes = false` は指示であり、読み取り専用 sandbox の保証ではない。

## Muse Code（#1504）

### 導入

Dev Container のイメージをビルドするときに [公式インストーラー](https://dev.meta.ai/install.sh) で
`~/.local/bin/muse` と本体を入れる。ビルド中はログインを開始しない。postCreate は
`MUSE_NO_AUTO_UPDATE=1` を付けて `muse --version` を実行し、本体の取得を始めずに起動を確認する。

### 初回のサインインと認証の確認

初回は利用者が端末で `muse` を対話起動するか、`muse login` を実行し、ブラウザでサインインする。
Muse の認証は、環境変数 `META_API_KEY`、保存済みの API キー、ブラウザ認証の順で優先される。
`musew`・`musee` と agent-runner の Muse 担当は子に `META_API_KEY` を渡さないが、
保存済みの API キーがあればブラウザ認証より優先される。

モデルを実行する前に、`env -u META_API_KEY muse usage` でサブスクリプションのプラン名と利用枠を確認する。
意図したプランを確認できなければ実行せず、認証を見直す。設定・認証ファイルは中身を表示せず、
`ls -l ~/.config/muse` でファイルの有無だけを確認する。セットアップは親シェルの `META_API_KEY` や
保存済みの資格情報を変更・削除しない。

### 更新

zsh の `update` は公式インストーラをログインなしで再実行し、`muse --version` で確かめる。
Muse のランチャー自体もバックグラウンドで更新を確認する。

### 状態の保持

ホストの `initialize.bash` が `~/.config/muse` を用意し、コンテナに bind mount する。
このディレクトリの `settings.json` や `auth.json` などは Rebuild 後も残る。
履歴・セッション・キャッシュのある `~/.local/share/muse` は mount しないので、Rebuild 後は引き継がない。
`XDG_CONFIG_HOME` を変更している場合は、Muse が使う設定パスに mount を合わせる必要がある。
Rebuild 後は再サインインする前に `ls -l ~/.config/muse` と `env -u META_API_KEY muse usage` で
ファイルの有無と利用枠を確かめる。初回作成と Rebuild を越えた保持の実機確認は #1505 で行う。

### ランチャー

zsh の `musew` は Wonder 1.0（`muse-wonder-1.0`）、`musee` は Ember 1.1（`muse-ember-1.1`）を
対話起動する。両方とも `--contributor-mode on --yolo` を付け、`META_API_KEY` は子の環境からだけ除く。

### agent-runner の担当

`.devcontainer/agent-runner.toml` の Muse の担当は effort を指定した 3 件
（`muse_wonder1_xhigh`・`muse_ember1_xhigh`・`muse_ember1_max`）で、既定の役割には
割り当てていない。effort は adapter が `--reasoning-effort` で渡す。PR レビュー修正ループでは、たとえば
`--assign inspect=muse_wonder1_xhigh --assign self-review=muse_ember1_xhigh` で指定する。
fallback に使う場合は、雛形の対応する `assignments.inspect` または `assignments.self-review` の
`fallback` に担当 ID を指定する。一時的な構成はその設定を含む雛形を `--template` に渡す。

3 担当ともブラウザでのサインインを前提とし、`--contributor-mode on --yolo` で非対話起動する。
レビューの準備では現在の試行の `--request` を渡し、モデル名は通常省略する。
同じ試行の開始時に得たモデル・セッションを、停止後に runner が記録した識別情報と照合する。
`inspect`、外部 `self-review`、`fix-check` は一次担当と fallback に指定できる。
`implement`、`design-review`、`spec-review`、`plan-review` は、effort を指定しない以前の担当で実機の割り当て・起動・結果の受け取りを確認した。
effort を指定した 3 担当は、`inspect` の役割で起動と結果の受け取りを確認した。
観測の詳細は [Muse の実行記録](../tools/agent_runner/runtimes/muse.rst)を参照する。

### Contributor mode と `--yolo`

Contributor mode は、送信した内容をモデルの学習に使うことを認める代わりに、利用枠を増やす設定である。
課金経路は Contributor mode ではなく認証で決まる。

`--yolo` を付けると、Muse は操作の承認を求めず、sandbox を無効にし、その実行のワークスペースを信頼する。
この Dev Container はホストネットワークを使い、GitHub CLI と gcloud の認証ディレクトリを bind mount している。
信頼できるワークスペースでのみ起動する。runner の `role.writes`（`writes = false`）は担当への指示であり、
OS レベルの書き込み禁止を保証しない。

## CA 信頼ストアの確認（#815）

イメージのビルドでは、CLI の取得直前に `ca-certificates` を更新する。更新に失敗した場合は
CLI の取得へ進む前にビルドが止まる。

`install_beforehand.bash` は基本パッケージの導入で `ca-certificates` を明示して入れ、イメージ同梱の古い版をその時点の candidate へ上げる。イメージ作成時の版が残ると、配布元が後から信頼を外したルート CA を信頼し続ける。#815 では、秘密鍵が侵害された eMudhra の中間 CA のチェーンがつながる `emSign_ECC_Root_CA_-_G3` が該当し、`20260816ubuntu0.26.04.1` 以降の `ca-certificates` で外れた。

再ビルドしたコンテナと進行中のコンテナで、信頼ストアが修正版かを次の手順で確かめる。進行中のコンテナは `sudo apt update` でパッケージ一覧を取り直してから、`sudo apt install --only-upgrade ca-certificates` で更新する。`apt install` は一覧を取り直さないので、一覧が修正版の公開より古いと、終了コード 0 で `is already the newest version` と表示したまま版が上がらない。bwrap の sandbox の中で動くシェル（Pi など）は `no new privileges` が立っていて `sudo` を実行できないので、その場合は人が端末から実行する。更新後も `Verify return code` が `0 (ok)` のままなら、`apt-cache policy ca-certificates` の `Candidate` が修正版（`20260816ubuntu0.26.04.1` 以降）かを確かめる。`Candidate` が修正版より古いときは修正版がまだ配布されていないので、`ca-certificates` の更新では直らない。

判定には、侵害された中間 CA のチェーンで署名された検証用ホストを使う。修正後は `dv-g3b-emudhra` と `dv-g3b-noct-emudhra` がどちらも `Verify return code: 20 (unable to get local issuer certificate)` になり、`curl` は証明書エラー（rc=60）、Python は `CERTIFICATE_VERIFY_FAILED`（`urllib.error.URLError` が包む `SSLCertVerificationError`）、`git ls-remote` は TLS のエラーで失敗する。`dv-g3b-aaa-*` のホストは修正前でも証明書エラーで失敗するので、判定に使わない。

```bash
for h in dv-g3b-emudhra dv-g3b-noct-emudhra; do
  echo "== $h"
  echo | openssl s_client -connect "$h.we-have-a-problem.com:443" \
    -servername "$h.we-have-a-problem.com" \
    -CAfile /etc/ssl/certs/ca-certificates.crt -verify_return_error 2>&1 |
    grep 'Verify return code'
done

curl -sS -o /dev/null -w '%{http_code}\n' https://dv-g3b-noct-emudhra.we-have-a-problem.com/
python3 -c 'import urllib.request; urllib.request.urlopen("https://dv-g3b-noct-emudhra.we-have-a-problem.com/", timeout=10)'
git ls-remote https://dv-g3b-noct-emudhra.we-have-a-problem.com/
```

`0 (ok)` と HTTP 200 が返る状態は、侵害された中間 CA を信頼している状態である。確認サイト（`https://emudhra.we-have-a-problem.com/`）の健全なページに出る ✅ は、検証用ホストに「接続できなかった」ことだけを意味する。信頼ストアが拒否したのか、ネットワークや別のエラーで失敗したのかを区別しないので、判定には使わない。

OS の信頼ストアを上げても、同梱のバンドルを使うクライアントは直らない。Playwright の Chromium は Chromium 同梱の信頼ストアと失効情報を使う。各プロジェクトの `certifi` と Playwright の追従は、それぞれのリポジトリの Issue で扱う。

## Context7 CLI（ctx7）（#725）

Context7 のドキュメントの取得は、`ctx7` CLI と `find-docs` スキル（`.agents/skills/find-docs`）で行う。Pi・Claude Code・Codex は同じ `find-docs` を読む。Context7 の MCP Server と Pi の Context7 拡張（`npm:@upstash/context7-pi`）は、このワークスペースでは使わない。2026-10-18 に usaturn/xrift-poc の Dev Container で、npx で起動する Context7 の MCP Server が `~/.npm/_npx` の壊れた展開物（`safer-buffer` の `MODULE_NOT_FOUND`）で Pi・Claude Code とも起動できなくなった。このワークスペースも同じ起動方法に頼っていたので、npx と MCP Server の起動に依存しない形にした（usaturn/xrift-poc#49 と同じ方針）。

### 導入

- `install_beforehand.bash` は、`npm install -g ctx7@latest` で npm の latest を入れ、`command -v ctx7` と `ctx7 --version` が成功することを確かめる。導入の失敗・PATH に無い・`ctx7 --version` の失敗は、セットアップの失敗として止まる（#813）
- 入れた版は、セットアップ（`postCreateCommand`）の出力に `[install_beforehand] Installed ctx7 <版>` の 1 行で残る
- 再ビルドのたびに、その時点の npm の latest が入る。入る版はビルドの時点で変わるので、ビルドの再現性は下がる。問題が出たときは、上の行でどの版が入ったかを確かめる
- 実体は npm のグローバルの `node_modules` の下に入る。`~/.npm/_npx` の一時展開物は使わない
- `ctx7 setup` は実行しない。`ctx7 setup` は、`~/.claude`・`~/.claude.json`・`~/.codex/config.toml`・`~/.codex/AGENTS.md`・`~/.agents/skills` などに MCP 設定やスキルを書き込む（ctx7 0.8.0 で確認）。その多くはホストから bind mount した共有の場所で、ホストや他のコンテナにも影響する。生成されるスキルは `find-docs` とも重複する
- zsh の `update` でも最新版に更新する（下の「更新」）

#725 より前に作ったコンテナには `ctx7` が無い。Rebuild Container するか、次を実行して入れる。

```bash
npm install -g ctx7@latest
```

### 更新

zsh の `update` を実行するか Rebuild Container すると、npm の latest に上がる。どちらも `npm install -g ctx7@latest` を実行する。版を変える PR は要らない。

`ctx7` は新しい版があると、対話的な端末で `Update available` と表示し、`npm install -g ctx7@latest` を勧める。利用者は `update` で上げてよい。エージェントはこの案内に従わず、自分では更新しない（`find-docs`）。作業の途中でほかのセッションと共有するグローバルの `node_modules` を書き換えないためである。

新しい版では、`find-docs` が前提にしている `ctx7` の出力（`ctx7 library` の一覧、`⚠ Library has been redirected` の文言、quota のメッセージ）が変わることがある。更新の後は下の「動作確認」を通し、変わっていたら `find-docs`（`.agents/skills/find-docs/SKILL.md`）を直す。

### MCP と Pi の拡張からの移行

リポジトリの設定から、次を外した。

- `.mcp.json`（Claude Code）と `.pi/mcp.json`（Pi）の `context7`。`google-dev-knowledge` は残す
- `.claude/settings.local.json` の `enabledMcpjsonServers`（`context7` だけだった）。`enableAllProjectMcpServers: true` は `google-dev-knowledge` のために残す
- `install_beforehand.bash` が導入する Pi の拡張の一覧の `npm:@upstash/context7-pi`

リポジトリの外の Context7 の設定は、セットアップでは変えない。外すかどうかは利用者が決める。

| 設定 | 場所 | 外し方 |
|---|---|---|
| Codex の MCP | `~/.codex/config.toml` の `mcp_servers.context7` | その表を消す（2026-10-18 に削除済み） |
| Claude Code のユーザースコープの MCP | `~/.claude.json` の `mcpServers` | `claude mcp remove context7 -s user` |
| claude.ai の Context7 コネクタ（`mcp__claude_ai_Context7__*`） | claude.ai のアカウントの設定 | claude.ai のコネクタの設定で外す。アカウント単位の設定で、他のプロジェクトにも効く |
| Pi の Context7 拡張 | 共有の `~/.pi/agent/settings.json` | 外さない（次の節） |

### Pi の Context7 拡張をプロジェクト単位で止める

`npm:@upstash/context7-pi` は、`~/.pi` を共有するほかのリポジトリのセットアップ（2026-10-18 時点で usaturn/xrift-poc・usaturn/create-reso-world）が入れ続ける。`pi remove` で消すと、まだ移行していないリポジトリの Pi からも Context7 が外れ、そのリポジトリの次のセットアップでまた入る。このワークスペースでは共有の `~/.pi` を変えず、`.pi/settings.json` の `packages` に次の項目を置いて、プロジェクト単位で読み込みを止める。

```json
{
  "source": "npm:@upstash/context7-pi",
  "autoload": false,
  "extensions": ["!**"],
  "skills": ["!**"],
  "prompts": ["!**"],
  "themes": ["!**"]
}
```

- `autoload: false` を付けた project の項目は、ユーザー設定の同じパッケージに対する差分として働く（Pi 同梱の `docs/packages.md` の「Understand scope and identity」）。`"!**"` で、拡張（`resolve-library-id`・`query-docs` のツール）、スキル（`context7-docs`）、プロンプト（`/c7-docs`）を読み込まない
- 空配列（`"extensions": []` など）では止まらない。Pi 1.3.0 は差分の空配列を「変更なし」として扱い、ユーザー設定のとおりにすべて読み込む（2026-10-18 に確認）
- project の設定なので、`+builtin:mcp` と同じく project trust を前提とする
- Pi は、次のときに project の `.pi/npm` に context7-pi を導入する（読み込みはしない）。どちらも project の設定を読むとき（trust 済みの checkout とその下の worktree、または `--approve`）だけ起きる。runner は Pi を `--no-approve` で起動する（`tools/agent_runner/adapters/pi.py`）ので、runner が起動する Pi では起きない
  - `pi update --extensions`（zsh の `update`）を実行したとき。ユーザー設定に context7-pi があっても起きる
  - ユーザー設定に `npm:@upstash/context7-pi` が無い状態で、まだ導入していない checkout で Pi を起動したとき（差分の土台が無いため）
- Pi が `.pi/npm` に置く `.gitignore`（`*` と `!.gitignore`）は自身を無視しないので、そのままでは `.pi/npm/.gitignore` が未追跡のファイルとして残り、runner の実行前後の監査（`outside_changes`）と `git worktree remove`（`--force` なし）を止める。そのため、ルートの `.gitignore` で `.pi/npm/` をディレクトリごと無視している。すでに `.pi/npm/` がある checkout も、この行を含む commit に進めれば、そのままで無視される。消す場合は、中身が context7-pi だけ（`.pi/npm/package.json` の `dependencies` が `@upstash/context7-pi` だけ）であることを確かめてから消す
- ユーザー設定に context7-pi が無いと、まだ導入していない checkout での Pi の起動が npm registry からの取得に依存する。registry に届かないと Pi は起動しない（Pi 1.3.0 では npm の `ECONNREFUSED` で終了コード 1 になり、RPC にも応答しない。2026-10-19 に確認）。回避するには `--offline` を付けるか `PI_OFFLINE=1` を設定する（導入せずに起動する）。導入済みの checkout は、registry に届かなくても起動する
- すべてのリポジトリが移行して共有の `~/.pi` から context7-pi を外すときは、外す前に（遅くとも同時に）`.pi/settings.json` のこの項目を外す。先に `~/.pi` から外すと、まだ導入していない checkout（新しく作った worktree など）で Pi を起動するたびに、上の導入と registry への依存が起きる
- pi-lens のような撤去のステップ（`pi remove`）は足さない。ほかのリポジトリが入れ続けるため、再ビルドのたびに消すことになる

読み込んでいないことは、モデルを呼ばずに RPC モードで確かめられる。親の main checkout（trust 済み）で実行する。trust していないディレクトリでは `--approve` を付ける。

```bash
printf '{"type":"get_commands"}\n' | pi --mode rpc --no-session --no-mcp | grep -oE 'c7-docs|skill:context7-docs' || echo "context7-pi is not loaded"
```

### 認証

- 環境変数 `CONTEXT7_API_KEY` を基本とする。`ctx7` はこの変数があれば、`ctx7 login` の認証情報より優先して使う。`devcontainer.json` では渡していないので、利用者がシェルの設定などで export する。キーの値をリポジトリ・Issue・PR・ログに書かない
- エージェントが実行する `ctx7` に変数が継承されていることは、値を表示せずに確かめる（下の「動作確認」の `node -e`）
- `cod` は、`CONTEXT7_API_KEY` が無いと入力を求める。Codex から `ctx7` を呼ぶときにも使う
- `ctx7 login` の認証情報は `~/.config/context7/credentials.json`（`XDG_CONFIG_HOME` が絶対パスならその下）に保存される。`~/.config` は一部（`gh`・`devin` など）だけを bind mount しているので、再ビルドで消える。更新確認の状態も `~/.local/state/context7/` にあり、同じく消える
- `ctx7 whoami` は `ctx7 login` の状態だけを表示する。`CONTEXT7_API_KEY` を使っていても `Not logged in.` と出る
- 認証なしでも使えるが、レート制限が低い。quota を超えると `Monthly quota reached` などで失敗する。`find-docs` の手順で利用者に伝え、`CONTEXT7_API_KEY` の設定か `ctx7 login` を案内する

### 動作確認

```bash
node --version
command -v ctx7
readlink -f "$(command -v ctx7)"
ctx7 --version
node -e 'console.log(process.env.CONTEXT7_API_KEY ? "CONTEXT7_API_KEY: set" : "CONTEXT7_API_KEY: not set")'
ctx7 library react "How to clean up useEffect with async operations"
ctx7 docs /react/react "useEffect cleanup"
```

- `readlink -f` は `.../lib/node_modules/ctx7/dist/index.js` を指す（`~/.npm/_npx` ではない）
- `command -v ctx7` と `ctx7 --version` が終了コード 0 で通る。版は、再ビルドの後はセットアップの出力の `Installed ctx7 <版>` の行と、`update` の後は `npm view ctx7 version` と同じになる

加えて、Pi・Claude Code で `find-docs` を使った取得を試す。Claude Code の `/mcp`・`claude mcp list` と Pi の `pi mcp list` に Context7 が無く、`google-dev-knowledge` が接続できることを確かめる。

### トラブルシュート

| 症状 | 対応 |
|---|---|
| `ctx7: command not found` | Rebuild Container するか、「導入」のコマンドを実行する。`npx ctx7` で代えない |
| `ctx7 --version` が `npm view ctx7 version` より古い | zsh の `update` を実行する。それでも古いときは、`command -v ctx7` と `readlink -f "$(command -v ctx7)"` で、PATH の前のほうに別の `ctx7` が無いかを確かめる |
| `⚠ Library has been redirected` と出て終了コード 1 | 表示された新しい ID でやり直す（例: `/facebook/react` → `/react/react`） |
| `Monthly quota reached`・`quota exceeded` | `CONTEXT7_API_KEY` を設定するか、`ctx7 login` を実行する |
| `Update available` と表示される | 利用者は zsh の `update` を実行するか Rebuild Container する。エージェントは従わず、今の版のまま続ける（「更新」） |
| `context7` が接続の失敗のまま一覧に残る | 古い設定を読んでいる。親の main checkout を `origin/main` に更新し、エージェントを起動し直す。親の中に置いた worktree（`.claude/worktrees/` など）では、Claude Code が祖先の main checkout の `.mcp.json` も読む。ユーザースコープの設定（前の表）も確かめる |
| このワークスペースの Pi に `resolve-library-id`・`/c7-docs` が出る | project trust を確かめる。`.pi/settings.json` の項目が空配列になっていないかを確かめる |

## pi のモデル定義とランチャー

`~/.pi` は `devcontainer.json` で bind mount している。認証情報
（`~/.pi/agent/auth.json`）とモデル定義（`~/.pi/agent/models.json`）が
ホスト側に残るため、モデル定義や認証情報を戻すためにリビルド後に
`scripts/setup_pi.zsh`・`scripts/setup_pi_opencode_go.zsh` を実行し直す必要はない。
Command Code GOAT は契約を停止しているため、`piccg`・`piccd` は既定では配置しない。
再契約したら `zsh scripts/setup_pi_commandcode_goat.zsh` を実行する。
再有効化後も、ランチャーは bind mount の対象外なのでリビルド後には同じ手順で配置し直す。

`install_beforehand.bash` は次のものを配置する。挙動が異なるのは、
models.json だけが bind mount の内側で、他が外側にあるためである。

- `.devcontainer/pi-models.json` → `~/.pi/agent/models.json`。
  bind mount 側を正とし、ファイルが**無い場合のみ**配置する。毎回上書きすると、
  ホスト側で加えたモデル定義の変更がリビルドで失われる
- `.devcontainer/pigo` → `~/.local/bin/pigo`。`~/.local/bin` は bind mount の
  対象外でリビルドのたびに失われるため、毎回上書きで配置する
- `.devcontainer/pigod`・`.devcontainer/pigok` → `~/.local/bin/`。pigo と同じ理由で毎回上書き
- `.devcontainer/pidid` → `~/.local/bin/pidid`。pigo と同じ理由で毎回上書き
- `.devcontainer/piaq`・`piodg` → `~/.local/bin/`。pigo と同じ理由で毎回上書き
- `.devcontainer/pi-opendesign-go-reasoning.ts` → `~/.local/bin/pi-opendesign-go-reasoning.ts`。
  `piodg` が必ず読む拡張で、同様に毎回上書き（mode 0644）
- `.devcontainer/piga`・`pigt`・`pigs`・`pigl` → `~/.local/bin/`。同様に毎回上書き
- `.devcontainer/pixg` → `~/.local/bin/pixg`。同様に毎回上書き
- `.devcontainer/pigemf`・`pigemp` → `~/.local/bin/`。同様に毎回上書き
- `.devcontainer/claude-opencode-go-kimi-exec` → `~/.local/bin/claude-opencode-go-kimi-exec`。同様に毎回上書き
- `.devcontainer/claude-ollama-exec` → `~/.local/bin/claude-ollama-exec`。同様に毎回上書き
- `.devcontainer/claude-alibaba-exec` → `~/.local/bin/claude-alibaba-exec`。同様に毎回上書き
- `.devcontainer/claude-fireworks-exec` → `~/.local/bin/claude-fireworks-exec`。同様に毎回上書き
- `.devcontainer/claude-opendesign-go-exec`・`claude-opendesign-go-relay.py`・`claude-launcher-env.sh` → `~/.local/bin/`。同様に毎回配置
- `.devcontainer/pi-superagents/<launcher>.json` → `~/.pi/agent/extensions/subagent.d/<launcher>/config.json`、
  `.devcontainer/pi-superagents-exec.zsh` → `~/.local/bin/pi-superagents-exec.zsh`、
  `.devcontainer/pi-superagents-tier-guard.ts` → `~/.pi/agent/extensions/subagent.d/pi-superagents-tier-guard.ts`。
  `install_beforehand.bash` は `setup_pi_superagents.zsh` を呼んでこの 3 種を配置する
  （詳細は後述の「pi-superagents のランチャー別 model tier」を参照）

`~/.local/bin` への PATH は `zshrc.txt` が通すため、別途の設定は不要である。

### Plannotator のブラウザーレビュー

[Plannotator](https://plannotator.ai/) は、日本語を含む Markdown の Plan を
ブラウザーで確認・注釈し、Pi へ承認／修正要求を返すために使う。
Pi では `npm:@plannotator/pi-extension` 拡張だけでよく、既存の Node.js 24 で動く。
Plannotator CLI や Bun の追加導入は不要である。

コンテナ作成／リビルド時は、`install_beforehand.bash` の既存の Pi 拡張導入処理が
この拡張も登録する。`devcontainer.json` は `PLANNOTATOR_REMOTE=0` を設定し、
`PLANNOTATOR_PORT` は指定しない。ローカルモードでは `127.0.0.1` の空きポートが選ばれる。
既存コンテナの `containerEnv` を反映するには **Dev Containers: Rebuild Container** を実行し、Pi を起動し直す。
親シェルに以前の固定ポートや remote mode の設定が残っている場合は、次の起動だけ解除できる。
通常使うランチャーがあれば末尾の `pi` を置き換える。

```bash
env -u PLANNOTATOR_PORT -u PLANNOTATOR_REMOTE PLANNOTATOR_REMOTE=0 pi
```

レビューの手順は次のとおり。

1. pi-superagents の実行時に `usePlannotatorReview: true` を指定し、Plan レビューを依頼する。
   受付時点ではレビュー待ちであり、まだ承認されたわけではない。
2. Pi の端末に表示されるレビュー URL から、実際に使われたポートを確認する。
3. WSL mirrored と host network では、Windows のブラウザーで表示されたレビュー URL をそのまま開く。
   直接開けない環境では、必要なポートだけ VS Code の **Ports** 画面で転送できるか確かめ、転送先のアドレスを使う。
   URL のパスやクエリはそのまま残す。
4. ブラウザーで Plan を確認し、承認または注釈付きの修正要求を返す。
   承認は Pi 側へ戻り、修正要求は Plan の見直しと再レビューに使われる。

画面が出ないときは、pi-superagents の `usePlannotator` が `false` に上書きされて
いないか確認する。ランチャー利用時は、共通設定に加え、実際に使う
`~/.pi/agent/extensions/subagent.d/<launcher>/config.json` も確認する。
変更する場合は必要なキーだけを調整し、既存の model tier や他の設定は残す。
remote mode は `0.0.0.0` に bind するため、host network の通常の回避策にはしない。
レビュー URL は外部へ共有しない。動作確認では Windows のブラウザーで閲覧し、承認または修正要求が Pi 側に返るところまで確かめる。

### モデル定義の正

独自のモデル定義は `.devcontainer/pi-models.json` を単一の情報源とする。
`install_beforehand.bash` も provider 用の setup スクリプトも、定義を埋め込まずこの
ファイルから読む。定義を変更するときはこのファイルを編集してコミットする。
`openai-codex` の GPT-6 モデル、`xai` の Grok 4.7、`google-vertex` の
Gemini 3.8 Flash / Gemini 3.1 Pro Preview は Pi の組み込みカタログを使うため、
このファイルには追加しない。

`pigo` は pi を `opencode-go` プロバイダの `muse-spark-1.3-contributor` で
起動するラッパーである。このモデルは pi の組み込みカタログ
（`~/.pi/agent/models-store.json`）に無いため `pi-models.json` で定義する。
定義には `baseUrl`（`https://opencode.ai/zen/go/v1`）が必須で、省略すると
リクエストが opencode-go のエンドポイントに解決されず 404 になる。
また `reasoning.effort` に `max` は指定できない（`none` / `minimal` / `low` /
`medium` / `high` / `xhigh` のみ）ため、`thinkingLevelMap` で `max` を `xhigh` に
対応付けている。

**Kimi K3.2 Flash の導入・更新（#1599）**

`pigok` は [Pi の組み込みプロバイダー](https://opencode.ai/docs/console/harnesses/pi/) の
`opencode-go/kimi-k3.2-flash` を `--thinking high` で起動する。子 Pi も全 tier で同じ設定を使う。
Rebuild Container でランチャーと未作成の tier 設定を配置する。既存コンテナを手動で更新する場合や
初回の認証には、リポジトリのルートで次を実行する。

```zsh
zsh scripts/setup_pi_superagents.zsh --if-absent
zsh scripts/setup_pi_opencode_go.zsh
rehash
pi --list-models kimi-k3.2-flash
pigok -p --tools read 'read で projects.toml を読み、workspace のリポジトリ名を答えて'
```

1 行目は既存の tier 設定を保持する。2 行目は Go のキーとランチャーを更新し、
`pi update --models` 後の一覧でプロバイダーとモデル ID が両方一致するか確認する。
`opencode` にだけ同名モデルがある場合は使えない。セットアップは `OPENCODE_API_KEY` を優先し、
空なら `OPENCODE_GO_API_KEY` を使う。期限切れのキーも空ではないので、401 が返る場合は
優先されるキーを確かめてから再度セットアップする。

`pigod` は同じ `opencode-go` プロバイダを、既定モデル `deepseek-v4.1-flash` で
起動するラッパーである。`pigo` と違い `pi-models.json` には何も足していない。
`deepseek-v4.1-flash` は pi のモデルカタログ（`~/.pi/agent/models-store.json`）
に `baseUrl`（`https://opencode.ai/zen/go/v1`）付きで存在するため、
`--provider opencode-go` の指定だけでエンドポイントに解決される。カタログは
`pi update --models` で更新されるので、写しを `pi-models.json` に置かずに追随
できる。

カタログは pi.dev 側で更新されるため、モデル ID が改名されることがある。
ID は表示名と一致しないので、OpenCode Go ランチャーの ID は `pi --list-models` で
確認する。Vertex ランチャーは認証を調べない bundled catalog の確認を使う（後述）。
2026-09-11 に `deepseek-flash` が `deepseek-v4.1-flash` へ改名され、
旧 ID を残していた `pigod` は次の警告を出したうえで `opencode-go` の既定モデル
（`kimi-k2.6`）の定義を複製したモデルで起動していた:

```console
Warning: Model "deepseek-flash" not found for provider "opencode-go". Using custom model id.
```

この状態でもリクエスト自体は通るため気づきにくいが、kimi-k2.6 の定義が
使われる結果、context window は 262,144（本来は 1,000,000）、max output は
65,536（本来は 384,000）になり、`supportsReasoningEffort` が false のため
`--thinking max` の `reasoning_effort` も送られない。
`scripts/setup_pi_opencode_go.zsh` の手順 6 は各ランチャーのモデル ID を
`pi --list-models` で検証するので、この種の改名は setup の時点で失敗する。

ID と表示名が一致しないモデルなので注意する。カタログ上の表示名は
`DeepSeek V4.1 Flash` で、ID は `deepseek-v4.1-flash` である。
`deepseek-v4-flash`（表示名 `DeepSeek V4 Flash`、テキスト入力のみ）と
`deepseek-v4-pro` は別のモデルである。

`pigod` は `--thinking high` で起動する。pi は `thinkingLevelMap` に対応する値が無い `high`
もそのまま `reasoning_effort` として送り、opencode-go はそれを受理する。`max` も
`thinkingLevelMap` の `max -> "max"` をそのまま送り、受理される。このエンドポイントが
受け付ける `reasoning_effort` は `none` /
`minimal` / `low` / `medium` / `high` / `xhigh` / `max` の文字列だけで、数値は
受け付けない（`50` や `100` を送ると 400 になる）。許容値は不正値を送ったときに
エンドポイント自身が返す検証エラーで確認できる。

Command Code GOAT は契約停止中である。以下の `piccg`・`piccd` の定義は
再契約時のために残しているが、既定では配置も起動もしない。再契約し、有効な
`COMMANDCODE_API_KEY` を用意してから `zsh scripts/setup_pi_commandcode_goat.zsh` で再有効化する。

`piccg` は Muse Spark 1.3 を Command Code GOAT 経由
（`commandcode` プロバイダ、既定モデル `meta/muse-spark-1.3`）で
起動するラッパーである。`meta/muse-spark-1.3-contributor` も定義済みで、
対話中の `/model`（または Ctrl+L）や Ctrl+P で切り替えできる。commandcode は pi の built-in provider では
ない（`opencode-go` と異なる）ため、deepinfra と同じく provider を完全定義
する: `baseUrl`（`https://api.commandcode.ai/provider/v1`）、`apiKey`
（`$COMMANDCODE_API_KEY` を実行時に環境変数から解決）、`api`
（`openai-completions`）、`authHeader`（Bearer 認証）。auth.json は使わない。
`thinkingLevelMap` は opencode-go 版の定義を踏襲し、`pigo` と同じく
`--thinking max` で起動する。GOAT プランはサブスクリプション制で、
リクエスト上限は 5 時間 $14・週 $35・月 $70 の使用量までである。

`piccd` は同じ `commandcode` プロバイダを共有し、既定モデルだけを
`deepseek/deepseek-v4.1-flash` に替えたラッパーである。`--models` はこの
1 件だけなので、Ctrl+P の切替候補も DeepSeek のみになる。reasoning は
`low` / `medium` / `high` / `xhigh` / `max` を受け付ける一方 `minimal` は
拒否するため、`thinkingLevelMap` は `minimal` を `low` に寄せ、他は恒等に
対応付けている。`max` をそのまま送れるので、piccg のような `xhigh` への
丸めは不要である。画像入力には対応せず `input` は `["text"]` としている
（画像は別モデル `deepseek/deepseek-v4-flash-vision-exp` が担う）。

再契約時は、既存の `~/.pi/agent/models.json` がある環境でも
`zsh scripts/setup_pi_commandcode_goat.zsh` を実行する。このスクリプトが
`commandcode` プロバイダの反映と `piccg`・`piccd` の配置を行う。
`install_beforehand.bash` は両ランチャーを配置せず、既存の models.json も上書きしない。
プロバイダが無いまま以前の `piccg` を起動すると pi の `Unknown provider "commandcode"` で
落ちるため、`piccg` 自身もこれを検出して setup スクリプトの実行を案内する。

`piccd` は provider の有無だけでなくモデルの有無も見る。commandcode の
プロバイダ定義はあるが DeepSeek のモデル定義だけが無い環境（piccg を一度
実行済みの環境がこれに当たる）では、pi が
`No models matching "deepseek/deepseek-v4.1-flash"` で落ちるためである。
`piccd` はこの場合も setup スクリプトの実行を案内する。

### DeepInfra の DeepSeek V4.1 Flash 1017 ランチャー（#748）

| launcher | Provider / Model |
|---|---|
| `pidid` | `deepinfra/deepseek-ai/DeepSeek-V4.1-Flash-1017` |

`pidid` は DeepInfra の `deepseek-ai/DeepSeek-V4.1-Flash-1017` で Pi を起動する
ラッパーである。deepinfra は Pi の built-in provider ではないため、
`pi-models.json` の `providers.deepinfra` にモデル定義を足している（既存の
`deepseek-ai/DeepSeek-V4-Flash-0731` も残す）。接続先（`https://api.deepinfra.com/v1/openai`、
`openai-completions`、Bearer 認証）と `compat`（`supportsDeveloperRole: false`、
`thinkingFormat: "deepseek"`）は、DeepInfra の Pi 連携手順と既存の定義に合わせている。
親 Pi も pi-superagents の子 Pi（全 tier）も同じモデルを使うので、必要な認証は
`DEEPINFRA_TOKEN` だけである。

モデル定義の値は、DeepInfra の公開モデル一覧
（`https://api.deepinfra.com/v1/openai/models` のメタデータ、2026-10-20 時点）に合わせた。

- `contextWindow` は 1,048,576
- `maxTokens` は 65,536。これは運用上の上限で、サービスの最大値ではない。
  メタデータの `max_tokens` は context と同じ 1,048,576 で、出力に別の上限が無い。
  Pi はリクエストのたびに `maxTokens`（残りの context で頭打ち）を
  `max_completion_tokens` として送るため、サービスの最大値をそのまま使うと、
  1 回の応答が context の残り全体まで伸びうる。DeepInfra が `max_tokens` を
  省略したときの既定（入力を除いた残りと 65,536 の小さい方）に合わせて上限を
  置いている。長い出力が必要なら `pi-models.json` の値を変え、setup で反映する
- `cost` は定価（100 万 token あたり input 0.2・output 0.6・cache read 0.006 USD）。
  メタデータの `discount`（0.51）は適用条件と期間が分からないため反映していない。
  Pi の表示用の値で、課金額そのものではない
- `input` は `["text", "image"]`（メタデータの `vision` タグ）

thinking は DeepInfra が受け付ける値に対応付けている。DeepInfra の資料では
`reasoning_effort` は `none` / `low` / `medium` / `high` である。`thinkingLevelMap` は
`minimal` を `low` に寄せ、`low` / `medium` / `high` はそのまま送り、`xhigh` と
`max` は `null`（未対応）にしている。API は資料に無い値を送ってもエラーにしないが、
どう扱われるか分からないため送らない。Pi は未対応のレベルを対応する最大の
レベルへ丸めるので、`--thinking max` を指定しても送られるのは `high` である。
`pidid` は最初から `--thinking high` で起動し、子 Pi も全 tier で `high` を使う。
このモデルは `reasoning_effort` と `thinking` のどちらも指定しないと推論しない。
`--thinking off` を付けると、Pi は `thinking: {type: "disabled"}` を送って推論を止める。
推論を有効にしても、推論するかどうかはモデルが判断する。簡単なツール呼び出しでは
推論を省いてすぐにツールを呼ぶことがある（その応答の `reasoning_tokens` は 0 になる）。

`pidid` は起動前に次を確かめ、満たさなければ原因と必要な操作を表示して終了する。
別のモデルで起動して成功扱いにはしない。

- `models.json`（`PI_CODING_AGENT_DIR` があればその下。`~` と `~/` は HOME へ展開する）が
  無い、`deepinfra` プロバイダが無い、`deepinfra` に対象モデルが無い →
  `zsh scripts/setup_pi.zsh` を案内する。旧モデルだけが登録された既存環境がこれに当たる
- `DEEPINFRA_TOKEN` が未設定または空 → export を案内する（値は表示しない）
- pi-superagents の tier 設定（`~/.pi/agent/extensions/subagent.d/pidid/config.json`）が
  無い → 共通ヘルパが setup を案内する
- tier のモデルを子 Pi が解決できない（tier の provider を `deepinfra` 以外に変えて、
  その資格情報が無い場合を含む）→ 共通ヘルパが tier ごとの原因と必要な操作を表示する
  （「pi-superagents のランチャー別 model tier」の「起動前の tier の確認（#758）」）

`models.json` が JSON として壊れている、または `python3` が無い場合は確認を省き、
Pi のエラーに任せる（`piccd` と同じ）。

#### 新規環境

Dev Container を作成（またはリビルド）すると、`install_beforehand.bash` が
`models.json` の雛形（このモデルを含む）、`~/.local/bin/pidid`、`pidid` の
tier 設定を置く。起動するシェルでトークンを export して起動する。

```bash
export DEEPINFRA_TOKEN="..."
pidid
```

#### 既存環境

`~/.pi/agent/models.json` が既にある環境では、`install_beforehand.bash` は
このファイルを上書きしないため、リビルドだけでは対象モデルが入らない
（`pidid` は setup の実行を案内して終了する）。親リポジトリのルートで一度
setup を実行する。

```bash
export DEEPINFRA_TOKEN="..."
zsh scripts/setup_pi.zsh
pi --list-models deepinfra
pidid
```

`setup_pi.zsh` は、`models.json` をバックアップしてから `providers.deepinfra` だけを
置き換え（他のプロバイダはそのまま）、`~/.local/bin/pidid` を置き、
`setup_pi_superagents.zsh --if-absent` で共通ヘルパと `pidid` の tier 設定を置く。
同じ秒に再実行して退避名が重なる場合も、既存のバックアップは上書きせず、連番を付けた
名前へ退避する。他のランチャーの tier 設定は変えない。`pi --list-models deepinfra` に
`deepseek-ai/DeepSeek-V4.1-Flash-1017` の行があれば反映できている
（`authHeader: true` の provider は、トークンが無いと一覧に出ない）。

### Alibaba Cloud Model Studio の Token Plan の Qwen4 Max Preview ランチャー（#928）

| launcher | Provider / Model |
|---|---|
| `piaq` | `alibaba/qwen4-max-preview` |

`piaq` は Alibaba Cloud Model Studio の Token Plan の Qwen4 Max Preview で Pi を起動する
ラッパーである。`ccda` と同じ Token Plan を使うが、接続先は OpenAI 互換 API
（`https://token-plan.ap-southeast-1.maas.aliyuncs.com/compatible-mode/v1`、
`openai-completions`、Bearer 認証）にしている。alibaba は Pi の built-in provider ではない
ため、`pi-models.json` の `providers.alibaba` に provider とモデルを定義している。

Anthropic 互換 API（`.../apps/anthropic/v1/messages`、`x-api-key`、`thinking` の budget）も
200 を返すが、thinking ブロックの `signature` が空文字列だった。OpenAI 互換 API は
`reasoning_content` に推論が入り、Pi の組み込み provider（`qwen-token-plan`・
`qwen-token-plan-individual`）も同じ接続先を `openai-completions`・
`thinkingFormat: "qwen"` で使っているため、こちらを採用した。接続先のホスト直下の
`/v1/chat/completions` と `/apps/openai/v1/chat/completions` は 404 である。

定義するモデルは `qwen4-max-preview` と `qwen3.8-flash` の 2 つで、どちらも `reasoning: true`、
`input: ["text"]`、`contextWindow: 991808`、`maxTokens: 65536` とする。`compat` は
Pi の組み込みカタログが同じ接続先の Qwen に付けている値（`thinkingFormat: "qwen"`、
`supportsDeveloperRole: false`、`supportsStore: false`、`supportsStrictMode: true`、
`supportsReasoningEffort: true`）に合わせている。

- `contextWindow` は実測の入力の上限 991,808。約 120 万 token の入力は 400
  `Range of input length should be [1, 991808]` で拒否された。総コンテキスト
  （入力と出力の合計）の公式値は確かめていない
- `maxTokens` は 65,536。`ccda` の `CLAUDE_CODE_MAX_OUTPUT_TOKENS` と同じ運用上の上限で、
  サービスの最大値ではない。`qwen4-max-preview` は `max_tokens` の 65,536・131,072・
  262,144・400,000 を拒否しないが、上限の証明にはならない。Pi はリクエストのたびに
  `maxTokens` を出力上限として送るため、無制限にはしない
- `input` は `["text"]`。画像入力は確かめていない（`qwen3.8-flash` は Pi の組み込み
  カタログでは画像に対応するが、この Issue では確かめない）
- `qwen4-max-preview` の応答の `model` は `qwen4.0-max-preview` である（実測）。
  Pi の組み込みカタログに `qwen4-max-preview` は無く、`qwen3.8-flash` は
  `contextWindow: 1000000`・`maxTokens: 131072` で登録されている

thinking は Token Plan が受け付ける `reasoning_effort` に合わせ、Pi の level の `minimal`・
`low`・`medium`・`high`・`xhigh`・`max` を同名の値へ恒等に対応付けている。2 モデルとも
`none`・`minimal`・`low`・`medium`・`high`・`xhigh`・`max` を 200 で受け付け、未知の値は
400 になって受け付ける値を列挙する（`qwen4-max-preview` は `off` も列挙し、
`qwen3.8-flash` は列挙しない）。`off` は `thinkingLevelMap` に書かない（Pi は
`thinkingFormat: "qwen"` で `enable_thinking: false` を送る。`pidid` と同じく既定の扱いに
任せる）。`piaq` は `--thinking max` で起動し、子 Pi も全 tier で `max` を使う。

`piaq` は起動前に次を確かめ、満たさなければ原因と必要な操作を表示して終了する。
別のモデルで起動して成功扱いにはしない。

- `models.json`（`PI_CODING_AGENT_DIR` があればその下。`~` と `~/` は HOME へ展開する）が
  無い、`alibaba` プロバイダが無い、`alibaba` に対象モデルが無い →
  `zsh scripts/setup_pi_alibaba.zsh` を案内する。既存の `models.json` を持つ環境がこれに当たる
- `MAAS_ANTHROPIC_TOKEN` が未設定・空、または見える ASCII 文字を含まない
  （全角空白などの Unicode の空白だけを含む）→ export を案内して終了する。値は表示せず、
  Pi を起動しない（`ccda` と同じ判定。終了コード 1）
- pi-superagents の tier 設定（`~/.pi/agent/extensions/subagent.d/piaq/config.json`）が
  無い → 共通ヘルパが setup を案内する

`models.json` が JSON として壊れている、または `python3` が無い場合は確認を省き、
Pi のエラーに任せる（`pidid` と同じ）。

#### 新規環境

Dev Container を作成（またはリビルド）すると、`install_beforehand.bash` が
`models.json` の雛形（`alibaba` を含む）、`~/.local/bin/piaq`、`piaq` の tier 設定を置く。
起動するシェルでトークンを export して起動する。

```bash
export MAAS_ANTHROPIC_TOKEN="..."
piaq
```

#### 既存環境

`~/.pi/agent/models.json` が既にある環境では、`install_beforehand.bash` は
このファイルを上書きしないため、リビルドだけでは `alibaba` が入らない
（`piaq` は setup の実行を案内して終了する）。親リポジトリのルートで一度 setup を実行する。

```bash
zsh scripts/setup_pi_alibaba.zsh
pi --list-models alibaba
piaq
```

`setup_pi_alibaba.zsh` は設定のコピーに key を使わないため、`MAAS_ANTHROPIC_TOKEN` が
無くても止まらない（最後に export の案内を出す）。`models.json` をバックアップしてから
`providers.alibaba` だけを置き換え（他のプロバイダはそのまま）、`~/.local/bin/piaq` を置き、
`setup_pi_superagents.zsh --if-absent` で共通ヘルパと `piaq` の tier 設定を置く。
同じ秒に再実行して退避名が重なる場合も、既存のバックアップは上書きせず、連番を付けた
名前へ退避する。他のランチャーの tier 設定は変えない。`pi --list-models alibaba` に
`qwen4-max-preview` と `qwen3.8-flash` の行があれば反映できている
（`authHeader: true` の provider は、トークンが無いと一覧に出ない）。

#### agent-runner から使う（#928）

雛形の `pi_alibaba_qwen4-max_max` は `piaq` を呼び、同じ接続先へつなぐ。

| 項目 | 値 |
| --- | --- |
| `command` | `piaq` |
| `model` | `qwen4-max-preview` |
| `provider` | `alibaba` |
| `effort` | `max` |
| `env` | `HOME`・`PATH`・`MAAS_ANTHROPIC_TOKEN` |

`model_key` は付けない。`model` の `qwen4-max-preview` が `claude-code_alibaba_opus_max` の
`model_key` と同じため、2 つは同じモデルとして扱われる。同じ役割には並べて割り当てられるが、
`exclude_same_model_as` を明示した役割間では `check` が `duplicate_model` で拒否する。

```bash
export MAAS_ANTHROPIC_TOKEN="..."
uv run --project tools/devenv --locked python tools/agent_runner/with_keys.py -- \
  python -m tools.agent_runner run --workflow review --assign inspect=pi_alibaba_qwen4-max_max ...
```

`MAAS_ANTHROPIC_TOKEN` は、runner を起動するシェルで起動前に export する。ランチャー起動
セッションでは、`with_keys.py` が `~/.zshrc` の `export` にあるときだけ補う
（「API トークン」節の「ランチャー起動セッションから runner を使う（#927）」）。
`piaq` は未設定・空の key では Pi を起動せずに終了する（終了コード 1）。

#### 動作の確認（2026-11-11、Pi 1.5.2）

実 API へのリクエストは `curl` と Pi で行い、key の値は表示していない。

- 接続先と認証: OpenAI 互換 API に Bearer で 200。Anthropic 互換 API（`x-api-key`）も 200
- `reasoning_effort`: 上の値をモデルごとに 1 回ずつ送り、すべて 200。未知の値は 400 で、
  受け付ける値の一覧が返る
- 入力の上限: 約 120 万 token の入力で 400 `Range of input length should be [1, 991808]`（2 モデルとも）
- 既存環境の反映: 既存の `~/.pi/agent/models.json`（`commandcode`・`deepinfra`・`opencode-go`）に
  `zsh scripts/setup_pi_alibaba.zsh` を実行して終了コード 0。増えたのは `alibaba` だけで、
  ほかの provider の中身は変わらず、更新前の `models.json.bak.<日時>` が作られた。
  `pi --list-models alibaba` に 2 モデルが出る（context `991.8K`、max-out `65.5K`）
- `piaq -p "1+1 の答えを数字だけで答えて" </dev/null`: 終了コード 0、出力 `2`。セッション
  記録は provider `alibaba`、model `qwen4-max-preview`、`responseModel` `qwen4.0-max-preview`、
  thinking `max`、`stopReason` `stop`
- 対話起動: 疑似端末（`script`）で引数なしの `piaq` を起動し、`3+4 の答えを数字だけで答えて`
  に `7` が返った。`/quit` で終了コード 0
- agent-runner: 個人設定が無い環境と、個人設定を重ねた環境の両方で `check` が成功し、
  `list` に `pi_alibaba_qwen4-max_max` が出る。`with_keys.py` 経由で
  `run --workflow review --assign inspect=pi_alibaba_qwen4-max_max` に、改行と日本語を含む
  短いプロンプトを 1 回渡した。結果は `success`、identity は model `qwen4-max-preview`・
  provider `alibaba`・effort `max`、所要は約 9 秒だった
- key の値は、`models.json`・`piaq` の出力と Pi のセッション記録・runner の result とログのどれにも
  出ていない（key の値で検索し、一致は 0 件）

`pi -p` は標準入力が閉じていないと入力を待ち続ける。runner はプロンプトを標準入力で
渡すので影響しない。

確かめていないこと:

- 総コンテキスト（入力と出力の合計）の公式値と、`max_tokens` の実際の上限
- 画像入力
- 1M に近い長さの会話
- リビルドした新規コンテナでの配置（`install_beforehand.bash` は sudo・apt を含むため、
  配置の処理を読んで確かめた）
- ランチャー起動セッション（`ccda` など）から `with_keys.py` が `keys.env`・`~/.zshrc` の
  key を補う経路（この確認は key を export した通常のセッションから行った）

### OpenDesign Go の DeepSeek V4.1 Flash

Pi の `piodg` と Claude Code の `claude-opendesign-go` / `ccdodg` は、別 provider の
OpenCode Go ではなく OpenDesign Go の `deepseek-v4.1-flash` を使う。接続先は Pi の
Chat Completions が `https://amr-link.open-design.ai/v1`、Claude Code の Messages が
origin `https://amr-link.open-design.ai`。どちらも `OPENDESIGN_GO_API_KEY` の Bearer 認証である。

Pi の `.devcontainer/pi-models.json` は `openai-completions`、`authHeader: true`、
`thinkingFormat: openai`、`supportsDeveloperRole: false`、`supportsStore: false`、
`supportsReasoningEffort: true` を設定する。テキスト入力、`contextWindow: 328000`、
`maxTokens: 128000`。API モデル一覧の公称値は `context_limit=1048000`、
`context_budget=328000`、`output_budget=128000` である。`context_budget` の厳密な意味は
未確認なので、小さい 328000 を保守的な Pi の運用上限にしている。Claude の4 tier は同じモデル、
出力上限設定は 128000、`[1m]` は付けない。`piodg` の親と全子 tier、Claude の 4 tier は
`high` を既定にする（Claude は `claude-opendesign-go-exec` が `--effort high` を付ける）。
API 単体で `reasoning_effort=low` に対する
`reasoning_content` を含む SSE を受信したが、backend の推論強度を測定したわけではない。

両ランチャーは未設定・空・空白だけ（Unicode 空白を含む）など見える ASCII 文字のないキーを
CLI 起動前に拒否する。Claude の exec は親の別 provider の認証・OAuth・ルーティングを除き、
専用キーをローカル中継に渡す。中継は実キーを Claude Code に渡さず、使い捨てのトークンを
子に渡す。トークンを持たない要求（他のユーザーのプロセスなど）は 401 で拒否し、上流に送らない。
同じユーザーの別プロセスは子の環境からトークンを読めるため防御範囲外である（実キー自体も同じ
ユーザーのシェルの環境や `~/.zshrc` から読める）。この仕組みは実キーを Claude Code
とその道具の環境から外すものである。既存の Claude ランチャーも専用キーを子に渡さない。
`claude-opendesign-go` は通常の権限確認を使い、`ccdodg` は
`--dangerously-skip-permissions` を追加する。

OpenDesign Go の Anthropic 互換の窓口は、Claude Code が送る過去の thinking ブロックを、
署名や tool_use の有無にかかわらず入力に入れない。同じ思考を text にすると入力に入るため、
`.devcontainer/claude-opendesign-go-relay.py` はツールを使う assistant のターンの thinking を
同じ位置の text に変えて送る。ツールの無いターンは変えない。Pi の経路の OpenAI 互換の窓口も
ツールのターンの思考だけを残すため、モデルに届く範囲を PR #1051 と合わせている。
中継はそれ以外の対象外の本文を変更せず、応答はそのまま流す。

ランチャーは自分の隣の中継を `/usr/bin/python3 -I` で起動する。リポジトリから直接起動する
場合も同じディレクトリの中継を使う。既存環境では、下記「導入とキー」の手順で中継も配置する。
OpenDesign Go が思考ブロックを入力に入れるよう修正したら中継は外せる。その際は中継だけを
消さず、ランチャーの中継利用、`install_beforehand.bash` の配置、README とテストもまとめて外す。

Claude の起動は中継を通すため、子の `ANTHROPIC_BASE_URL` は `http://127.0.0.1:<port>` を
指す。ランチャーは `CLAUDE_STATUSLINE_PROVIDER=OpenDesign Go` を子へ渡すため、
ステータスラインの 1 項目目は `OpenDesign Go` になる。配置済みの
`~/.claude/statusline-command.sh` に反映するには、ワークスペースの root で
`python3 scripts/setup_claude_statusline.py` を再実行する。

2026-11-16、HEAD `4f9346b61dd2f73140839278c819b1bb18e51a1c`、Claude Code 2.1.325 で、
隔離 HOME から中継を通した `claude-opendesign-go-exec -p --effort max --output-format stream-json`
を 1 回実行し、ファイルを 1 つずつ読む、読み取りだけの依頼をした。6 ターンのうち思考が 2000 トークンを超えた
ターンと次のターンの組は 1 組で、前ターンの出力は 8,379 トークン、次の入力は 13,998 トークン
増え、思考が次の入力に含まれないものは 0 件であった。判定は #1047 と同じく、次ターンの入力
`input + cache_read + cache_creation` の増分が前ターンの出力より小さいものを数えた。中継前の
基準値は #1049 の Spec レビュー（effort max）の Claude Code セッションで 18 組中 16 組であった。
同じ依頼を中継の無いランチャーで実行したときは、思考が 2000 トークンを超えたターンが出ず、
比較できなかった。

中継を入れる前に OpenDesign Go の `/v1/messages` に直接送った確認では、約 3,000 字の思考
ブロックを付けても入力は 88 → 88 であった。署名の有無、要求の `thinking` の指定、ツールの
ターンかどうかに関係なく同じであった。同じ思考を text にすると、ツールのターンの入力は
82 → 3,094 に増えた。

Pi 1.5.2 は provider から受け取った思考を `reasoning` という項目名で保持し、次の要求でもその
名前のまま再送する。OpenDesign Go は過去の assistant メッセージの思考を `reasoning_content`
でしか受け付けないため、`piodg` の対話では Pi が受け取った思考が黙って捨てられる。これを直す
のが `.devcontainer/pi-opendesign-go-reasoning.ts` である。provider が `opendesign-go` の送信
だけを対象に、`reasoning_content` を持たない assistant メッセージの文字列の `reasoning` を
`reasoning_content` に付け替える。ほかの provider への送信、既に `reasoning_content` を持つ
メッセージ、assistant 以外のメッセージ、思考以外の項目は変えない。

`piodg` は Pi を起動する前にこの拡張を Node で読み、`before_provider_request` のハンドラが
登録されることを確かめてから `--extension` で渡す。拡張が見つからない、または読み込めない
ときは setup を案内して終了コード 1 で止まる。Pi 1.5.2 は `--extension` の読み込みに失敗しても
setup を案内しないため、`piodg` 自身がこの確認を行う。

配置先は `~/.local/bin/pi-opendesign-go-reasoning.ts`（mode 0644）である。
`scripts/setup_pi_opendesign_go.zsh` が `models.json` と `piodg` を置いた後に同じ先へ置き、
`install_beforehand.bash` もリビルドのたびに `piodg` の直後へ置く。リポジトリの
`.devcontainer/piodg` を直接起動した場合は、同じディレクトリの
`.devcontainer/pi-opendesign-go-reasoning.ts` を読む。

pi-superagents が起動する子 Pi は、tier 設定の `superagents.extensions` に挙げた拡張だけを
読む。リポジトリの `.devcontainer/pi-superagents/piodg.json` は tier guard とこの拡張を挙げ、
子 Pi の `opendesign-go` への送信でも思考を付け替える。`piodg` は起動前に配置済みの tier
設定と子 Pi 用の拡張を確かめ、不足や読み込みの失敗があれば止まる。

Pi 本体が `opencode-go` 限定の付け替えを一般化したら、この拡張は外せる。外すときは、拡張の
ファイルだけを消さずに、`piodg` の親・子の事前確認と `--extension` の付与、
`.devcontainer/pi-superagents/piodg.json` の拡張の項目、
`scripts/setup_pi_opendesign_go.zsh` と `.devcontainer/install_beforehand.bash` の配置を
まとめて外し、配置済みの tier 設定からも項目を外す。ファイルだけを消すと `piodg` は
起動しなくなる。

#### 共通ヘルパによる推論拡張の確認と自動修復

`pi_superagents_exec --repair-opendesign-go-reasoning <launcher>` で、子 Pi 用の推論拡張の
起動前の確認と自動修復が有効になる。現在この指定を使うランチャーはない（#1591 で `pigs` から外した）。

配置済みの `~/.pi/agent/extensions/subagent.d/<launcher>/config.json` に `opendesign-go` の
tier があるとき、共通ヘルパは `superagents.extensions` に
`~/.local/bin/pi-opendesign-go-reasoning.ts` が登録されていることと、拡張を読み込んで
`before_provider_request` のハンドラを登録できることを起動前に確かめる。対象の tier がない場合や
dry-run（`PI_SUPERAGENTS_LAUNCHER_DRY_RUN=1`）では、この確認も修復も行わない。
資格情報やモデル定義の不足は修復しない。

不足があれば、次の setup を実行する。両方が不足していれば拡張、登録の順に実行する。
手動で復旧するときも、更新済みのワークスペースのルートで不足に応じて同じコマンドを実行する
（`piodg` の子 Pi 用の拡張や登録を直す場合も同じ）。

| 不足 | コマンド | 復旧内容 |
| --- | --- | --- |
| 拡張がない、または読み込めない | `zsh scripts/setup_pi_opendesign_go.zsh --extension-only` | 拡張だけを置き直す。`models.json` や tier 設定は変更しない。 |
| tier 設定に拡張の登録がない | `zsh scripts/setup_pi_superagents.zsh` | 全ランチャーの tier 設定をリポジトリの内容にそろえる。置き換える既存の設定は `config.json.bak.<日時>` に退避する。 |

既存の tier 設定を残して手動で直すには、対象の `config.json` の `superagents.extensions` に
`"~/.local/bin/pi-opendesign-go-reasoning.ts"` を加える。

リポジトリの `.devcontainer/pi-superagents-exec.zsh` を読み込み、そのチェックアウトに修復に
必要なファイルがそろっていれば、そこから自動修復する。配置済みのヘルパを使う場合や、
そのチェックアウトを修復元に使えない場合は、`~/.local/bin/pi-superagents-source.json` の
記録を参照する。setup はこのファイルに配置元のパスと、修復で使うファイルのダイジェストを記録する。
記録した時点からファイルの内容が変わっていれば、その配置元の setup は自動で実行しない。
起動時のカレントディレクトリは修復元にしない。配置元の記録はコンテナごとの `~/.local/bin` にあり、
リビルド時にも作り直される。

修復は 1 回の起動につき最大 1 回で、その後に不足が解消したかを確かめる。修復に成功すると、
`<launcher>:` で始まる要約を標準エラー出力に出し、実行した setup と結果を伝える。要約は起動の直前に出すが、
後続の tier の確認で止まる場合は、そのエラーの後に出す。setup はプロンプトを読み取らず、
setup 自体の出力は一時ログに書くため、ランチャーの出力には混ざらない。

修復元が見つからない、記録と一致しない、一時ログを用意できない、setup が失敗する、または再確認でも
不足が残る場合は、Pi を起動せず終了コード 1 で止まる。不足の内容と手動の復旧コマンドを表示し、
setup のログがあればそのパスも案内する。
同じ HOME で別の起動が修復中で、上限時間内にロックを取れなかった場合も終了コード 1 で止まる。
その場合は setup を手動で実行せず、先に始まった修復が終わってから起動し直す。

#### 導入とキー

初回の Dev Container 作成・Rebuild は利用者が行う。`install_beforehand.bash` はキーなしで
モデル雛形（未作成時のみ）、`piodg` と `pi-opendesign-go-reasoning.ts`、Claude exec と
中継・共通環境リスト、共通ヘルパと未作成のランチャー別 tier を配置する。既存 `models.json`・
tier は上書きしないため、以前から `models.json` がある環境では Rebuild 後も
次の追加手順が必要である。

Rebuild しない既存環境でも、更新済みワークスペースの root で次を実行する。Pi の既存定義を
退避し、`opendesign-go` だけを追加・更新する。他 provider と既存 tier を残し、同一秒の
再実行でも退避名に連番を付けて既存の退避を保持する。`PI_CODING_AGENT_DIR` 指定時はその
`models.json` が対象。Claude の共通リストは他の Claude ランチャーも使うため、一緒に更新する。

```bash
zsh scripts/setup_pi_opendesign_go.zsh
mkdir -p ~/.local/bin
install -m 0644 .devcontainer/claude-launcher-env.sh ~/.local/bin/claude-launcher-env.sh
install -m 0755 .devcontainer/claude-opendesign-go-exec ~/.local/bin/claude-opendesign-go-exec
install -m 0644 .devcontainer/claude-opendesign-go-relay.py ~/.local/bin/claude-opendesign-go-relay.py
```

既存の `~/.zshrc` には、最新の `.devcontainer/zshrc.txt` の `claude-launcher-env.sh` の
`source` と `claude-opendesign-go` / `ccdodg` 関数を、既存の `~/.zshrc` の独自設定を残して反映する。
古い `cc_launcher_unsets` のインライン定義があれば `source` に置き換え、重複定義を避けてから新しい zsh を開く。`~/.local/bin` が PATH にあることも確認する。
Rebuild では `zshrc.txt` が導入時に反映される。共有環境やデプロイ先への適用も利用者が判断する。

起動時には、利用者が安全な方法でキーをシェルへ設定し export する。値をコマンド履歴、設定の
共有先、ログ、Issue に残さない。setup はキーを保存しない。

```bash
# OPENDESIGN_GO_API_KEY に値を安全に設定した後
export OPENDESIGN_GO_API_KEY
piodg
# または新しい zsh で
claude-opendesign-go
```

runner 用に利用者が `~/.zshrc` に `export` を書いている場合、`with_keys.py` は
環境に未設定・空の値だけを補う。読み元、対応する書式は「API トークン」節を
参照する。ファイルはセットアップが作らない。空白だけの環境値は補完で上書きせず起動時に拒否する。

runner の雛形には `pi_opendesign-go_deepseek4-flash_high` と
`claude-code_opendesign-go_deepseek4-flash_high` がある。両方とも provider `opendesign-go`、
model と `model_key` は `deepseek-v4.1-flash`、effort `high`、env は `HOME`・`PATH`・
`OPENDESIGN_GO_API_KEY`。Pi には effort だけを `max` にした `pi_opendesign-go_deepseek4-flash_max`
もある（#1082）。3 つは同一モデルとして扱われるため、`exclude_same_model_as` を明示した役割間では重複拒否される一方、同じ役割には並べて割り当てられる。既定 workflow の割り当ては
変わらず、`--assign` で選べる。`check` / `list` で読み込みを確認する。

#### 疎通確認と実測

以下は利用者が実行する確認例であり、API 利用料が発生し得る。ワークスペースの root で、
上記のキーを用意してから実行する。直接起動は読み取りだけを依頼し、ストリームと結果を確認する。
追加引数に空白がある場合は引用して一つの引数として渡す。ファイルの中身や認証情報を公開しない。

```bash
PROMPT=$'複数行の確認です。\n.devcontainer/pi-models.json を read ツールで読み、opendesign-go の baseUrl を JSON で返してください。'
piodg --print --mode json "$PROMPT" </dev/null
claude-opendesign-go-exec -p "$PROMPT" --model deepseek-v4.1-flash --output-format stream-json \
  --verbose --include-partial-messages --allowedTools Read </dev/null
```

runner は実リポジトリの一時 worktree を作る。`PROMPT_FILE` は上の依頼を保存したファイル、
`SMOKE_CONFIG` は別途作る確認用 TOML の絶対パス、`RESULT_ROOT` は新しい出力先の絶対パスとする。
確認用 TOML には、`cat .devcontainer/agent-runner.toml > "${SMOKE_CONFIG:?}"` の後ろに次の
節を足す（`schema_version` は雛形にあるので重ねない）。`with_keys.py` が補う名前は
雛形 `.devcontainer/agent-runner.toml` から決まり、読み元は `~/.zshrc` の `export` になる
（「API トークン」節を参照）。出力先にはログが残るため利用者が管理する。

```toml
[workflows.odg-smoke.assignments.inspect]
agents = ["pi_opendesign-go_deepseek4-flash_high"]
```

```bash
uv run --project tools/devenv --locked python tools/agent_runner/with_keys.py -- \
  python -m tools.agent_runner --template "${SMOKE_CONFIG:?}" run --workflow odg-smoke \
  --repository "$PWD" --revision HEAD --prompt-file "${PROMPT_FILE:?}" \
  --concurrency 1 --output-dir "${RESULT_ROOT:?}/pi" --assign inspect=pi_opendesign-go_deepseek4-flash_high
uv run --project tools/devenv --locked python tools/agent_runner/with_keys.py -- \
  python -m tools.agent_runner --template "${SMOKE_CONFIG:?}" run --workflow odg-smoke \
  --repository "$PWD" --revision HEAD --prompt-file "${PROMPT_FILE:?}" \
  --concurrency 1 --output-dir "${RESULT_ROOT:?}/claude" --assign inspect=claude-code_opendesign-go_deepseek4-flash_high
```

各 `result.json` の state・attempt・終了コードとモデル、出力中の読取ツール・ツール結果後の応答を
確認する。確認用 workflow は既定 workflow を変更しない。

2026-11-15、HEAD `78dfe3c472a5f563de369a91c353b577296f0a5b`、Pi 1.5.2 / Claude Code
2.1.325 で4経路を実測した。上のコマンドは再確認用の例であり、実測のログやキーは転記しない。

| 経路 | 実測 |
| --- | --- |
| Pi 直接 | `piodg --print --mode json`、Chat Completions、exit 0 |
| Claude 直接 | `claude-opendesign-go-exec -p --output-format stream-json`、Messages、exit 0 |
| runner → Pi | `pi_opendesign-go_deepseek4-flash_low`、success / exit 0、identity は provider `opendesign-go`・model `deepseek-v4.1-flash`・effort `low` |
| runner → Claude | `claude-code_opendesign-go_deepseek4-flash_low`、success / exit 0、model `deepseek-v4.1-flash`、identity の provider / effort は null（`low` は設定・argv で確認） |

4経路とも日本語・改行のプロンプト、ストリーム、読取ツールの後の応答を確認した。
直接起動は隔離 HOME で日本語名ファイルを読み、プロンプトにない marker を
最終 JSON に返した。runner は既存の利用者管理の読み元から `with_keys.py` でキーを補い、
隔離 HOME の各 attempt で `pi-models.json` を読み baseUrl を返した。全 attempt は停止確認済みで、
試行 worktree は回収済み。CLI ログ・設定にキー値が残っていないことも確認した。

追加 CLI 引数は同日、HEAD `2405df6806a303e7b2106fc0a23cf19457bc4bd3` で4経路を別途確認した。
日本語と ASCII 空白を含む `--append-system-prompt` の値を JSON 文字列として明示し、
プロンプト本文や読取ファイルにない nonce を最終 JSON に返させた。4経路とも追加引数の保持、
ストリーム、読取ツールとその後の応答を確認し、exit 0。runner の2経路は success で、
全 attempt の停止を確認して試行 worktree を回収した。最初は値を引用せずに指示したところ
日本語ラベルが省略されたため、値の引用を明確化して再確認した。実装コードは変更していない。

キーなし setup も確認済みだが、実コンテナの Rebuild、大容量・出力上限の境界、画像入力、
障害や残高不足からの復旧は確認していない。

### ChatGPT Pro の GPT-6 ランチャー

| launcher | Provider / Model |
|---|---|
| `piga` | `openai-codex/gpt-6.3-astra` |
| `pigt` | `openai-codex/gpt-6.1-terra` |
| `pigs` | `openai-codex/gpt-6.2-sol` |
| `pigl` | `openai-codex/gpt-6-luna` |

4 つとも親 Pi は ChatGPT Pro サブスクリプションの Codex OAuth 認証を使う。
`OPENAI_API_KEY` は不要で、OpenAI API のキー課金用 provider には接続しない。
初回だけ素の `pi` を起動して `/login openai-codex` を実行し、ログインする。
OAuth 情報は `~/.pi/agent/auth.json` に保存される。`~/.pi` は Dev Container に bind mount
されているため、リビルド後もログイン状態を保持する。認証は対話操作が必要で、
`postCreateCommand` から自動ログインしない。未認証のままランチャーを起動した
場合は、このログイン手順を表示して終了する。

`pigs` の `cheap` tier の子 Pi は OpenCode Go の DeepSeek V4.1 Flash（`high`）を使う。
資格情報は `setup_pi_opencode_go.zsh` が `auth.json` に書いた `opencode-go` の `api_key` を
共有する。環境変数 `OPENCODE_API_KEY` でもよい。これが空なら `pigs` が
`OPENCODE_GO_API_KEY` の値を `OPENCODE_API_KEY` に入れる。`OPENDESIGN_GO_API_KEY` は不要。
OpenCode Go のキーが `auth.json` にも環境変数にも無ければ、起動前の tier の確認で
`cheap` tier の資格情報が無いことを表示し、Pi を起動せずに終了する。

既存環境で `pigs` だけを更新するには、更新済みのワークスペースのルートで次の手順を実行する。
`cheap` を別のモデル（例: `openai-codex/gpt-6-luna`）に変えている場合は、
新しい既定値に書き換えるかどうかを利用者が決める。今の設定を残すなら手順 2 を省く。

1. 古いランチャーは `OPENCODE_GO_API_KEY` を受け渡さないため、先に置き直す。

   ```bash
   install -m 0755 .devcontainer/pigs ~/.local/bin/pigs
   ```

2. 設定を日時付きのファイルに退避し、`cheap` を変更する。
   ほかの tier が `opendesign-go` を使っていなければ、推論拡張の登録も外す。
   ほかの tier や拡張はそのまま残す。

   ```bash
   config=~/.pi/agent/extensions/subagent.d/pigs/config.json
   cp -- "$config" "${config}.bak.$(date +%Y%m%d-%H%M%S-%N)" &&
   tmp=$(mktemp "${config}.XXXXXX") &&
   jq -e '
     .superagents.modelTiers.cheap = {"model":"opencode-go/deepseek-v4.1-flash","thinking":"high"}
     | if any(.superagents.modelTiers[];
         (if type == "object" then .model else . end)
         | strings | trim | ascii_downcase | startswith("opendesign-go/")
       ) then .
       else del(.superagents.extensions[]? | select(. == "~/.local/bin/pi-opendesign-go-reasoning.ts"))
       end
   ' "$config" > "$tmp" &&
   mv -- "$tmp" "$config"
   ```

3. `cheap` と `extensions` を確認する。

   ```bash
   jq '.superagents' ~/.pi/agent/extensions/subagent.d/pigs/config.json
   ```

推論拡張は `opendesign-go` への送信にしか作用しないため、登録が残っていても新しい既定の tier には影響しない。
全ランチャーの tier 設定を置き直す場合は、手順 2 の代わりに `zsh scripts/setup_pi_superagents.zsh`（`--if-absent` なし）を実行する。この場合も手順 1 は必要。

GPT-6 Luna には Pi 0.99.1 以上が必要。
GPT-6.2 Sol は Pi 1.5.2 の同梱カタログ（bundled catalog）に無く、`pi update --models` で
取得する pi.dev のカタログにある（2026-11-18 に確認）。
GPT-6.1 Terra は Pi 1.5.2 の同梱カタログにある（Pi 1.4.0 の同梱カタログには無かった）。
Pi 1.10.0 の同梱カタログと、`pi update --models` で取得する pi.dev のカタログには
GPT-6.2 Sol と GPT-6.3 Astra がある（2026-12-14 に確認。2026-12-12 に保存したカタログには
GPT-6.3 Astra が無かった。下の「GPT-6 ランチャーを初めて使う前に」を参照）。
利用前に `pi --version` を確認し、ログイン後に各モデルが `openai-codex` 行にあることを確認する。

```bash
pi --version
pi --list-models gpt-6.3-astra
pi --list-models gpt-6.1-terra
pi --list-models gpt-6.2-sol
pi --list-models gpt-6-luna
```

モデル行が無い場合は、カタログの更新（`pi update --models`）を先に行う。
`pi --list-models` は利用可能なモデルを表示するため、未認証時には Pi がモデル定義を
持っていても `openai-codex` 行は表示されない。4 ランチャーは `--thinking xhigh` で起動する。子 Pi の
`cheap` / `balanced` / `max` tier はランチャーごとに GPT-6 Luna / GPT-6.2
Sol / GPT-6.3 Astra / GPT-6.1 Terra を割り当てる（`pigs` の `cheap` だけは OpenCode Go の
`deepseek-v4.1-flash`。下表を参照）。

agent-runner の Pi・Codex の担当は、雛形 `.devcontainer/agent-runner.toml` の agent 設定の `model` を Pi の `--model` と Codex の `-m` に渡す。

#### GPT-6 ランチャーを初めて使う前に

`pigs` の親 Pi と 4 ランチャーの `balanced` tier（`pigs`・`pigl` は `max` tier も）は
`openai-codex/gpt-6.2-sol`、`piga` の親 Pi と `max` tier は `openai-codex/gpt-6.3-astra` を使う。
`pigt` の親 Pi は `gpt-6.1-terra`、`pigl` の親 Pi は `gpt-6-luna` のままで変わらない。
共通ヘルパの起動前の tier の確認は通信せず、手元のモデル定義
（同梱カタログ・`models.json`・保存済みのカタログ `~/.pi/agent/models-store.json`）だけを読む。
手元のモデル定義に無いモデルがあると、4 ランチャーは `openai-codex/gpt-6.2-sol` などを
解決できないと表示し、Pi を起動せずに終了コード 1 で終わる。
Pi 1.10.0 では両方のモデルが同梱カタログにあるので、ランチャーと tier 設定を置けば足りる。
同梱カタログにモデルが無い版の Pi（Pi 1.5.2 の GPT-6.2 Sol など）では、保存済みのカタログが
無いか、そのモデルの追加前に保存したもの（GPT-6.3 Astra なら 2026-12-12 に保存したものにも
無かった）だと止まる。既存の OAuth 認証を引き継いだ環境がこれに当たる。

1. ランチャー `~/.local/bin/pigs`・`piga`（`pigl`・`pigt` も使う場合はそれらも）:
   コンテナ作成／リビルド時に `install_beforehand.bash` が置く。リビルドしない既存環境では、
   更新済みの親リポジトリのルートで下の `install` を実行する
2. tier 設定 `~/.pi/agent/extensions/subagent.d/<launcher>/config.json`: リビルド時に置く。
   既存環境では `setup_pi_superagents.zsh` を `--if-absent` を付けずに実行して置き直す
   （既存の tier 設定はバックアップしてから置き直す。`--if-absent` では既存の tier 設定が
   更新されない）
   置き換わるのはモデルを変えた 4 ランチャーだけではない。リポジトリの
   `.devcontainer/pi-superagents/<launcher>.json` と内容が違うすべてのランチャー
   （例: `pigod`）が退避してから置き換わる。設定画面で自分が足した `modelTiers` 以外の
   項目（`superagents.commands` など）は置き換えた後の `config.json` から消えるので、
   退避した `config.json.bak.<日時>` から書き戻す（`modelTiers` は置き換えた後の値のまま
   にする）。退避と置き換えた後の設定は、次のように `jq` で比べられる。

   ```bash
   d=~/.pi/agent/extensions/subagent.d/pigod
   diff <(jq -S 'del(.superagents.modelTiers)' "$d/config.json.bak.<日時>") \
        <(jq -S 'del(.superagents.modelTiers)' "$d/config.json")
   ```

3. モデルカタログ: 下の `pi --list-models` で行が無ければ、`pi update --models` で pi.dev の
   カタログを取得し、`models-store.json` に保存する。対象を付けない `pi update` は Pi 本体だけを
   更新し、カタログは更新しない。Pi 1.10.0 では GPT-6.2 Sol と GPT-6.3 Astra が同梱カタログに
   あるので要らない

```bash
mkdir -p ~/.local/bin
install -m 0755 .devcontainer/pigs ~/.local/bin/pigs
install -m 0755 .devcontainer/piga ~/.local/bin/piga
zsh scripts/setup_pi_superagents.zsh
pi --version
pi --list-models gpt-6.2-sol
pi --list-models gpt-6.3-astra
```

`pi --list-models` の検索は fuzzy search なので、provider が `openai-codex`、ID が
`gpt-6.2-sol`・`gpt-6.3-astra` と完全に一致する行があることを確かめる（`pigt` も使う場合は、
同じ手順で `gpt-6.1-terra` の行を確かめる）。起動前の確認は ID の部分一致を
成功にしないので、似た ID の行では足りない。行が無い場合は、ログイン（`/login openai-codex`）と
Pi の版を確かめる。ログイン済みでも行が無ければ手順 3 を行う。

### SuperGrok / X Premium の Grok 4.7 ランチャー

| launcher | Provider / Model |
|---|---|
| `pixg` | `xai/grok-4.7` |

`pixg` の親 Pi と `max` tier は SuperGrok または X Premium
サブスクリプションの xAI OAuth 認証を使い、`cheap` / `balanced` tier の
子 Pi は OpenCode Go の `deepseek-v4.1-flash` を使う。`XAI_API_KEY` は
不要で、xAI API のキー課金には接続しない。
初回だけ素の `pi` を起動して `/login xai` を実行し、
`Sign in with SuperGrok or X Premium` からログインする。OAuth 情報は
`~/.pi/agent/auth.json` に保存される。`~/.pi` は Dev Container に bind mount
されているため、リビルド後もログイン状態を保持する。認証は対話操作が必要で、
`postCreateCommand` から自動ログインしない。xAI が未認証なら、
`pixg` はログイン手順を表示して起動前に終了する。
子 Pi が使う OpenCode Go の資格情報は `setup_pi_opencode_go.zsh` が
`auth.json` に書いた api_key を共有する（`OPENCODE_API_KEY` でもよい）。どちらも
無い環境では、起動前の tier の確認が `cheap` / `balanced` tier の資格情報が無い
ことを表示し、`pixg` は起動しない。

Grok 4.7 と DeepSeek V4.1 Flash は Pi の組み込みカタログにあるため、
`pi-models.json` への定義追加は不要である。ログイン後にそれぞれのモデルを
確認する。

```bash
pi --list-models xai
pi --list-models deepseek-v4.1-flash
```

モデル行が無い場合は、先にカタログを更新し（`pi update --models`）、それでも無ければ Pi を更新する。`pi --list-models` は利用可能なモデルを
表示するため、未認証時には Pi がモデル定義を持っていても該当する
プロバイダの行は表示されない。`pixg` は `--thinking xhigh` で起動する。
Grok 4.7 の thinking level は `low` / `medium` / `high` / `xhigh` で、
`xhigh` が実際の最大値である。子 Pi は `cheap` / `balanced` が
`opencode-go/deepseek-v4.1-flash` の `high`、`max` が `xai/grok-4.7` の
`xhigh` を使う。未認証時に別モデルへ自動フォールバックはしない。

### Vertex AI の Gemini ランチャー（#578・#680）

| launcher | Provider / Model | thinking |
|---|---|---|
| `pigemf` | `google-vertex/gemini-3.8-flash` | `high` |
| `pigemp` | `google-vertex/gemini-3.1-pro-preview` | `high` |

どちらのランチャーも Pi の native Google Vertex AI adapter と Application Default
Credentials（ADC）を使う。Gemini API 用の `google` provider ではない。
どちらのモデルも Pi 1.3.0 の bundled catalog にあり、独自のモデル定義は追加しない。
thinking level はどれも `low` / `medium` / `high` で、`high` が実際の最大値である。

`gemini-3.8-flash`・`gemini-3.1-pro-preview` は、Google の
[Flex PayGo 対応モデル一覧](https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/flex-paygo)
で `global` endpoint の対象（2026-10-15 更新）。location を変更する場合は、利用するモデルの対応先を確認する。

起動時の環境変数は次の順で決める（空文字も未設定として扱う）。

- project: `GOOGLE_CLOUD_PROJECT` → `GCLOUD_PROJECT` → `hobby-372711`
- location: `GOOGLE_CLOUD_LOCATION` → `global`
- ADC パス: 非空の `GOOGLE_APPLICATION_CREDENTIALS` →
  `auth.json` の `google-vertex.env.GOOGLE_APPLICATION_CREDENTIALS`。
  どちらも無ければ Pi に通常の ADC 解決を任せる。他の環境変数はそのまま引き継ぐ
- `GOOGLE_CLOUD_API_KEY` だけをランチャーのプロセスツリーから外す。
  呼び出し元のシェル、素の `pi`、他のランチャーには影響しない

ADC は利用者が事前に用意する。ランチャーは credential ファイルの存在・有効性を
確認せず、ログイン、gcloud の実行、トークンの取得・保存を行わない。
ADC が無い状態でも Pi まで起動し、認証の解決とエラー表示は Pi に任せる。
Pi の `/login google-vertex` で保存したサービスアカウントの ADC パスも利用する。
保存済みパスは同じ snapshot から取り出して、このプロセスツリーの環境へ渡す。
パスをコマンドとして実行したり、資格情報ファイルを調べたりはしない。
必要なら使うシェルで project / location や別の ADC パスを指定する。
明示した非空の ADC パスが優先され、保存済み project / location は引き継がない。

```bash
export GOOGLE_CLOUD_PROJECT=your-project
export GOOGLE_CLOUD_LOCATION=global
# サービスアカウントの ADC ファイルを使う場合だけ指定する:
export GOOGLE_APPLICATION_CREDENTIALS=/path/to/credentials.json
pigemf
pigemp --session 'session with spaces.jsonl'
```

環境変数の API key を外すだけでは、Pi が優先する `auth.json` の保存済み key や
`models.json` の `apiKey` が使われ得る。そのため、この 2 ランチャーだけは、
起動時に `auth.json` を設定として解析し、全 provider の `type: "oauth"` の entry を
除外する。他 provider の非 OAuth entry は保持し、`google-vertex` を
`{type: "api_key", key: "gcp-vertex-credentials"}` に置き換えた読み取り専用の overlay を、
既存の bwrap namespace 内へ重ねる。保存済み Vertex env から残すのは ADC パスだけで、
marker entry の `env` に保持する。この文字列は key / token ではなく、Pi native adapter が
API key として送信せず ADC を使うための marker である。marker の key 分岐では saved env が
SDK に渡らないため、ADC パスは前述の実効環境へも渡す。
`!command` などの保存済み Vertex key は実行しない。
既存の `auth.json` を上書きせず、内容や overlay をログ・argv・namespace 外のディスクへ
出さない。`auth.json` が未作成の場合だけ、mount 先として空の JSON オブジェクト `{}` を
mode `0600` で作る。同時起動時も既存ファイルは置き換えず、資格情報は書き込まない。
解析に失敗した場合は秘密を含まない案内で起動を止める。

子 Pi も同じ namespace と overlay を継承する。auth の重ね先は
`PI_CODING_AGENT_DIR`（`~/` と相対パスも対応）に従い、子の cwd が変わっても
同じ場所を読むようプロセス内で絶対パスにする。tier config の重ね先は、
拡張の読み先である HOME 基準の共有パスのままである。

**読み取り専用 overlay の注意:** Pi は起動時やモデル切替時にも OAuth を更新する。
読み取り専用の snapshot では更新後の token を保存できず、refresh token が差し替わると
元の認証が使えなくなる可能性があるため、期限内の OAuth entry も含めて除外する。
この 2 ランチャー内では保存済み OAuth credential を使えない。それを使う provider は
素の `pi` または既存の対応ランチャーで利用する。`auth.json` は全 provider で読み取り専用
なので、`/login`・`/logout` も素の `pi` で行う。
重ねるのは `auth.json` だけで、settings・sessions とそれらの lock は通常の保存先を使う。
初回の設定・会話も永続化し、素の `pi` や別ランチャーとの
設定更新は同じ lock を使う。これは認証先の既定を選ぶ仕組みであり、sandbox ではない。
追加引数はそのまま渡す
ため、明示的な `--api-key`・provider 変更や拡張による認証の変更までは禁止しない。

起動前には npm でインストールした Pi の実体にある bundled catalog を、
**メタデータだけ**読んで必要な exact ID を確認する。`pi --list-models` や
availability API は認証を確認するため、このガードでは使わない。古い Pi、catalog の
配置変更、必要な ID の欠落では起動を止め、fuzzy match や別モデルのメタデータを
複製するフォールバックを防ぐ。catalog の cache や独自定義で欠落を補わず、Pi 本体を
更新する。dry-run は argv だけを表示し、auth の読み取りや作成を行わない。
確かめる ID は、親 Pi のモデルと、そのランチャーの tier が使う Vertex のモデルである
（例: `pigemp` は `gemini-3.1-pro-preview` と `cheap` の `gemini-3.8-flash`）。
この catalog の確認とは別に、全ランチャーに共通の起動前の tier の確認が、子 Pi と同じ
overlay を資格情報にして、配置済みの tier 設定のモデルを子 Pi が使えるかを確かめる
（「pi-superagents のランチャー別 model tier」）。overlay の marker があるので、
google-vertex の tier は ADC を調べずに資格情報ありになる。

Vertex ランチャーの一覧と確かめる ID は、`pi-superagents-exec.zsh` の
`pi_google_vertex_models` だけで定義する。auth の overlay・catalog の確認・ADC の受け渡しは、
この一覧に載ったランチャーにだけ適用される。Vertex ランチャーを足すときは、ランチャー本体と
tier の設定に加えてこの一覧に登録し、確かめる ID を tier に合わせる。

コンテナ作成／リビルド時は実行ファイルを毎回配置する。リビルドしない既存環境では、
更新済みの親リポジトリのルートで次を実行する。認証設定やモデル定義は変更しない。

```bash
mkdir -p ~/.local/bin
install -m 0755 .devcontainer/pigemf ~/.local/bin/pigemf
install -m 0755 .devcontainer/pigemp ~/.local/bin/pigemp
zsh scripts/setup_pi_superagents.zsh --if-absent
```

`--if-absent` は共有 config と既存ランチャーの tier を保持し、新規 tier を配置する。
新規ランチャーの tier を後からリポジトリの定義に揃えたい場合は、下の更新手順を使う。

Argon 用の `pigema` は配布を終了した。既存の `~/.local/bin/pigema` と
`~/.pi/agent/extensions/subagent.d/pigema/config.json` は自動削除しない。
上記の手順で共通ヘルパーを更新すると、旧ランチャーから呼び出しても Pi の起動前に停止する。
Vertex を使い続ける場合は、目的に合わせて `pigemf` または `pigemp` を選ぶ。

**旧ランチャーの利用記録（#680）**

`gemini-4-argon` の単価は、Pi 1.3.0 の catalog で 1M トークンあたり input $2・output $10 と、
`gemini-3.8-flash`（input $0.75・output $3.75）より高い。Pi のシステムプロンプトだけで
入力が約 1 万トークンあるため、#680 の起票時の実測では 1 回の呼び出しで約 $0.02 かかった。

### pi-distill の撤去（#508）

pi-distill（ツール出力の Distillation）は廃止した。インストール対象から外す
だけでは bind mount 側の登録が残るため、`install_beforehand.bash` はリビルド時に
`pi remove npm:pi-distill` で既存環境の登録と pi 管理の npm マニフェストも
掃除する。`pi-extensions-tool-display` / `pi-extensions-i18n` が単独登録されて
いる環境でも同じステップで外す。

リビルドしない既存環境では、次を実行して登録を消し、`~/.zshrc` に残った
`PI_DISTILL_*` と `PI_EXTENSIONS_LOCALE` の export を手で取り除く。

```bash
pi remove npm:pi-distill
```

`~/.pi/agent/extensions/pi-distill/` と `~/.pi/agent/extensions/pi-tool-display/`
の設定ディレクトリ、および `~/.pi/agent/models.json` の `deepinfra-distill`
ブロックは、参照されなくなった不活性な残骸として残る。消す場合は利用者側で
削除する。手動選択用の `deepinfra` provider は残してある。

### pi-lens の撤去（#684）

pi-lens（書き込み直後の lint・整形と、`lens_diagnostics` などのツール）は廃止した。
このワークスペースで得ているものに比べて、整形による差分の混入、1 リクエストあたり
約 3,000 トークンと起動時間の増加、#655 の回避策の保守の負担が大きいためである。
インストール対象から外すだけでは bind mount 側の登録が残るため、
`install_beforehand.bash` はリビルド時に `pi remove npm:pi-lens` で既存環境の登録と
pi 管理の npm マニフェストも掃除する。撤去後も一覧かマニフェストに残っていれば、
理由を出して Dev Container の作成を止める。

`~/.pi` はホストと bind mount で共有しており、ほかのコンテナ（xrift-poc・reso-world）も
同じ登録を使う。撤去はそれらのコンテナからも pi-lens を外す。`pi remove` は共有の
`~/.pi/agent/npm/node_modules/pi-lens` を消すので、ほかのコンテナで動いている Pi を
止めてからリビルドする。ほかのリポジトリのインストーラが `npm:pi-lens` を入れたままだと、
そのコンテナを作り直したときに再登録される（usaturn/xrift-poc#16・
usaturn/create-reso-world#117 で導入をやめる）。

リビルドしない既存環境では、ほかのコンテナの Pi を止めてから次を実行する。

```bash
pi remove npm:pi-lens
```

コンテナ内の `~/.pi-lens`（pi-lens が取得した管理ツールとログ）は bind mount の
対象外で、リビルドで消える。既存の worktree や `/tmp` の下に残った
`.pi-lens-probe-home/` は、もう ignore しないので未追跡ファイルとして見える。
中身が pi-lens のログだけであることを確かめてから削除する。

### setup スクリプトを使う場面

`scripts/setup_pi.zsh`（deepinfra）、`scripts/setup_pi_opencode_go.zsh`
（opencode-go）、`scripts/setup_pi_alibaba.zsh`（alibaba）、
`scripts/setup_pi_opendesign_go.zsh`（opendesign-go）、
`scripts/setup_pi_commandcode_goat.zsh`（commandcode）は、
通常はリビルドのたびに実行するものではない。次の場面で使う。
ただし commandcode は契約停止中であり、再契約して有効なキーを用意したときだけ
`setup_pi_commandcode_goat.zsh` を使う。再有効化後のリビルドでは、
既定では配置しない `piccg`・`piccd` を戻すために同スクリプトを再実行する。

- API キーをローテーションしたとき（`setup_pi_opencode_go.zsh` が
  `auth.json` を書き換える。commandcode は環境変数参照なので
  キーのローテーションで setup スクリプトの実行は不要）
- ホスト側の `~/.pi` を作り直したとき
- `pi-models.json` を編集し、既存の `~/.pi/agent/models.json` へ反映したいとき
  （`install_beforehand.bash` は既存ファイルを上書きしないため）

いずれも冪等で、`providers` のうち対象プロバイダのエントリだけを置き換える。
`setup_pi_opencode_go.zsh` は `.devcontainer/pigo`・`.devcontainer/pigod`・`.devcontainer/pigok` を、
`setup_pi_commandcode_goat.zsh` は
`.devcontainer/piccg` と `.devcontainer/piccd` を、`setup_pi.zsh` は
`.devcontainer/pidid` を、`setup_pi_alibaba.zsh` は `.devcontainer/piaq` を
そのまま配置する。
`pigo`・`pigod`・`pigok`・`pidid`・`piaq` の内容は `install_beforehand.bash` の配置結果と一致する。
`piccg`・`piccd` は再契約時の手動配置だけに使い、同インストーラでは配置しない。
`setup_pi.zsh` は続けて `setup_pi_superagents.zsh --if-absent` を呼び、共通ヘルパと
`pidid` の tier 設定を置く（既存の tier 設定は変えない）。
`setup_pi_alibaba.zsh` も同じく `setup_pi_superagents.zsh --if-absent` を呼び、
共通ヘルパと `piaq` の tier 設定を置く（既存の tier 設定は変えない）。
`setup_pi_alibaba.zsh` は設定のコピーに key を使わないため、`MAAS_ANTHROPIC_TOKEN` が
無くても実行できる（key は `piaq` の起動時だけ必要になる）。
`setup_pi_opendesign_go.zsh` を引数なしで実行すると、キーなしで対象 provider と `piodg` を配置し、
`pi-opendesign-go-reasoning.ts` を `~/.local/bin/` に置き、同じ `--if-absent` で tier と
共通ヘルパを置く。`--extension-only` を付けると、provider の設定、ランチャー、tier 設定、
共通ヘルパには触れず、推論拡張だけを置き直す。

commandcode の 2 つのランチャを `setup_pi_commandcode_goat.zsh` が同居して
受け持つのは、両者が同じ `providers.commandcode` エントリを共有するためで
ある。スクリプトを分けると 2 本が同じエントリを全置換し合い、片方だけを
実行した時点で他方のモデル定義が `models.json` から消える。

### API トークン

`OPENCODE_API_KEY`、`OPENCODE_GO_CLAUDE_API_KEY`、`DEEPINFRA_TOKEN`、`OLLAMA_API_KEY`、`MAAS_ANTHROPIC_TOKEN`、`OPENDESIGN_GO_API_KEY`、`FIREWORKS_API_KEY`、`COMMANDCODE_API_KEY`、`TYPESAFE_API_KEY` は
永続化せず、必要なときに手動で export する。ただし、ランチャー起動セッションから runner を
使う場合に限り、`~/.zshrc` の `export NAME=VALUE` を wrapper が読む
（後述の「ランチャー起動セッションから runner を使う（#927）」）。

- `OPENCODE_API_KEY` は `pigo`・`pigod`・`pigok` の実行には不要である。bind mount した
  `auth.json` に資格情報が残るため、pi はそこから読む
  （`pi auth check --provider opencode-go` が `ready` を返す）。
  `setup_pi_opencode_go.zsh` でキーを更新するときだけ必要になる。`auth.json` にも
  環境変数にも無いと、OpenCode Go の tier を使うランチャー（`pigo`・`pigod`・`pigok`・`pixg`・`pigs`）
  は起動前の tier の確認で止まる。`ccdgo`・`ccdgok` も、`OPENCODE_GO_CLAUDE_API_KEY` が
  無いときはこの値をキーとして読む
- `OPENCODE_GO_CLAUDE_API_KEY` は `ccdgo` / `claude-opencode-go` と Kimi 用の
  `claude-opencode-go-kimi-exec` が読む。無いときは
  `OPENCODE_API_KEY`、`OPENCODE_GO_API_KEY` の順に使う（空・未設定の変数は飛ばす。
  空白だけの変数は飛ばさずに止まる）。キーは OpenCode Console で作る。子の `claude` には
  Kimi では `ANTHROPIC_AUTH_TOKEN` だけ、`ccdgo` では `ANTHROPIC_API_KEY` と
  `ANTHROPIC_AUTH_TOKEN` として渡り、`cc_launcher_unsets` を
  使う `ccdd`・`ccddg`・`ccdol` の子には渡らない。
  未設定・空、または見える ASCII 文字を含まない（全角空白などの Unicode の空白だけを含む）なら、
  値を表示せずにエラーを出して終了する。詳しくは
  「OpenCode Go のモデルで Claude Code を起動する（#867）」を参照
- `DEEPINFRA_TOKEN` は `models.json` の `apiKey` が `$DEEPINFRA_TOKEN` を
  参照するため、deepinfra を使うシェルで export しておく必要がある。
  `pidid` は未設定のまま実行するとエラーメッセージを出して終了する。
  `setup_pi.zsh` も実行時に必要とする。
  `ccdd` / `ccddg`（Claude Code を DeepInfra の Anthropic エンドポイントへ
  向けるラッパー）もこの値を読む。未設定・空、または見える ASCII 文字を含まない
  （全角空白などの Unicode の空白だけを含む）なら、値を表示せずにエラーを出して
  claude を起動しない
- `OLLAMA_API_KEY` は `claude-ollama-exec`（`claude-ollama` / `ccdol` と、agent-runner の
  `claude-code_ollama_*` が呼ぶ、Claude Code を Ollama Cloud の Anthropic
  互換 API へ向ける実行ファイル）だけが読む。使うシェルで export しておく。
  agent-runner では runner を起動する前に export する。ランチャー起動セッションでは
  `with_keys.py` が `~/.zshrc` の `export` から補う。子の `claude` には
  `ANTHROPIC_AUTH_TOKEN` としてだけ渡し、`ccdd` / `ccddg` の子には渡さない。
  未設定・空、または見える ASCII 文字を含まない（全角空白などの Unicode の空白だけを含む）なら、値を表示せずにエラーを出して終了する。キーは
  `https://ollama.com/settings/keys` で作る。詳しくは
  「Ollama Cloud の DeepSeek V4.1 Flash 1017 で Claude Code を起動する（#852）」を参照
- `MAAS_ANTHROPIC_TOKEN` は `ccda` / `claude-alibaba` と、agent-runner の
  `claude-code_alibaba_opus_max` が呼ぶ `claude-alibaba-exec`、`piaq`（と agent-runner の
  `pi_alibaba_qwen4-max_max`）が使う。`piaq` では `models.json` の `apiKey`
  （`$MAAS_ANTHROPIC_TOKEN`）から解決する。キーは Model Studio の
  コンソールで作る。`claude-alibaba-exec` の子の `claude` には `ANTHROPIC_AUTH_TOKEN`
  としてだけ渡り、`ANTHROPIC_API_KEY` には入れない。`cc_launcher_unsets` を使う
  `ccdd`・`ccddg`・`ccdol`・`ccdgo` の子には渡らない。ランチャー起動セッションから
  runner を使うときは、`with_keys.py` が `~/.zshrc` の `export` から補う。
  未設定・空、または見える ASCII 文字を含まない（全角空白などの Unicode の空白だけを
  含む）なら、値を表示せずに終了する。詳しくは
  「Alibaba Cloud Model Studio の Token Plan で Claude Code を起動する（#923）」と
  「Alibaba Cloud Model Studio の Token Plan の Qwen4 Max Preview ランチャー（#928）」を参照
- `OPENDESIGN_GO_API_KEY` は `piodg`・`claude-opendesign-go-exec` と、これらを起動する runner の担当が使う。
  setup には不要で、起動するシェルで export する。
  未設定・空・Unicode 空白だけなど見える ASCII 文字を含まない値では CLI 起動前に
  止まる。詳細は「OpenDesign Go の DeepSeek V4.1 Flash」を参照
- `FIREWORKS_API_KEY` は `claude-fireworks-exec`（`claude-fireworks` / `ccdfw` と、agent-runner の
  `claude-code_fireworks_deepseek4-flash_high` が呼ぶ）だけが読む。子の `claude` には
  `ANTHROPIC_AUTH_TOKEN` としてだけ渡り、`cc_launcher_unsets` を使うほかのランチャーの子には渡らない。
  ランチャー起動セッションから runner を使うときは、`with_keys.py` が `~/.zshrc` の `export` から補う。
  未設定・空、または見える ASCII 文字を含まない（全角空白などの Unicode の空白だけを含む）なら、
  値を表示せずにエラーを出して終了する。詳しくは
  「Fireworks AI の DeepSeek V4.1 Flash 1214 で Claude Code を起動する（#1613）」を参照
- `COMMANDCODE_API_KEY` は `DEEPINFRA_TOKEN` と同じ方式である。`models.json`
  の `apiKey` が `$COMMANDCODE_API_KEY` を参照するため、`piccg` と `piccd` を
  使うシェルで export しておく必要がある。未設定のまま実行すると
  ランチャがエラーメッセージを出して終了する。現在は契約停止中なので export しない。
  再契約時に `https://commandcode.ai/settings/keys` で有効なキーを用意し、
  `zsh scripts/setup_pi_commandcode_goat.zsh` で再有効化してから必要なときだけ export する。
  契約終了前のキーがまだ有効なら、人間が同ページで失効させる
- `TYPESAFE_API_KEY` は `tools/review_triage` の Jev（TypeSafe System One）呼び出しだけが
  読む。未設定でも Dev Container の起動と `./scripts/ci/verify-devenv.sh` は成功し、
  client は通信せずに `no_key` を返す。キーの取得（waitlist・early access）は人間が行う。
  取得手順と疎通確認は `tools/review_triage/access.rst` に書いてある

#### ランチャー起動セッションから runner を使う（#927）

ランチャー（`ccdd`・`ccddg`・`ccdgo`・`ccdgok`・`ccda`・`ccdol`・`ccdodg`・`ccdfw`）で起動したセッションは、
`cc_launcher_unsets` により親シェルの認証情報が外れている。このセッションから
agent-runner を使うときは、runner を起動するコマンドを `tools/agent_runner/with_keys.py`
経由にする。

```bash
uv run --project tools/devenv --locked python tools/agent_runner/with_keys.py -- \
  python -m tools.agent_runner run --workflow review --assign inspect=claude-code_opus_xhigh ...
```

wrapper は、自分と同じ checkout の `.devcontainer/agent-runner.toml`（雛形）を読み、
補う名前を決める。

- 補う名前: 雛形の全 agent の `env` の和集合から、`HOME`・`PATH`・`GIT_` で始まる名前を除いたもの。
  `env` に書いていない名前は補わない。`with_keys.py` 単体では、`--template` で helper に別の設定を
  渡しても、その設定だけにある名前は補わない
- 補う条件: その名前が今の環境に無いか、値が空のときだけ。値があれば上書きしない
  （通常のシェルからの起動は今と同じ）
- 読み元: `~/.zshrc`
- 読み方: shell として実行しない。1 行ずつ静的に読み、`export NAME=VALUE` だけを読む。値は
  `$` の展開・コマンド置換・`\` を含まない二重引用符の文字列、単一引用符の文字列、
  空白・引用符・`$`・`` ` ``・`\`・`;`・`|`・`&`・`<`・`>`・`(`・`)` を含まない裸の語だけを
  使う。行末の空白と `#` で始まるコメントは付けられる。それ以外の行（`$` の展開を使う
  値、関数の中の `X="${X-}"`、複数行）は無視する。
  行の形だけを見て、`if`・関数・ループなどの制御構文の中にあるかは区別しない。
  同じファイルで同じ名前が複数あれば最後の行を使う
- 出力: 補った名前と読み元だけを stderr に 1 行で出す。値は出さない。補うものが
  無ければ何も出さない
- 起動: 補った環境で `--` の後ろのコマンドを起動する。`--` の後ろが空なら usage エラー
  （終了コード 2）。runner の設定を読めないときも終了コード 2 で止まる。`~/.zshrc` を
  開けないときは、そのパスを stderr に出す。key が
  見つからない名前は補わずに起動し、agent の exec が今と同じエラーで失敗する

プロバイダごとの key の解決経路は次のとおり。wrapper が補うのは env の key だけで、
`~/.pi/agent/auth.json` や HOME の資格情報には触れない。

| 経路 | provider | key |
| --- | --- | --- |
| env | ollama | `OLLAMA_API_KEY` |
| env | deepinfra | `DEEPINFRA_TOKEN` |
| env | commandcode | `COMMANDCODE_API_KEY` |
| env | alibaba | `MAAS_ANTHROPIC_TOKEN` |
| env | opendesign-go | `OPENDESIGN_GO_API_KEY` |
| env | fireworks | `FIREWORKS_API_KEY` |
| env | google-vertex | `GOOGLE_APPLICATION_CREDENTIALS`（ADC のパス）・`GOOGLE_CLOUD_PROJECT`・`GCLOUD_PROJECT`・`GOOGLE_CLOUD_LOCATION` |
| env または `~/.pi/agent/auth.json` | opencode-go | `OPENCODE_API_KEY`・`OPENCODE_GO_API_KEY`、または `auth.json` に保存した api_key |
| `~/.pi/agent/auth.json` | openai-codex・xai | Pi の `/login` で保存した OAuth |
| HOME の資格情報 | claude-code・devin・codex・cursor | `~/.claude`・`~/.claude.json`、`~/.config/devin`、`~/.codex`、`~/.cursor`・`~/.config/cursor` など |

`alibaba` の行は `claude-alibaba-exec` だけでなく、`piaq` と agent-runner の
`pi_alibaba_qwen4-max_max` にも当たる（`piaq` は `models.json` の `apiKey` から解決する）。

wrapper を経由したランチャー起動セッションでも、`env` に挙がった key は通常のシェルから
起動したときと同じく子に届く。そのため pi の opencode-go は、`OPENCODE_API_KEY`・
`OPENCODE_GO_API_KEY` が `~/.zshrc` の `export` にあれば、通常のシェルと同じく
`~/.pi/agent/auth.json` との解決順で認証する（`pigod`・`pigok` は `OPENCODE_API_KEY` が空なら
`OPENCODE_GO_API_KEY` を入れる）。

`pigs` の `cheap` tier も `auth.json` の `opencode-go` の `api_key` または環境変数で認証する。
雛形 `.devcontainer/agent-runner.toml` の `[agents.pi_openai-codex_gpt6-sol_xhigh]` の `env` には
`OPENCODE_API_KEY` と `OPENCODE_GO_API_KEY` の両方があり、`OPENCODE_API_KEY` が空のときだけ
`pigs` が `OPENCODE_GO_API_KEY` の値を `OPENCODE_API_KEY` に入れる。

`~/.zshrc` の `OPENCODE_*`・`OPENDESIGN_GO_API_KEY` が古いと、通常のシェルと同じく認証に失敗しうる。

### pi の TUI モードと Herdr のスクロール履歴

Pi 1.0.0 から、対話 TUI の既定モードは `fullscreen` になった。このモードは
代替画面を使って会話履歴を Pi 内で管理するため、Herdr の通常のスクロール履歴に
過去の出力が残らず、コピーモードでさかのぼれない。

このリポジトリが管理する `pigo`・`pigod`・`pigok`・`piccg`・`piccd`・`pidid`・`piaq`・`piodg`・
`piga`・`pigt`・`pigs`・`pigl`・`pixg`・`pigemf`・`pigemp` は、共通ヘルパ
`pi-superagents-exec.zsh` から `pi --tui-mode regular` を起動する。regular は通常画面と
端末のスクロール履歴を使うため、画面高を超えた出力も Herdr のコピーモードで読める。
ユーザー／プロジェクトの `settings.json` は書き換えず、起動引数で指定する。
provider・model・thinking・認証確認・ランチャー別設定の分離は従来どおりで、
`--resume`・`--session`・メッセージなどの追加引数もそのまま転送する。

Dev Container の初期化／リビルドでは `install_beforehand.bash` が契約停止中の
`piccg`・`piccd` を除くラッパーを配置し、`setup_pi_superagents.zsh --if-absent` が共通ヘルパを更新する。
リビルドしない既存環境では、更新済みの親リポジトリのルートで次を実行し、
ラッパーを起動し直す。

```bash
zsh scripts/setup_pi_superagents.zsh --if-absent
```

`--if-absent` は既存のランチャー別 tier 設定を保持するが、共通ヘルパと子 Pi の
tier guard（`pi-superagents-tier-guard.ts`）は毎回置き直す。各 provider の setup スクリプトが配置するラッパーも同じヘルパを使う。
この指定はラッパーの既定値なので、追加引数に `--tui-mode fullscreen` を指定した
場合はその指定が優先される。素の `pi` の既定モードには影響しない。

### pi-superagents のランチャー別 model tier

`@teelicht/pi-superagents` は Superpowers の Plan を Pi 自身の子プロセスで実行する拡張で、子 Pi のモデルを `cheap` / `balanced` / `max` の 3 tier で選ぶ。tier の定義は拡張が `~/.pi/agent/extensions/subagent/config.json` から読むが、このパスは拡張のソースに直接書かれており、環境変数による切り替えができない。

そのためランチャーは、自分専用の設定ディレクトリを `bwrap` の mount namespace でこの共有パスへ重ねて Pi を起動する。

```
~/.pi/agent/extensions/subagent.d/pigo/config.json  →  ~/.pi/agent/extensions/subagent/config.json
```

`HOME` は変えないので git / ssh の設定の見え方には影響せず、共有ファイルを書き換えないので複数のランチャーを同時に起動しても設定が混線しない。子 Pi は namespace を継承するため、親子で同じ tier を見る。

ただし `bwrap` は `no_new_privs` を立てるため、ランチャー配下では `sudo` / `su` が使えない。sudo が要る作業は、ランチャーを通さない素の `pi` か別のターミナルで行う。

`piccg`・`piccd` は契約停止中で、以下の tier 定義だけを再契約時のために残している。
再契約して有効な `COMMANDCODE_API_KEY` を用意し、
`zsh scripts/setup_pi_commandcode_goat.zsh` でランチャーを再配置したときに使う。

| launcher | cheap | balanced | max |
|---|---|---|---|
| `pigo` | `opencode-go/muse-spark-1.3-contributor` | `opencode-go/muse-spark-1.3-contributor` | `opencode-go/deepseek-v4.1-flash` |
| `pigod` | `opencode-go/muse-spark-1.3-contributor` | `opencode-go/deepseek-v4.1-flash` | `opencode-go/deepseek-v4.1-flash` |
| `pigok` | `opencode-go/kimi-k3.2-flash` | `opencode-go/kimi-k3.2-flash` | `opencode-go/kimi-k3.2-flash` |
| `piccg` | `commandcode/meta/muse-spark-1.3-contributor` | `commandcode/meta/muse-spark-1.3-contributor` | `commandcode/deepseek/deepseek-v4.1-flash` |
| `piccd` | `commandcode/meta/muse-spark-1.3-contributor` | `commandcode/deepseek/deepseek-v4.1-flash` | `commandcode/deepseek/deepseek-v4.1-flash` |
| `pidid` | `deepinfra/deepseek-ai/DeepSeek-V4.1-Flash-1017` | `deepinfra/deepseek-ai/DeepSeek-V4.1-Flash-1017` | `deepinfra/deepseek-ai/DeepSeek-V4.1-Flash-1017` |
| `piaq` | `alibaba/qwen3.8-flash` | `alibaba/qwen4-max-preview` | `alibaba/qwen4-max-preview` |
| `piodg` | `opendesign-go/deepseek-v4.1-flash` | `opendesign-go/deepseek-v4.1-flash` | `opendesign-go/deepseek-v4.1-flash` |
| `piga` | `openai-codex/gpt-6-luna` | `openai-codex/gpt-6.2-sol` | `openai-codex/gpt-6.3-astra` |
| `pigt` | `openai-codex/gpt-6-luna` | `openai-codex/gpt-6.2-sol` | `openai-codex/gpt-6.1-terra` |
| `pigs` | `opencode-go/deepseek-v4.1-flash` | `openai-codex/gpt-6.2-sol` | `openai-codex/gpt-6.2-sol` |
| `pigl` | `openai-codex/gpt-6-luna` | `openai-codex/gpt-6.2-sol` | `openai-codex/gpt-6.2-sol` |
| `pixg` | `opencode-go/deepseek-v4.1-flash` | `opencode-go/deepseek-v4.1-flash` | `xai/grok-4.7` |
| `pigemf` | `google-vertex/gemini-3.8-flash` | `google-vertex/gemini-3.8-flash` | `google-vertex/gemini-3.8-flash` |
| `pigemp` | `google-vertex/gemini-3.8-flash` | `google-vertex/gemini-3.1-pro-preview` | `google-vertex/gemini-3.1-pro-preview` |

`piga`・`pigt` の子 Pi は `cheap` / `balanced` が `xhigh`、`max` が `max`。
`pigs` の子 Pi は `cheap` が `high`、`balanced` が `xhigh`、`max` が `max`。
`pigl` の子 Pi は全 tier が `xhigh`。`pixg` の子 Pi は DeepSeek の
`cheap` / `balanced` が `high`、Grok の `max` が `xhigh`。
`pidid` の子 Pi は全 tier が `high`（DeepInfra の資料にある最大の値。
「DeepInfra の DeepSeek V4.1 Flash 1017 ランチャー（#748）」を参照）。
`piodg`・`pigok` の子 Pi は全 tier が `high`。
`piaq` の子 Pi は全 tier が `max`（Token Plan が受け付ける最大の値。
「Alibaba Cloud Model Studio の Token Plan の Qwen4 Max Preview ランチャー（#928）」を参照）。
`pigemf`・`pigemp` は全 tier が `high`。
tier を変更するときは、リポジトリの `.devcontainer/pi-superagents/<launcher>.json` を編集してから次を実行する。`install_beforehand.bash` は既存の設定を保持するため、rebuild だけでは反映されない。

```bash
zsh scripts/setup_pi_superagents.zsh
```

`bwrap` が無い、またはランチャー用の設定が無い場合、ランチャーは起動せずに案内を出す。共有設定へ暗黙にフォールバックすると tier が警告なく混線するため。tier のモデルを子 Pi が解決できない場合も、同じ理由で起動せずに案内を出す（次の小節）。

#### 起動前の tier の確認（#758）

pi-superagents は tier のモデルを `--models <provider>/<id>:<thinking>` で子 Pi に渡す。子 Pi はこの指定を、資格情報のある（利用できる）モデルの中からしか探さない。見つからないと `Warning: No models match pattern ...` を出すだけで、Pi の既定の選び方で別の provider のモデルを使い、終了コード 0 で終わる。pi-superagents 1.14.4 は子の終了コードが 0 なら stderr を見ないため、資格情報の不足やモデル ID の誤りが、黙ったモデルの切り替え（provider・料金・thinking の変化）になる。

そこで共通ヘルパは、Pi を起動する直前に、pi-superagents が子 Pi に渡すすべての tier のモデルを確かめる。確かめる tier は、ランチャーの配置済みの tier 設定（`~/.pi/agent/extensions/subagent.d/<launcher>/config.json`）の tier と、設定に無いため pi-superagents が同梱の既定値で補う tier である（#764）。

- 同梱の既定値で補う tier も確かめる。pi-superagents は tier 設定に無い tier を、拡張に同梱した `default-config.json` の `modelTiers` で補う（`{...同梱, ...tier 設定}`。tier 設定にある tier は同梱の値を使わない）。たとえば `{"superagents":{"modelTiers":{}}}` や一部の tier だけの設定は、補われる tier のモデルを使えなければ、その tier が同梱の既定値から来たことと原因を表示して止まる。補われる tier も使えるなら、そのまま起動する
- 同梱の既定値は、親 Pi が読み込む pi-superagents（`@teelicht/pi-superagents`）から読む。Pi の SDK の package の解決（`DefaultPackageManager`。agent dir と cwd の `.pi/settings.json` の `packages`、拡張の自動探索、フィルタ）で拡張の入口を求め、そこから上へ辿って最初に `default-config.json` を持つディレクトリ（拡張が自分の同梱の設定を探すのと同じ）を使う。project の package は trust があるときだけ読み込まれ、同じ package の user の entry を置き換えるので、trust あり・なしの両方で見つけた候補をすべて確かめる。見つからない（未導入など）、`default-config.json` を読めないときは、子に渡る tier が分からないので起動しない（`pi install --approve npm:@teelicht/pi-superagents` で導入する）
- tier guard を読み込むかは、tier 設定の `superagents.extensions` で決める。無ければ pi-superagents と同じく同梱の `extensions` を使う

- 子 Pi と同じ材料で確かめる。Pi の公開 SDK（`ModelRuntime`）に、agent dir（`PI_CODING_AGENT_DIR`。無ければ `~/.pi/agent`）の `models.json`・`models-store.json`（`pi update --models` で保存したカタログ）と資格情報（`auth.json` と環境変数）を読ませ、利用できるモデルの一覧に tier の `provider/id` と一致するもの（大文字小文字は区別しない）があるかを見る。末尾の `:<thinking>` は外す。ID の部分一致は別のモデルへの切り替えなので、成功にしない
- thinking（tier の `thinking`、または model の末尾の `:<thinking>`）が Pi の level（`off`・`minimal`・`low`・`medium`・`high`・`xhigh`・`max`）でないときも止める。子 Pi は警告だけを出して既定の thinking にし、level でない接尾辞が ID の一部として無ければ、外したモデルに解決するため
- 解決できない tier が 1 つでもあれば、tier ごとに原因（資格情報が無い、モデル ID が無い、provider が無い、資格情報はあるがそのモデルを使えない、thinking が Pi の level でない、model が provider/ID の形でない）と必要な操作を表示し、Pi を起動せずに終了する
- モデル ID が無いときの案内は、provider がカタログを取り直せるかで分かれる
  - Pi の組み込みの provider（`refreshModels` を持つ）: 今までどおり、保存済みのカタログが古い可能性を示し、`pi update --models` でカタログを更新してから `pi --list-models <provider>` で確かめるよう案内し、更新しても無い場合の手当て（ID を確かめて tier 設定を直す・Pi を更新する）をその後に書く
  - `models.json` だけで定義した provider で setup スクリプトの表にあるもの: この provider は `models.json` だけで定義していて、その定義にこのモデルが無いことを示し、リポジトリのルートで setup スクリプトを実行してリポジトリの `.devcontainer/pi-models.json` の定義を `models.json` に反映するよう案内する。スクリプト名は固定形式の行（`    setup スクリプト: zsh scripts/<スクリプト>`）で出す。反映しても無ければ、`pi --list-models <provider>` で ID を確かめて tier 設定を直すよう案内する
  - `models.json` だけで定義した provider で表に無いもの: スクリプト名と「Pi を更新」は出さず、`models.json` の定義を確かめる案内にする（ID の定義があれば ID を確かめて tier 設定を直す、無ければ定義を足すか ID を確かめて tier 設定を直す）。表にも `models.json` にも無い provider は今までどおり（ID を確かめて tier 設定を直す・Pi を更新する）
  - provider が無いとき: 表にあれば同じ setup スクリプトと固定形式の行で `models.json` への反映を案内する。表に無ければ今までどおり（`models.json` に provider の定義を反映する setup スクリプトを実行するか、tier 設定を直す）
- setup スクリプトの表（`SETUP_SCRIPTS`）は共通ヘルパの JS（`.devcontainer/pi-superagents-exec.zsh`）にあり、`opendesign-go`・`alibaba`・`commandcode`・`deepinfra` をそれぞれの setup スクリプトに対応付ける。`.devcontainer/pi-models.json` に `models.json` だけで定義する provider を足したら、この表にも setup スクリプトを足す。`opencode-go` はカタログを取り直せる組み込みの provider で、その setup スクリプトは `auth.json` に資格情報を書くので載せない
- 共通ヘルパの出力は、各行の制御文字（C0・U+007F・C1）と行区切り（U+2028・U+2029）を空白に置き換え、tier 名は先頭の空白と制御文字を取り除いて出す
- 外部に通信しない（課金 API の呼び出し・OAuth の更新・カタログの取得・package の導入をしない）。子プロセスを起動しない（package の解決は、user の npm の package が標準の配置先に無いと旧 global の配置を `npm root -g` で探し、npm が `~/.npm/_logs/` にログを作るため、確認の中では起動を塞ぐ。旧 global の配置の pi-superagents は見つからないものとして止まる）。資格情報は有無だけを見て、値を表示・保存しない。`auth.json` の key の `!command` は実行せず、key があるものとして扱う（`!command` の key を使う tier の provider には、子 Pi の tier guard を求める。「子 Pi の tier guard（#765）」を参照）。`$VAR` を含む key は、その環境変数が空なら保存済みの key が無いものとして扱う（Pi が key を解決した結果と同じ）。ファイル（lock を含む）を作らない
- Vertex ランチャーでは、子 Pi が読む `auth.json` の overlay（OAuth を外し、google-vertex を marker にしたもの）で確かめる。google-vertex の tier は marker により、ADC を調べずに資格情報ありになる。OAuth で認証する provider の tier は、このランチャーでは資格情報なしになる
- Pi の SDK を読み込めない、SDK が渡した資格情報・カタログを使わない（Pi の更新で API が変わったなど）、tier 設定や `auth.json` を JSON として読めないときは、確かめられないので起動しない。素の `pi` はこの確認をしない
- dry-run（`PI_SUPERAGENTS_LAUNCHER_DRY_RUN=1`）では確かめない。同梱の既定値を探すため、tier の無い設定でも SDK を読み込む
- 起動ごとに Pi の SDK を読み込むため、起動が 1 秒ほど遅くなる

ランチャーはリポジトリのファイルではなく、配置済みの `~/.local/bin/pi-superagents-exec.zsh`（ランチャーと同じディレクトリのもの）を読む。共通ヘルパの変更を効かせるには、リポジトリのルートで `zsh scripts/setup_pi_superagents.zsh` を 1 回実行する（またはこのスクリプトを呼ぶ provider の setup。共通ヘルパは毎回置き直される）。

agent-runner がランチャーを起動するエージェント（`pi_openai-codex_gpt6-sol_xhigh`・`pi_xai_grok4_xhigh`・`pi_opencode-go_deepseek4-flash_high`・`pi_google-vertex_gemini3-flash_high` など）も、同じ確認を通る。runner は `agent-runner.toml` の `env` に挙げた環境変数だけを渡すので、tier の provider の資格情報は `auth.json` に保存しておくか、`env` に挙げた変数で見えるようにする。止まった試行を runner は失敗として報告する（案内に `/login` や `OAuth` を含むときは `awaiting_authentication`、それ以外は `response_failed`）。

確かめるのは起動の時点の状態で、次は確かめない。

- 起動した後の `/login`・`/logout`、tier 設定・環境変数の変更。tier guard を読み込む設定では、子 Pi の起動時に tier guard が止める
- `auth.json` の `!command` の key が子 Pi で失敗する・空を返す場合（bwrap の中では sudo などの setuid も使えない）。起動前の確認では見えないので、子 Pi の tier guard（#765）が子の中で止める
- 導入済みの候補のほかに親 Pi が読み込む pi-superagents の同梱の既定値。Pi の設定に無いもの（`pi -e` などコマンドラインで読み込むもの）と、Pi が起動のときに導入・更新するもの（未導入、または設定の版と合わない導入済みのもの）がこれに当たる。導入済みの候補が 1 つも無ければ起動しない
- 親 Pi の `--model` と、エージェントが tier を使わずに指定するモデル
- key の値の正しさ・OAuth の更新の成否・ADC の有効性・クォータ。これらはリクエストの時点のエラーになり、黙った切り替えではない

拡張が登録する provider の tier は、この確認が拡張を読み込まないため、provider が無いとして止まる（今のリポジトリの tier には無い）。

#### 子 Pi の tier guard（#765）

起動前の確認は `auth.json` の key の `!command` を実行しない。そのコマンドが子 Pi で失敗する・空を出す・timeout になると、子 Pi は警告だけを出して別の provider のモデルに切り替わり、終了コード 0 で終わる。tier guard（`.devcontainer/pi-superagents-tier-guard.ts`）は、子 Pi の中で Pi が `--models` を解決した結果を見て、最初の要求を送る前に終了コード 1 で止める。pi-superagents は子の stderr をエラーとして親に返す。

- 読み込み方。リポジトリの tier 設定（`.devcontainer/pi-superagents/<launcher>.json`）の `superagents.extensions` が tier guard を挙げ、`setup_pi_superagents.zsh` が `~/.pi/agent/extensions/subagent.d/pi-superagents-tier-guard.ts` に置く。`subagent.d/` の直下は Pi の自動探索の対象外なので、親 Pi や素の `pi` は読み込まない
- 照合の規則
  - `--models` のどのパターンも解決できないと止める
  - provider を名指しした `provider/id` は、末尾の thinking level を外し、provider と ID の完全一致（大文字小文字は区別しない）を求める。別の provider にある同じ文字列の ID に解決した場合や、同じ provider の部分一致に解決した場合も止める
  - provider の無いパターンは止めない。`--models` の無い子 Pi も何もしない
  - Pi の API が変わって解決の結果を読めないとき（値の形が違う、確かめる途中で例外が起きる）も止める。例外の内容は、秘密を含みうるので表示しない（#773）
- コマンドを余分に実行しない。Pi は `!command` の結果をプロセス内でキャッシュし、tier guard は資格情報を解決し直さない。秘密の値は表示しない
- 起動前の確認の追加。tier の provider が `auth.json` に保存した `!command` の key を使うとき、配置済みの tier 設定が tier guard を読み込まない、またはファイルが無いと、理由と次の 3 つを示してランチャーを起動しない
  - `zsh scripts/setup_pi_superagents.zsh` で tier 設定と tier guard を置き直す（それまでの設定は退避される）
  - tier 設定の `superagents.extensions` に tier guard を 1 行加える（ファイルは `zsh scripts/setup_pi_superagents.zsh --if-absent` で置ける）
  - key をコマンドではなく、環境変数の参照（`"$NAME"`）か値にする
- `!command` の key を使わない環境は、古い tier 設定のままでも今までどおり起動する
- 既存の環境。rebuild の `--if-absent` は tier 設定を置き直さない。`!command` の key を使うなら、上のどれかをする

次は止めない。

- `models.json` の `apiKey` の `!command`。利用できるモデルの一覧から外れず、要求の時点の認証エラーになる
- 起動した後の会話の途中のモデルの切り替え

境界の例として、`provider/` を含めた全体の文字列を ID に持つモデルを、`provider/` を 1 つだけ付けて書いた tier は、完全一致にならないので止まる（#758 と同じ）。

#### Superpowers スキルの探索パス

pi-superagents v1.14.3 以降は、git で導入したパッケージの `package.json` にある
`pi.skills` を探索するため、Superpowers の探索パスを手動登録する必要はない。
[upstream の修正 #72](https://github.com/teelicht/pi-superagents/pull/72) は
[v1.14.3](https://github.com/teelicht/pi-superagents/releases/tag/v1.14.3) に含まれる。

##### 既存環境の更新

古い環境では、回避設定を整理する前に pi-superagents を v1.14.3 以降へ更新する。
`pi --version` は Pi 本体の版なので、拡張の版は別に確認する。
`pi list` で `npm:@teelicht/pi-superagents` の登録先・配置先を確認する。

```bash
pi --version
pi list
PI_SUPERAGENTS_ROOT="${PI_CODING_AGENT_DIR:-$HOME/.pi/agent}/npm/node_modules/@teelicht/pi-superagents"
node -e 'const p = JSON.parse(require("node:fs").readFileSync(process.argv[1], "utf8")); console.log(p.name, p.version)' "$PI_SUPERAGENTS_ROOT/package.json"
```

このパスは標準のユーザー配置を想定している。project/local 配置を利用している場合は、
`pi list` が示した対象の配置先を `PI_SUPERAGENTS_ROOT` に指定する。
期待する出力は `@teelicht/pi-superagents 1.14.3` またはそれ以降の版。
未更新のユーザー配置は、[Pi の package 管理](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/packages.md)に従い、対象を指定して更新する。

```bash
pi update npm:@teelicht/pi-superagents
```

版指定で古い npm パッケージを固定している場合は、通常の更新では pin が進まない。
その場合は `pi install npm:@teelicht/pi-superagents@1.14.3` で確認済み基準版へ
指定を変更できる。既に v1.14.3 以降なら下げる必要はない。更新後に同じ版確認を行う。

次に、#408 の撤去変更を含むリポジトリのセットアップへ更新してから、下の任意整理に進む。
新しい `scripts/setup_pi_superagents.zsh` は `~/.pi/agent/settings.json` を
作成・変更しない。旧セットアップを残したままエントリだけ削除すると、再実行で追加される。

##### 旧エントリの任意整理

既存の `git/github.com/obra/superpowers/skills` は残してもよい。
v1.14.3 の隔離検証では、自動探索と同じ絶対パスに解決され、探索リストで重複排除された。
整理したい場合だけ `~/.pi/agent/settings.json` の `skills` 配列からこの要素を削除する。
他の skills、`packages`、`theme` などは保持し、設定全体を置き換えない。
自動削除の移行処理は行わない。

##### 検証範囲

[隔離検証 #409](https://github.com/usaturn/agent-workspace/issues/409#issuecomment-5773449902)では、
pi-superagents 1.14.3 / Pi loader 0.85.1 / Superpowers 6.4.1 について、
旧エントリあり・なしと `includeProject` true・false の4条件で、
`using-superpowers`、`brainstorming`、`writing-plans`、
`subagent-driven-development`、`executing-plans` の解決と探索パスの重複排除を確認した。
これは探索 API の検証であり、実 trust 設定の変更や対話 Pi の `/sp-*` 実行確認ではない。

ランチャーごとの tier 設定の分離・setup の退避と `--if-absent`・pi-distill の撤去の回帰テスト（`.devcontainer/test-pi-superagents.bash`）は、
`./scripts/ci/verify-devenv.sh` が `tools/devenv_migration/tests/test_devcontainer_bash_suites.py` から実行する。
単独で実行する場合は、リポジトリのルートで次を実行する。

```bash
bash .devcontainer/test-pi-superagents.bash
```

## Claude Code の全画面 TUI を無効にする（#892）

Claude Code の全画面レンダラー（代替画面）は会話履歴をアプリ内で管理するため、
端末の通常のスクリーンに過去の出力が残らない。Herdr のペインで起動した場合、
Herdr のスクロールやコピーモードでは起動前のシェル出力までしか遡れず、
会話の途中経過を読み返せない。tmux のコピーモードでも同じことが起きる。
通常画面では画面高を超えた出力も端末のスクロール履歴に残るため、
Herdr のコピーモードや tmux でさかのぼれる。

会話をスクロール履歴に残すため、`devcontainer.json` の `containerEnv` に次を設定している
（Claude Code 2.1.132 以降）。

```json
{
  "CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN": "1"
}
```

`containerEnv` を使うので、cwd に関係なく、Herdr のペインや各エージェントを含む
コンテナ内のプロセスに同じ設定が渡る。ユーザー別の設定や `.devcontainer/zshrc.txt`、
`install_beforehand.bash` に同じ設定を重複して置かない。
Dev Container 外の環境（ホスト側）の Claude Code には影響しない。
`~/.claude/settings.json`（ホストと bind mount で共有）の `tui` キーも書き換えない。

### 反映と既存コンテナの移行

**人間が Dev Containers: Rebuild Container を実行する。**
`containerEnv` はコンテナ作成時に反映される。設定ファイルの保存、
installer の再実行、エージェントの再起動だけでは既存コンテナ全体に反映されない。
Rebuild 後に Herdr とエージェントを起動し直す。

Rebuild までの間は、起動時に環境変数を付けて回避できる。

```bash
CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN=1 claude
```

`/tui default` は使わない。設定 `tui` が `~/.claude/settings.json` に保存され、
このファイルはホストと bind mount で共有しているため、
ホスト側の Claude Code の設定も変わってしまう。

### Rebuild 後の確認

1. 新しいシェルと Herdr ペインで `printenv CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN` が
   `1` を返すことを確認する。
2. Herdr ペインで `claude` を起動し、画面高を超える複数行の出力
   （非 ASCII・長い行を含む）を生成する。`herdr pane current` の
   `scroll.max_offset_from_bottom` が増えることと、Herdr のスクロールや
   コピーモードで起動直後の出力まで目視で遡れることを確認する。
3. `~/.claude/settings.json` の `tui` キーが変わっていないことを確認する。

### 一時的に全画面 TUI を使う

特定のセッションだけ全画面 TUI を使いたい場合は、環境変数を外して
`CLAUDE_CODE_NO_FLICKER=1` を付けて起動する。

```bash
env -u CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN CLAUDE_CODE_NO_FLICKER=1 claude
```

`CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN` が設定されたままでは
`CLAUDE_CODE_NO_FLICKER=1` より優先されるため、両方の指定が必要になる。

### ランチャーの棚卸し

対話起動のランチャーは `CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN` を子 `claude` へ
そのまま渡す（2026-11-13 に親で値を設定して隔離環境で 8 ランチャーを起動し、
子の環境に届くことを実行確認済み）。`env -u` は指定した変数だけを外す。

| ランチャー | 起動経路 | この変数の扱い |
| --- | --- | --- |
| `ccd` / `ccdo` / `ccds` | `claude` への alias（env 操作なし） | 継承してそのまま渡る |
| `ccdd` / `ccddg` | `env "${cc_launcher_unsets[@]}" … claude` | `cc_launcher_unsets` に含まれないため渡る |
| `ccdgo` / `ccda` | 同上 | 同上 |
| `ccdol` | `env "${cc_launcher_unsets[@]}" … claude-ollama-exec` → `exec env -u OLLAMA_API_KEY … claude` | どちらの段でも外れないため渡る |
| `ccdodg` / `claude-opendesign-go` | `claude-opendesign-go-exec` → `exec env "${cc_launcher_unsets[@]}" …` → 中継 → `claude` | 除外リストに含まれないため渡る（上記8ランチャーの実測には含まない） |
| `ccdfw` / `claude-fireworks` | `claude-fireworks-exec`（`cc_launcher_unsets` の変数を `unset`）→ `exec claude` | 除外リストに含まれないため渡る（上記8ランチャーの実測には含まない） |
| `claude-ollama-exec` 直接実行 | `exec env -u OLLAMA_API_KEY … claude` | 同上 |
| `claude-alibaba-exec`（対象外） | 呼び出し元は agent-runner の `claude-code_alibaba_opus_max` のみ（headless） | 対話起動の対象外。直接実行時は `MAAS_ANTHROPIC_TOKEN` 以外の変数をそのまま渡す |

### 対象外

- `claude -p` などの非対話実行と agent-runner の headless 実行は TUI を使わないため影響しない。
- agent view から起動するバックグラウンドセッションは Claude Code の仕様で常に全画面になる。
- pi の TUI は #521 で `--tui-mode regular` 対応済み（「pi の TUI モードと Herdr のスクロール履歴」を参照）。

## Ollama Cloud の DeepSeek V4.1 Flash 1017 で Claude Code を起動する（#852）

`claude-ollama` / `ccdol`（`zshrc.txt` の関数）は、`claude-ollama-exec`
（`.devcontainer/claude-ollama-exec`。`install_beforehand.bash` が `~/.local/bin` に置く）を呼び、
Claude Code の接続先を Ollama Cloud の Anthropic 互換 API に切り替えて起動する。
ローカルの Ollama は使わず、`https://ollama.com` に直接つなぐ。`ccdol` は `--dangerously-skip-permissions` を付けて
起動し、`claude-ollama` は付けない。後ろに書いた引数（`-p` やプロンプト）は
そのまま `claude` に渡す。

| 項目 | 値 |
| --- | --- |
| 接続先（`ANTHROPIC_BASE_URL`） | `https://ollama.com` |
| 認証 | `ANTHROPIC_AUTH_TOKEN` に `OLLAMA_API_KEY` を入れる（Bearer 認証。cloud endpoint は `x-api-key` だけでは受け付けない） |
| model ID | `deepseek-v4.1-flash:1017`（fable・opus・sonnet・haiku の 4 つの tier すべて。`claude-ollama-exec` が tier ごとに別の変数で持ち、今は 4 つとも同じ値） |
| effort（`--effort`） | `high`（既定。後ろの `--effort` で変えられる） |
| 出力上限（`CLAUDE_CODE_MAX_OUTPUT_TOKENS`） | 65,536 |
| claude.ai の MCP コネクタ（`ENABLE_CLAUDEAI_MCP_SERVERS`） | `false` |
| API キーの作成 | `https://ollama.com/settings/keys` |

model ID は、直接接続で使う名前（`https://ollama.com/api/tags` の一覧）のうち、
版を固定した `deepseek-v4.1-flash:1017` を使う。無印の `deepseek-v4.1-flash` は
2026-11-08 の時点で既に別の digest を指しており、今後も別の版に移りうる。
`:cloud`・`:1017-cloud` は Ollama の CLI・アプリ向けの名前で、直接接続では使わない。

親シェルの認証情報やモデルの指定は、`ccdd` / `ccddg` と共通の `cc_launcher_unsets` で
外してから起動する。`OLLAMA_API_KEY` は `ANTHROPIC_AUTH_TOKEN` としてだけ子に渡り、
`ccdd` / `ccddg` の子には渡らない。`ANTHROPIC_API_KEY` も子に渡さない
（Ollama の連携手順が空文字を指定しているのと同じく、子は API key を持たない）。

### 起動

```bash
export OLLAMA_API_KEY="..."
ccdol
```

`zshrc.txt` は、Dev Container の作成時に `install_beforehand.bash` が `~/.zshrc` に連結する。
#852 より前に作ったコンテナには `claude-ollama` / `ccdol` が無いので、Rebuild Container で反映する。

#860 以降は、Rebuild Container で新しい `zshrc.txt` と `claude-ollama-exec` が一緒に配置される。
`~/.zshrc` は作成時に `zshrc.txt` を写したものなので、Rebuild するまでは旧 `ccdol`
（`claude` を直接起動する #852 の関数）がそのまま動く。`~/.zshrc` だけを手で更新して
`claude-ollama-exec` が `~/.local/bin` に無いままだと、`ccdol` は `command not found`
（終了コード 127）で失敗し、`claude` は起動しない。agent-runner の 2 agent も、Rebuild するまでは
`claude-ollama-exec` が無いので `launch_failed` になる。

`OLLAMA_API_KEY` が未設定・空、または見える ASCII 文字を含まない（全角空白などの Unicode の空白だけの key も、locale にかかわらず止まる）なら、key の値を表示せずにエラーを出し、
`claude` を起動しない（終了コード 1）。別の接続先で起動して成功扱いにはしない。
Claude Code は `ANTHROPIC_AUTH_TOKEN` が空か空白だけだと、保存済みの claude.ai の
OAuth トークンを接続先へ送るため、起動の前に止めている。この key の確認は
`claude-ollama-exec` にあり、関数経由でも agent-runner 経由でも同じに止まる。

`claude-ollama-exec` は `#!/bin/bash -p` で起動し、`BASH_ENV`・`ENV` のファイルを読まない。
直接実行しても親の環境（`OLLAMA_API_KEY` と `CLAUDE_CODE_EFFORT_LEVEL` 以外）は外さないので、認証情報や
モデルの指定を export したシェルからは直接使わず、`ccdol` / `claude-ollama`
（関数が `cc_launcher_unsets` で外してから呼ぶ）か agent-runner から使う。

### agent-runner から使う（#860）

雛形に次の 2 agent がある。どちらも `command` は `claude-ollama-exec`、effort は `high` で、
`--model` に渡す別名だけが違う。今は同じ DeepSeek V4.1 Flash 1017 を使う。

| agent | `--model` |
| --- | --- |
| `claude-code_ollama_opus_high` | `opus` |
| `claude-code_ollama_sonnet_high` | `sonnet` |

```bash
export OLLAMA_API_KEY="..."
uv run --project tools/devenv --locked python tools/agent_runner/with_keys.py -- \
  python -m tools.agent_runner run --workflow review --assign inspect=claude-code_ollama_opus_high ...
```

- `OLLAMA_API_KEY` は、runner を起動するシェルで起動前に export する。runner は起動時の環境から
  `agent.env` に書いた名前の値だけを子に渡すので、起動後の export は渡らない。名前に `API_KEY` を
  含むため、値はログから redact される。未設定・空・見える ASCII 文字を含まない key なら、`claude-ollama-exec` が
  `claude` を起動せずに止まり、agent の run は success にならない
- ランチャー起動セッションでは、`with_keys.py` 経由で起動すると `OLLAMA_API_KEY` が
  `~/.zshrc` の `export` から補われる。手順と読み元は「API トークン」節の
  「ランチャー起動セッションから runner を使う（#927）」を参照する
- runner の `PATH` に `~/.local/bin` が要る。Rebuild 前で `claude-ollama-exec` が無いときは
  `launch_failed` になる
- 実行したモデルは、結果の identity の model（`deepseek-v4.1-flash:1017` を含む値）で確かめる。
  `~/.claude/settings.json` などの `env` が `ANTHROPIC_DEFAULT_*_MODEL` を上書きしていると、
  別のモデルで動きうる
- 同じ役割にはどの組み合わせも並べられる（同一 agent 名の重複だけが `duplicate_agent`）。
  `exclude_same_model_as` を明示した役割間では同一モデルとして `check` が `duplicate_model` で拒否する組み合わせ:
  - `model_key` が `deepseek-v4.1-flash` のほかの DeepSeek V4.1 Flash の agent と、この 2 agent
  - この 2 agent 同士（`model_key` が同じ）
  - `claude-code_opus_xhigh`・`claude-code_sonnet_xhigh`（`model` が同じ。`opus` 同士、`sonnet` 同士）、
    または `--template` で渡す設定に定義した `model` が同じ別の agent

### 接続先の確認

起動したら `/status` で次を確かめる。

- `Anthropic base URL: https://ollama.com`
- `Model: opus (deepseek-v4.1-flash:1017[1m])`
- `Auth token: ANTHROPIC_AUTH_TOKEN`

`~/.claude/settings.json` やプロジェクトの `.claude/settings.json`・`.claude/settings.local.json`
の `env` に `ANTHROPIC_BASE_URL`・`ANTHROPIC_AUTH_TOKEN`・`ANTHROPIC_DEFAULT_*_MODEL` などが
あると、シェルの値より優先される（Ollama の連携手順にも書かれている）。`/status` が上と
違うときは、まず `settings.json` の `env` を確かめる。

### 1M のコンテキスト

このモデルのコンテキスト長は 1,048,576（`https://ollama.com/api/show`）である。
Claude Code は知らないモデル名を 200K と見なすため、4 つの tier の変数すべてに `[1m]` を
付けて `deepseek-v4.1-flash:1017[1m]` にしている。Claude Code は `[1m]` を 1M の
コンテキストとして扱う印に使い、Ollama へ送る model ID からは外す。`/status`・`/context`・
起動画面のモデル名に付く `[1m]` はこの印である。`[1m]` は変数ごとに読まれるので、
どれか 1 つでも外すと、その tier だけ 200K として扱われる。

- `/context` は 1M を分母にする（例: `37k/1m tokens`）
- 自動の compact は、会話が 1M に近づいたときに起きる
- Ollama は prompt caching に対応していないので、会話が長くなるほど毎回の入力が大きくなる。
  早めに compact したいときは、Claude Code の `CLAUDE_CODE_AUTO_COMPACT_WINDOW`
  （compact の計算に使う窓の大きさ。Claude Code のドキュメントの環境変数）を前に付けて起動する
  （例: `CLAUDE_CODE_AUTO_COMPACT_WINDOW=300000 ccdol`）

### effort と出力上限

- effort は `high` で起動する。`claude-ollama-exec` が `--effort high` を付け、後ろに書いた
  `--effort` で変えられる。Ollama は、モデルのメタデータにある名前（このモデルは
  `low`・`high`・`max`）ならそのまま適用し、無い名前はモデルの既定（`high`）にする。
  `/effort` で `medium`・`xhigh` などに変えると、`high` として扱われる
- 出力上限 65,536 は運用上の上限で、サービスの最大値ではない。モデルの最大出力トークン数は
  `/api/show` に無く、確かめられていない。指定しないと Claude Code は 32,000 を送るが、
  effort を上げると thinking も上限に数えるため、長い出力が途中で切れうる。
  65,536 が実 API で受け付けられることは確かめてある

### 対応していない機能

Ollama の Anthropic 互換 API（Anthropic compatibility）は、次に対応していない。

- `/v1/messages/count_tokens`。Claude Code は 404 を受けて推定に切り替えるので、
  `/context` などのトークン数は推定値になる
- prompt caching（`cache_control`）。送っても拒否されないが、効かない
- `tool_choice`、`metadata`、Batches API、citations、PDF の `document` ブロック、
  URL で指定した画像（Base64 の画像は使える）、ストリーミング中の `error` イベント
  （エラーは HTTP のステータスで返る）
- thinking の `budget_tokens`（受け付けるが、上限として効かない）

Ollama の Claude Code 連携手順には「Hosted WebSearch and advanced tool controls are not fully
supported」とある。WebSearch などのサーバー側のツールは、期待どおりに動かないことがある。

`-p` で起動すると、標準エラーに
`[claude-code:unrecognized_model] {"model":"deepseek-v4.1-flash:1017[1m]",...}` が 1 行出る。
Claude Code が知らないモデル名を使ったことの通知で、応答は成功する。

### 動作の確認（2026-11-08、Claude Code 2.1.319）

実 API で、通常の応答、ストリーミング、thinking、ツール（Read・Bash）の結果を受けた会話の
継続、サブエージェントの起動を確かめた。どのリクエストも `model` は
`deepseek-v4.1-flash:1017`、認証は Bearer だけ（`x-api-key` なし）だった。
1M に近い長さの会話は確かめていない。

## Fireworks AI の DeepSeek V4.1 Flash 1214 で Claude Code を起動する（#1613）

`claude-fireworks` / `ccdfw`（`zshrc.txt` の関数）は、`claude-fireworks-exec`
（`.devcontainer/claude-fireworks-exec`。`install_beforehand.bash` が `~/.local/bin` に置く）を呼び、
Claude Code の接続先を Fireworks AI の Anthropic 互換 API に切り替えて起動する。`ccdfw` は
`--dangerously-skip-permissions` を付けて起動し、`claude-fireworks` は付けない。
後ろに書いた引数（`-p` やプロンプト）はそのまま `claude` に渡す。

| 項目 | 値 |
| --- | --- |
| 接続先（`ANTHROPIC_BASE_URL`） | `https://api.fireworks.ai/inference` |
| 認証 | `ANTHROPIC_AUTH_TOKEN` に `FIREWORKS_API_KEY` を入れる（Bearer 認証） |
| model ID | `accounts/fireworks/models/deepseek-v4p1-flash-1214[1m]`（fable・opus・sonnet・haiku の 4 つの tier すべて） |
| effort（`--effort`） | `high`（既定。後ろの `--effort` で変えられる） |
| 出力上限（`CLAUDE_CODE_MAX_OUTPUT_TOKENS`） | 65,536 |
| claude.ai の MCP コネクタ（`ENABLE_CLAUDEAI_MCP_SERVERS`） | `false` |

- `[1m]` は、Claude Code がコンテキストを 1M として扱うための印で、API に送るモデル名からは外れる
- サブエージェントと小さいモデル（haiku）の要求も、同じモデルで送られる
- `FIREWORKS_API_KEY` が未設定・空・空白だけなら、値を表示せずにエラーを出して終了コード 1 で止まり、
  `claude` は起動しない。空の Bearer では、保存済みの claude.ai の OAuth トークンが接続先へ送られうるためである
- 親シェルにあるほかのモデル provider のキーやモデルの指定は、`claude-fireworks-exec` が外す
  （`cc_launcher_unsets` の変数と、`META_API_KEY`・`GOOGLE_CLOUD_API_KEY`・`OPENAI_API_KEY`・`XAI_API_KEY`・
  `GEMINI_API_KEY`・`VERTEX_AI_API_KEY`・`CURSOR_API_KEY`）。関数を通さずに直接実行しても子に渡らない
- 次のものは外さないので、export していれば子に渡る。渡したくなければ、起動する前に `unset` する
  - `CONTEXT7_API_KEY` など、モデルの provider ではないツールやサービスのキー
  - `GOOGLE_APPLICATION_CREDENTIALS`・`GOOGLE_CLOUD_PROJECT` など、モデル以外でも使う Google Cloud の設定
  - 上に挙げていない provider のキー

### 起動

```bash
export FIREWORKS_API_KEY="..."
ccdfw
```

Rebuild Container で反映する。Rebuild せずに使うときは、最新の checkout のルートで次を実行し、
`zshrc.txt` の `claude-fireworks` の関数を `~/.zshrc` に写してシェルを開き直す。
2 つのファイルは一緒に置く（古い `claude-launcher-env.sh` のままだと、`FIREWORKS_API_KEY` が元の名前でも子に渡る）。
`~/.zshrc` に `typeset -a cc_launcher_unsets=(` で始まる古い定義が残っていれば、シェルを開き直す前に、
閉じの `)` までを `zshrc.txt` の `claude-launcher-env.sh` を `source` する処理（失敗時の `return 1` を含む）に
置き換える。残したままだと、`ccdd` などほかのランチャーの子に `FIREWORKS_API_KEY` が渡る。
ステータスラインに `Fireworks AI` と出すには、`python3 scripts/setup_claude_statusline.py` も実行し直す
（しなくてもホスト名が出る）。

```bash
install -m 0755 .devcontainer/claude-fireworks-exec ~/.local/bin/
install -m 0644 .devcontainer/claude-launcher-env.sh ~/.local/bin/
```

### agent-runner から使う

agent 名は `claude-code_fireworks_deepseek4-flash_high`。既定の割り当てには入れていないので、
使うときに `--assign` で指定する。

```bash
uv run --project tools/devenv --locked python tools/agent_runner/with_keys.py -- \
  python -m tools.agent_runner run --workflow review \
  --assign inspect=claude-code_fireworks_deepseek4-flash_high ...
```

- `model` には tier の別名ではなくモデル ID を書いている。`opus` などにすると、
  `exclude_same_model_as` を指定した役割間で、`claude-code_opus_xhigh` などの別モデルの agent と重複扱いになる。
  モデルを変えるときは、`agent-runner.toml` の `model` と `claude-fireworks-exec` の `ANTHROPIC_MODEL` を両方直す
- `model_key` は `deepseek-v4.1-flash` で、ほかの provider の DeepSeek V4.1 Flash と同じモデルとして比べる
- 結果の identity の model は `deepseek-v4p1-flash-1214` になる（接頭辞は付かない）

### 使えない機能と制約

- WebSearch は使えない。API が HTTP 400 を返し、ツールのエラーになる（会話は続く）
- `/v1/messages/count_tokens` に対応していない（HTTP 404）。トークン数の表示は推定値になりうる
- 出力上限 65,536 は運用上の値で、サービスの最大値は確かめられていない。1M に近い長さの会話も確かめていない
- Anthropic の完全なモデル ID を `--model` に指定すると、その名前のまま送られる。tier の別名（`opus` など）は対象のモデルになる
- `~/.claude/settings.json` などの `env` に接続先やモデルを書いていると、そちらが優先される
- 標準エラーに `[claude-code:unrecognized_model]` の行が出るが、動作に影響しない

### 動作の確認

起動したら `/status` で `Anthropic base URL: https://api.fireworks.ai/inference` と model ID を確かめる。

2026-12-30 に Claude Code 2.1.358 で確かめた結果:

- `ccdfw -p`（改行を含む日本語のプロンプト）と agent-runner の agent のどちらも、Read ツールの結果を受けて応答した。
  runner は `FIREWORKS_API_KEY` を外したシェルから `with_keys.py` 経由で起動した
- Explore サブエージェントの起動と `--model haiku` の要求は、すべて対象のモデル名で送られ、HTTP 200 だった
- JSON 出力の `contextWindow` は 1,000,000 だった

## OpenCode Go の Kimi K3.2 Flash を Claude Code と自動実行で使う（#1599）

[Claude Code の Go 向け手順](https://opencode.ai/docs/console/harnesses/claude-code/#go)
に従い、Claude のアカウントでログイン中なら切り替える前に `/logout` する。
`OPENCODE_GO_CLAUDE_API_KEY`、`OPENCODE_API_KEY`、`OPENCODE_GO_API_KEY` の順で
最初の空でないキーを使う。見える ASCII 文字がなければ Claude を起動しない。
`claude-opencode-go-kimi-exec` は親の Claude の認証設定を外し、Go のキーを
`ANTHROPIC_AUTH_TOKEN` に設定して `https://opencode.ai/inference/go/anthropic` に接続する。
既存の `ccdgo` の接続先とモデルの割り当ては変わらない。

新規導入は Rebuild Container で配置する。既存のコンテナを手動で更新する場合は次を実行し、
`.devcontainer/zshrc.txt` の `function claude-opencode-go-kimi ccdgok` の定義を
`~/.zshrc` に反映して新しいシェルを開く。Pi は上の「Kimi K3.2 Flash の導入・更新」に従う。

```zsh
mkdir -p ~/.local/bin
install -m 0644 .devcontainer/claude-launcher-env.sh ~/.local/bin/
install -m 0755 .devcontainer/claude-opencode-go-kimi-exec ~/.local/bin/
```

```zsh
claude-opencode-go-kimi -p 'Read で projects.toml を読み、workspace のリポジトリ名を答えて'
```

通常の権限で起動するには長い名前を使う。`ccdgok` は `--dangerously-skip-permissions` で
権限確認を省くので、信頼できる作業環境に限る。どちらも `--effort high` が既定で、
追加の引数を後ろに渡せる。各モデルの別名もすべて Kimi を指す。

| 起動コマンド | agent-runner と issue-to-pr の担当名 |
|---|---|
| `pigok` | `pi_opencode-go_kimi-k3-flash_high` |
| `claude-opencode-go-kimi` / `ccdgok` | `claude-code_opencode-go_kimi-k3-flash_high` |

どちらも `model` が `kimi-k3.2-flash` なので、`exclude_same_model_as` の判定では同じモデルになる。
runner の `check`・`list` と、上の実行例で作った `audit.toml` で両者に読み取りを依頼する例を示す。

```bash
uv run --project tools/devenv --locked python -m tools.agent_runner check
uv run --project tools/devenv --locked python -m tools.agent_runner list
echo 'projects.toml を読み、workspace のリポジトリ名を答えて' > "$d/prompt.txt"
uv run --project tools/devenv --locked python tools/agent_runner/with_keys.py -- \
  python -m tools.agent_runner --template "$d/audit.toml" run --workflow audit \
  --repository "$PWD" --revision HEAD --prompt-file "$d/prompt.txt" --concurrency 2 \
  --assign inspect=pi_opencode-go_kimi-k3-flash_high,claude-code_opencode-go_kimi-k3-flash_high
```

`issue-to-pr` では対象 Issue の番号に置き換えて、必要な担当だけを指定する。
省略時は実装が `self`、設計・Spec・Plan の任意レビューは無効のまま。

```text
$issue-to-pr #123 --implement pi_opencode-go_kimi-k3-flash_high
$issue-to-pr #123 --spec-review claude-code_opencode-go_kimi-k3-flash_high
```

同じ担当名を `--design-review` と `--plan-review` にも指定できる。

## OpenCode Go のモデルで Claude Code を起動する（#867）

`claude-opencode-go` / `ccdgo`（`zshrc.txt` の関数）は、Claude Code の接続先を
OpenCode Go の Anthropic 互換 API に切り替えて起動する。`ccdgo` は
`--dangerously-skip-permissions` を付けて起動し、`claude-opencode-go` は付けない。
後ろに書いた引数（`-p` やプロンプト、`--model` など）はそのまま `claude` に渡る。
`--model` を後ろに書くと起動時の `--model opus` より後ろになるので、最後の指定が
使われる（例: `ccdgo --model sonnet`）。

`claude-opencode-go` は Claude Code の既定の permission mode（auto mode）で起動するため、
セッションの最初の要求に beta の `dangerous-tool-use-2026-09-03` が付いて OpenCode Go に
400 で拒否され、Claude Code がそれを外して再試行する。画面にはエラーが出ない
（「動作の確認」参照）。

| 項目 | 値 |
| --- | --- |
| 接続先（`ANTHROPIC_BASE_URL`） | `https://opencode.ai/zen/go` |
| 認証 | `ANTHROPIC_API_KEY` と `ANTHROPIC_AUTH_TOKEN` に同じキーを入れる（`x-api-key` で通り、Bearer だけでは 401。`ANTHROPIC_AUTH_TOKEN` は claude.ai のログインに戻らないための保険） |
| キーの解決順 | `OPENCODE_GO_CLAUDE_API_KEY` → `OPENCODE_API_KEY` → `OPENCODE_GO_API_KEY`（空・未設定の変数は飛ばし、空白だけの変数は飛ばさずに止まる） |
| effort（`--effort`） | `max`（DeepSeek は `modelSettings` の上限で `high`） |
| 出力上限（`CLAUDE_CODE_MAX_OUTPUT_TOKENS`） | 65,536 |
| claude.ai の MCP コネクタ（`ENABLE_CLAUDEAI_MCP_SERVERS`） | `false` |
| API キーの作成 | OpenCode Console |

### tier とモデル

| tier | モデル名 | model ID | context | output の上限 |
| --- | --- | --- | --- | --- |
| fable | Hy4 | `hy4[1m]` | 1,048,576 | 65,536 |
| opus（起動時） | DeepSeek V4.1 Flash | `deepseek-v4.1-flash[1m]` | 1,000,000 | 384,000 |
| sonnet | Muse Spark 1.3 Contributor | `muse-spark-1.3-contributor[1m]` | 1,048,576 | 131,072 |
| haiku | GLM 5.3 Flash | `glm-5.3-flash[1m]` | 1,000,000 | 131,072 |

起動時は opus（DeepSeek V4.1 Flash）を使う。`/model` でほかの tier に切り替えられる。
`[1m]` は Claude Code に 1M のコンテキストとして扱わせる印で、OpenCode Go へ送るときは
外れる（後述）。

### 前提

- OpenCode Go のサブスクリプションが必要である
- Muse Spark 1.3 Contributor は提供地域が限られる。OpenCode のワークスペースで
  「Allow paid endpoints that train on request data」を有効にする。無効だと Sonnet tier と、
  それを使うサブエージェントの要求が失敗する
- DeepSeek V4.1 Flash を中国から使う場合は、ワークスペースの Regions を Global にする

### 起動

```bash
export OPENCODE_GO_CLAUDE_API_KEY="..."
ccdgo
```

`-p` でプロンプトを渡す場合も同じである。

```bash
export OPENCODE_GO_CLAUDE_API_KEY="..."
ccdgo -p "テストを実行して結果を要約して"
```

`zshrc.txt` は Dev Container の作成時に `install_beforehand.bash` が `~/.zshrc` に連結する。
#867 より前に作ったコンテナには `claude-opencode-go` / `ccdgo` が無いので、
Rebuild Container で反映する。

`OPENCODE_GO_CLAUDE_API_KEY`・`OPENCODE_API_KEY`・`OPENCODE_GO_API_KEY` のどれにも
有効なキーが無い（未設定・空、または見える ASCII 文字を含まない）ときは、値を表示せずに
エラーを出して終了し、`claude` を起動しない（終了コード 1）。別の接続先で起動して
成功扱いにはしない。空白だけの変数は飛ばさずに止まるので、`OPENCODE_GO_CLAUDE_API_KEY` に
空白だけが入っていると、後ろの変数に有効なキーがあっても起動しない。

親シェルの認証情報やモデルの指定は、`ccdd` / `ccddg` / `ccdol` と共通の
`cc_launcher_unsets` で外してから起動する。`OPENCODE_GO_CLAUDE_API_KEY`・
`OPENCODE_API_KEY`・`OPENCODE_GO_API_KEY` を含む親の値は子に届かず、選んだキーだけが
`ANTHROPIC_API_KEY` と `ANTHROPIC_AUTH_TOKEN` として子に渡る。実ランチャーで、親の
`ANTHROPIC_MODEL`・`DEEPINFRA_TOKEN`・`OLLAMA_API_KEY`・`ANTHROPIC_CUSTOM_HEADERS` と
3 つのキーの変数が子の環境に無いことを確かめた。

### 認証

実 API で次を確かめた（2026-11-09、Claude Code 2.1.319）。

| 送るヘッダー | 結果 |
| --- | --- |
| `Authorization: Bearer <key>` だけ（セッションのヘッダーなし） | 400 `MissingSessionID` |
| `Authorization: Bearer <key>` だけ＋`x-claude-code-session-id` | 401 `Go requires a credential` |
| `x-api-key` だけ＋`x-claude-code-session-id` | 200 |
| Bearer と `x-api-key`（同じキー）＋`x-claude-code-session-id` | 200 |

このため認証は `x-api-key`（`ANTHROPIC_API_KEY`）で行う。`ANTHROPIC_AUTH_TOKEN` にも
同じキーを入れるのは、claude.ai のログインに戻らないようにするためである。Claude Code は
両方のヘッダーを送り、OpenCode Go は `x-api-key` で受け付ける。Go のエンドポイントは
`x-opencode-session` などのセッションのヘッダーを求めるが、Claude Code が送る
`x-claude-code-session-id` を受理するので `ANTHROPIC_CUSTOM_HEADERS` は設定しない。

Claude Code は `ANTHROPIC_AUTH_TOKEN` → `ANTHROPIC_API_KEY` → … → `/login` の順で
認証を使う。`ANTHROPIC_AUTH_TOKEN` は保存済みのログインより直ちに優先される。
`ANTHROPIC_API_KEY` だけだと、対話起動では 1 回承認するまで保存済みの claude.ai の
OAuth トークンが使われるため、このランチャーは両方に同じキーを入れる。`-p` は承認なしで
キーを使う。実際の `~/.claude`（claude.ai にログイン済み）で `-p` を実行し、キー以外の
`Authorization` が送られないことを確かめた。ログインしたままの対話起動は確かめていない。

初回の対話起動では「Detected a custom API key in your environment」
「Do you want to use this API key?」と聞かれ、既定は「No (recommended)」。キーを使うには
「Yes」へ移す。

- 「Yes」: 要求は成功する。Claude Code は `Authorization: Bearer <key>` と
  `x-api-key: <key>` の両方を送り、OpenCode Go は `x-api-key` で認証する
- 「No」: `Authorization: Bearer <key>` だけを送り、すべての要求が
  401 `Go requires a credential` で失敗する（最大 10 回再試行する）。選択は記憶され、
  `/config` の「Use custom API key」で変えられる

キーを承認すると、起動画面に
`⚠ Both ANTHROPIC_AUTH_TOKEN and ANTHROPIC_API_KEY set · auth may not work as expected`
と、`ANTHROPIC_API_KEY` を外す案内が出る。このランチャーでは同じキーを意図して両方に
入れており、要求は成功する。案内に従って `ANTHROPIC_API_KEY` を外すと Bearer だけになり、
すべての要求が 401 になる。キーを断ったときはこの警告は出ない。

OpenCode の手順は `/logout` を求めている。このランチャーは `ANTHROPIC_AUTH_TOKEN` があるので、
ログインしたままでも OAuth は送られない（ドキュメントと `-p` の実測）。ただしログインした
ままの対話起動は確かめていないので、`/logout` を勧める。

### 接続先の確認

起動したら `/status` で次を確かめる。

- `Auth token: ANTHROPIC_AUTH_TOKEN`
- `API key: ANTHROPIC_API_KEY`
- `Anthropic base URL: https://opencode.ai/zen/go`
- `Model: opus (deepseek-v4.1-flash[1m])`

`~/.claude/settings.json` やプロジェクトの `.claude/settings.json`・`.claude/settings.local.json`
の `env` に `ANTHROPIC_BASE_URL`・`ANTHROPIC_AUTH_TOKEN`・`ANTHROPIC_DEFAULT_*_MODEL` などが
あると、シェルの値より優先される。`/status` が上と違うときは、まず `settings.json` の
`env` を確かめる。

### 1M のコンテキスト

4 つの tier の model 変数すべてに `[1m]` を付けている。Claude Code は `[1m]` を 1M の
コンテキストとして扱う印に使い、OpenCode Go へ送る model ID からは外す。`/status`・
`/context`・`/model` に付く `[1m]` はこの印である。`/context` は 1M を分母にする
（Fable で `44.8k/1m tokens (4%)`）。`/model` の一覧では fable と haiku に
「(1M context)」の表示が無いが、Fable の `/context` は 1M だった。

OpenCode Go の `/v1/models` の上限は、Hy4 が context 1,048,576・input 983,010・
output 65,536、DeepSeek V4.1 Flash が context 1,000,000・output 384,000、
Muse Spark 1.3 Contributor が context 1,048,576・output 131,072、GLM 5.3 Flash が
context 1,000,000・output 131,072 である。Hy4 は入力の上限が 983,010 で 1M より少し小さい。

1M に近い長さの会話は確かめていない（費用）。

### effort と出力上限

- `--effort max` で起動し、`--settings` の `modelSettings.deepseek-v4.1-flash.maxEffortLevel = "high"`
  で opus（DeepSeek V4.1 Flash）だけを `high` に抑える。`/model` で切り替えた他の tier は
  `max` のまま。DeepSeek を `high` より上にするには、後ろの `--settings` で上限を外す
  （「DeepSeek V4.1 Flash の推論強度（#1069）」を参照）。`/v1/models` の `capabilities.reasoning.effort` は
  Hy4 が `none`・`high`、DeepSeek V4.1 Flash が `low`・`high`・`max`、
  Muse Spark 1.3 Contributor が `minimal`〜`xhigh`、GLM 5.3 Flash が `low`・`high`・`max`。
  Hy4 と Muse Spark の一覧に `max` は無いが、`max` を送った要求は 200 で受け付けられた。
  どの段階に読み替えられるかは不明である
- 出力上限 65,536 は Hy4 の出力上限に合わせた値である。Muse Spark と GLM は 131,072、
  DeepSeek V4.1 Flash は 384,000 まで出せるが、tier を切り替えても同じ 65,536 を送る
- 要求は `max_tokens: 65536`・`thinking.type: adaptive`・`stream: true` で送られ、
  `output_config.effort` は DeepSeek が `high`、他の tier が `max` になる

### 400 MissingSessionID が出たとき

Go のエンドポイントは `x-opencode-session` などのセッションのヘッダーを求めるが、
Claude Code が送る `x-claude-code-session-id` を受理する。Claude Code が
`x-claude-code-session-id` を送らなくなると `400 MissingSessionID` になる。
親シェルの `ANTHROPIC_CUSTOM_HEADERS` は `cc_launcher_unsets` で外れるので、
`zshrc.txt` の `claude-opencode-go ccdgo` の `env` に次を足す。

```zsh
ANTHROPIC_CUSTOM_HEADERS="x-opencode-session: $(cat /proc/sys/kernel/random/uuid)"
```

### 動作の確認（2026-11-09、Claude Code 2.1.319）

実 API と stub で次を確かめた。

- `/status` は上記の表示になった。初回の対話起動ではキーの承認を求められ、「Yes」で
  要求が成功した
- `-p` を tier ごとに 1 回ずつ実行し、opus → `deepseek-v4.1-flash`、fable → `hy4`、
  sonnet → `muse-spark-1.3-contributor`、haiku → `glm-5.3-flash` がすべて 200 だった。
  `/model` で fable・haiku・sonnet に切り替えて 1 通ずつ送るのも成功した
- `ccdgo -p` で Read・`Bash(echo $((6*7)))`・general-purpose サブエージェントを使う要求を
  実行し、期待どおりの答えになった。`/v1/messages` の 4 要求はすべて 200 で、
  サブエージェントも `deepseek-v4.1-flash` を使った。応答には thinking・tool_use・text の
  ブロックが入り、ツールの結果を載せた要求も 200 だった
- すべての要求で `max_tokens: 65536`・`output_config.effort: max`・
  `thinking.type: adaptive`・`stream: true`、`x-claude-code-session-id` ヘッダーがあり、
  `anthropic-beta` に `context-1m-2025-08-07` が入っていた。model ID は `[1m]` を外して
  送られた。Muse Spark と GLM は thinking のブロックを返さず、text だけだった
- 対話セッションでツールを使わない GLM 5.3 Flash（Haiku tier）の要求（セッション名）が
  200 になり、セッションに名前が付いた
- `claude-opencode-go` は 2.1.319 の既定の permission mode（auto mode）で起動する。
  セッションの最初の要求に beta の `dangerous-tool-use-2026-09-03` が付き、OpenCode Go が
  `400 invalid_request_error: safeguards: requires a native Anthropic Messages target` で
  拒否した。Claude Code はその beta を外して再試行し、画面にエラーを出さずに会話が続いた。
  `/status` の `Auto mode server: Disabled` を確認した。`ccdgo`
  （`--dangerously-skip-permissions`）の `-p` ではこの 400 は出なかった
- `-p` は標準エラーに
  `[claude-code:unrecognized_model] {"model":"deepseek-v4.1-flash[1m]",...}` を 1 行出す
  （#852 と同じ通知で、応答は成功する）
- 実ランチャーで、親の `ANTHROPIC_MODEL`・`DEEPINFRA_TOKEN`・`OLLAMA_API_KEY`・
  `ANTHROPIC_CUSTOM_HEADERS` と 3 つのキーの変数が子の環境に無いことを確かめた
- stub の `claude` で、改行・連続する空白・日本語を含む引数、`-p`、`--output-format json` が
  それぞれ 1 つの引数として届くことを確かめた。`ccdgo` は `--dangerously-skip-permissions`
  を付け、`claude-opencode-go` は付けない。後ろの `--model sonnet` はそのまま渡り、
  Claude Code は最後の `--model` を使う。キーが未設定・空・空白だけのときは終了コード 1 で
  `claude` を起動せず、呼び出し元のシェルは続く。メッセージは 3 つの変数名を出し、値は
  表示しない

確かめていないこと:

- 1M に近い長さの会話（費用）
- claude.ai にログインしたままの対話起動（上記）
- Hy4 と Muse Spark で `effort: max` が何に読み替えられるか。OpenCode Go は `max` を
  200 で受け付けた
- Muse Spark 1.3 Contributor のプライバシー設定を無効にしたときの失敗（要件は OpenCode の
  ドキュメントによる。確認に使ったワークスペースでは Sonnet tier が成功した）

## Alibaba Cloud Model Studio の Token Plan で Claude Code を起動する（#923）

`claude-alibaba` / `ccda`（`zshrc.txt` の関数）は、Claude Code の接続先を Alibaba Cloud
Model Studio の Token Plan の Anthropic 互換 API に切り替え、Qwen のモデルで起動する。
`ccda` は `--dangerously-skip-permissions` を付けて起動し、`claude-alibaba` は付けない。
後ろに書いた引数（`-p` やプロンプト、`--model` など）はそのまま `claude` に渡る。
`--model` を後ろに書くと起動時の `--model opus` より後ろになるので、最後の指定が
使われる（例: `ccda --model sonnet`）。

| 項目 | 値 |
| --- | --- |
| 接続先（`ANTHROPIC_BASE_URL`） | `https://token-plan.ap-southeast-1.maas.aliyuncs.com/apps/anthropic` |
| 認証 | `ANTHROPIC_AUTH_TOKEN` にだけキーを入れる（`ANTHROPIC_API_KEY` には入れない） |
| キー | `MAAS_ANTHROPIC_TOKEN` |
| effort（`CLAUDE_CODE_EFFORT_LEVEL`） | `max` |
| 出力上限（`CLAUDE_CODE_MAX_OUTPUT_TOKENS`） | 65,536 |
| claude.ai の MCP コネクタ（`ENABLE_CLAUDEAI_MCP_SERVERS`） | `false` |
| API キーの作成 | Model Studio のコンソール |

### tier とモデル

| tier | model ID |
| --- | --- |
| fable | `qwen4-max-preview` |
| opus（起動時） | `qwen4-max-preview` |
| sonnet | `qwen3.8-flash` |
| haiku | `qwen3.8-flash` |

起動時は opus（`qwen4-max-preview`）を使う。`/model` でほかの tier に切り替えられる。
`qwen4-max-preview` の応答の `model` は `qwen4.0-max-preview` である（実測）。

4 つの tier の model 変数に `[1m]` は付けない。1M のコンテキストの根拠が無く、
`/v1/models` は 404 を返してモデルの一覧を API から取れないためである。`[1m]` を付けると
Claude Code は 1M のコンテキストとして扱うが、確かめていない上限を表示させることになる。

### 前提

- Alibaba Cloud Model Studio の Token Plan の契約が必要である
- キーは Model Studio のコンソールで作る

### 起動

```bash
export MAAS_ANTHROPIC_TOKEN="..."
ccda
```

`-p` でプロンプトを渡す場合も同じである。

```bash
export MAAS_ANTHROPIC_TOKEN="..."
ccda -p "テストを実行して結果を要約して"
```

`zshrc.txt` は Dev Container の作成時に `install_beforehand.bash` が `~/.zshrc` に連結する。
#923 より前に作ったコンテナには `claude-alibaba` / `ccda` が無いので、Rebuild Container で
反映する。

`MAAS_ANTHROPIC_TOKEN` が未設定・空、または見える ASCII 文字を含まない（全角空白などの
Unicode の空白だけを含む）ときは、値を表示せずにエラーを出して終了し、`claude` を起動しない
（終了コード 1）。別の接続先で起動して成功扱いにはしない。

親シェルの認証情報やモデルの指定は、`ccdd` / `ccddg` / `ccdgo` / `ccdol` と共通の
`cc_launcher_unsets` で外してから起動する。`MAAS_ANTHROPIC_TOKEN` を含む親の値は子に
届かず、このキーだけが `ANTHROPIC_AUTH_TOKEN` として子に渡る。

### agent-runner から使う（#927）

雛形の `claude-code_alibaba_opus_max` は `claude-alibaba-exec`
（`.devcontainer/claude-alibaba-exec`）を呼び、同じ接続先へつなぐ。

| 項目 | 値 |
| --- | --- |
| `command` | `claude-alibaba-exec` |
| `model` | `opus` |
| `model_key` | `qwen4-max-preview` |
| `provider` | `alibaba` |
| `effort` | `max` |
| `env` | `HOME`・`PATH`・`MAAS_ANTHROPIC_TOKEN` |

`claude-alibaba-exec` は `install_beforehand.bash` が `~/.local/bin` に置く。Rebuild 前は
`~/.local/bin` に無いため、runner の run は `launch_failed` になる。
モデルの対応（fable・opus は `qwen4-max-preview`、sonnet・haiku は `qwen3.8-flash`）は
`ccda` と揃える。片方を変えるときは、もう片方も変える。

```bash
export MAAS_ANTHROPIC_TOKEN="..."
uv run --project tools/devenv --locked python tools/agent_runner/with_keys.py -- \
  python -m tools.agent_runner run --workflow review --assign inspect=claude-code_alibaba_opus_max ...
```

- `MAAS_ANTHROPIC_TOKEN` は、runner を起動するシェルで起動前に export する。runner は
  `agent.env` に書いた名前の値だけを子に渡すので、起動後の export は渡らない。
  ランチャー起動セッションでは、`with_keys.py` が `~/.zshrc` の `export` から補う
  （「API トークン」節の「ランチャー起動セッションから runner を使う（#927）」）
- `claude-alibaba-exec` は、未設定・空、または見える ASCII 文字を含まない
  `MAAS_ANTHROPIC_TOKEN` では `claude` を起動せずに終了する（終了コード 1）。
  `ccda` と同じ判定で、`ANTHROPIC_API_KEY` は子に渡さない
- 同じ役割にはどの組み合わせも並べられる（同一 agent 名の重複だけが `duplicate_agent`）。
  `exclude_same_model_as` を明示した役割間では同一モデルとして `check` が `duplicate_model` で拒否する組み合わせ:
  `model` が `opus` の `claude-code_opus_xhigh`・`claude-code_ollama_opus_high`、
  `model_key` が `qwen4-max-preview` の agent。DeepSeek V4.1 Flash の agent とは
  `model`・`model_key` のどちらも同じでないため、`exclude_same_model_as` を指定した役割間でも重複にならない

### 接続先の確認

起動したら `/status` で次を確かめる。

- `Auth token: ANTHROPIC_AUTH_TOKEN`
- `Anthropic base URL: https://token-plan.ap-southeast-1.maas.aliyuncs.com/apps/anthropic`
- `Model: opus (qwen4-max-preview)`

`API key:` の行は無い（`ANTHROPIC_API_KEY` を渡さないため）。`~/.claude/settings.json` や
プロジェクトの `.claude/settings.json`・`.claude/settings.local.json` の `env` に
`ANTHROPIC_BASE_URL`・`ANTHROPIC_AUTH_TOKEN`・`ANTHROPIC_DEFAULT_*_MODEL` などがあると、
シェルの値より優先される。`/status` が上と違うときは、まず `settings.json` の `env` を
確かめる。

### 動作の確認（2026-11-11、Claude Code 2.1.322）

curl で `/v1/messages` に 1 往復して次を確かめた。

- 接続先 `https://token-plan.ap-southeast-1.maas.aliyuncs.com/apps/anthropic` は有効である
  （#507 で撤去した旧ランチャーと同じ接続先）
- 認証は `Authorization: Bearer <key>` と `x-api-key: <key>` のどちらでも 200 になる
- `qwen4-max-preview` と `qwen3.8-flash` は 200 になる
- 両モデルとも `max_tokens` の 65,536 と 131,072 を拒否しない
- `/v1/models` は 404（`Not support`）を返す。モデル一覧は API から取れない

`ccda -p "1+1 の答えを数字だけで答えて" --model <tier> --output-format json` を tier ごとに
1 回ずつ実行し、4 つとも終了コード 0・`is_error: false`・結果は `2` だった。`modelUsage` の
モデルは fable → `qwen4-max-preview`、opus → `qwen4-max-preview`、sonnet → `qwen3.8-flash`、
haiku → `qwen3.8-flash` である。標準エラーには
`[claude-code:unrecognized_model] {"model":"qwen4-max-preview",...}` のような通知が 1 行
出る（#852・#867 と同じ通知で、応答は成功する）。

Context7（`ctx7`）の Alibaba Model Studio の文書には、Token Plan の Claude Code 向けの
接続先・ヘッダーの記述が見つからなかった（3 回の上限まで照会した）。接続先と認証は上の
実測を根拠にする。

確かめていないこと:

- `/status` の表示（上記は確認する項目として書いた）
- 対話起動（`-p` でのみ確かめた）
- 1M に近い長さの会話と、モデルのコンテキストの上限（API からは取れない）

## DSH からの移行（#800）

DSH の導入、`dsh` runtime、PR レビューの専用経路を撤去した。
雛形 `.devcontainer/agent-runner.toml` からは、`[agents.dsh-ccd]`・`[agents.dsh-go]`・
`[agents.dsh-di]` などの `runtime = "dsh"` の agent 定義と、
`[workflows.review]` の `after_run` にあった `review_run.py finalize-parent` の hook を削除している
（実行記録の追記に使う `attach-runner` は残る）。

古い `runtime = "dsh"` の定義や DSH agent 名を `--template` で渡す設定に残していると、設定エラーになる
（別の担当へ自動で切り替える処理はない）。
作業する checkout の root で `uv run --project tools/devenv --locked python -m tools.agent_runner check` と
`uv run --project tools/devenv --locked python -m tools.agent_runner list` を実行し、設定を確認する。

Dev Container の Rebuild は利用者が行う。Rebuild 後に `dsh` が新たにインストールされないことと、
レビューの担当・hook が意図した構成になっていることを確認する。
以前の環境に残る DSH のグローバルインストールやホスト側の `~/.dsh` は自動削除しない。
