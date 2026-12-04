"""Regression tests for Ravencolonial construction types and orbital allowlist parity."""

from __future__ import annotations

import importlib
import importlib.util
import sys
import tkinter as tk
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any, Dict, Iterator, List, Optional
from unittest.mock import MagicMock

import pytest

from RavenColonail_EDMC.orbital_allowlist import (
    ORBITAL_BUILD_TYPES,
    is_orbital_build_type,
    normalize_build_type,
)

# Canonical 55 real site types from RavenColonialWeb src/site-data.ts (orbital flag + subTypes).
EXPECTED_ORBITAL_CATEGORIES: Dict[str, set[str]] = {
    "Tier 3: Ocellus Starport": {"ocellus"},
    "Tier 3: Orbis Starport": {"apollo", "artemis"},
    "Tier 3: Dodec Starport": {"dodec", "quint_truss", "dec_truss"},
    "Tier 2: Coriolis Starport": {"no_truss", "dual_truss", "quad_truss"},
    "Tier 2: Asteroid Starport": {"asteroid"},
    "Tier 1: Civilian Outpost": {"vesta"},
    "Tier 1: Commercial Outpost": {"plutus"},
    "Tier 1: Industrial Outpost": {"vulcan"},
    "Tier 1: Military Outpost": {"nemesis"},
    "Tier 1: Scientific Outpost": {"prometheus"},
    "Tier 1: Pirate Outpost": {"dysnomia"},
    "Tier 1: Satellite Installation": {"angelia", "eirene", "hermes"},
    "Tier 1: Communication Installation": {"aletheia", "pistis", "soter"},
    "Tier 1: Space Farm": {"demeter"},
    "Tier 1: Pirate Base Installation": {"apate", "laverna"},
    "Tier 1: Mining/Industrial Installation": {"euthenia", "phorcys"},
    "Tier 1: Relay Installation": {"enodia", "ichnaea"},
    "Tier 2: Military Installation": {"alastor", "vacuna"},
    "Tier 2: Security Installation": {"dicaeosyne", "eunomia", "nomos", "poena"},
    "Tier 2: Government Installation": {"harmonia"},
    "Tier 2: Medical Installation": {"asclepius", "eupraxia"},
    "Tier 2: Research Installation": {"astraeus", "coeus", "dione", "dodona"},
    "Tier 2: Tourist Installation": {"hedone", "opora", "pasithea"},
    "Tier 2: Space Bar Installation": {"bacchus", "dionysus"},
}

EXPECTED_SURFACE_CATEGORIES: Dict[str, set[str]] = {
    "Tier 3: Large Planetary Port": {"aphrodite", "hera", "poseidon", "zeus"},
    "Tier 1: Civilian Surface Outpost": {
        "atropos",
        "clotho",
        "decima",
        "hestia",
        "lachesis",
        "nona",
    },
    "Tier 1: Industrial Surface Outpost": {
        "bia",
        "hephaestus",
        "mefitis",
        "opis",
        "ponos",
        "tethys",
    },
    "Tier 1: Scientific Surface Outpost": {
        "ananke",
        "antevorta",
        "fauna",
        "necessitas",
        "porrima",
        "providentia",
    },
    "Tier 1: Agriculture Settlement: Small": {"consus"},
    "Tier 1: Agriculture Settlement: Medium": {"annona", "picumnus"},
    "Tier 1: Mining Settlement: Small": {"ourea"},
    "Tier 1: Mining Settlement: Medium": {"mantus", "orcus"},
    "Tier 1: Industrial Settlement: Small": {"fontus"},
    "Tier 1: Industrial Settlement: Medium": {"meteope", "minthe", "palici"},
    "Tier 1: Military Settlement: Small": {"ioke"},
    "Tier 1: Military Settlement: Medium": {"bellona", "enyo", "polemos"},
    "Tier 2: Agriculture Settlement: Large": {"ceres", "fornax"},
    "Tier 2: Mining Settlement: Large": {"aerecura", "erebus"},
    "Tier 2: Industrial Settlement: Large": {"gaea"},
    "Tier 2: Military Settlement: Large": {"minerva"},
    "Tier 2: Bio Settlement: Small": {"pheobe"},
    "Tier 2: Bio Settlement: Medium": {"asteria", "caerus"},
    "Tier 2: Bio Settlement: Large": {"chronos"},
    "Tier 2: Tourist Settlement: Small": {"aergia"},
    "Tier 2: Tourist Settlement: Medium": {"comus", "gelos"},
    "Tier 2: Tourist Settlement: Large": {"fufluns"},
    "Tier 2: Extraction Hub": {"tartarus"},
    "Tier 2: Civilian Hub": {"aegle"},
    "Tier 2: Exploration Hub": {"tellus_e"},
    "Tier 2: Outpost Hub": {"io"},
    "Tier 2: Scientific Hub": {"athena", "caelus"},
    "Tier 2: Military Hub": {"alala", "ares"},
    "Tier 2: Refinery Hub": {"silenus"},
    "Tier 2: High Tech Hub": {"janus"},
    "Tier 2: Industrial Hub": {"eunostus", "molae", "tellus_i"},
}


@pytest.fixture
def dialog_module(monkeypatch: pytest.MonkeyPatch) -> Iterator[ModuleType]:
    """Import ``create_project_dialog`` in an isolated package with EDMC runtime modules stubbed."""
    settings = SimpleNamespace(
        get_str=lambda key: "",
        get_bool=lambda key, **kwargs: False,
        shutting_down=False,
    )
    stubs = {
        "config": {"appname": "test", "config": settings},
        "companion": {"CAPIData": object},
        "l10n": {"translations": SimpleNamespace(tl=lambda text, **kwargs: text)},
        "plug": {"show_error": lambda message: None},
        "myNotebook": {"Frame": tk.Frame, "Notebook": tk.Frame},
        "timeout_session": {"new_session": lambda **kwargs: SimpleNamespace(headers={})},
    }
    for name, attributes in stubs.items():
        module = ModuleType(name)
        module.__dict__.update(attributes)
        monkeypatch.setitem(sys.modules, name, module)

    root = Path(__file__).resolve().parents[1]
    package_name = "_construction_types_plugin"
    spec = importlib.util.spec_from_file_location(
        package_name,
        root / "__init__.py",
        submodule_search_locations=[str(root)],
    )
    assert spec is not None and spec.loader is not None
    package = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, package_name, package)
    spec.loader.exec_module(package)
    try:
        yield importlib.import_module(f"{package_name}.create_project_dialog")
    finally:
        for name in list(sys.modules):
            if name == package_name or name.startswith(f"{package_name}."):
                del sys.modules[name]


class _FakeVar:
    """Minimal StringVar stand-in for headless unit tests."""

    def __init__(self, value: str = "") -> None:
        """Initialize the fake variable."""
        self._value = value

    def get(self) -> str:
        """Return stored string value."""
        return self._value

    def set(self, value: str) -> None:
        """Update stored string value."""
        self._value = value


def test_all_55_construction_types_match_canonical_catalog(dialog_module: ModuleType) -> None:
    """Every category and canonical API buildType matches RavenColonialWeb site-data."""
    construction_types = dialog_module.CONSTRUCTION_TYPES
    expected_all = {**EXPECTED_ORBITAL_CATEGORIES, **EXPECTED_SURFACE_CATEGORIES}
    assert len(expected_all) == 55
    assert set(construction_types.keys()) == set(expected_all.keys())

    seen_codes: Dict[str, str] = {}
    for category, expected_codes in expected_all.items():
        models = construction_types[category]
        actual_codes = set(models.values())
        assert actual_codes == expected_codes, f"Mismatch for {category}: {actual_codes} != {expected_codes}"
        for model_name, api_code in models.items():
            assert model_name.strip() == model_name and model_name
            assert api_code == api_code.strip().lower() and api_code
            assert api_code not in seen_codes, (
                f"Duplicate buildType {api_code!r} in {category!r} and {seen_codes[api_code]!r}"
            )
            seen_codes[api_code] = category

    assert len(seen_codes) == 110


def test_minerva_and_gaea_large_settlements_are_not_swapped(dialog_module: ModuleType) -> None:
    """Minerva is Tier 2 Large Military Settlement and Gaea is Tier 2 Large Industrial Settlement."""
    construction_types = dialog_module.CONSTRUCTION_TYPES
    resolve = dialog_module.resolve_construction_type

    assert construction_types["Tier 2: Military Settlement: Large"] == {"Minerva": "minerva"}
    assert construction_types["Tier 2: Industrial Settlement: Large"] == {"Gaea": "gaea"}
    assert resolve("minerva") == ("Tier 2: Military Settlement: Large", "Minerva")
    assert resolve("gaea") == ("Tier 2: Industrial Settlement: Large", "Gaea")


def test_pheobe_and_tellus_hub_codes_match_ravencolonial(dialog_module: ModuleType) -> None:
    """Small Bio uses 'pheobe' and Exploration/Industrial Tellus hubs use 'tellus_e'/'tellus_i'."""
    construction_types = dialog_module.CONSTRUCTION_TYPES
    resolve = dialog_module.resolve_construction_type

    assert construction_types["Tier 2: Bio Settlement: Small"] == {"Pheobe": "pheobe"}
    assert construction_types["Tier 2: Exploration Hub"] == {"Tellus": "tellus_e"}
    assert construction_types["Tier 2: Industrial Hub"]["Tellus"] == "tellus_i"

    assert resolve("pheobe") == ("Tier 2: Bio Settlement: Small", "Pheobe")
    assert resolve("phoebe") == ("Tier 2: Bio Settlement: Small", "Pheobe")
    assert resolve("tellus_e") == ("Tier 2: Exploration Hub", "Tellus")
    assert resolve("tellus_i") == ("Tier 2: Industrial Hub", "Tellus")
    assert resolve("tellus") == ("Tier 2: Industrial Hub", "Tellus")


@pytest.mark.parametrize(
    ("raw_build_type", "expected"),
    [
        ("minerva", ("Tier 2: Military Settlement: Large", "Minerva")),
        ("Minerva", ("Tier 2: Military Settlement: Large", "Minerva")),
        ("gaea", ("Tier 2: Industrial Settlement: Large", "Gaea")),
        ("Vesta (primary)", ("Tier 1: Civilian Outpost", "Vesta")),
        ("no_truss?", ("Tier 2: Coriolis Starport", "No truss")),
        ("no truss", ("Tier 2: Coriolis Starport", "No truss")),
        ("coriolis", ("Tier 2: Coriolis Starport", "No truss")),
        ("coriolis?", ("Tier 2: Coriolis Starport", "No truss")),
        ("orbis", ("Tier 3: Orbis Starport", "Apollo")),
        ("orbis?", ("Tier 3: Orbis Starport", "Apollo")),
        ("dodec?", ("Tier 3: Dodec Starport", "Dodec")),
        ("comos", ("Tier 2: Tourist Settlement: Medium", "Comus")),
        ("outpost?", None),
        ("installation?", None),
        ("", None),
        (None, None),
    ],
)
def test_resolve_construction_type_normalizes_aliases_and_suffixes(
    dialog_module: ModuleType,
    raw_build_type: Optional[str],
    expected: Optional[tuple[str, str]],
) -> None:
    """Site buildType lookup resolves casing, '(primary)', trailing '?', and legacy aliases."""
    assert dialog_module.resolve_construction_type(raw_build_type) == expected


def test_all_aliases_resolve_to_valid_canonical_entries(dialog_module: ModuleType) -> None:
    """Every configured alias maps to an existing canonical buildType."""
    canonical_codes = {code for models in dialog_module.CONSTRUCTION_TYPES.values() for code in models.values()}
    for alias, target in dialog_module.BUILD_TYPE_ALIASES.items():
        assert target in canonical_codes, f"Alias {alias!r} points to unknown target {target!r}"
        assert dialog_module.resolve_construction_type(alias) is not None


def test_on_site_selected_populates_category_and_model_for_fixed_types(dialog_module: ModuleType) -> None:
    """Selecting a pre-planned site auto-populates the matching category and model."""
    dialog_cls = dialog_module.CreateProjectDialog
    dialog: Any = dialog_cls.__new__(dialog_cls)
    dialog.construction_types = dialog_module.CONSTRUCTION_TYPES
    dialog.site_var = _FakeVar()
    dialog.category_var = _FakeVar()
    dialog.model_var = _FakeVar()
    dialog.model_combo = {}
    dialog._set_body_from_site = MagicMock()

    cases: List[tuple[str, str, str]] = [
        ("minerva", "Tier 2: Military Settlement: Large", "Minerva"),
        ("gaea", "Tier 2: Industrial Settlement: Large", "Gaea"),
        ("pheobe", "Tier 2: Bio Settlement: Small", "Pheobe"),
        ("tellus_e", "Tier 2: Exploration Hub", "Tellus"),
        ("tellus_i", "Tier 2: Industrial Hub", "Tellus"),
        ("Vesta (primary)", "Tier 1: Civilian Outpost", "Vesta"),
        ("coriolis?", "Tier 2: Coriolis Starport", "No truss"),
    ]
    dialog.site_data_map = {
        f"Site ({bt})": {"name": "Site", "buildType": bt, "bodyNum": 1}
        for bt, _, _ in cases
    }

    for bt, expected_cat, expected_model in cases:
        dialog.site_var.set(f"Site ({bt})")
        dialog._on_site_selected()
        assert dialog.category_var.get() == expected_cat
        assert dialog.model_var.get() == expected_model
        assert expected_model in dialog.model_combo["values"]


def test_orbital_allowlist_matches_orbital_vs_surface_partition() -> None:
    """Orbital allowlist contains all orbital types and zero surface types."""
    orbital_codes = {code for codes in EXPECTED_ORBITAL_CATEGORIES.values() for code in codes}
    surface_codes = {code for codes in EXPECTED_SURFACE_CATEGORIES.values() for code in codes}

    assert orbital_codes.issubset(ORBITAL_BUILD_TYPES)
    assert surface_codes.isdisjoint(ORBITAL_BUILD_TYPES)

    for code in orbital_codes:
        assert is_orbital_build_type(code) is True
        assert is_orbital_build_type(f"{code.upper()} (primary)") is True
        assert is_orbital_build_type(f"{code}?") is True

    for code in surface_codes:
        assert is_orbital_build_type(code) is False

    for guess in ("outpost?", "installation?", "orbis?", "coriolis?", "no truss", "no_truss?"):
        assert is_orbital_build_type(guess) is True

    for non_orbital in ("settlement?", "facility?", "", "?", None):
        assert is_orbital_build_type(non_orbital) is False

    assert normalize_build_type("Vesta (primary)") == "vesta"
    assert normalize_build_type("no_truss?") == "no_truss"
    assert normalize_build_type("outpost?") == "outpost"


def test_dialog_create_resolves_fixed_api_codes(dialog_module: ModuleType) -> None:
    """_resolve_selected_build_type emits canonical Ravencolonial API codes."""
    dialog_cls = dialog_module.CreateProjectDialog
    dialog: Any = dialog_cls.__new__(dialog_cls)
    dialog.construction_types = dialog_module.CONSTRUCTION_TYPES
    dialog.category_var = _FakeVar()
    dialog.model_var = _FakeVar()

    for category, model, expected_code in [
        ("Tier 2: Military Settlement: Large", "Minerva", "minerva"),
        ("Tier 2: Industrial Settlement: Large", "Gaea", "gaea"),
        ("Tier 2: Bio Settlement: Small", "Pheobe", "pheobe"),
        ("Tier 2: Exploration Hub", "Tellus", "tellus_e"),
        ("Tier 2: Industrial Hub", "Tellus", "tellus_i"),
    ]:
        dialog.category_var.set(category)
        dialog.model_var.set(model)
        assert dialog._resolve_selected_build_type() == expected_code
