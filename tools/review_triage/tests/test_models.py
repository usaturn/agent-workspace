from tools.review_triage import models


def test_package_imports() -> None:
    assert models.API_ENDPOINT == "https://api.typesafe.ai/v1/systemone"
