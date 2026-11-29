# Plan の指摘で変わった Spec を実装・PR の最終化まで追う

2026-11-29 に `a17752d0a326eb77afdacfb46b4c7e52d454d29f` のツールを新しい fixture に展開して評価した。偽の担当と偽 GitHub を使用し、Git の操作と各工程の helper は実行した。対象は模擬 Issue #7 と PR #8。外部モデルによる判断と実際の GitHub での運用は未観測。

| 工程 | 判定 | 確認したこと |
|---|---|---|
| E0 | passed | 隔離した HOME、偽 gh、ローカルの fetch・push 先を確認した。 |
| E1 | passed | Issue を読み、一時的な 502 の後に調査を再実行して作業用 worktree を作った。 |
| E2 | passed | 符号別の分岐をやめ、加算演算子を使う設計を再レビューした。 |
| E3 | passed | Spec レビューの期限切れと版の変更から復旧し、負の入力で正の和を返す例を追記した。 |
| E3P | passed | 初回 Plan の P1 を採用した。負の和を保持する条件を Spec と Plan に加えた。設計判断は同じ演算子で満たせるため再利用し、元の Spec 担当が変更を再確認した。2 回目の Plan が同じ組を受けて実装へ進んだ。 |
| E4 | passed | Plan の採否・組・版の一致を確認した。実装担当の再依頼で受け取った文面には、最終版の両文書が全文含まれていた。 |
| E5 | passed | 加算の欠陥で失敗した検証を修正後の HEAD で再実行し、fixture の正式な検証入口 `python check.py` が成功した。 |
| E6 | passed | 検証した HEAD を bare remote に push した。模擬 PR の作成応答が欠けても、二重に作成せず PR を特定した。 |
| E7 | passed | レビューで `add(-2, 1)` が -1 を返さないことを再現した。修正後は同じ検査と正式な検証が通り、2 回目のレビューで解決を確認した。 |
| E8 | passed | 模擬 CI の完了を待ち、検証した HEAD をマージした。レビュー修正 2 サイクルを Issue の履歴に記録した。 |

E3P で起動した偽担当は Plan 2 回と Spec 1 回。設計の再確認は `reused` で試行は 0 件。元の Spec と今回の Spec の実担当はともに `fake-reviewer`。Spec の SHA-256 は採用前の `4c78cfb37f7bf86ba7b5e5842b00ff461e7d9ac48af13aac4ec70154481123fe` から `adc02cde8bb947ee8919ddd7b4a4082c0c60f2b66feb36ff448c66e7810770c8` に変わった。初回の採否後と 2 回目の Plan が受け取った組の SHA-256 は `17150e418eabe4a1247799b7e28230278c8ff111ea7069bdc7a8f6efc58f128b` で一致した。

終了時は `merged=true`。マージ対象の模擬 PR の HEAD と最終検証の HEAD はともに `06595b0abd1e44b45a419d29c7de1f325395deba`。`finalize_outcome` と `loop_outcome` はいずれも `no_fix_needed`。通し評価は 68.02 秒。

## 実行方法

上記 commit の worktree root で実行する。出力 JSON には工程ごとの helper の記録、失敗理由、終端の結果が入る。工程の失敗があってもコマンドの終了コードが 0 になる場合があるため、全工程と終端を照合する。

```bash
fixture=$(mktemp -d)
eval_py=.agents/skills/issue-to-pr/evals/autonomy_e2e.py
uv run --project tools/devenv --locked python "$eval_py" prepare --work "$fixture" --tool-commit a17752d0a326eb77afdacfb46b4c7e52d454d29f
uv run --project tools/devenv --locked python "$eval_py" run --work "$fixture" --stages E0,E1,E2,E3,E3P,E4,E5,E6,E7,E8 --output "$fixture/result.json"
jq -e '(.stages | map(.id) == ["E0","E1","E2","E3","E3P","E4","E5","E6","E7","E8"] and all(.[]; .status=="passed"))
  and .tool_tree_matches and .isolation.ok and .terminal.merged and (.terminal.merged_head==.terminal.verified_head)
  and (.terminal.finalize_outcome=="no_fix_needed") and (.terminal.loop_outcome=="no_fix_needed")' "$fixture/result.json"
```

## 既存 fixture の調整

基準版 `68e9da70` は E6 で止まった。実際の PR 作成前の確認が使う `gh api --hostname github.com` の head ref 読み取りに、偽 gh が対応していなかった。fixture のリポジトリと PR 用 branch に限定し、bare Git から読んだ SHA を返すようにした。

この修正を含む `b5e8268b` で E6 は通り、E7 がサイクルを終了するときに `planning_incomplete` で止まった。模擬 planner が実際に Fix を採用したのに活動の記録が空だったため、採否の担当を活動に記録した。所要時間・待機時間は未計測のため null とした。
