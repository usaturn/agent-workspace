"""A fake Pi CLI that writes only what the pi-lens extension writes, where pi-lens 4.4.3 writes it.

pi-lens keeps its machine-global directory (logs, managed tools, the instance registry) in
``PI_LENS_HOME`` when it is set. Without it, a cwd under ``os.tmpdir()`` sends the logs to
``<cwd>/.pi-lens-probe-home`` (``computeProbeHomeDir`` in pi-lens' dist). The tests that use this
fake give the runner an output directory under pytest's ``tmp_path``, so its worktree is under the
temporary directory, and the fake takes that branch without checking where the cwd is. It sends
nothing to a model and prints no events.
"""

import sys

_PROGRAM = """
import datetime, os, pathlib, sys

sys.stdin.read()
args = sys.argv[1:]
configured = os.environ.get("PI_LENS_HOME", "").strip()
home = pathlib.Path(configured) if configured else pathlib.Path.cwd() / ".pi-lens-probe-home"
(home / "logs").mkdir(parents=True, exist_ok=True)
(home / "latency.log").write_text("{}\\n", encoding="utf-8")
day = datetime.datetime.now(datetime.UTC).date().isoformat()
(home / "logs" / f"{day}.jsonl").write_text("{}\\n", encoding="utf-8")
if "--fake-write" in args:
    pathlib.Path(args[args.index("--fake-write") + 1]).write_text("reviewer\\n", encoding="utf-8")
"""


def fake_pi_command(*, write: str | None = None) -> list[str]:
    """``Agent.command`` for the fake; arguments the Pi adapter appends after it are ignored.

    ``write`` is a path relative to the cwd that the fake also creates, standing in for a file
    the reviewer itself writes into the worktree.
    """
    return [sys.executable, "-c", _PROGRAM, *(["--fake-write", write] if write is not None else [])]
