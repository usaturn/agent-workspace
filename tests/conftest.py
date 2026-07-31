from collections.abc import Mapping, Sequence
from io import StringIO
from pathlib import Path
from typing import Protocol

import pytest
from sphinx.application import Sphinx


class SphinxFactory(Protocol):
    def __call__(
        self,
        *,
        files: Mapping[str, str | bytes],
        source_date_epoch: str = "1785542400",
        config: Mapping[str, object] | None = None,
        builder: str = "html",
        extensions: Sequence[str] | None = None,
        conf_py_prefix: str = "",
    ) -> Sphinx: ...


@pytest.fixture
def make_sphinx(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SphinxFactory:
    project_number = 0

    def factory(
        *,
        files: Mapping[str, str | bytes],
        source_date_epoch: str = "1785542400",
        config: Mapping[str, object] | None = None,
        builder: str = "html",
        extensions: Sequence[str] | None = None,
        conf_py_prefix: str = "",
    ) -> Sphinx:
        nonlocal project_number
        project_number += 1
        root = tmp_path / f"project-{project_number}"
        srcdir = root / "source"
        srcdir.mkdir(parents=True)
        supplied_files = dict(files)
        docnames = sorted(
            Path(name).with_suffix("").as_posix()
            for name in supplied_files
            if Path(name).suffix in {".rst", ".md"} and name != "index.rst"
        )
        if "index.rst" not in supplied_files:
            entries = "\n".join(f"   {docname}" for docname in docnames)
            supplied_files["index.rst"] = f"Root\n====\n\n.. toctree::\n\n{entries}\n"

        extension_list = ["maatlog", *(extensions or ())]
        config_lines = [
            conf_py_prefix.rstrip(),
            f"extensions = {list(extension_list)!r}",
            "source_suffix = {'.rst': 'restructuredtext', '.md': 'markdown'}",
            "root_doc = 'index'",
        ]
        config_lines = [line for line in config_lines if line]
        for name, value in (config or {}).items():
            config_lines.append(f"{name} = {value!r}")
        (srcdir / "conf.py").write_text("\n".join(config_lines) + "\n", encoding="utf-8")
        for name, content in supplied_files.items():
            target = srcdir / name
            target.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(content, bytes):
                target.write_bytes(content)
            else:
                target.write_text(content, encoding="utf-8")

        monkeypatch.setenv("SOURCE_DATE_EPOCH", source_date_epoch)
        return Sphinx(
            str(srcdir),
            str(srcdir),
            str(root / "output"),
            str(root / "doctrees"),
            builder,
            status=StringIO(),
            warning=StringIO(),
            warningiserror=True,
            freshenv=True,
        )

    return factory
