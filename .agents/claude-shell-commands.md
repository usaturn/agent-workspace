# Claude Code のシェルコマンド運用

この文書は Claude Code でのコマンドの組み立て方を定める。許可設定の変更・承認の代行・sandbox の解除ではない。実際の許可判定、表示された承認、組み込みの安全検査は引き続き適用される。拒否された操作を別のツールや別の起動方法で実行し直さない。`ccd` は現在 `.devcontainer/zshrc.txt` で `claude --dangerously-skip-permissions` の alias だが、この起動モードでも拒否や安全検査が無いとは仮定しない。

- ファイルの閲覧・編集は Claude Code の Read/Edit/Write 等のファイルツールで行う。シェルでの単なる閲覧や文字列置換のために `bash -c` / `sh -c` / Python の `-c` を使わない。シェルで実行する必要があるときは、対象を明示した単一の argv を優先し、cwd を確認する。汎用 interpreter の包括的な許可ルールを加えない。
- パイプ、変数展開、複数の Git 操作や一時領域の所有確認を必要とする処理だけ、用途を限定した既存 helper または設計済みの専用 CLI にまとめる。任意のシェル文字列を受け取る汎用 wrapper は作らない。CLI の仕様は `.agents/skills/issue-to-pr/evals/shell-permissions/contracts.json`、観測条件は同じ場所の `protocol.md` を参照する。CLI は今後の実装対象であり、この文書の追加だけで利用可能にはならない。
- 登録先は `repository-ownership` の `which` / `show` と root 照合で決め、違う origin・clone・main checkout に処理を振り替えない。秘密検査は既存の base・対象 SHA・Git ログの検査範囲を維持し、検査済み SHA と公開対象の SHA を一致させる。検出・検査不能は公開しない。
- 削除は `AGENTS.md` の「一時ファイル・ディレクトリの削除」に従う。空値ガードだけで所有の証明にはならない。未所有のパス、未完了の担当、読み取り専用の .git や外側にある linked worktree 登録を含む領域を一括削除しない。作成時に所有を記録した manifest を照合し、片付けられない場合は残して報告する。例示目的でも、任意パスを消すシェルの短縮形を実行手順として提示しない。
- 読み取り専用の担当は調査・結果の記録に限定し、スクリプトの作成、権限変更、片付け、公開を指示しない。fixture の準備と後片付けは書き込み権限のある担当が行う。承認が必要なら人の判断を待ち、未承認を成功と扱わない。
