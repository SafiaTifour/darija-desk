"""Package metadata smoke test."""

from importlib.metadata import version

import pytest

import darijadesk


@pytest.mark.unit
def test_version_matches_distribution_metadata() -> None:
    assert darijadesk.__version__ == version("darijadesk")
