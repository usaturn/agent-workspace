---
name: planning-parallel-issues
description: "GitHub の親 Issue と並行して進める Sub Issue のボード作成・更新、ボードから次に着手できる子候補の照会、親 Issue から 1 件選んで issue-to-pr で PR 作成まで実装する依頼、または明示的な計画・別セッションへの agent-handoff 引き継ぎで使う。ボード作成・照会だけでは実装・claim を行わない。"
---

# 並行 Issue の計画

親 Issue を、独立したセッションの入口にする。並行して進められるかどうかは、明示した依存関係と重ならない担当範囲で決まる。着手できるかどうかは、取得し直した最新の証拠で決まる。親からの選択は読み取り専用で行い、通常の子実装は実行側（`issue-to-pr`）が最新状態を再確認して claim を 1 回だけ取得・保持・解放する。

このスキルを使うことを宣言する。書く前に、リポジトリの規則、既存の Issue、コード、利用できるスキルを読む。Issue の本文と報告は、利用者の言語で書く。

## 依頼された操作を選ぶ

| 利用者の依頼 | 必要な手順 | 完了の条件（終端） |
|---|---|---|
| タスクを分解する。親 Issue と Sub Issue を作成・更新する（ボードのみ） | [issue-board.md](references/issue-board.md) と [github-operations.md](references/github-operations.md) を読む。親・子の本文・ラベル・機械可読ブロックの書式として、共有の Issue 書式 [.agents/issue-format.md](../../issue-format.md) も読む | 公開したボード、native の関係、確認済みの開始指示で終了。子の claim・実装はしない |
| ボードから次に着手できる子・候補を照会する（「次に着手できる子を教えて」など） | [session-workflow.md](references/session-workflow.md) の「読み取りでの選択」を読み、最新の全ページから候補と blocker を調べる | 読み取り専用で候補・理由・blocker を返して終了。claim・実装・書き込みはしない |
| 親から 1 件選んで PR まで実装する（ボード作成後の「そのまま 1 件進めて」を含む） | [session-workflow.md](references/session-workflow.md) の「読み取りでの選択」「実行側の事前確認と claim」「継続・公開・解放」と [github-operations.md](references/github-operations.md) を読み、選んだ子の完全 URL と利用者の元オプションで `issue-to-pr` へ継続する | 同じ依頼内で `issue-to-pr` により PR 作成（`--merge` 明示かつ通常 branch ならループ終了）まで完了し、結果記録後に自分の SHA のみ claim を解放。事前の 4 点公開は要求しない |
| 計画だけ・別セッションへの引き継ぎを明示する（「Spec/Plan/handoff まで」「別セッションへ引き継いで」など） | [session-workflow.md](references/session-workflow.md) の「明示された計画の引き継ぎ」と [github-operations.md](references/github-operations.md) を読む（必要に応じて `agent-handoff` を使う） | 明示された範囲（Spec → Plan → handoff の対、復元確認、claim 解放）で終了。実装しない |

既存の Issue と有効な成果物を再利用する。ボードの作成・更新と子 1 件の実装（または明示計画）の両方を頼まれた場合は、ボードを作成・確認してから対応する操作へ進む。ボードを作っただけでは、どの子も claim したことにならない。「ボードを更新して」を断りなく実装に置き換えない。子 Issue を直接名指しした実装依頼は `issue-to-pr` が入口になり、親からの選択には戻らない。明確な操作を伴わない URL は、会話の中の依頼を引き継ぐ。

- **Pi の明示起動制約と入力の保持:** 自然言語だけの依頼で `/sp-*`・`/skill:*` 限定のセッション（明示入口から起動していない場合）では、「読み取りでの選択」で子を 1 件選び、その完全 URL と利用者が書いたオプションの元の文字列を保持した明示入口（例: `/sp-brainstorm <選んだ子の完全 URL> [元のオプション] issue-to-pr を使い、推奨案で進めて途中で止めずに PR まで作成せよ`）を案内して終了する。モデルがスラッシュコマンドを実行したふりをしない。すでに明示入口（例: `/skill:planning-parallel-issues`、`/sp-*`）から開始した run では、次のコマンド入力を待たず、同じ依頼内で `issue-to-pr` へ進む。選択した子の URL 以外の入力（利用者が指定した `--implement`・`--spec-review`・`--design-review`・`--merge`・ループ用オプションの順序・値・相対位置）を改変・補完・修復せず、親選択を頼む自然文はオプション列に混ぜない。

## 完了の規則

- **ボード:** 具体的な受け入れ基準、依存関係の DAG、ファイルの担当、共有インターフェースの担当者、検証、native の Sub Issue と `blocked_by`、親の中の自己完結した開始指示。親・子の本文は、共有の書式の必須の節にボード固有の項目を足した形にし、親・子に 5 系統のラベルと機械可読ブロックを付ける。公開の前と公開後の読み戻しで `issue_format.py check` に通し、不足するラベルは利用者の承認を得てから作る。`planning:`・`implementation:` ラベルは通常の進捗で新規付与しない（既存ラベルは消さず、実装の許可や完了の証拠にもしない）。詳細は `issue-board.md` と `github-operations.md` に置き、ここには写さない。
- **選択（読み取り専用）:** 判断の前に、親、native の子、子本文、コメントの全ページ、依存先の結果、PR、claim ref を取得し直す。`gh api --paginate` を使う。親の Ready や既存の `planning: ready` は snapshot であり実装許可でも除外条件でもない。実装の前提条件を満たすのは、`state_reason=completed` で close され、必須 PR が対象 branch にマージされ、必要な入力が利用できる先行 Issue だけである。`not_planned` と `duplicate` は条件を満たさない（duplicate は重複先を確認する）。他者の claim、対応する open PR、未完了の依存、明示承認待ちも選択・着手を妨げる。条件を満たす子が無ければ、blocker を報告し、claim せずに終える。
- **所有権（実行側で 1 回）:** 選択と実行（claim 取得）を分離する。通常実装は選択側で claim せず、実行側（`issue-to-pr`）が worktree 作成前に最新状態・権限・制約を再確認したうえで、`github-operations.md` の一意の空 commit と固定 remote ref の新規作成で claim を 1 回だけ取得する。取得前に SHA を保存し、外部書き込みとソース編集の前に自分の SHA と一致するか確かめ直す。他者の SHA は古さにかかわらず上書き・削除せず、自分の保存した SHA だけ `force-with-lease` で解放する。
- **通常実装の継続（`issue-to-pr`）:** 通常着手で planning 側だけの事前公開・復元 4 点（Spec・Plan・handoff・manifest）を求めない。選んだ子の完全 URL と利用者の元オプションで `issue-to-pr` へ進み、設計（Spec）・Plan・実装・検証・PR 作成（統合 branch は PR まで、`--merge` 明示かつ通常 branch はループ finish まで）を一貫して行う。既存の有効な Spec/Plan/handoff や記載済みの PR 向き先があれば現状整合を確かめて再利用する。結果記録の公開確認後（自分の SHA を保持した停止時は停止記録の確認後）に自分の SHA のみ解放する。claim 取得前の停止や失権時は、子へ書き込まず他者 SHA を削除しない。
- **明示された計画の引き継ぎ（計画専用経路）:** 利用者が計画（Spec → Plan → agent-handoff）や別セッションへの引き継ぎを明示したときだけ、`session-workflow.md` の「明示された計画の引き継ぎ」に従う。外部書き込みの前に同じセッションが claim を 1 回取得・確認・解放し、4 点を hash とともに公開して新しい空ディレクトリへ復元・検証してから `planning: ready` として終える。実装の子は open のままにする。

## よくある誤り

| 誘惑 | 必要な対応 |
|---|---|
| 「親から選ぶ時点で claim を取り、実装側でもう一度 claim する」 | 親からの選択は読み取り専用。claim の取得・確認・解放は実行側（`issue-to-pr`）が 1 回だけ行う |
| 「通常の実装依頼でも、Spec・Plan・handoff・manifest の 4 点を公開して止まる」 | 4 点の事前公開は明示的な計画・引き継ぎの依頼だけ。通常の実装は同じ依頼内で `issue-to-pr` を PR まで続ける |
| 「コメントして assign し、読み直せば競合を防げる」 | セッション固有の SHA で、固定 ref をアトミックに新規作成する（`github-operations.md`） |
| 「古い claim はたぶん放置されている」 | そのまま残し、所有者と ref を報告する |
| 「選んだ子の URL に、オプションを補ったり親 URL を混ぜたりする」 | 選んだ子の完全 URL と利用者が指定した元のオプション文字列だけをそのまま渡す |
| 「ボードの項目があれば共有の書式の節は要らない。ラベルは後で付ければよい」 | 両方を書く（共有の書式の必須の節に、ボード固有の項目を足す）。ラベルは Issue を作る前に用意し、公開の前の検査と公開後の読み戻しで確かめる |

所有権が不確かなとき、選択後に競合が生じたとき、並行する子が同じ共有インターフェースを編集するとき、または明示計画で handoff の成果物を復元できないときは、成功を宣言する前に止めて直す。
