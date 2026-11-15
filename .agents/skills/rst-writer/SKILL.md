---
name: rst-writer
description: 単一の reStructuredText（.rst）文書を作成・編集するときに使う。手順書・解説・短い運用ガイドも対象に含む。MaatLog・OSS Python Extension の profile による作成・編集に加え、ワークスペース（agent-workspace）の既存・新規 RST は profile を使わない最小編集モードで扱う。文書群全体の構成ではなく、単一の RST ページの作成・追記・修正が対象。
---

# RST の作成・編集

単一ページを、入力仕様と選択した profile に従って書く。profile を使わない場合は、[profile 適用外の最小編集モード](references/profile-interface.md#profile-適用外の最小編集モード)に従う。
`profile` 省略時は、変更先を repository-ownership の route check で調べ、workspace なら最小編集モード、project なら対象プロジェクト（依頼で示されたプロジェクト、または `target_path` の登録先）の `.agents/projects/<name>.md` の「rst-writer の profile」が指定する profile（MaatLog は `maatlog` の3種）を使う。明示 `profile=oss-python-extension` のときだけ OSS Python Extension の14種を利用する。
利用可能な組み合わせと実在する template の定義元は [文書種別表](references/document-types.md) である。

## 入力を確認する

最初に [profile-interface.md](references/profile-interface.md) と [document-types.md](references/document-types.md) を読む。
`profile` / `document_type` / `target_path` / `language`、任意の `audience` / `package_name` を受け取る。
自然言語依頼も同じ仕様で整理し、明示値を推論・既定値より優先する。

入力仕様の順に、明示値の整合、必要情報、profile の利用可能性、root と変更対象、必要なリソースを確認する。
**最初に明示値を検査する。** `profile=''`、空白だけ、`null` は「省略」ではない。`document_type=procedure` や MaatLog の依頼文が同時にあっても `maatlog` を選ばず、必要な値を確認してここで停止する。`document_type` / `target_path` / `language` の明示空値も同じである。停止時は root 確認・リソース読込・生成・用語集更新・lint/build を行わない。
`profile` が**指定されていない場合だけ**、変更先を route check で調べ、workspace なら[最小編集モード](references/profile-interface.md#profile-適用外の最小編集モード)に従う。workspace 以外は対象プロジェクトの `.agents/projects/<name>.md` の「rst-writer の profile」を使い、対象プロジェクトが決まらない、またはその節が無い場合は、確認して停止する。未知値も省略扱いしない。
OSS の `document_type` は必須の明示値であり、`target_path` のファイル名・既存ページ・docs 内のページ名から推定しない。依頼に明示がなければ不足として停止する。
[入力仕様](references/profile-interface.md) に残る「OSS は #393 の統合待ち」「未接続」は統合前の記述であり、確認順 3 のその理由による停止と「リソースの参照先」の OSS 読み込み・生成禁止は適用しない。
現在の利用可能性は文書種別表に従い、それ以外の入力名・必須値・停止条件・root の確認順は入力仕様に従う。
不足・不整合・未知値・リソースの欠落では、具体的な問題と必要な次の入力を返し、文書生成・用語集更新・lint を行わない。

## 利用可能なリソースを読む

入力、root・所属先、対象 project の設定、必要なリソースを確認してから、次の順に読む。

1. [共通 RST guide](references/rst-core-style-guide.md): ページ・節ラベル、構造、参照、表・リスト、インライン記法、`language` に応じた段階の静的検査
2. 選択した [MaatLog profile](references/profiles/maatlog.md) または [OSS Python Extension profile](references/profiles/oss-python-extension.md): 出力先、文体、用語集、検査・build の方針
3. OSS の場合だけ [Sphinx semantic markup](references/sphinx-semantic-markup.md): 有効な role/directive の選択と fallback
4. [文書種別表](references/document-types.md) が選択した profile と document_type に対応づける template

最小編集モードでは 1 の共通 RST guide だけを読み、2〜4 の profile・semantic markup・template は読まない。

MaatLog の `procedure` と `operational` は手順書 template、`explanation` は解説書 template を使う。
OSS の `landing-page` は `assets/oss-python-extension/template-index.rst` を使うが `index` は document_type の別名ではない。
両 profile の `explanation` は別の template を使い、他 profile のリソースで代用しない。
既存編集では指定ファイルを読み、その内容を保持して依頼の変更を加える。

## 作成・編集と検査

作業・lint/build の前に、選択した各 root が Git 管理下か確認する。
Git 管理下の root では `git status --porcelain --ignored` を確認し、
未追跡・ignored を含む対象外の既存ファイル（`uv.lock`、`.bak`、build 出力など）の有無と作業前の状態を記録する。
Git 管理外の root では `git status` に頼らず、予定する作成・lint・build が触れる
対象パス、backup 出力先、build 出力先、`uv.lock` などについて、ディレクトリ内も含めて
既存ファイルの一覧と作業前の状態を記録する。
未追跡・ignored ディレクトリの中も確認し、予定するコマンドで既存ファイルの内容が変わり得る場合は元の内容も控える。
作業前の状態を確認・記録できない場合は実行前に停止し、未検証として報告する。
最小編集モードでも作業前の記録と最終差分の確認は行う。用語集の照合・更新と lint/build は行わず、「未実行（profile 適用外で lint project が無い）」と理由を報告する。

1. 確定した言語・種別・対象パスに従って作成または編集する。
   MaatLog の新規・出力先省略時の draft は選択した **親 checkout** の `docs_draft/`、明示された既存アプリ文書は選択した **プロジェクトの checkout** に置く。
   OSS は指定 `target_path` の1ファイルだけを変更し、toctree・設定・依存・glossary を便乗編集しない。
2. MaatLog では本文の全出現の専門用語をマークし、選択した **公開 checkout** の既存 `docs/glossary.rst` と照合する。
   今回本文で使った未定義語だけ既存用語集へ追記する。OSS にはこの副作用を持ち込まない。
3. 選択した lint project で対象 RST に、共通 guide が `language` に応じて定める検査を順番どおり実行する。
   MaatLog は公開 checkout を uv project に指定し、今回用語集を編集した場合だけ用語集も検査する。
   OSS は profile の確認順で linter の提供元を確定し、得られなければ借用せず lint 未検証と報告する。
   実行前に `uv run` の lock 更新や lint の backup 出力先を確認する。作業前から存在した `.bak` や
   その他の対象外ファイルを上書きするおそれがあれば上書き前に停止し、安全に実行できなければ未検証として報告する。
   今回の作業で作った `.bak` は作業前の記録と区別し、必要なら lint の再実行時に上書きしてよい。
4. OSS は対象 project の既存 docs build を優先し、警告を失敗として扱う strict diagnostics で実行する。
   既存 wrapper がなければ確認済み環境で `sphinx-build -n -W --keep-going` を候補とする。
   作業前から存在した再生成可能な build 出力（既存 wrapper が生成する HTML など）や今回生成した出力だけなら、build を実行・再実行してよい。
   生成物以外の既存ファイルを上書き・削除するおそれがある場合や、生成物か確認できない場合は、実行前に停止して未検証と報告する。
   対象 RST を修正したら影響した検査と build を再実行し、失敗や未実行を成功に置き換えない。
   MaatLog の通常執筆には OSS の Sphinx build 要件を適用しない。
5. 最終差分と終了値を確認し、対象パス、変更ファイル、実行したコマンド・結果、警告と未検証項目を報告する。
   差分が残ってよいのは対象パスと MaatLog の用語集だけである。ただし、確認済みの build 出力先にある
   作業前から存在した再生成可能な build 出力の上書きは例外とし、上書きした build 出力を報告して削除しない。
   `.bak` や今回の lint/build 生成物を掃除する場合も、それ以外の作業前から存在したファイルは削除・変更しない。
   削除・変更してよいかは git の tracked/untracked ではなく作業前の記録と照合して判断する。
   対象外の差分を見つけたら元の状態へ戻し、戻せない・戻さなかった分は経緯とともに報告する。
   選択した root・cwd・lint project と OSS の build cwd・コマンドの採用理由を記録する。

## 取り違えやすい点

| 状況 | 判断 |
|---|---|
| 親 cwd から呼び出された | draft の親 root と用語集・lint の公開 root を分けて確認する |
| 出力先や言語が明示された | profile の既定値で置換しない |
| OSS を明示された | 入力仕様の必須値と対象 project の条件を確認し、OSS profile と対応 template を使う |
| workspace の RST で profile が省略された | route check が `kind=workspace` なら[最小編集モード](references/profile-interface.md#profile-適用外の最小編集モード)で扱い、project の規則ファイルを探さない。`kind=project` ならその規則ファイルに従う |
| lint の backup や lint/build が作った物を掃除する | 作業前の記録と照合し、今回の作業が新たに作った物だけを消す。作業前からの再生成可能な build 出力は上書きを報告して削除せず、その他の既存ファイルは untracked でも削除・変更しない |
| 旧 guide を指定された | [移行案内](references/rst-style-guide.md) から共通 guide と MaatLog profile を読む |
