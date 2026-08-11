# Trigger Evaluation for main-review

## Description Under Test

Use when the user explicitly requests main-review, or requests a persistent Japanese review document under docs/reviews for committed local branch changes only, compared with local main

## Summary

- Queries: 6
- Accuracy: 0.83
- Mean coverage: 0.58
- False positives: 1
- False negatives: 0

## Results

| Query | Expected | Triggered | Coverage | Missing Terms |
|---|---|---|---:|---|
| main-review を使って main と今のブランチの差分をレビューして | yes | yes | 1.00 | - |
| ローカル main 固定で変更をレビューして日本語結果を docs/reviews に保存して | yes | yes | 1.00 | - |
| 作業ツリーも含めて main-review | yes | yes | 1.00 | - |
| GitHub PR #42 をレビューして | no | no | 0.00 | 42, github, pr |
| staged だけレビューして | no | no | 0.00 | staged |
| main へ merge して | no | yes | 0.50 | merge |
