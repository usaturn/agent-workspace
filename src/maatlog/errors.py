from collections.abc import Sequence

from pydantic import BaseModel, ConfigDict
from sphinx.errors import SphinxError


class Diagnostic(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    code: str
    message: str
    source: str | None = None
    line: int | None = None
    field: str | None = None
    value: str | None = None
    expected: str | None = None


def diagnostic_sort_key(diagnostic: Diagnostic) -> tuple[str, int, str]:
    return (diagnostic.source or "", diagnostic.line if diagnostic.line is not None else -1, diagnostic.code)


def format_diagnostic(diagnostic: Diagnostic) -> str:
    location = ""
    if diagnostic.source is not None:
        location = diagnostic.source
        if diagnostic.line is not None:
            location = f"{location}:{diagnostic.line}"
        location = f"{location}: "

    details: list[str] = []
    if diagnostic.field is not None:
        details.append(f"field={diagnostic.field}")
    if diagnostic.value is not None:
        details.append(f"value={diagnostic.value}")
    if diagnostic.expected is not None:
        details.append(f"expected={diagnostic.expected}")
    suffix = f" ({', '.join(details)})" if details else ""
    return f"{location}[{diagnostic.code}] {diagnostic.message}{suffix}"


class MaatlogBuildError(SphinxError):
    category = "MaatLog build error"

    def __init__(self, diagnostics: Sequence[Diagnostic]) -> None:
        self.diagnostics = tuple(sorted(diagnostics, key=diagnostic_sort_key))
        super().__init__("\n".join(format_diagnostic(item) for item in self.diagnostics))
