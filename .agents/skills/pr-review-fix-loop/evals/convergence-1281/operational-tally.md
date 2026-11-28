## 運用評価の集計（#1417）

親 [#1281](https://github.com/usaturn/agent-workspace/issues/1281) の「マージ後の運用評価」の 3 指標を、公開済みの実運用の記録から、起動（同じ依頼から始まった 1 つの単位）ごとに集計した記録である。この節は [#1417](https://github.com/usaturn/agent-workspace/issues/1417) が書く。仕組みの手直しと親の本文の更新は行っていない。

結論を先に書く。

- 調査条件（必須の Fix が 3 回連続）に当たった起動は **6 件**（判定不能の候補は 0 件）。
- **記録率:** 5 件は初回調査の結果を条件成立の回で追える（完了 3、失敗 2）。残る 1 件（PR #1372）は、条件成立の回に対応する調査の結果も実施できなかった理由も記録に無く、未確認である（2 回後の別の HEAD に、初回調査の失敗の記録が 1 件ある）。確認できたのは 5/6 で、目標（100%）への当てはめは **判定不能**。
- **構造修正の後の再指摘:** 評価できる起動は 3 件。2 件（PR #1362・#1371）で 1 回ずつ、1 件（PR #1383）で 0 回。目標（評価可能な 1 起動あたり 0）は **未達**。既定の担当の経路（PR #1362・#1383）に限っても未達である。
- **追加指示の要求:** 公開記録で観測できた要求は 0 件。ただし、要求が無かったことを確かめられる公開記録はどの起動にも無く、6 件とも未確認である。目標（0）への当てはめは **判定不能**。

### 1. 調査範囲と方法

| 項目 | 内容 |
|---|---|
| 起点 | #1284 / [PR #1343](https://github.com/usaturn/agent-workspace/pull/1343) のマージ（2026-11-24 09:40:15 JST、merge commit `f2491e41`） |
| 集計基準時刻 | 2026-11-28 19:06:09 JST（`2026-11-28T10:06:09Z`。最初の PR 一覧を取得した時刻）。これより後の起動は追っていない |
| 調べた PR | 52 件。`gh pr list --repo usaturn/agent-workspace --state all --limit 500 --search "updated:>=2026-11-24T00:40:15Z"`（上限 500 に対して 52 件で、一覧は切れていない）。期間前に作成された PR も含む。期間内に更新された未マージの PR は無かった（52 件ともマージ済み） |
| 調べた Issue | 67 件。同じ条件の `gh issue list --limit 1000`。PR を更新せずに終わった起動を拾うため、issue-to-pr の実行記録（`review_cycles`・`stops`・`pr`）と短い状況コメントを読んだ。実行記録が指す PR は、すべて上の 52 件に含まれていた |
| 読んだ記録 | 各 PR・Issue の全コメント（`gh api --paginate repos/usaturn/agent-workspace/issues/<n>/comments`）。PR の状況コメント（`review-fix-planning:round:<n>:<HEAD>` のマーカーと `review-records` の JSON）、Issue の実行記録（`issue-format:run-record:v1`）、短い状況コメント、親 #1281 の本文、main の `convergence-1281/` の評価記録 |
| 値の根拠にしなかった記録 | 親の main worktree にだけある記録（`reviews/` のループの記録、`tmp/agents/`、会話のログ）。第三者が照合できないため |
| 確認できなかった範囲 | Issue を伴わない単独のループで、PR に状況コメントを 1 件も残さずに終わった起動は、公開記録から拾えない。あったとしてもこの集計には入っていない。helper の実行時の SHA は公開記録に無い（3 章の「使用版」） |

**回の数え方。** 起動の中の有効なレビューの回（採否まで進んだ回）で数え、H・D1 の必須 Fix があった回が続く数を連続とした。必須 Fix の無い回で切る。採否の前の中断・再試行・同じ成果に対する判定のやり直しは数えず、連続も切らない。その回の必須 Fix は次の順で読んだ。

1. 状況コメントに tally の判定（有効なレビューの数・必須の Fix の連続の回数）が書かれていれば、それを使う。
2. 書かれていなければ、`review-records` の JSON の H・D1 の Fix のうち、`change` が `inherited`・`changed` のもの、または出典のレビューがその回に受け付けられたと状況コメントの本文（レビュー状況の表）で確かめられる `new` のものを数える。
3. 修正の後の自己レビュー・修正確認が足した `new` の Fix（`fix-check#…`、`…--self--commit-…`）は数えない。

これは `pr-review-fix-loop/references/records.md` の「回の数え方」に合わせた読み方だが、ループの `tally` が使う確認済みの一覧（`verified/<HEAD>.json`）は公開されていないので、`tally` と同じ値になるとは限らない。状況コメントの `round` は PR の通し番号、実行記録の `review_cycles` は中断した run のサイクルも含む数で、どちらも有効なレビューの回数とは別である（PR #1370 は状況コメント 5 件、実行記録の `review_cycles` は 6）。以下の「n 回目」は、起動の中の有効なレビューの回を指す。対象の 6 件では `round` の番号と一致した。

**起動の境界。** 同じ issue-to-pr の実行記録 1 件に収まる run の並び（ホストの再起動の後の作り直し、上限の変更や利用者の指示で run を作り直して続けたもの）は 1 つの起動にまとめた。対象の 6 件は、どれも 1 つの issue-to-pr の実行の中で始まり、終わっている。

### 2. 候補の採否

#### 2.1 対象にした起動（6 件）

親が挙げた 3 件（PR #1370・#1383・#1396）と、照合の候補 3 件（PR #1362・#1371・#1372）は、すべて条件に当たった。

| 起動（Issue / PR） | 採否 | 必須 Fix の連続（回ごとの状況コメント） | 理由 |
|---|---|---|---|
| #1285 / [PR #1362](https://github.com/usaturn/agent-workspace/pull/1362) | 対象 | [1](https://github.com/usaturn/agent-workspace/pull/1362#issuecomment-7134650994)・[2](https://github.com/usaturn/agent-workspace/pull/1362#issuecomment-7137008921)・[3](https://github.com/usaturn/agent-workspace/pull/1362#issuecomment-7139860996)・[4](https://github.com/usaturn/agent-workspace/pull/1362#issuecomment-7141802018) 回目に必須 Fix、[5](https://github.com/usaturn/agent-workspace/pull/1362#issuecomment-7142462754) 回目は無し | 各回に tally の判定の記載があり、3 回目に「有効なレビュー 3、必須の Fix の連続 3」で初回調査を起動した。各回は起点より後である（最初の回の状況コメントは 2026-11-24 14:36 UTC） |
| #1074 / [PR #1370](https://github.com/usaturn/agent-workspace/pull/1370) | 対象 | [1](https://github.com/usaturn/agent-workspace/pull/1370#issuecomment-7143908806)・[2](https://github.com/usaturn/agent-workspace/pull/1370#issuecomment-7145179828)・[3](https://github.com/usaturn/agent-workspace/pull/1370#issuecomment-7146746361)・[4](https://github.com/usaturn/agent-workspace/pull/1370#issuecomment-7147622170) 回目に必須 Fix、[5](https://github.com/usaturn/agent-workspace/pull/1370#issuecomment-7147975342) 回目は無し | 各回に tally の判定の記載があり、3 回目に「必須の Fix が 3 回連続して発火した」 |
| #1353 / [PR #1371](https://github.com/usaturn/agent-workspace/pull/1371) | 対象 | [1](https://github.com/usaturn/agent-workspace/pull/1371#issuecomment-7143462247)・[2](https://github.com/usaturn/agent-workspace/pull/1371#issuecomment-7144425509)・[3](https://github.com/usaturn/agent-workspace/pull/1371#issuecomment-7146731120)・[4](https://github.com/usaturn/agent-workspace/pull/1371#issuecomment-7147671420) 回目に必須 Fix、[5](https://github.com/usaturn/agent-workspace/pull/1371#issuecomment-7147937179) 回目は無し | 1・2 回目に tally の記載は無く、JSON と受け付けたレビュアーの記載で数えた。3 回目に初回調査（`initial`）の記録がある |
| #391 / [PR #1372](https://github.com/usaturn/agent-workspace/pull/1372) | 対象 | [1](https://github.com/usaturn/agent-workspace/pull/1372#issuecomment-7154489820)・[2](https://github.com/usaturn/agent-workspace/pull/1372#issuecomment-7155713619)・[3](https://github.com/usaturn/agent-workspace/pull/1372#issuecomment-7157915833)・[4](https://github.com/usaturn/agent-workspace/pull/1372#issuecomment-7160013660) 回目に必須 Fix、[5](https://github.com/usaturn/agent-workspace/pull/1372#issuecomment-7161743372) 回目は無し | 1〜4 回目に tally の記載は無く、JSON と受け付けたレビュアーの記載で数えた。3 回目の本文にも「3 サイクル目のレビューでも…必須の指摘が形を変えて残った」とある |
| #1355 / [PR #1383](https://github.com/usaturn/agent-workspace/pull/1383) | 対象 | [1](https://github.com/usaturn/agent-workspace/pull/1383#issuecomment-7161755271)・[2](https://github.com/usaturn/agent-workspace/pull/1383#issuecomment-7163313018)・[3](https://github.com/usaturn/agent-workspace/pull/1383#issuecomment-7166405800)・[4](https://github.com/usaturn/agent-workspace/pull/1383#issuecomment-7167318472)・[5](https://github.com/usaturn/agent-workspace/pull/1383#issuecomment-7168763599)・[6](https://github.com/usaturn/agent-workspace/pull/1383#issuecomment-7169726438) 回目のすべてに必須 Fix | 3 回目に初回調査の記録がある。6 回目で上限に達し、未マージで終わった（ループの外の経過は 4.2 の注） |
| #1395 / [PR #1396](https://github.com/usaturn/agent-workspace/pull/1396) | 対象 | [1](https://github.com/usaturn/agent-workspace/pull/1396#issuecomment-7186505929)・[2](https://github.com/usaturn/agent-workspace/pull/1396#issuecomment-7187530199)・[3](https://github.com/usaturn/agent-workspace/pull/1396#issuecomment-7188870715) 回目に必須 Fix、[4](https://github.com/usaturn/agent-workspace/pull/1396#issuecomment-7189913683) 回目は無し | 1・2 回目に「tally: none」、3 回目に「tally が初回調査の開始を返した」とある |

対象の 6 件の各回で数えた `new` の必須 Fix は、その回のレビュー状況の表で受け付けられた外部のレビュアー（主に `gpt-6.2-sol`）の指摘である。修正の後の修正確認が足した Fix（PR #1372 の 1・2 回目、PR #1383 の 5 回目の `fix-check#V-1`）は数えていないが、どの回も外部のレビュー由来の必須 Fix が別にあるので、連続の成立は変わらない。

#### 2.2 対象外にした候補（46 件）

状況コメントの回数は読む順番にだけ使い、対象外の判断は、起動の全体を覆う記録（最後の回の結果とマージ、関連 Issue の実行記録）で必須 Fix の連続が 3 回未満と裏づけられることを根拠にした。「必須 Fix の有無」は、`review-records` の JSON に H・D1 の Fix が 1 件でもあるかで読んだ（修正確認由来の Fix も含める多めの数え方で、それでも 3 回に届かない）。

| PR | 状況コメントの回（リンク）と必須 Fix の有無 | 関連 Issue の記録 | 採否 | 理由 |
|---|---|---|---|---|
| [#1332](https://github.com/usaturn/agent-workspace/pull/1332) | [1](https://github.com/usaturn/agent-workspace/pull/1332#issuecomment-7107610571): なし | [#1318](https://github.com/usaturn/agent-workspace/issues/1318#issuecomment-7105562191) `review_cycles` 値なし（stopped）; [#1318](https://github.com/usaturn/agent-workspace/issues/1318#issuecomment-7107645571) `review_cycles` 1（merged） | 対象外 | 必須 Fix の連続は最大 0 回で、3 回に届かない。最初の回は起点より前 |
| [#1340](https://github.com/usaturn/agent-workspace/pull/1340) | [1](https://github.com/usaturn/agent-workspace/pull/1340#issuecomment-7113923253) [2](https://github.com/usaturn/agent-workspace/pull/1340#issuecomment-7114463447) [3](https://github.com/usaturn/agent-workspace/pull/1340#issuecomment-7114906089): Fix→Fix→なし | [#1194](https://github.com/usaturn/agent-workspace/issues/1194#issuecomment-7114927619) `review_cycles` 3（merged） | 対象外 | 必須 Fix の連続は最大 2 回で、3 回に届かない。最初の回は起点より前 |
| [#1341](https://github.com/usaturn/agent-workspace/pull/1341) | [1](https://github.com/usaturn/agent-workspace/pull/1341#issuecomment-7122243004): なし | [#1000](https://github.com/usaturn/agent-workspace/issues/1000#issuecomment-7113189417) `review_cycles` 値なし（stopped） | 対象外 | 必須 Fix の連続は最大 0 回で、3 回に届かない |
| [#1342](https://github.com/usaturn/agent-workspace/pull/1342) | [1](https://github.com/usaturn/agent-workspace/pull/1342#issuecomment-7115063725) [2](https://github.com/usaturn/agent-workspace/pull/1342#issuecomment-7115652497): Fix→なし | [#1320](https://github.com/usaturn/agent-workspace/issues/1320#issuecomment-7115675201) `review_cycles` 2（merged） | 対象外 | 必須 Fix の連続は最大 1 回で、3 回に届かない。最初の回は起点より前 |
| [#1343](https://github.com/usaturn/agent-workspace/pull/1343) | [1](https://github.com/usaturn/agent-workspace/pull/1343#issuecomment-7117865246) [2](https://github.com/usaturn/agent-workspace/pull/1343#issuecomment-7118309119): Fix→なし | [#1284](https://github.com/usaturn/agent-workspace/issues/1284#issuecomment-7118339870) `review_cycles` 2（merged） | 対象外 | 必須 Fix の連続は最大 1 回で、3 回に届かない。最初の回は起点より前 |
| [#1346](https://github.com/usaturn/agent-workspace/pull/1346) | [1](https://github.com/usaturn/agent-workspace/pull/1346#issuecomment-7122038818) [2](https://github.com/usaturn/agent-workspace/pull/1346#issuecomment-7122299229): Fix→なし | [#1203](https://github.com/usaturn/agent-workspace/issues/1203#issuecomment-7122313939) `review_cycles` 2（merged） | 対象外 | 必須 Fix の連続は最大 1 回で、3 回に届かない |
| [#1348](https://github.com/usaturn/agent-workspace/pull/1348) | [1](https://github.com/usaturn/agent-workspace/pull/1348#issuecomment-7125875148) [2](https://github.com/usaturn/agent-workspace/pull/1348#issuecomment-7126185657): Fix→なし | [#1347](https://github.com/usaturn/agent-workspace/issues/1347#issuecomment-7126200255) `review_cycles` 2（merged） | 対象外 | 必須 Fix の連続は最大 1 回で、3 回に届かない |
| [#1349](https://github.com/usaturn/agent-workspace/pull/1349) | [1](https://github.com/usaturn/agent-workspace/pull/1349#issuecomment-7126564834): なし | [#1205](https://github.com/usaturn/agent-workspace/issues/1205#issuecomment-7126590362) `review_cycles` 1（merged） | 対象外 | 必須 Fix の連続は最大 0 回で、3 回に届かない |
| [#1350](https://github.com/usaturn/agent-workspace/pull/1350) | [1](https://github.com/usaturn/agent-workspace/pull/1350#issuecomment-7127134033): なし | [#1204](https://github.com/usaturn/agent-workspace/issues/1204#issuecomment-7127152564) `review_cycles` 1（merged） | 対象外 | 必須 Fix の連続は最大 0 回で、3 回に届かない |
| [#1351](https://github.com/usaturn/agent-workspace/pull/1351) | [1](https://github.com/usaturn/agent-workspace/pull/1351#issuecomment-7127010103): なし | [#1344](https://github.com/usaturn/agent-workspace/issues/1344#issuecomment-7127024464) `review_cycles` 1（merged） | 対象外 | 必須 Fix の連続は最大 0 回で、3 回に届かない |
| [#1356](https://github.com/usaturn/agent-workspace/pull/1356) | [1](https://github.com/usaturn/agent-workspace/pull/1356#issuecomment-7131044782) [2](https://github.com/usaturn/agent-workspace/pull/1356#issuecomment-7131755324): Fix→なし | [#856](https://github.com/usaturn/agent-workspace/issues/856#issuecomment-7131798152) `review_cycles` 2（merged） | 対象外 | 必須 Fix の連続は最大 1 回で、3 回に届かない |
| [#1357](https://github.com/usaturn/agent-workspace/pull/1357) | なし | なし | 対象外 | ループの記録なし（状況コメント・実行記録のどちらにもレビュー修正ループの痕跡が無い） |
| [#1358](https://github.com/usaturn/agent-workspace/pull/1358) | [1](https://github.com/usaturn/agent-workspace/pull/1358#issuecomment-7132679242): なし | なし | 対象外 | 必須 Fix の連続は最大 0 回で、3 回に届かない |
| [#1359](https://github.com/usaturn/agent-workspace/pull/1359) | なし | なし | 対象外 | ループの記録なし（状況コメント・実行記録のどちらにもレビュー修正ループの痕跡が無い） |
| [#1360](https://github.com/usaturn/agent-workspace/pull/1360) | [1](https://github.com/usaturn/agent-workspace/pull/1360#issuecomment-7131788665) [2](https://github.com/usaturn/agent-workspace/pull/1360#issuecomment-7132941780) [3](https://github.com/usaturn/agent-workspace/pull/1360#issuecomment-7133433399): Fix→Fix→なし | [#1326 の状況コメント](https://github.com/usaturn/agent-workspace/issues/1326#issuecomment-7133471039); [#1326 の状況コメント](https://github.com/usaturn/agent-workspace/issues/1326#issuecomment-7133471039) | 対象外 | 必須 Fix の連続は最大 2 回で、3 回に届かない |
| [#1361](https://github.com/usaturn/agent-workspace/pull/1361) | [1](https://github.com/usaturn/agent-workspace/pull/1361#issuecomment-7132102325): なし | [#1206](https://github.com/usaturn/agent-workspace/issues/1206#issuecomment-7132129225) `review_cycles` 1（merged） | 対象外 | 必須 Fix の連続は最大 0 回で、3 回に届かない |
| [#1363](https://github.com/usaturn/agent-workspace/pull/1363) | [1](https://github.com/usaturn/agent-workspace/pull/1363#issuecomment-7136059058): なし | [#832](https://github.com/usaturn/agent-workspace/issues/832#issuecomment-7134002163) `review_cycles` 値なし（pr_created） | 対象外 | 必須 Fix の連続は最大 0 回で、3 回に届かない |
| [#1364](https://github.com/usaturn/agent-workspace/pull/1364) | [1](https://github.com/usaturn/agent-workspace/pull/1364#issuecomment-7137827790): なし | [#1352](https://github.com/usaturn/agent-workspace/issues/1352#issuecomment-7137894767) `review_cycles` 1（merged） | 対象外 | 必須 Fix の連続は最大 0 回で、3 回に届かない |
| [#1365](https://github.com/usaturn/agent-workspace/pull/1365) | [1](https://github.com/usaturn/agent-workspace/pull/1365#issuecomment-7140206384) [2](https://github.com/usaturn/agent-workspace/pull/1365#issuecomment-7140704384) [3](https://github.com/usaturn/agent-workspace/pull/1365#issuecomment-7141244589) [4](https://github.com/usaturn/agent-workspace/pull/1365#issuecomment-7141763943): Fix（stopped）→Fix→Fix→なし | [#1207](https://github.com/usaturn/agent-workspace/issues/1207#issuecomment-7140228981) `review_cycles` 1（stopped） | 対象外 | 必須 Fix の連続は最大 2 回で、3 回に届かない（1・2 回目は同じ HEAD `46b10b16` の同じレビューで、1 回目は実装担当の利用上限で止まり、2 回目が同じ成果を再利用した。別の回に数えない） |
| [#1366](https://github.com/usaturn/agent-workspace/pull/1366) | なし | [#1200 の状況コメント](https://github.com/usaturn/agent-workspace/issues/1200#issuecomment-7140348737) | 対象外 | ループの記録なし（状況コメント・実行記録のどちらにもレビュー修正ループの痕跡が無い） |
| [#1374](https://github.com/usaturn/agent-workspace/pull/1374) | [1](https://github.com/usaturn/agent-workspace/pull/1374#issuecomment-7154447463): なし | [#1373](https://github.com/usaturn/agent-workspace/issues/1373#issuecomment-7154458751) `review_cycles` 1（merged） | 対象外 | 必須 Fix の連続は最大 0 回で、3 回に届かない |
| [#1375](https://github.com/usaturn/agent-workspace/pull/1375) | [1](https://github.com/usaturn/agent-workspace/pull/1375#issuecomment-7156057319): なし | [#1208](https://github.com/usaturn/agent-workspace/issues/1208#issuecomment-7155075197) `review_cycles` 値なし（pr_created） | 対象外 | 必須 Fix の連続は最大 0 回で、3 回に届かない |
| [#1377](https://github.com/usaturn/agent-workspace/pull/1377) | [1](https://github.com/usaturn/agent-workspace/pull/1377#issuecomment-7159476793): なし | [#1376](https://github.com/usaturn/agent-workspace/issues/1376#issuecomment-7159493146) `review_cycles` 1（merged） | 対象外 | 必須 Fix の連続は最大 0 回で、3 回に届かない |
| [#1378](https://github.com/usaturn/agent-workspace/pull/1378) | [1](https://github.com/usaturn/agent-workspace/pull/1378#issuecomment-7160364663): なし | [#1367](https://github.com/usaturn/agent-workspace/issues/1367#issuecomment-7160399300) `review_cycles` 1（merged） | 対象外 | 必須 Fix の連続は最大 0 回で、3 回に届かない |
| [#1379](https://github.com/usaturn/agent-workspace/pull/1379) | [1](https://github.com/usaturn/agent-workspace/pull/1379#issuecomment-7161027589) [2](https://github.com/usaturn/agent-workspace/pull/1379#issuecomment-7162097975): Fix→なし | [#1286](https://github.com/usaturn/agent-workspace/issues/1286#issuecomment-7162120533) `review_cycles` 2（merged） | 対象外 | 必須 Fix の連続は最大 1 回で、3 回に届かない |
| [#1380](https://github.com/usaturn/agent-workspace/pull/1380) | [1](https://github.com/usaturn/agent-workspace/pull/1380#issuecomment-7160816602): なし | [#1368](https://github.com/usaturn/agent-workspace/issues/1368#issuecomment-7160844308) `review_cycles` 1（merged） | 対象外 | 必須 Fix の連続は最大 0 回で、3 回に届かない |
| [#1381](https://github.com/usaturn/agent-workspace/pull/1381) | [1](https://github.com/usaturn/agent-workspace/pull/1381#issuecomment-7161095438) [2](https://github.com/usaturn/agent-workspace/pull/1381#issuecomment-7162161526): Fix→なし | [#1354](https://github.com/usaturn/agent-workspace/issues/1354#issuecomment-7162191338) `review_cycles` 2（merged） | 対象外 | 必須 Fix の連続は最大 1 回で、3 回に届かない |
| [#1386](https://github.com/usaturn/agent-workspace/pull/1386) | [1](https://github.com/usaturn/agent-workspace/pull/1386#issuecomment-7169245121) [2](https://github.com/usaturn/agent-workspace/pull/1386#issuecomment-7171031595) [3](https://github.com/usaturn/agent-workspace/pull/1386#issuecomment-7172062777): Fix→Fix→なし | [#1369](https://github.com/usaturn/agent-workspace/issues/1369#issuecomment-7172105717) `review_cycles` 3（merged） | 対象外 | 必須 Fix の連続は最大 2 回で、3 回に届かない |
| [#1388](https://github.com/usaturn/agent-workspace/pull/1388) | [1](https://github.com/usaturn/agent-workspace/pull/1388#issuecomment-7174034217): なし | [#1382](https://github.com/usaturn/agent-workspace/issues/1382#issuecomment-7174048671) `review_cycles` 1（merged） | 対象外 | 必須 Fix の連続は最大 0 回で、3 回に届かない |
| [#1389](https://github.com/usaturn/agent-workspace/pull/1389) | [1](https://github.com/usaturn/agent-workspace/pull/1389#issuecomment-7174634670): なし | [#921](https://github.com/usaturn/agent-workspace/issues/921#issuecomment-7174647726) `review_cycles` 1（merged） | 対象外 | 必須 Fix の連続は最大 0 回で、3 回に届かない |
| [#1390](https://github.com/usaturn/agent-workspace/pull/1390) | [1](https://github.com/usaturn/agent-workspace/pull/1390#issuecomment-7174870470): なし | [#1002](https://github.com/usaturn/agent-workspace/issues/1002#issuecomment-7174903090) `review_cycles` 1（merged） | 対象外 | 必須 Fix の連続は最大 0 回で、3 回に届かない |
| [#1391](https://github.com/usaturn/agent-workspace/pull/1391) | [1](https://github.com/usaturn/agent-workspace/pull/1391#issuecomment-7175431283) [2](https://github.com/usaturn/agent-workspace/pull/1391#issuecomment-7175749472): Fix→なし | [#1384](https://github.com/usaturn/agent-workspace/issues/1384#issuecomment-7175779791) `review_cycles` 2（merged） | 対象外 | 必須 Fix の連続は最大 1 回で、3 回に届かない |
| [#1392](https://github.com/usaturn/agent-workspace/pull/1392) | [1](https://github.com/usaturn/agent-workspace/pull/1392#issuecomment-7176991124) [2](https://github.com/usaturn/agent-workspace/pull/1392#issuecomment-7177797894): Fix→なし | [#1191](https://github.com/usaturn/agent-workspace/issues/1191#issuecomment-7177838640) `review_cycles` 2（merged） | 対象外 | 必須 Fix の連続は最大 1 回で、3 回に届かない |
| [#1393](https://github.com/usaturn/agent-workspace/pull/1393) | [1](https://github.com/usaturn/agent-workspace/pull/1393#issuecomment-7177225067): なし | [#1261](https://github.com/usaturn/agent-workspace/issues/1261#issuecomment-7177292441) `review_cycles` 1（merged） | 対象外 | 必須 Fix の連続は最大 0 回で、3 回に届かない |
| [#1394](https://github.com/usaturn/agent-workspace/pull/1394) | [1](https://github.com/usaturn/agent-workspace/pull/1394#issuecomment-7178249233) [2](https://github.com/usaturn/agent-workspace/pull/1394#issuecomment-7178697630): Fix→なし | [#1287](https://github.com/usaturn/agent-workspace/issues/1287#issuecomment-7178722436) `review_cycles` 2（merged） | 対象外 | 必須 Fix の連続は最大 1 回で、3 回に届かない |
| [#1397](https://github.com/usaturn/agent-workspace/pull/1397) | [1](https://github.com/usaturn/agent-workspace/pull/1397#issuecomment-7186487745): なし | [#1387](https://github.com/usaturn/agent-workspace/issues/1387#issuecomment-7186506844) `review_cycles` 1（merged） | 対象外 | 必須 Fix の連続は最大 0 回で、3 回に届かない |
| [#1398](https://github.com/usaturn/agent-workspace/pull/1398) | [1](https://github.com/usaturn/agent-workspace/pull/1398#issuecomment-7187871476) [2](https://github.com/usaturn/agent-workspace/pull/1398#issuecomment-7188885384) [3](https://github.com/usaturn/agent-workspace/pull/1398#issuecomment-7189774038): Fix→なし→なし | [#1261](https://github.com/usaturn/agent-workspace/issues/1261#issuecomment-7189810387) `review_cycles` 3（merged） | 対象外 | 必須 Fix の連続は最大 1 回で、3 回に届かない（2 回目の Fix は N 由来で、必須 Fix ではない） |
| [#1404](https://github.com/usaturn/agent-workspace/pull/1404) | [1](https://github.com/usaturn/agent-workspace/pull/1404#issuecomment-7192503055): なし | [#1400](https://github.com/usaturn/agent-workspace/issues/1400#issuecomment-7192533135) `review_cycles` 1（merged） | 対象外 | 必須 Fix の連続は最大 0 回で、3 回に届かない |
| [#1405](https://github.com/usaturn/agent-workspace/pull/1405) | [1](https://github.com/usaturn/agent-workspace/pull/1405#issuecomment-7194125913): なし（stopped） | [#1402](https://github.com/usaturn/agent-workspace/issues/1402#issuecomment-7194152828) `review_cycles` 1（stopped） | 対象外 | 必須 Fix の連続は最大 0 回で、3 回に届かない |
| [#1406](https://github.com/usaturn/agent-workspace/pull/1406) | [1](https://github.com/usaturn/agent-workspace/pull/1406#issuecomment-7194726997): なし | [#1399](https://github.com/usaturn/agent-workspace/issues/1399#issuecomment-7194762632) `review_cycles` 1（merged） | 対象外 | 必須 Fix の連続は最大 0 回で、3 回に届かない |
| [#1407](https://github.com/usaturn/agent-workspace/pull/1407) | [1](https://github.com/usaturn/agent-workspace/pull/1407#issuecomment-7195474487) [2](https://github.com/usaturn/agent-workspace/pull/1407#issuecomment-7195918544): Fix→なし | [#1401](https://github.com/usaturn/agent-workspace/issues/1401#issuecomment-7195947944) `review_cycles` 2（merged） | 対象外 | 必須 Fix の連続は最大 1 回で、3 回に届かない |
| [#1409](https://github.com/usaturn/agent-workspace/pull/1409) | [1](https://github.com/usaturn/agent-workspace/pull/1409#issuecomment-7197437043) [2](https://github.com/usaturn/agent-workspace/pull/1409#issuecomment-7198626919) [3](https://github.com/usaturn/agent-workspace/pull/1409#issuecomment-7199071928): Fix→Fix→なし | [#1403](https://github.com/usaturn/agent-workspace/issues/1403#issuecomment-7199098794) `review_cycles` 3（merged） | 対象外 | 必須 Fix の連続は最大 2 回で、3 回に届かない |
| [#1410](https://github.com/usaturn/agent-workspace/pull/1410) | [1](https://github.com/usaturn/agent-workspace/pull/1410#issuecomment-7210943299): なし | [#1408](https://github.com/usaturn/agent-workspace/issues/1408#issuecomment-7210958282) `review_cycles` 1（merged） | 対象外 | 必須 Fix の連続は最大 0 回で、3 回に届かない |
| [#1411](https://github.com/usaturn/agent-workspace/pull/1411) | [1](https://github.com/usaturn/agent-workspace/pull/1411#issuecomment-7212643325) [2](https://github.com/usaturn/agent-workspace/pull/1411#issuecomment-7212834088): Fix→なし | [#1327](https://github.com/usaturn/agent-workspace/issues/1327#issuecomment-7212851487) `review_cycles` 2（merged） | 対象外 | 必須 Fix の連続は最大 1 回で、3 回に届かない |
| [#1412](https://github.com/usaturn/agent-workspace/pull/1412) | [1](https://github.com/usaturn/agent-workspace/pull/1412#issuecomment-7213062865) [2](https://github.com/usaturn/agent-workspace/pull/1412#issuecomment-7213512410): Fix→なし | [#1345](https://github.com/usaturn/agent-workspace/issues/1345#issuecomment-7213525104) `review_cycles` 2（merged） | 対象外 | 必須 Fix の連続は最大 1 回で、3 回に届かない |
| [#1414](https://github.com/usaturn/agent-workspace/pull/1414) | [1](https://github.com/usaturn/agent-workspace/pull/1414#issuecomment-7213714112): なし | [#1413](https://github.com/usaturn/agent-workspace/issues/1413#issuecomment-7213729699) `review_cycles` 1（merged） | 対象外 | 必須 Fix の連続は最大 0 回で、3 回に届かない |

仕組みの反映より前の PR #1276・#1307（親の本文の「追加事例」）は、期間内に更新されておらず一覧に入らない。親の記載どおり、自動調査の効果には含めない。

#### 2.3 判定不能の候補

無い。ループの痕跡がある PR は、すべて状況コメントの最後の回の結果と関連 Issue の記録で採否を決められた。

### 3. 起動ごとの照合

#### 3.1 起動と内部 run

| 起動 | 入口 | 内部 run の対応 | 根拠 |
|---|---|---|---|
| #1285 / PR #1362 | `issue-to-pr`（`--merge` のループ） | 3 回目の後、利用者の指示で上限を 4 から 7 に変え、run を `--launch-from` で作り直した（「起動は同じ。通算 4 サイクル目、作り直した run の 1 サイクル目」） | [実行記録](https://github.com/usaturn/agent-workspace/issues/1285#issuecomment-7142478272)（`resumes` 0、`review_cycles` 5）、[4 回目](https://github.com/usaturn/agent-workspace/pull/1362#issuecomment-7141802018) |
| #1074 / PR #1370 | `issue-to-pr`（`--merge` のループ） | 最初の run はレビューの途中でホストが再起動して中断し、停止を確かめて recover で閉じた。同じ HEAD を run 2 でレビューし直した（中断した run は採否の前なので回に数えない） | [実行記録](https://github.com/usaturn/agent-workspace/issues/1074#issuecomment-7148022392)（`review_cycles` 6、`stops` に再起動の中断）、[1 回目](https://github.com/usaturn/agent-workspace/pull/1370#issuecomment-7143908806) |
| #1353 / PR #1371 | `issue-to-pr`（`--merge` のループ） | run の作り直しの記載は無い | [実行記録](https://github.com/usaturn/agent-workspace/issues/1353#issuecomment-7147956855)（`resumes` 0、`review_cycles` 5） |
| #391 / PR #1372 | `issue-to-pr`（`--merge --max-cycles 4`。実行記録に引数の原文がある） | run `9dc6190a`（1〜3 回目）を利用者の指示で 3 回目のレビューの後に閉じ、上限 3 の run `47324880` を起動した。新しい run の 1 サイクル目は、同じ HEAD の 3 回目のレビューの成果を再利用した（同じ成果の判定のやり直しで、別の回ではない） | [実行記録](https://github.com/usaturn/agent-workspace/issues/391#issuecomment-7161768288)（`resumes` 1、`review_cycles` 6）、[3 回目](https://github.com/usaturn/agent-workspace/pull/1372#issuecomment-7157915833) |
| #1355 / PR #1383 | `issue-to-pr`（`--merge` のループ） | run の作り直しの記載は無い。実行記録は投稿に失敗し、短い状況コメントで代えてある | [#1355 の状況コメント](https://github.com/usaturn/agent-workspace/issues/1355#issuecomment-7169764969) |
| #1395 / PR #1396 | `issue-to-pr`（`--merge` のループ） | run の作り直しの記載は無い | [実行記録](https://github.com/usaturn/agent-workspace/issues/1395#issuecomment-7189936302)（`resumes` 0、`review_cycles` 4） |

#### 3.2 初回調査

「設計の見直し」は、司令塔がループの初回調査とは別に頼んだ上位のモデルの見直しで、初回調査の結果には数えない。

| 起動 | 条件成立の回と対象 HEAD | 初回調査の担当と指定の由来 | 状態・推奨・裁定 | 設計の見直し（別枠） | 根拠 |
|---|---|---|---|---|---|
| PR #1362 | 3 回目、`e1067bfd7552` | `claude-opus-5-5`（claude-code）。司令塔と同じモデルで、担当への利用者指定の記載は無い（既定）。調査と根本解決そのものは、利用者があらかじめ指示していた（下の注） | `completed`。3 種類（DC-1・DC-2・DC-3）、推奨 `fix_structure`、裁定 `adopt`。後段の確認（`design_check`）も `completed` | 記載なし | [3 回目](https://github.com/usaturn/agent-workspace/pull/1362#issuecomment-7139860996) |
| PR #1370 | 3 回目、`e828b7cdb1a0` | `claude-opus-5-5`（claude-code、`general-purpose`。司令塔と同じモデルで新しい文脈）。既定 | `failed`（最後の応答の終了理由が `end_turn` でない。許可の一覧の外のコマンドが 8 件）。独立調査の成功とは扱わず、確認表も付けていない。構造を直す判断は「司令塔の判断」と明記されている | 2 回目に、利用者の指示で Claude Opus のサブエージェントが設計と修正を見直した | [3 回目](https://github.com/usaturn/agent-workspace/pull/1370#issuecomment-7146746361)、[2 回目](https://github.com/usaturn/agent-workspace/pull/1370#issuecomment-7145179828) |
| PR #1371 | 3 回目、`892c2c79f3bd` | `claude-fable-5-2`（claude-code）。「利用者の指示で上位のモデル」（利用者指定） | `completed`。3 種類、推奨 `fix_structure`、裁定 `adopt`。後段の確認も `completed`（推奨 `continue_current`、裁定 `partially_adopt`） | 記載なし（初回調査そのものが上位のモデル） | [3 回目](https://github.com/usaturn/agent-workspace/pull/1371#issuecomment-7146731120) |
| PR #1372 | 3 回目、`3b7c933f0629`（公開記録の数え方による。この回に tally の判定・初回調査の記載は無い） | 3 回目: 初回調査の記録なし。5 回目（対象 `5198182a`）: 「ループの tally が起動」した初回調査。`claude-opus-5-5`（`general-purpose`、新しい文脈）。既定 | 3 回目（条件成立の回）の調査の有無・状態は未確認。5 回目の調査は `failed`（照合は通ったが、最後の応答の `stop_reason` が `tool_use`）。裁定 `not_applicable` | 3 回目に、利用者の指示で Opus のサブエージェントが設計と修正の履歴を見直し、根本対策（`CaseState`）を決めた | [3 回目](https://github.com/usaturn/agent-workspace/pull/1372#issuecomment-7157915833)、[5 回目](https://github.com/usaturn/agent-workspace/pull/1372#issuecomment-7161743372) |
| PR #1383 | 3 回目、`dcc997aedeaf` | `claude-opus-5-5`（「司令塔と同じモデルの独立した担当」）。既定 | `completed`。2 種類（DC-1・DC-2）、推奨「構造を直す」、裁定「採用」。後段の確認（対象 `266cdbd70c87`）も `completed`、裁定「一部採用」。6 回目に追加の調査（`completed`、DC-3・DC-4、裁定「採用」） | 3 回目に、利用者の指示で上位のモデル（Fable 5.2）が設計と修正を見直した | [3 回目](https://github.com/usaturn/agent-workspace/pull/1383#issuecomment-7166405800)、[6 回目](https://github.com/usaturn/agent-workspace/pull/1383#issuecomment-7169726438) |
| PR #1396 | 3 回目、`7dedff557d54` | `claude-opus-5-5`（Claude Code の `general-purpose`、「現行の main の §2.2」＝この PR が置き換える前の担当）。既定 | `failed`（照合は通ったが、許可の一覧に無い `cut`・`sed` で監査の違反）。結果は採否の根拠に使っていない | 3 回目に、上位のモデル（`claude-fable-5-2`）が設計と修正を見直した。指示の由来（利用者か司令塔か）は記載が無く未確認 | [3 回目](https://github.com/usaturn/agent-workspace/pull/1396#issuecomment-7188870715) |

注:

- **PR #1362 の利用者の指示。** 3 回目の状況コメントに、利用者の指示（「次のレビュー結果で修正が必須と判定された場合…設計と修正を見直して問題を突き止めて根本解決をせよ。根本対策を建てたら、レビューループの上限をプラス3して続行せよ」）が引用されている。初回調査は tally の判定で起動しているが、利用者の指示が先にあった起動として区別する。
- **PR #1372 の 3 回目。** 公開記録の数え方では 3 回目で必須 Fix が 3 回連続しているが、この回の状況コメントに tally の判定も初回調査の記載も無い。この回に初回調査が起動したのか、起動したならどう終わったのかは、公開記録から読めない（未確認）。記録にあるのは、利用者の指示による設計の見直しと run の作り直しである。5 回目には tally が起動した初回調査の記録があるが、対象は別の HEAD で、その回の最終の採否に必須 Fix は無い（指摘は利用者の指示で Skip）。5 回目に起動した連続の数え方も、公開記録から読めない（未確認）。
- **PR #1396 の担当。** この起動の初回調査は、旧 main の担当（`general-purpose`）の失敗である。同じ状況コメントにある `f0aed172` での `initial`・`design_check` の実起動（`completed`）は、この PR が足す新しい担当の評価用の起動で、この起動の初回調査の結果ではない。新しい担当の実運用の結果は、この集計の範囲に 1 件も無い。

#### 3.3 使用版

helper と調査手順は親の main worktree のものが動くが、その SHA は公開記録に無い。PR の HEAD はレビューの対象で、使用版ではない。下の表は、各回の状況コメントの時刻（その回の採否が終わった時刻の目安）と、関係する変更のマージ時刻（UTC）を並べて分かる範囲である。親の main worktree がいつ更新されたかは公開記録に無いので、マージ時刻より後の回でも、その変更を含む版で動いたとは確定できない。**6 件とも、単一の版としては未確認**である。

関係する変更のマージ: #1284 / PR #1343（初回調査の起動）2026-11-24 00:40。#1285 / PR #1362（自動延長）11-24 19:41。#1286 / PR #1379（未マージの報告）11-25 12:14。#1395 / PR #1396（調査担当の置き換え）11-26 10:50。#1399 / [PR #1406](https://github.com/usaturn/agent-workspace/pull/1406)（調査前後の照合）11-26 14:22。

| 起動 | 回の時刻（UTC） | 分かる範囲 |
|---|---|---|
| PR #1362 | 11-24 14:36〜19:41 | #1284 のマージより後で、tally の判定の記載があるので、初回調査の起動を含む版。自動延長（この PR 自身）はマージ前で、含まない |
| PR #1370 | 11-24 20:40〜23:57 | tally の判定の記載があり、初回調査の起動を含む版。各回の時刻は自動延長のマージより後だが、含むかは未確認。調査担当は置き換え前 |
| PR #1371 | 11-24 20:23〜23:55 | 3 回目に初回調査、4 回目に tally の判定の記載があり、初回調査の起動を含む版。自動延長を含むかは未確認。調査担当は置き換え前 |
| PR #1372 | 11-25 06:08〜11:58 | 5 回目に tally が初回調査を起動しているので、少なくとも 5 回目は初回調査の起動を含む版。1〜4 回目に tally の記載が無い理由（版の違いか、記載の省略か）は未確認 |
| PR #1383 | 11-25 11:58〜17:35 | 各回に「初回調査の判定」の記載があり、初回調査の起動を含む版。途中で #1286 がマージされている。上限は 6 で、自動延長（既定の 3 を 5 にする）では生じない値である（5 章の注） |
| PR #1396 | 11-26 08:21〜10:50 | 初回調査の起動を含む版。調査担当は置き換え前（状況コメントに「現行の main の §2.2」とある）。#1399 の修正より前 |

### 4. 3 指標の集計

#### 4.1 調査結果または実施できなかった理由を記録した割合

| 起動 | 条件成立の回に、初回調査の結果または実施不能の理由を追えるか | 調査の完了 |
|---|---|---|
| PR #1362 | 追える（3 回目、`completed`） | 完了 |
| PR #1370 | 追える（3 回目、`failed` と理由） | 未完了 |
| PR #1371 | 追える（3 回目、`completed`） | 完了 |
| PR #1372 | **未確認**。3 回目（条件成立の回、`3b7c933f0629`）には調査の結果も実施しなかった理由も無い | 未確認（条件成立の回に対応する調査の記録が無い） |
| PR #1383 | 追える（3 回目、`completed`） | 完了 |
| PR #1396 | 追える（3 回目、`failed` と理由） | 未完了 |

- 分母（条件に当たると確認した起動）: 6
- 条件成立の回で追える起動（分子）: 5。未確認: 1（PR #1372）
- 条件成立の回の調査の状態: 完了 3（PR #1362・#1371・#1383）、未完了（`failed`）2（PR #1370・#1396）、未確認 1（PR #1372）
- 完了した 3 件のうち、既定の担当は 2 件（PR #1362・#1383）、利用者指定の担当は 1 件（PR #1371）。失敗した 2 件は、どちらも置き換え前の Claude Code の `general-purpose` の担当で、理由は終了理由の不一致と許可の一覧の外のコマンド（PR #1370）、許可の一覧の外のコマンド（PR #1396）である
- 上の件数とは別に、PR #1372 の 5 回目（対象 `5198182a`）に、tally が起動した初回調査の失敗（`failed`、最後の応答の `stop_reason` が `tool_use`。置き換え前の担当）が 1 件ある。条件成立の回（3 回目）の調査の結果とは記録されていないので、上の内訳には入れていない
- 追加の調査（PR #1383 の 6 回目）と後段の確認（PR #1362・#1371・#1383）は、上の件数に入れていない

#### 4.2 構造修正の後に、調査が挙げた種類の必須の指摘が再び出たレビュー回数

評価できるのは、初回調査が完了し、その調査に基づく構造修正を push して、後続のレビューを観測できた起動である。

| 起動 | 評価 | 構造修正 | 後続のレビューと種類の対応 | 再指摘のレビュー回数 |
|---|---|---|---|---|
| PR #1362（既定の担当。利用者の指示が先にある） | 評価できる | `583f7e47`（DC-1・DC-2・DC-3）、後続の修正 `750b4979` | [4 回目](https://github.com/usaturn/agent-workspace/pull/1362#issuecomment-7141802018): 必須 Fix 1 件（M-4。「`verify.sh full` の記録でも延長しない。3 サイクル目の司令塔の防御範囲の判断は誤りだった」）。状況コメントに種類の名前は書かれていないが、3 回目の記録が DC-2 を「登録した verify の文字列と argv を照合する」種類と定め、構造修正でその照合が受け付ける形を狭めており、M-4 は同じ照合が登録先の正式な検証（`verify.sh full`）を拒否したという指摘である。同じ照合の、守るべき入力を受け付けない誤りなので、DC-2 の再指摘と数えた。[5 回目](https://github.com/usaturn/agent-workspace/pull/1362#issuecomment-7142462754): 必須 Fix なし | **1 回**（種類別: DC-2 が 1、DC-1・DC-3 は 0）。構造修正が狭めすぎたことによる指摘で、構造修正の前の欠陥がそのまま残ったものではない |
| PR #1371（利用者指定の担当） | 評価できる | `5477b2ff`、後続の修正 `e655d914`・`24436623` | [4 回目](https://github.com/usaturn/agent-workspace/pull/1371#issuecomment-7147671420): 必須 Fix 1 件（M-1 の継続）。「初回調査の欠陥の種類『保存結果の受け取りの条件が分かれる』の同種」と記録されている。[5 回目](https://github.com/usaturn/agent-workspace/pull/1371#issuecomment-7147937179): 必須 Fix なし | **1 回**（種類別: 保存結果の受け取りの条件 1、ほかの 2 種類 0） |
| PR #1383（既定の担当） | 初回調査の種類は評価できる。後から足された種類は未評価 | `fbe9d406`（DC-1・DC-2）、後続の修正 `3f68645e`・`266cdbd7`・`49eb6900`。追加の調査の後の修正は `e221273de078`（DC-3・DC-4） | [4](https://github.com/usaturn/agent-workspace/pull/1383#issuecomment-7167318472)・[5](https://github.com/usaturn/agent-workspace/pull/1383#issuecomment-7168763599)・[6](https://github.com/usaturn/agent-workspace/pull/1383#issuecomment-7169726438) 回目のすべてに必須 Fix があるが、6 回目の記録は「初回調査の種類に当たらない必須の Fix が続いた」「DC-1・DC-2 は閉じている」とし、DC-3・DC-4 として追加で分類した | 初回調査の種類（DC-1・DC-2）: **0 回**（後続 3 回を観測）。後から足された種類（DC-3・DC-4）: **未評価**（`e221273de078` の後のレビューが、ループの中に無い） |
| PR #1370 | 未評価 | — | 初回調査が `failed`（調査未完了）。4 回目の必須 Fix を司令塔は「サイクル 3 の調査の材料にした欠陥の種類 (1) と同じ系統」と記録しているが、これは司令塔自身の分類で、完了した調査の種類ではない | 未評価 |
| PR #1372 | 未評価 | — | 条件成立の回（3 回目）の初回調査の有無・状態を確認できない。公開記録で確かめられる 3 回目の根本対策は設計の見直しに基づくもので、完了した初回調査に基づく構造修正は確かめられない | 未評価 |
| PR #1396 | 未評価 | — | 初回調査が `failed`（調査未完了）。3 回目の根本対策は設計の見直しに基づく | 未評価 |

- 評価できる起動: 3（PR #1362・#1371・#1383）。未評価: 3。内訳は、条件成立の回の初回調査が失敗した 2 件（PR #1370・#1396）と、条件成立の回の調査の有無・状態を確認できない 1 件（PR #1372）
- 既定の担当の経路: PR #1362 が 1 回、PR #1383 が 0 回。利用者指定の担当の経路: PR #1371 が 1 回
- **PR #1383 のループの外の経過（別枠）。** 6 回目で上限に達して未マージで終わった後、[調査・検討案](https://github.com/usaturn/agent-workspace/pull/1383#issuecomment-7170211224)に沿って、ループの外で[マージ前の独立レビュー](https://github.com/usaturn/agent-workspace/pull/1383#issuecomment-7171597240)を 1 回行い、マージしている。このレビューは通常のループの後続レビューではないので、DC-3・DC-4 の再指摘 0 回にも、自動収束の成功にも数えない。この起動は「初回調査と構造修正は働いたが、構造修正が変えた条件の追従漏れが 3 回続き、上限で未マージのまま終わった起動」として扱う

#### 4.3 自動調査・許可された自動延長のために、利用者へ追加の指示を求めた回数

見た記録は、Issue の実行記録の `stops`・`resumes`・`user_wait_minutes`・Task の内訳、短い状況コメント、PR の状況コメントの本文である。公開されていない会話は見ていない。利用者の指示があることだけでは数えていない。

| 起動 | 観測できた要求 | 要求が無かったことの確認 | 根拠・理由 |
|---|---|---|---|
| PR #1362 | 0 件 | 未確認 | [実行記録](https://github.com/usaturn/agent-workspace/issues/1285#issuecomment-7142478272): `stops` なし、`resumes` 0、`user_wait_minutes` 0。上限の変更（4 → 7）と根本解決は利用者があらかじめ指示したと状況コメントにあり、エージェントが求めた記録は無い |
| PR #1370 | 0 件 | 未確認 | [実行記録](https://github.com/usaturn/agent-workspace/issues/1074#issuecomment-7148022392): `stops` はホストの再起動による中断の 1 件だけ、`resumes` 0、`user_wait_minutes` 0 |
| PR #1371 | 0 件 | 未確認 | [実行記録](https://github.com/usaturn/agent-workspace/issues/1353#issuecomment-7147956855): `stops` なし、`resumes` 0、`user_wait_minutes` 0 |
| PR #1372 | 0 件 | 未確認 | [実行記録](https://github.com/usaturn/agent-workspace/issues/391#issuecomment-7161768288): `resumes` 1 で、「この会話の停止の報告（実行記録は未投稿）への回答『続行してください。』」とある。この停止が何を尋ねたものかは公開されていない。3 回目の設計の見直しと run の作り直し、5 回目の防御範囲の決定と「致命的なものでなければ、そのまま通してください」は利用者の指示と記録されているが、エージェントが求めたものかは読めない |
| PR #1383 | 0 件 | 未確認 | 実行記録が投稿されておらず（[短い状況コメント](https://github.com/usaturn/agent-workspace/issues/1355#issuecomment-7169764969)で代えてある）、`stops`・`resumes`・`user_wait_minutes` を読めない。状況コメントに要求の記載は無い |
| PR #1396 | 0 件 | 未確認 | [実行記録](https://github.com/usaturn/agent-workspace/issues/1395#issuecomment-7189936302): `stops` なし、`resumes` 0、`user_wait_minutes` 0 |

- 観測できた要求: 0 件。要求が無かったと確認できた起動: 0。未確認: 6
- 実行記録の `user_wait_minutes` は待ち時間、`stops`・`resumes` は停止と再開の記録で、エージェントが指示を求めたかを記録する欄ではない。PR #1372 の実行記録は、会話の中の停止の報告に利用者が答えているのに `user_wait_minutes` が 0 で、これらの欄から要求の有無は決められない。要求の有無を確かめられるのは会話だけで、公開されていない
- 導入前の「利用者が上限の延長・調査・進め方を指示した回数 5 回」（親の基準値）は、利用者が指示した回数で、エージェントが求めた回数ではない。定義が違うので、削減率は算出しない
- 参考（指標の値ではない）: 6 件のうち 5 件に、調査・設計の見直し・上限・防御範囲についての利用者の指示の記録がある（PR #1362・#1370・#1371・#1372・#1383）。PR #1396 は設計の見直しの指示の由来が未確認である

### 5. 親の目標への当てはめ

基準は親 #1281 の「目標値と評価方法」（2026-11-28 に取得）である。対象の候補の採否がすべて決まり、評価できる起動のすべてで目標を満たせば「達成」、確認できた値だけで目標を満たさないことが確定すれば「未達」、どちらも確定できなければ「判定不能」とした。

| 親の指標 | 目標 | 当てはめ | 分母・評価可能・未確認 | 根拠 |
|---|---|---|---|---|
| 調査条件に当たった起動で、調査結果または実施できなかった理由を記録した割合 | 100% | **判定不能** | 分母 6。条件成立の回で追える 5、未確認 1。条件成立の回の調査は完了 3、未完了 2、未確認 1 | 確認できたのは 5/6（83%）。PR #1372 は、条件成立の回（3 回目）に対応する調査の結果・実施できなかった理由を裏づける記録が無い。5 回目の別の HEAD の失敗の記録は、3 回目の調査の結果とは記録されていないので代わりにしていない。公開されていない記録にあれば 6/6、無ければ 5/6 で、どちらとも確定できない（4.1） |
| 構造修正の後に、調査が挙げた種類の必須の指摘が再び出たレビュー回数 | 評価可能な 1 起動あたり 0 | **未達** | 評価可能 3、未評価 3。評価可能のうち 1 回が 2 件、0 回が 1 件（後から足された種類は未評価） | PR #1362 と PR #1371 で、初回調査が挙げた種類の必須 Fix が構造修正の次の回に 1 回ずつ出ている（4.2）。既定の担当の経路（PR #1362 が 1 回、PR #1383 が 0 回）に限っても未達である。PR #1362 の 1 回は、構造修正が照合を狭めすぎたことによる指摘である |
| 自動調査・許可された自動延長のために、利用者へ追加指示を求めた回数 | 0 | **判定不能** | 分母 6。要求が無かったと確認できた起動 0、未確認 6 | 公開記録で観測できた要求は 0 件だが、要求が無かったことを確かめられる記録（会話）はどの起動も公開されていない（4.3） |

注:

- **自動延長。** 対象の 6 件に、許可された自動延長（`--max-cycles` を省略した起動の上限を、構造修正を確認できたときに 1 回だけ 3 から 5 に延ばす。同じディレクトリの `cycle-extension.md`）を適用したと公開記録で確かめられる起動は無い。PR #1362 の上限の変更（4 → 7）は利用者の指示によるもので、自動延長の実装（この PR 自身）のマージより前である。PR #1383 の上限は 6 で、この仕組みでは生じない値である（6 に決まった経緯は公開記録に無い）。自動延長が実運用で働いた記録は無く、この集計では評価していない。
- **範囲。** この当てはめは、1 章の範囲で見つけた 6 件についての値である。PR に何も残さなかった単独のループがあれば入っていない。
- 隔離した評価（`summary.md` の 346 件、新しい担当の接続の確認）は、どの分母にも入れていない。

### 6. 申し送り

集計で分かった点と、記録から読めなかった項目である。仕組みの手直しはこの Issue の範囲ではない。

1. **新しい調査担当の実運用の結果が 1 件も無い。** 記録にある初回調査の失敗 3 件（条件成立の回の 2 件と、PR #1372 の 5 回目の別の HEAD の 1 件）は、すべて置き換え前の `general-purpose` の担当の、終了理由と許可の一覧に関する失敗である。#1395 / PR #1396 と #1399 / PR #1406 のマージ（2026-11-26）より後に、条件に当たった起動は集計基準時刻までに無い。置き換えの効果は、次に条件に当たる起動で初めて測れる。
2. **PR #1372 の 3 回目（条件成立の回）の初回調査の有無・状態が、公開記録から読めない。** 記録率の判定不能の原因である。親の main worktree の当時のループの記録（run `9dc6190a` の tally の記録）が残っていれば、起動したか、起動しなかったならその理由（版・数え方・手順の省略のどれか）を確かめられる。
3. **構造修正の後の必須 Fix と、調査が挙げた種類の対応が、状況コメントに書かれない回がある。** PR #1362 の 4 回目は種類の名前が書かれておらず、3 回目の種類の定義と指摘の内容を突き合わせて分類した（4.2）。PR #1371 の 4 回目と PR #1383 の 6 回目は対応が書かれていて、そのまま照合できた。
4. **構造修正そのものが次の必須 Fix を生んだ例がある。** PR #1362 の再指摘は、構造修正が照合を狭めすぎて正式な検証の形を拒否したものである。調査が挙げた種類の再指摘として数えたが、元の欠陥の取りこぼしとは性質が違う。
5. **helper・調査手順の実行時の版が公開記録に無い。** 6 件とも、単一の版としては未確認である。状況コメントか実行記録に、ループを動かした親の main worktree の SHA が残れば、旧版と新版を記録だけで分けられる。
6. **追加指示の要求は、公開記録からは測れない。** 実行記録に、エージェントが利用者へ指示を求めたかを記録する欄が無い。6 件とも未確認になった原因である。PR #1383 は実行記録そのものが投稿されておらず（上限で未マージに終わり、短い状況コメントだけが残っている）、上限が 6 に決まった経緯も読めない。
7. **構造修正が変えた条件の追従漏れ。** PR #1383 では、初回調査の種類（DC-1・DC-2）は閉じたが、構造修正が変えた条件を述べる箇所（拒否の分類、次の操作の案内、手順書）の追従漏れが 3 回続き、追加の調査で DC-3・DC-4 に分類された。「調査が挙げた種類の再指摘は 0 回」でも収束しなかった例で、親の 2 番目の指標だけでは捉えられない。この経緯は #1387（[PR #1397](https://github.com/usaturn/agent-workspace/pull/1397)）の契機として既に扱われている。
8. **利用者の指示の多さ。** 6 件のうち 5 件に、調査・設計の見直し・上限・防御範囲についての利用者の指示の記録がある。エージェントが求めた要求は公開記録に 1 件も観測できていないが、「利用者が気づいて指示する」状態が減ったかは、この指標では測れていない。
