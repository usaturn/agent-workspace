from maatlog.errors import Diagnostic, MaatlogBuildError


def test_build_error_sorts_diagnostics_by_source_line_and_code():
    error = MaatlogBuildError(
        [
            Diagnostic(code="z", message="last", source="a", line=2),
            Diagnostic(code="a", message="first", source="a", line=2),
            Diagnostic(code="b", message="middle", source="a", line=1),
        ]
    )

    assert [item.code for item in error.diagnostics] == ["b", "a", "z"]
