# 執筆入力と profile の仕様

単一 RST の作成・編集を依頼するための情報である。Python API や CLI を追加するものではない。
文書種別とリソースの対応の定義元は [document-types.md](document-types.md) である。

## 6つの入力

呼び出し元の明示値を、依頼内容からの推論や profile の既定値より優先する。
明示値同士が矛盾するときは一方を選ばず、書き込み前に必要な判断を返す。

| 入力名 | MaatLog | OSS Python Extension（予約仕様） |
|---|---|---|
| `profile` | 明示値は `maatlog`。省略時の profile の選択・最小編集モードへの移行・停止は [入る条件と判定順](#入る条件と判定順) に従う | 明示値 `oss-python-extension`。現在は未接続 |
| `document_type` | 明示値を優先。省略時は依頼から procedure / explanation / operational のいずれかに一意に判断できれば採用、曖昧なら確認 | 必須。種別表の14値を依頼の明示値で指定する。推定で補わない |
| `target_path` | 新規・省略時は選択した親の `docs_draft/<目的に合う名前>.rst`。明示値は新規・既存とも尊重 | 必須。出力先を推測したり MaatLog の既定先に置換したりしない |
| `language` | 省略時 `ja`。明示言語で執筆する | 必須。明示言語と対象設定が矛盾すれば報告 |
| `audience` | 任意。説明の粒度と用語の選択に反映 | 同左 |
| `package_name` | 任意。依頼と確認済みの資料に基づく | 同左。内容に必要なら不足を報告 |

`profile` / `document_type` / `target_path` / `language` に明示された空文字・空白だけ・null は不足情報であり、省略時の既定値へ変換しない。
未知の profile/type も省略とは扱わない。未確認のパッケージ名、バージョン対応、設定値を捏造しない。
省略時の推定は MaatLog の省略可能な値だけに許される。OSS の必須値は依頼で明示された値だけを使い、`target_path` のファイル名・既存ページの内容・docs 内のページ名から推定して補わない。
任意値がなくても内容を確定できれば進め、内容に必要な情報が足りなければ具体的に確認する。

## 書き込み前の確認順

生成・既存編集・用語集更新・lint は、次の全段階を通ったあとに行う。profile 適用外の最小編集モードでは、確認順 1 の profile/type の組の検査、3、5 を適用せず、4 は「profile 適用外の最小編集モード」の判定で代える。

1. **明示値と組み合わせ**: 受け取った値と自然言語の条件を整理し、profile/type の組を種別表で確認する。
   たとえば `target_path=a.rst` と「b.rst を編集」が併記されていれば不整合である。
2. **必要な情報**: 空値、曖昧な種別、OSS の必須値不足を特定する。
   MaatLog の省略可能な値だけを推論・既定値で補い、補った値を記録する。
   OSS の必須値は推論・既定値・`target_path` のファイル名・既存ページから補わない。
3. **利用可能性**: 現在 available なのは `maatlog` だけである。
   `oss-python-extension` は #393 の統合待ちと報告して停止する。必須値不足があればその項目も併記する。
   OSS 用ファイルが一部または全部存在していても、この表が reserved の間は有効化しない。
4. **root と変更対象**: 次節に従って所属 repository と絶対パスを確定し、編集対象・用語集・検査対象を区別する。
5. **必要なリソース**: 共通 guide、選択 profile、対応 template、対象 project と用語集の実在を確認する。
   不足したリソースを別 profile のリソースで代用しない。
   OSS profile では、対象 project の `needs_sphinx`・依存の Sphinx 制約のいずれかが 9.1 未満を許す場合、または実行中の Sphinx が 9.1 未満の場合も対象外として停止する（判定条件は OSS profile に定義する）。

途中で不足・未知値・不整合・未接続・リソースの欠落が分かった場合は、ファイル作成、用語集更新、lint（`--fix` や `.bak` 作成を含む）へ進まない。
受け取った値、具体的な不足または不整合、次に必要な入力・修復を報告する。
OSS の停止時は MaatLog のリソースを読み込んで代替生成しない。

## profile 適用外の最小編集モード

最小編集モードを使う条件は [入る条件と判定順](#入る条件と判定順) に従う。`profile` を省略した新規作成で `target_path` も省略し、依頼が文書の所属先として登録プロジェクトを明示している場合は対象外である（判定順の 2）。最小編集モードは新しい profile ではなく、プロジェクトの規則ファイルを必要としない入力の扱いである。

### 入る条件と判定順

既存の確認順 1（明示値と組み合わせ）・2（必要な情報）のうち、明示値の空値・未知値・矛盾の検査を先に行う。そのうえで次の順に判定する。最小編集モードに入った場合は、確認順 1 の profile/type の組の検査、3（利用可能性）、5（profile・template・用語集の実在）を適用しない。確認順 4（root と変更対象）はこの節の判定で代える。`document_type` の扱いは「使うもの・使わないもの」に従う。

1. `profile` が明示されている（`maatlog`・`oss-python-extension`）場合は従来どおりで、最小編集モードには入らない。明示空値（`''`・空白だけ・`null`）と未知値は従来どおり停止する。明示した profile が対象に適用できない場合も停止し、最小編集モードへ落とさない。適用可否は各 profile の既存の規則（[MaatLog の root と所有関係](#maatlog-の-root-と所有関係)、OSS の必須値と対象 project の条件）で判定し、ここでは新しい判定を足さない。
2. `profile` が省略され、新規で `target_path` も省略され、依頼が文書の所属先としてプロジェクトを明示している場合は、変更先を決めるための `route_of` は行わない。そのプロジェクトの規則に従い、選んだ profile が定める root・clone の確認は従来どおり行う。この段では最小編集モードに入らない。

   - 「明示している」とは、依頼が文書の所属先として `projects.toml` に登録されたプロジェクトを、登録名またはその表記で 1 つに指定していることをいう（「MaatLog の文書として」なら `maatlog`）。登録名と完全に一致する候補を優先する（「nova」なら `nova-parser` ではなく `nova`）。題材や参照先としての言及（「ワークスペースの運用メモとして、MaatLog の起動手順を書いて」など）は所属先の指定ではなく、3 以降で判定する。
   - repository-ownership の `route_show <name>` で登録を確かめる。この段の対象は `kind=project` の登録先に限る。`[workspace]` の `agent-workspace` は含めず、ワークスペースを文書の所属先として示した依頼は 3 以降で判定する。プロジェクトが未登録、または所属先の候補が複数で 1 つに決まらない場合は、確認して停止する。
   - 登録を確認できたら、`route_show` が返す `.rules`（`.agents/projects/<name>.md`）を読み、「rst-writer の profile」に従う。節が無い、または profile を指定しない規則なら停止する。
   - `route_show` は [MaatLog の root と所有関係](#maatlog-の-root-と所有関係) で定める `TOOL_ROOT` の台帳で実行する。eval の合成 root など、作業先に `projects.toml` が無くても `TOOL_ROOT` の台帳で登録を確かめる。作業先から `TOOL_ROOT` を求められず、呼び出し元も値を示していないため `route_show` を実行できない場合は、登録を確認できないので、未登録の場合と同様に必要な情報を確認して停止する。

3. それ以外で `profile` が省略されている場合は、変更先を repository-ownership の route check（`route_of`）で調べる。判定順 2 の `route_show` と同じ `TOOL_ROOT` を使う。`route_of` は存在しないパスを拒否し、対象へ `cd` するのでディレクトリだけを受け付ける。調べるパスは次のとおり、存在するディレクトリにする。

   - 既存編集: `target_path` の親ディレクトリ
   - 新規で `target_path` 明示: その祖先のうち存在する最も近いディレクトリ
   - 新規で `target_path` 省略、かつ依頼が文書の所属先としてプロジェクトを示さない場合: 親 main worktree の root（`agent_tmp.py root` の出力）

4. `route_of` が `kind=project` を返したら、従来どおりそのプロジェクトの `.agents/projects/<name>.md` の「rst-writer の profile」に従う。節が無い、または profile を指定しない規則なら停止する。
5. `route_of` が `kind=workspace` を返したら最小編集モードに入る。ただし、変更先の実体パス（symlink を解決した物理パス）が、`route_of` が返す `checkout` の root からの相対で `.agents/skills/*/assets/**` または `.agents/skills/*/evals/fixtures/**` に当たる場合は、書く前に停止し、対象外であることとパスを報告する。`.claude/skills/<name>` のような symlink 経由の指定も、実体パスで判定する。
6. `route_of` が失敗した場合（一覧に無い origin、所属先が決まらない、別 repository へ出るなど）は従来どおり停止する。

新規で `target_path` を省略し、依頼が文書の所属先としてプロジェクトを示さない場合は、親 main worktree（`agent_tmp.py root` の出力）を workspace として扱い、`docs_draft/<目的に合う名前>.rst` に作る。`docs_draft/` が無ければ、書く直前に作る。明示された `target_path` は尊重し、`route_of` が `kind=workspace` を返せば最小編集モードで扱う。

### 使うもの・使わないもの

使うのは[共通 RST guide](rst-core-style-guide.md) の「ページと見出し」「参照とリンク」「インライン記法とブロック」「表とリスト」である。

使わないのは、profile（MaatLog/OSS）、template（`assets/**`）、Sphinx semantic markup、glossary の照合・更新、`LINT_PROJECT` を前提とする静的検査（共通 guide の「共通の静的検査」）と build である。lint/build は実行せず、「未実行（profile 適用外で lint project が無い）」と報告し、成功として扱わない。

`document_type` は使わない。明示空値（`''`・空白だけ・`null`）と未知値（[文書種別表](document-types.md) のどの profile にも無い値）は、従来の確認順 1・2 のとおり停止する。表にある非空の値は停止せず、「最小編集モードでは未使用」と報告して続ける。

`language` は明示値を優先する。省略時は、既存編集なら対象ファイルの主言語、新規なら `ja` とする。明示空値は従来どおり停止する。`audience` と `package_name` は任意で、本文の粒度に反映する。

### 既存 RST の編集範囲

保持するのは、既存の見出し（文言・装飾）、節の構成と順序、ラベル、directive（名前・引数・オプション・本文）、指定外の段落・文である。

共通 guide の「新規ページでは、ページ先頭に `.. _page_label:` を置く」は新規ページの規則であり、既存 RST には適用しない。既存に無いページラベル・節ラベルを足さない。追加する段落にもラベル・directive を含めない。

許可するのは、既存の段落・文の修正と、既存の節の中への段落の追加である。依頼が新しい節・ラベル・directive の追加、見出しの変更、対象ファイル以外の変更を必要とする場合は、書く前に停止し、最小編集モードの範囲外である部分と必要な判断を報告する。一部だけ書いて終えない。

「既存編集」で対象のファイルが存在しない場合は、従来どおり停止する。

### 新規 RST

共通 guide に従い、ページラベル（原則ファイル名の stem）・タイトル・依頼に必要な節を作る。profile の template や文書種別の固定構成は使わない。

作成先に既存ファイルがあれば無断で置換しない（従来の規則）。

### 作業前後の確認と報告

作業前の記録（`git status --porcelain --ignored` など）と最終差分の確認には、従来の「作成・編集と検査」の規則をそのまま適用する。差分が残ってよいのは対象パスだけである。

報告には次を含める。

- 最小編集モードで扱ったこと（profile 適用外）
- route check の結果（`kind`・`checkout`）
- 対象の絶対パスと変更の内容
- 未使用にした入力（`document_type` など）
- lint/build を実行しなかったことと理由

## MaatLog の root と所有関係

以下は内部で解決する名前であり、呼び出し入力を増やすものではない。

| 内部名 | 意味 |
|---|---|
| `ENV_ROOT` | スキルを所有するワークスペース（`projects.toml` の `[workspace]` の `repo`）の選択済み checkout |
| `APP_ROOT` | `maatlog` プロジェクトの選択済み checkout。通常は repository-ownership の `project_clone maatlog` の結果（既定は `ENV_ROOT/projects/maatlog`）か、そこから作った worktree |
| `LINT_PROJECT` | profile が選ぶ検査用 Python project。MaatLog では `APP_ROOT` |

呼び出し元が選択した checkout とスキルの配置元から `ENV_ROOT` を確認する。
作業中のプロジェクトの worktree が明示されていれば、それを `APP_ROOT` とする。
共有 main checkout や登録された clone そのものへ置き換えない。

repository-ownership が使う内部名 `TOOL_ROOT` は、ワークスペースの main worktree（親 checkout で `uv run --no-project python .agents/scripts/agent_tmp.py root` が出力するパス）を指す。
eval の合成 root など、作業先から `TOOL_ROOT` を求められない場合は、呼び出し元（評価者）が示した値を使う。
親 cwd から呼ばれた場合も、書く前に `TOOL_ROOT` の台帳を使う repository-ownership の route check で、次を読み取り専用で確認する。

```sh
route_of "$ENV_ROOT" | jq -r '.kind, .checkout'
route_of "$APP_ROOT" | jq -r '.kind, .name, .checkout'
```

- `ENV_ROOT` の `kind` は `workspace`、`checkout` は `ENV_ROOT` 自身であること。
- `APP_ROOT` の `kind` は `project`、`name` は `maatlog`、`checkout` は `APP_ROOT` 自身であること。
  明示された `APP_ROOT` は、登録された clone の有無にかかわらず、この route check の結果と下記のファイルの実在で確認する。
  `APP_ROOT` が明示されず `project_clone maatlog` で求める場合に限り、登録された clone が無ければ `project_clone maatlog` の案内（`python -m tools.workspace prepare maatlog`）を返す。ディレクトリがあるだけでは足りない。
- 外部のプロジェクトの worktree も、origin で同じリポジトリと判定されること（`route_of` は origin で判定する）。
- `APP_ROOT/pyproject.toml` と `APP_ROOT/docs/glossary.rst` が存在すること。
  未初期化、origin 不一致、project/用語集欠落なら、その事実と必要な修復を返す。
  親 project や親 `docs/glossary.rst` への代替、依存追加による埋め合わせはしない。

### 出力先を決める

| 依頼 | 編集先 |
|---|---|
| 新規で `target_path` 省略 | `ENV_ROOT/docs_draft/` の目的に合うファイル |
| 明示された既存アプリ文書の追記・修正 | 選択した公開 checkout 内の指定ファイル |
| 明示された環境文書の追記・修正 | 選択した親 checkout 内の指定ファイル |
| 新規で `target_path` 明示 | 明示の目的と repository の所有関係に整合する指定先 |

相対 `target_path` は依頼元が明示した project/cwd を基準に解決し、勝手に clone のパスを足さない。
解決した絶対パス、所属 repository、cwd、`ENV_ROOT` / `APP_ROOT` / `LINT_PROJECT` を記録する。
symlink は実体の行き先まで確認する。所属先が不明、別 repository へ出る、候補が複数、または「既存編集」の対象が不存在なら、書く前に確認する。
親 `docs/` を旧アプリ文書の出力先として復活させない。
新規作成先に既存ファイルがあれば無断で置換せず、依頼がその編集を許可しているか確認する。

### 変更するファイルを限定する

既存編集では最初に対象の内容を読み、指定された変更を加える。指定外の文・ラベルを保持する。
非対象の `docs_draft/` は参考資料として読まない。明示された資料・編集対象は読める。

指定対象以外に許される既存の例外は、本文に使った未定義語の `APP_ROOT/docs/glossary.rst` への追記である。
詳細は [MaatLog profile](profiles/maatlog.md) に従う。親の用語集は読まず、新設しない。
別の docs、toctree、conf.py、依存設定を便乗編集しない。
参照先ラベルの追加に指定外ファイルの編集が必要なら、その追加作業を不足として報告する。
lint の対象は今回作成・編集した RST と、実際に編集したときだけ用語集である。

## リソースの参照先

- 共通: [RST core](rst-core-style-guide.md)
- MaatLog: [profile](profiles/maatlog.md)、[文書種別表](document-types.md) の実在 template
- OSS 予約: `references/profiles/oss-python-extension.md`、`references/sphinx-semantic-markup.md`、`assets/oss-python-extension/`。未接続なので読み込み・生成には進まない

後続の OSS profile が自身の root と検証 project を定義する。MaatLog の親/公開配置を他 profile の既定にはしない。
