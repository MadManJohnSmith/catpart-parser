"""Prototipo D1 (catpart_diff): un diff de un archivo consigo mismo no
reporta cambios en ninguna seccion que se pudo calcular."""

import importlib.util
from pathlib import Path

import pytest

from fixtures_gen import build_fixture

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "triage" / "catpart_diff.py"


def _load_diff_module():
    spec = importlib.util.spec_from_file_location("catpart_diff", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(name="diff_module")
def diff_module_fixture():
    return _load_diff_module()


def test_self_diff_reports_no_changes(tmp_path, diff_module):
    part = tmp_path / "self.CATPart"
    part.write_bytes(build_fixture("part", seed=3, variant="geometry"))
    rep = diff_module.build_report(part, part)

    fa, fb = rep["file"]["a"], rep["file"]["b"]
    assert fa["status"] == "ok"
    for key in ("size", "sha256", "detected_version", "document_name"):
        assert fa[key] == fb[key]

    cont = rep["containers"]
    assert cont["status"] == "ok"
    assert cont["added"] == [] and cont["removed"] == [] and cont["changed"] == {}

    geo = rep["geometry"]
    assert geo["status"] == "ok"
    assert geo["diff"]["vertex_count"]["changed"] is False
    assert geo["diff"]["triangle_count"]["changed"] is False
    if "distance" in geo:
        # mismo archivo: distancia maxima y media 0 en ambas direcciones
        assert geo["distance"]["a_to_b"]["max"] == 0.0
        assert geo["distance"]["b_to_a"]["max"] == 0.0
