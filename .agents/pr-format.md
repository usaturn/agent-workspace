# PR本文の共通書式 v1

## 適用範囲

新書式の投稿適用先は、repository-ownership の route check で `kind=workspace` となる
`usaturn/agent-workspace` のPRだけ。登録プロジェクトへの導入は別依頼とし、そのプロジェクトの既存手順に従う。
ローカルCLIは他repoの保存済みデータも扱える。取得・投稿・認可・GitHub上の競合制御は呼出元の責任であり、
このCLIはnetwork・gh・git・モデルCLIを呼ばない。

目的は、折り畳みを開かずに変更後の挙動、条件ごとの結果と根拠、残る判断が分かる本文にすること。
入力された証拠の真偽、外部ログの到達性、JSONと本文を同時に改変した場合の真正性は保証しない。
モデル名・時間・PR番号を自然言語から推測しない。

## コマンド

Python 3.14以上と既存の `tools/devenv` のlocked環境（pydanticと標準ライブラリのみ）を使う。
新規worktreeに `.venv` や登録プロジェクトのcloneが無くても実行できる。
ここでのパスは実際の入力・出力の保存先に置き換える。

```bash
uv run --project tools/devenv --locked python .agents/scripts/pr_format.py render --input input.json --output body.md
uv run --project tools/devenv --locked python .agents/scripts/pr_format.py render --input input.json --existing previous.md --output body.md
uv run --project tools/devenv --locked python .agents/scripts/pr_format.py check --body body.md --head <full-sha> --title '<title>'
uv run --project tools/devenv --locked python .agents/scripts/pr_format.py extract --input snapshots.jsonl --output records.jsonl
```

- `render`: 生成前にPR番号は不要。既存本文を渡したときは旧生成域を検査してから更新する。
  出力も内部でcheckし、成功した場合だけ書く。
- `check`: 書式の検査。成功時stdoutに観測結果のJSON、失敗時stderrに診断JSONを出す。
  公開前には、呼出元が実際に観測したHEADと投稿予定のtitleを渡す。
  `--head`・`--title` は任意だが、省略した項目の外部との一致は確認していない。
- `extract`: 全snapshotの検査後に1PRにつき1JSONL行を書く。混在異常入力は全体を失敗させる。
  `repository+number` が同じ入力は拒否する。Issue数・検証数・担当数で行数を増やさない。
- 成功は終了0、診断は終了2。argparseのusageエラーも非0。ファイルはUTF-8。
  書込みは検査完了後に同じディレクトリの一時ファイルから置き換えるため、変換・検査・書込失敗時は既存出力を保持する。
  親ディレクトリは事前に作っておく。

## 入力スキーマ

render入力は1PR分のJSON object。以下のキーはすべて必須（値の無い項目は明示的に `null`）。
未知キー・空白だけの説明・型変換・重複JSONキー・非JSON定数は受け付けない。
PR番号や書式versionをrender入力に足さない。

| キー | 値・意味 |
|---|---|
| `repository` | `owner/repo`。英数字で始まり、各側に英数字・`.`・`_`・`-`を許す |
| `title` | 非空文字列。対象と変更後の挙動が分かるかは執筆時に人が確認する |
| `summary` | 非空文字列。変更後の挙動。1〜3文を目安とするが文字数から推測・分割しない |
| `issues` | Issue関係の配列。Issue無しは `[]` |
| `checks` | 1件以上の検証の配列 |
| `remaining` | 判断・未確認・持ち越しの配列。無ければ `[]` |
| `details` | 非空の設計判断・実行記録。不要な直接作成では適用外の理由を1行で書く |
| `current_head` | **本文作成時に観測したHEAD**。完全40桁のhex SHA、または不明なら `null` |

### issues と検証のIssue参照

`issues` の各要素は `repository`, `number`（正の整数）, `relation`（`closes` / `refs`）。
同じIssueの二重登録・矛盾する関係は拒否する。repositoryの大文字小文字は同じ識別子として比較し、資料の表記は残す。
表示は同repoなら `Closes #N` / `Refs #N`、別repoなら `Closes owner/repo#N` / `Refs owner/repo#N`。
検証側の `issues` は `repository`, `number` のみの配列で、上の `issues` に登録したIssueだけを参照できる。
Issue無しの検証は `[]`。1検証から複数Issueを参照しても検証・PRの行を増やさない。

### checks

各要素は以下の全キーを持つ。並びは抽出にそのまま保存し、表示だけ `acceptance → formal → other` に安定整列する。

| キー | 値・意味 |
|---|---|
| `id` | PR内で一意の非空文字列。再生成でも同じ確認には同じIDを使う |
| `kind` | `acceptance` / `formal` / `other` |
| `issues` | 関係するIssue参照の配列 |
| `target` | 対象・受け入れ条件の非空文字列 |
| `status` | `passed` / `failed` / `not_run` / `not_applicable` |
| `result` | 結果の説明。`passed` / `failed` では必須。それ以外は既知の情報、または `null` |
| `evidence` | コマンド・実行記録・ログ等の根拠。`passed` / `failed` では必須。それ以外は既知の情報、または `null` |
| `head` | 実測検証HEAD。7〜40桁のhex SHA、または `null`。短縮を完全SHAに補完しない |
| `head_unknown_reason` | `passed` / `failed` の `head=null` では必須。それ以外は既知の理由、または `null` |
| `reason` | `not_run` / `not_applicable` では必須。その他は既知の理由、または `null` |
| `next_step` | `not_run` では必須。確認方法と、指定があれば「マージ後」等の時期もここに書く。その他は既知の情報、または `null` |

判定は根拠・実測HEADと一緒に保持する。failed・未実施・適用外・空欄を成功へ変換しない。
`remaining=[]` でもnot_runの理由と次の確認方法を折り畳みの**外**に表示し、「残件なし」とは表示しない。
1件のpassedからPR全体の検証成功を主張しない。公開時点で未確認の必須チェックは `not_run` とし、`reason` と `next_step` に確認時期・対象を記録する。ローカルで実行した `local_verify` とは別の検証として扱う。

### remaining

各要素は `description`（非空の説明）, `reason`, `next_step`, `evidence`, `head`, `tracking` の全キー。
説明以外は不明・不要なら `null`。文字列を指定する場合は非空。
`head` は発見HEADで7〜40桁のhex SHA。`tracking` は既知の追跡先をそのまま記す。
`reason` を指定した未確認には `next_step` が必要。未実施確認をdetailsだけに押し込まない。

### 最小例（Issue無し・未実施）

```json
{
  "repository": "example/docs",
  "title": "docs: 導入手順に検証方法を追加",
  "summary": "導入後に何を確かめるかを追記する。",
  "issues": [],
  "checks": [{
    "id": "device", "kind": "acceptance", "issues": [],
    "target": "新規環境で手順どおり起動する",
    "status": "not_run", "result": null, "evidence": null,
    "head": null, "head_unknown_reason": null,
    "reason": "実機が無い", "next_step": "マージ後に新規環境で起動する"
  }],
  "remaining": [],
  "details": "直接作成した文書のためエージェント実行記録は適用外。",
  "current_head": null
}
```

実例fixtureは `.agents/scripts/tests/fixtures/pr_format/{947,419,405}.json`。
fixtureの外側の `number` はsnapshot作成用、`input` だけがrender入力。
保存済みPRの最小限の事実を転記しており、元PRをv1として扱ったり書き換えたりしない。

## HEADの鮮度と観測時点

本文の比較対象は必ず「本文作成時に観測したHEAD」として表示する。
`head` と `current_head` が同じ完全40桁のときだけ一致を確定する（hexの大文字小文字は同値）。
異なる完全SHAなら、その観測HEADでは未検証。短縮・不明が片側にでもあれば一致不明。
元のstatus・根拠・実測HEADは変更しない。一致はその検証の実行の記録であり、PR全体の成功ではない。
not_run / not_applicableのHEADが一致しても実行済みとは表示しない。

- `check --head`: 呼出時の観測値と保存済み `current_head` が異なるか、保存済みが不明なら `head_changed`。
  古い本文の公開を止め、最新の入力で再renderする。`--head`省略のstdoutでは全検証のfreshnessはunknown。
- snapshot `current_head`: 抽出時点の観測値として検証ごとに鮮度を再計算する。
  snapshotに無ければ、本文に値があっても抽出時点の観測には流用しない。
- freshnessは `current`（完全SHA一致）, `stale`（完全SHA不一致）, `unknown`（短縮・不明）。
  **判定の成功とは別の軸**であり、failedのcurrentもあり得る。

## 正規出力と手動更新範囲

v1の正規描画は互換性の一部。ラベル・順序・改行・文字参照等の見た目だけの変更でも、
既存v1の検査を壊さないよう別versionと移行方針を検討する。
rendererの正規出力はLF。入力の可視域と正規描画の比較ではCRLFとLFの違いだけを許容し、混在も受け付ける。
文字やHTMLの改変、裸のCRはこの比較で除去しない。入力全体の改行は正規化しない。

可視域は行頭の `<!-- pr-format:visible:start:v1 -->` と `<!-- pr-format:visible:end:v1 -->` の1組。
先頭の見えるレベル2見出しはこの順序に固定する。

1. `変更の要点`（summary・title・Issue関係）
2. `検証結果`（条件ごとの判定・結果・根拠・実測HEAD・観測HEADとの関係）
3. `レビューの焦点・残件`（remainingとnot_run）

続く `<details>` のsummaryは `設計判断・実行記録`。
自由記述はMarkdownやHTMLとして実行せず、ASCII構文記号を数値文字参照にした安全なテキストとして表示する。
改行は `<br>`、CRは文字参照。コード例、引用符、HTMLコメントや境界文字列を含められる。
任意HTML/Markdownの装飾をそのまま保つ仕様ではない。内容は埋込JSONに元の文字列で残す。

機械可読域は、行頭の `<!-- pr-format:v1`、改行、同じ入力のJSON、改行、`-->`、改行。
JSONはUTF-8・2スペースindentで、`<` / `>` を `\u003c` / `\u003e` にする。
本文末尾に1つだけ置く。可視域とJSONの対応は同じ正規rendererで検査する。
手編集で見える証拠だけ変えた本文は拒否する。

手書き追記は**2つの生成域の外**に置く。
各生成域は開始行の先頭から終了行の直後のLFまで（CRLFの場合は直前のCRも含む）を所有し、初回renderは両域の間にLFを1つ置く。
それ以外のバイト（CRLFや空行も含む）と相対順序は再生成でも保全する。
JSON後の追記はそのままJSONの前へ移し、JSONを末尾へ戻す。
追記の最後にLFが無ければ境界を独立した行にするLFを1つだけ補い、次回からは領域外として保全する。
追記検査の緩和はrenderの既存入力の末尾配置だけ。出力・通常check・extractでは緩めない。
同じ入力の再生成で生成域・空行を増やさない。

- 手書きのコードフェンス内のマーカーは境界としない。fenceの開始・終了条件は既存 `issue_format.scan_lines` を再利用する。
  PR側でコメント・コードの文脈と引用・リストの継続を解決し、境界走査と手書き領域の検査に同じ解釈を使う。
  引用内のコード例も除外し、引用やリスト項目を抜けると、その内部の囲みも終了する。
  閉じた通常コメントの中のフェンス・H2は境界や囲みの状態を変えない。
  逆に、実フェンス内のコメント文字列でフェンスの外の内容を検査対象から外すことはない。
- 生成域の前にATX/setextのH2を置いた本文、未閉鎖コメントやraw HTMLで表示を隠し得る手書き領域は拒否する。
  引用・リスト内のH2（入れ子やリスト記号の無い継続行を含む）も先行見出しとして検査する。
  リストの字下げは内容位置から判定し、通常のインデント付きコードをH2とは見なさない。
  比較記号、URL・メールのautolink、バックスラッシュでエスケープした構文文字はraw HTMLと見なさない。
  手書きHTMLの例はコードフェンス、または同じ長さのbacktickで閉じたコードスパンに入れる。
  コードスパンは段落内の改行を含められるが、空行・見出し・フェンス・HTML blockをまたいでガードを無効にはしない。
  閉じた通常コメントは利用できる。未閉鎖コメントやraw HTML、先行H2の拒否は維持する。
  任意Markdown/HTMLの意図を推測したり、壊れたMarkdownを修復したりするparserではない。
- マーカー無しの旧PRやWeb手入力はv1と見なさず、自動変換しない。
  移行するなら、担当が構造化入力と残す追記を明示して新規案を作る。
- 上限65536文字は切り詰めず拒否する。手編集を黙って消すフォールバックは無い。

## snapshot と抽出レコード

snapshot JSONLの各行は `repository`, `number`, `body` が必須、`current_head` は任意（完全SHAかnull）。
CLIは保存済みbodyを読むだけで取得しない。埋込repositoryとsnapshotのrepositoryが異なる場合は拒否する。
1PRに複数の関係Issue・検証・担当があっても出力は1行。

レコードはrender入力の全項目を保持し、次を加える・区別する。

- `number`: snapshotで観測した番号。
- `body_current_head`: 埋込入力の `current_head`（本文作成時の観測）。
- `current_head`: snapshotの `current_head`。省略・nullならnull。埋込値で補完しない。
- `checks[*].freshness`: snapshotの観測値で再計算した鮮度。その他の検証項目は入力のまま。

正常行と異常行を混ぜて部分成功にはしない。全件検査の後だけ出力ファイルを置き換える。

## 診断コード

stderrは `{"code": "...", "message": "..."}`。messageの文言は固定APIではなく、reasonの区別にはcodeを使う。

| code | 意味 |
|---|---|
| `legacy_body` | 認識できる生成ブロックの無い旧本文（コード例だけにある場合も含む） |
| `unknown_version` | 未対応の境界version |
| `boundary_invalid` | 境界の欠落・重複・順序違い・形の不正 |
| `invalid_json` | JSON破損・重複キー・非JSON定数・コメント早期終了・未escapeの山括弧 |
| `invalid_data` | render入力または埋込データがモデル仕様を満たさない |
| `display_mismatch` | 正規描画と可視域が一致しない |
| `unsafe_manual_context` | 手書き領域のHTML・コメントが生成域を隠し得る |
| `heading_order` | 生成域より前にH2がある |
| `json_not_terminal` | JSON後に追記がある（renderの旧入力だけ許容） |
| `body_too_long` | 本文上限超過 |
| `invalid_head` | checkで渡したHEADが完全SHAでない |
| `head_changed` | checkの観測HEADと本文作成時の観測が異なる・保存済みが不明 |
| `title_mismatch` | 提示タイトルが空・埋込タイトルと不一致 |
| `invalid_snapshot` | snapshotが入力仕様を満たさない |
| `repository_mismatch` | 埋込repositoryとsnapshotが不一致 |
| `duplicate_pr` | 同じPR識別子の入力が重複 |
| `round_trip_failed` | 生成した本文を入力に復元できない |
| `io_error` | ファイル・UTF-8の読み書きの失敗 |

## 導入後10PRの人による評価

最初の10PRについて、人が折り畳みを開かずに次を答えられるかを確認する。

- 変更後に何がどう動くか。
- 受け入れ条件をどんな根拠で確かめたか。未実施なら理由と次の確認方法・時期。
- レビュアーが判断すること、持ち越し・未確認は何か。

目標は10/10、空本文0/10。各PRについて repository+number、評価日、評価者、上の3項目の可否、
総合可否、不足項目、空本文かどうかを記録する。HEADの時点や未実施を誤認した場合も不足として残す。
10本そろった時点で結果と改善点を人が整理する。待機・自動監視・自動収集は今回の実装範囲に含めない。
