---
name: rag-repo-create
description: 書籍の画像ディレクトリとシステム名を渡して、TRPG の RAG 用リポジトリを新しく用意する依頼に使う（「この画像から RAG 用のリポジトリを作って」「/rag-repo-create 画像ディレクトリ システム名」）。途中で止まった依頼の再開にも使う。画像の無いリポジトリの作成（repo-create）、作成済みのリポジトリの登録だけ（repo-register）、頁の OCR・転記には使わない。
---

# 画像から RAG 用リポジトリを用意する

`/rag-repo-create <画像ディレクトリ> <システム名> [リポジトリ名]`

1 回の依頼で、非公開リポジトリの作成、ワークスペースへの登録、画像の台帳と差し替え依頼の一覧の作成、報告まで進める。

## 守ること

- **公開を指定されたら、何も作らずに断る。** 画像の調査、台帳、作成用の入力も作らない。書籍の校正データを置くので非公開に固定していることと、非公開でよければ同じ指定で頼めることを伝えて終える。`private` に読み替えて進めない。
- **質問は 1 回だけ。** システムの英字名を画像から決められないときに限る。リポジトリ名の確認、分からない版・刷・頁、画像の不足は尋ねずに、下の規則で決めて報告に書く。読み込んだ `repo-create`・`repo-register` が尋ねるよう定める場面でも同じ。
- **台帳と一覧は `books.py` が作る。** 手で書かない。形式と置き場所を変えない。リポジトリに commit しない。
- **渡されていない頁は、差し替え依頼に載せない。** `books.toml` と報告に示す。
- **書名、書籍の内容、画像の場所を公開の場所に書かない。** 登録の PR、ワークスペースの Issue・PR・commit が当たる。

## 手順

画像を調べるコマンドと判断は [references/book-images.md](references/book-images.md) にある。初めに最後まで読む。`PARENT`・`images`・`books` と `$REQUEST`・`$SURVEY`・`$BOOKS` は、そこで定めたもの。

1. **指定を確かめる。** 公開の指定なら断る。リポジトリ名を渡されていて `[a-z0-9][a-z0-9-]*` に合わなければ、登録名に使えないことを伝えて止まる（変換も質問もしない）。`usaturn/<名前>` なら名前の部分を使う。ほかの owner なら断る。
2. **記録を開く。** `books start` を、名前を付けずに実行する（渡された名前は手順 4 で記録する）。`repo_name`・`work_dir` が入っていれば、前回の続きである。値を選び直さず、下の「再開」に従う。
3. **画像を調べ、書籍を特定する。** `book-images.md` の 2〜4。止まる条件に当たったら、示されたファイルを伝えて終える。
4. **名前を決める。** `repo_name` が記録済みで、名前を渡されていないか同じ名前なら、それを使って手順 5 へ進む（次の 1〜4 を行うと、自分が作ったリポジトリを重複と取り違える）。それ以外は、渡された名前、無ければ `<システムの英字名>-knowledge-base` にして、1〜4 を行う。英字名は、書籍に印刷された英字の表記やロゴから決め、英小文字・数字・ハイフンで書く。英字の表記が無く、決まった読み方も分からないときだけ尋ねる。
   1. `uv run --project "$PARENT/tools/devenv" --locked python -m tools.workspace --registry "$PARENT/projects.toml" list` の `name`・`repo` と重ならないことを確かめる。
   2. `gh api "repos/usaturn/<名前>"` が 404 で失敗することを確かめる。ほかの理由の失敗なら止まる。
   3. どちらかで使われていれば、止まって伝える。別の名前を 3 つ目の引数に渡せば続けられる。
   4. `books start … --repo-name <名前>` で記録する。作成を試した後に違う名前を渡されたときは、ここで断られるので、理由を伝えて止まる。
5. **作業領域を用意する。** [repo-create](../repo-create/SKILL.md) の「作業領域を選ぶ」の 1 で、同じ名前の記録を探す。記録済みの `work_dir` にあるもの（前回の続き）だけなら、その作業領域を使う。ほかの場所にあれば、別の依頼で作ったリポジトリなので止まる。見つからず `work_dir` も未記録なら、`agent_tmp.py mkdir repo-create` で作り、`books start … --work-dir <作業領域>` で記録する。
6. **作成する。** `books prepare` で `<作業領域>/trpg-rag.json` を書き、`repo-create` の手順で `--name <名前> --visibility private --kind trpg-rag --work-dir <作業領域>` を実行する。登録名は名前と同じものを使う。`stage: "generate"` で止まり、`trpg-rag-error.txt` が入力の誤りを示したら、`repo-create` の説明と違い、`trpg-rag.json` を直接直さない。元の `books.json` を直し、`books prepare` からやり直す。
7. **登録する。** 続けて [repo-register](../repo-register/SKILL.md) に引き継ぎ、clone の確認まで進める。`--project-name`・`--release` は付けない。
8. **台帳を作る。** `books ledger` を、clone の `books.toml` と `$PARENT/tmp/trpg-rag/<登録名>` で実行する。
9. **報告する。**

## 再開

同じ画像ディレクトリとシステム名で頼まれたら、終わった段階を飛ばして続ける。画像は毎回、`book-images.md` の 2〜4 で調べ直す。

| `<作業領域>/state.json` | 続け方 |
|---|---|
| 無い、または `commit` が `null` | 手順 3 から。名前と作業領域は記録のものを使う |
| `commit` がある | `trpg-rag.json` を作り直さない。`books check` に `--books-toml <作業領域>/repo/books.toml` を付けて通してから、同じ引数で手順 6 の `repo-create` を続ける |
| `completed_at` がある | 同じ `check` を通してから、手順 7。`register.json` の `completed_at` もあれば、`--books-toml` を clone のものにして手順 8 |

- `commit` の後に `books.json` で変えてよいのは、`seen` と `missing_on_paper` だけである。`check`・`ledger` が、そこを直せば通る理由（「未確認です」など）で止まったら、`book-images.md` の 4 に従って直し、やり直す。ほかの理由（書籍の混在、フォルダの増減、`id`・`title` の不一致など）なら、入力・commit・記録を書き換えずに、理由を伝えて止まる。
- 記録と違う名前を 3 つ目の引数で渡されたら、表によらず手順 3 から行う。作成を試す前（`state.json` が無いか `create` が `null`）なら、手順 4 で記録し直せる。作業領域も新しく作るので、手順 6 は `books prepare` から行う。

## 報告

次の順に書く。2〜6 は、断りが無ければ `books ledger` の出力を使う。

1. リポジトリの URL（非公開）と、登録名・clone・登録の PR
2. 書籍の一覧: 書名、ID、版・刷（clone の `books.toml` の値）、画像の枚数
3. 渡されていない頁: 頁と根拠。`printed` は「紙面で確かめた」、`file_names` は「ファイル名の番号から推定した」、`unknown` は「不明」。示す頁が無ければ、`file_names` は「見つからなかった」とする（`unknown` は「不明」のまま）。`undecided_gaps` と `missing_other_pages` があれば添える
4. 差し替えを依頼したい画像: ファイル（`broken`）と理由（`replacements.jsonl` の `problem`）。無ければ「無し」
5. 気付いた点: 画像として扱わなかったファイル、空のフォルダ、同じ内容の画像、番号の重複、`changed`・`removed`（あるものだけ）
6. 台帳と差し替え依頼の一覧の場所
7. 次の操作: 差し替えの画像と足りない頁は、後から渡せる。足りない頁を画像ディレクトリに足して同じ指定で頼めば、台帳に行が増える。`books.toml` の更新と、壊れた画像の差し替えの受け入れ、頁の取り込みは、このスキルでは行わない

途中で止まったときは、止まった段階と理由、作成済みかどうか、記録の場所（`$REQUEST`・作業領域）、同じ指定で再開できることを伝える。
