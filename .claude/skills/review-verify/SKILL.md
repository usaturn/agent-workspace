---
name: review-verify
description: レビューディレクトリ（親の `reviews/<owner>/<repo>/#<PR>-<ブランチ>/`。パス・PR 番号・PR の URL で指定）にある全レビュアーの候補（`findings/` の候補一覧、無ければ `<model>.md`）を、現在の HEAD のコミット済みの内容と隔離した worktree で確かめてまとめ、確認済みの一覧（`verified/<HEAD>.json`）を作るときに使う。review-fix-planning が計画の前に呼ぶほか、「レビュー結果が本当か確かめて」「指摘を再現して確認済みの一覧を作って」で使う。push 前の修正の確認（`mode: fix_check`）にも使う。採否は決めない
allowed-tools: Read, Grep, Glob, Bash(git *), Bash(gh *), Bash(mktemp *), Bash(rm *), Bash(test *), Bash(mv *), Bash(sha256sum *), Bash(uv run --no-project python *review_findings.py *), Bash(uv run *), Write(reviews/*/*/*/verified/**), Edit(reviews/*/*/*/verified/**), Write(reviews/*/verified/**), Edit(reviews/*/verified/**), Write(public/reviews/*/verified/**), Edit(public/reviews/*/verified/**), Write(//tmp/review-fix-planning.*/**), Edit(//tmp/review-fix-planning.*/**)
---

# レビュー候補の確認（review-verify）

レビューの 3 つの工程のうち、2 番目の「確かめてまとめる」を行う（Issue #547）。

| 工程 | 担当 | 出すもの |
| --- | --- | --- |
| 探す | pr-review（レビュアーごと） | レビューファイル `<model>.md` と候補一覧 `findings/<model>-<HEAD>.json` |
| **確かめてまとめる** | **review-verify（このスキル）** | **確認済みの一覧 `verified/<HEAD>.json` と要約** |
| 決めて直す | review-fix-planning | Spec、修正、判断の記録 |

目的は、1 回目のサイクルのうちに、指摘を再現で確かめ、同じ種類の別の入力と、条件を述べている文書まで確かめ切ることである。後のサイクルで同じ種類の不具合が見つかるのを防ぐ。

この文書では、レビュー修正ループの 1 回分を「サイクル」、レビューを行う 1 モデル分を「レビュアー」と書く。

## 入口

- 引数はレビューディレクトリのパス、PR 番号（`#<PR>`。親リポジトリの `origin` の PR）、PR の URL のどれか。[review-fix-planning](../../../.agents/skills/review-fix-planning/SKILL.md) の「Resolving the review directory」と同じ規則で、親の checkout から次で決める。

  ```bash
  TOPLEVEL="$(git rev-parse --show-toplevel)"
  TARGET_JSON=$(uv run --no-project python "$TOPLEVEL/.agents/scripts/review_target.py" review-dir "<引数>" --for-planning)
  ```

  - 番号・URL は、PR のリポジトリの `<親の main worktree>/reviews/<owner>/<repo>/` の直下で `#<PR>-` で始まるディレクトリだけを見る。別のリポジトリのディレクトリを横断しない。旧配置（`reviews/#<PR>-*`・`public/reviews/#<PR>-*`）は、明示したパスでだけ使う。
  - 終了コードが 0 以外なら、理由を報告して止まる。usaturn 以外のオーナーの PR（終了コード 10）は、保存済みレビューも読まずに「対象外」と報告して止まる。保存済みレビューが無い（8）、候補が複数（9。候補の完全パスを示してパス指定を求める）、パスから PR を決められない（11）、PR が無い・確認できない（3〜7）を区別して報告する。
  - JSON から `REVIEW_DIR`（`.review_dir`）、`PR_REPO`（`.repository`）、`PR_NUMBER`（`.number`）、`PR_URL`（`.url`）、Git 操作の対象 `TARGET_REPO_ROOT`（`.target_root`）を取り出す。`target_root` が `null`（親・登録済み submodule の checkout が無い usaturn のリポジトリ）なら、再現の節で一時 clone を作って `TARGET_REPO_ROOT` にする。ディレクトリ名からリポジトリを自分で推測しない。
- モードは 2 つ。
  - `cycle`（既定）: サイクルの確認。PR の現在の head をレビューした全レビュアーの候補を確かめる。review-fix-planning が計画の前に呼ぶ。単独でも使える。
  - `fix_check`: 修正の確認。review-fix-planning が修正をローカルで commit した後、push する前に、新しいコンテキストのサブエージェントとして呼ぶ。呼び出し側が、push 済みの PR head（`from`）、確かめるローカルの HEAD（`to`）、作業ディレクトリ、確かめる Fix の参照を渡す。`to` はその作業ディレクトリにだけあるので、作業ディレクトリを `TARGET_REPO_ROOT` にする。
- スキルの補助スクリプトは親の toplevel（`$TOPLEVEL`）から使い、`$TARGET_REPO_ROOT` からは使わない。

## 守ること

- **読み取り専用**。PR へのコメント、push、commit、判断の記録の投稿、レビューファイルと候補一覧の書き換えをしない。書くのは、レビューディレクトリの `verified/` の下と、自分の一時ディレクトリだけ。
- **重大度の再評価、採否（Fix・Skip など）、修正の設計を書かない。** それは review-fix-planning の役割である。推奨の修正が正しいかも判定しない（確かめた事実だけを書く）。
- 根拠は、確かめる HEAD のコミット済みの内容（`git show <HEAD>:<path>`）と、隔離した worktree での実行だけにする。**作業ツリーのファイルを根拠にしない。** 作業ツリーには誰かの未コミットの変更が残っていることがあり、「すでに直っている」という誤った判定を生む（実際に起きた）。
- コマンドの失敗、環境の不足、時間切れ、読めなかったコードは、**`not_reproduced` にしない。** `unverified` にし、足りない確認を `missing_checks` に書く。
- 指摘したレビュアーの数を、正しさや重大度の根拠にしない。
- 秘密の値（トークン、鍵、資格情報）を、一覧・要約・ログに書かない。
- 他の worktree やブランチの未コミットの変更を読みに行かない。

## 隔離した worktree での再現

挙動についての主張は、確かめる HEAD（`cycle` では PR の head、`fix_check` では `to`）の隔離した worktree で再現する。worktree のパスと HEAD は別の引数にする。

- `TARGET_REPO_ROOT` が `null` のときは、下の `REPRO_ROOT=...` の行の直後（`worktree add` の前）に一時 clone を作り、それを `TARGET_REPO_ROOT` にする（PR の head は `refs/pr-review/<PR>` に固定され、`origin/<baseRefName>` もある）。後片付けの `rm -rf` で一緒に消える。

  ```bash
  uv run --no-project python "$TOPLEVEL/.agents/scripts/review_target.py" clone --target "$TARGET_JSON" --dest "$REPRO_ROOT/repo"
  TARGET_REPO_ROOT="$REPRO_ROOT/repo"
  ```

```bash
REPRO_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/review-fix-planning.XXXXXX")"
WT="$REPRO_ROOT/worktree"
git -C "$TARGET_REPO_ROOT" worktree add --detach "$WT" "$VERIFY_HEAD"
test "$(git -C "$WT" rev-parse HEAD)" = "$(git -C "$TARGET_REPO_ROOT" rev-parse "$VERIFY_HEAD^{commit}")"
```

- SHA が一致しなければ止まり、その worktree を根拠に使わない。
- 作業領域の名前は、review-fix-planning と同じ `review-fix-planning.XXXXXX` にする。このスキルは review-fix-planning の検証の工程を引き継いだもので、CLAUDE.md の「コミットしないファイルの置き場所」と `.devcontainer/cleanup-workspace.bash` の片付けは、この名前の作業領域だけを対象にしている。
- 再現に使う一時ファイル（スクリプト、ログ、出力）はすべて `$REPRO_ROOT` の下に置く。`$WT` の中にファイルを作らない（`__pycache__` を作らないよう、Python は `-B` か `PYTHONDONTWRITEBYTECODE=1` で動かす）。`${TMPDIR:-/tmp}` の直下に固定名で作らない。
- 後片付けは、worktree を使う確認がすべて終わった時点で行う。書き出しまで待たない。

```bash
git -C "$TARGET_REPO_ROOT" worktree remove --force "$WT" && rm -rf -- "${REPRO_ROOT:?}"
```

- `worktree remove` が失敗したら、親ディレクトリを `rm -rf` しない（git の登録が消えたパスを指したまま残る）。止まって、`$WT` と `$REPRO_ROOT` の完全パスを報告し、`.devcontainer/cleanup-workspace.bash` に任せる。
- 一覧に書く再現の `place` には、どの HEAD の隔離 worktree で、何を置いたかを書く。一時ディレクトリのパスは書かない。

## 時間

開始時刻の固定、期限を延長しないこと、打ち切りの順序、委譲の条件は、pr-review の [時間予算と委譲規約](../../../.agents/skills/pr-review/references/time-budget.md) に従う。このスキルで決めるのは予算の値だけである。

| モード | 全体 | 確定・保存の予約枠 | 補助委譲 |
| --- | --- | --- | --- |
| `cycle` | 30 分 | 予約枠 5 分 | 読み取り専用の補助委譲を最大 1 件（例: 別の入力の実行を並行させる）。指摘の判定の根拠となる精読は委譲しない |
| `fix_check` | 15 分 | 予約枠 3 分 | 使わない。再委譲しない |

- `fix_check` では、文書の候補の判定も 15 分に含める。
- 時間切れで確かめられなかった候補は `unverified` にし、足りない確認を書く。期限を過ぎたら新しい確認を始めず、書き出しへ進む。
- 開始・終了の時刻と秒数を `timing` に、確かめるのにかかった秒数を `accuracy.verify_seconds` に書く。

## サイクルの確認（`mode: cycle`）

1. **集める**
   - `gh pr view "$PR_URL" --json headRefOid,baseRefName` で PR の現在の head を確かめ、`VERIFY_HEAD` にする。base は `git -C "$TARGET_REPO_ROOT" merge-base "origin/<baseRefName>" "$VERIFY_HEAD"`。
   - レビュアーはレビューディレクトリの直下の `<model>.md` だけで数える（`findings/` と `verified/` はレビュアーではない）。各レビューファイルの `## Review history` の最後の行の HEAD が `VERIFY_HEAD` と違うレビュアーは「古いレビュアー」として区別し（`inputs[].stale`）、その候補は確かめるが、見逃しの集計には入れない。
   - `findings/<model>-<VERIFY_HEAD 先頭 12 文字>.json` があれば、それを `uv run --no-project python "$TOPLEVEL/.agents/scripts/review_findings.py" validate <ファイル>` で検査し、`uv run --no-project python "$TOPLEVEL/.agents/scripts/review_findings.py" check-pair <model>.md <ファイル>` でレビューファイルと一致することを確かめてから読む（`input_kind: json`）。一致しなければ、その候補一覧は使わず、レビューファイルを読む。無いレビュアーは、`uv run --no-project python "$TOPLEVEL/.agents/scripts/review_findings.py" from-markdown <model>.md --review-file <model>.md --repo "$PR_REPO" --pr <PR> --model <モデル> --runtime <ランタイム>` で読み取る（`input_kind: markdown`。新しい項目は空なので、このスキルが補う）。`from-markdown` が読めなかった見出しや Summary の件数との食い違いを報告して止まったときは、そのレビューファイルの Markdown を直接読む: 指摘を 1 件ずつ拾い、読めなかった理由を `coverage` に書く。指摘を黙って落とさない。
   - レビュアーが Unverified candidates に挙げた候補も、確かめる対象に入れる。
2. **まとめる**
   - 守るべき性質と位置が同じ候補を 1 件にまとめる。元の指摘の参照（`<レビューファイル名から .md を除いたもの>#<ID>@<検出 HEAD>`。判断の記録と同じ書き方）をすべて `sources` に残し、元の重大度を `reported_severities` に残す。
   - レビュアーの数は根拠にしない。似ていても性質が違う候補はまとめない。
3. **確かめる**
   - 各候補を `VERIFY_HEAD` のコミット済みの内容で読み、挙動についての主張は隔離した worktree で再現する（上の節）。判定は `confirmed`（再現した。`reproduction` に、コマンド・場所・条件・結果。挙動についての主張は、挙動を実行した再現があるときだけ `confirmed` にする。コードや文書を読んだだけの確認は、文書・静的な主張にだけ使い、そのことを `place` に書く）、`not_reproduced`（再現しなかった・反証した。`basis` に根拠）、`unverified`（確認できていない。`missing_checks` に足りない確認）のどれかにする。
   - 「この指摘が誤りだとしたらどこか」を確かめる（既存のガード、テストによる固定、文書化された意図）。反証できたものは `not_reproduced`。
4. **別の入力を試す**
   - 確かめた性質ごとに、同じ性質に反しうる別の入力を挙げて実行する。レビュアーの `variants` に加えて、同じ文法の別の書き方、同じ状態の別の値、境界の値を自分で挙げる。報告された入力の形だけで性質を書かない（例: `Z` 付きの日時だけでなく、`+09:00` 付き・オフセット無し・小数秒付き）。
   - 入力ごとに `variants` へ、反する（`violates`）・反しない（`holds`）・未確認（`unchecked`）と、確かめた方法を書く。反する入力が見つかれば、指摘の範囲がその分広いことを `basis` に書く。
5. **条件を述べている箇所と照合する**
   - その性質や条件を述べている README・スキル（3 つのランタイムの SKILL.md）・`interfaces.rst`・ヘルプ・docstring を検索し（例: `git -C "$TARGET_REPO_ROOT" grep -n '<条件を表す語>' "$VERIFY_HEAD" -- README.md .agents .claude .devin tools`）、実装と一致するかを `statement_sites` に書く（`consistent`・`inconsistent`・`unchecked`）。実行した検索のコマンドを `basis` に書く。
   - 検索の語は、条件の文言だけにしない。その振る舞いに関わる状態・操作・コマンドの名前（例: 状態名、サブコマンド名、設定のキー）でも探す。同じ条件を別の言い回しで述べた文書は、文言では見つからない。
6. **未確認の範囲を閉じる**
   - レビュアーが判断しなかったもの（候補一覧の `coverage.declined`、レビューファイルの Review coverage の読めなかった範囲・未実施の検証、`Needs manual verification` の理由）は、このサイクルのうちに読むか確かめ、`coverage.closed` に書く。読めないものだけを、理由を付けて `coverage.remaining` に残す。次のサイクルに回さない。
7. **PR 起因を確かめる**
   - base と比べ、PR 起因（`introduced`・`surfaced`・`preexisting`・`unknown`）と根拠（原因の commit、base 側の状態。`git show <base>:<path>`、`git log -S`）を `pr_relation` に書く。「差分に悪い行がある」だけで判断しない。原因の commit が分かれば `cause_commit` に書く。
   - 判断の記録に前のサイクルがあれば、原因の commit が前のサイクルの `reviewed_head` の祖先かどうかで、その欠陥が存在していた最初のサイクルの HEAD（`first_present_head`）と、遅れた発見か（`late_detection`）を書く。決められなければ `unknown`。
   - 安全性の 3 項目（資格情報・秘密情報が想定していない相手へ渡る、意図した範囲の外を書き換える・削除する、権限の確認や書き込み前の検査を迂回できる）に当たると主張する指摘は、示された経路（入口・入力・環境と、渡る先・書き換える先、または迂回される検査）をコードを読むか実行して確かめ、`safety_path` に書く（安全性の経路）。重大度は再評価しない。
8. **書き出す**（下の「書き出すもの」）。`uv run --no-project python "$TOPLEVEL/.agents/scripts/review_findings.py" validate <一時ファイル>` に通ってから、置き換える。

## 修正の確認（`mode: fix_check`）

review-fix-planning が修正を実装し、関連テストを通し、ローカルで commit した後、push する前に行う。修正を書いたエージェントの思い込み（推奨の修正をそのまま採用した、指定の文言と一致したことを正しさの根拠にした）を持ち込まないため、新しいコンテキストの読み取り専用サブエージェントが行う。サブエージェントを起動・停止できないランタイムでは planner 自身が行い、そのことを `basis` と要約に書く。

- 確かめる対象は、push していないローカルの commit（`to`）のコミット済みの内容。作業ツリーは根拠にしない。

確認を始めたら、条件を述べている文書の候補を、道具で列挙してから照合する。

1. 条件を述べている文書の候補を列挙する。

   ```bash
   uv run --no-project python "$TOPLEVEL/.agents/scripts/review_findings.py" statement-candidates --root "$TARGET_REPO_ROOT" --from <from> --to <to> --output "<レビューディレクトリ>/verified/<to 先頭 12 文字>.statement-candidates.json"
   ```

   修正の差分の変更行と前後の行から、状態名・識別子・CLI オプションと、文書から消えた語を取り出し、`to` のコミット済みの README・SKILL.md・`*.rst` などを検索した結果である。ヒットが多すぎる語は `common_terms` に件数だけが入る。
2. 候補を 1 件ずつ、修正で変わった条件と照合して判定する。`consistent`（一致）・`inconsistent`（不一致）・`unrelated`（修正した条件と関係ない）・`unchecked`（時間切れなどで判定できない。`coverage.remaining` に残す）のどれかにする。同じ理由で判定できる候補はまとめてよいが、理由（`basis`）を書く。**ヒットしたのに判定しない候補を残さない。** 言い換えて書かれた記述（同じ状態や操作を、条件を付けずに述べているもの）は、語が一致した行を読んで判断する。
3. `inconsistent` の候補は、指摘（`findings[]`）の `statement_sites` に `inconsistent` で書く（同じ `path`）。
4. 判定を一覧の `statement_candidates`（`file` と `judgments`）に書く。`common_terms` の語は、修正した条件に関わるものだけ、自分で絞って検索する。
5. `validate` は、全候補が 1 回ずつ判定され、不一致の候補が指摘に載っていることを確かめる。通らなければ直す。

道具の候補は最低限のもので、検索の上限ではない。次の範囲のうち、条件を述べている箇所の照合では、候補に無い箇所も自分で探す。

- 範囲:
  - 修正の差分（`git -C "$TARGET_REPO_ROOT" diff <from>..<to>`）が、意図した性質を満たすか
  - 修正した性質についての同じ種類の別の入力（確認済みの一覧の `variants` と、新たに挙げたもの）で、修正が効くか
  - 修正が変えた条件を述べている箇所（README・3 つのランタイムの SKILL.md・`interfaces.rst`・ヘルプ）が、新しい条件と一致するか。修正の差分で文書の記述を書き換えたなら、`git -C "$TARGET_REPO_ROOT" diff <from>..<to> --` で書き換える前の記述の語を取り出し、その語でほかの文書を検索する（直し忘れた文書は古い記述のまま残っている）。あわせて、変えた振る舞いに関わる状態・操作・コマンドの名前でも検索する。修正が条件を狭めた（受け付ける・続ける・成功とする場合を減らした）ときは、その振る舞いを条件なしで述べている箇所（「〜後も対応する」「〜でも動く」「必ず〜する」など）を探す。狭めた条件がその箇所に書かれていなければ `inconsistent` にする
  - 修正で書き足した説明（docstring・コメント・README・スキルの文言）が主張していることが、事実か
- **PR 全体の再レビューはしない**（push 後の次のサイクルで行う）。
- 出力は `verified/<修正後 HEAD 先頭 12 文字>.fix-check.json` と `.fix-check.md`。試すたびに別のファイルになる。新しく見つけた問題は、サイクルの確認と同じ形で書く（判定と根拠。採否は書かない）。確認担当が見つけた問題の `sources` は空の配列にし、参照は `fix-check#V-<n>@<to 先頭 12 文字>` と書く。
- 呼び出し側（review-fix-planning）は、結果の問題を自分の決め方で判断する。このスキルは push を止める・進めるを決めない。

## 書き出すもの

形式は [review-findings](../../../.agents/review-findings.md) の 5 章に従う。

| ファイル | 内容 |
| --- | --- |
| `verified/<HEAD 先頭 12 文字>.json` | サイクルの確認の一覧（`kind: "verified"`、`mode: "cycle"`）。同じ HEAD でやり直したときは置き換える |
| `verified/<HEAD 先頭 12 文字>.md` | その要約 |
| `verified/<修正後 HEAD 先頭 12 文字>.fix-check.json`・`.fix-check.md` | 修正の確認 |
| `verified/<修正後 HEAD 先頭 12 文字>.statement-candidates.json` | 修正の確認の文書の候補（`statement-candidates` が書く） |

- 一覧は、まず同じディレクトリの一時ファイル（`.` で始まる名前）に書き、`validate` に通ってから `mv` で置き換える（途中の状態を残さない）。通らなければ置き換えず、問題を報告する。
- `inputs` には入力にしたレビュアーとファイル、`coverage` には閉じた未確認範囲と残った未確認範囲を書く。
- 精度の改善に使う記録（`accuracy`）:
  - レビュアーごとに、候補の数、再現した数、再現しなかった数、確認できなかった数、見逃し（同じ HEAD をレビューしたほかのレビュアーが見つけて `confirmed` になった指摘のうち、このレビュアーが見つけなかったものの数。古いレビュアーは数えない）、そのレビュアーだけが見つけた確認済みの指摘（`unique`）
  - 探すのにかかった秒数（候補一覧の `timing.seconds`。無ければ null）と、確かめるのにかかった秒数
  - 遅れた発見は、指摘ごとの `late_detection` に書く
- 要約の Markdown には、判定ごとの件数、`confirmed` の一覧（性質・位置・反した別の入力・不一致だった文書）、`unverified` と足りない確認、残った未確認範囲、所要時間を書く。採否は書かない。

## 報告

呼び出し側（review-fix-planning か利用者）に、書き出したファイルのパス、判定ごとの件数、残った未確認範囲、所要時間、後片付けの結果（残したパスがあればその完全パス）を返す。

## 合理化とその実態

| 合理化 | 実態 |
| --- | --- |
| 「3 人のレビュアーが同じことを言っているので確か」 | 票の数は根拠ではない。再現か、コードを読んだ根拠で判定する |
| 「テストが失敗したので再現しなかった」 | 失敗は `not_reproduced` ではない。`unverified` にして足りない確認を書く |
| 「報告された入力で再現したので十分」 | 同じ性質に反する別の入力を試さないと、部分的な修正が残る |
| 「実装は直っている。文書は別の問題」 | 条件を述べている文書が古いままだと、利用者は誤った手順を取る。`statement_sites` に書く |
| 「重大度を上げたほうが直してもらえる」 | 重大度の再評価と採否は review-fix-planning が決める。事実だけを書く |
| 「作業ツリーで確かめたほうが早い」 | 未コミットの変更で誤った判定になる。コミット済みの内容と隔離した worktree だけを使う |
