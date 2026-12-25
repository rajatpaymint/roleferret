from pipeline.sources import registry


def test_known_sources_registered():
    for ats in ("greenhouse", "lever", "ashby", "getro"):
        assert ats in registry.FETCHERS
        assert callable(registry.FETCHERS[ats])


def test_util_and_registry_not_registered():
    assert "util" not in registry.FETCHERS
    assert "registry" not in registry.FETCHERS


def test_fetcher_is_module_fetch():
    from pipeline.sources import greenhouse
    assert registry.FETCHERS["greenhouse"] is greenhouse.fetch
    assert greenhouse.ATS == "greenhouse"


def test_fetch_module_uses_registry():
    fetch = pytest.importorskip("pipeline.fetch")  # pipeline.fetch arrives in Task 5
    assert fetch.FETCHERS is registry.FETCHERS


# ---- isolation of broken modules ----
import sys
import textwrap

import pytest


def _make_pkg(tmp_path, name, modules):
    pkg = tmp_path / name
    pkg.mkdir()
    (pkg / "__init__.py").write_text("")
    for mod, src in modules.items():
        (pkg / f"{mod}.py").write_text(textwrap.dedent(src))
    return pkg


@pytest.fixture
def tmp_pkg(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(tmp_path))
    made = []

    def make(name, modules):
        made.append(name)
        return _make_pkg(tmp_path, name, modules)

    yield make
    for name in made:
        for key in [k for k in sys.modules if k == name or k.startswith(name + ".")]:
            del sys.modules[key]


GOOD = """
ATS = "goodats"
def fetch(token, company, client):
    return []
"""


def test_build_registry_isolates_broken_modules(tmp_pkg):
    tmp_pkg("regpkg_broken", {
        "good": GOOD,
        "syntax": "ATS = 'x'\ndef fetch(:\n",
        "badimport": "import no_such_module_xyz\nATS = 'y'\ndef fetch(t, c, cl):\n    return []\n",
        "_private": "raise RuntimeError('never imported')\n",
    })
    fetchers, broken = registry.build_registry("regpkg_broken")
    assert set(fetchers) == {"goodats"}
    assert set(broken) == {"syntax", "badimport"}
    assert "SyntaxError" in broken["syntax"]
    assert "no_such_module_xyz" in broken["badimport"]


def test_build_registry_duplicate_ats_still_raises(tmp_pkg):
    tmp_pkg("regpkg_dup", {"a": GOOD, "b": GOOD})
    with pytest.raises(RuntimeError, match="duplicate ATS 'goodats'"):
        registry.build_registry("regpkg_dup")


def test_real_registry_has_no_broken_modules():
    assert isinstance(registry.BROKEN, dict)
    assert registry.BROKEN == {}
