"""The API announces the version of ``pyproject.toml`` (Git Flow, tags ``vX.Y.Z``).

``pyproject.toml`` is the reference. ``app/main.py`` repeats it because the Docker image installs
neither the project nor ``pyproject.toml``: this test fails if the two ever differ.
"""

import tomllib
from pathlib import Path

from fastapi.testclient import TestClient

PYPROJECT = Path(__file__).resolve().parents[1] / "pyproject.toml"


def test_la_version_de_l_api_est_celle_du_pyproject(client: TestClient) -> None:
    attendue = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]["version"]

    assert client.get("/openapi.json").json()["info"]["version"] == attendue
