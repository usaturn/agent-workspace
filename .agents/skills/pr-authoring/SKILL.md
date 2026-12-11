---
name: pr-authoring
description: "ワークスペースの PR を新規作成するとき、または既存 PR の本文を更新するときに使う。Issue を伴わない直接作成も対象。Issue 起票・PR レビュー・登録プロジェクトの PR 作成には使わない。"
---

# PR 本文の作成・更新

折り畳みを開かずに、変更後の挙動・条件ごとの根拠・残る判断が読める本文を作る。
書式・入力スキーマ・境界・診断は [PR 本文の共通書式 v1](../../pr-format.md) に定義する。
このスキルは本文の準備だけを担当し、呼出元の権限・競合確認・正式検証・CI・マージ手順を変えない。新しい承認待ちも追加しない。

## 1. 適用先と入力を確認する

`repository-ownership` に従い、作業対象 root と route を確認する。以下はワークスペースの worktree root での例。

```bash
git rev-parse --show-toplevel
uv run --project tools/devenv --locked python -m tools.workspace which "$PWD"
```

- `kind=workspace` かつ `repo=usaturn/agent-workspace` の PR 新規作成・本文更新に適用する。Issue 経由は `issue-to-pr`、Issue 無しの直接作成も同じ入口。
- 登録プロジェクトなら、そのプロジェクトの既存手順へ戻る。CLI が他 repo の保存済み実例を読めても、そこへ投稿する権限や新書式の適用範囲は広がらない。
- Issue 起票は `issue-authoring`、レビューは `pr-review` の担当。レビュー修正ループの push ごとに、このスキルが本文を自動更新するわけではない。

呼出元が、差分・受け入れ条件・実行ログ・Spec/Plan の判断記録・担当の実行記録から事実を集める。
本文作成時の HEAD は `git rev-parse HEAD`、検証 HEAD はその検証時の記録から採る。最新 PR HEAD の取得や競合確認は呼出元の既存手順で行う。
本文作成時の完全 SHA が取れなければ `current_head=null`。検証時に記録した短縮 SHA は `checks[*].head` にそのまま残し、完全 SHA へ補完しない。タイトルは対象と変更後の挙動が分かるものにする。

## 2. 1 PR 分の JSON を書く

[Issue 無し・未知 HEAD の完結した入力例](examples/no-issue.json) とスキーマを参照し、実際の値で `input.json` を作る。例の文章を実測証拠として転用しない。
未 commit の入力・本文・snapshot は、親 main worktree の `agent_tmp.py mkdir pr-authoring` で作った `tmp/agents/` セッションに置く。以下の `WORK` はその絶対パス、`PARENT` は `agent_tmp.py root` で確認した親 main worktree とする。

```bash
PARENT="$(uv run --no-project python .agents/scripts/agent_tmp.py root)"
WORK="$(uv run --no-project python "$PARENT/.agents/scripts/agent_tmp.py" mkdir pr-authoring)"
cp .agents/skills/pr-authoring/examples/no-issue.json "$WORK/input.json"
```

| 入力 | 記入する内容 |
| --- | --- |
| `summary` | 変更後に何がどう動くかを 1〜3 文を目安に書く。担当・時間の列挙では始めない |
| `issues` | 実在する関係だけを `closes` / `refs` で登録。Issue 無しは `[]`。番号を推測しない |
| `checks` | 受け入れ条件ごとの結果と根拠、正式検証を分け、判定と実測 HEAD をセットで残す。Issue との対応は各検証の `issues` へ |
| `remaining` | レビュアーに求める判断・未確認・繰越。理由がある未確認には次の方法も書く。無ければ `[]` |
| `details` | 設計判断・実行記録。呼出元が要求する内容を省略せず集める。直接作成で不要な記録は適用外の理由を記す |
| `current_head` | **本文作成時に観測したHEAD** の完全 SHA。不明は `null`。PR 番号は入力に足さない |

`passed` / `failed` は結果・根拠が必須。実測 HEAD 不明なら `head=null` と不明理由を記す。
`not_run` は理由と次の確認方法・時期、`not_applicable` は理由を記す。未実施や失敗履歴を削って成功にしない。
文書だけの変更も AGENTS.md「PR の検証」に従う。初回公開時は実行したローカル工程をその HEAD とともに記録し、結果が出ていない必須チェックは `not_run` として、対象 PR の最新 HEAD で再確認する方法を `next_step` に書く。
1 件の passed から PR 全体の成功をまとめて主張しない。

## 3. render → check → 目視確認

Python 3.14+ と `tools/devenv` の locked 環境を使う。事前の `.venv`・プロジェクト clone・GitHub アクセス・モデル CLI は不要。

```bash
uv run --project tools/devenv --locked python .agents/scripts/pr_format.py render \
  --input "$WORK/input.json" --output "$WORK/body.md"
# HEAD と TITLE は、呼出元が実際に観測した完全 SHA と投稿予定タイトル
uv run --project tools/devenv --locked python .agents/scripts/pr_format.py check \
  --body "$WORK/body.md" --head "$HEAD" --title "$TITLE"
```

更新では、呼出元が**最新本文を取得・保存**した `latest.md` を必ず渡す。

```bash
uv run --project tools/devenv --locked python .agents/scripts/pr_format.py render \
  --input "$WORK/input.json" --existing "$WORK/latest.md" --output "$WORK/body.md"
```

更新後も同じ check を実行する。生成域の外の手書き前後追記は保持され、JSON 後の追記は JSON の前へ移る。
境界破損・表示不一致・旧本文の拒否を、`--existing` を外した全置換で回避しない。
旧 PR・Web 手入力を移行するときは、担当が構造化案と保持する追記を明示して別の新規案を作り、最新本文との差分を確認する。

HEAD が不明な保存例は次のように check できるが、これは外部 HEAD との一致確認ではない。

```bash
uv run --project tools/devenv --locked python .agents/scripts/pr_format.py check \
  --body "$WORK/body.md" --title "$TITLE"
```

完全 SHA 同士の一致だけが確定。不一致はその観測 HEAD で未検証、短縮・不明は一致不明として元の判定・証拠を保つ。
`head_changed` なら最新の観測値で入力を見直して再 render/check する。必須な HEAD を取得できなければ呼出元の停止条件に従い、一致したことにしない。

目視で冒頭と折り畳みを確認する。見えるレベル 2 見出しは「変更の要点」→「検証結果」→「レビューの焦点・残件」、details の summary は「設計判断・実行記録」。
受け入れ根拠・正式検証の実測 HEAD・未実施理由と次の方法・残件は折り畳みの外、担当・時間・設計の経緯は中にあることを確かめる。
末尾の `pr-format:v1` JSON は 1 つ。自由記述は安全なテキストへ変換されるため、Markdown の装飾やコードフェンスを期待しない。

## 4. 呼出元が公開し、保存 snapshot を extract する

終了コード 0 の check を通った本文だけを、呼出元の既存の公開手順へ渡す。公開直前の対象 repo・最新 HEAD・タイトル・競合の確認を省かない。
既存手順が許す場合にだけ、`gh pr create` / `gh pr edit` の `--repo "$REPO" --body-file "$WORK/body.md"` に使う。CLI 自体は取得も投稿もしない。
本文の HEAD 表示は生成時点の観測であり、修正ループ push 後の最新検証は既存の状況コメントを参照する。自動本文更新があるとは説明しない。

作成後に、呼出元が取得した PR の repository・number・body と、その取得時に観測できた完全 HEAD（不明なら `null`）を JSONL の snapshot に保存する。
作成前に PR 番号を予想せず、作成後の snapshot から結合する。各行は次の形で、body には取得した最新本文を JSON 文字列として格納する。

```text
{"repository": "owner/repo", "number": 作成後に観測した番号, "body": 取得した本文, "current_head": 取得時の完全SHAまたはnull}
```

```bash
uv run --project tools/devenv --locked python .agents/scripts/pr_format.py extract \
  --input "$WORK/snapshots.jsonl" --output "$WORK/records.jsonl"
```

1 PR = 1 JSONL 行、識別子は repository + number。Issue 数・検証数・担当数で増やさない。
snapshot の HEAD 不明を本文の HEAD で代用しない。抽出時の freshness と検証の status は別々に読む。
異常があれば全件失敗し、既存出力を保持する。非 0 の後に古い出力を新しい成功結果として公開・採用しない。

## よくある取り違え

- 手書きは生成域の外へ。生成域内の可視文だけ直すと check に通らない。先頭の手書き H2 や raw HTML で表示順序を変えず、HTML の例はコードフェンスに入れる。
- Web テンプレートの手入力だけでは機械可読版にならない。空の v1 JSON を付けず、必要なら上の明示的な移行を行う。
- ローカル変換の成功は、証拠の真偽・外部ログの到達性・GitHub の競合解消を保証しない。
