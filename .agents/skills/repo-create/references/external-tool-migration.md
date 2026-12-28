# 試作から外部ツールの独立したリポジトリへ移す

world の中や作業用の領域で作った外部ツールの試作を、`repo-create` で作った独立したリポジトリへ移す手順。CR の Emission Editor の移行計画（create-reso-world の `docs/superpowers/plans/2026-11-06-emission-editor-onboarding.md`）を一般化した。

対象は Resonite の外で動くツール。Resonite 内のツール（装備ツール・操作 UI・ProtoFlux）は item のリポジトリで扱う。

## 1. 移行前の監査

- 試作のファイルごとに、採否（include / exclude / hold）、由来と権利、既存のテストとの対応を記録する。記録は公開しないので、agent-workspace の `tmp/agents/` に置く（`agent_tmp.py mkdir` で作った作業領域）。
- 認証情報、購入素材・第三者の資産、実アバターや実 session の情報、`.resoloop/` の state、ログ、スクリーンショット、生成物（`.brson` など）は exclude にする。
- 権利が分からないもの、必要なのに由来を確かめられない依存は hold にし、公開しない。
- 旧環境に依存した既定値（接続先の URL・state のパス・絶対パス）を洗い出す。
- この段階では公開もコードの commit もしない。

## 2. 公開範囲とライセンスを決める

公開範囲（`public` / `private`）とライセンスは、監査の結果を見て利用者が決める。既存のライセンスを自動で付けない。

## 3. リポジトリを作って登録する

1. `repo-create` で、言語に合う種類（`external-tool-python`、言語を決めていなければ `external-tool`）を指定してリポジトリを作る。Actions は無効になり、初回 commit は雛形だけになる。
2. 続けて実行される `repo-register` の結果で登録と clone 先を確認する。作成のみで終えた場合や登録が途中で止まった場合は、同じ作成記録で `repo-register` を完了してから移行に進む。

## 4. ファイルを移す

1. 登録先の `origin/main` から worktree を作る（AGENTS.md の手順）。
2. 雛形と同じパスに無い include のファイルを、上書きしないコピー（`cp -n` など）で移し、ハッシュ（`sha256sum`）を監査の記録と照合する。
3. 雛形と同じパスにある設定（`pyproject.toml`・`.gitignore`・`README.md`・`AGENTS.md` など）は、上書きもコピーの省略もしない。試作の設定を監査の記録と照合し、必要な依存・設定（テストの設定、依存の追加など）を雛形の側へ明示的に取り込む。雛形の検証入口が前提とする依存・設定（ruff・ty・pytest・build backend）は残す。
4. 依存を変えたら `uv lock` などでロックを更新する。
5. 履歴は持ち込まない（初回 commit が雛形の root commit のため）。元の場所と commit を PR 本文に書く。

## 5. 旧環境の既定値を外す

旧環境の接続先・state・絶対パスを既定値として残さない。必要な値は呼び出し側が明示して渡す形にする。

## 6. 独立していることを確かめる

新しいツリーだけを一時領域（`mktemp -d`）に展開し、旧ディレクトリやそれを指す `PYTHONPATH` を渡さずに、2 段で確かめる。

1. 通信のある状態で依存とビルドバックエンドを用意する（Python なら `uv sync --locked`）。失敗したら、検証は未実施として扱う。
2. 通信を遮断して（`unshare -rn` など）、用意した依存だけでテストを実行する（Python なら `uv run --locked --no-sync pytest`）。

`unshare -rn` は通信だけを隔離し、ファイルの参照は制限しない。旧ディレクトリへの依存は、旧ディレクトリを渡さない一時領域で実行することで確かめる。通常の `./scripts/verify.sh` は変えない。

## 7. 取り込む

1. worktree の root で `./scripts/verify.sh` を通す。
2. 通常の手順で秘密検査・push・PR を行う。
3. 元の試作は凍結し、新しいリポジトリと並行して編集しない。旧ディレクトリのファイルは移動・変更しない。
