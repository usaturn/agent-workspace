# 上流の branch を base に指定したとき

`issue-to-pr` の [SKILL.md](../SKILL.md)（以下、本体）の 2 章の 5「上流の branch を base に指定したとき」の詳細である。`--base upstream:<branch>` の run だけが使う。読む時点は、本体の同じ箇条の案内に従う。

- この文書の「この章」は、本体の 2 章を指す。
- 「N 章」「N 章の M」や節名は、断りが無ければ本体の章・節・手順を指す。指した節に分割先の案内があれば、その案内に従って読む。

   - **上流の branch を base に指定したとき:** 以下は `--base upstream:<branch>` の run だけに適用し、1 章の「`--merge`」、この章の「`main` 以外の base と `--merge`」、5 章の CI green の確認と「実行記録の投稿」の 4 より優先する。
     - **対象:** `projects.toml` に `upstream` を宣言した登録先の一般 Issue だけ。ボードの子では使えず、`resolve_issue.py` が実行記録の準備・claim より前に拒否する。
     - **fetch:** 2 章の 4・4 章の「base の解決（一般 Issue）」・3 章の 1 では、`origin` の fetch に続けて次のコマンドで上流を取得し、成功してから後続の `survey`・`resolve`・`check` に進む。

       ```bash
       git -C "$TARGET_ROOT" fetch --no-tags --prune --refmap= upstream '+refs/heads/*:refs/remotes/upstream/*'
       ```

     - **`BASE`:** `resolve` の出力と `base.json` の `branch` を使う。5 章の `pr-check`・`pr-create` の `--base` にはこの値をそのまま渡す。次の 2 か所だけ読み替える。
       - 4 章の `resume_check.py` の `--base` には、`BASE` ではなく `upstream:<branch>`（`base.json` の `remote` と `branch` を `:` でつないだ値）を渡す。
       - 3 章の連鎖で引き継いだときの報告と差の確認では、`origin/$BASE` を `upstream/<branch>` と読む。
     - **`--merge`:** branch 名（`upstream:main` を含む）によらず、`--merge`・レビュー修正ループ・`finalize.py`・Issue の close を適用しない。`--merge` が指定されていれば、適用しない理由を利用者に伝えて続ける。最後の全体レビュー（4 章の 8）は行う。
     - **push:** `origin`（fork）の feature branch にだけ push する。上流には push せず、fork の `main` も書き換えない。push 前の `pr-check` は `--repo <上流> --head-repo "$REPO" --base-info "$BASE_INFO"` とし、`--base`・`--checkout` は 5 章のとおり渡す。`<上流>` は `base.json` の `repository`（`owner/repo`）、`REPO` は Issue がある fork の `owner/repo` とする。
     - **秘密検査:** 5 章の手順で、`base.json` の `remote`・`branch`（`upstream`・`<branch>`）を渡し、上流の base から HEAD までを対象にする。上流の base に `.gitleaks.toml` が無い場合は `repository-ownership` の「上流を宣言した登録先」に従う。
     - **PR の作成:** `pr-create --repo <上流> --head-repo "$REPO" --base-info "$BASE_INFO"` を使う。`--base`・`--head` などは 5 章のとおり。
     - **PR 本文:** 上流の CONTRIBUTING・PR テンプレートがあれば従い、上流の読者に目的・設計・検証が伝わるように書く。ワークスペースの PR 書式（`pr-authoring`）や 5 章の必須項目は適用しない。非公開の Spec・Plan のパス、fork の Issue を指す `#N`、`Closes` など Issue を閉じる語は書かず、ラベルも付けない。fork の Issue との対応は、その Issue に投稿する実行記録に残す。
     - **終端:** PR の作成後は `ci_required` によらず上流の CI を待たずに、fork の Issue へ `pr_created` で実行記録を投稿する。`pr` には上流の PR の URL を書く。最終報告でその URL を伝えて終え、`/pr-review-fix-loop`（Pi は `/skill:pr-review-fix-loop`）は案内しない。
