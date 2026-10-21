# 個人開発環境

このディレクトリとルートのエージェント設定は、private な親リポジトリで
実ファイルとして管理する。環境構築に旧 `devenv` サブモジュールや
`setup.sh` は使用しない。

開発するリポジトリ（アプリ本体の `usaturn/maatlog` など）は `projects.toml` に登録し、
`projects/<name>/` に通常の clone として置く（`projects/` は gitignore）。
`install_beforehand.bash` は最後の手順で、一覧の各プロジェクトを clone し、clone の
root で `setup`（MaatLog では、clone の locked な依存を使った Playwright の導入）を実行する。
登録された clone を通常の開発作業ツリーにはしない（作業は clone から作った worktree で行う）。

`postCreateCommand` は `/bin/bash .devcontainer/install_beforehand.bash` である。
`.devcontainer/` を変更した場合は Dev Containers: Rebuild Container を実行する。
Herdr の復元手順は `.devcontainer/docs/herdr-session-cwd-restore.md` を参照する。

## ワークスペースの名前と状態の移行（#630）

旧 `usaturn/maatlog-poc` / `/workspaces/maatlog` から
`usaturn/agent-workspace` / `/workspaces/agent-workspace` へ切り替える。
GitHub のリネーム、ホストのフォルダ移動、コンテナ再構築、状態移行の実行、
旧 Wabun 開発環境のアーカイブは**利用者が行う**。エージェントは実 HOME を変更しない。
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
`repository` の checkout と main worktree）かどうか、`locked`/`prunable` は観測した登録の情報であり、
ロック理由や Git stderr は出力しない。

- 本体が移動済みなら、上の所有・停止・metadata 照合と資源保全を行って個別に repair する。
- 親ディレクトリが消失していても Git 登録が残る場合は、回収済みとはしない。loop は残存登録を
  `retained` として報告する。保存済み run/result と実プロセスの停止、登録と所有資源の対応を確認し、
  所有者が対象パスだけの回収を判断する。ディレクトリ不在や `prunable` だけを根拠に削除しない。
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
汎用 runner の子の成功と監査警告は別であり、厳格な受け取り入口は監査不能も拒否する。
保護しない checkout の内容の変化と登録ごとの回収（`unprotected_changes`。多くはほかのセッションの
worktree）は拒否の理由にしない（`tools/agent_runner/interfaces.rst`）。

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

### 5. 旧 Wabun 開発環境の Issue 整理

2026-10-13 の読み取りでは、下記の旧 Issue はすべて open。操作済みではない。
旧 `usaturn/wabun-rst-ulint-poc` はこの workspace の一覧に登録していないので、
この run は transfer / close / 公開側への再起票を実行しない。人が以下の推奨案を確認し、
対応先の URL と元 Issue の扱いを #630 に残してからアーカイブする。

| 旧 Issue | 推奨する扱い | 理由 |
| --- | --- | --- |
| [#58](https://github.com/usaturn/wabun-rst-ulint-poc/issues/58) | 開発環境へ transfer し、現行レビュー運用との差分を整理 | 収束・採否・終了条件は共通の運用課題。既存実装だけで全件解決とは扱わない |
| [#59](https://github.com/usaturn/wabun-rst-ulint-poc/issues/59) | 開発環境へ transfer し、CI 再開時の課題として保持 | CI の gitleaks 不在と料金停止は移行だけでは解消しない |
| [#60](https://github.com/usaturn/wabun-rst-ulint-poc/issues/60) | 現行 pr-review の許可と照合し、残差は transfer | 旧設定と現行設定の違いを確かめず一括 close しない |
| [#61](https://github.com/usaturn/wabun-rst-ulint-poc/issues/61) | 共通 repository-ownership の既知の制約として transfer | #629 の pre-push scan は入ったが、旧 Issue の全条件の解決は未確認 |
| [#62](https://github.com/usaturn/wabun-rst-ulint-poc/issues/62) | #627 の一覧・origin による所属判定を示し、旧表の置換として close を判断 | パス一覧の注記を追加する旧案ではなく、現在の所属判定へ切り替えた |
| [#64](https://github.com/usaturn/wabun-rst-ulint-poc/issues/64) | #623・#629 の統合記録と採否を示し、環境の写しの維持を終了すると記録 | 旧環境へ全機能を移植したという完了記録にはしない |
| [#23](https://github.com/usaturn/wabun-rst-ulint-poc/issues/23) | `usaturn/wabun-rst-ulint` へ元本文と出典付きで再起票 | アプリの密集入力の性能問題。private から public へ transfer できない |
| [#29](https://github.com/usaturn/wabun-rst-ulint-poc/issues/29) | `usaturn/wabun-rst-ulint` へ元本文と出典付きで再起票 | アプリの split guard の follow-up。既存公開 Issue との重複を再確認する |

同日時点で公開側の全 Issue を読んだ範囲では #23・#29 に対応する Issue は無い。
再起票の直前に全ページを再確認し、既存の対応先があれば再利用する。
transfer 先は GitHub リネーム後の `usaturn/agent-workspace`。
アーカイブは全ての処理とリンクの記録を終えた後に利用者が行う。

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

`install_beforehand.bash` の最後の手順「Preparing the projects (clone and setup)」は、
`uv run --project tools/devenv --locked python -m tools.workspace prepare` を実行する。
一覧（`projects.toml`）の各プロジェクトについて、次のように扱う。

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

## 汎用の非対話エージェント実行器（agent-runner）

端末 UI を操作せず、agent（起動方法）・role（仕事）・workflow（割り当て）の
3 層設定から CLI を起動し、同期で結果を回収する。
共通仕様は [tools/agent_runner/interfaces.rst](../tools/agent_runner/interfaces.rst) に定義する。
#560 は基盤だけを提供し、六ランタイムの具体的な adapter と agent 定義は
#565 / #566、PR レビューの接続は #568 が追加する。基盤だけの状態では
六ランタイムは「未対応」と表示される。別モデルや Herdr への暗黙の代替はしない。

### 設定と確認

個人設定は `AGENT_RUNNER_CONFIG`、絶対パスの
`XDG_CONFIG_HOME/agent-runner/config.toml`、`~/.config/agent-runner/config.toml` の順。
導入処理は後二者の場所に設定が無いときだけ
`.devcontainer/agent-runner.toml` をコピーする。既存設定は更新しない。
雛形に定義された agent・role・workflow は、雛形のファイルで確認する。

設定は雛形 < 個人設定 < `--assign role=agent1,agent2` の順で上書きする。
table は統合、配列は置換。割り当てに `self` だけを指定すると外部起動しない。
同じ役割のモデル重複、未知キー・版、不正な参照を拒否する。
fallback は設定に列挙した場合だけ試し、役割内で一つの候補を複数の担当に重複使用しない。
候補切れは fallback_exhausted と元の失敗を返す。権限設定は非対話実行だけに限定する。
資格情報の値は書かず、`env` に変数の名前を指定する。

親リポジトリの作業対象 root で実行する。

```bash
uv run --project tools/devenv python -m tools.agent_runner check
uv run --project tools/devenv python -m tools.agent_runner list
uv run --project tools/devenv python -m tools.agent_runner \
  --config /path/to/personal.toml run --workflow audit \
  --repository /path/to/repository --revision HEAD \
  --prompt-file /path/to/prompt.txt --concurrency 2 --assign inspect=agent-a
```

`--template` / `--config` はサブコマンドの前に置く。
未対応でも妥当な設定なら check/list は成功するが、run は unsupported で返す。
プロンプトはファイルから読み、adapter が stdin または依頼ファイルで渡す。
コマンド引数へ本文を埋め込まない。

### レビュアーの選び方

PR レビュー（workflow `review` の role `inspect`）のレビュアーは固定しない。
雛形の `[workflows.review.assignments.inspect]` は、指定が無いときの既定値であり、
性能を評価して決めた順位ではない。

- 依頼ごとに選ぶ: `run --workflow review` に `--assign inspect=claude-opus,devin-swe` を付ける
- いつも使う構成を変える: 個人設定の同じ節の `agents` を書き換える。
  個人設定を新しく書く場合は、この節だけ書けば雛形に重なる（配列は置換）

```toml
[workflows.review.assignments.inspect]
agents = ["claude-opus", "devin-swe"]
```

同じ役割に、同じ `model` の agent は並べられない（例: `codex` と `pi-gpt` はどちらも `gpt-6.1-sol`）。
雛形に無い agent は、個人設定の `[agents.<name>]` に定義してから指定する。
雛形の既定値を変えても、既存の個人設定には反映されない。

runtime が `codex` の担当（雛形の `codex` など）は、PR レビューの `inspect` と、
レビュー修正の `self-review`・`fix-check` に、一次担当にも fallback にも割り当てられない（#731）。
codex は `writes = false` の役割を `-s read-only` の sandbox で起動し、uv のキャッシュや
一時ディレクトリにも書けないので、pr-review・review-verify の helper を起動できない。
PR 修正ループの `start`・`check-options`、`run_roles.py`、review-verify の `dispatch.py` は、
この割り当てを起動の前に終了コード 2 で拒否する。`implement`（`workspace-write`）には使える。
agent-runner の CLI はこの割り当てを拒否しない（workflow の名前に意味を持たせない汎用の実行ツールである）。
`run --workflow review` で PR レビューを依頼するときは、codex を選ばない。

runtime が `cursor` の担当（雛形の `cursor`・`cursor-grok47`）は、`writes = false` の役割
（`inspect`・`self-review`・`fix-check`）を `-f --sandbox disabled` で起動する（#752。`writes = true` の役割は
今までどおり `-f` だけ）。シェルを使えるので、PR レビューの役割でも pr-review・review-verify の helper を実行できる。
`writes = false` は claude-code・devin・pi と同じく runner の指示であって sandbox ではない。
ほかの checkout の変更は、runner が報告する（依頼の `repository` の checkout と main worktree の変更、
監査できない登録は `outside_changes`、それ以外の checkout の内容の変化・登録ごとの回収は `unprotected_changes`）。
Cursor の sandbox の範囲と実機の確認は `tools/agent_runner/runtimes/cursor.rst` に記録している。

### DSH の標準 headless

DSH の `dsh --profile headless --patch <file> --json -` を使う
`dsh` runtime を追加した（DSH の版は「DeepSeek Harness（dsh）」の節）。
雛形の agent は `dsh-ccd`（Command Code GOAT）、`dsh-go`（OpenCode Go）、
`dsh-di`（DeepInfra の `deepseek-ai/DeepSeek-V4.1-Flash-1017`、#749）である。個人設定に定義した workflow の
`[workflows.<name>.assignments.<role>]` の `agents` に書くか、
その workflow の `run` に `--assign <role>=dsh-ccd` を付けて選ぶ。
これは Web 用の追加 plugin や旧 TUI ランチャーとは独立している。
pi agent と workflow の既定割り当ては変更しない。

PR レビュー（workflow `review` の `inspect`）では、個人設定に次を指定すれば
通常の PR 修正ループから利用できる。追加の `--assign` や手動 DSH 起動は不要。

```toml
[workflows.review.assignments.inspect]
agents = ["dsh-ccd", "dsh-go"]
```

pr-review は `--runtime dsh` を正式に扱い、自身の session 記録から正確なモデルを取得する。
保存名は provider/model ごとに分離し、同じ経路の再レビューは既存 history・判断の記録を引き継ぐ。
loop は通常 helper の prepare→complete→cleanup、成果 pair と実測 Identity の照合、after_run の成功を検査する。
認証不足や後処理失敗、停止未確認を「指摘なし」や accepted にしない。
DSH を PR 修正ループの司令塔にする対応は対象外で、`--controller-runtime dsh` は受け付けない。

GitHub の照会は認証済み親で行う。loop と通常 runner の共通 `prepare-parent` が
PR metadata・PR/参照 Issue の要件・コメント・Git bundle を固定 HEAD/base に結び付け、
読み取り専用 snapshot の descriptor を Request.prompt に渡す。子に GitHub token は渡さない。
子は digest/対象を照合してローカル bundle から private clone を作り、精読後に staged を返す。
親が停止・実測 Identity・Request/draft と現在の PR HEAD を再確認して通常 save/cleanup を行う。
staged や runner exit 0 はレビュー成功ではない。通常 runner の呼び方は
[非対話入口](../.agents/skills/pr-review/references/noninteractive.md)を参照する。

認証はそれぞれ `COMMANDCODE_API_KEY` / `OPENCODE_API_KEY` / `DEEPINFRA_TOKEN` を起動元の環境に設定し、
agent の `env` にその名前を指定する。値は TOML や argv に書かない。
実行ごとに生成する環境変数参照を patch に設定するため、共有 credentials や
プロジェクトの `.env` にある元のキーには fallback しない。
DSH 0.2.1 の headless は保存済みの credentials を読まず、key を起動時の環境、`<cwd>/.env`、
`$DSH_HOME/.env` の順に探す。runner は生成した名前を、key が無くても空の値で export する。
export した空の値は `.env` の値より優先されるので、key が無ければ `MISSING_CREDENTIAL` で
リクエストを送らずに止まる。
`OPENCODE_GO_API_KEY` への fallback は無い。OpenCode Go の endpoint は catalog を使う。

DeepInfra は DSH の pi-ai の catalog に無いので、runner が試行の patch に接続先
（`openai-completions`、`https://api.deepinfra.com/v1/openai`）、DeepSeek 用の `compat`
（`supportsDeveloperRole: false`・`thinkingFormat: deepseek`）、モデルの容量（`contextWindow` 1048576、
`maxTokens` 65536）を書く。容量と `compat` はモデルごとに確かめた値で、adapter
（`tools/agent_runner/adapters/dsh.py`）の表に無い DeepInfra のモデルは `launch_failed` で拒否する。
`dsh-di` の `effort` は `high`（DeepInfra が受け付けることを確かめた値）。
`DEEPINFRA_TOKEN` は利用するシェルで export する（`DEEPINFRA_API_KEY` などへの fallback は無い）。
export した後、親リポジトリの作業対象 root で `check` が成功し、`list` の agents に `dsh-di` が出ることを確かめ、
個人設定に定義した workflow の `run` に `--assign <role>=dsh-di` を付けて選ぶ。

```bash
uv run --project tools/devenv python -m tools.agent_runner check
uv run --project tools/devenv python -m tools.agent_runner list
uv run --project tools/devenv python -m tools.agent_runner run --workflow audit \
  --repository /path/to/repository --revision HEAD \
  --prompt-file /path/to/prompt.txt --assign inspect=dsh-di
```

個人設定は雛形に table 単位で重なり、配列は置き換わる。既存の個人設定に `[agents.dsh-di]` が無ければ、
雛形の定義がそのまま読み込まれるので、個人設定を作り直す必要は無い。`dsh-di` を常用する workflow だけ、
個人設定にその割り当ての節を書く（例: PR レビューでいつも使う）。

```toml
[workflows.review.assignments.inspect]
agents = ["dsh-di", "claude-opus"]
```

試行の保存先の `dsh/` に HOME（`home/`）・DSH_HOME（`state/`）・patch・
`TMPDIR`（`tmp/`）を作り、共有 `~/.dsh` / `~/.pi` の profile、patch、
追加プラグインを利用・上書きしない。起動元の `TMPDIR` も使わない。
標準 headless に含まれる `llm-pi-ai` を使い、追加プラグインの導入は行わない。
テレメトリ、セッション名用の追加モデル呼び出し、plugin inventory の送信を無効にする。

`home/` は uv・npm・Go などのツールのキャッシュを置く使い捨ての領域で、
停止確認後に削除し、保持しない。削除はリンクをたどらず、試行の `dsh/` の中にある
自分の所有する実ディレクトリだけを対象にする。`home/` や `dsh/` がリンクなどに
置き換わっていた場合や削除に失敗した場合は、成功にせず `sensitive_paths` に報告し、
残った `home/` も次の保持物と同じく redact する。
`state/`（セッションを含む）・patch・`tmp/`（DSH が 64 KB を超えるコマンド出力を
書き出す一時ログを含む）の通常ファイルは保持し、停止確認後に秘密値を redact する。
`tmp/` は子の `TMPDIR` なので、pytest の `*current` リンクやテストの fixture が作る
リンク・FIFO も残る。これらは内容を持たず保持する意味が無いため、停止確認後に
`tmp/` の中の通常ファイル以外（リンク・FIFO・socket など）を、エントリ自体だけ削除する。
対象は、リンクをたどらずに開けた自分の所有する実ディレクトリの中の、自分の所有する
同じデバイスのエントリに限り、リンク先や FIFO は開かない。権限は変えない。
`state/`・patch の中のリンク・特殊ファイル、リンクなどに置き換わった `tmp/`、
削除できなかったエントリ、停止未確認の `dsh/` は `sensitive_paths` に報告する。
停止を確認できないあいだは `home/` も `tmp/` の中も削除しない。

承認 policy は `never` とし、workspace-write のまま承認を必要とする操作を拒否する。
Linux Dev Container では標準 sandbox-local の runnerCommand を使い、bubblewrap に
attempt 所有の HOME/TMPDIR だけを追加 bind する。PR レビュー時は controller が確定した
対象 PR の正式レビュー directory と保存ロックの通常ファイルだけも追加する。
request/state/patch は読み取り専用 bind で、per-call の /tmp がそれらを隠さないようにする。
共有 HOME・他 PR の保存先・共有 .git 全体は writable にしない。
uv の UV_CACHE_DIR と UV_PROJECT_ENVIRONMENT は隔離 HOME 内へ固定する。
Git 操作は対象 PR directory の Request ごとの `.staging/` に作る専用 clone 内で行い、
親が通常 helper の保存・検査・cleanup を行う。正式保存先以外の新しい grant は加えない。
追加 grant は起動前に固定し、read-only の呼び出しでは適用しない。
bubblewrap 不在、不正 profile、リンク・欠落した grant は unconfined に fallback せず失敗する。
拒否後に cache/cwd/sandbox を変えて再試行しない。
承認待ちの入力には切り替えない。role の `writes` は共通仕様どおり指示であり、
DSH を読み取り専用にする sandbox の保証ではない。
対応 provider は上記の三つ。管理する起動設定の上書きを避けるため、
`args` は空だけを受け付け、非空や未対応 provider は `launch_failed` で明示的に拒否する。
`skill_sources` は role の `skills` を指定ファイルへの絶対パスとして prompt に反映し、
見つからないスキルは標準 discovery に任せる（他 adapter と同じ仕様）。

JSONL の `turn_end`、`final`、CLI の終了コードと既存 runner の停止確認を照合する。
キー無しや 401 で空の `final` が出ても `awaiting_authentication` とし、成功扱いしない。
DSH は失敗する呼び出しの前に、解決した request header まで保存セッションに書く。
保存セッションに応答が無いときは、成功と判定した turn だけを `response_failed` にし、
認証・承認・中断の判定はそのまま返す。
JSON の payload は、最終応答の全文、または本文中の `` ```json `` フェンスを
この順に読み、最初に object として読めたものにする（pi・Claude Code・Devin の adapter と同じ候補順）。
空の object、重複したキーや `NaN` を含む JSON、フェンスに入っていない前置き付きの JSON は成功にしない。
text の payload は最終応答をそのまま返す。
自身の隔離 session.v4.jsonl の id/cwd と stdout の session_id を照合し、
解決済み request header と assistant message source が一致する model/provider、同じ header の effort を観測する。
`cli_version` は `null`、`skill_versions` は空。ログが無い一般用途は Identity の unknown/null を維持するが、
通常の PR レビューでモデルが観測できなければ helper と loop は成功にしない。
指定した設定値や親の `PI_PROVIDER` / `PI_MODEL` から推測しない。

### レビューの後処理

雛形の workflow `review` は、run の終了後に後処理（`after_run`）として
pr-review の `review_run.py finalize-parent --result <result.json>`、
`attach-runner --result <result.json>` を順に呼ぶ。前者は DSH staged payload を親で保存・cleanup し、
result.json の payload を更新する（プロセスの実測 state/exit は変えない）。
各レビュアーの実行記録（`reviews/<owner>/<repo>/#<PR>-<branch>/runs/`）に、
ランナーが観測した model・effort・session・CLI の版と試行の結果を書く（#601）。
後処理が失敗・期限切れになっても run の終了コード・プロセスの実測 state は変わらず、
標準出力の JSON summary の `after_run` に結果とログのパスが出る。
止めるときは個人設定に次を書く。直接 runner を使う DSH caller は、run の後に
finalize-parent と attach-runner を順に呼ぶ。loop は親保存を必ず行うため、この設定で止まるのは
観測値の追記だけである。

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
| `reviewers = [...]` | 個人設定 `~/.config/agent-runner/config.toml` の `[workflows.review.assignments.inspect]` の `agents`。実行ごとに変えるときは `--assign inspect=agent-a,agent-b` |
| `planner = "..."` | `[workflows.fix.assignments.implement]` の `agents` |
| `detect_timeout_seconds` / `review_timeout_seconds` | `[roles.<role>]` の `deadline_seconds` |
| `[loop]` の `max_iterations` / `hold_action` | `pr-review-fix-loop` のオプション `--max-cycles` / `--hold-action` |
| 起動コマンド（`ccdo`・`dev`・`piccd`・`pigs` など） | `[agents.<id>]`。雛形に `claude-opus`・`devin-swe`・`pi-deepseek`・`pi-gpt` などが定義済み |

### 移行の手順

1. 新しい個人設定を用意する。`install_beforehand.bash` は `~/.config/agent-runner/config.toml` が無いときだけ、雛形 `.devcontainer/agent-runner.toml` をコピーする。既にあれば更新しない。既定の構成のままでよければ、書くものは無い。
2. 旧個人設定のレビュアーの構成を引き継ぎたいときは、上の表に従って新しい個人設定の該当する節を書く。同じ役割には同じ `model` の agent を並べられない。詳しくは「レビュアーの選び方」を参照する。
3. 新しい設定で足りることを確かめる。`uv run --project tools/devenv python -m tools.agent_runner check` が成功し、`list` で使う agent が見える。
4. 旧個人設定のディレクトリ `~/.config/herdr-pr-review/` は、導入処理も移行手順も上書きも削除もしない。不要になったら自分で消す。
5. 旧ラッパーの symlink は、導入処理が作らなくなっただけで、既存のものは消えない。リンク先が無くなっているので、不要なら次で消す。

   ```bash
   rm -- ~/bin/herdr-pr-review ~/bin/herdr-pr-review-launch
   ```

6. 旧ループの実行中の残り（`<親の main worktree>/.git/herdr-pr-review/locks/`、`tmp/agents/herdr-pr-review-*`、`/tmp/maatlog-pr-loop-*` のうち旧 run のもの）は自動では消えない。実行中の旧 run が無いことを確かめてから、中身を確認して手で片付ける。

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
8. `install -m 0755 .devcontainer/pigod ~/.local/bin/pigod`
9. `install -m 0755 .devcontainer/piccg ~/.local/bin/piccg`
10. `install -m 0755 .devcontainer/piccd ~/.local/bin/piccd`
11. `install -m 0755 .devcontainer/pidid ~/.local/bin/pidid`
12. `install -m 0755 .devcontainer/piga ~/.local/bin/piga`
13. `install -m 0755 .devcontainer/pigs ~/.local/bin/pigs`
14. `install -m 0755 .devcontainer/pigl ~/.local/bin/pigl`
15. `install -m 0755 .devcontainer/pixg ~/.local/bin/pixg`
16. `install -m 0755 .devcontainer/pigemf ~/.local/bin/pigemf`
17. `install -m 0755 .devcontainer/pigemp ~/.local/bin/pigemp`
18. `install -m 0755 .devcontainer/pigema ~/.local/bin/pigema`
19. `zsh scripts/setup_pi_superagents.zsh`

`--with-deps` は sudo を使うため、エージェントではなく人間が実行する。
OS 依存を省くと `libglib-2.0.so.0` が見つからず起動に失敗する
（Dev Container では `libglib2.0-0t64` を apt で導入済み）。

プラグインの有効化は `.claude/settings.json` の `extraKnownMarketplaces` と
`enabledPlugins` で行う。設定の反映には Claude Code の再起動が必要である。

## Context7 CLI（ctx7）（#725）

Context7 のドキュメントの取得は、`ctx7` CLI と `find-docs` スキル（`.agents/skills/find-docs`）で行う。Pi・Claude Code・Codex は同じ `find-docs` を読む。Context7 の MCP Server と Pi の Context7 拡張（`npm:@upstash/context7-pi`）は、このワークスペースでは使わない。2026-10-18 に usaturn/xrift-poc の Dev Container で、npx で起動する Context7 の MCP Server が `~/.npm/_npx` の壊れた展開物（`safer-buffer` の `MODULE_NOT_FOUND`）で Pi・Claude Code とも起動できなくなった。このワークスペースも同じ起動方法に頼っていたので、npx と MCP Server の起動に依存しない形にした（usaturn/xrift-poc#49 と同じ方針）。

### 導入

- `install_beforehand.bash` は、`ctx7` を `CTX7_CLI_VERSION` の版に固定して導入し、`ctx7 --version` が一致することを確かめる。導入の失敗・PATH に無い・版の不一致は、セットアップの失敗として止まる
- 実体は npm のグローバルの `node_modules` の下に入る。`~/.npm/_npx` の一時展開物は使わない
- `ctx7 setup` は実行しない。ctx7 0.8.0 の `ctx7 setup` は、`~/.claude`・`~/.claude.json`・`~/.codex/config.toml`・`~/.codex/AGENTS.md`・`~/.agents/skills` などに MCP 設定やスキルを書き込む。その多くはホストから bind mount した共有の場所で、ホストや他のコンテナにも影響する。生成されるスキルは `find-docs` とも重複する
- zsh の `update` では更新しない（下の「更新」）

再ビルドしていないコンテナには `ctx7` が無い。Rebuild Container するか、リポジトリのルートで次を実行して、`CTX7_CLI_VERSION` の版を入れる。

```bash
npm install -g "ctx7@$(sed -n 's/^readonly CTX7_CLI_VERSION="\(.*\)"$/\1/p' .devcontainer/install_beforehand.bash)"
```

### 更新

1. `npm view ctx7 version engines` で新しい版と、必要な Node.js の版を確かめる
2. `install_beforehand.bash` の `CTX7_CLI_VERSION` と、確認した日付のコメントを変える
3. 新しい版に入れ替える。上のコマンドを実行するか、Rebuild Container する。PATH 上の `ctx7` は、入れ替えるまで古い版のままである
4. `ctx7 --version` が新しい版と一致し、下の「動作確認」が通ることを確かめる
5. PR で取り込む

`ctx7` は新しい版があると、対話的な端末で `Update available` と表示し、`ctx7 upgrade` や `npm install -g ctx7@latest` を勧める。この案内には従わず、上の手順で版を変える。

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

`npm:@upstash/context7-pi` は、`~/.pi` を共有するほかのリポジトリのセットアップ（2026-10-18 時点で usaturn/xrift-poc・usaturn/create-reso-world。運用を終えた usaturn/wabun-rst-ulint-poc も、旧セットアップを再実行すれば入れる）が入れ続ける。`pi remove` で消すと、まだ移行していないリポジトリの Pi からも Context7 が外れ、そのリポジトリの次のセットアップでまた入る。このワークスペースでは共有の `~/.pi` を変えず、`.pi/settings.json` の `packages` に次の項目を置いて、プロジェクト単位で読み込みを止める。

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
- `ctx7 --version` は `CTX7_CLI_VERSION` と一致する

加えて、Pi・Claude Code で `find-docs` を使った取得を試す。Claude Code の `/mcp`・`claude mcp list` と Pi の `pi mcp list` に Context7 が無く、`google-dev-knowledge` が接続できることを確かめる。

### トラブルシュート

| 症状 | 対応 |
|---|---|
| `ctx7: command not found` | Rebuild Container するか、「導入」のコマンドを実行する。`npx ctx7` で代えない |
| セットアップが `Unexpected ctx7 version` で止まる | `command -v ctx7` で、PATH の前のほうに別の `ctx7` が無いかを確かめる |
| `⚠ Library has been redirected` と出て終了コード 1 | 表示された新しい ID でやり直す（例: `/facebook/react` → `/react/react`） |
| `Monthly quota reached`・`quota exceeded` | `CONTEXT7_API_KEY` を設定するか、`ctx7 login` を実行する |
| `Update available` と表示される | 従わない。「更新」の手順で版を変える |
| `context7` が接続の失敗のまま一覧に残る | 古い設定を読んでいる。親の main checkout を `origin/main` に更新し、エージェントを起動し直す。親の中に置いた worktree（`.claude/worktrees/` など）では、Claude Code が祖先の main checkout の `.mcp.json` も読む。ユーザースコープの設定（前の表）も確かめる |
| このワークスペースの Pi に `resolve-library-id`・`/c7-docs` が出る | project trust を確かめる。`.pi/settings.json` の項目が空配列になっていないかを確かめる |

## pi のモデル定義とランチャー

`~/.pi` は `devcontainer.json` で bind mount している。認証情報
（`~/.pi/agent/auth.json`）とモデル定義（`~/.pi/agent/models.json`）が
ホスト側に残るため、リビルド後に `scripts/setup_pi.zsh`、
`scripts/setup_pi_opencode_go.zsh`、`scripts/setup_pi_commandcode_goat.zsh`
を実行し直す必要はない。

`install_beforehand.bash` は次のものを配置する。挙動が異なるのは、
models.json だけが bind mount の内側で、他が外側にあるためである。

- `.devcontainer/pi-models.json` → `~/.pi/agent/models.json`。
  bind mount 側を正とし、ファイルが**無い場合のみ**配置する。毎回上書きすると、
  ホスト側で加えたモデル定義の変更がリビルドで失われる
- `.devcontainer/pigo` → `~/.local/bin/pigo`。`~/.local/bin` は bind mount の
  対象外でリビルドのたびに失われるため、毎回上書きで配置する
- `.devcontainer/pigod` → `~/.local/bin/pigod`。pigo と同じ理由で毎回上書き
- `.devcontainer/piccg` → `~/.local/bin/piccg`。pigo と同じ理由で毎回上書き
- `.devcontainer/piccd` → `~/.local/bin/piccd`。pigo と同じ理由で毎回上書き
- `.devcontainer/pidid` → `~/.local/bin/pidid`。pigo と同じ理由で毎回上書き
- `.devcontainer/piga`・`pigs`・`pigl` → `~/.local/bin/`。同様に毎回上書き
- `.devcontainer/pixg` → `~/.local/bin/pixg`。同様に毎回上書き
- `.devcontainer/pigemf`・`pigemp`・`pigema` → `~/.local/bin/`。同様に毎回上書き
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
この拡張も登録する。`devcontainer.json` は `PLANNOTATOR_REMOTE=1` と
`PLANNOTATOR_PORT=19432-19441` を設定し、19432〜19441 の 10 ポートを個別に転送する。
拡張は範囲内の空きポートを選ぶため、19432 が使用中でも別のポートを使える。
既存の 8000 / 3080、`~/.pi` の bind mount、認証・モデル・他のパッケージ設定、
pi-superagents のランチャー別設定は保持する。

反映作業は利用者が行う。推奨手順は **Dev Containers: Rebuild Container** を実行し、
作成／リビルド後に Pi（使っているランチャー）を起動し直すことである。
設定ファイルの保存や Pi の再起動だけでは、既存コンテナ全体に `containerEnv` は
反映されない。

リビルドしない既存環境では、利用者が次を実行する。環境変数はこの起動だけに渡す。
普段のランチャーを使う場合は、末尾の `pi` をその実行ファイル名（例: `pigs`）に置き換える。
起動済みの Pi は終了し、拡張を導入した後に起動し直す。

```bash
pi install --approve npm:@plannotator/pi-extension
env PLANNOTATOR_REMOTE=1 PLANNOTATOR_PORT=19432-19441 pi
```

レビューの手順は次のとおり。

1. pi-superagents の実行時に `usePlannotatorReview: true` を指定し、Plan レビューを依頼する。
   受付時点ではレビュー待ちであり、まだ承認されたわけではない。
2. Pi の端末に表示されるレビュー URL から、実際に使われたポートを確認する。
   リビルドしない既存環境では、VS Code の **Ports** 画面でそのポートを追加転送する。
3. Windows のブラウザーで、Ports 画面の転送先アドレス（Local Address）を開く。
   レビュー URL にパスやクエリがある場合は、その部分も付ける。
   コンテナ側の `localhost` ではなく、Windows ホストへの転送先を使う。
4. ブラウザーで Plan を確認し、承認または注釈付きの修正要求を返す。
   承認は Pi 側へ戻り、修正要求は Plan の見直しと再レビューに使われる。

画面が出ないときは、pi-superagents の `usePlannotator` が `false` に上書きされて
いないか確認する。ランチャー利用時は、共通設定に加え、実際に使う
`~/.pi/agent/extensions/subagent.d/<launcher>/config.json` も確認する。
変更する場合は必要なキーだけを調整し、既存の model tier や他の設定は残す。
19432〜19441 がすべて使用中なら、新しいレビューを開始できない。
自分の不要なレビューを終了して空きを作り、再度依頼する。無制限の同時レビューには対応しない。

remote mode はコンテナ内で `0.0.0.0` に bind する。この構成では VS Code の
ローカル転送だけを使い、Docker の公開ポート、外部共有・トンネルは追加しない。
レビュー URL を外部へ共有しない。ブラウザーの自動起動は保証しないため、
Windows の実ブラウザーでの閲覧と承認／修正要求の往復は利用者が手動で確認する。

### モデル定義の正

独自のモデル定義は `.devcontainer/pi-models.json` を単一の情報源とする。
`install_beforehand.bash` も 3 つの setup スクリプトも、定義を埋め込まずこの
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

`--thinking max` はこのモデルでも有効である。pi は `thinkingLevelMap` の
`max -> "max"` をそのまま `reasoning_effort` として送り、opencode-go はそれを
受理する。このエンドポイントが受け付ける `reasoning_effort` は `none` /
`minimal` / `low` / `medium` / `high` / `xhigh` / `max` の文字列だけで、数値は
受け付けない（`50` や `100` を送ると 400 になる）。許容値は不正値を送ったときに
エンドポイント自身が返す検証エラーで確認できる。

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

既存の `~/.pi/agent/models.json` がある環境では、初回だけ
`zsh scripts/setup_pi_commandcode_goat.zsh` を実行して `commandcode`
プロバイダを反映する必要がある。`install_beforehand.bash` は `piccg` と
`piccd` を毎回配置する一方 models.json は既存ファイルを上書きしないため、
この一度の実行を省くと `piccg` が pi の `Unknown provider "commandcode"` で
落ちる（`piccg` 自身がこれを検出して setup スクリプトの実行を案内する）。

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
他のランチャーの tier 設定は変えない。`pi --list-models deepinfra` に
`deepseek-ai/DeepSeek-V4.1-Flash-1017` の行があれば反映できている
（`authHeader: true` の provider は、トークンが無いと一覧に出ない）。

### ChatGPT Pro の GPT-6 ランチャー

| launcher | Provider / Model |
|---|---|
| `piga` | `openai-codex/gpt-6-astra` |
| `pigs` | `openai-codex/gpt-6.1-sol` |
| `pigl` | `openai-codex/gpt-6-luna` |

3 つとも親 Pi は ChatGPT Pro サブスクリプションの Codex OAuth 認証を使う。
`OPENAI_API_KEY` は不要で、OpenAI API のキー課金用 provider には接続しない。
初回だけ素の `pi` を起動して `/login openai-codex` を実行し、ログインする。
OAuth 情報は `~/.pi/agent/auth.json` に保存される。`~/.pi` は Dev Container に bind mount
されているため、リビルド後もログイン状態を保持する。認証は対話操作が必要で、
`postCreateCommand` から自動ログインしない。未認証のままランチャーを起動した
場合は、このログイン手順を表示して終了する。
`pigs` の `cheap` tier の子 Pi は OpenCode Go の `deepseek-v4.1-flash` を
使う。子 Pi が使う OpenCode Go の資格情報は `setup_pi_opencode_go.zsh` が
`auth.json` に書いた api_key または `OPENCODE_API_KEY` で解決される。どちらも
無い環境では、起動前の tier の確認（「pi-superagents のランチャー別 model tier」）が
`cheap` tier の資格情報が無いことを表示し、`pigs` は起動しない（確認が無ければ、
子 Pi は警告だけを出して別の provider のモデルで動く）。`OPENCODE_API_KEY` を
設定して `zsh scripts/setup_pi_opencode_go.zsh` を実行すると、api_key が
`auth.json` に保存される。

GPT-6.1 Sol のため Pi 0.99.1 以上が必要（GPT-6 Astra / Luna もこの版に含まれる）。利用前に `pi --version` を確認し、
ログイン後に各モデルが `openai-codex` 行にあることを確認する。

```bash
pi --version
pi --list-models gpt-6-astra
pi --list-models gpt-6.1-sol
pi --list-models gpt-6-luna
```

モデル行が無い場合は Pi を更新する。`pi --list-models` は利用可能なモデルを
表示するため、未認証時には Pi がモデル定義を持っていても `openai-codex` 行は
表示されない。3 ランチャーは `--thinking xhigh` で起動する。子 Pi の
`cheap` / `balanced` / `max` tier はランチャーごとに GPT-6 Luna / GPT-6.1
Sol / GPT-6 Astra を割り当てる（`pigs` の `cheap` だけは OpenCode Go の
`deepseek-v4.1-flash`。下表を参照）。ログイン済みの環境では、次のテストでも、ランチャーと
tier が使う `openai-codex` のモデルが Pi の一覧にあることを確認できる。

```bash
PI_CODEX_LIVE_CHECK=1 bash .devcontainer/test-pi-openai-codex.bash
```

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

モデル行が無い場合は Pi を更新する。`pi --list-models` は利用可能なモデルを
表示するため、未認証時には Pi がモデル定義を持っていても該当する
プロバイダの行は表示されない。`pixg` は `--thinking xhigh` で起動する。
Grok 4.7 の thinking level は `low` / `medium` / `high` / `xhigh` で、
`xhigh` が実際の最大値である。子 Pi は `cheap` / `balanced` が
`opencode-go/deepseek-v4.1-flash` の `max`、`max` が `xai/grok-4.7` の
`xhigh` を使う。未認証時に別モデルへ自動フォールバックはしない。

### Vertex AI の Gemini ランチャー（#578・#680）

| launcher | Provider / Model | thinking |
|---|---|---|
| `pigemf` | `google-vertex/gemini-3.8-flash` | `high` |
| `pigemp` | `google-vertex/gemini-3.1-pro-preview` | `high` |
| `pigema` | `google-vertex/gemini-4-argon` | `high` |

3 ランチャーとも Pi の native Google Vertex AI adapter と Application Default
Credentials（ADC）を使う。Gemini API 用の `google` provider ではない。
3 モデルとも Pi 1.3.0 の bundled catalog にあり、独自のモデル定義は追加しない。
thinking level はどれも `low` / `medium` / `high` で、`high` が実際の最大値である。

対応する location と課金の方式はモデルによって異なる（Google の公式情報、2026-10-15 更新）。

- `gemini-3.8-flash`・`gemini-3.1-pro-preview`:
  [Flex PayGo 対応モデル一覧](https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/flex-paygo)
  で `global` endpoint の対象
- `gemini-4-argon`:
  [モデルのページ](https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/gemini/4-argon)
  で GA。location は `global` と multi-region の `us`・`eu`、課金の方式は
  Standard PayGo・Priority PayGo・Provisioned Throughput。Flex PayGo の一覧には載っていない

location を変更する場合は、利用するモデルの対応先を確認する。
`gemini-4-argon` の単価は、Pi 1.3.0 の catalog で 1M トークンあたり input $2・output $10 と、
`gemini-3.8-flash`（input $0.75・output $3.75）より高い。Pi のシステムプロンプトだけで
入力が約 1 万トークンあるため、#680 の起票時の実測では 1 回の呼び出しで約 $0.02 かかった。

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
pigema
```

環境変数の API key を外すだけでは、Pi が優先する `auth.json` の保存済み key や
`models.json` の `apiKey` が使われ得る。そのため、この 3 ランチャーだけは、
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
この 3 ランチャー内では保存済み OAuth credential を使えない。それを使う provider は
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
（例: `pigema` は `gemini-4-argon` と `cheap` の `gemini-3.8-flash`）。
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
install -m 0755 .devcontainer/pigema ~/.local/bin/pigema
zsh scripts/setup_pi_superagents.zsh --if-absent
```

`--if-absent` は共有 config と既存ランチャーの tier を保持し、新規 tier を配置する。
新規ランチャーの tier を後からリポジトリの定義に揃えたい場合は、下の更新手順を使う。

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
（opencode-go）、`scripts/setup_pi_commandcode_goat.zsh`（commandcode）は、
リビルドのたびに実行するものではない。次の場面で使う。

- API キーをローテーションしたとき（`setup_pi_opencode_go.zsh` が
  `auth.json` を書き換える。commandcode は環境変数参照なので
  キーのローテーションで setup スクリプトの実行は不要）
- ホスト側の `~/.pi` を作り直したとき
- `pi-models.json` を編集し、既存の `~/.pi/agent/models.json` へ反映したいとき
  （`install_beforehand.bash` は既存ファイルを上書きしないため）

いずれも冪等で、`providers` のうち対象プロバイダのエントリだけを置き換える。
`setup_pi_opencode_go.zsh` は `.devcontainer/pigo` と `.devcontainer/pigod` を、
`setup_pi_commandcode_goat.zsh` は
`.devcontainer/piccg` と `.devcontainer/piccd` を、`setup_pi.zsh` は
`.devcontainer/pidid` をそのまま配置するため、
実行してもランチャの内容は `install_beforehand.bash` の配置結果と一致する。
`setup_pi.zsh` は続けて `setup_pi_superagents.zsh --if-absent` を呼び、共通ヘルパと
`pidid` の tier 設定を置く（既存の tier 設定は変えない）。

commandcode の 2 つのランチャを `setup_pi_commandcode_goat.zsh` が同居して
受け持つのは、両者が同じ `providers.commandcode` エントリを共有するためで
ある。スクリプトを分けると 2 本が同じエントリを全置換し合い、片方だけを
実行した時点で他方のモデル定義が `models.json` から消える。

### API トークン

`OPENCODE_API_KEY`、`DEEPINFRA_TOKEN`、`COMMANDCODE_API_KEY`、`TYPESAFE_API_KEY` は
永続化せず、必要なときに手動で export する。

- `OPENCODE_API_KEY` は `pigo`・`pigod` の実行には不要である。bind mount した
  `auth.json` に資格情報が残るため、pi はそこから読む
  （`pi auth check --provider opencode-go` が `ready` を返す）。
  `setup_pi_opencode_go.zsh` でキーを更新するときだけ必要になる。`auth.json` にも
  環境変数にも無いと、OpenCode Go の tier を使うランチャー（`pigo`・`pigod`・`pixg`・
  `pigs`）は起動前の tier の確認で止まる
- `DEEPINFRA_TOKEN` は `models.json` の `apiKey` が `$DEEPINFRA_TOKEN` を
  参照するため、deepinfra を使うシェルで export しておく必要がある。
  `pidid` は未設定のまま実行するとエラーメッセージを出して終了する。
  `setup_pi.zsh` も実行時に必要とする。
  `ccdd` / `ccddg`（Claude Code を DeepInfra の Anthropic エンドポイントへ
  向けるラッパー）もこの値を読む
- `COMMANDCODE_API_KEY` は `DEEPINFRA_TOKEN` と同じ方式である。`models.json`
  の `apiKey` が `$COMMANDCODE_API_KEY` を参照するため、`piccg` と `piccd` を
  使うシェルで export しておく必要がある。未設定のまま実行すると
  ランチャがエラーメッセージを出して終了する。キーは
  `https://commandcode.ai/settings/keys` で作成する
- `TYPESAFE_API_KEY` は `tools/review_triage` の Jev（TypeSafe System One）呼び出しだけが
  読む。未設定でも Dev Container の起動と `./scripts/ci/verify-devenv.sh` は成功し、
  client は通信せずに `no_key` を返す。キーの取得（waitlist・early access）は人間が行う。
  取得手順と疎通確認は `tools/review_triage/access.rst` に書いてある

### pi の TUI モードと Herdr のスクロール履歴

Pi 1.0.0 から、対話 TUI の既定モードは `fullscreen` になった。このモードは
代替画面を使って会話履歴を Pi 内で管理するため、Herdr の通常のスクロール履歴に
過去の出力が残らず、コピーモードでさかのぼれない。

このリポジトリが管理する `pigo`・`pigod`・`piccg`・`piccd`・`pidid`・`piga`・
`pigs`・`pigl`・`pixg`・`pigemf`・`pigemp`・`pigema` は、共通ヘルパ `pi-superagents-exec.zsh` から
`pi --tui-mode regular` を起動する。regular は通常画面と端末のスクロール履歴を
使うため、画面高を超えた出力も Herdr のコピーモードで読める。
ユーザー／プロジェクトの `settings.json` は書き換えず、起動引数で指定する。
provider・model・thinking・認証確認・ランチャー別設定の分離は従来どおりで、
`--resume`・`--session`・メッセージなどの追加引数もそのまま転送する。

Dev Container の初期化／リビルドでは `install_beforehand.bash` が全ラッパーを
配置し、`setup_pi_superagents.zsh --if-absent` が共通ヘルパを更新する。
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

| launcher | cheap | balanced | max |
|---|---|---|---|
| `pigo` | `opencode-go/muse-spark-1.3-contributor` | `opencode-go/muse-spark-1.3-contributor` | `opencode-go/deepseek-v4.1-flash` |
| `pigod` | `opencode-go/muse-spark-1.3-contributor` | `opencode-go/deepseek-v4.1-flash` | `opencode-go/deepseek-v4.1-flash` |
| `piccg` | `commandcode/meta/muse-spark-1.3-contributor` | `commandcode/meta/muse-spark-1.3-contributor` | `commandcode/deepseek/deepseek-v4.1-flash` |
| `piccd` | `commandcode/meta/muse-spark-1.3-contributor` | `commandcode/deepseek/deepseek-v4.1-flash` | `commandcode/deepseek/deepseek-v4.1-flash` |
| `pidid` | `deepinfra/deepseek-ai/DeepSeek-V4.1-Flash-1017` | `deepinfra/deepseek-ai/DeepSeek-V4.1-Flash-1017` | `deepinfra/deepseek-ai/DeepSeek-V4.1-Flash-1017` |
| `piga` | `openai-codex/gpt-6-luna` | `openai-codex/gpt-6.1-sol` | `openai-codex/gpt-6-astra` |
| `pigs` | `opencode-go/deepseek-v4.1-flash` | `openai-codex/gpt-6.1-sol` | `openai-codex/gpt-6.1-sol` |
| `pigl` | `openai-codex/gpt-6-luna` | `openai-codex/gpt-6.1-sol` | `openai-codex/gpt-6.1-sol` |
| `pixg` | `opencode-go/deepseek-v4.1-flash` | `opencode-go/deepseek-v4.1-flash` | `xai/grok-4.7` |
| `pigemf` | `google-vertex/gemini-3.8-flash` | `google-vertex/gemini-3.8-flash` | `google-vertex/gemini-3.8-flash` |
| `pigemp` | `google-vertex/gemini-3.8-flash` | `google-vertex/gemini-3.1-pro-preview` | `google-vertex/gemini-3.1-pro-preview` |
| `pigema` | `google-vertex/gemini-3.8-flash` | `google-vertex/gemini-4-argon` | `google-vertex/gemini-4-argon` |

`piga` の子 Pi は `cheap` / `balanced` が `xhigh`、`max` が `max`。
`pigs` の子 Pi は `cheap` が `max`、`balanced` が `xhigh`、`max` が `max`。
`pigl` の子 Pi は全 tier が `xhigh`。`pixg` の子 Pi は DeepSeek の
`cheap` / `balanced` が `max`、Grok の `max` が `xhigh`。
`pidid` の子 Pi は全 tier が `high`（DeepInfra の資料にある最大の値。
「DeepInfra の DeepSeek V4.1 Flash 1017 ランチャー（#748）」を参照）。
`pigemf`・`pigemp`・`pigema` は全 tier が `high`。`pigema` は Gemini 4 Argon の単価が高いため、
軽い子タスクの `cheap` だけを Gemini 3.8 Flash にしている。
tier を変更するときは、リポジトリの `.devcontainer/pi-superagents/<launcher>.json` を編集してから次を実行する。`install_beforehand.bash` は既存の設定を保持するため、rebuild だけでは反映されない。

```bash
zsh scripts/setup_pi_superagents.zsh
```

`bwrap` が無い、またはランチャー用の設定が無い場合、ランチャーは起動せずに案内を出す。共有設定へ暗黙にフォールバックすると tier が警告なく混線するため。tier のモデルを子 Pi が解決できない場合も、同じ理由で起動せずに案内を出す（次の小節）。

#### 起動前の tier の確認（#758）

pi-superagents は tier のモデルを `--models <provider>/<id>:<thinking>` で子 Pi に渡す。子 Pi はこの指定を、資格情報のある（利用できる）モデルの中からしか探さない。見つからないと `Warning: No models match pattern ...` を出すだけで、Pi の既定の選び方で別の provider のモデルを使い、終了コード 0 で終わる。pi-superagents 1.14.4 は子の終了コードが 0 なら stderr を見ないため、資格情報の不足やモデル ID の誤りが、黙ったモデルの切り替え（provider・料金・thinking の変化）になる。

そこで共通ヘルパは、Pi を起動する直前に、ランチャーの配置済みの tier 設定（`~/.pi/agent/extensions/subagent.d/<launcher>/config.json`）にあるすべての tier のモデルを確かめる。

- 子 Pi と同じ材料で確かめる。Pi の公開 SDK（`ModelRuntime`）に、agent dir（`PI_CODING_AGENT_DIR`。無ければ `~/.pi/agent`）の `models.json`・`models-store.json`（`pi update --models` で保存したカタログ）と資格情報（`auth.json` と環境変数）を読ませ、利用できるモデルの一覧に tier の `provider/id` と一致するもの（大文字小文字は区別しない）があるかを見る。末尾の `:<thinking>` は外す。ID の部分一致は別のモデルへの切り替えなので、成功にしない
- thinking（tier の `thinking`、または model の末尾の `:<thinking>`）が Pi の level（`off`・`minimal`・`low`・`medium`・`high`・`xhigh`・`max`）でないときも止める。子 Pi は警告だけを出して既定の thinking にし、level でない接尾辞が ID の一部として無ければ、外したモデルに解決するため
- 解決できない tier が 1 つでもあれば、tier ごとに原因（資格情報が無い、モデル ID が無い、provider が無い、資格情報はあるがそのモデルを使えない、thinking が Pi の level でない、model が provider/ID の形でない）と必要な操作を表示し、Pi を起動せずに終了する
- 外部に通信しない（課金 API の呼び出し・OAuth の更新・カタログの取得をしない）。資格情報は有無だけを見て、値を表示・保存しない。`auth.json` の key の `!command` は実行せず、key があるものとして扱う（`!command` の key を使う tier の provider には、子 Pi の tier guard を求める。「子 Pi の tier guard（#765）」を参照）。`$VAR` を含む key は、その環境変数が空なら保存済みの key が無いものとして扱う（Pi が key を解決した結果と同じ）。ファイル（lock を含む）を作らない
- Vertex ランチャーでは、子 Pi が読む `auth.json` の overlay（OAuth を外し、google-vertex を marker にしたもの）で確かめる。google-vertex の tier は marker により、ADC を調べずに資格情報ありになる。OAuth で認証する provider の tier は、このランチャーでは資格情報なしになる
- Pi の SDK を読み込めない、SDK が渡した資格情報・カタログを使わない（Pi の更新で API が変わったなど）、tier 設定や `auth.json` を JSON として読めないときは、確かめられないので起動しない。素の `pi` はこの確認をしない
- dry-run（`PI_SUPERAGENTS_LAUNCHER_DRY_RUN=1`）では確かめない。tier の無い設定では SDK を読み込まない
- 起動ごとに Pi の SDK を読み込むため、起動が 1 秒ほど遅くなる

agent-runner がランチャーを起動するエージェント（`pi-gpt`・`pixg`・`pigod`・`pi-gemf` など）も、同じ確認を通る。runner は `agent-runner.toml` の `env` に挙げた環境変数だけを渡すので、tier の provider の資格情報は `auth.json` に保存しておくか、`env` に挙げた変数で見えるようにする。止まった試行を runner は失敗として報告する（案内に `/login` や `OAuth` を含むときは `awaiting_authentication`、それ以外は `response_failed`）。

確かめるのは起動の時点の状態で、次は確かめない。

- 起動した後の `/login`・`/logout`、tier 設定・環境変数の変更。tier guard を読み込む設定では、子 Pi の起動時に tier guard が止める
- `auth.json` の `!command` の key が子 Pi で失敗する・空を返す場合（bwrap の中では sudo などの setuid も使えない）。起動前の確認では見えないので、子 Pi の tier guard（#765）が子の中で止める
- tier 設定に無い tier 名（pi-superagents の既定の tier が使われる）。リポジトリの tier 設定は、3 つの tier をすべて provider 付きで書いている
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

セットアップの設定非変更・ランチャー配置などの回帰テスト（`.devcontainer/test-*.bash`）は、
`./scripts/ci/verify-devenv.sh` が `tools/devenv_migration/tests/test_devcontainer_bash_suites.py` から実行する。
単独で実行する場合は、リポジトリのルートで次を実行する。

```bash
bash .devcontainer/test-pi-superagents.bash
bash .devcontainer/test-pi-openai-codex.bash
```

## DeepSeek Harness（dsh）（#282）

`install_beforehand.bash` は [DeepSeek Harness](https://github.com/deepseek-ai/deepseek-harness)
（`dsh`）を `@deepseek-ai/dsh@0.2.1-rc.2` に固定して導入し、直後の `dsh --version` が
指定版を返さなければ postCreate を失敗させる。既存の `pigo` / `pigod` /
`piccg` / `piccd` と `~/.pi` の設定には影響しない。

Web profile に `@mars-sea/dsh-commandcode-provider@0.14.2` を導入する。
DSH 本体と provider の pin は `install_beforehand.bash` 先頭の `DSH_VERSION` /
`DSH_COMMANDCODE_PROVIDER_VERSION` に定義し、本体と組で選ぶ。DSH は第三者の plugin を
`engines.dsh`（無ければ DSH の peerDependencies）で判定する。本体の版を含まない provider は、
`dsh plugin add` が拒否し（`installation rejected`）、導入済みでも起動時に読み込まない
（`skipping profile bundle`）。標準 headless は追加 plugin を使わず、
agent-runner の `dsh-ccd` / `dsh-go` / `dsh-di` から起動する（「DSH の標準 headless」を参照）。

`dsh` の plugin 管理は PATH 上の `pnpm` を直接 spawn する。`pnpmVersion: "none"` は
pnpm を導入しない指定のため、Node feature で `12.4.1` を明示導入している。

`~/.dsh` は `devcontainer.json` で bind mount している。設定、plugin、credentials は
ホスト側に残るため、リビルド後も Web の設定と plugin をそのまま使える。
Web UI は `forwardPorts` の `3080`（dsh web の既定ポート）でホストから開ける。

### Web の起動

```bash
dsh web --no-open
```

ホストから port 3080 を開く。終了は `Ctrl+C`。非対話のレビューは Web を経由せず、
agent-runner と既存の `review_run.py` による保存セッション解析を使う。

### 既存導入への反映（#722）

更新後の `install_beforehand.bash` は Web の追加設定だけを行う。
`pi-tui` の導入・検証と旧 `dshccd` / `dshgo`、model-env 資産の配置は行わない。
リビルドや installer の再適用は、利用者の `~/.dsh` の設定・plugin・credentials・
セッションや既存の旧ランチャーを自動削除・初期化しない。
既存の managed block と独自 patch は保持する。Pi 本体、Pi ランチャー、
pi-superagents と `~/.pi` はこの撤去の変更対象ではない。

### 旧ランチャー・旧 profile の任意整理

残しても Web / runner headless の導入には影響しない。整理する場合だけ、
関連する DSH を終了し、利用者が次の対象を個別に確認する。
別用途に編集したファイルや独自の profile は対象から外す。

- `~/.local/bin/dshccd`、`dshgo`、`dsh-launcher.bash`
- `~/.local/bin/dshccd.patch.yml`、`dshgo.patch.yml`、`dsh-model-env.patch.yml`
- `~/.local/share/agent-workspace/dsh-model-env.mjs`
- `~/.dsh/profiles/pi-tui`（旧 TUI 専用 profile）

確認した対象だけをバックアップ先に退避する。次は一覧確認とバックアップの例で、
削除は行わない。バックアップに認証情報や会話が含まれ得るため、共有・commit しない。

```bash
(
  set -euo pipefail
  targets=(
    "$HOME/.local/bin/dshccd" "$HOME/.local/bin/dshgo"
    "$HOME/.local/bin/dsh-launcher.bash"
    "$HOME/.local/bin/dshccd.patch.yml" "$HOME/.local/bin/dshgo.patch.yml"
    "$HOME/.local/bin/dsh-model-env.patch.yml"
    "$HOME/.local/share/agent-workspace/dsh-model-env.mjs"
    "$HOME/.dsh/profiles/pi-tui"
  )
  for target in "${targets[@]}"; do
    if [ -e "$target" ] || [ -L "$target" ]; then ls -ld -- "$target"; fi
  done
  printf '%s' '全対象が旧 TUI 専用であることを確認しましたか? [yes/N] '
  read -r answer
  [ "$answer" = yes ] || exit 1
  BACKUP="$(mktemp -d "$HOME/dsh-old-tui-backup.XXXXXX")"
  chmod 0700 "$BACKUP"
  for target in "${targets[@]}"; do
    if [ -e "$target" ] || [ -L "$target" ]; then cp -a -- "$target" "$BACKUP/"; fi
  done
  printf 'Backup: %s\n' "$BACKUP"
)
```

バックアップの中身を確認してから、確認済みの旧ランチャー類だけを手で除去する。
旧 profile は削除せず、バックアップ先とは別の退避先へ移して保管する。
credentials / sessions と `~/.dsh` 全体は削除しない。Web profile や home patch、
agent-runner の設定にも触れない。この操作は任意であり、自動アンインストールは行わない。

### 0.2.1-rc.2 への更新（#720）

本体を `0.2.1-rc.2`、Web の provider を `0.14.2` に組で更新した。本体だけを上げると、
旧 provider（`0.12.2`）は本体の版を宣言していないので、起動時に読み込まれない。

反映は Dev Containers: Rebuild Container で行う。コンテナの中で bind mount されているのは
`~/.dsh` そのもので、コンテナ内のほかの場所に置いた複製は Rebuild で消える。
Rebuild の前に、ホスト側で `~/.dsh` を複製する（認証情報と会話を含み得るので、共有・commit しない）。

installer は本体の版を確かめ、Web profile の provider を pin の版で `plugin add` し直す。
変わるのは `~/.dsh/profiles/web` の provider の依存（`package.json`・`pnpm-lock.yaml`・
`node_modules`）だけで、home patch（managed block と利用者の設定）、`.credentials.yaml`、
`.env`、sessions、ほかの profile は変えない。反映した後は、「検証」の読み取り専用の確認で
`dsh --version` と Web の構成を確かめる。

利用者に関係する挙動の違い:

- Web: Models の画面で保存した API key（`$DSH_HOME/.credentials.yaml` の `refs`）が、
  export した同じ名前の環境変数より優先される。managed block は `OPENCODE_API_KEY` /
  `COMMANDCODE_API_KEY` を参照する。同じ名前で保存した key があり、export した値を使う場合は、
  バックアップの後にその名前の行を `refs` から消す
- headless: 保存済みの key とサインインを読まない。agent-runner は試行ごとに生成する
  環境変数参照を使うので影響しない（「DSH の標準 headless」）
- 共有 agents ディレクトリ（`DSH_AGENTS_HOME`、既定は `~/.agents`）の `AGENTS.md` を、
  全体の指示として読む。導入処理はこのファイルを作らない。agent-runner は試行ごとに
  HOME を分けるので、headless は読まない

元の pin に戻すときは、`install_beforehand.bash` の `DSH_VERSION` /
`DSH_COMMANDCODE_PROVIDER_VERSION` を `0.2.0-rc.2` / `0.12.2` に戻して Rebuild する。
installer が provider を `0.12.2` に入れ直す。Rebuild せずに今のコンテナだけを戻す場合は、
次を実行する（次の Rebuild では pin の版に戻る）。provider `0.14.2` は `0.2.0-rc.2` も
宣言しているが、確かめた組に戻すため両方を戻す。

```bash
npm install -g --allow-scripts=@deepseek-ai/dsh-subprocess-local,koffi,node-pty "@deepseek-ai/dsh@0.2.0-rc.2"
dsh plugin --profile web add "@mars-sea/dsh-commandcode-provider@0.12.2"
```

### API トークン

API key はリポジトリにも `~/.dsh/` 配下にも保存しない。使うシェルで export して
から `dsh` を起動する（`pigo` / `piccd` と同じ値を使う）。

```bash
export OPENCODE_API_KEY='...'
export COMMANDCODE_API_KEY='...'
```

### 接続設定（managed block）

provider と既定モデルの設定は home レベルの patch 層
`~/.dsh/cordis.patch.yml` の managed block に定義する。home レベルの patch 層は
全 profile に効く。block は初回だけコピーまたは追記され、編集の有無によらず
以後のリビルドでは更新されない。block の範囲は次の 2 つのマーカーで示す。
変更する場合はバックアップを取り、マーカーを残して必要な設定だけを編集する。

```text
# BEGIN agent-workspace managed provider config — rebuilds do not update this block.
# END agent-workspace managed provider config
```

block の中身は次の 3 entry である。

- `- id: llm-pi-ai`。OpenCode Go 経路の `opencode-go` provider を
  `apiKeyEnv: OPENCODE_API_KEY` と `models: [{id: deepseek-v4.1-flash}]` で定義する。
  provider レベルの `baseURL` は書かない。エンドポイント
  （`https://opencode.ai/zen/go/v1`）は pi-ai catalog が持っており、`baseURL` を
  書くと catalog の解決を上書きして 404 になる。
- `- id: llm-commandcode`。Command Code GOAT を
  `apiKeyEnv: COMMANDCODE_API_KEY` と `apiBase: https://api.commandcode.ai`、
  `webSearch: false` で定義する。`apiBase` には API root を書き、
  `/provider/v1` は書かない。provider がリクエスト時に `/provider/v1/...` を
  付加するため、書くと二重付加になる。
- `- id: agent-default-model`。全体の既定として `provider: opencode-go` /
  `model: deepseek-v4.1-flash` / `reasoningEffort: max` を選ぶ。Command Code
  plugin には effort の設定項目が無く、リクエストに渡された値だけを使うため、
  Command Code のモデルを選んだセッションの effort は UI 側の選択で決まる。

DeepSeek 独自の `dsh_plugin_packages` を止める
`- id: plugin-package-inventory-deepseek`（`enabled: false`）の無効化 entry は
managed block の外に置く。この plugin は settings の section を登録せず、
`settings.yaml` に書いても無視されるため、無効化は `~/.dsh/cordis.patch.yml` の
patch 層で行う。`install_beforehand.bash` は `dsh --profile web --dump-config` で
解決後の構成を確認し、無効化や provider 設定が無ければ postCreate を失敗させる。

### Web の既定モデル

起動直後の既定は `agent-default-model` の OpenCode Go 経路である。
グローバルな既定を変える場合は `~/.dsh/cordis.patch.yml` のバックアップを取り、
managed block 内の `agent-default-model` を編集する。編集後もリビルドでは内容が
変わらないため、雛形との差分を記録しておく。雛形の更新を取り込むときは、
バックアップと差分確認の後にマーカー間を手動で差し替える。
block の外にある利用者設定と inventory 無効化 entry は残す。
runner headless の接続先・モデルは agent-runner 側で設定し、この Web 用設定とは分離する。

### 実効設定の確認

解決後の構成は `--dump-config` で確認する。次の entry が見えること。

```bash
dsh --profile web --dump-config   # llm-pi-ai / llm-commandcode / agent-default-model が見える
dsh --profile web --dump-config | grep -A4 'plugin-package-inventory-deepseek'
                                     # config の enabled: false が見える
```

### 旧 settings.yaml からの移行

0.2.0 以降の初回起動は、旧 `~/.dsh/settings.yaml` をアクティブな profile の
`cordis.patch.yml` に一度だけ取り込み、旧ファイルを `settings.yaml.imported` に
改名する。`install_beforehand.bash` は旧ファイルがある環境では警告を出すだけで、
編集も削除もしない。警告が出たら次の順で移行する。

1. `~/.dsh/settings.yaml.imported` ができていることを確認する。まだ無ければ
   `dsh web --no-open` を一度起動してから終了する（取り込みは初回起動時に起きる）。
2. 取り込み先の patch から、旧 `llm-deepseek`（OpenCode Go 向け）の entry を
   削除する。protocol が合わないためで、OpenCode Go へは `llm-pi-ai` 経由で
   接続する。取り込み先は次で探す。

   ```bash
   grep -rl 'id: llm-deepseek' ~/.dsh --include='*.yml'
   ```

3. `~/.dsh/cordis.patch.yml` に managed block が無ければ、リビルド時に自動追記
   される。リビルドしない場合は手動で追記する。

次の手順は block が未追加のときだけ適用し、既存ファイルは先にバックアップする。
既存 block の更新には使わない。空ファイルや `[]` / `null` / `{}` 等の空表記は
雛形で初期化し、コメントのみ、または空表記とコメントが混在する場合も行全体の
コメントを残す。適用後に構成を確認する。

```bash
(
  set -euo pipefail
  target="$HOME/.dsh/cordis.patch.yml"
  template=".devcontainer/dsh-cordis.patch.yml"
  if [ ! -f "$target" ]; then
    mkdir -p "$HOME/.dsh"
    cp "$template" "$target"
  elif ! grep -qF '# BEGIN agent-workspace managed provider config' "$target"; then
    cp "$target" "$target.bak"
    remaining="$(grep -vE '^[[:space:]]*(#|$)' "$target" || true)"
    if [ -z "$remaining" ] && grep -qE '^[[:space:]]*#' "$target"; then
      { printf '\n'; cat "$template"; } >> "$target"
    elif [ -z "$remaining" ] || ! printf '%s\n' "$remaining" | \
      grep -qvE '^[[:space:]]*(\[[[:space:]]*\]|\{[[:space:]]*\}|[Nn][Uu][Ll][Ll]|~)[[:space:]]*(#.*)?$'; then
      if grep -qE '^[[:space:]]*#' "$target"; then
        if ! initialized="$(mktemp "$target.XXXXXX")"; then
          echo "Failed to prepare the commented dsh cordis.patch.yml." >&2
          exit 1
        fi
        if ! { grep -E '^[[:space:]]*#' "$target" && cat "$template"; } > "$initialized" ||
          ! mv "$initialized" "$target"; then
          rm -f -- "${initialized:?}"
          echo "Failed to initialize the commented empty dsh cordis.patch.yml." >&2
          exit 1
        fi
      else
        cp "$template" "$target"
      fi
    else
      { printf '\n'; awk '/# BEGIN agent-workspace managed provider config/,/# END agent-workspace managed provider config/' \
        "$template"; } >> "$target"
    fi
  fi
  grep -c '# BEGIN agent-workspace managed provider config' ~/.dsh/cordis.patch.yml  # 1 と表示される
  dsh --profile web --dump-config | grep -F 'llm-pi-ai'
)
```

### 更新と復旧

dsh 本体と Web provider の版を変える場合は、pin
（`DSH_VERSION` / `DSH_COMMANDCODE_PROVIDER_VERSION`）を組で更新して検証し、
Dev Containers: Rebuild Container で反映する。
installer は dsh 本体の版を確認し、Web provider は pin 指定の `plugin add` を
実行し直す。pin と実導入版がずれるため、手動の `plugin update` は使わない。

provider の版は次の条件で選ぶ。

- `engines.dsh`（無ければ DSH の peerDependencies）が本体の版を含む。
  `npm view @mars-sea/dsh-commandcode-provider@<版> engines` で確かめる
- 公開から 1 日以上たっている。pnpm の既定の release-age（1 日）より新しい版を指定すると、
  pnpm は導入を続けるが、`~/.dsh/profiles/web/pnpm-workspace.yaml` の
  `minimumReleaseAgeExclude` にその版を書き足す

`~/.dsh` を壊したときに戻せるよう、変更前には複製を残す。

```bash
cp -r ~/.dsh ~/.dsh.bak
```

plugin を消してしまった場合は、pin 指定で入れ直す。

```bash
npm install -g --allow-scripts=@deepseek-ai/dsh-subprocess-local,koffi,node-pty "@deepseek-ai/dsh@0.2.1-rc.2"
dsh plugin --profile web add "@mars-sea/dsh-commandcode-provider@0.14.2"
```

### 検証

自動テストは親 worktree の root で実行する。API key は要らない。

```bash
./scripts/ci/verify-devenv.sh
```

dsh 関連だけを先に確認するときは次を実行する。

```bash
uv run --project tools/devenv --no-sync pytest -c tools/devenv/pyproject.toml --rootdir . tools/devenv_migration/tests/test_dsh_devcontainer.py tools/devenv_migration/tests/test_install_progress_contract.py -v
```

現在の環境での読み取り専用確認は次の block を使う。設定を変更せず、API key は
要らず、実セッションも開始しない。

```bash
dsh --version                     # 0.2.1-rc.2 と表示される
dsh --profile web --dump-config
                                  # llm-pi-ai / llm-commandcode / agent-default-model が見える
dsh --profile web --dump-config | grep -A4 'plugin-package-inventory-deepseek'
                                  # config の enabled: false が見える
```

Web の隔離設定確認は次の block を使う。導入済み pin の dsh と pnpm が必要。
一時 HOME / DSH_HOME / cwd に Web provider と home patch を用意する。
plugin の取得にはネットワークを使うが、実 API key は渡さず、セッションは開始しない。
現在の `~/.dsh` には触れない。dump 全体には認証情報が含まれ得るため表示しない。

```bash
(
  set -euo pipefail
  DSH_BIN="$(command -v dsh)"
  TEMPLATE="$PWD/.devcontainer/dsh-cordis.patch.yml"
  TMP_DSH="$(mktemp -d)"
  trap 'rm -rf -- "${TMP_DSH:?}"' EXIT
  mkdir -p "$TMP_DSH/home" "$TMP_DSH/state" "$TMP_DSH/cwd" "$TMP_DSH/tmp"
  cd -- "$TMP_DSH/cwd"
  dsh() {
    env -i PATH="$PATH" HOME="$TMP_DSH/home" DSH_HOME="$TMP_DSH/state" TMPDIR="$TMP_DSH/tmp" "$DSH_BIN" "$@"
  }
  dsh plugin --profile web add @mars-sea/dsh-commandcode-provider@0.14.2
  cp "$TEMPLATE" "$TMP_DSH/state/cordis.patch.yml"
  dsh --profile web --dump-config > "$TMP_DSH/dump.yml"
  for needle in 'id: llm-pi-ai' 'opencode-go' 'id: llm-commandcode' \
    'apiBase: https://api.commandcode.ai' 'provider: opencode-go'; do
    if ! grep -qF -- "$needle" "$TMP_DSH/dump.yml"; then
      printf 'Missing config entry: %s\n' "$needle" >&2
      exit 1
    fi
  done
  if ! awk '
    /^- id: plugin-package-inventory-deepseek$/ { inside = 1; next }
    inside && /^- / { inside = 0 }
    inside && /^[[:space:]]+enabled: false$/ { found = 1 }
    END { exit found ? 0 : 1 }
  ' "$TMP_DSH/dump.yml"; then
    printf 'Missing disabled config for plugin-package-inventory-deepseek\n' >&2
    exit 1
  fi
  printf 'Web config resolved\n'
)
```

### 標準 headless の隔離設定確認

標準 headless は Web provider も pi-tui も不要である。導入済み pin の dsh を使い、
空の HOME / DSH_HOME / cwd で追加 plugin なしに構成解決できることを確認する。
この block は `--dump-config` だけを使い、API key・実 API 呼び出し・セッション開始は不要。
runner が生成する patch、sandbox、JSON イベントと v4 保存セッションによる実測モデルの
照合は agent-runner の既存テストが守る。この確認だけでは実 API の認証・応答は検証しない。

```bash
(
  set -euo pipefail
  DSH_BIN="$(command -v dsh)"
  CHECK_DSH="$(mktemp -d)"
  trap 'rm -rf -- "${CHECK_DSH:?}"' EXIT
  mkdir -p "$CHECK_DSH/home" "$CHECK_DSH/state" "$CHECK_DSH/cwd" "$CHECK_DSH/tmp"
  cd -- "$CHECK_DSH/cwd"
  env -i PATH="$PATH" HOME="$CHECK_DSH/home" DSH_HOME="$CHECK_DSH/state" TMPDIR="$CHECK_DSH/tmp" \
    "$DSH_BIN" --profile headless --dump-config > "$CHECK_DSH/dump.yml"
  for entry in llm-pi-ai headless-runner; do
    grep -qxF -- "- id: $entry" "$CHECK_DSH/dump.yml"
  done
  printf 'Standard headless config resolved (no extra plugins)\n'
)
```

Dev Container を使わないローカル環境では、`pnpm` を用意したうえで次の順に
手動で導入する。既に `~/.dsh/` 側にファイルがある場合はコピーしない。

```bash
npm install -g --allow-scripts=@deepseek-ai/dsh-subprocess-local,koffi,node-pty @deepseek-ai/dsh@0.2.1-rc.2
mkdir -p ~/.dsh
[ -f ~/.dsh/cordis.patch.yml ] || cp .devcontainer/dsh-cordis.patch.yml ~/.dsh/cordis.patch.yml
dsh plugin --profile web add @mars-sea/dsh-commandcode-provider@0.14.2
```

### 手動確認（未確認）

実 API の認証・応答、Web の実セッション再開、Dev Container の実 rebuild は未確認である。
自動テストと隔離した `--dump-config` の成功は、これらの成功を意味しない。
人が確認するときは実施者・日時・結果を記録し、API key を含むログは残さない。

- [未確認] `dsh web --no-open` が port 3080 で待ち受けること。確認後は Ctrl-C で停止する
- [未確認] Web で対象 provider のモデルを選び、実 API から応答を得られること
- [未確認] agent-runner の `dsh-ccd` / `dsh-go` で実 API の認証・応答を確認できること
