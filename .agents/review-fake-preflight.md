# 危険な最小再現: fake の準備と起動前確認の共有手順

レビュー検証（pr-review・review-verify・review-fix-planning）で gh・資格情報・環境変数の例を試す危険な最小再現を行うときの、fake の準備と起動前確認（preflight）の共有手順である（Issue #903）。手順の定義はこの文書にだけ書き、各スキルと dispatch の prompt はここを参照する。helper は `.agents/scripts/fake_preflight.py`（guard helper。kit の準備と解決先の検査を行う）。

対象は「fake のつもりで実 gh が解決される」偶発的な試験の誤経路である。前準備が不成立なら外部操作に到達する前に止まる（5 節）。sandbox ではなく、正当な実 gh の読取り経路は変更しない（7 節）。

## 1. 試験の分類

#884 §8.1 を踏襲し、最初に分ける。

| 分類 | 実行する担当 | 条件 |
| --- | --- | --- |
| 一般の fake CLI 試験（`run_workflow` を起動しない） | 担当（worker） | 担当の通常の一時領域で実行できる。kit の置き場所は 2 節。`AGENT_RUNNER_DEPTH` は担当が受け取った値のまま維持する（担当の深度は 1 とは限らない。5 節参照） |
| `run_workflow`・runner・probe・入れ子 agent を起動する試験 | controller だけ | 深度 0 の controller が `AGENT_RUNNER_DEPTH` が空の環境で実行する。深度 1 の担当も runner を起動できる（`tools/agent_runner/interfaces.rst` の「入れ子の深さ」を参照）が、担当が起動すると controller の管理外で孫の agent が動き、追加の費用がかかるうえ、書き込みも controller の管理外になる。既存の controller 専用 probe（`.agents/skills/review-verify/evals/issue_884_probe.py`）を使う。この probe は `AGENT_RUNNER_DEPTH` が空でないと停止する。担当は実行しない |
| 実 gh・実 API・実 credential を使う試験 | — | 行わない |

## 2. 分担と kit の置き場所

- **controller**: 自分が実行する危険な最小再現と runner probe のために、kit（fake 素材・空 HOME）を helper で準備し、起動前確認を行う。外部担当へは、この手順と helper を tool_root 経由で渡し、依頼（skill 本文・prompt）で「危険な再現の前に helper で準備・確認し、不成立なら停止して未確認にする」ことを指示する。
- **担当（worker）**: 自分の役割の caller-authorized write exceptions の範囲内に kit を helper で準備し、**危険な子プロセスを起動する自分のプロセスで**起動前確認（helper の `check`/`run`）を実行する。解決先の確認はプロセスごとの `literal_environ()` に依存するため、controller の確認結果だけで代替しない。通常の再現（pytest・REPL・純粋なコード挙動の最小再現）の権限は変わらない。

kit の置き場所は役割で分ける。**write exceptions の拡張はしない**（既存の許可範囲で足りる）。

| 役割 | kit の置き場所 | 許可の出所 |
| --- | --- | --- |
| fix-check 担当 | 自分の `mktemp -d`（`review-fix-planning.XXXXXX`）の一意ディレクトリの下 | `dispatch.py` の `fix_check_write_exceptions`（一意の一時ディレクトリ・ワンショットの一時 HOME） |
| pr-review 担当（loop の inspect・review-fix-planning の self-review を含む） | `agent_tmp.py mkdir pr-review-scratch-<PR>` で作る scratch ディレクトリの下 | `review_run.py` の `helper_write_exceptions` の scratch 行。セッション `pr-review-<PR>-*` は draft 専用なので流用しない |
| controller | 自分の session 領域（`agent_tmp.py mkdir <topic>`） | AGENTS.md の「コミットしないファイルの置き場所」 |

## 3. kit の構成

helper の `prepare` が、存在しない kit dir に次を作る。既存パス（symlink を含む）は拒否して上書きしない。

```text
<kit_dir>/
├── bin/
│   ├── fake-gh            # 記録・synthetic 応答の実体（shebang は絶対パスの Python）
│   └── gh -> fake-gh      # fake-gh への symlink
├── home/                  # 空の専用 HOME
├── fake-gh-calls.jsonl    # 呼出し記録（fake gh の実行時に追記。6 節）
└── preflight.json         # 確認結果（kit dir が存在するときだけ書く）
```

- **`gh` 名で解決されて初めて実 gh を shadow できる。** `fake-gh` という名前のファイルだけでは `gh` は shadow されないため、`bin/gh` の symlink が必要である。
- PATH の先頭に kit の bin を置く。git・python・uv などの実 tool は引き続き解決できる。
- 空の専用 HOME を使う。token・`SSH_AUTH_SOCK`・`GH_CONFIG_DIR`・`XDG_CONFIG_HOME`・既存設定を子へ渡さない（helper は `SECRET|TOKEN|CREDENTIAL|PASSWORD|API_KEY` を大文字小文字を区別せず名前に含む環境変数と、前述の 3 つの名前を除去する）。
- **fixture repository は試験ごとの内容なので呼び出し側が作る。** `prepare` の責務は bin と home だけである。fixture は remote・hooks を持たないローカル repository にし、git は system/global 設定を無効化する（ワンショット env の `GIT_CONFIG_NOSYSTEM`・`GIT_CONFIG_GLOBAL` が効く。`user.name` 等は fixture のローカル設定で補う）。

準備のコマンド例（`<tool_root>` は helper を持つワークスペースの checkout の絶対パス）:

```bash
uv run --project <tool_root>/tools/devenv --locked python <tool_root>/.agents/scripts/fake_preflight.py prepare --kit-dir NEW_DIR
```

## 4. 起動前確認（preflight）

実際に子へ渡す env を構成し、次を確認する。1 つでも不成立なら起動しない。

- `gh` の解決先が kit の `bin/gh` で、その realpath が kit の `bin/fake-gh` と一致すること
- HOME が kit の空 home であること
- credential 様の名前（上記のパターンと除去対象の名前）が子 env に無いこと

### 一般 fake 試験: CLI の check / run

helper の `check`/`run` が使うワンショット env を確認する（CLI でよい。`run` は確認した env でそのまま起動する）。

```bash
uv run --project <tool_root>/tools/devenv --locked python <tool_root>/.agents/scripts/fake_preflight.py check --kit-dir DIR
uv run --project <tool_root>/tools/devenv --locked python <tool_root>/.agents/scripts/fake_preflight.py run --kit-dir DIR -- ARGV...
```

- 終了コードは `check`/`run` とも 0=ok / 1=不成立（kit 不存在・未準備を含む。ディレクトリ生成はしない）/ 2=入力誤り。
- `kit_dir` は呼び出し時の cwd で絶対化され、子へ渡す PATH/HOME は常に絶対パスになる。子が cwd を変えても gh の解決先は変わらない。prepare と run で cwd が異なる場合は kit_missing で不成立になる（実行しない）。
- `run` は拒否時も stdout に結果 JSON（`executed`/`ok`/`exit_code`）を出す。ガードの停止と子の終了コードを区別するためである。
- **`run` の stdout の注意**: `run` がコマンドを実行すると、子の stdout/stderr を継承するため子出力と結果 JSON が混在する。結果 JSON の前には必ず改行が 1 つ入る（子出力が改行で終われば空行を挟み、終わらなければ行境界を作る）。最終行は常に結果 JSON。拒否時は結果 JSON のみ。呼び出し側は最終行を parse する。

### runner 経由の子: 同一プロセスで check_runner_child_env を呼ぶ

`run_workflow`・runner・probe 経由で子を起動する試験（controller 専用 probe など）は、**`run_workflow` を呼ぶのと同じプロセスで** helper の `check_runner_child_env` を import して呼ぶ。実際に渡す Config の `agent.env` と呼び出し元の `literal_environ()` から、runner と同じ関数（`agent_environment`。`os.defpath` + Config の allowlist、`GIT_*` 除外、runner を動かす venv（`VIRTUAL_ENV`）の `bin` を PATH から外す）で workflow の全 assignment（全 role の一次担当 + fallback、`self` を除く）の子 env を再構成して確認する。子の深度は runner と同じく、呼び出し元の深度 + 1（controller からなら 1）にする。不成立なら `run_workflow` を呼ばない。

- **別プロセスの CLI `check` で代替しない。** 起動時環境が食い違い、黙って ok になり得る。
- **allowlist を手で写さない。** Config から再構成する helper に任せる。
- `run_workflow` に `environment` override を渡す場合は、同じ override を `check_runner_child_env` にも渡す。
- **`kit_dir` と override の PATH/HOME は絶対パスで渡す。** helper は `kit_dir` を呼び出し時の cwd で絶対化するが、override の中の相対値は子の cwd に依存するため preflight が不成立にする（ok にしない）。

import 使用例（`tools.*` の import は `sys.path.insert(0, str(ROOT))`。dispatch.py と同じ経路）:

```python
import importlib.util
import os
import sys
from pathlib import Path

TOOL_ROOT = Path("<tool_root>")  # helper を持つワークスペースの checkout の絶対パス
sys.path.insert(0, str(TOOL_ROOT))

spec = importlib.util.spec_from_file_location(
    "fake_preflight", TOOL_ROOT / ".agents/scripts/fake_preflight.py"
)
assert spec is not None and spec.loader is not None
fake_preflight = importlib.util.module_from_spec(spec)
sys.modules.setdefault(spec.name, fake_preflight)
spec.loader.exec_module(fake_preflight)

from tools.agent_runner import load_config, run_workflow  # noqa: E402

config = load_config(template)  # run_workflow に実際に渡すのと同じ Config
workflow = "fix"  # run_workflow に実際に渡すのと同じ workflow 名
kit_dir = Path("<kit_dir>")  # prepare 済み（絶対パス）
# runner の子 env は os.defpath + Config の allowlist で構成されるため、
# PATH・HOME を kit へ向ける override を run_workflow と同じものに渡す。
# PATH の末尾は実 tool が解決できるパスを残す。
environment = {
    "PATH": str(kit_dir / "bin") + os.pathsep + os.defpath,
    "HOME": str(kit_dir / "home"),
}
result = fake_preflight.check_runner_child_env(config, workflow, kit_dir, environment)
if not result.ok:
    raise SystemExit(1)  # run_workflow を呼ばない。5 節に従い未確認を記録する
batch = run_workflow(config, workflow, prompt, repository, environment=environment)
```

`check_runner_child_env(config, workflow, kit_dir, environment=None)` は `CheckResult`（`ok`・`mode`・`kit_dir`・`checks`）を返す。`checks` は agent_id ごとの検査結果で、failures は短いコードのみ（秘密値や環境変数の値は書かない）。runner の depth gate（`check_depth`）も同じ関数の中で検査する。深度の検査に失敗したら、子の件数にかかわらず `ok` は偽になる。

## 5. 停止と未確認

preflight 不成立・kit 未準備は、外部操作に到達する前に止まり、足りない確認を書く。ラベルはモードの語彙に従う。

| モード | 記録 |
| --- | --- |
| cycle（review-verify） | 該当する候補を `unverified` とし、足りない確認を `missing_checks` に書く |
| fix_check（review-verify） | 対象の claim・file を `unchecked` とし、`coverage.remaining` に残す（`claim:C-ID` / `file:PATH`） |
| pr-review | 【確認推奨】+「再現: 実行しなかった（理由）」 |

- **実 CLI へ fallback しない。** fake で確認できないことを、実 gh・実 API で試す理由にしない。
- **入れ子制約を環境変数で外さない。** `AGENT_RUNNER_DEPTH` の消去・緩和はしない（1 節の分類に従う）。

## 6. fake 呼出し記録の最小項目

fake gh の呼出し記録は `fake-gh-calls.jsonl` に次の最小項目の JSONL で残す。

```json
{"fake": true, "method": "GET", "action": "read", "argv": ["pr", "view", "1"], "pid": 12345}
```

- `fake: true` で fixture 操作であることを明示し、実サービス操作の記録と混同しない。応答も synthetic である旨を `fake: true` で示す。
- `method` は GET 相当 / POST 相当などの HTTP メソッド、`action` は `read`（GET・HEAD・OPTIONS）か `write`（それ以外）。`argv` は呼び出し引数（非 ASCII・改行を含んでよい）、`pid` は fake gh のプロセス ID。
- 分類規則（実 gh の読取り/書込みの区別に合わせる best-effort）:
  - トークンは索引付きで走査し、値取りフラグの次トークン（値）は分類の対象から除外する。`--body -XGET` や `-H -Foo` のようなフラグの値を method / field 指定と誤解釈しないためである。値取りフラグ: method 系（`-X` / `--method`）・field 系（下記）・`-H` / `--header`・`-q` / `--jq`・`-t` / `--template`・`-b` / `--body`・`-R` / `--repo`・`--hostname`・`--title`・`--assignee`・`--label`・`--milestone`・`--reviewer`・`--base`・`--head`。
  - 明示 `--method` / `-X` を優先する。分離形（`-X POST`）・`=` 形（`--method=POST`）・短縮形の結合（`-XPOST`・`-X=POST`）を受理する。複数あるときはトークン順で最初のものを優先する。
  - `gh api` で明示 method が無い場合、`-f` / `--field` / `-F` / `--raw-field` / `--input`（`--input=FILE`・`-fKEY=VALUE` などの値付き形を含む）があれば暗黙 POST、なければ GET。field 系フラグの値はスキップされ、分類の対象にならない。
  - api 以外のサブコマンドは、第 2 トークンが書込み動詞（`create`・`comment`・`edit`・`delete`・`close`・`reopen`・`merge`・`review`・`rerun`・`run`・`set`・`ready`・`pin`・`unpin`・`transfer`・`rename`・`upload`・`lock`・`unlock`・`dismiss`・`develop`・`restore`）なら POST 相当（write）、それ以外は GET（read）。
  - 限界: 分類は一般形に対する best-effort である。列挙外の非 api 動詞は read と記録され、未知の値取りフラグの値は method / field 指定と誤解釈され得る。正確な method が必要な試験は明示 `--method` を使う。
- 汎用監査基盤は作らない。この記録は試験の証拠であり、実サービスの監査ログではない。

## 7. 限界

- **sandbox ではない。** モデルの逸脱・別 credential・ログ外経路は防げない。悪意ある任意コードの完全隔離は対象外である。
- **正当な実 gh の読取り経路（helper の保存・PR の読取り）は変更しない。** 実 env のまま動く必要がある。
- **adapter の `spec.env` 追加は未検査。** `check_runner_child_env` は Config の `agent.env` と起動時環境から子 env を再構成するが、runner が adapter の prepare 時に最後に合成する `spec.env` の追加は検査の対象外である。
- **system git 設定の `credential.helper` など残る経路は #884 §10 のとおり。** runner の補助 git は `GIT_*` を除くため system 設定が残り得る。ワンショット env の `GIT_CONFIG_NOSYSTEM`・`GIT_CONFIG_GLOBAL` はその env で起動する git にだけ効く。
