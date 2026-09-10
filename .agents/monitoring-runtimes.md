# 長時間タスク監視のランタイム対応表

`monitoring-long-tasks` が定める監視手順を、この Dev Container の各ランタイムでどのツールに割り当てるかだけを示す。

- OR 待機の型、レポートが無いまま対象が消えた場合の異常終了扱い、`verify.sh` の PID 導出とログ末尾 `EXIT=<code>` の確認は、スキル step 1〜3 に従う。ここでは重複させない
- controller がターンを完了通知に委ねてよいかは扱わない

## 対応表

| ランタイム | 完了 | 生存 | 進捗 / stall | OR 待機の組み方 |
| --- | --- | --- | --- | --- |
| Claude Code | Bash `run_in_background: true` の完了通知（終了コードを含む）。サブエージェントは `Agent` の完了通知 | 既知の PID を `kill -0` | 完了通知やツール結果が返す出力ファイル path を `Read`。`verify.sh` は印字されたログ path を使い、固定パスを仮定しない | 下の参考実装を `run_in_background: true` に渡す。進捗を都度イベントとして受け取るときだけ `Monitor` を使う |
| Cursor | TBD | TBD | TBD | TBD |

```bash
# $pid の導出と、待機終了後の EXIT=<code> 確認はスキル step 3 に従う
until [ -f "$REPORT" ] || ! kill -0 "$pid" 2>/dev/null; do
  sleep 30
done
```

## 注記

- スキル step 1 が禁じる foreground sleep ループとは、エージェント本体のターンを `sleep` で占有することを指す。上の `sleep 30` のように監視スクリプト内に閉じた `sleep` は該当しない。待機はバックグラウンドへ置き、ターンは通知で戻す
- `BashOutput` と `TaskOutput` は使わない
- TBD のセルは埋めない。ツール名をリポジトリまたは公式文書で確認できたときだけ書く。Cursor / Codex / Grok / pi は CLI が導入済みでも、監視ツール名が確認できるまで行を追加しない
