# 旧 MaatLog 開発環境（usaturn/maatlog-devenv）の規則

`projects.toml` の `[projects.maatlog-devenv]` は、アーカイブに向けた Issue 整理のための一時登録である。開発環境の管理先は `usaturn/agent-workspace` に移っており、旧環境の保守を再開するものではない。

## 操作範囲

- Issue の確認、関連 Issue へのリンク、保守終了や後継への引き継ぎを理由としたクローズに限る。GitHub 操作では毎回 `--repo usaturn/maatlog-devenv` を明示する。
- 未コミット成果物の保全を確認できない場合は、確認済みとして扱わない。利用者が保存不要と判断した場合は、その判断を Issue に記録して終了する。保全が必要な未確認事項だけを後継の `usaturn/agent-workspace` の Issue に残す。
- リポジトリのアーカイブ・削除、ローカル成果物の削除、旧環境へのコード変更はこの整理作業に含めない。
- 登録中の `prepare` は clone を用意するが、`setup` は空である。旧リポジトリの `setup.sh` や Dev Container の導入処理を実行しない。

## 検証と一時登録の撤去

- `verify` の `git diff --check` はコードの機能検証ではなく、差分の空白検査のみを行う。コード変更が必要になった場合は、別途検証手順を決める。
- Issue の整理後は GitHub から状態・クローズ理由・引き継ぎ先を再取得して確認する。
- 登録追加の検証はワークスペースの feature worktree で `./scripts/ci/verify-devenv.sh` を実行する。
- 利用者がアーカイブした後に、`projects.toml` の登録とこのファイルを合わせて削除する。登録の撤去と、ローカル clone や未コミット成果物の削除は別の操作として扱う。
