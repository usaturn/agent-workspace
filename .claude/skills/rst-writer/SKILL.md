---
name: rst-writer
description: ".rst ファイルを作成する際に必須のスキル。「ドキュメントを作成」などのタスクで使用。このスキルを読み込まずに .rst ファイルを作成することは禁止"
---

# ドキュメント作成スキル

## ワークフロー

1. ドキュメントの種類を判断する
2. 種類に応じたテンプレートを `assets/` から読み込む
3. `references/rst-style-guide.md` の記述ルールを読み込む
4. テンプレートに従い配置場所の指定がなかった場合 `docs_draft/` 直下に .rst ファイルを作成する。
   本文に専門用語が登場するたび `:term:`用語`` でマークする
   （全出現箇所が対象。コードブロック・mermaid・リテラルブロック・見出しは除く。
   詳細は `references/rst-style-guide.md` セクション 10）
5. ステップ 4 でマークした専門用語を `docs/glossary.rst` と突き合わせ、
   未定義の用語だけ定義を追記する（別名を含め既出ならスキップし、本文のマークのみ行う）。
   追記対象はこのドキュメントでマークした語だけであり、本文に出てこない語や
   他の `docs/*.rst` の用語を先回りで定義してはならない。
   用語集の正本は `docs/glossary.rst` であり、これは「成果物は `docs_draft/` に作る」という
   原則の明示的な例外である（詳細は `references/rst-style-guide.md` セクション 10）
6. 作成・編集したファイルに対して RST 静的検査を順次実行し、違反があれば自動修正する。
   ステップ 5 で `docs/glossary.rst` を編集した場合はそのファイルにも同じ検査を実行する。
   インライン修正でタイトル表示幅が変化しうるため、必ずこの順序で実行する ::

    uv run python scripts/check_rst_literal_spacing.py --fix <対象ファイル>
    uv run python scripts/check_rst_strong_emphasis_spacing.py --fix <対象ファイル>
    uv run python scripts/fix_rst_inline_markup.py <対象ファイル>
    uv run python scripts/check_rst_role_visible_spacing.py --fix <対象ファイル>
    uv run python scripts/check_rst_role_spacing.py --fix <対象ファイル>
    uv run python scripts/check_rst_section_underline.py --fix --backup-suffix .bak <対象ファイル>

   各スクリプトの役割は次のとおりである。

   - ``check_rst_literal_spacing.py``: インラインリテラル ``` ``...`` ``` 前後の半角スペース
     不足を検出し ``--fix`` で補う。
   - ``check_rst_strong_emphasis_spacing.py``: 強調表示 ``**...**`` 前後の半角スペース不足を
     検出し ``--fix`` で補う。単一アスタリスク ``*...*`` は対象外。
   - ``fix_rst_inline_markup.py``: 全インラインマークアップの **終端（閉じ側）** の壊れ
     （閉じバッククォート直後に全角開き括弧・漢字・英数字が続く等）を ``\ ``（出力されない
     null エスケープ）で修正する。参照サフィックス ``` `name`_ ``` や内部ターゲットも扱う。
     **``--fix`` フラグは持たず既定で修正**し、``--check`` で検査のみ行う。**開始側は非対応**。
   - ``check_rst_role_visible_spacing.py``: **role 参照（ ``:term:`` 等）の前後に可視の半角スペース**
     を必ず入れる（可読性のためのスタイル規約）。隣接が半角スペースまたは ``\`` 以外なら挿入対象で、
     CJK 閉じ記号（ ``。、）」』】`` ）・中黒・かな漢字・全角括弧も対象。既定は検査のみ、**``--fix`` で修正**。
     既存の ``\ `` 隣接は現状維持する。可視スペースは docutils 認識も満たすため、必ず
     ``check_rst_role_spacing.py`` より **前** に実行し ``\ `` と二重化させない。
   - ``check_rst_role_spacing.py``: **role 参照（ ``:term:`` 等）の開始側・終了側の両方** の
     境界崩れ（ ``` ）:term:`SCIM` ``` のように全角閉じ括弧の直後へ role が続く等）を docutils
     厳密準拠で検出する。インラインリテラル ``` ``...`` ``` 内の role 風テキストは除外する。
     既定は検査のみ、**``--fix`` で修正**する。報告された ``）:term:`` 前側の崩れはこれでのみ
     検出できる。``check_rst_role_visible_spacing.py`` が先に可視スペースを入れた箇所は docutils
     認識を満たすため、ここでは ``\ `` を追加しない（二重化しない）。
   - 後二者（ ``fix_rst_inline_markup.py`` と ``check_rst_role_spacing.py`` ）は role の閉じ側で
     扱いが一部重複するが、いずれも ``\ `` 挿入で冪等のため併用して問題ない。
   - ``check_rst_section_underline.py`` はリテラル等の修正でタイトル表示幅が変わりうるため
     **必ず最後** に実行する。``--backup-suffix .bak`` により書き換え前ファイルが
     ``<対象ファイル>.bak`` として同ディレクトリに残る（ ``docs_draft/`` および ``*.bak*`` は
     ``.gitignore`` 済のため git 上の影響なし、必要に応じて確認後に削除可）

## ドキュメントの種類と選択基準

### 手順書（procedure）

コマンドを実行して何かを構築/変更/復元する手順を記述する場合に選択する

→ `assets/template-procedure.rst` を読み込む

### 解説書（explanation）

概念やアーキテクチャを説明するドキュメントを作成する場合に選択する

→ `assets/template-explanation.rst` を読み込む

### 運用手順（operational）

短い確認/操作手順を記述する場合に選択する。手順書の簡易版である

→ `assets/template-procedure.rst` を読み込む（前提条件・手順の流れセクションは省略可）

## 主要ルール（要約）

詳細は `references/rst-style-guide.md` を参照すること。以下は特に重要な項目である

- 日本語・である調で出力する
- 一文の読点「、」は **最大3つ** 。4つ以上の読点列挙は必ずリストへ分解する。項目が単語や短い語句なら `-` の箇条書き、各項目に説明が伴うならフィールドリスト（`:項目: 説明`）を使う。節の接続で読点が増える場合は文を複数に分割する（詳細は `references/rst-style-guide.md` セクション3「読点（、）の数」）
- 改行は句点「。」の直後だけに入れ、文の途中を桁数で折り返さない。フィールドリスト（`:項目名: 本文`）の本文が複数行になる場合は継続行の字下げを混在させず本文開始カラムに揃える（揃えが冗長なら項目名行を空にして次行から一定字下げ）。混在は `unexpected unindent` 警告で描画が崩れる（詳細は `references/rst-style-guide.md` セクション3「句点と改行」・セクション6「フィールドリスト」）
- **新規作成は** `docs/` 配下ではなく `docs_draft/` 配下に作成する。ただし呼び出し元から既存ファイル（`docs/` 配下を含む）への追記・修正を明示的に指示された編集モードでは、その指定された既存ファイルに書く
- 先頭にリファレンスラベル (`.. _name:`) を付与する
- タイトルはオーバーライン + アンダーライン (`=` 上下)
- 必ず「概要」セクションから始める
- 必ず最後の行に単独で「以上」と記述する
- zsh, bash, json, yaml のコードブロックは `::` を使用する（`.. code-block::` は python のみ）
- ドキュメント間・セクション間の参照は `:doc:` ではなく `:ref:`（ラベル参照）を使う。他ドキュメントの特定セクションを参照する場合は、先頭ラベルに文字列を添えるのではなく、対象セクションにラベルを付けて直接 `:ref:` で指す（詳細は `references/rst-style-guide.md` セクション 7）
- 専門用語は `:term:`用語`` でマークし、`docs/glossary.rst` に定義する（別名を含め既出なら追記不要）。マークした用語に解決先の定義をそろえることで将来のビルド警告を防ぐ（詳細は `references/rst-style-guide.md` セクション 10）
- 標準シェルは `zsh` である。 `bash` はツールのインストールや bash スクリプトの実行など限定的にしか使用しない
- 図は `.. mermaid::` ディレクティブを使用する（Sphinx 拡張は sphinx-oceanid だが、ディレクティブ名は `.. mermaid::` である。 `.. oceanid::` ではない）。用途に応じて図表タイプを使い分ける（詳細は `references/rst-style-guide.md` セクション 9 を参照）

## 禁止事項

- Sphinx build（make html）は不要
- 「本ドキュメントでは」などの自明である記述をしない
- 特別に指示されない限り GUI の手順は不要
- `docs_draft/` 配下の既存ドキュメントを参考として読み込んではいけない（作成中・廃棄済みのドキュメントが混在しているため）。ユーザから明示的に指示された場合のみ読み込む。**編集モードで追記・修正の対象として指定されたファイルは、この例外として Read してよい（追記・修正には対象の既存内容の把握が必須）**
