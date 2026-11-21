---
name: jev-proposal
description: PR のマージ後や Issue の解決後に、変更した処理に Jev を使う余地を調べ、活用提案書を作成する。issue-to-pr --merge のマージ後や、利用者が対象の PR・Issue を指定して提案書を依頼したときに使う。
---

# Jev 活用提案書

変更した処理に Jev を使うと何が良くなるかを、検討用の提案書にまとめる。提案書や実験の記録は commit しない。

## Jev の要点

Jev は TypeSafe の「System One」モデルである。文章を生成するモデルではなく、**状態（state）** と **型付きの質問（questions）** を受け取り、コードがそのまま使える構造化された答えと確率を返す。

- ドキュメント: https://docs.typesafe.ai/introduction （一覧は https://docs.typesafe.ai/llms.txt）
- API: `POST https://api.typesafe.ai/v1/systemone`（`Authorization: Bearer $TYPESAFE_API_KEY`、JSON 本文には `"model": "jev-latest"`、`state`、`questions` を指定する）
- SDK: Python `typesafe-sdk`（`TypeSafeClient(...).system_one(...)`）、JS/TS `@typesafe-ai/sdk`（`systemOne`）

### 質問の種類（primitives）

| 種類 | 用途 | 返す値 |
|---|---|---|
| `choice` | 選択肢から 1 つ選ぶ | `choice`・`probabilities`・`confidence` |
| `score` | ルーブリックで段階評価する | `score`・`legend`（段階の番号と説明の対応）・`probabilities`・`confidence` |
| `noul` | 文が真かどうかを判定する | `noul`（0〜1 の確率。`confidence` は無い） |

入力（state）はテキスト（文字列・JSON・テキストの配列）と、PNG・JPEG の画像。画像の位置を返す `box` の種類もある（Jev 1.14 以降）。画像と `box` は既定で無効で、使うリクエストごとに `TypeSafe-Danger-Zone-Images: true` のヘッダーを付ける（https://docs.typesafe.ai/primitives/box.md ・ https://docs.typesafe.ai/images.md ・ https://docs.typesafe.ai/models.md）。

文脈長はリクエストあたり 64k・質問あたり 32k トークン（state と 1 問の合計）で、超えると `400`（`max_tokens_exceeded`）になる。長い文書（SKILL.md の全文など）は、関係する段落を切り出して渡す。`TypeSafe-Danger-Zone-Long-Context: true` で上限を上げられるが、遅く精度も下がる（models.md）。

### 設計の原則

- 1 つの質問では 1 つのことだけを聞く。複数の要素で決まる判断は質問を分け、組み合わせはコード側で行う
- 1 回のリクエストの質問は、同じ state に対して並列・独立に評価される。質問を増やしても応答時間はほとんど増えず、質問どうしは影響し合わない
- `confidence` は確率の集中度で、正しさではない。高・中・低の帯に分け、高は自動で実行、中は確認を挟む、低は人に回すか別の方法に切り替える。閾値はリスクに合わせて決め、保守的に始めて実データで調整する
- `noul` は確率そのものを使う（目安: 0.7 超で yes、0.3 未満で no、間は別扱い）
- `choice` の閾値は、`confidence` ではなく、コードが従う選択肢の `probabilities` の値に置く。確率は「その選択肢が正しい確率」として読める。`confidence` は確率の集中度で、選択肢の数によって意味が変わる（https://docs.typesafe.ai/confidence.md）

### パターン（https://docs.typesafe.ai/patterns.md）

| パターン | 内容 |
|---|---|
| Speculative fan-out | 使うか分からない質問もまとめて 1 回で聞き、使う答えをコードが選ぶ |
| Screen with a Noul first | 安い `noul` で先にふるい、通ったものだけコストの高い処理に回す |
| Companion Noul | `choice` に「どれかが当てはまるか」の `noul` を添え、該当なしを検出する |
| Routing by confidence | `confidence` が低い `score` を人に回す |
| Routing by probability | 危険な操作ほど高い確率の閾値を求める |
| Composite scoring | 複数の観点の答えを、自分で決めた重みで 1 つのスコアにまとめる |

Jev の仕様は変わり得る。提案書を書く前に上のドキュメントで質問の種類・フィールド・パターンを確かめる。この手順と食い違う場合はドキュメントを優先し、違いを提案書の「確認事項」に書く。

## 提案書を書くとき

- `issue-to-pr --merge` から参照されたときは、今回マージした PR を対象にする。ワークスペースと登録プロジェクトのどちらでも使う
- 利用者が単独で「PR #N の Jev 活用提案書を作って」などと指定したときも使う。指定があれば、PR を伴わずに解決した Issue も対象にできる
- `gh` で対象の PR・Issue を読み、変更したコードと処理の流れを調べる。1 件の PR・Issue につき 1 本とし、Issue を解決した PR はその Issue とまとめて 1 本にする
- 対象 PR の照合の結果（`$PARENT/tmp/jev/experiments/reconcile/` にある該当 PR の JSON）があれば読み、提案書のために同じ照合をやり直さない
- Jev を使う余地が無い変更でも省略せず、「該当なし」とその理由を短く書く。この場合は API での確認は不要
- `TYPESAFE_API_KEY` があるときは、提案に挙げる箇所ごとに、今回の変更・run の実データから認証情報・秘密の値・個人情報を除いたものを `state` にして、Jev の API に質問の案を実際に送り、応答を確かめる。応答から分かったことを「提案」の該当項目に反映し、API で確かめなかった箇所はその理由を「確認事項」に書く

## 置き場所と名前

親の main worktree（親 checkout で `uv run --no-project python .agents/scripts/agent_tmp.py root` が出力するディレクトリ）を `PARENT` とし、その `tmp/jev/` に置く。feature worktree には作らない。

```text
$PARENT/tmp/jev/proposals/<YYYY-MM-DD>-<repo>-<pr|issue>-<番号>.md
```

- `<YYYY-MM-DD>` はマージ・解決した日、`<repo>` は GitHub のリポジトリ名（例: `agent-workspace`）。Issue を解決した PR とまとめる場合は PR のファイル名を使う
- `$PARENT/tmp/jev/proposals/` が無ければ `mkdir -p` で作る。同じ名前のファイルがあれば上書きせず、末尾に `-2` などを付ける
- 実験する場合は `$PARENT/tmp/jev/experiments/<YYYY-MM-DD>-<repo>-<pr|issue>-<番号>/` が無ければ `mkdir -p` で作り、実験のスクリプトと出力を置く。出力先は絶対パスで決め、cwd や `__file__` からの相対パスに頼らない

## 提案書の構成

Markdown で、次の見出しをこの順に書く。

```markdown
# Jev 活用提案: <repo> <PR|Issue> #<番号> <タイトル>

- 対象: <PR または Issue の URL>
- マージ・解決日: <YYYY-MM-DD>
- 作成者: <モデル名・エージェント名>

## 変更の要約
何が変わったかを 3〜5 行で書く。

## Jev を使える箇所
変更したコード・処理の流れのうち、人や LLM の判断、正規表現・キーワードでの分類、自由記述の解析、閾値の判定をしている箇所を挙げる。ファイルは `path:line` で示す。

## 提案
提案ごとに次を書く（1〜3 件。多ければ効果の大きい順に絞る）。
- 現状: 今どう判断しているか、何が問題か（誤分類・パースの失敗・遅さ・コスト）
- state: Jev に渡す内容（何を含め、何を含めないか）
- questions: 質問の ID・種類・`instructions`・`criteria` の案（JSON か SDK のコード）
- 答えの使い方: どの値をどの閾値でどう分岐するか。判断に使う値が閾値に届かないときの扱い
- 使うパターン: 上の表から
- 効果: 何が良くなるか。確かめ方（比較するデータ・指標）

## リスクと制約
外部送信するデータの範囲、秘密情報が state に入らないこと、API の失敗時の扱い、コスト、既存のテストへの影響。

## 確認事項
ドキュメントや API で確かめられなかった点、利用者に決めてほしい点。

## 次の一手
Issue にするか、見送るか、追加で調べるか。
```

## 守ること

- 提案書は提案までにとどめる。この手順では Jev を組み込む実装・依存の追加・Issue の起票はしない
- `TYPESAFE_API_KEY` などの認証情報を提案書に書かない。API に送る `state` に認証情報・秘密の値・個人情報を入れない
- 「提案書を書くとき」の手順に従って API で確認する。この確認には課金が発生する。実験のディレクトリにリクエスト数を数えるファイルを置き、応答も同じディレクトリに記録する。リクエストは 500 件を超えない
- 「該当なし」とする前に、判定・分類・採点・抽出をしている箇所が無いかを確かめる
- 文章は AGENTS.md の「日本語表現」に従う

## 行えないときと報告

利用者に尋ねたり run を止めたりせず、次のとおり進める。

- `TYPESAFE_API_KEY` が無いときは API での確認を行わず、ドキュメントとコードの調査だけで提案書を書く。API で確かめていないことを「確認事項」と報告に書く
- API の失敗や上限（500 件）到達時は、そこまでの結果で提案書を書き、失敗・到達を「確認事項」と報告に書く
- `gh` の失敗で対象の PR・Issue を読めないときは、提案書を作らず理由を報告する

提案書の完全パス（作らなかったときは理由）と、使ったリクエストの数を報告する。
