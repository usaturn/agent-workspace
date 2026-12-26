"""#578: Vertex launchers change only their process tree, never saved auth.

Pi is the interactive/network boundary. The fake bwrap consumes the real FD
payload without mounting anything; real bwrap tests exercise namespace inheritance.
All auth and model-key fixtures below are synthetic, never the user's config.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import cast

import pytest

from tools.test_support.pi import install_pi_superagents, write_pi_sdk_package

DEVCONTAINER = Path(__file__).resolve().parents[3] / ".devcontainer"
LAUNCHERS = ("pigemf", "pigemp")


@pytest.fixture
def sandbox(tmp_path: Path) -> tuple[Path, Path, Path]:
    home = tmp_path / "home with spaces"
    bin_dir = tmp_path / "bin"
    cwd = tmp_path / "working directory"
    bin_dir.mkdir()
    cwd.mkdir()
    for launcher in LAUNCHERS:
        config = home / f".pi/agent/extensions/subagent.d/{launcher}/config.json"
        config.parent.mkdir(parents=True)
        config.write_text('{"superagents":{"modelTiers":{}}}\n')
    # Match the installed npm Pi layout, including the bundled metadata format.
    real_pi = shutil.which("pi")
    assert real_pi is not None
    package = tmp_path / "pi-package"
    data = package / "node_modules/@earendil-works/pi-ai/dist/providers/data/google-vertex.json"
    data.parent.mkdir(parents=True)
    installed_package = Path(real_pi).resolve().parents[2]
    shutil.copyfile(installed_package / data.relative_to(package), data)
    # CLI は偽で、SDK は実物（起動前の tier の確認が pi-superagents を探し、同梱の tier を確かめる）。
    write_pi_sdk_package(package)
    install_pi_superagents(home / ".pi/agent")
    cli = package / "dist/bundle/cli.js"
    cli.parent.mkdir(parents=True)
    cli.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "print(json.dumps({'args':sys.argv[1:],\n"
        "'project':os.environ.get('GOOGLE_CLOUD_PROJECT'), 'location':os.environ.get('GOOGLE_CLOUD_LOCATION'),\n"
        "'cloud_key_present':'GOOGLE_CLOUD_API_KEY' in os.environ}))\n"
    )
    cli.chmod(0o755)
    (bin_dir / "pi").symlink_to(cli)
    bwrap = bin_dir / "bwrap"
    bwrap.write_text(
        f"#!{sys.executable}\n"
        "import os, sys\n"
        "args = sys.argv[1:]\n"
        "if '--ro-bind-data' in args:\n"
        "    at = args.index('--ro-bind-data')\n"
        "    with os.fdopen(int(args[at+1])) as stream: stream.read()\n"
        "command = args[args.index('--')+1:]\n"
        "os.execvp(command[0], command)\n"
    )
    bwrap.chmod(0o755)
    # These commands must never be invoked by the launchers.
    gcloud = bin_dir / "gcloud"
    gcloud.write_text('#!/bin/sh\necho "gcloud must not run" >&2\nexit 99\n')
    gcloud.chmod(0o755)
    return home, bin_dir, cwd


def _env(sandbox: tuple[Path, Path, Path]) -> dict[str, str]:
    home, bin_dir, _ = sandbox
    env = {**os.environ, "HOME": str(home), "PATH": f"{bin_dir}:{os.environ['PATH']}"}
    for key in (
        "PI_CODING_AGENT_DIR",
        "PI_SUPERAGENTS_LAUNCHER_DRY_RUN",
        "GOOGLE_CLOUD_PROJECT",
        "GCLOUD_PROJECT",
        "GOOGLE_CLOUD_LOCATION",
        "GOOGLE_APPLICATION_CREDENTIALS",
        "GOOGLE_CLOUD_API_KEY",
    ):
        env.pop(key, None)
    return env


def test_retired_launcher_cannot_start_pi(sandbox: tuple[Path, Path, Path]) -> None:
    # 旧ランチャーと設定が HOME に残っても、Vertex の認証保護を通らず Pi を起動させない。
    home, _, cwd = sandbox
    config = home / ".pi/agent/extensions/subagent.d/pigema/config.json"
    config.parent.mkdir(parents=True)
    config.write_text('{"superagents":{"modelTiers":{}}}\n')
    result = subprocess.run(
        [
            "zsh",
            "-c",
            'source "$1" && pi_superagents_exec pigema --provider google-vertex',
            "zsh",
            str(DEVCONTAINER / "pi-superagents-exec.zsh"),
        ],
        cwd=cwd,
        env=_env(sandbox),
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert not result.stdout
    assert result.returncode != 0


def _run(
    sandbox: tuple[Path, Path, Path], launcher: str, *, extra: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["zsh", str(DEVCONTAINER / launcher)],
        cwd=sandbox[2],
        env={**_env(sandbox), **(extra or {})},
        capture_output=True,
        text=True,
        timeout=15,
    )


def _payload(result: subprocess.CompletedProcess[str]) -> dict[str, object]:
    assert result.stdout, result.stderr
    return cast(dict[str, object], json.loads(result.stdout))


def _launcher_model(sandbox: tuple[Path, Path, Path], launcher: str) -> str:
    """起動した fake の Pi の argv から、ランチャーが Pi に渡すモデル ID を読む（モデル名はテストに写さない）。"""
    result = _run(sandbox, launcher)
    assert result.returncode == 0, result.stderr
    args = cast(list[str], _payload(result)["args"])
    return args[args.index("--model") + 1]


# Break caught: a launcher that lets the legacy project or the default beat an explicit project,
# ignores GCLOUD_PROJECT, treats an empty value as set, or leaks the cloud API key into Pi's process
# tree. Every Vertex launcher carries these lines in its own file, so each one is launched.
@pytest.mark.parametrize(
    ("supplied", "project", "location"),
    [
        (
            {
                "GOOGLE_CLOUD_PROJECT": "primary-project",
                "GCLOUD_PROJECT": "legacy-project",
                "GOOGLE_CLOUD_LOCATION": "custom-location",
            },
            "primary-project",
            "custom-location",
        ),
        # location が None: 3 つの変数を外して起動したときと同じ値（既定値をテストに写さない）。
        (
            {"GOOGLE_CLOUD_PROJECT": "", "GCLOUD_PROJECT": "fallback-project", "GOOGLE_CLOUD_LOCATION": ""},
            "fallback-project",
            None,
        ),
    ],
    ids=["explicit", "empty-is-unset"],
)
def test_cloud_defaults_precedence_and_api_key_removal(
    sandbox: tuple[Path, Path, Path], supplied: dict[str, str], project: str, location: str | None
) -> None:
    for launcher in LAUNCHERS:
        expected = location if location is not None else _payload(_run(sandbox, launcher))["location"]
        result = _run(sandbox, launcher, extra={**supplied, "GOOGLE_CLOUD_API_KEY": "synthetic-env-secret"})
        assert result.returncode == 0, (launcher, result.stderr)
        payload = _payload(result)
        assert (payload["project"], payload["location"]) == (project, expected), launcher
        assert payload["cloud_key_present"] is False, launcher
        assert "synthetic-env-secret" not in result.stdout + result.stderr, launcher


def _real_namespace_probe(sandbox: tuple[Path, Path, Path]) -> None:
    """Replace only the TUI/API process, keeping real mounts and child inheritance."""
    bwrap = shutil.which("bwrap")
    assert bwrap is not None
    (sandbox[1] / "bwrap").unlink()
    (sandbox[1] / "bwrap").symlink_to(bwrap)
    cli = (sandbox[1] / "pi").resolve()
    cli.write_text(
        f"#!{sys.executable}\n"
        "import json, os, subprocess, sys\n"
        "from pathlib import Path\n"
        "directory = os.environ.get('PI_CODING_AGENT_DIR') or os.environ['HOME']+'/.pi/agent'\n"
        "auth_path = Path(directory).expanduser().resolve() / 'auth.json'\n"
        "auth = json.loads(auth_path.read_text()) if auth_path.exists() else {}\n"
        "if os.environ.get('TEST_WRITE_STATE') == '1':\n"
        "    (auth_path.parent / 'sessions').mkdir(exist_ok=True)\n"
        "    (auth_path.parent / 'sessions/first.jsonl').write_text('first conversation\\n')\n"
        "    (auth_path.parent / 'settings.json').write_text('{\"theme\":\"saved\"}')\n"
        "    (auth_path.parent / 'settings.json.lock').mkdir(exist_ok=True)\n"
        "try:\n"
        "    with auth_path.open('r+') as stream: stream.write('')\n"
        "    readonly = False\n"
        "except OSError: readonly = auth_path.exists()\n"
        "config = Path(os.environ['HOME'])/'.pi/agent/extensions/subagent/config.json'\n"
        "payload = {'vertex':auth.get('google-vertex'),\n"
        "'other_auth_preserved':auth.get('other-provider')=={'type':'api_key','key':'synthetic-other-secret'},\n"
        "'cloud_key_present':'GOOGLE_CLOUD_API_KEY' in os.environ, 'readonly':readonly,\n"
        "'config':json.loads(config.read_text()) if config.exists() else {},\n"
        "'cwd':os.getcwd(), 'home':os.environ['HOME'], 'other':os.environ.get('TEST_UNRELATED')}\n"
        "child = '--test-child' in sys.argv\n"
        "if not child:\n"
        "    result = subprocess.run([sys.executable, __file__, '--test-child'],\n"
        "        cwd=os.environ.get('TEST_CHILD_CWD'), check=True, capture_output=True, text=True)\n"
        "    payload['child'] = json.loads(result.stdout)\n"
        "print(json.dumps(payload))\n"
        "sys.exit(0 if child else int(os.environ.get('TEST_PI_EXIT', '0')))\n"
    )


# Break caught: overlaying an auth path other than the agent dir Pi reads, keeping the saved Vertex
# key/env or a writable overlay, losing other providers, sharing tier configs, leaking the cloud API
# key, changing saved files, or changing the cwd, HOME, environment, or exit code on the way through
# the real namespace (parent and child). Pi using ADC is checked through the SDK by the ADC test below.
def test_real_namespace_masks_auth_for_parent_and_child_preserving_saved_files(
    sandbox: tuple[Path, Path, Path],
) -> None:
    home, _, cwd = sandbox
    directory = home / ".custom agent"
    directory.mkdir()
    install_pi_superagents(directory)
    auth = directory / "auth.json"
    auth.write_text(
        json.dumps(
            {
                "google-vertex": {
                    "type": "api_key",
                    "key": "synthetic-stored-secret",
                    "env": {
                        "GOOGLE_CLOUD_API_KEY": "synthetic-stored-env-secret",
                        "GOOGLE_CLOUD_PROJECT": "stored-project",
                    },
                },
                "other-provider": {"type": "api_key", "key": "synthetic-other-secret"},
            }
        )
    )
    shared = home / ".pi/agent/extensions/subagent/config.json"
    shared.parent.mkdir(parents=True, exist_ok=True)
    shared.write_text('{"superagents":{"modelTiers":{"shared":"must not be used"}}}')
    config = home / ".pi/agent/extensions/subagent.d/pigemf/config.json"
    # 起動前の tier の確認（#758）に確かめる tier を渡さないよう、tier を空にする（同梱の tier も空）。
    # 共有の設定とは tier 以外のキーで区別する。
    launcher_config: dict[str, object] = {"superagents": {"modelTiers": {}, "tools": ["distinct-launcher-tool"]}}
    config.write_text(json.dumps(launcher_config))
    before = {path: path.read_bytes() for path in home.rglob("*") if path.is_file()}
    _real_namespace_probe(sandbox)
    result = _run(
        sandbox,
        "pigemf",
        extra={
            "PI_CODING_AGENT_DIR": "~/.custom agent",
            "GOOGLE_CLOUD_API_KEY": "synthetic-env-secret",
            "TEST_UNRELATED": "keep me",
            "TEST_PI_EXIT": "37",
        },
    )
    assert result.returncode == 37, result.stderr
    payload = _payload(result)
    assert payload["cwd"] == str(cwd)
    for observed in (payload, payload["child"]):
        assert isinstance(observed, dict)
        # 保存済みの Vertex の値は、すべて "stored" を含む。
        assert observed["vertex"] is not None
        assert "stored" not in json.dumps(observed["vertex"])
        assert observed["other_auth_preserved"] is True
        assert observed["readonly"] is True
        assert observed["cloud_key_present"] is False
        assert observed["config"] == launcher_config
        assert observed["home"] == str(home)
        assert observed["other"] == "keep me"
    assert {path: path.read_bytes() for path in before} == before
    assert "secret" not in result.stdout + result.stderr


# Break caught: masking the whole agent directory drops fresh non-auth state
# and puts shared settings locks in a private namespace rather than on the host.
def test_nonauth_state_and_settings_lock_remain_host_backed(sandbox: tuple[Path, Path, Path]) -> None:
    directory = sandbox[0] / ".pi/agent"
    auth = directory / "auth.json"
    auth.write_text("{}")
    _real_namespace_probe(sandbox)
    result = _run(sandbox, "pigemf", extra={"TEST_WRITE_STATE": "1"})
    assert result.returncode == 0, result.stderr
    assert (directory / "sessions/first.jsonl").read_text() == "first conversation\n"
    assert json.loads((directory / "settings.json").read_text()) == {"theme": "saved"}
    assert (directory / "settings.json.lock").is_dir()
    assert auth.read_text() == "{}"


# Break caught: competing initializers replace saved auth or leave invalid JSON,
# world-readable state, or staging files behind during simultaneous starts.
def test_concurrent_launchers_initialize_only_empty_missing_auth(sandbox: tuple[Path, Path, Path]) -> None:
    auth = sandbox[0] / ".pi/agent/auth.json"

    def launch(launcher: str) -> subprocess.CompletedProcess[str]:
        return _run(sandbox, launcher)

    with ThreadPoolExecutor(max_workers=len(LAUNCHERS)) as pool:
        results = list(pool.map(launch, LAUNCHERS))
    for result in results:
        assert result.returncode == 0, result.stderr
    assert json.loads(auth.read_text()) == {}
    # group・other が読めない（後で /login が秘密を書くファイル）。
    assert auth.stat().st_mode & 0o077 == 0
    assert not list(auth.parent.glob(".pi-vertex-mount-*"))


# Break caught: falling back on {}, printing parser messages that quote auth.json,
# or launching Pi after malformed saved config. Node quotes only the text around the
# error position, so the value is left unquoted (a hand-edit mistake) right there.
def test_invalid_auth_configuration_fails_closed_without_secret_output(sandbox: tuple[Path, Path, Path]) -> None:
    auth = sandbox[0] / ".pi/agent/auth.json"
    content = '{"google-vertex":{"type":"api_key","key":synthetic-secret}}'
    auth.write_text(content)
    result = _run(sandbox, "pigemf")
    assert result.returncode != 0
    assert not result.stdout
    assert "synthetic" not in result.stderr
    assert auth.read_text() == content


def _catalog(sandbox: tuple[Path, Path, Path]) -> Path:
    package = (sandbox[1] / "pi").resolve().parents[2]
    return package / "node_modules/@earendil-works/pi-ai/dist/providers/data/google-vertex.json"


def _used_vertex_models(sandbox: tuple[Path, Path, Path], launcher: str) -> list[str]:
    """親 Pi の --model と、リポジトリの tier が使う google-vertex のモデル ID（値はテストに写さない）。"""
    tiers = json.loads((DEVCONTAINER / f"pi-superagents/{launcher}.json").read_text())["superagents"]["modelTiers"]
    used = [_launcher_model(sandbox, launcher)]
    for tier in tiers.values():
        provider, _, model = tier["model"].partition("/")
        if provider == "google-vertex" and model not in used:
            used.append(model)
    return used


# Break caught: allowing Pi fuzzy matching/custom metadata when an exact ID is absent,
# checking only some of the models (the parent model or a child tier model), or the helper's
# Vertex model list drifting from the launcher's --model and tier config. pigemp passes its
# parent model second in that list, so checking only the first ID is caught too.
def test_missing_any_used_vertex_model_stops_before_pi(sandbox: tuple[Path, Path, Path]) -> None:
    catalog = _catalog(sandbox)
    original = catalog.read_text()
    # 対照: catalog がそろっていれば Pi に届く（止まった理由を文言ではなくこの対照で決める）。
    control = _run(sandbox, "pigemp")
    assert control.returncode == 0, control.stderr
    assert _payload(control)["args"]
    for model in _used_vertex_models(sandbox, "pigemp"):
        data = json.loads(original)
        del data["google-vertex"][f"chat:{model}"]
        catalog.write_text(json.dumps(data))
        result = _run(sandbox, "pigemp")
        assert result.returncode != 0, model
        assert not result.stdout, model


def _native_namespace_probe(sandbox: tuple[Path, Path, Path], body: str) -> None:
    """Exercise native auth consumers in both processes; replace only network boundaries."""
    bwrap = shutil.which("bwrap")
    real_pi = shutil.which("pi")
    assert bwrap is not None and real_pi is not None
    (sandbox[1] / "bwrap").unlink()
    (sandbox[1] / "bwrap").symlink_to(bwrap)
    package = Path(real_pi).resolve().parents[2]
    probe = sandbox[2].parent / "native-request-probe.mjs"
    probe.write_text(
        """
import { pathToFileURL, fileURLToPath } from 'node:url';
import { join } from 'node:path';
import { execFileSync } from 'node:child_process';
const [packageDir] = process.argv.slice(2);
// Never consult real ambient credentials. The probe is online only through fake fetch.
const allowed = new Set(['HOME', 'PATH', 'PI_CODING_AGENT_DIR',
    'GOOGLE_APPLICATION_CREDENTIALS', 'GOOGLE_CLOUD_PROJECT',
    'GCLOUD_PROJECT', 'GOOGLE_CLOUD_LOCATION']);
for (const name of Object.keys(process.env)) {
    if (!allowed.has(name)) delete process.env[name];
}
const load = file => import(pathToFileURL(join(packageDir, file)).href);
const authFile = join(process.env.PI_CODING_AGENT_DIR, 'auth.json');
const { AuthStorage } = await load('dist/core/auth-storage.js');
const storage = AuthStorage.create(authFile);
"""
        + body
        + """
if (!process.argv.includes('--test-child')) {
    observation.child = JSON.parse(execFileSync(process.execPath,
        [fileURLToPath(import.meta.url), packageDir, ...process.argv.slice(3), '--test-child'],
        {cwd: '/', env: process.env, encoding: 'utf8', timeout: 10000}));
}
console.log(JSON.stringify(observation));
"""
    )
    cli = (sandbox[1] / "pi").resolve()
    cli.write_text("#!/bin/sh\nexec " + shlex.join(["node", str(probe), str(package)]) + ' "$@"\n')


# Break caught: retaining OAuth in a readonly snapshot lets native startup/request
# auth rotate tokens whose replacements cannot be saved, including in child Pi.
# The tokens have not expired: OAuth is dropped regardless of its expiry.
def test_native_oauth_refresh_and_request_do_not_consume_saved_tokens(sandbox: tuple[Path, Path, Path]) -> None:
    auth = sandbox[0] / ".pi/agent/auth.json"
    oauth = {
        "type": "oauth",
        "access": "synthetic-old-access",
        "refresh": "synthetic-old-refresh",
        "expires": 4102444800000,
    }
    auth.write_text(
        json.dumps(
            {
                "xai": oauth,
                "openai-codex": oauth,
                "custom-oauth": oauth,
                "other-provider": {"type": "api_key", "key": "synthetic-other-secret"},
            }
        )
    )
    before = auth.read_bytes()
    _native_namespace_probe(
        sandbox,
        """
let refreshCalls = 0;
globalThis.fetch = async input => {
    const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
    if (['https://auth.x.ai/oauth2/token', 'https://auth.openai.com/oauth/token'].includes(url)) {
        refreshCalls++;
        const access = 'synthetic.' + Buffer.from(JSON.stringify({
            'https://api.openai.com/auth': {chatgpt_account_id: 'synthetic-account'}
        })).toString('base64') + '.synthetic';
        return new Response(JSON.stringify({access_token: access,
            refresh_token: 'synthetic-new-refresh', expires_in: 3600}),
            {status: 200, headers: {'content-type': 'application/json'}});
    }
    return new Response('{}', {status: 404});
};
const { ModelRuntime } = await load('dist/core/model-runtime.js');
const runtime = await ModelRuntime.create({allowModelNetwork: false, refreshOnCreate: false});
const refreshed = await runtime.refresh({signal: AbortSignal.timeout(5000)});
const providers = ['xai', 'openai-codex'];
let requestAuthAvailable = false;
let requestAuthFailed = false;
for (const provider of providers) {
    const model = runtime.models.getModels().find(model => model.provider === provider);
    if (!model) throw new Error('native OAuth model missing');
    try {
        const resolved = await runtime.models.getAuth(model);
        requestAuthAvailable = requestAuthAvailable || !!resolved;
    } catch {
        requestAuthFailed = true;
    }
}
const observation = {
    refreshCalls, requestAuthAvailable, requestAuthFailed,
    refreshErrors: providers.filter(provider => refreshed.errors.has(provider)),
    oauthVisible: (await storage.list()).some(entry => entry.type === 'oauth'),
    otherKeyPreserved: (await storage.read('other-provider'))?.key === 'synthetic-other-secret'
};
""",
    )
    result = _run(sandbox, "pigemf")
    assert result.returncode == 0, result.stderr
    payload = _payload(result)
    for observed in (payload, payload["child"]):
        assert isinstance(observed, dict)
        assert observed["refreshCalls"] == 0
        assert observed["refreshErrors"] == []
        assert observed["requestAuthAvailable"] is False
        assert observed["requestAuthFailed"] is False
        assert observed["oauthVisible"] is False
        assert observed["otherKeyPreserved"] is True
    assert auth.read_bytes() == before
    assert "synthetic-old" not in result.stdout + result.stderr
    assert "synthetic-new" not in result.stdout + result.stderr
    assert "synthetic-other-secret" not in result.stdout + result.stderr


# Break caught: treating an empty process ADC path as set and discarding the saved one,
# leaving it only in marker.env (which native resolution does not forward), overriding an
# explicit process path, or letting the saved key reach the SDK.
@pytest.mark.parametrize("supplied", ("", "explicit"), ids=["empty", "explicit"])
def test_native_vertex_sdk_receives_saved_or_explicit_adc_path(
    sandbox: tuple[Path, Path, Path], supplied: str
) -> None:
    directory = sandbox[0] / ".pi/agent"
    saved_path = str(sandbox[2] / "saved ADC with spaces.json")
    explicit_path = str(sandbox[2] / "different explicit ADC.json")
    credential = {
        "type": "api_key",
        "key": "synthetic-saved-key-secret",
        "env": {"GOOGLE_CLOUD_API_KEY": "synthetic-saved-env-secret", "GOOGLE_APPLICATION_CREDENTIALS": saved_path},
    }
    auth = directory / "auth.json"
    auth.write_text(json.dumps({"google-vertex": credential}))
    (directory / "models.json").write_text('{"providers":{"google-vertex":{"apiKey":"synthetic-model-secret"}}}')
    before = auth.read_bytes()
    _native_namespace_probe(
        sandbox,
        """
const { registerHooks } = await import('node:module');
const sdkUrl = pathToFileURL(join(packageDir, 'node_modules/@google/genai/dist/node/index.mjs')).href;
const wrapper = `export * from ${JSON.stringify(sdkUrl)};
import { GoogleGenAI as RealClient } from ${JSON.stringify(sdkUrl)};
export class GoogleGenAI extends RealClient {
    constructor(options) {
        super(options);
        globalThis.sdkOptions = {
            keyFilename: options.googleAuthOptions?.keyFilename ?? null, apiKeyPresent: !!options.apiKey
        };
        this.models.generateContentStream = async () => (async function* () {
            yield {candidates: [{content: {parts: [{text: 'synthetic reply'}]}, finishReason: 'STOP'}],
                usageMetadata: {promptTokenCount: 1, candidatesTokenCount: 1, totalTokenCount: 2}};
        })();
    }
}`;
registerHooks({resolve(specifier, context, next) {
    if (specifier === '@google/genai') {
        return {url: 'data:text/javascript,' + encodeURIComponent(wrapper), shortCircuit: true};
    }
    return next(specifier, context);
}});
globalThis.fetch = async () => {throw new Error('external network forbidden');};
const { ModelConfig } = await load('dist/core/model-config.js');
const { composeModelProvider } = await load('dist/core/provider-composer.js');
const { createModels } = await load('node_modules/@earendil-works/pi-ai/dist/models.js');
const { googleVertexProvider } = await load('node_modules/@earendil-works/pi-ai/dist/providers/google-vertex.js');
const config = await ModelConfig.load(join(process.env.PI_CODING_AGENT_DIR, 'models.json'));
const provider = composeModelProvider('google-vertex', googleVertexProvider(), config);
const models = createModels({credentials: storage, authContext: {
    env: async name => process.env[name],
    fileExists: async () => {throw new Error('launcher must not probe ADC');}
}});
models.setProvider(provider);
const modelId = process.argv[process.argv.indexOf('--model') + 1];
const model = provider.getModels().find(model => model.id === modelId);
if (!model) throw new Error('native Vertex model missing');
const resolution = await models.getAuth(model);
const response = await provider.streamSimple(model,
    {messages: [{role: 'user', content: 'synthetic probe', timestamp: 0}]},
    {...resolution.auth, env: resolution.env, reasoning: 'high'}).result();
const observation = {sdk: globalThis.sdkOptions, stopReason: response.stopReason};
""",
    )
    extra = {
        "GOOGLE_CLOUD_API_KEY": "synthetic-env-secret",
        "GOOGLE_APPLICATION_CREDENTIALS": explicit_path if supplied == "explicit" else "",
    }
    result = _run(sandbox, "pigemf", extra=extra)
    assert result.returncode == 0, result.stderr
    payload = _payload(result)
    expected_path = explicit_path if supplied == "explicit" else saved_path
    for observed in (payload, payload["child"]):
        assert isinstance(observed, dict)
        assert observed["stopReason"] == "stop"
        assert observed["sdk"] == {"keyFilename": expected_path, "apiKeyPresent": False}
    assert auth.read_bytes() == before
    assert "secret" not in result.stdout + result.stderr


# Break caught: inherited relative agent directory resolves against a child's
# different cwd and escapes the launcher's auth overlay.
def test_relative_agent_dir_stays_fixed_when_a_child_changes_cwd(sandbox: tuple[Path, Path, Path]) -> None:
    directory = sandbox[2] / "relative agent"
    directory.mkdir()
    install_pi_superagents(directory)
    (directory / "auth.json").write_text('{"other-provider":{"type":"api_key","key":"synthetic-other-secret"}}')
    _real_namespace_probe(sandbox)
    result = _run(sandbox, "pigemf", extra={"PI_CODING_AGENT_DIR": "relative agent", "TEST_CHILD_CWD": "/"})
    assert result.returncode == 0, result.stderr
    child = _payload(result)["child"]
    assert isinstance(child, dict)
    # 子が launcher の overlay（この auth.json の中身）を読み取り専用で見る。
    assert child["other_auth_preserved"] is True
    assert child["readonly"] is True
