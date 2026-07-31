import pytest
from pydantic import BaseModel, ValidationError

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


def test_diagnostic_is_a_frozen_pydantic_model():
    diagnostic = Diagnostic(code="code", message="message")

    assert isinstance(diagnostic, BaseModel)
    with pytest.raises(ValidationError, match="Instance is frozen"):
        field_name = "message"
        setattr(diagnostic, field_name, "changed")


def test_diagnostic_forbids_extra_fields():
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        Diagnostic.model_validate(
            {"code": "code", "message": "message", "unexpected": True}
        )
