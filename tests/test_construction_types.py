"""Regression tests for Ravencolonial construction types, dialog opening, and orbital filtering."""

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


def _make_stub_dialog(dialog_module: ModuleType) -> Any:
    """Construct a headless CreateProjectDialog instance for selection/validation tests."""
    dialog_cls = dialog_module.CreateProjectDialog
    dialog: Any = dialog_cls.__new__(dialog_cls)
    dialog.construction_types = dialog_module.CONSTRUCTION_TYPES
    dialog.site_var = _FakeVar()
    dialog.category_var = _FakeVar()
    dialog.model_var = _FakeVar()
    dialog.name_var = _FakeVar("Test Port")
    dialog.model_combo = {"values": []}
    dialog._set_body_from_site = MagicMock()
    dialog.plugin = SimpleNamespace(current_market_id=396000, current_system="Sol")
    return dialog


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
    """Small Bio uses 'pheobe', Tellus hubs use 'tellus_e'/'tellus_i', and legacy 'tellus' is ambiguous."""
    construction_types = dialog_module.CONSTRUCTION_TYPES
    resolve = dialog_module.resolve_construction_type

    assert construction_types["Tier 2: Bio Settlement: Small"] == {"Pheobe": "pheobe"}
    assert construction_types["Tier 2: Exploration Hub"] == {"Tellus": "tellus_e"}
    assert construction_types["Tier 2: Industrial Hub"]["Tellus"] == "tellus_i"

    assert resolve("pheobe") == ("Tier 2: Bio Settlement: Small", "Pheobe")
    assert resolve("phoebe") == ("Tier 2: Bio Settlement: Small", "Pheobe")
    assert resolve("tellus_e") == ("Tier 2: Exploration Hub", "Tellus")
    assert resolve("tellus_i") == ("Tier 2: Industrial Hub", "Tellus")
    # Legacy 'tellus' is ambiguous between Exploration and Industrial hubs and must not guess.
    assert resolve("tellus") is None


@pytest.mark.parametrize(
    ("raw_build_type", "expected"),
    [
        ("minerva", ("Tier 2: Military Settlement: Large", "Minerva")),
        ("Minerva", ("Tier 2: Military Settlement: Large", "Minerva")),
        ("gaea", ("Tier 2: Industrial Settlement: Large", "Gaea")),
        ("Vesta (primary)", ("Tier 1: Civilian Outpost", "Vesta")),
        ("no truss", ("Tier 2: Coriolis Starport", "No truss")),
        ("comos", ("Tier 2: Tourist Settlement: Medium", "Comus")),
        ("phoebe", ("Tier 2: Bio Settlement: Small", "Pheobe")),
        # Family-only and uncertain '?' rows identify the category but require explicit model selection.
        ("coriolis", ("Tier 2: Coriolis Starport", None)),
        ("coriolis?", ("Tier 2: Coriolis Starport", None)),
        ("no_truss?", ("Tier 2: Coriolis Starport", None)),
        ("orbis", ("Tier 3: Orbis Starport", None)),
        ("orbis?", ("Tier 3: Orbis Starport", None)),
        ("dodec?", ("Tier 3: Dodec Starport", None)),
        ("Vesta? (primary)", ("Tier 1: Civilian Outpost", None)),
        # Ambiguous / placeholder rows require choosing both category and model.
        ("tellus", None),
        ("tellus?", None),
        ("outpost", None),
        ("outpost?", None),
        ("installation", None),
        ("installation?", None),
        ("", None),
        ("?", None),
        (None, None),
    ],
)
def test_resolve_construction_type_normalizes_aliases_and_uncertainty(
    dialog_module: ModuleType,
    raw_build_type: Optional[str],
    expected: Optional[tuple[str, Optional[str]]],
) -> None:
    """Exact codes auto-pick models; family/uncertain types return (category, None); ambiguous types return None."""
    assert dialog_module.resolve_construction_type(raw_build_type) == expected


def test_all_aliases_and_families_point_to_valid_catalog_entries(dialog_module: ModuleType) -> None:
    """Every configured exact alias and family alias maps to an existing catalog entry."""
    canonical_codes = {code for models in dialog_module.CONSTRUCTION_TYPES.values() for code in models.values()}
    for alias, target in dialog_module.BUILD_TYPE_ALIASES.items():
        assert target in canonical_codes, f"Alias {alias!r} points to unknown target {target!r}"
        resolved = dialog_module.resolve_construction_type(alias)
        assert resolved is not None and resolved[1] is not None

    for family_key, category in dialog_module.FAMILY_ONLY_BUILD_TYPES.items():
        assert category in dialog_module.CONSTRUCTION_TYPES
        assert dialog_module.resolve_construction_type(family_key) == (category, None)


def test_on_site_selected_populates_confirmed_models(dialog_module: ModuleType) -> None:
    """Selecting a pre-planned site with a confirmed model auto-populates category and model."""
    dialog = _make_stub_dialog(dialog_module)
    cases: List[tuple[str, str, str]] = [
        ("minerva", "Tier 2: Military Settlement: Large", "Minerva"),
        ("gaea", "Tier 2: Industrial Settlement: Large", "Gaea"),
        ("pheobe", "Tier 2: Bio Settlement: Small", "Pheobe"),
        ("tellus_e", "Tier 2: Exploration Hub", "Tellus"),
        ("tellus_i", "Tier 2: Industrial Hub", "Tellus"),
        ("Vesta (primary)", "Tier 1: Civilian Outpost", "Vesta"),
        ("no truss", "Tier 2: Coriolis Starport", "No truss"),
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


def test_on_site_selected_requires_model_confirmation_for_uncertain_and_ambiguous_plans(
    dialog_module: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Uncertain guesses leave model blank; ambiguous legacy 'tellus' clears both category and model."""
    dialog = _make_stub_dialog(dialog_module)
    errors: List[tuple[str, str]] = []
    monkeypatch.setattr(dialog_module.messagebox, "showerror", lambda title, msg: errors.append((title, msg)))

    # Start with a previously selected concrete model to ensure stale values are cleared.
    dialog.category_var.set("Tier 2: Military Settlement: Large")
    dialog.model_var.set("Minerva")
    dialog.model_combo["values"] = ["Minerva"]

    dialog.site_data_map = {
        "Uncertain Orbis": {"name": "Orbis Plan", "buildType": "orbis?", "bodyNum": 2},
        "Uncertain Dodec": {"name": "Dodec Plan", "buildType": "dodec?", "bodyNum": 3},
        "Uncertain Coriolis": {"name": "Coriolis Plan", "buildType": "no_truss?", "bodyNum": 4},
        "Legacy Tellus": {"name": "Tellus Plan", "buildType": "tellus", "bodyNum": 5},
    }

    for key, expected_cat, expected_models in [
        ("Uncertain Orbis", "Tier 3: Orbis Starport", ["Apollo", "Artemis"]),
        ("Uncertain Dodec", "Tier 3: Dodec Starport", ["Dodec", "Quint truss", "Dec truss"]),
        ("Uncertain Coriolis", "Tier 2: Coriolis Starport", ["No truss", "Dual truss", "Quad truss"]),
    ]:
        dialog.site_var.set(key)
        dialog._on_site_selected()
        assert dialog.category_var.get() == expected_cat
        assert dialog.model_combo["values"] == expected_models
        assert dialog.model_var.get() == ""
        assert dialog._resolve_selected_build_type() is None
        assert dialog._validate_create_inputs() is False

    # Legacy ambiguous 'tellus' clears category and model so user must pick Exploration vs Industrial.
    dialog.category_var.set("Tier 2: Exploration Hub")
    dialog.model_var.set("Tellus")
    dialog.model_combo["values"] = ["Tellus"]
    dialog.site_var.set("Legacy Tellus")
    dialog._on_site_selected()
    assert dialog.category_var.get() == ""
    assert dialog.model_var.get() == ""
    assert dialog.model_combo["values"] == []
    assert dialog._validate_create_inputs() is False
    assert dialog._set_body_from_site.call_count == 4
    assert len(errors) == 4


def test_orbital_allowlist_admits_only_resolvable_orbital_models() -> None:
    """Orbital allowlist contains real orbital types and excludes surface, placeholder, and '?' guesses."""
    orbital_codes = {code for codes in EXPECTED_ORBITAL_CATEGORIES.values() for code in codes}
    surface_codes = {code for codes in EXPECTED_SURFACE_CATEGORIES.values() for code in codes}

    assert orbital_codes.issubset(ORBITAL_BUILD_TYPES)
    assert surface_codes.isdisjoint(ORBITAL_BUILD_TYPES)

    for code in orbital_codes:
        assert is_orbital_build_type(code) is True
        assert is_orbital_build_type(f"{code.upper()} (primary)") is True
        assert is_orbital_build_type(f"{code}?") is False

    for code in surface_codes:
        assert is_orbital_build_type(code) is False

    for resolvable_alt in ("coriolis", "no truss", "orbis"):
        assert is_orbital_build_type(resolvable_alt) is True

    for blocked in (
        "outpost",
        "outpost?",
        "installation",
        "installation?",
        "orbis?",
        "coriolis?",
        "dodec?",
        "no_truss?",
        "settlement?",
        "facility?",
        "",
        "?",
        None,
    ):
        assert is_orbital_build_type(blocked) is False

    assert normalize_build_type("Vesta (primary)") == "vesta"
    assert normalize_build_type("outpost?") == "outpost?"


def test_non_architect_plan_sites_worker_rejects_placeholders_and_guesses(
    edmc_plugin: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Non-architect helpers only receive confirmed orbital plan rows, never 'outpost?' or placeholders."""
    load, _plugin = edmc_plugin
    worker_module = sys.modules[f"{load.__package__}.ui.plan_sites_refresh"]
    rows = [
        {"id": "1", "status": "plan", "buildType": "vesta"},
        {"id": "2", "status": "plan", "buildType": "Vesta (primary)"},
        {"id": "3", "status": "plan", "buildType": "outpost?"},
        {"id": "4", "status": "plan", "buildType": "installation?"},
        {"id": "5", "status": "plan", "buildType": "outpost"},
        {"id": "6", "status": "plan", "buildType": "installation"},
        {"id": "7", "status": "plan", "buildType": "orbis?"},
        {"id": "8", "status": "plan", "buildType": "minerva"},
    ]

    def get(url: str, **kwargs: Any) -> SimpleNamespace:
        payload: Any = "ArchitectCmdr" if url.endswith("/architect") else rows
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: payload)

    monkeypatch.setattr(worker_module, "new_http_session", lambda **kwargs: SimpleNamespace(get=get))
    result = worker_module.fetch_plan_sites_worker(
        base="https://ravencolonial.net",
        system_address=42,
        cmdr_name="HelperCmdr",
        headers={},
    )
    assert result["ok"] is True
    assert result["allow_create_new"] is False
    assert [row["id"] for row in result["rows"]] == ["1", "2"]


def test_open_create_dialog_imports_package_module_without_relative_import_error(
    edmc_plugin: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """UIManager._open_create_dialog imports the package dialog module rather than a top-level import."""
    load, plugin = edmc_plugin
    dialog_mod = importlib.import_module(f"{load.__package__}.create_project_dialog")
    opened: List[tuple[Any, Any]] = []
    monkeypatch.setattr(plugin.ui_manager, "_preflight_active_project_before_create_or_link", lambda: True)
    monkeypatch.setattr(
        dialog_mod,
        "CreateProjectDialog",
        lambda parent, plug_obj: opened.append((parent, plug_obj)),
    )
    # Remove any top-level cached module and ensure the plugin root on sys.path cannot trigger a broken import.
    monkeypatch.delitem(sys.modules, "create_project_dialog", raising=False)
    parent = object()
    plugin.ui_manager._open_create_dialog(parent)
    assert opened == [(parent, plugin)]


def test_dialog_create_resolves_fixed_api_codes(dialog_module: ModuleType) -> None:
    """_resolve_selected_build_type emits canonical Ravencolonial API codes."""
    dialog = _make_stub_dialog(dialog_module)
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
