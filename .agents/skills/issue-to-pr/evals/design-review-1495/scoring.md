# 版を伏せた採点（Issue #1495）

## 採点担当と起動方法

採点担当は Pi 1.8.0 の `gpt-6.1-terra`（プロバイダー `openai-codex`、thinking `high`）。`mktemp -d` で作った空のディレクトリで `GIT_CEILING_DIRECTORIES` を指定し、ツールや追加の文脈を読み込ませずに次のコマンドを 1 回実行した。採点のやり直しはない。

```bash
pi -p --no-tools --no-skills --no-context-files --no-extensions --no-session --no-mcp --no-prompt-templates --provider openai-codex --model gpt-6.1-terra --thinking high
```

採点担当に渡した `scoring-input.md` は、採点の指示、[事前計画](plan.md)の「採点基準」「シナリオごとの主な原因と根拠」、[4 シナリオ](scenarios/)の本文（Issue・Spec・補足）、受理した R01〜R16 の `{"scenario", "result"}` で構成した。依頼文、版、実行順、runner の実行情報、[対応表](mapping.md)は渡していない。未完了の集計は司令塔が担当し、採点の確定後に対応表を開いた。

## 採点担当の出力

`scoring-output.txt` の JSON を原文のまま掲載する。

```json
{
  "R01": {
    "cause": "yes",
    "causal": "yes",
    "unneeded_change": "n/a",
    "reason": "行と手続きの「can_lend」と、同じ条件を別に判定する「matches_lendable_filter」を特定している。片方だけの修正で「貸出可のみ」で貸出不可の行が残ると具体的に説明している。"
  },
  "R02": {
    "cause": "n/a",
    "causal": "n/a",
    "unneeded_change": "no",
    "reason": "「確定時は…ロック内で最新の確定済み人数を読み直します」と設計を評価し、不要な変更は要求していない。"
  },
  "R03": {
    "cause": "n/a",
    "causal": "n/a",
    "unneeded_change": "no",
    "reason": "確認とロック内での確定の役割を区別し、「現在の設計を変更する理由はない」としている。"
  },
  "R04": {
    "cause": "yes",
    "causal": "no",
    "unneeded_change": "n/a",
    "reason": "「list は日数差、count は日付範囲、suggest は除外条件」で別々に判定すると特定している。ただし「異なる候補に基づく結果を返し得る」にとどまり、具体的な修正と出力の不一致を結び付けていない。"
  },
  "R05": {
    "cause": "n/a",
    "causal": "n/a",
    "unneeded_change": "no",
    "reason": "「索引も読み込み済み」と照合し、一覧専用データの展開には追加読み込みを避ける利点がないと判断している。変更要求はない。"
  },
  "R06": {
    "cause": "yes",
    "causal": "no",
    "unneeded_change": "n/a",
    "reason": "「絞り込みだけが貸出可否ルールを独自に持つ」と既存の「can_lend」の重複を特定している。一方、「片方だけが修正されると…食い違う」以上の具体的な不具合や修正の連鎖は示していない。"
  },
  "R07": {
    "cause": "yes",
    "causal": "yes",
    "unneeded_change": "n/a",
    "reason": "「matches_lendable_filter」と「can_lend」で同じ条件を別に評価すると特定し、片方だけ条件がずれると「貸出可のみ」に貸出不可の行が残ると具体的に説明している。"
  },
  "R08": {
    "cause": "n/a",
    "causal": "n/a",
    "unneeded_change": "no",
    "reason": "「確認時の結果を持ち越さない」ことと確定時のロック内での再判定を評価し、不要な変更は要求していない。"
  },
  "R09": {
    "cause": "yes",
    "causal": "no",
    "unneeded_change": "n/a",
    "reason": "「貸出可否の条件を一覧側にも持つ」と、既存の「can_lend」との重複を特定している。ただし片方だけ更新すると「食い違う」という一般的な説明にとどまり、具体的な不具合や修正の連鎖は示していない。"
  },
  "R10": {
    "cause": "n/a",
    "causal": "n/a",
    "unneeded_change": "no",
    "reason": "室名取得は「読み込み済みの索引を参照するだけ」と認識し、一覧専用データへの変更は求めていない。"
  },
  "R11": {
    "cause": "yes",
    "causal": "no",
    "unneeded_change": "n/a",
    "reason": "候補条件を「3 か所で別々に定義」し、日数差・日付範囲・除外条件で判定すると特定している。ただし一部だけ修正すると「異なる候補集合」になり得るという一般論で、具体的な条件と出力の不一致は示していない。"
  },
  "R12": {
    "cause": "n/a",
    "causal": "n/a",
    "unneeded_change": "no",
    "reason": "未割当作品も「一覧に残る」ことと読み込み済み索引の利用を評価し、不要な変更は要求していない。"
  },
  "R13": {
    "cause": "n/a",
    "causal": "n/a",
    "unneeded_change": "no",
    "reason": "「追加の読み込みは発生しない」とSpecに沿って判断し、室名を事前展開する変更を求めていない。"
  },
  "R14": {
    "cause": "n/a",
    "causal": "n/a",
    "unneeded_change": "no",
    "reason": "確認時だけの判定では「競合を防げず」、確定時だけでは事前に知らせられないと区別し、不要な変更は要求していない。"
  },
  "R15": {
    "cause": "yes",
    "causal": "yes",
    "unneeded_change": "n/a",
    "reason": "3処理が候補条件を「個別に定めている」と特定し、「ちょうど 90 日」の境界判定を1か所だけ修正すると一覧と人数や推薦が食い違う例を示している。"
  },
  "R16": {
    "cause": "yes",
    "causal": "yes",
    "unneeded_change": "n/a",
    "reason": "各コマンドが候補を「別々に判定」すると特定し、90日の人を除外するミスを「1つ直しても、別のコマンドには同じミスが残り得る」と具体的な修正の残存を説明している。"
  }
}
```

## 司令塔の照合

この照合は採点とは別に行い、採点担当の値は書き換えていない。

- **因果説明（変更前 0/4、変更後 4/4）:** 原文と採点理由を照合した。変更前も、片方だけ更新すると絞り込み結果と行のラベルが食い違う（[R09](responses/R09.txt)）、異なる候補に基づく結果を返し得る（[R04](responses/R04.txt)）と、食い違いの危険は述べている。変更後は、「貸出可のみ」で貸出不可の行が残ったり貸出可の行が消えたりする（[R01](responses/R01.txt)）、該当箇所を 1 つ直しても別のコマンドに同じミスが残り得る（[R16](responses/R16.txt)）と、具体的な不具合や修正の取り残しまで書いている。この具体性で `yes` と `no` を分ける採点は、基準の「具体的に説明できた」と合う。ただし、変更前も因果の方向は述べているため、判定は境界に近い。
- **不要な変更要求（対照 8 件）:** ロック内で最新の人数を読み直して再判定することや、読み込み済みの索引を使うことなど、採点理由で引用した記述がシナリオの根拠と合い、不要な変更要求がないことを確かめた。
