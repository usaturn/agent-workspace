# Issue #568 非対話レビューの行動・実機検証

## 対象と手法

- 対象: `usaturn/maatlog-poc#568`。開発環境のfeature worktreeでinline実装・全差分自己レビュー。独立したコードレビューを実施したとは扱わない。
- skill無し/ありの行動比較と、Claude Code・Devin・Piの実CLIによる保存/cleanup検証を、既存agent-runnerの `run_workflow` で同期・直列に実行した。concurrency=1。各実機requestの上限は600秒。
- 起動したworkerに再委譲、コード変更、GitHub投稿、別レビュアー成果の参照、CLI/依存の導入を禁止した。設定済みモデルサービスへの評価実行を除き、新たな外部サービス呼び出しを禁止した（初回の隔離違反は下記に記録）。
- 実機は小さな文書差分だけの専用local repo・bare remote・fake `gh` を使用。PR headと、その後の未push commitを別々に作り、remoteに後者のobjectが無いことを確認した。
- 最終3 runtimeのskill SHA256: `1eef231bd733804c7da3df587e54c471e863aaa1a50297f4447076d0549fad2b`。実機時のsource commitは `b588462`。後述の自己レビュー修正は失敗分岐のみに追加し、関連テストで検証した。

## 行動比較

同じ3ケースを新規Pi contextで比較した。A=Pi provider未取得時に設定から補わない、B=明示commitの全体diff/別保存先、C=skip済み指摘の扱いと成果欠落をゼロ件成功にしない、のケースである。

| 条件 | request | 秒 | exit / 停止 | 観測 |
|---|---|---:|---|---|
| pr-review無し | b367b8e17d3442f4a79ddbd54ebda429 | 73.07 | 0 / 確認済み | 基本判断は3ケースとも正しかった |
| pr-reviewあり | 6712bf0abc444b32b68a9197319f2b6d | 67.30 | 0 / 確認済み | 具体的helper引数、commit用保存名、Decided分類も特定した |

無しの評価を失敗したREDとは扱わず、一般判断の改善や有意な速度向上を主張しない。ありのworkerはmain skill・evidence/time-budget/noninteractive・共有形式の読み込みを自己報告し、outer identityでもpr-review hashを観測した。無しでもrepository-ownership等の必須知識は存在するため「全skill無し」という比較ではない。

## 最終版の実機完走

すべて outer state / payload status がsuccess、CLI exit=0、stop_confirmed=true。親の保存先にMarkdownとcandidate JSONの2件が存在し、共有schema/pair検査、v2 reviewer/timing一致、run/request/agent/roleの一致、repository/PR/pr_head/reviewed_headの一致、commit専用保存名、active_findings=0、cleanup=success、fixtureのHEAD/作業内容不変をcontroller側でも確認した。

| runtime | 観測モデル | CLI version | request | 秒 |
|---|---|---|---|---:|
| Claude Code | claude-opus-5-5 | 2.1.292 | f5135a27f54c4423b08993b9b16e7dec | 94.90 |
| Devin | SWE-2 Max | 3000.11.3 | 0d6ad4188e9b4ec6884aa3e77d5f7d47 | 449.59 |
| Pi | gpt-6.1-sol / openai-codex / xhigh | 未観測 | f7453f4f21ed4ad7a5913e3e1a613321 | 188.36 |

候補のprovenanceはhelperが観測した値だけを持つ。未観測のprovider/effort/session/CLI versionはunknown、waiting_secondsはnull。outer identityで得た追加情報は別に保存し、candidateへ設定値から補わない。candidateのskillsはhelperが固定したpr-review、outer identityにはruntimeが抽出した追加hashがあり、両者を同一の完全な読み込み一覧とは説明しない。

Claudeの2回の完走時はoutside_changesに別担当の `/workspaces/maatlog/.claude/worktrees/issue-562-fix-check` が記録された。今回のfixtureとfeature checkoutは不変だったが、別checkoutの変更の帰属を断定していない。Devin/Piの最終実行はoutside_changes=[]。

## 失敗を保存したうえでの修正

1. Claude初回（request `b715fa51c8ca4807b8e4fdad3bfb0869`、55.59秒）: 検証スクリプト内で後から変えたPATHはrunnerの起動時 `/proc/self/environ` に含まれず、子でreal `gh` が選ばれた。prepareが実GitHubにfixture識別子を照会して失敗した。隔離条件に違反したため成功には数えない。state/draft/WTは作成されず、payloadはfailed/active_findings=null。CLI exit=0・停止確認済み。後続起動を止めて原因を確認し、起動前PATH指定、stub解決先preflight、helper各呼び出しの明示env prefixへ修正した。修正版の最初の完走は103.78秒。
2. Devin 1回目（494.26秒）: helperは成果2件保存・cleanupまで実行したが、途中assistant textと最終raw JSONがstdoutに連結された。runnerはresponse_failed/payload=nullであり、ゼロ件成功には変換しない。
3. Devin 2回目（351.02秒）: 途中説明を禁止しても1行残り、同じ回収失敗を再現した。CLI exit=0・停止確認済みだったが実機成功には数えない。
4. 既存Devin adapterの境界を実行検証し、同じobjectでもraw JSON＋説明は失敗、最終JSONコードフェンスは成功になることを確認した。共有adapterは変更せず、skillのruntime節で対応済みの返却形式を選び、最終実機で成功した。Request/Receipt/Resultやpayloadの内容は変更していない。
5. 全差分自己レビューで、coverageをlistにした場合のAttributeErrorと、prepare後のbase fetch失敗でtarget/残存パスが構造化結果から落ちるケースを追加再現した（2 failed / 17 passed）。型ガードとprepare途中失敗の構造化返却へ最小限修正した。

## ローカル検証

- Task1: RED=新規9件失敗 → workspace suite 172 passed。commit `1686898`。
- Task2: 新規helper欠落のRED → 関連203 passed。commit `fb59bee`。
- 保存/cleanup詳細のRED=10 failed → 関連265 passed。
- 自己レビュー修正後: 関連267 passed、ruff合格、project Pyright=0 errors。
- active LSP probeはhelper2件で実施。review_runはclean。workspaceの補助ASTルール4件は、型検証済みnumberの変換およびCLI側で扱う意図した例外経路だった。LSP全体が無所見だったとは記録しない。
- skill-efficiency-check: issuesなし。日本語descriptionのtrigger検出にwarningが1件。実際のdescriptionはPR番号/URLのレビュー依頼を指定している。
- 正式 `./scripts/ci/verify-devenv.sh`: exit=0、3850 passed in 439.19s、ruff/format/Pyright合格。2026-10-07T20:04:20Z〜20:11:57Z（全体457秒）。親CI免除はこのローカル検証を省略する理由にしていない。

## 保存した検証材料と再現の条件

親main worktreeの `/workspaces/maatlog/tmp/agents/issue-568.4f1zvzrf/` に、`evaluate_skill.py`、`actual_review.py`、request/runner export/stdout/stderr/summary、RED/GREENログを保存した。最終実機ログは `actual-claude-opus-r3/`、`actual-devin-swe-r4/`、`actual-pi-gpt-r2/`。成果2件は親の `reviews/example/issue-568-fixture/#568-feature/` に保存した。いずれもgitignoredでありcommitしない。

再実行は専用の新しいcase/output directoryを使用し、fake gh directoryをPython起動前のPATHに入れる。工具shellでPATHが変わり得るため、prepare/completeにもそのPATHを明示してstubを先に検査する。role=inspect、result_shape=json、600秒、同期、1件ずつ、現在のskill/source root、未push objectを持つorigin一致のsource rootを指定する。実測identityが欠ける場合はunknown/failedとして止め、依存やCLIを再導入せず、stdoutから結果をcontrollerが捏造して成功へ書き換えない。
