import json

import pytest

from pipeline.normalize import normalize_source_url, source_id

from .conftest import FIXTURES

VECTORS = json.loads((FIXTURES / "normalize_vectors.json").read_text(encoding="utf-8"))["vectors"]


@pytest.mark.parametrize("vector", VECTORS, ids=[v["input"] for v in VECTORS])
def test_shared_vectors(vector):
    assert normalize_source_url(vector["input"]) == vector["normalized"]
    assert source_id(vector["input"]) == vector["id"]


def test_vector_file_is_not_empty():
    assert len(VECTORS) >= 19


@pytest.mark.parametrize(
    "bad", ["", "   ", "example.org/cal.ics", "ftp://example.org/a.ics", "https:///path", "javascript:alert(1)"]
)
def test_invalid_links_raise(bad):
    with pytest.raises(ValueError):
        normalize_source_url(bad)
