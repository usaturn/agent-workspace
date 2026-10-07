# 規模別の情報設計: ページ集合の選択

`python-extension-docs` が Phase 1 の調査結果から、対象プロジェクトに必要なページと統合・省略の判断を決めるための基準である。
ページ記録フォーマットとワークフローの定義元は [workflow.md](workflow.md)、各ページ種別の目的・採用条件・導線の定義元は [page-types.md](page-types.md) である。本ファイルに書く採用条件は規模別の要約であり、食い違えば page-types.md に従う。RST の書き方・template は rst-writer が所有し、本ファイルは複製しない。

## 規模の判定

ファイル数・ページ数の閾値では機械的に決めない。Phase 1 の調査で確認した事実だけを入力に基本の規模を決め、ほかのシグナルは要素ごとの作法に反映する。

**公開インターフェースの系統**: 拡張が提供し、利用者が直接使う次の6種類を系統と呼ぶ。同じ種類の項目が複数あっても1系統と数える。

- 設定値（`conf.py` の値）
- directive
- role
- 公開 Python API（import して使う関数・クラス）
- CLI
- 拡張が提供し、利用者が接続する hook/event

Sphinx 拡張の登録口である `setup()`、拡張が内部で接続するだけの Sphinx event、template 変数などの出力は系統として数えない。

**基本の規模**は次の順で決める。

1. 独立した機能群が複数ある（機能ごとに設定値・directive 等がまとまり、別々に使える） → 大規模
2. 1 に当たらず、公開インターフェースが2系統以上ある → 中規模
3. それ以外（1系統以下） → 小規模

**作法を上げるシグナル**は基本の規模を変えない。該当する要素だけ上の規模の作法を採る。

| シグナル | 上の規模の作法を採る例 |
|---|---|
| 読者区分 | 開発・保守の読者や移行判断者がいる → development 層・`migration` を採用条件に照らして検討する |
| 移行・互換 | 破壊的変更をまたぐ移行経路が必要 → `migration` を採用する |

例: 機能は単一で公開インターフェースは1系統だが、複数バージョンの移行経路がある → 基本は小規模で、ページ集合は小規模の作法とし、`migration` だけ採用する。

規模判定の結果と根拠（系統の一覧、機能群の有無、作法を上げたシグナル）は調査結果と併せて記録する。

## 規模別の標準ページ集合

各規模の「標準集合」は候補列挙の出発点である。最終決定は候補ごとのページ記録（`adopt` / `integrate` / `omit` と理由）で行い、全候補を `adopt` にしない。

### 小規模

```text
docs/
├── index.rst            # 概要 + 最小の Install + 最小動作確認 + 使い方への導線
├── usage.rst            # 日常の使い方・オプション（index に収まらない場合）
├── configuration.rst    # conf 値・オプションがある場合だけ
└── changelog.rst        # 既存の変更履歴がある場合
```

- `installation`・`quickstart` は index への `integrate` が既定。ただし「導入 → 最小動作確認 → 使い方」の導線は index 内の節として維持する。統合はページ数の削減であって導線の欠落ではない。
- `configuration-reference`: conf 値・オプションが存在しない拡張では `omit`。設定のない拡張に configuration ページを強制しない。
- `api-reference`: import して使う公開 API がある場合だけ採用。採用条件と `integrate` 許容は [page-types.md](page-types.md) に従う。
- `tutorial` / `how-to` / `explanation` / `troubleshooting` / `limitations` / `migration` / `directive-reference` / `role-reference` と開発者向けページは [page-types.md](page-types.md) の採用条件を満たさなければ `omit`。

根拠: sphinx-copybutton は index が Install/Use を収容し `use.html`・`contribute/`・`changelog.html` に分離する構成（https://sphinx-copybutton.readthedocs.io/en/latest/、確認 2026-09-25）。

### 中規模

Getting Started / Guide / Configuration / Reference の4層を基本とする。層内のページ数は公開インターフェースの量で決め、層自体を機械的に増やさない。

```text
docs/
├── index.rst
├── getting-started/ または installation.rst + quickstart.rst
├── guide/ または usage.rst
├── configuration/ または configuration.rst
├── reference/ または reference.rst
├── troubleshooting.rst / limitations.rst   # 採用条件を満たす場合だけ
└── changelog.rst
```

- `installation` と `quickstart` の独立採用は [page-types.md](page-types.md) の採用条件で決める。`installation` は前提条件・導入経路が複数ある場合に独立採用とし、条件を満たさない場合は index/usage への `integrate` を記録する。
- guide 層の内容は [page-types.md](page-types.md) の対応付けに従い `how-to` / `explanation` / `tutorial` へ分解する。
- `api-reference`: 採用・`integrate` の判断は [page-types.md](page-types.md) の採用条件に従う。guide の代替にしない（後述の禁止事項）。

根拠: MyST-Parser の Overview → Get Started → 構文 guide → Configuration 構成（https://myst-parser.readthedocs.io/en/latest/）、sphinx-hoverxref の Installation/Usage/Configuration/Development/API Reference 構成（https://sphinx-hoverxref.readthedocs.io/en/latest/）、pytest-xdist の index への Install 収容 + 機能別ページ + how-to 集約 + Known limitations + Changelog 構成（https://pytest-xdist.readthedocs.io/en/stable/）、pytest-cov の Overview + Configuration + 機能別平坦ページ構成（https://pytest-cov.readthedocs.io/en/latest/）。いずれも確認 2026-09-25。

### 大規模

```text
docs/
├── index.rst
├── getting-started/（installation / quickstart / 必要なら tutorial）
├── guide/<feature>/          # 機能別に分割
├── how-to/
├── configuration/
├── reference/（api / directives / roles 等、該当分）
├── development/（contributing / internals）
├── troubleshooting.rst
├── limitations.rst
├── migration.rst             # 移行要件がある場合
└── changelog.rst
```

- 機能群ごとに guide を分割し、横断的な手順は `how-to` に集約する。
- `development` は貢献・保守の導線がある場合に採用する。
- `troubleshooting` / `limitations` / `migration` は [page-types.md](page-types.md) の採用条件を満たす場合だけ採用し、空ページを作らない。
- CLI を提供する拡張では、コマンド・オプションの説明は `how-to` / `explanation` 等の既存種別へ収容する（節または専用ページ。専用の document_type は作らない。[page-types.md](page-types.md) の対応付けに従う）。

根拠: Sphinx 自身の Basics / User guide / Community / Reference 群分け・tutorial・internals・changes 構成（https://www.sphinx-doc.org/en/master/contents.html）、sphinx-design の機能別 Components ページ分割（https://sphinx-design.readthedocs.io/en/latest/）。いずれも確認 2026-09-25。

## 禁止事項

- API Reference を Guide/Usage の代替にしない。手書きの導入・使い方・設定説明は別ページに必要。
- 該当条件を満たさないページ（空の troubleshooting 等）を生成しない。
- ファイル数・ページ数の閾値だけで規模を決めない。
- 公式サイトの外観・CSS・本文を複製しない。根拠として記録するのは採用判断に使った URL と確認日のみ。

## ページ記録への落とし込み

規模判定 → 候補列挙 → 各候補の decision 記録、の順で進める:

1. 調査結果の公開インターフェースの系統と機能群から基本の規模を判定し、読者・移行要件で作法を上げる要素を決めて、根拠を記録する。
2. 規模の標準集合を候補として列挙し、採用条件を満たす追加候補（migration 等）を加える。
3. 各候補に workflow.md のページ記録を作る。`decision` は `adopt` / `integrate` / `omit`。`integrate` は統合先の `target_path`、`omit` は条件不成立の事実を理由に書く。
4. `integrate` で受け入れる側のページ記録の `purpose` に、収容する内容を反映する（例: index の purpose に「最小動作確認」を含める）。
