# アイテム制作

`content/main.json` の root は、この作品が所有する持ち運び可能なアイテム 1 個。雛形は root に `ObjectRoot` と `Grabbable` を持つ最小例で、装備や UI の実装・動作確認は含まない。

[先例の emission editor](https://github.com/usaturn/resonite-emission-editor) のように、宣言を `content/`、ProtoFlux を `flux/` に分ける。Python などの補助ツールが必要になれば、制作用の入力や生成ファイルと分けて置く。UI、装備・操作ロジック、素材の provider と Flux は原則 item root 内に収める。装備で親が変わる root を作る場合は `runtimeRelocatable` と、変わらない `identityFields` を設計する。Primary action が必要な装備ツールでは `RawDataTool` と `RawDataToolEvents` の使い方を同梱スキルで確認する。

外部参照は最小にし、意図的な参照は宛先・メンバー・必要な理由を記録する。実機での `resoloop item audit --strict` では、対象 item root と同じ所有キーの state を明示し、想定外の参照を修正する。許可が必要な場合は対象を確認して `--allow-external` または狭い `--allow-external-role` を使い、検査を通すためだけに一括で許可しない。

ワールド内に組み込む場合も、item 自体の制作・検証・保存は独立した repo と state で続ける。ワールドに取り込んだインスタンスには取り込み先側で参照と配置を持たせ、item の制作 state を共有しない。

## 制作開始と再利用

[共通の制作手順](studio.md) に従い、登録・常設 studio worktree・オフライン検証を済ませる。実機に適用した場合は、構造と参照を監査し、把持・意図した装備/操作・UI・Flux の反応を用途に応じて確認する。Resonite のインベントリに item を保存し、別のワールドで取り出して、見た目、操作、参照切れの有無を再確認する。Git への保存をこの確認の代わりにしない。
