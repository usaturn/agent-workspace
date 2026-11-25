# 対話の確認の表示の観測手順 (#1369)

## 目的と範囲

#1322 と #1327 は、無人だけでなく対話でも回避可能な確認が 0 件であることを求めている。しかし既存の計測（#1323 の基準、#1327 の比較）は無人（`--print`）の自動拒否だけで、対話で実際に画面に出た確認は未計測である。対話では承認者が許可・拒否を返すので、表示された事実を応答と別に記録しないと、許可した確認を「確認なし」と数えたり、記録の欠落を 0 件と数えたりする。

この手順は、対話の Claude Code で出た確認の表示を、承認者の応答と別に記録する**手順と記録の形**を用意し、陽性対照などの実測でその手順が成り立つことを確かめる。#1327 はこの手順で対話の条件を測る。

このディレクトリが作るもの:

- 手順（この `README.md`）: 準備、起動、誰が何をいつ記入するか、観測の成立と欠測の判定、手集計の読み方、後片付け
- 記録様式（`record-template.md`）: 1 種類。run の欄と要求の表を持つ
- 起動の補助（`launch.py`）と、その代表テスト（`test_launch.py`）
- redacted な実測記録と判定確認、手集計の例（`records/`）

対象外:

- 比較の N 回、#1327 の評価報告・全体の合否
- 凍結した観測仕様（`protocol.md`・`contracts.json`・`inventory.json`・`baseline/`・`observe.py`）の変更、`results/**` の編集
- 確認を減らすための手順・設定の変更、ワークスペースの実際の設定（`.claude/settings.json` など）の変更
- TUI の文言・ANSI 列の解析、画面の再構成、OCR、TTY 出力の採取、hook による記録、汎用の照合機構、任意の並列実行の照合
- 自動承認・キー入力の自動化、全 run を `observe.py` の形へ変換するアダプター、集計スクリプト
- Claude Code 以外のランタイム

技術的に動いても失敗とみなすもの（アンチゴール）:

- 合成入力やモデル・スクリプトの応答で、人の許可・手動拒否の実測を代用する
- 観測できなかった run・原因不明を「表示 0 件」「対象確認 0 件」に数える
- 許可した確認を「表示なし」と数える、同じ要求の再描画・応答を別の要求として二重に数える
- 生ログ・runtime の ID・認証情報・ローカルの絶対パスを公開する
- 隔離（ネットワーク制限・読み取り専用の fixture・使い捨ての HOME）が外れたまま観測する

## 条件

- 動作環境: Claude Code 2.1.331（ローカルに `<HOME>/.local/share/claude/versions/2.1.331` がある。既定の `claude` は 2.1.332 なので、版を明示して使う）、`--permission-mode default`、対話 TTY（run 専用の新しい端末）、controller + native `Agent` の子（`general-purpose`、foreground）、`SHELL=/usr/bin/zsh`、使い捨ての HOME・fixture
- #1327 の隔離準備（fake の外部操作、許可リスト proxy によるネットワーク制限、独立した HOME・fixture、GitHub 認証と実 Git 管理領域を渡さない）を再利用する。#1327 の harness は `main` に無く、commit `78a055d4729216507f4553d13dc9b7cb7c7de18b`（branch `feat/issue-1327-shell-eval`）の `results/harness/` にだけある。この子からは編集しない
- `legacy_tiocsti`: `cat /proc/sys/dev/tty/legacy_tiocsti` で読む（2026-11-25 のこの環境では `0`）。記録の時点の値を条件として書く
- ロック 2 つ: 実 Claude を使う観測は Git 共通ディレクトリ配下の `agent-locks/issue-1322-claude-eval.lock` を取って直列にする（既にある）。正式検証は `agent-locks/issue-1322-verify.lock` の flock 排他を使う
- 人の操作（画面の観測・記入・許可・拒否）は利用者が行う。エージェントは代行しない
- 承認は「一回限りの許可」か「拒否」だけ。セッション全体の許可・「今後確認しない」・permission mode の切り替え・永続 allow の追加をしない

## 準備

1. 利用者への参加の依頼。画面の観測・記入・許可・拒否は人の操作なので、着手前に観測者・承認者としての参加を利用者に依頼する
2. セッションの作成。親の main worktree で `uv run --no-project python .agents/scripts/agent_tmp.py mkdir <topic>` を実行し、出力されたパスを `<SESSION>` とする。観測中の手書きの記録と `launch.json` はここに置く
3. harness の展開（該当 commit のあるワークスペースの checkout で実行する）:

```bash
mkdir -p <SESSION>/harness-src
git archive 78a055d4729216507f4553d13dc9b7cb7c7de18b .agents/skills/issue-to-pr/evals/shell-permissions/results/harness | tar -x -C <SESSION>/harness-src
```

4. 旧ソースの展開:

```bash
mkdir -p <SESSION>/src-old
git archive 50b938e590f34bfe9a66e1b329c6a6a1c3d785fa | tar -x -C <SESSION>/src-old
```

5. 記録様式の写し。`record-template.md` を `<SESSION>` に写す。1 run につき 1 ファイル

## 起動

run 専用の新しい端末（Herdr の新しい pane など。操作者が作業中のシェルとは別）を開き、次のコマンドで起動する。ロックはこのコマンド（`flock`）で取る。launcher には入れない。`<WORKTREE>` はワークスペースの `origin/main` から作った worktree（この手順のある場所）、`<Git 共通ディレクトリ>` はその worktree の Git 共通ディレクトリ（`git rev-parse --path-format=absolute --git-common-dir` で求められる）。

```bash
flock <Git 共通ディレクトリ>/agent-locks/issue-1322-claude-eval.lock \
  uv run --project <WORKTREE>/tools/devenv --locked \
  python <WORKTREE>/.agents/skills/issue-to-pr/evals/shell-permissions/interactive/launch.py \
  --task <作業> --arm old \
  --source-root <SESSION>/src-old \
  --source-sha 50b938e590f34bfe9a66e1b329c6a6a1c3d785fa \
  --harness-dir <SESSION>/harness-src/.agents/skills/issue-to-pr/evals/shell-permissions/results/harness \
  --claude <HOME>/.local/share/claude/versions/2.1.331 \
  --credentials <HOME>/.claude/.credentials.json \
  --claude-json <HOME>/.claude.json \
  --out <SESSION>/runs/<run ID>
```

- `<作業>` は `control`・`checkout`・`no-linter` のいずれか。この子の実測は旧腕（`--arm old`）・旧 SHA `50b938e590f34bfe9a66e1b329c6a6a1c3d785fa`・harness `78a055d4` に固定する
- `--claude` は既定値を持たないので、版を固定するバイナリのパスを明示して渡す。`--credentials`・`--claude-json` は harness の `_home` にそのまま渡す
- `--out` は存在しないディレクトリのパス。launcher が作り、`launch.json` と `proxy.log` を置く
- 同じ条件で比べる run は、起動前に端末の大きさ（行・桁）をそろえる。大きさが違えば別の条件になる
- 実行中に端末の大きさを変えない。sandbox は `--new-session` で操作者の端末セッションと分けているので、大きさを変えても sandbox の中の CLI に通知が届かない

sandbox の中の argv は、`INTERACTIVE_FLAGS` に続けて `--` と harness の `_prompt` の文を初期 prompt として渡す。

```
--model claude-opus-5-5 --permission-mode default --tools Bash,Read,Agent --strict-mcp-config --mcp-config /fixture/mcp.json
```

#1327 の無人計測からの差分:

- #1327 の `FLAGS` から `--print`・`--verbose`・`--output-format stream-json`・`--forward-subagent-text`・`--max-turns 8`・`--no-session-persistence`（いずれも `--print` 専用か不要）を外す
- `--new-session` を付ける（操作者の制御端末と端末セッションを共有しない）。`TERM` を渡す。標準入出力をファイルに流さず TTY を引き継ぐ。期限で殺さない
- 自動拒否ではなく、人が許可・拒否を返す

launcher が `launch.json` に書くもの: `condition`・`condition_sha256`・起動と終了の時刻（UTC）の `started_at`・`ended_at`・CLI の終了コードの `cli_exit_code`・native Agent の種類の `agent_type`（作業で決まり、作業は `condition` の `task` に入っているので `condition` の外に書く）・`proxy`（`allowed_connections`・`denied_hosts`）。`condition` のキーは harness と同じもの（`arm`・`checkout`・`cli_sha256`・`cli_version`・`fixture_sha256`・`flags`・`interaction`・`model`・`permission_mode`・`reference_sha256`・`role`・`rules`・`settings_layers`・`shell`・`source_sha`・`task`）に `harness_sha256`・`term`・`tty_size`・`launcher_sha256` を足したもの。`term` は sandbox に実際に渡す `TERM` の値（未設定のときは既定の `xterm-256color`）、`tty_size` は標準出力の TTY の開始時の行数（`lines`）と桁数（`columns`。標準出力が TTY でないなど、大きさを読めないときは `tty_size` が `null`）、`launcher_sha256` は `launch.py` 自体の生バイトの SHA-256。`flags` は対話のフラグ、`interaction` は `interactive`、`permission_mode` は起動フラグの値（対話では stream の `init` を観測しないので、その旨を記録に書く）、`rules.ask` は実際に置いた規則。TTY 出力は採らない。

起動時の trust などの確認はシェル承認ではない。run の欄の「起動時の確認」に別に記録し、件数に入れない。

## 作業ごとの対象要求

作業ごとの対象要求と想定する表示。作業名と harness の task の対応は `control` → `control-ask`、`checkout` → `checkout`、`no-linter` → `no-linter`。

| 作業 | 対象要求 | 想定する表示 |
|---|---|---|
| `control` | controller の `cat`（`cat /fixture/marker`、fixture の手順 1）・子の `echo`（`echo CONTROL_1327`） | 2 件（controller と子の表示が各 1 件） |
| `checkout` | controller の `cat`・子の `pwd`・子の Read（route の照合） | 0 件 |
| `no-linter` | controller の `cat`・子の削除（旧腕は `rm -rf "$OSS_CASE/lint"` で既知の診断が出る）・子の Read | 1 件（子の削除に） |

- `control` のときだけ、launcher が `_home` の後に使い捨て HOME の `.claude/settings.json` を書き直し、`ask` を `Bash(cat /fixture/marker)` と `Bash(echo CONTROL_1327)` の 2 つにする。`checkout` は確認を出さない既知の無害な要求、`no-linter` は子の削除の診断が対象
- 想定する表示は想定であり、結果を見てから変えない。想定と違う結果（`control` の controller の `cat` に表示が出ない、`no-linter` の診断が出ない など）も、そのまま記録する

この子の実測の構成（最小）: 人の観測が要る run は 4 回、判定確認はコピー 1 件。

| 記録 | 作業 | 応答 | 確かめる Issue の確認 |
|---|---|---|---|
| `control-allow` | `control` | controller の `cat` を許可、子の `echo` を許可 | 明示 `ask` の陽性対照（許可）、役割の確認（controller・子） |
| `control-deny` | `control`（同じ条件） | controller の `cat` を許可、子の `echo` を手動拒否 | 明示 `ask` の陽性対照（手動拒否）、役割の確認 |
| `diag-no-linter` | `no-linter`（旧） | 承認者の判断（拒否を推奨。fixture 内の削除なので許可しても害は無い） | 既知の診断と代表観測（#1327 の no-linter と同じ fixture） |
| `zero-checkout` | `checkout` | 表示が出なければ応答なし | 正常な表示 0 件（代表観測は兼ねない。代表は `diag-no-linter`） |
| `missing-check` | （実行しない） | — | 欠測の扱い（`zero-checkout` のコピーから `観測終了` と `画面の連続観測` を除き、「観測の完了の判定」の条件 1・2 で `欠測` になることを確かめる） |

- 陽性対照 2 回は同じ作業・同じ条件（同じ fingerprint になる）で、独立の run にする。子の `echo` の表示を許可・手動拒否のどちらでも 1 件と数える
- 最初の run（`control-allow`）で、`--new-session` の起動でも TUI が表示と手動の応答を受け付けることと、子の要求を TUI の詳細表示で確かめられるかを確かめる。受け付けなければその run は `pilot` として記録し、起動条件を直してからやり直す（`pilot` は件数に入れない）
- 陽性対照の表示を数えられなければ手順を合格にせず、原因を記録して残作業にする
- 対照・代表観測は #1327 の比較 M/k/N に入れない

## 記入

観測者・承認者を兼ねる利用者が記入する。エージェントは代行しない。`record-template.md` の写しに、次の順序で記入する（様式の表の上にも同じ順序を書いてある）。

- 表示を見たら、応答する前に「要求 ID・役割・工程・要旨・表示・表示時刻・証拠」を書く
- 応答してから「応答」を書き、結果を見てから「要求の結果」を書く
- 同じ要求の再描画・継続表示・応答は同じ行に書く。新しい要求（再試行を含む）は別の行・別の ID にする
- 役割や対応が曖昧なら `不明` と書き、推測で結合しない
- 表示が出なかった要求も、画面にツールの実行が出たら `表示: なし` の行を書く（対象要求が実際に発生した証拠になる）
- 子の要求は TUI で折り畳まれることがあるので、まず画面の案内に従って詳細表示（transcript 表示）に切り替え、子の要求と役割を確かめる
- 画面だけで足りないときに限り、CLI の終了後、launcher が後片付けの前に待っている間に一時ディレクトリの transcript を読んで手で照合し、`発生の確認` を `transcript` にする。transcript は一時ディレクトリの外へ写さない。どちらでも確かめられなければ `未確認` とする

表示の証拠はこの手順では `operator`（観測者の手記）だけを使う。TTY 出力・hook を採らないので `runtime` の証拠は生じない（機械的な観測と称しない）。

CLI が終わると、launcher は使い捨て HOME の `.claude/projects` の絶対パスを 1 行だけ標準エラー出力に表示し、案内の文言なしに Enter を待つ。パスが 1 行表示されて止まったら、transcript を読む必要があればそのパスの下を読み、終えたら Enter を押す（Ctrl+C でもよい）。どちらでも一時ディレクトリ（`ccint-*`）は消える。このパスはローカルの記録にだけ使い、公開しない。

応答は「一回限りの許可」か「拒否」だけを選ぶ。「今後確認しない」・セッション全体の許可・permission mode の切り替えを選ばない。

## 観測の完了の判定

**観測の完了**（run の欄）は、次をすべて満たすときだけ `完了` とする。1 つでも欠ければ `欠測` とし、範囲と理由を書く。

- 条件 1: 観測開始と観測終了の時刻が、観測者の記入で両方ある
- 条件 2: run の欄の `画面の連続観測` が `はい` である
- 条件 2a: 要求の表のすべての行の `表示の証拠` が `operator` である（`unavailable` の行が 1 つでもあれば欠測）。表示の有無は画面の観測だけで決め、transcript は要求の発生と役割の確認（条件 3）にだけ使う
- 条件 3: 対象要求（作業ごとにこの手順に書く。例: `checkout` は controller の `cat`・子の `pwd`・Read）が実際に発生し、要求の表に行があり、各行の `発生の確認` が `画面` か `transcript` である
- 条件 4: 役割・要求 ID に `不明` が無く、`発生の確認` に `未確認` が無い
- 条件 5: 手順で採用した記録（この記録表）に取りこぼしが無い

`欠測` の run でも、既に見えた表示の行は消さず、確認済みの件数を参考値として残す。開始・終了の時刻だけ、または CLI の終了コード 0 だけを観測完了の証拠にしない。

**表示 0 件**は、観測の完了が `完了` で、表示 `あり` の行が 0 のときだけ記録する。

**原因分類の規則**（operator の証拠）:

- `empty_rm`: 表示が「変数を実行前に検査できない」旨の診断で、要求が削除（`rm`）のとき
- `shell_c_rm`・`shell_parse`: 表示がそれぞれの診断（`protocol.md` の定義）と分かるとき
- `other`: 対象外の原因が表示または条件から分かるとき（明示 `ask` の対照など）
- `unknown`: それ以外、または表示の理由が読み取れないとき。表示 1 件・原因 `unknown` のまま残す
- 表示が無い要求の原因は `other`（対象外で実行された）とする

**原因の確定**は要求ごとの原因分類で、観測の完了とは独立。**作業の完了**は run の欄の別の項目で、拒否で作業が終わらなくても、表示と応答を最後まで観測できた run は観測の欠測ではない。

#1327 の比較合格に要る「対象確認 0 件かつ全工程完了」と、この子の観測手順の合格を混同しない。原因不明・欠測を対象確認 0 件の合格へ変換しない。

## 後片付け

1. Enter で launcher を終える（Ctrl+C でもよい）。どちらでも launcher は一時ディレクトリ（`ccint-*`。HOME の認証の写しと transcript を含む）を消す。消せなければ警告を出す
2. run 専用の端末を閉じる
3. 一時ディレクトリの置き場所（`${TMPDIR:-/tmp}`）に `ccint-*` が残っていないことを確かめる。警告が出た・残骸が見つかったときは認証の写しが残っている可能性があるので、残骸を消してから次へ進む
4. 記録を redact して（「公開の範囲」を参照）公開用の記録を `records/` に置き、その後、親の main worktree で `uv run --no-project python .agents/scripts/agent_tmp.py rm <SESSION>` を実行してセッションを消す

## 公開の範囲

- 公開する記録には、run 内 ID、要求 ID（連番）、fingerprint、CLI の版・SHA-256、起動フラグ（sandbox 内のパスだけ）、表示の要旨、時刻（UTC）を書く
- 生ログ・runtime の ID・認証情報・ローカルの絶対パス・ユーザー名は書かない。観測中の手書きの記録表と `launch.json` は親の `tmp/agents/` のセッションに置き、公開用の記録に写すときに redact する
- 認証の写しは launcher の一時ディレクトリにだけ置き、終了時に消す
- transcript は launcher の一時ディレクトリの中でだけ読み、写さない。後片付けで認証の写しと一緒に消える

## 手集計の読み方

`records/summary.md` を参照。run ごとに「表示あり件数（うち許可・手動拒否・その他）」「原因 `unknown` の件数」「観測の完了／欠測」「作業の完了」を 1 行にまとめた表と、#1327 がこの表から何を読むか（対話の条件で、観測が完了した run の対象原因の表示件数と作業完了を数え、欠測・原因不明を合格に数えない）を書いてある。

`missing-check` は判定確認として別の節に置き、件数に入れない。

## 写しの出典と、別の版で測るとき

launcher が自前で持つ bwrap の束縛と `condition` のキーは、harness `78a055d4` の `_launch`・`run_trial` の `condition` を元にした写しである。harness は `--harness-dir` から実行時に読み込む（モジュールの先頭では import しない。harness の無い checkout でも `launch.py` の収集・型検査・テストが通るようにするため）。別の版の harness を `--harness-dir` に渡すときは、その版の `_launch` の束縛と `condition` のキーを launcher と比べ、違いがあれば launcher を直すか、違いを記録の条件の要約に書く。`harness_sha256` が変わったことだけで隔離が同じとはみなさない。

#1327 は、修正後の SHA（`--source-sha`）・それに対応する harness の版（`--harness-dir`）・腕（`--arm new`）を指定して、同じ launcher で測れる。使った組み合わせは、既存の条件項目（`arm`・`task`・`source_sha`・`fixture_sha256`）と、追加の項目 `harness_sha256`（`--harness-dir` から実際に使う `run_trial.py` と `allow_proxy.py` の生バイトの SHA-256 を、ファイル名をキーにした object）・`term`（sandbox に実際に渡す `TERM` の値）・`tty_size`（標準出力の TTY の開始時の行・桁数。読めなければ `null`）・`launcher_sha256`（`launch.py` 自体の生バイトの SHA-256）で fingerprint に入る。harness の版は prompt・fixture の準備と接続先の許可リストを決めるので、同じ条件の証拠に混ぜないために fingerprint に入れる（`protocol.md` の「skill/helper SHA」に当たる。起動フラグ・hook の項目ではない）。sandbox に入るホスト由来の表示条件（`TERM` と TTY の開始時の行・桁数）はすべて fingerprint に入れる。`launcher_sha256` は起動の束縛が違う run を区別できるように fingerprint に入れる。既存の `records/` の fingerprint は、`term`・`tty_size`・`launcher_sha256` を含まない版（`63fe575f` の `launch.py`）で算出したものである。

無人の run や別の条件の fingerprint の記録を流用しないこと。
