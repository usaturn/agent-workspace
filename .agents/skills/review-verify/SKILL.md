---
name: review-verify
description: >-
  レビューディレクトリ（親の `reviews/<owner>/<repo>/#<PR>-<ブランチ>/`。パス・PR 番号・PR の URL で指定）にある全レビュアーの候補（`findings/` の候補一覧、無ければ直下のレビューファイル `*.md`）を、現在の HEAD のコミット済みの内容と隔離した worktree で確かめてまとめ、確認済みの一覧（`verified/<HEAD>.json`）を作るときに使う。review-fix-planning が計画の前に呼ぶほか、「レビュー結果が本当か確かめて」「指摘を再現して確認済みの一覧を作って」で使う。push 前の修正の確認（`mode: fix_check`）にも使う。採否は決めない
allowed-tools: Read, Grep, Glob, Bash(git *), Bash(gh *), Bash(mktemp *), Bash(rm *), Bash(test *), Bash(mv *), Bash(sha256sum *), Bash(date *), Bash(tar *), Bash(uv run --no-project python *review_findings.py *), Bash(uv run *), Write(reviews/*/*/*/verified/**), Edit(reviews/*/*/*/verified/**), Write(reviews/*/verified/**), Edit(reviews/*/verified/**), Write(public/reviews/*/verified/**), Edit(public/reviews/*/verified/**), Write(//tmp/review-fix-planning.*/**), Edit(//tmp/review-fix-planning.*/**)
---

# レビュー候補の確認（review-verify）

レビューの 3 つの工程のうち、2 番目の「確かめてまとめる」を行う（Issue #547）。

| 工程 | 担当 | 出すもの |
| --- | --- | --- |
| 探す | pr-review（レビュアーごと） | レビューファイル `<stem>.md`（単独は `<model>.md`、runner 経由は `<model>--<agent_id>.md`）と候補一覧 `findings/<stem>-<HEAD>.json` |
| **確かめてまとめる** | **review-verify（このスキル）** | **確認済みの一覧 `verified/<HEAD>.json` と要約** |
| 決めて直す | review-fix-planning | Spec、修正、判断の記録 |

目的は、1 回目のサイクルのうちに、指摘を再現で確かめ、同じ種類の別の入力と、条件を述べている文書まで確かめ切ることである。後のサイクルで同じ種類の不具合が見つかるのを防ぐ。

この文書では、レビュー修正ループの 1 回分を「サイクル」、レビューを行う 1 モデル分を「レビュアー」と書く。

## 入口

- 引数はレビューディレクトリのパス、PR 番号（`#<PR>`。親リポジトリの `origin` の PR）、PR の URL のどれか。[review-fix-planning](../review-fix-planning/SKILL.md) の「Resolving the review directory」と同じ規則で、親の checkout から次で決める。

  ```bash
  TOPLEVEL="$(git rev-parse --show-toplevel)"
  TARGET_JSON=$(uv run --no-project python "$TOPLEVEL/.agents/scripts/review_target.py" review-dir "<引数>" --for-planning)
  ```

  - 番号・URL は、PR のリポジトリの `<親の main worktree>/reviews/<owner>/<repo>/` の直下で `#<PR>-` で始まるディレクトリだけを見る。別のリポジトリのディレクトリを横断しない。旧配置（`reviews/#<PR>-*`・`public/reviews/#<PR>-*`）は、明示したパスでだけ使う。
  - 終了コードが 0 以外なら、理由を報告して止まる。usaturn 以外のオーナーの PR（終了コード 10）は、保存済みレビューも読まずに「対象外」と報告して止まる。保存済みレビューが無い（8）、候補が複数（9。候補の完全パスを示してパス指定を求める）、パスから PR を決められない（11）、PR が無い・確認できない（3〜7）を区別して報告する。
  - JSON から `REVIEW_DIR`（`.review_dir`）、`PR_REPO`（`.repository`）、`PR_NUMBER`（`.number`）、`PR_URL`（`.url`）、Git 操作の対象 `TARGET_REPO_ROOT`（`.target_root`）を取り出す。`target_root` が `null`（親・登録済み submodule の checkout が無い usaturn のリポジトリ）なら、再現の節で一時 clone を作って `TARGET_REPO_ROOT` にする。ディレクトリ名からリポジトリを自分で推測しない。
- モードは 2 つ。
  - `cycle`（既定）: サイクルの確認。PR の現在の head をレビューした全レビュアーの候補を確かめる。review-fix-planning が計画の前に呼ぶ。単独でも使える。
  - `fix_check`: 修正をローカルで commit した後、push 前に行う。呼び出し側が `repository`（`to` を HEAD に持つ checkout、つまり修正を commit した worktree の絶対パス。from も読める同じ repository のもの。HEAD が `to` でなければ dispatch は起動の前に終了コード 2 で止まる。runner はこの checkout（対象）を保護する）、`from`/`to`（完全SHA）、`fix_ids`、`fix_sections`（SpecのFix節全文。採用する変更・検証を含む）、`verified_file`（確認済み一覧の絶対パス）、`review_dir`（保存先の絶対パス）をJSONで渡す。未コミットの内容や、この入力に無い計画を推測しない。`to` があるcheckoutを `TARGET_REPO_ROOT` にする。
- スキルの補助スクリプトは親の toplevel（`$TOPLEVEL`）から使い、`$TARGET_REPO_ROOT` からは使わない。

## 守ること

- **読み取り専用**。PR へのコメント、push、commit、判断の記録の投稿、レビューファイルと候補一覧の書き換えをしない。書くのは、レビューディレクトリの `verified/` の下と、自分の一時ディレクトリだけ。
- **重大度の再評価、採否（Fix・Skip など）、修正の設計を書かない。** それは review-fix-planning の役割である。推奨の修正が正しいかも判定しない（確かめた事実だけを書く）。
- コードの挙動の根拠は、確かめる HEAD のコミット済みの内容（`git show <HEAD>:<path>`）と、隔離した worktree での実行だけにする。例外として、下の「入力の観測」の手順だけは手元の実データの記録を根拠にする（応答の本文は保存しない）。**作業ツリーのファイルを根拠にしない。** 作業ツリーには誰かの未コミットの変更が残っていることがあり、「すでに直っている」という誤った判定を生む（実際に起きた）。
- 再現の確認で起きたコマンドの失敗、環境の不足、時間切れ、読めなかったコードは、**`not_reproduced` にしない。** `unverified` にし、足りない確認を `missing_checks` に書く。例外として、「入力の観測」の走査の失敗・環境の不足・時間切れでは `verdict` と `missing_checks` を変えず、`basis` に `入力の観測: 調べていない（<理由>）` と書く。
- 指摘したレビュアーの数を、正しさや重大度の根拠にしない。
- 秘密の値（トークン、鍵、資格情報）を、一覧・要約・ログに書かない。
- 他の worktree やブランチの未コミットの変更を読みに行かない。

## 隔離した worktree での再現

挙動についての主張は、確かめる HEAD（`cycle` では PR の head、`fix_check` では `to`）の隔離した worktree で再現する。worktree のパスと HEAD は別の引数にする。

- `TARGET_REPO_ROOT` が `null` のときは、下の `REPRO_ROOT=...` の行の直後（`worktree add` の前）に一時 clone を作り、それを `TARGET_REPO_ROOT` にする（PR の head は `refs/pr-review/<PR>` に固定され、`origin/<baseRefName>` もある）。後片付けの 3 の確認が通れば、`rm -rf` で一緒に消える。

  ```bash
  uv run --no-project python "$TOPLEVEL/.agents/scripts/review_target.py" clone --target "$TARGET_JSON" --dest "$REPRO_ROOT/repo"
  TARGET_REPO_ROOT="$REPRO_ROOT/repo"
  ```

```bash
REPRO_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/review-fix-planning.XXXXXX")"
WT="$REPRO_ROOT/worktree"
printf 'REPRO_ROOT=%s\nWT=%s\n' "$REPRO_ROOT" "$WT"
git -C "$TARGET_REPO_ROOT" worktree add --detach "$WT" "$VERIFY_HEAD"
test "$(git -C "$WT" rev-parse HEAD)" = "$(git -C "$TARGET_REPO_ROOT" rev-parse "$VERIFY_HEAD^{commit}")"
```

- SHA が一致しなければ止まり、その worktree を根拠に使わない。
- 作業領域の名前は、review-fix-planning と同じ `review-fix-planning.XXXXXX` にする。このスキルは review-fix-planning の検証の工程を引き継いだもので、AGENTS.md の「コミットしないファイルの置き場所」にも review-fix-planning の作業領域として載っている。`.devcontainer/cleanup-workspace.bash` の片付けは、作業領域をこの名前で見分けるので、別の名前にすると回収されない。
- 再現に使う一時ファイル（スクリプト、ログ、出力）はすべて `$REPRO_ROOT` の下に置く。`$WT` の中にファイルを作らない（`__pycache__` を作らないよう、Python は `-B` か `PYTHONDONTWRITEBYTECODE=1` で動かす）。`${TMPDIR:-/tmp}` の直下に固定名で作らない。
- gh・資格情報・環境変数の例を試す危険な最小再現は、[共有 fake preflight 手順](../../review-fake-preflight.md)に従い helper で kit を準備し、危険な子プロセスを起動する自分のプロセスで起動前確認してから実行する。不成立・未準備なら実行せず、同文書の「停止と未確認」に従って記録する（cycle は `unverified` + `missing_checks`、fix_check は `unchecked` + `coverage.remaining`）。実 CLI へ fallback しない。
- 後片付けは、worktree を使う確認がすべて終わった時点で行う。書き出しまで待たない。シェルの状態は呼び出しをまたいで残らないので、作成のときに表示した `REPRO_ROOT`・`WT` と、`TARGET_REPO_ROOT` の絶対パスを控え、以下のコマンドにはその絶対パスを単一引用符で囲んで書く（`<WT>`・`<REPRO_ROOT>`・`<TARGET_REPO_ROOT>`）。パスに単一引用符か改行が含まれるときは消さずに報告する。後片付けは次の順に、どれも単独のコマンドで行う。`&&` でつながない。`trap` や `sh -c` に入れない。

  1. **外す前の照合:** 次の 4 つを実行する。

     ```bash
     git -C '<TARGET_REPO_ROOT>' worktree list --porcelain
     git -C '<WT>' rev-parse --show-toplevel
     git -C '<WT>' rev-parse --path-format=absolute --absolute-git-dir
     git -C '<TARGET_REPO_ROOT>' rev-parse --path-format=absolute --git-common-dir
     ```

     1 つ目の出力に `worktree <WT>` の項目があり、その項目に `prunable` が無いこと。2 つ目が `<WT>` を返すこと。3 つ目（登録のディレクトリ）が、4 つ目の下の `worktrees` の直下にあること。続けて `test -w '<登録のディレクトリ>'` と `test -w '<4 つ目の出力>/worktrees'` がどちらも終了コード 0 を返すこと。
  2. **登録を外す:** 照合がすべて通ったときだけ、`--force` を付けずに外す。

     ```bash
     git -C '<TARGET_REPO_ROOT>' worktree remove '<WT>'
     ```

  3. **作業領域を消す:** 2 が終了コード 0 のときだけ消す。`TARGET_REPO_ROOT` が `null` で `$REPRO_ROOT/repo` に一時 clone を作った場合は、消す前に次を実行する。

     ```bash
     git -C '<TARGET_REPO_ROOT>' worktree list --porcelain
     ```

     出力のうち `worktree ` で始まる行（worktree の項目の見出し。`HEAD`・`branch`・`detached` などの行は数えない）がちょうど 1 行で、その行が `worktree <TARGET_REPO_ROOT>` と一致するときだけ消す。`worktree ` で始まる行が 2 行以上ある（`prunable` の項目を含む）、一時 clone 自身と一致しない、または確かめられない（コマンドの失敗・承認要求・拒否を含む）ときは消さない。親領域を消すと、残っている linked worktree の Git の管理情報も消えるためである。

     ```bash
     rm -rf -- '<REPRO_ROOT>'
     ```

- 1 のどれかに当たらない（実体が無い、移動した、`prunable`、管理領域に書けない、照合できない）とき、または 2 を Git が拒否したとき（未コミットの変更、lock、登録の食い違い）は、`--force` や `rm` に切り替えない。登録と `$REPRO_ROOT` を残し、`$WT` と `$REPRO_ROOT` の完全パスと理由を報告し、`.devcontainer/cleanup-workspace.bash` に任せる。存在しないパスへの `worktree remove` は `--force` が無くても登録を消し、管理領域が読み取り専用だと Git は本体を消した後に登録の解除で失敗して本体を戻せないので、1 を省かない。
- 3 が拒否された、承認を求められた、または 3 の一時 clone の確認が通らなかった（別の項目が残る、確かめられない）ときは、別の方法で消さず、`$REPRO_ROOT` の完全パスと理由を報告して残す。確認で見つかった登録と checkout は変えない。
- 上の 2 つのどちらで残した `$REPRO_ROOT` も、`$REPRO_ROOT/repo` の一時 clone を含めて、後で `.devcontainer/cleanup-workspace.bash` が調べる。片付けスクリプトは、最後の書き込みから 1 日以上たち、ローカルにしか無い commit・未コミットの変更・locked な worktree・`$REPRO_ROOT` の外に登録した worktree などが無いと確かめられたときだけ、ディレクトリごと消す。確かめられなければ理由をログに出して残す。利用者が停止・登録を確かめて個別に判断するのは、片付けスクリプトが理由を出して残したものだけである。ログの場所と理由の読み方は `.devcontainer/README.md` の「`/tmp` の残骸の定期の片付け（#1617）」に書いてある。
- 後片付けの保留・失敗は、確認の結果の根拠にしない。後片付けの非 0 を成功に変えない（`|| true` を付けない）。
- 一覧に書く再現の `place` には、どの HEAD の隔離 worktree で、何を置いたかを書く。一時ディレクトリのパスは書かない。

## 時間

開始時刻の固定、期限を延長しないこと、打ち切りの順序、委譲の条件は、pr-review の [時間予算と委譲規約](../pr-review/references/time-budget.md) に従う。このスキルで決めるのは予算の値だけである。

| モード | 全体 | 確定・保存の予約枠 | 補助委譲 |
| --- | --- | --- | --- |
| `cycle` | 30 分 | 予約枠 5 分 | 読み取り専用の補助委譲を最大 1 件（例: 別の入力の実行を並行させる）。指摘の判定の根拠となる精読は委譲しない |
| `fix_check` | 30 分 | 予約枠 5 分 | 使わない。再委譲しない |

- `fix_check` では、主張の列挙・生成物・全変更ファイルの検査・文書候補の判定をこの予算に含める。ランナーに設定された期限が短ければ、そちらを守る。
- `fix_check` では、dispatch が渡す `time_limits`（`started_at`・`stop_new_checks_at`・`deadline_at`）に従う。確認の区切りごとに `date -u` で時刻を確かめ、`stop_new_checks_at` を過ぎたら新しい確認を始めず、残りを `unchecked` と `coverage.remaining` にして書き出し、`deadline_at` より前に返す。
- `fix_check` の確認の順序は、一覧の固定（主張・変更ファイル・文書候補）→ 文書候補の判定 → 主張の確認 → 変更ファイルの検査。同じ段階の中では時間のかからない確認から行い、テストスイート全体のような長い実行は時間が残っているときに行う。
- 再現の確認で時間切れになり確かめられなかった候補は `unverified` にし、足りない確認を書く。例外として、「入力の観測」の走査が時間切れになったときは `verdict` と `missing_checks` を変えず、`basis` に `入力の観測: 調べていない（時間切れ）` と書く。期限を過ぎたら新しい確認を始めず、書き出しへ進む。
- 開始・終了の時刻と秒数を `timing` に、確かめるのにかかった秒数を `accuracy.verify_seconds` に書く。

## サイクルの確認（`mode: cycle`）

1. **集める**
   - `gh pr view "$PR_URL" --json headRefOid,baseRefName` で PR の現在の head を確かめ、`VERIFY_HEAD` にする。base は `git -C "$TARGET_REPO_ROOT" merge-base "origin/<baseRefName>" "$VERIFY_HEAD"`。
   - レビュアーはレビューディレクトリの直下のレビューファイル（`<stem>.md`。単独は `<model>.md`、runner 経由は `<model>--<agent_id>.md`）だけで数える（`findings/` と `verified/` はレビュアーではない）。各レビューファイルの `## Review history` の最後の行の HEAD から `inputs[].reviewed_head` を次のように求める。13 文字以上なら、値全体が `VERIFY_HEAD` の前置と一致することを確かめて先頭 12 文字にする。13 文字以上で一致しない値・`VERIFY_HEAD` より長い値・12 文字未満の値は `unknown` とし、観測値と理由を `coverage` と報告に残す。12 文字の 16 進の値は、`VERIFY_HEAD` の先頭 12 文字と違っても古い HEAD としてそのまま記録する。`inputs[].reviewed_head` が `VERIFY_HEAD` の先頭 12 文字と違うレビュアーは「古いレビュアー」として区別し（`inputs[].stale`）、観測値と理由を `coverage` と報告に残す。古いレビュアーの候補は確かめるが、見逃しの集計には入れない。
   - `findings/<stem>-<VERIFY_HEAD 先頭 12 文字>.json`（`<stem>` はレビューファイル名から `.md` を除いたもの）があれば、それを `uv run --no-project python "$TOPLEVEL/.agents/scripts/review_findings.py" validate <ファイル>` で検査し、`uv run --no-project python "$TOPLEVEL/.agents/scripts/review_findings.py" check-pair <stem>.md <ファイル>` でレビューファイルと一致することを確かめてから読む（`input_kind: json`）。一致しなければ、その候補一覧は使わず、レビューファイルを読む。無いレビュアーは、`uv run --no-project python "$TOPLEVEL/.agents/scripts/review_findings.py" from-markdown <stem>.md --review-file <stem>.md --repo "$PR_REPO" --pr <PR> --model <モデル> --runtime <ランタイム>` で読み取る（`input_kind: markdown`。新しい項目は空なので、このスキルが補う）。`from-markdown` が読めなかった見出しや Summary の件数との食い違いを報告して止まったときは、そのレビューファイルの Markdown を直接読む: 指摘を 1 件ずつ拾い、読めなかった理由を `coverage` に書く。指摘を黙って落とさない。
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
   - `confirmed` にした指摘については、下の「入力の観測」の節に従って入力が実際に来るかを調べ、`basis` に `入力の観測: ...` の 1 行を足す（`verdict` は変えない）。
5. **条件を述べている箇所と照合する**
   - その性質や条件を述べている README・スキル（.agents の本体と、まだ一本化していない版）・`interfaces.rst`・ヘルプ・docstring を検索し（例: `git -C "$TARGET_REPO_ROOT" grep -n '<条件を表す語>' "$VERIFY_HEAD" -- README.md .agents .claude .devin tools`）、実装と一致するかを `statement_sites` に書く（`consistent`・`inconsistent`・`unchecked`）。実行した検索のコマンドを `basis` に書く。
   - 検索の語は、条件の文言だけにしない。その振る舞いに関わる状態・操作・コマンドの名前（例: 状態名、サブコマンド名、設定のキー）でも探す。同じ条件を別の言い回しで述べた文書は、文言では見つからない。
6. **未確認の範囲を閉じる**
   - レビュアーが判断しなかったもの（候補一覧の `coverage.declined`、レビューファイルの Review coverage の読めなかった範囲・未実施の検証、`Needs manual verification` の理由）は、このサイクルのうちに読むか確かめ、`coverage.closed` に書く。読めないものだけを、理由を付けて `coverage.remaining` に残す。次のサイクルに回さない。
7. **PR 起因を確かめる**
   - base と比べ、PR 起因（`introduced`・`surfaced`・`preexisting`・`unknown`）と根拠（原因の commit、base 側の状態。`git show <base>:<path>`、`git log -S`）を `pr_relation` に書く。「差分に悪い行がある」だけで判断しない。原因の commit が分かれば `cause_commit` に書く。
   - 判断の記録に前のサイクルがあれば、原因の commit が前のサイクルの `reviewed_head` の祖先かどうかで、その欠陥が存在していた最初のサイクルの HEAD（`first_present_head`）と、遅れた発見か（`late_detection`）を書く。決められなければ `unknown`。
   - 安全性の 3 項目（資格情報・秘密情報が想定していない相手へ渡る、意図した範囲の外を書き換える・削除する、権限の確認や書き込み前の検査を迂回できる）に当たると主張する指摘は、示された経路（入口・入力・環境と、渡る先・書き換える先、または迂回される検査）をコードを読むか実行して確かめ、`safety_path` に書く（安全性の経路）。重大度は再評価しない。
8. **書き出す**（下の「書き出すもの」）。`uv run --no-project python "$TOPLEVEL/.agents/scripts/review_findings.py" validate <一時ファイル>` に通ってから、置き換える。

### 入力の観測

サイクルの確認の手順 4 で `confirmed` にした指摘について、その入力が実際の利用で来るかを調べる。採否は決めず、事実だけを書く。確認済みの一覧の形式（[review-findings](../../review-findings.md)）は変えない。

- **対象と結果の種類の決め方**: `confirmed` にした指摘のうち、結果の種類が機能停止（`stop`）か誤った結果（`wrong_result`）で、入力の形を仕様が決めないもの（担当や利用者の自由記述の応答・本文など）を対象にする。確認済みの一覧の `findings[]` には `result_kind` の欄が無いため、結果の種類は元の候補一覧の `result_kind`（無ければ `reproduction.result`・`failure_scenario` やレビューファイルの「結果の種類」の欄）で決める。入力の形を仕様（外部 CLI の出力形式、ファイル形式、設定の値、CLI の引数）が決めるものは走査せず、その仕様の場所（[review-records](../../review-records.md) の 5 章「文書化された入口」）を書くだけにする。対象外の `confirmed` の指摘にも、`入力の観測: 該当なし — <理由（結果の種類が…、または文書化された入口 — <仕様の場所>）>` を書き、planner がどの指摘を調べたかを一覧から分かるようにする。
- **書く場所と形**: 指摘の `basis` に次の 1 行を足す（`verdict` は変えない）。走査の失敗・環境の不足・陽性対照の失敗・時間切れなどで調べられなかったときは、`verdict` と `missing_checks` を変えず `入力の観測: 調べていない（<理由>）`（例: `調べていない（陽性対照が数えられない）`、`調べていない（時間切れ）`）と書く。

  ```text
  入力の観測: 観測した | 観測しなかった | 調べていない | 該当なし — <調べた記録の種類と件数、方法、陽性対照の結果、見つかった件数、または仕様の場所>
  ```

- **特徴の述語で観測を判定する**: 再現の条件のうち欠陥を起こす特徴を、確認担当が判定の述語（正規表現や小さな関数）にし、手元の実データの応答の本文にかけて、特徴を満たす本文の件数を数える。述語は確認担当が書くもので、PR のコードではない。特徴を満たす本文が 1 件以上なら `観測した` にする。出力の差の有無で観測を決めない（PR が呼び出し側を変えて既存の誤った結果を顕在化させた場合など、特徴が現れても関数単体の出力は変わらないことがある）。
- **PR の影響は別に数える**: PR が文章から値を取り出す・判定するコード（解析・抽出）を変えたときは、変更前（base）と変更後（`VERIFY_HEAD`）の該当する関数を `git show <rev>:<path>` から別々に読み込み、同じ本文にかけて、結果が違う本文の件数も数える。これは PR の影響の大きさの記録であり、観測の判定には使わない（特徴を満たす件数と結果が違う件数を別々に書く）。
- **調べる記録と collector の出どころ**: 各ランタイムのセッション記録（例: `~/.pi/agent/sessions`・`~/.codex/sessions`・`~/.claude/projects` の JSONL にある担当の応答）と、[agent-runner の最終応答の保存先](../../../tools/agent_runner/interfaces.rst)を調べる。
  - `uv run --no-project python "$TOPLEVEL/.agents/scripts/agent_tmp.py" root` の出力を親の main worktree とし、その下の `tmp/agents/agent-runner-responses/*/*.json` を読む。feature worktree から調べても `$TOPLEVEL` 配下ではなく、この親の保存先を読む。
  - 保存した JSON の `response` は結果の判定や JSON の抽出に使う前の最終応答の全文なので、そのまま特徴の述語に掛ける。runner が停止を確認した雛形の担当の記録だけを保存するため、`agent_id` と雛形を照合し直さない。実行中の試行の出力は数えない。この変更より前の試行は保存先に無く、復元しない。どの記録を、どの欄から取り出したかを書き、手元に無い記録は「無い」と書く。
  - 保存先の日付ディレクトリの名前が、今日（UTC）から 30 日より前なら、runner の片付けでまだ消えていなくても観測に数えない。期限切れで数えなかったファイルの件数は「飛ばした件数」とは別に書く。
- **陽性対照**: 同じスクリプトで、指摘の再現の入力（`variants` の `violates` の別の入力があればそれも）を各記録の形に入れたものが、本文の取り出しと特徴の述語の両方を通って数えられることを確かめる。数えられなければ走査か述語が壊れているので、`調べていない（陽性対照が数えられない）` にする。agent-runner の保存先の対照には、保存ファイルの形式で `response` の説明部分に再現の入力を入れた合成の記録を使う。`$REPRO_ROOT` の下に実際の保存先と同じディレクトリ構成の一時コーパスを作り、同じ読み取り関数と述語で数え、後片付けで消す。実際の保存先には対照を書かない。この陽性対照が通らない、または本文を 1 件も取り出せない記録の種類は「調べていない」に数える。出力の差も数えるときは、再現の入力で base と `VERIFY_HEAD` の結果が違うことも確かめる。
- **件数の書き方**: 記録の種類ごとに、読んだファイルの件数（または attempt の件数）、本文の件数、特徴を満たす本文の件数（と、数えたときは結果が違う本文の件数）を書く。本文が 0 件の記録の種類は、その種類を「調べていない」に数える。全体で本文が 0 件なら `調べていない` にする。
- **観測に数えないもの**: その PR のレビュー・修正のセッションの応答は、指摘・再現の入力を引用・議論したものであり、観測に数えない。セッションの記録（1 ファイル）の中に、その PR の番号を含む参照（`#<PR>`・PR の URL）、head branch 名、レビューディレクトリ名（`#<PR>-<branch>`）のどれかがあれば、その記録の本文を除く。runner の保存ファイルでは、この除外規則を `response`・`subject_references`・`prompt_references` のすべてに適用する。`subject_references` または `prompt_references` に `#<PR>`・`<owner>/<repo>#<PR>`・その PR の URL のいずれかがあれば、依頼の対象が同じ PR なので除く。構造で渡された `subject_references` は、依頼文に URL や番号が無い修正の依頼でも対象 PR を示す。除いた**後で**重複を除く（除く前に重複を除くと、除く記録の本文が他の記録の同じ本文を消してしまうため）。除いた記録の件数と、除いた中で特徴を満たした本文の件数を、観測の件数とは別に書く。`観測した` のときは、件数・記録の種類・時期を書き、本文そのものは書き写さない。
- **飛ばした件数**: 読めないファイル、JSON として読めない行、長すぎて比べなかった本文の件数を、記録の種類ごとに書く（黙って飛ばさない。PR #1108 の計測に使った旧 `scan_corpus.py` はこれらを黙って飛ばしていたので、そのまま使わない）。runner の記録で、JSON として読めない、`schema_version` が `1` でない、`response` が文字列でないファイルも数える。走査の上限で全文を比べられない本文は「長すぎて比べなかった本文」に数え、先頭の一部だけで判定しない。
- **解析・抽出でない変更**: 欠陥を起こす特徴を、PR が解決する Issue（受け入れ条件が「受け付けるべき実入力」として挙げた形）、Issue・PR・コメント（`gh search`・`gh api` で探す）、手元の実データで探す。手元の実データは、一致した行を出力する `rg` などで探さず、上と同じく件数・記録の種類・時期だけを出力するスクリプト（述語か `rg -c` のような件数だけの取得）で数え、再現の入力の陽性対照を通す。陽性対照が通ったときだけ、0 件を `観測しなかった` にする。実行した検索のコマンドと件数を書く。
- **秘密と私的な内容**: runner の保存記録は runner が知っている秘密だけを伏せたもので、私的な内容は残る。保存記録を含め、実データは手元でだけ読み、外部のサービスや別の担当に送らない。
  - 特徴の件数は、PR のコードを実行しないスクリプト（確認担当が書く述語と、結果の抽出の前の本文の取り出し）で数える。観測のスクリプトも、通信を遮断した環境（例: `unshare -rn` の中）で実行する。スクリプトの出力は件数・記録の種類・時期だけにし、本文をモデルの文脈（ツールの出力）や委譲先に渡さない。この走査は補助委譲に充てない。
  - PR のコード（変更前後の関数）を私的な本文にかける前後の比較は、通信を遮断した環境（例: `unshare -rn` の中）でだけ行う。用意できなければ前後の比較は行わず、`PR の影響: 調べていない（通信を遮断できない）` と書く。この場合も観測の判定（特徴の件数）はそのまま続ける。
  - 一覧・要約に本文・ローカルのパスを書かない（件数・種類・時期だけ）。スクリプトと出力は `$REPRO_ROOT` の下に置き、後片付けで消す（`$WT` の中には置かない）。
  - 例外として、Jev（TypeSafe System One）へは、`tools.review_triage.screening_send.send_case` の秘密検査を通った入力に限り送ってよい（親 #1454 の 2026-12-03 の利用者の決定）。この入口を通さずに送らない。別の担当に送らない・本文をモデルの文脈や委譲先に渡さない・一覧や要約に本文を書かない規則は、この例外でも変わらない。
- **時間**: サイクルの確認の予算（30 分）の中で行う。時間切れは `調べていない（時間切れ）` にする。
- **planner の扱い**: 観測を根拠にできる条件は [review-records](../../review-records.md) の 5 章（実データの走査・Issue・利用者の報告、および欠陥を起こす特徴を満たすこと）にあり、一覧の `入力の観測:` の行はその受け渡しの手段の 1 つである。一覧に無い指摘や `調べていない` の指摘を含む planner 側の扱いは、review-fix-planning の [decisions.md](../review-fix-planning/references/decisions.md)（「D1の4条件」・`Hold・Unverified・Resolved`）にある。

## 修正の確認（`mode: fix_check`）

関連テストを通しローカルで commit した修正を、実装時の思い込みではなく主張ごとの証拠で確かめる。確かめるのは `to` のコミット済み内容と隔離 worktree での実行だけ。

### 担当の割り当て

固定仕様は [agent_runner のインターフェース](../../../tools/agent_runner/interfaces.rst)。工程名 `fix_check` に対応する設定の役割名は **`fix-check`**。`workflows.fix.assignments.fix-check` の一次担当 1 件と明示 fallback を使う。他の役割を一緒に起動しない。

```bash
uv run --project "$TOPLEVEL/tools/devenv" python "$TOPLEVEL/tools/agent_runner/with_keys.py" -- \
  python "$SKILL_DIR/scripts/dispatch.py" \
  --request "$FIX_INPUT" --output-dir "$NEW_RUN_DIR"
```

`with_keys.py` は、ランチャー起動セッションでも runner に key を届ける wrapper である（`.devcontainer/README.md` の「API トークン」節）。

`SKILL_DIR` はこのスキル本体の絶対パス。request は入口の 7 項目を持つ JSON、NEW_RUN_DIR は既存でない一意の保存先（親 main root の agent_tmp.py で作ったセッション領域の子）。設定の優先順位は既存ランナーと同じく雛形 < `--assign` で、必要なら `--template`、担当だけ上書きする場合は `--assign <agent_id|self>`。書き込み役・複数一次担当・不完全入力は拒否する。runtime が `codex` の担当（一次担当・fallback）も、出力先を作る前に終了コード 2 で拒否する。codex は read-only の sandbox で起動し、uv と一時ディレクトリに書けず helper を起動できない（`scripts/dispatch.py` の `READ_ONLY_SANDBOX_RUNTIMES`、#731）。

dispatch の終了コードは次のとおり。起動結果の JSON 行は `state`・`artifact_dir`・`outside_changes`・`unprotected_changes`・`checkout_audit`・`review_changes`。`outside_changes` は識別した対象（request の `repository` の checkout）以外の監査できない登録。`unprotected_changes` は非 blocking な観測で、対象とそれ以外の checkout の内容の変化・回収（多くはほかのセッションの worktree）と、対象自身の監査の失敗を含み、終了コードにも受け取りにも影響しない（`tools/agent_runner/interfaces.rst`）。起動前に `review_dir` の全エントリの種類・権限・内容ハッシュを固定し、停止確認後に照合する。Gitignored・対象 repository 外の保存先も検査する。リンクはリンク先の文字列のハッシュだけを記録し、参照先は走査しない。保存入口の `review_dir` 本体・`verified` のリンクは起動前に拒否する。

- 0: `self` または `success` で、`outside_changes` と `review_changes` が空。
- 1: 失敗・停止未確認、または `outside_changes` / `review_changes` がある（`success` でも 1）。停止未確認では保存先を読み直さず `review_changes` は null、監査不能も無変更とはしない。起動前に checkout の監査が通らなかった場合は `artifact_dir` ではなく `state: "failed"`・`category: "environment"`・`checkout_audit` が返る。登録の所有者を確かめ、監査できる状態に戻してから起動する。
- 2: stderr の分類を読み、起動や予約の有無を確かめてから直す。司令塔が誤った設定・引数・request・出力先を渡したなら、元の指定どおりに直して再実行する。たとえば `repository` は `to` が HEAD の修正用 worktree を指し、保存入口はリンクでないことを確かめる。利用者が指定した担当が拒否された場合は、設定と対応状況を照合し、別の担当・モデルや `self` に読み替えない。対応する経路がなければ [復旧と停止の判定手順](../../recoverable-failures.md)に従う。再依頼の拒否は下の「原因を伝えた再依頼」を参照する。
  - `--request` が出力先と同じ親ディレクトリに記録済みの同じ依頼と重複して拒否された場合（`this request already has a dispatch in the output parent; use --retry-of`）は、新規 dispatch を起動し直さず、既存の記録を確認する。`accept.json` が再依頼を提示している場合だけ、[原因を伝えた再依頼](#原因を伝えた再依頼)の手順で `--retry-of` を使う。

`dispatch.json` には `batch`（runner の結果）・`request`（検証済みの入口）・`verified`（入力の確認済みの一覧）・`skill`（`path` と `sha256`）・`verifier`（`success` のときの実測値、ほかは null）・`time_limits`・`review_snapshot`（起動前の保存先の相対パスと観測値）・`review_changes`（変更パス、停止未確認なら null）が残る。`self` のときだけ、作業指示の `prompt` も残る。単独の dispatch では `launcher: "dispatch"`、`chain`（`origin`・`origin_id`・`retry_of`・`retry_number`・`reservation`）、`fix_check_assignment`（実効の担当・fallback・担当の定義・期限）、`request_sha256` で再依頼の照合ができる。

`fallback` があるときだけ事前検査 `payload_check` を使う。`verifier` を除き、`accept` と同じ補正・検査を行い、payload の問題で拒否すれば runner は割り当て内の次の担当へ進める。ローカルの Git などの問題は拒否せず `accept` に判断を任せる。`dispatch.json` の `payload_check` は有効かどうか、`payload_checks` は呼ばれた順の `accepted`・`deferred`・`problem_count`・`checks`（問題のあった検査名）だけを記録する。秘密を消す前の callback の値・補正・診断文は残さない。`invalid_result` の `rejected_attempts` は、停止と秘匿・帰属を確認できた記録から読み直した結果と診断、または `unavailable` を持つ。batch が失敗したとき、`accept` はその最後の記録から `payload_check` の問題を返す。読み直せなければ、件数・検査名などの集計と読み直せない理由を `payload_check` の問題 1 件にまとめる。

`self` は外部を起動せず、`accept` も使わない。司令塔が `dispatch.json` の入力と `prompt`（`self` のときだけ）に従って確認し、`review_findings.py validate` に通してから保存する。検査の問題は全件読み、下の補正対象だけなら下書きで直してよい（補正の記録は不要）。それ以外は判定を検査に合わせるのではなく、該当する確認をやり直して一覧を書き直す。未実施を合格とせず、実施した確認・やり直しは該当する `basis` と要約に書く。回数は [復旧と停止の規則の「上限」](../../recoverable-failures.md#上限)に従う。

### 外部の結果の受け取り

外部担当は呼び出し側の保存先に書かない。同期終了したら、dispatch が 1 でも `artifact_dir` が返っていれば、そこを `$RUN_DIR` として次の helper で診断する。runner の `success` は応答の回収成功であり、受け取り成功ではない。失敗を暗黙に `self` に置き換えない。

```bash
uv run --project "$TOPLEVEL/tools/devenv" python "$SKILL_DIR/scripts/dispatch.py" accept --run-dir "$RUN_DIR"
```

`accept` は記録 → 試行の停止 → 保存先の有無と `review_snapshot` の形式 → run の状態・監査・保存先の変化やリンク → 補正後の payload の順に検査する。各段階の問題をまとめて返し、前段が通らなければ後段へ進まない。停止未確認なら保存先を読み直さない。payload は入力の PR（入力の `pr` が object の場合）、Fix、`inventory` と道具の出力、両文書の形式、候補と判定の対応を照合する。`inventory` は道具の出力を消したり書き換えたりせず、担当が見つけた語・候補だけを後ろに足す。

receipt に `saved_result` があり batch が `success` でないときに限り、保存結果を payload として最終応答と同じ検査に通して受け取る。`saved_result` は呼び出し側（`run_roles.py`）が起動側で検査して `fix-check-receipt/dispatch.json` に記録したもので、単独の dispatch は記録しない。次をすべて満たすときだけ使う。満たさなければ従来の拒否に、保存結果を使えなかった理由を全件足す。

1. 結果がちょうど 1 件で、`saved_result.attempt` が指す保存した試行が停止確認済み・終了コード 0 で、`state` が `response_failed`・`invalid_result`・`missing_result` のいずれか。その結果の全試行（先行・fallback を含む）が停止確認済みで、`sensitive_paths` が無い。
2. 保存した試行の `request.json` が読め、binding（`run_id` = batch の `run_id`・`request_id`・`agent_id`・`role: fix-check`）と `work_dir` が記録と一致し、保存内容の `request_sha256` がその `request.json` の実ファイルの SHA-256 と一致する。
3. ファイルが `request.json` と同じディレクトリの `file_name` にあり、symlink でない通常ファイルで、1 MiB 以下、UTF-8 の JSON object で、`token` が `saved_result.token` と一致する。
4. `saved_result.unavailable` が `null` で、ファイルの今の内容の SHA-256 が `saved_result.sha256`（`run_roles.py` が起動側で読んだファイル全体の SHA-256。秘密の実値と gitleaks の検査は、同じ読み取りの内容から照合用メタデータを除いた本文に対して行う）と一致する。`accept` を実行する環境には元の秘密の値が無いので、検査は起動側で行い、ハッシュで結び付ける。
5. `token`・`request_sha256` を除いた object を、`saved_result.verifier` を実測の verifier として適用した publish と同じ `inspect_payload`（依頼の `fix_ids`・`from`/`to` の inventory の再生成・PR・形式・判定・`skill` と `verifier.provenance.skills` の照合）に通す。

候補ごとの条件（1 の保存した試行の停止・終了コード・state、2 の binding・`work_dir`・`request_sha256`、3 のファイル・`token`、5 の本文の `inspect_payload`）は `evaluate_saved_candidate` に 1 か所で定義し、呼び出し側（`run_roles.py`）の候補選びとこの `accept` が同じ評価を使う。本文の検査はどちらでも実測の verifier を適用した publish と同じ検査で、呼び出し側は試行の実測 identity から作ったものを、`accept` は `saved_result.verifier` を使う。呼び出し側は試行ごとに先に実測の verifier を作り、作れない試行は候補から落とす。`accept` は receipt の候補をこの同じ関数で評価し直してから公開する。本文は照合用メタデータを除いて `json.dumps(..., ensure_ascii=False)` で UTF-8 にし直せることも求め、できない本文は候補として受け付けない。batch 全体の条件（1 の結果がちょうど 1 件・全試行の停止確認・`sensitive_paths` の不在）と record との照合（`attempt`・`path`・`sha256`・`unavailable`・`verifier`）は従来どおり。

使う場合、`batch.state` の拒否と `recorded_payload_issues` は行わない（停止・監査・`outside_changes`・保存先の変化の検査は従来どおり）。publish は保存結果と `saved_result.verifier` を使う。`accept` の再実行（予定の照合）も同じ選び方で同じ payload を作る。完了を名乗る定型文だけでファイルが無い場合、別の依頼（token・場所・binding が違う）・別の HEAD（inventory の `from`/`to` が違う）の結果は受け付けない。

- 0: 受け取った。標準出力の JSON 1 行に `status: "accepted"`、保存した `statement_candidates` と `fix_check` のパス、`corrections`、`record`、`source`（`final_response` または `saved_result`。保存結果を使ったときは `saved_result` にファイルのパス・SHA-256）がある。
- 1: 受け取らない。2: `dispatch.json` が読めないか内容が不正、または `review_dir` が無いか `review_snapshot` の形式が不正。どちらも標準出力の JSON 1 行に `status: "rejected"`、最初の問題の `reason`、`signature`、`rejection`、`corrections`、`record` がある。stderr は問題ごとに `fix-check accept: not accepted: <message>` を 1 行出す。改行を含む診断は `rejection.errors` で読む。

`rejection` は `scope`（その操作の拒否 `operation`／復旧が要る `recovery_required`）、`target`（`kind: "fix_check_result"`、`dispatch.json` の `path`、`revision`、分かれば `run_id`・`request_id`・`agent_id`）、`errors`（`check`・`location`・`message`、比較値がある場合は `expected`・`actual`）、`preserved`（読み取れた `dispatch.json` と `sha256`、試行の記録・変化したパス・予約など）、`next_operations`（`operation`・`when`・`effect`）、`history`（起点からの `signature`・`means`・`result`・`at`）を持つ。`signature` は `<分類>:fix-check:<要点>` で、同じ失敗かどうかの判断に使う。

`record` は `dispatch.json` の隣の `accept.json` を指す。どの状態の記録にも、読み取った `dispatch.json` のバイト列の SHA-256 を `dispatch_sha256` に入れる。拒否時は出力に `at` と `dispatch_sha256` を足して記録する。`dispatch.json` を読めないか、新しい記録を書けなければ `record` は null になるので、標準出力の JSON を記録として残す。

`accept.json` がシンボリックリンクではない通常ファイルで、JSON object として読め、`dispatch_sha256` が一致するときだけ、再開・再依頼・履歴に使う。結び付かない記録を見つけた場合は、参照先をたどらず `accept.unbound-<uuid>.json` に改名して保全する。保存先の変化も含め、通常の順に検査して拒否し、`rejection.errors` に `accept_record` の問題、`rejection.preserved` に保全したパスを載せる。改名できない場合は元の記録を上書きしない。次の操作に進む前に出所を確かめ、担当が作業範囲を越えて書いた場合はその違反として扱う。

保存前には `status: "publishing"`、`at`、`corrections` と、予定の 2 ファイルのパス・`sha256`（`files`）を記録し、両ファイルが予定と一致してから `accepted` に確定する。`publishing`・`accepted` の記録には `source`（`final_response` または `saved_result`）を残し、保存結果を使ったときはそのファイルのパス・SHA-256（`saved_result`）も残す。拒否で、同じ `dispatch.json` に結び付いた `publishing`・`accepted` は上書きしない。`publishing` のままなら、ファイルがあっても受け取り済みとしない。同じ `accept` の再実行で照合し、予定外の変化がなく、予定のハッシュを再現できる場合だけ残りを保存して確定する。予定と実ファイルが合わない場合は保全し、下の判定手順に戻る。

**補正する範囲。** runner が秘密を消した payload の写しだけを補正する。`verified`・`inventory` がともに object なら、payload と両文書の最上位の余分なキーを除く。`verified.kind`・`mode` の大小文字や区切りだけの違いと欠けた `schema`、対象版から決まる既存の候補ファイル名、実測 `verifier` を直す。`verified` の対象版の欄は、7 文字以上の短い SHA が Git で依頼の commit に一意に解決するか、欠けた欄に対して補正前の別の欄が依頼の完全 SHA と一致するときだけ直す。`fix_ids` の欠けは、もう一方の補正前の欄が依頼と同じ集合のときだけ補う。指摘では任意の `safety_path`・`cause_commit`・`first_present_head`・`late_detection` の `null`、`unverified` 以外の `missing_checks` の `null`・空白だけの文字列、`confirmed` 以外の `reproduction` の `null` を除く。

**補正しない範囲。** `verdict`（表記の揺れも含む）、判定・検証結果とその根拠、中身のある `missing_checks`・`reproduction`、判定に必須の欄、指摘など文書内の未知のキー、`pr`・`base`、道具が作る `inventory` の値は書き換えない。別の対象・版を指す値や、依頼の値しか根拠がない版の欠けも直さない。`corrections` の各要素に `document`・`location`・`rule`・`original`・`corrected`（値と有無）・`basis` が残る。拒否時の補正は、補正済みの成果が保存されたことを意味しない。

環境変数 `JEV_SCREENING_SHADOW_DEFINITION` に候補定義の絶対パスを設定すると、`accept` が結果を初めて受け取ったときだけ、同じ候補を Jev に聞いて[比較記録](../../../tools/review_triage/screening-shadow.rst)に残す。未設定、または前後の空白を除いて空なら無効。Jev の結果や失敗は `accept` の標準出力・終了コード・保存物に影響せず、同じ run を受け取り直しても聞き直さない。

### 拒否の後の判断

非 0 や `rejected` だけで作業を終えず、[復旧と停止の判定手順](../../recoverable-failures.md)に従う。`errors` の全件で原因を確認し、`preserved` と実体を照合する。`next_operations` が操作を提示しても、該当する `when` とほかの問題の条件をすべて満たしてから実行する。

- **停止・記録:** 停止未確認なら、停止を確かめられるまで受け取り・再依頼・後片付けをしない。`dispatch.json` が欠けたら、同じ親ディレクトリにある起点の予約を確認する。予約にある回は `liveness.check_stopped` で停止を確認した後、その予約の親の `accept.json` が再依頼を提示していれば親から続ける。予約が無い場合は、停止を確かめ、同じ依頼の起点が無いことを確認できたときだけ、元の request で新規 dispatch に戻る。
- **保存先・監査:** 保存先の欠けは同じパスに用意し直す。変化したパスは保全して出所を確かめ、この run の成果にしない。保存入口がリンクなら、出所と置き換える権限を確認してから同じパスに実ディレクトリを戻す。監査や `outside_changes` の問題は、登録と所有者を確かめ、所有者が監査できる状態に戻してから再依頼を検討する。helper は他者の変更を削除・復元しない。
- **保存の中断・ローカル検査の失敗:** `publishing` の予定と実ファイルを保全して出所を調べ、戻してよい変化だけを戻したら同じ `accept` へ戻る。`e:fix-check:payload_environment` も、ローカルの検査環境を復旧して同じ `accept` へ戻る。担当を起動し直さない。既に `accepted` の記録と実ファイルが合わず拒否されたら、成功とせず照合する。
- **担当・payload:** 停止確認済みの担当の失敗や、補正しきれない payload は、原因を確かめて再依頼を検討する。認証・承認が実際に必要なら迂回しない。`unsupported` は割り当て内の対応済み経路があるかを確かめる。`interrupted` は中断した主体を確かめ、利用者が中止した作業は再開しない。
- **ループ・旧記録:** ループの `fix-check-receipt` には `--retry-of` を使わず、[review-fix-planning の回数と受け取り](../review-fix-planning/references/execution.md#回数と受け取り)に戻る。同じ枠を再起動しない。再依頼に必要な起点の情報がない旧記録も `--retry-of` の対象外。

再依頼が提示されないときも、記録を書き換えたり上限を越えたりせず、正規の手段がほかに残るかを判定する。人の操作が実際に要る、停止・所有・監査を確保できない、漏えいの疑いが残る、利用者の中止・禁止、無進捗で手段が尽きた、実際に予算を超えたなど、最終停止の条件に当たるときは根拠を残して終える。

### 原因を伝えた再依頼

単独の外部 run で、同じ run の `dispatch.json` に結び付いた `accept.json` が `rejected` で、`next_operations` に `--retry-of` があるときだけ、提示された前の `RUN_DIR` から続ける。起点の起動例と同じ wrapper を使い、`--request "$FIX_INPUT" --output-dir "$NEW_RUN_DIR"` を `--retry-of "$RUN_DIR" --output-dir "$NEW_RUN_DIR"` に替える。`$RUN_DIR` は提示された再依頼元を指す。`--request` は併用しない。**起点と同じ `--template`・`--assign` を付ける**（起点で省略したものは省略する）。割り当て・担当の定義・実効の期限・入力の確認済み一覧は変えない。

新しい出力先は、起点の `RUN_DIR` と同じ親ディレクトリの直下にある未使用のパスにする。同じ依頼を `--request` で新たに始めて回数をリセットしない。helper が検出するのは同じ親に完成した `dispatch.json` がある場合だけで、実行中の起点や別の親の記録は検出しない。司令塔が同じ依頼の起動を管理する。再依頼は起点ごとに 2 回までで、予約した回は起動に失敗して記録が残らなくても数える。2 回目は、最初の再依頼で問題が減ったか原因が変わったと `history` と `errors` で確認できたときだけ使う。

再依頼の依頼文には、前の帰属情報・`reason`・`accept.json` の `rejection.errors` の全件、求める形式、秘密を消した前の成果（添えられないときは記録の場所と理由）が入る。読み直せない場合の診断にある `payload_checks` の件数と検査名は、その `rejection.errors` 経由で入る。callback が受け取った秘密を消す前の値は入らない。戻った結果は新しい `RUN_DIR` に対する `accept` に戻す。

再依頼が終了コード 2 なら、割り当ての照合エラーは起点と同じ `--template`・`--assign` とその設定内容を確認し、出力先のエラーは起点と同じ親の未使用のパスを指定する。確認済み一覧が違うなら、同じ入力で続けられるかを照合し、別の一覧を渡さない。元の記録や提示が無ければ拒否の診断へ戻る。最新でない場合は連鎖の最新の記録を読み、実行中なら待つ。予約が既にある、読めない、書きかけ、上限に達した、または停止を確認できない場合は、予約を消したり別の起点を作ったりして起動を重ねない。

### 担当の実測情報

外部の `verifier` は `dispatch.json` の同名フィールド（実担当の model/runtime/provenance）で全体を置き換える。helper が runner の identity の null を unknown、skill_versions を skills(path/sha256)へ変換し、run_id/request_id/actual_agent は BatchResult/Result から、runtime は actual_agent の設定から得る。requested model/provider/effort を actual にコピーしない。実測 skill_versions の `sha256:` 接頭辞は除去し、skill 名だけのキーからパスを推測せず unknown にする。不明パスに異なる hash が複数ある場合は 1 つを選ばず、v2 の unknown 行にまとめる。元の名前と値は BatchResult に全件保持する。inline で渡したこのスキルの内容は input の skill(path/sha256)で特定し、ネイティブの discovery を観測したとは書かない。self は司令塔の実観測値を使い、未観測は unknown。timing には開始/終了/秒数と waiting_seconds（未計測は null）、accuracy.verify_seconds には実測値を記録する。入力レビュアーの provenance は inputs と accuracy で同じ観測値を使う。

### 読み取り専用の対象

`writes=false` は呼び出し側 checkout と提供 worktree の変更を禁止する。**担当が作る一意の一時ディレクトリでの生成物・検査用ファイル・候補 JSON・validate ログの作成は禁止しない。** from/to のコミット済み内容をそこへ展開し、そこでビルド・lint・テストを実行する。生成物を要することを未実施の理由にしない。資格情報や環境変数の例は、[共有 fake preflight 手順](../../review-fake-preflight.md)に従い helper で準備・起動前確認してから実行する（ワンショットの一時 HOME は同手順の一部）。不成立・未準備なら実行せず、対象の claim・file を `unchecked` として `coverage.remaining` に残す（cycle の候補は `unverified` + `missing_checks`）。実 CLI へ fallback しない。実環境の資格情報や実サービスを使わない。uv は Python 3.14 以上で実行する。元 checkout の修正・commit・push や他者の作業領域への書き込みはしない。外部の担当には、dispatch（と review-fix-planning の `run_roles.py`）が、これらの書き込み（一意の一時ディレクトリ、再現用 worktree の登録、`tool_root` の helper の実行、uv の環境）を runner の作業範囲の指示の例外（`dispatch.py` の `fix_check_write_exceptions`）として渡す。例外の見出しは「only these」なので、許可は依頼の本文ではなくこの一覧に並べる。

### 主張と変更ファイルの一覧

**判定より先に一覧を固定する。** Spec の Fix 節の採用変更・検証、from..to の commit message、書き足した説明を読み、独立した主張を 1 件ずつ列挙する。1 つの説明が複数の性質を主張するなら分ける。`claims.json` は `{"fix_ids": [...], "claims": [{"id": "C-1", "fix_id", "claim", "source", "kind": "artifact"|"behavior"|"static"}]}`。各 Fix に 1 件以上。出典を記録し、確認しづらい主張を一覧から消さない。

- artifact: 生成して、その主張が現れる全データ/ノード/出力と意味を検査する。ビルド成功や構造の一部分だけで、他の属性・関連・名前まで満たすと判断しない。検査述語と観測値を artifact 欄に残す。
- behavior: 別の入力・境界・失敗状態も実行する。
- static: コミット済みの記述を読む。実行が必要な主張を static へ読み替えない。

変更ファイルは道具が全パスを列挙する。各ファイルに適用する lint・型検査・ビルドの規則を定義元から読む。たとえば RST は [rst-core-style-guide](../rst-writer/references/rst-core-style-guide.md) と対象プロフィール、リポジトリの検証は AGENTS.md。規則をここに写さない。削除/rename/テストも検査欄から落とさない。コマンドを `to` の隔離 worktree で実行し、規則の定義元、コマンド、HEAD、終了コード、結果を `fix_evidence.files` に残す。削除や適用する検査が無い場合だけ理由付き not_applicable。環境不足・時間切れは unchecked と coverage.remaining。lint 規則が `--fix` を使う場合は隔離コピーでだけ実行し、実行前後の hash/diff も保存する。終了 0 でも修正が発生したらコミット済みの原文は規則違反なので failed の指摘にする。自動修正後のコピーを元のコミットの合格証拠にしない。

確認を始めたら、文書候補と主張と変更ファイルを道具で列挙してから照合する。

1. 条件を述べている文書の候補を列挙する。

   ```bash
   uv run --no-project python "$TOPLEVEL/.agents/scripts/review_findings.py" statement-candidates --root "$TARGET_REPO_ROOT" --from <from> --to <to> --claims "$CLAIMS_JSON" --output "<自分の一意の一時ディレクトリ>/<to 先頭 12 文字>.statement-candidates.json"
   ```

   外部担当は、この一時出力の内容を `inventory` として返す。呼び出し側の保存先へは書かず、保存は `accept` が行う。self では司令塔が validate して保存する。
   修正の差分から、コードの変更行と前後の行の状態名・識別子・CLI オプションと、文書の変更行（追加・削除）の識別子らしい語・コードスパン・RST の directive 名と role 名を取り出し、`to` のコミット済みの README・SKILL.md・`*.rst` などを検索した結果である。ヒットが多すぎる語は `common_terms` に件数だけが入る。文書の小文字だけの語（`body`・`deprecated` など）とコードスパンでない `.` を含む名前は取らないので、文書・テンプレートの修正では、変更行の主題の語を自分で足して検索する（`inventory` の後ろに足す）。
2. 候補を判定する。
   - 判定の単位: `consistent`・`inconsistent` は候補ごとの判定行（`ids` が 1 件）にする。`unrelated`・`unchecked` は、理由が同じ候補を語ごとにまとめてよい。
   - 読む範囲: 名前を含む前後の段落も読み、全 Fix のどの主張/変化に関係するかを確認する。同名の 1 条件だけを見て、他の Fix や別の属性・値・場所・経路の変化を見落とさない。
   - `basis`: basis には比較した具体的な変更前→変更後の値と、文書の記述を書く。`unrelated`・`unchecked` をまとめた行の `basis` には、その語がそこで何を指すか（`unchecked` なら足りない確認）を書く。
   - 候補の `text`: 長い行では一致した語の前後の抜粋なので、`consistent`・`inconsistent` にする前に `git show <to>:<path>` でその行と前後の段落を読む。
   - 関係の判断:
     - 「禁止を明記していない」「同じ工程の説明」は consistent の証拠ではない。関係がある候補は実装/実行の具体的な値と文書の値が合うか確かめる。
     - `unrelated` は同名の別物など事実として関係が無い場合だけ。「通常の利用ではない」「利用者はそう使わない」は採否なので、この値の根拠にしない。
   - 条件を狭めた修正:
     - **from では満たせて to では外れる場面**を先に列挙し、そこで文書の手順を実行して両者を比較する。
     - 境界を越える値・設定の継承や伝播を変えたなら、直接の入口だけでなく、その後段で同じ文書手順を実行する組み合わせも試す。
     - **from/to で同じ入力と前処理を保つ。** 値は入口の前で 1 回だけ用意し、その値を使う後段の手順を実行する。境界通過後に不足した値を再設定してからの成功は、失われた伝播を確かめた証拠にならない。
     - from 成功→to 失敗の事実を回避策や追加条件で消さない。文書に範囲の限定が無いのに特定の境界だけ無関係と推測しない。
     - fake の値/コマンドで確かめ、通常の利用と認めるかは判定しない。実行できなければ unchecked で残す。
   - 判定の種類: `consistent`（一致）・`inconsistent`（不一致）・`unrelated`（修正した条件と関係ない）・`unchecked`（時間切れなどで判定できない。`coverage.remaining` に残す）のどれかにする。
   - **ヒットしたのに判定しない候補を残さない。** 言い換えて書かれた記述（同じ状態や操作を、条件を付けずに述べているもの）は、語が一致した行を読んで判断する。
3. `inconsistent` の候補は、指摘（`findings[]`）の `statement_sites` に `inconsistent` で書く（同じ `path`）。
4. 判定を一覧の `statement_candidates`（`file` と `judgments`）に書く。`common_terms` の語は、修正した条件に関わるものだけ、自分で絞って検索する。
5. 列挙した主張を `fix_evidence.claims` に、各変更ファイルを `fix_evidence.files` に全件判定する。形は [review-findings の 5 章](../../review-findings.md#修正の主張と変更ファイルの検査fix_evidence)。主張は holds/violates/unchecked、ファイルは passed/failed/not_applicable/unchecked。checks に command/head/mode/exit_code/result/artifact、問題は confirmed の findings 参照を残す。unchecked は coverage.remaining の claim:C-ID/file:PATH にも残す。判定後に都合よく一覧を減らさない。
6. `validate` は文書候補・主張・変更ファイルの全件判定、出典 HEAD、実行証拠と問題の指摘参照を突き合わせる。候補の sidecar も同じディレクトリに置く。通らなければ保存せず、原因を調べて直す。自然言語の主張の完全な抽出や証拠の意味まで道具が証明するわけではない。

道具の候補は最低限のもので、検索の上限ではない。次の範囲のうち、条件を述べている箇所の照合では、候補に無い箇所も自分で探す。

- 範囲:
  - 修正の差分（`git -C "$TARGET_REPO_ROOT" diff <from>..<to>`）が、意図した性質を満たすか
  - 修正した性質についての同じ種類の別の入力（確認済みの一覧の `variants` と、新たに挙げたもの）で、修正が効くか
  - 修正が変えた条件を述べている箇所（README・スキルの本体・`interfaces.rst`・ヘルプ）が、新しい条件と一致するか。修正の差分で文書の記述を書き換えたなら、`git -C "$TARGET_REPO_ROOT" diff <from>..<to> --` で書き換える前の記述の語を取り出し、その語でほかの文書を検索する（直し忘れた文書は古い記述のまま残っている）。あわせて、変えた振る舞いに関わる状態・操作・コマンドの名前でも検索する。修正が条件を狭めた（受け付ける・続ける・成功とする場合を減らした）ときは、その振る舞いを条件なしで述べている箇所（「〜後も対応する」「〜でも動く」「必ず〜する」など）を探す。狭めた条件がその箇所に書かれていなければ `inconsistent` にする
  - 修正で書き足した説明（docstring・コメント・README・スキルの文言）が主張していることが、事実か
- **PR 全体の再レビューはしない**（push 後の次のサイクルで行う）。
- 出力は `verified/<修正後 HEAD 先頭 12 文字>.fix-check.json` と `.fix-check.md`。試すたびに別のファイルになる。新しく見つけた問題は、サイクルの確認と同じ形で書く（判定と根拠。採否は書かない）。確認担当が見つけた問題の `sources` は空の配列にし、参照は `fix-check#V-<n>@<to 先頭 12 文字>` と書く。
- 呼び出し側（review-fix-planning）は、結果の問題を自分の決め方で判断する。このスキルは push を止める・進めるを決めない。

## 書き出すもの

形式は [review-findings](../../review-findings.md) の5章に従う。新規結果は `review-findings/v2`、fix_checkは主張・変更ファイルを含む候補sidecarとfix_evidenceを必須にする。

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
- 要約の Markdown には、判定ごとの件数、`confirmed` の一覧（性質・位置・反した別の入力・不一致だった文書）、`unverified` と足りない確認、残った未確認範囲、所要時間を書く。採否は書かない。外部の修正確認では、呼び出し側が受け取った一覧から `.fix-check.md` を書く。`corrections` があれば補正した欄と根拠も添える。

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
| 「通常の使い方ではないから無関係」 | 関係の有無は事実で決める。採否はplannerが決める |
| 「ビルドは通ったので生成物の主張も満たす」 | 生成物の全対象と主張する意味を検査する |

## ランタイムごとの違い

本体は `.agents/skills/review-verify/` の1つ。Claude Codeは `.claude/skills/review-verify` の相対リンクから読む。Piの明示入口は `/skill:review-verify`。自動bootstrapの設定を変更しない。frontmatterのallowed-toolsはClaude Code/Devinの許可確認を省く一覧で、使えるツールを制限する仕組みではない。どのランタイムも読み取り専用・採否を決めない規則を守る。設定のself/外部の選択はランタイムやsubagent機能の有無ではなく、fix-checkの割り当てで決まる。
