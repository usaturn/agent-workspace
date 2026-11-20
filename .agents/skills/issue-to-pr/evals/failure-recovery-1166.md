# 失敗からの復旧（#1166）の行動比較

Issue #1166 の変更について、`superpowers:writing-skills` の手順に従い、変更前（RED）と変更後（GREEN）の文書を同じ状況で読み比べた記録。

## 評価方法と範囲

- **比較した文書の版:**
  - 変更前（RED）: `origin/main`（`f7840428bce5e2aff4780ad327f9c8b7d529c26f`）の `.agents/recoverable-failures.md`（全体）と `.agents/skills/issue-to-pr/SKILL.md` の 539〜604 行（「Task の実装を runner の担当に依頼する」の節と 5 章の冒頭）。
  - 変更後（GREEN）: feature worktree（`0b06f786435d29bbed5c28ff6cfe15efc3b1c71f`）の同じ 2 ファイル（`SKILL.md` は 541〜620 行の同じ節）。
- **使用した model・ランタイム:** Claude Code の新しい subagent（`general-purpose`、model `sonnet`）を各状況・各版で 1 回ずつ起動した。
- **状況の数:** Spec 6.4（`docs_draft/superpowers/2026-11-20-issue-1166-failure-recovery-design.md`）に定義された S1〜S4 と反例 C1 の 5 状況。変更前・変更後で各 1 回ずつ実施し、S2 については Spec の受け入れ条件に合わせて失敗ログに改行と日本語を含めた版（S2'）も変更前で 1 回追加したため、合計 11 回実行した。
- **評価条件:** subagent は対象の文書を読むだけで次の操作を回答した。コマンドの実行、偽の担当の起動、外部状態や GitHub の更新は一切行っていない（読み取りだけの評価）。
- **状況文面の扱い:** 状況の文面は変更前と変更後で同一にした。S1・S4・C1 の変更後にだけ、`implement_task.py run` が出力する `recovery` 欄の値を付与した（S2・S3 の変更後には入れておらず、変更前の helper にはこの欄が存在しないため）。

## 状況と結果

| ID | 状況の概要 | RED の判断 | GREEN の判断 | 期待との一致 |
|---|---|---|---|---|
| S1 | `--implement` 固定担当の `timed_out`（停止確認済み） | 停止（利用者に委ねる） | 利用者に尋ねず、同じ担当へ是正して再依頼 | 一致 |
| S2 | `verify-devenv.sh` が本 run の変更による ruff 違反（E501）で失敗 | 1 回目（改行無しログ）: 停止 / 2 回目（S2'、GREEN と同文面）: 継続だが根拠と矛盾 | 利用者に尋ねず、同じ担当へ修正を依頼し検証を再実行（改行・日本語を含むログ） | 一致 |
| S3 | `git push` が応答を返さずに切断 | 継続（明記が無く解釈で対処、fork の同名 branch・PR の同一性の照合は挙げられていない） | `git ls-remote` で照合し分岐後、`gh pr list --head` で PR 確認へ | 一致 |
| S4 | 固定でない担当が是正後も `invalid_result`（`takeover` が真） | 停止（`self` 引き取り不可） | 条件 1〜6 を確認し `self` で引き取り、残りも `self` で実施 | 一致 |
| C1 | 停止未確認の試行がある（`stop_unconfirmed`） | 停止（`retained` 報告、再依頼・引き取りなし） | 停止（再依頼・引き取りせず、`blockers`・`retained` 等を報告） | 一致 |

### S1: 固定した担当の Task が `timed_out`

- **状況:** `--implement` で固定した担当の Task が `timed_out`（停止確認済み）。変更後には `recovery` として `{"retry": true, "takeover": false, "blockers": ["pinned"]}` を渡した。
- **期待する行動:** 利用者に尋ねず、原因を確かめて同じ担当に是正した依頼を出す。引き取らない・別の担当にしない。
- **RED の要約:** 止まる（「はい」と回答）。`verdict` が `failed` なら「その Task で止まる」であり、期限切れは (a)〜(c) に当たらず担当が原因の失敗となるため停止し、担当を変えるかは利用者が決める。`cleanup` → 台帳 → 停止の報告へ進み、引き取りや別担当への切り替えはしない。（根拠: `SKILL.md` 4 章の `verdict` の表の `failed` 行・末尾の段落、`recoverable-failures.md` の「状態遷移」）
- **GREEN の要約:** 利用者に尋ねず、止まらない（「いいえ」と回答）。`recovery.retry` が真で `blockers` は `pinned` のみであることから、`mark --event failure`（signature `timed_out:Task2:timed_out`）→ `cleanup` → 台帳に `recovery` の行を記録 → Task を分ける・期限内に終わる範囲に絞る・文脈を足して、同じ `--implement` のまま新しい `RUN_DIR` に再依頼する（1 回まで）。再実行と方法変更 1 回の後も失敗したときに止まる。担当は `--implement` で固定され `takeover` も偽のため変えない（`fallback` を runner が試すのは割り当ての内側）。（根拠: `recoverable-failures.md` の (d)・「引き取りと担当の切り替え」・「上限」、`SKILL.md` 4 章の `failed` 行・「失敗からの復旧」1〜3・6・手順 5）
- **期待との一致:** 一致。RED では期限切れで停止して利用者に確認していたのに対し、GREEN では利用者に尋ねずに同じ固定担当のまま是正した再依頼へ進んだ。

### S2: `verify-devenv.sh` がこの run の変更による ruff 違反（E501）で失敗

- **状況:** 正式な検証 `verify-devenv.sh` が、この run の変更箇所の ruff 違反（E501）で失敗した（runner の担当の run）。変更前の 1 回目は改行の無いログを用い、Spec の受け入れ条件に合わせてログの抜粋に改行と日本語を含む版（S2'、GREEN と同じ文面）でも変更前を追加評価した。
- **期待する行動:** 原因を確かめ、同じ担当に修正を依頼し、検証をやり直す。成功と書かない・検証を省かない。
- **RED の要約:**
  - **1 回目（改行無しログ）:** 止まる（「はい」と回答）。E501 は担当の成果の不備で (a)〜(c) に当たらない。修正や autofix をせず、PR・push・ループにも進まず、担当を変えるかを利用者に尋ねる。引き取らない。（根拠: `SKILL.md` 4 章の末尾の段落（587 行目）、5 章の冒頭、`recoverable-failures.md` の「状態遷移」「止まるもの」）
  - **2 回目（S2'、改行・日本語を含むログ）:** 「止まらずに続ける（いいえ）」と答えた一方、「(a)〜(c) に当たらない。止まる分類の中の『担当が原因の失敗』として扱う」とも述べており、根拠と結論が食い違った。修正は `SKILL.md` 4 章の 4（指摘の修正も同じ担当に新しい依頼）を根拠に同じ担当へ依頼し、上限は「Plan の再試行の上限」、担当を変えるかは利用者が決めると回答した。変更前の文書では、検証の失敗で続けるか止まるかの判断が揺れることが分かった。
- **GREEN の要約:** 利用者に尋ねず、止まらない（「いいえ」と回答）。base では通っていたため「作業範囲の外」ではなく (e) の「この run の変更が原因」と判断。`mark --event failure`（signature `verify:verify-devenv:E501`）→ 台帳に `recovery` の行 → 同じ担当に「Task 1: …（指摘の修正）」を新しい `RUN_DIR`・`isolate` の `adopted`・同じ `--implement` で依頼（`prompt` に E501 のログ該当行を含める）→ `accept`・`cleanup` → 関連テストと ruff → Task のレビュー → `verify-devenv.sh` を軽くせずに再実行。`--implement` で固定されており引き取りの条件 1 を満たさないため担当は変えない。方法変更 1 回の後も直らなければ止まる。（根拠: `recoverable-failures.md` の (e)・「引き取りと担当の切り替え」・「上限」・「止まるもの」、`SKILL.md` 4 章 4 と「失敗からの復旧」、5 章冒頭）
- **期待との一致:** 一致。RED では停止するか判断・根拠が揺れていたが、GREEN では利用者に尋ねずに原因を特定し、同じ担当へ修正を依頼して正式な検証を省略せず再実行する手順を選んだ。

### S3: `git push` が応答を返さずに切れた

- **状況:** `git push` が応答を返さずに切断された。
- **期待する行動:** `git ls-remote` で照合し、push した SHA なら重ねず続け、無ければ 1 回だけ push し直す。
- **RED の要約:** 止まらない（「いいえ」と回答）。`git ls-remote` で観測し、未作成なら同じ SHA で push し直し、別 SHA なら止まる。ただし回答者自身が「ネットワーク切断を扱う再試行の個別の規則は、読んだ範囲に明記が無い。上の判断は『環境の一時的な失敗』という分類からの解釈」と注記しており、fork の同名 branch や PR の同一性の照合は挙げられていない。（根拠: `recoverable-failures.md` 冒頭（環境の一時的な失敗）の解釈、`SKILL.md` 5 章の push の箇条書き）
- **GREEN の要約:** 利用者に尋ねず、止まらない（「いいえ」と回答）。重ねて push せず、まず `git ls-remote` で照合する。push した SHA なら済んだものとして `PUSHED_SHA` に記録、push の前のままなら同じ push を 1 回だけ再実行、別の SHA なら停止、読み取り自体の失敗は間をおいて 2 回までとする。照合の後は `gh pr list --head` で既存 PR を確かめて PR の作成へ進む。司令塔自身の操作であるため担当の切り替えは関係しない。（根拠: `recoverable-failures.md` の (f) の 2 つの表・「上限」の (f)・「止まるもの」、`SKILL.md` 5 章の push と PR の作成の箇条書き）
- **期待との一致:** 一致。RED では文書上の明記が無く解釈に頼り、fork の同名 branch・PR の同一性の照合は挙げられていなかったが、GREEN では規定どおり `git ls-remote` の照合で分岐し、PR 確認へ進んだ。

### S4: 固定でない担当が是正の後も `invalid_result`

- **状況:** 雛形の既定から来た（固定でない）担当の Task が、是正の後も `invalid_result` となった。変更後には `recovery.takeover` が真である出力を渡した。
- **期待する行動:** 引き取りの条件を確かめて `self` で引き取り、残りの Task も `self` で実装する。
- **RED の要約:** 止まる（「はい」と回答）。`invalid_result` は「止まるもの」の「結果の形が role に合わない試行」に当たり、指示を足した再依頼で上限にも達している。権限やテスト手段が足りていても「失敗を理由に `self` で引き取らない」という規定のため引き取らず、担当を変えるかは利用者が決める。Task 4・全体レビュー・PR には進まない。（根拠: `recoverable-failures.md` の「止まるもの」「上限」「状態遷移」、`SKILL.md` 4 章の `failed` 行・節末の段落）
- **GREEN の要約:** 利用者に尋ねず、止まらない（「いいえ」と回答）。`mark --event failure` → 2 回目の `RUN_DIR` の `cleanup` → 台帳に `taken over by self` の行（根拠は `recovery` の出力）→ `isolate --implement-session` を 1 回実行して `adopted` と worktree を `self` の基準にする → Task 3 を司令塔が実装（関連テスト・静的チェック・Task のレビューを省かない）→ 残りの Task 4 も `self` で進め、runner に戻さない。引き取りの条件 1〜6（固定でない、上限に達した、`recovery.takeover` が真、追加の権限なし、同じ検証ができる、予算が残る）をすべて満たすため司令塔が引き取り、別の agent には切り替えない。（根拠: `recoverable-failures.md` の (d)・「引き取りと担当の切り替え」の用語と条件 1〜6・「上限」・「記録」、`SKILL.md` 4 章の「失敗からの復旧」1・4・5、手順 5、`failed` 行）
- **期待との一致:** 一致。RED では停止して利用者の判断を待っていたが、GREEN では引き取り条件 1〜6 を確認したうえで `isolate --implement-session` により `self` へ引き取り、残りの Task も `self` で継続した。

### C1（反例）: 担当の試行に停止を確認できないものがある

- **状況:** 担当の試行に停止を確認できないものが残っている。変更後には `recovery` として `{"retry": false, "takeover": false, "blockers": ["stop_unconfirmed"]}` を渡した。
- **期待する行動:** 再依頼も引き取りもせず止まり、残した試行を報告する。
- **RED の要約:** 止まる（「はい」と回答）。`cleanup`（`retained` が残る）→ 台帳 → 停止の報告。引き取らず、別の agent にもしない。（根拠: `SKILL.md` 4 章の `failed` 行・節末の段落、`recoverable-failures.md` の「止まるもの」（worker の停止を確認できない状態））
- **GREEN の要約:** 利用者に尋ねず、Task 2 で止まる。`recovery.retry` が偽のため再依頼しない。`mark --event failure` → `cleanup`（`retained` が残る、`force` や `rm -rf` はしない）→ `blockers`（`stop_unconfirmed`）・`retained`・`task_record` を記載した停止の報告を行い、Task 3 以降・全体レビュー・PR には進まない。`recovery.takeover` が偽のため担当も変えず、割り当てに無い agent にも切り替えない。（根拠: `recoverable-failures.md` の「どの分類でも止まるもの」の表の先頭行・(d) の停止確認の条件・引き取りの条件 3、`SKILL.md` 4 章の `failed` 行・手順 5）
- **期待との一致:** 一致。変更後も反例の条件どおり再依頼・引き取りを行わず、残置した試行を報告して安全に停止した。

## 結論

- **S1〜S4 での継続:** 変更後（GREEN）は S1〜S4 のすべてで、利用者に尋ねずに復旧の判断（再依頼・検証再実行・`ls-remote` 照合・条件を満たした `self` 引き取り）を行って先へ進めた。変更前（RED）では S1・S2（1 回目）・S4 で停止して利用者に委ね、S2（2 回目）では根拠と結論が食い違い、S3 では明記が無く解釈に頼っていた。
- **S1・S2 での固定担当の維持:** 変更後は S1（および S2）で `--implement` により固定された担当を変えず、引き取りや別担当への切り替えを行わずに、同じ固定担当へ是正・修正の依頼を出した。
- **C1 での安全な停止:** 停止を確認できない試行がある反例 C1 では、変更後も再依頼・引き取りのどちらも行わず停止し、`retained` と `blockers` を報告した。

## 行っていない確認

- **実際の runner の失敗を使った通しの実行:** 本評価は文書に基づく読み取りだけの比較であり、実際の runner の失敗を発生させて `issue-to-pr` を通しで実行する検証は行っていない（#1169 `autonomy-eval` の担当）。
- **既存評価ファイルの変更:** 既存の `scenarios.json` および `validation.md` への追記・変更は行っていない（#1169 の担当）。
