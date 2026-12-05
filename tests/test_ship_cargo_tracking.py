"""Regression tests for commander ship cargo tracking and currentShip publication."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from conftest import settle_commander_links


def test_same_second_sale_already_in_ship_snapshot_is_not_applied_twice(
    edmc_plugin: tuple[Any, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The complete ship observation covers the same-second callback when no sidecar can distinguish it."""
    h = _make_ship_harness(edmc_plugin, monkeypatch)
    stamp = "2026-12-05T00:00:02Z"
    state = _ship_state({"steel": 30}, docked=True, station_type="Orbis", market_id=202)
    h.load.journal_entry("Alpha", False, "Sol", "Orbis", {
        "event": "Docked", "timestamp": "2026-12-05T00:00:01Z", "MarketID": 202, "StationType": "Orbis",
    }, state)
    h.load.journal_entry("Alpha", False, "Sol", "Orbis", {
        "event": "Cargo", "timestamp": stamp, "Vessel": "Ship", "Count": 30,
        "Inventory": [{"Name": "steel", "Count": 30}],
    }, state)
    h.load.journal_entry("Alpha", False, "Sol", "Orbis", {
        "event": "MarketSell", "timestamp": stamp, "MarketID": 202, "Type": "steel", "Count": 20,
    }, {**state, "Cargo": {"steel": 10}})
    settle_commander_links(h.plugin)
    _drain(h.plugin)
    assert [item["cargo"] for item in h.published] == [{"steel": 30}]


def _drain(plugin: Any) -> None:
    while not plugin.api_queue.empty():
        func, args, kwargs = plugin.api_queue.get_nowait()
        try:
            func(*args, **kwargs)
        finally:
            plugin.api_queue.task_done()


def _make_ship_harness(
    edmc_plugin: tuple[Any, Any],
    monkeypatch: pytest.MonkeyPatch,
    *,
    api_key: str = "test-key",
    stealth_ship: bool = False,
    stealth_construction: bool = False,
) -> SimpleNamespace:
    load, plugin = edmc_plugin
    now = [1000.0]
    published: list[dict[str, Any]] = []
    stealth = {"ship": stealth_ship, "construction": stealth_construction, "fc": False}
    cfg_key = [api_key]

    monkeypatch.setattr(load.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(plugin, "_ensure_api_worker", lambda: None)
    monkeypatch.setattr(load.config, "get_str", lambda key: cfg_key[0] if key == "ravencolonial_api_key" else "")

    def fake_get_bool(key: str, **kwargs: Any) -> bool:
        if key == "ravencolonial_stealth_ship_cargo":
            return stealth["ship"]
        if key == "ravencolonial_stealth_construction_reporting":
            return stealth["construction"]
        if key == "ravencolonial_stealth_mode":
            return stealth["fc"]
        return bool(kwargs.get("default", False))

    monkeypatch.setattr(load.config, "get_bool", fake_get_bool)
    monkeypatch.setattr(
        plugin.api_client,
        "publish_current_ship",
        lambda payload, **_kwargs: (published.append(dict(payload)), True)[1],
    )
    monkeypatch.setattr(plugin.api_client, "get_project", lambda *_a, **_kw: None)
    monkeypatch.setattr(plugin.api_client, "contribute_cargo", lambda *_a, **_kw: True)
    monkeypatch.setattr(plugin.api_client, "get_fc", lambda mid: {"marketId": mid, "cargo": {"steel": 500}})
    monkeypatch.setattr(plugin.api_client, "supply_fc", lambda _mid, _diff: {"steel": 380})
    return SimpleNamespace(
        load=load,
        plugin=plugin,
        now=now,
        published=published,
        stealth=stealth,
        cfg_key=cfg_key,
    )


def _ship_state(
    cargo: dict[str, int] | None = None,
    *,
    docked: bool = False,
    station_type: str | None = None,
    market_id: int | None = None,
    ship_type: str = "type9",
    ship_name: str = "Hauler",
    ship_ident: str = "HL-01",
    capacity: int | None = 784,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    state: dict[str, Any] = {
        "Docked": docked,
        "IsDocked": docked,
        "ShipType": ship_type,
        "ShipName": ship_name,
        "ShipIdent": ship_ident,
    }
    if capacity is not None:
        state["CargoCapacity"] = capacity
    if cargo is not None:
        state["Cargo"] = dict(cargo)
    if station_type is not None:
        state["StationType"] = station_type
    if market_id is not None:
        state["MarketID"] = market_id
    if extra:
        state.update(extra)
    return state


def test_startup_in_flight_seeds_cargo_publishes_and_tracks_in_flight_mutations(
    edmc_plugin: tuple[Any, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Mid-flight StartUp publishes EDMC cargo immediately and keeps in-flight mutations working."""
    h = _make_ship_harness(edmc_plugin, monkeypatch)
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "",
        {"event": "StartUp", "timestamp": "2026-12-05T00:00:01Z", "Docked": False},
        _ship_state({"steel": 784}, docked=False),
    )
    settle_commander_links(h.plugin)
    _drain(h.plugin)

    assert h.plugin.cargo == {"steel": 784}
    assert len(h.published) == 1
    assert h.published[0]["cargo"] == {"steel": 784}

    # In-flight EjectCargo without a matching Cargo.json still updates and publishes immediately.
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "",
        {"event": "EjectCargo", "timestamp": "2026-12-05T00:00:05Z", "Type": "steel", "Count": 4},
        _ship_state({"steel": 780}, docked=False),
    )
    _drain(h.plugin)

    assert h.plugin.cargo == {"steel": 780}
    assert [item["cargo"] for item in h.published] == [{"steel": 784}, {"steel": 780}]


def test_startup_empty_hold_requires_cargo_confirmation(
    edmc_plugin: tuple[Any, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Empty-hold StartUp publishes only when CargoJSON confirms an observed empty hold."""
    h = _make_ship_harness(edmc_plugin, monkeypatch)
    # Without CargoJSON, empty startup hold is unconfirmed and must not publish {}.
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "Orbis",
        {"event": "StartUp", "timestamp": "2026-12-05T00:00:01Z", "Docked": True},
        _ship_state({}, docked=True, station_type="Orbis", market_id=202),
    )
    settle_commander_links(h.plugin)
    _drain(h.plugin)
    assert h.published == []

    # With a validated main-ship CargoJSON, empty startup hold is confirmed and published.
    cargo_json = {"event": "Cargo", "Vessel": "Ship", "Count": 0, "Inventory": []}
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "Orbis",
        {"event": "StartUp", "timestamp": "2026-12-05T00:00:02Z", "Docked": True},
        _ship_state({}, docked=True, station_type="Orbis", market_id=202, extra={"CargoJSON": cargo_json}),
    )
    _drain(h.plugin)
    assert len(h.published) == 1
    assert h.published[0]["cargo"] == {}


def test_startup_preserves_queued_empty_hold(
    edmc_plugin: tuple[Any, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A ship Cargo callback queued before StartUp still clears the remote hold."""
    h = _make_ship_harness(edmc_plugin, monkeypatch)
    state = _ship_state({})
    h.load.journal_entry(
        "Alpha", False, "Sol", "",
        {"event": "Cargo", "timestamp": "2026-12-05T00:00:01Z", "Vessel": "Ship", "Count": 0, "Inventory": []},
        state,
    )
    h.load.journal_entry(
        "Alpha", False, "Sol", "",
        {"event": "StartUp", "timestamp": "2026-12-05T00:00:02Z", "Docked": False},
        state,
    )
    settle_commander_links(h.plugin)
    _drain(h.plugin)
    assert [item["cargo"] for item in h.published] == [{}]


def test_startup_publishes_empty_hold_confirmed_by_inline_journal_cargo(
    edmc_plugin: tuple[Any, Any], monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """An inline Cargo row confirms an empty hold even without an EDMC CargoJSON snapshot."""
    h = _make_ship_harness(edmc_plugin, monkeypatch)
    monkeypatch.setattr(h.load.config, "get_str", lambda key: {
        "journaldir": str(tmp_path), "ravencolonial_api_key": "test-key",
    }.get(key, ""))
    row = {"event": "Cargo", "timestamp": "2026-12-05T00:00:01Z", "Vessel": "Ship", "Count": 0, "Inventory": []}
    (tmp_path / "Journal.2026-12-05T000000.01.log").write_text(json.dumps(row) + "\n", encoding="utf-8")
    h.load.journal_entry(
        "Alpha", False, "Sol", "",
        {"event": "StartUp", "timestamp": "2026-12-05T00:00:02Z", "Docked": False},
        _ship_state({}),
    )
    settle_commander_links(h.plugin)
    _drain(h.plugin)
    assert [item["cargo"] for item in h.published] == [{}]


def test_startup_on_foot_waits_until_boarding_to_publish_ship_cargo(
    edmc_plugin: tuple[Any, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cargo sync starts on boarding even when the hold has not changed."""
    h = _make_ship_harness(edmc_plugin, monkeypatch)
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "Orbis",
        {"event": "StartUp", "timestamp": "2026-12-05T00:00:01Z", "Docked": True},
        _ship_state({"steel": 200}, docked=True, station_type="Orbis", market_id=202, extra={"OnFoot": True}),
    )
    settle_commander_links(h.plugin)
    _drain(h.plugin)
    assert h.published == []

    h.load.journal_entry(
        "Alpha", False, "Sol", "Orbis",
        {"event": "Embark", "timestamp": "2026-12-05T00:00:10Z", "SRV": False, "Taxi": False, "Multicrew": False},
        _ship_state({"steel": 200}, docked=True, station_type="Orbis", market_id=202),
    )
    _drain(h.plugin)
    assert [item["cargo"] for item in h.published] == [{"steel": 200}]


def test_undocked_preserves_ship_cargo_for_in_flight_mutations_without_cargo_file(
    edmc_plugin: tuple[Any, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Undocking must not wipe ship_cargo_tracker._ship so in-flight mutations still publish."""
    h = _make_ship_harness(edmc_plugin, monkeypatch)
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "Orbis",
        {"event": "Docked", "timestamp": "2026-12-05T00:00:01Z", "StationType": "Orbis",
         "StationName": "Orbis", "MarketID": 202},
        _ship_state({"steel": 500}, docked=True, station_type="Orbis", market_id=202),
    )
    settle_commander_links(h.plugin)
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "Orbis",
        {"event": "Cargo", "timestamp": "2026-12-05T00:00:02Z", "Vessel": "Ship", "Count": 500,
         "Inventory": [{"Name": "steel", "Count": 500}]},
        _ship_state({"steel": 500}, docked=True, station_type="Orbis", market_id=202),
    )
    _drain(h.plugin)
    assert [item["cargo"] for item in h.published] == [{"steel": 500}]

    # Undock into flight, then scoop and mine without any Cargo.json file match.
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "",
        {"event": "Undocked", "timestamp": "2026-12-05T00:00:10Z", "StationName": "Orbis"},
        _ship_state({"steel": 500}, docked=False),
    )
    assert h.plugin.fc_handler.ship_cargo_tracker.current_ship_cargo() == {"steel": 500}

    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "",
        {"event": "CollectCargo", "timestamp": "2026-12-05T00:00:15Z", "Type": "titanium"},
        _ship_state({"steel": 500, "titanium": 1}, docked=False),
    )
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "",
        {"event": "MiningRefined", "timestamp": "2026-12-05T00:00:16Z", "Type": "platinum"},
        _ship_state({"steel": 500, "titanium": 1, "platinum": 1}, docked=False),
    )
    _drain(h.plugin)

    assert [item["cargo"] for item in h.published] == [
        {"steel": 500},
        {"steel": 500, "titanium": 1},
        {"steel": 500, "titanium": 1, "platinum": 1},
    ]


def test_empty_hold_station_buy_publishes_when_startup_confirmed_empty(
    edmc_plugin: tuple[Any, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Buying at a regular station after a CargoJSON-confirmed empty StartUp publishes immediately."""
    h = _make_ship_harness(edmc_plugin, monkeypatch)
    empty_cargo_json = {"event": "Cargo", "Vessel": "Ship", "Count": 0, "Inventory": []}
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "Orbis",
        {"event": "StartUp", "timestamp": "2026-12-05T00:00:01Z", "Docked": True,
         "StationType": "Orbis", "StationName": "Orbis", "MarketID": 202},
        _ship_state({}, docked=True, station_type="Orbis", market_id=202, extra={"CargoJSON": empty_cargo_json}),
    )
    settle_commander_links(h.plugin)
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "Orbis",
        {"event": "MarketBuy", "timestamp": "2026-12-05T00:00:05Z", "MarketID": 202, "Type": "steel", "Count": 250},
        _ship_state({"steel": 250}, docked=True, station_type="Orbis", market_id=202),
    )
    _drain(h.plugin)

    assert h.plugin.cargo == {"steel": 250}
    assert [item["cargo"] for item in h.published] == [{}, {"steel": 250}]


def test_in_flight_keepalive_refreshes_after_ttl_and_skips_empty_hold(
    edmc_plugin: tuple[Any, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Dedup suppresses rapid duplicates, refreshes on flight events after TTL, and skips empty keepalives."""
    h = _make_ship_harness(edmc_plugin, monkeypatch)
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "",
        {"event": "Cargo", "timestamp": "2026-12-05T00:00:01Z", "Vessel": "Ship", "Count": 400,
         "Inventory": [{"Name": "steel", "Count": 400}]},
        _ship_state({"steel": 400}, docked=False),
    )
    settle_commander_links(h.plugin)
    _drain(h.plugin)
    assert len(h.published) == 1

    # Within TTL: FSDJump, SupercruiseEntry, and identical Cargo are deduplicated.
    h.now[0] = 1100.0
    for ev in ("SupercruiseEntry", "FSDJump", "SupercruiseExit"):
        h.load.journal_entry(
            "Alpha",
            False,
            "Lave",
            "",
            {"event": ev, "timestamp": "2026-12-05T00:01:40Z"},
            _ship_state({"steel": 400}, docked=False),
        )
    h.load.journal_entry(
        "Alpha",
        False,
        "Lave",
        "",
        {"event": "Cargo", "timestamp": "2026-12-05T00:01:41Z", "Vessel": "Ship", "Count": 400,
         "Inventory": [{"Name": "steel", "Count": 400}]},
        _ship_state({"steel": 400}, docked=False),
    )
    _drain(h.plugin)
    assert len(h.published) == 1

    # After 5-minute TTL: FSDJump refreshes currentShip so RavenColonial keeps the ship in flight.
    h.now[0] = 1301.0
    h.load.journal_entry(
        "Alpha",
        False,
        "Colonia",
        "",
        {"event": "FSDJump", "timestamp": "2026-12-05T00:05:01Z"},
        _ship_state({"steel": 400}, docked=False),
    )
    _drain(h.plugin)
    assert len(h.published) == 2
    assert h.published[-1]["cargo"] == {"steel": 400}

    # Empty hold: after TTL expires, FSDJump must NOT send empty keepalives.
    h.load.journal_entry(
        "Alpha",
        False,
        "Colonia",
        "",
        {"event": "Cargo", "timestamp": "2026-12-05T00:06:00Z", "Vessel": "Ship", "Count": 0, "Inventory": []},
        _ship_state({}, docked=False),
    )
    _drain(h.plugin)
    assert len(h.published) == 3
    assert h.published[-1]["cargo"] == {}

    h.now[0] = 2000.0
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "",
        {"event": "FSDJump", "timestamp": "2026-12-05T00:17:00Z"},
        _ship_state({}, docked=False),
    )
    _drain(h.plugin)
    assert len(h.published) == 3


def test_saving_api_key_or_disabling_ship_stealth_publishes_current_ship_immediately(
    edmc_plugin: tuple[Any, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Saving credentials or turning off ship stealth mid-session publishes known cargo right away."""
    h = _make_ship_harness(edmc_plugin, monkeypatch, api_key="", stealth_ship=False)
    state = _ship_state({"steel": 600}, docked=False)
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "",
        {"event": "Cargo", "timestamp": "2026-12-05T00:00:01Z", "Vessel": "Ship", "Count": 600,
         "Inventory": [{"Name": "steel", "Count": 600}]},
        state,
    )
    settle_commander_links(h.plugin)
    _drain(h.plugin)
    assert h.published == []

    # User enters API key in Settings -> immediately publishes current hold.
    h.cfg_key[0] = "fresh-key"
    h.plugin.apply_saved_prefs_credentials("fresh-key", False, "Alpha")
    _drain(h.plugin)
    assert [item["cargo"] for item in h.published] == [{"steel": 600}]

    # User enables ship stealth, cargo changes, then disables stealth -> publishes updated hold.
    h.stealth["ship"] = True
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "",
        {"event": "Cargo", "timestamp": "2026-12-05T00:00:10Z", "Vessel": "Ship", "Count": 200,
         "Inventory": [{"Name": "steel", "Count": 200}]},
        _ship_state({"steel": 200}, docked=False),
    )
    _drain(h.plugin)
    assert len(h.published) == 1

    h.stealth["ship"] = False
    h.plugin.apply_saved_prefs_credentials("fresh-key", False, "Alpha")
    _drain(h.plugin)
    assert [item["cargo"] for item in h.published] == [{"steel": 600}, {"steel": 200}]


def test_colonisation_contribution_updates_ship_cargo_despite_stale_edmc_state(
    edmc_plugin: tuple[Any, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Construction contributions deduct delivered cargo immediately despite stale EDMC state."""
    h = _make_ship_harness(edmc_plugin, monkeypatch)
    dock_state = _ship_state({"steel": 784, "titanium": 100}, docked=True, station_type="Orbis", market_id=505)
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "Orbital Construction Site",
        {"event": "Docked", "timestamp": "2026-12-05T00:00:01Z", "StationType": "Orbis",
         "StationName": "Orbital Construction Site", "MarketID": 505},
        dock_state,
    )
    settle_commander_links(h.plugin)
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "Orbital Construction Site",
        {"event": "Cargo", "timestamp": "2026-12-05T00:00:02Z", "Vessel": "Ship", "Count": 884,
         "Inventory": [{"Name": "steel", "Count": 784}, {"Name": "titanium", "Count": 100}]},
        dock_state,
    )
    _drain(h.plugin)
    assert h.published[-1]["cargo"] == {"steel": 784, "titanium": 100}

    # EDMC does NOT subtract ColonisationContribution from state["Cargo"], so dock_state stays at 784+100.
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "Orbital Construction Site",
        {
            "event": "ColonisationContribution",
            "timestamp": "2026-12-05T00:00:05Z",
            "MarketID": 505,
            "Contributions": [{"Name": "$steel_name;", "Amount": 784}],
        },
        dock_state,
    )
    _drain(h.plugin)
    assert h.plugin.cargo == {"titanium": 100}
    assert h.published[-1]["cargo"] == {"titanium": 100}

    # A sparse Cargo event without Inventory whose stale state sum disagrees must not regress self.cargo.
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "Orbital Construction Site",
        {"event": "Cargo", "timestamp": "2026-12-05T00:00:06Z", "Vessel": "Ship", "Count": 100},
        dock_state,
    )
    _drain(h.plugin)
    assert h.plugin.cargo == {"titanium": 100}
    assert len(h.published) == 2

    # Second contribution clears remaining titanium immediately.
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "Orbital Construction Site",
        {
            "event": "ColonisationContribution",
            "timestamp": "2026-12-05T00:00:07Z",
            "MarketID": 505,
            "Contributions": [{"Name": "$titanium_name;", "Amount": 100}],
        },
        dock_state,
    )
    _drain(h.plugin)
    assert h.plugin.cargo == {}
    assert h.published[-1]["cargo"] == {}


def test_died_clears_cargo_only_in_main_ship_not_srv_or_on_foot(
    edmc_plugin: tuple[Any, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ship destruction publishes empty hold, while SRV/on-foot deaths leave mothership cargo intact."""
    h = _make_ship_harness(edmc_plugin, monkeypatch)
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "",
        {"event": "Cargo", "timestamp": "2026-12-05T00:00:01Z", "Vessel": "Ship", "Count": 200,
         "Inventory": [{"Name": "steel", "Count": 200}]},
        _ship_state({"steel": 200}, docked=False),
    )
    settle_commander_links(h.plugin)
    _drain(h.plugin)
    assert h.published[-1]["cargo"] == {"steel": 200}

    # Dying on foot must NOT wipe ship cargo.
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "",
        {"event": "Disembark", "timestamp": "2026-12-05T00:00:05Z", "SRV": False},
        _ship_state({"steel": 200}, docked=False, extra={"OnFoot": True}),
    )
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "",
        {"event": "Died", "timestamp": "2026-12-05T00:00:06Z"},
        _ship_state({"steel": 200}, docked=False, extra={"OnFoot": True}),
    )
    _drain(h.plugin)
    assert h.plugin.cargo == {"steel": 200}
    assert len(h.published) == 1

    # Re-embark into main ship, then main ship dies -> cargo cleared and published as {}.
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "",
        {"event": "Embark", "timestamp": "2026-12-05T00:00:10Z", "SRV": False},
        _ship_state({"steel": 200}, docked=False),
    )
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "",
        {"event": "Died", "timestamp": "2026-12-05T00:00:15Z"},
        _ship_state({"steel": 200}, docked=False),
    )
    _drain(h.plugin)
    assert h.plugin.cargo == {}
    assert [item["cargo"] for item in h.published] == [{"steel": 200}, {}]


def test_search_and_rescue_mission_reward_and_unnamed_ship_loadout(
    edmc_plugin: tuple[Any, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Salvage turn-ins, MissionCompleted commodity rewards, and unnamed ship Loadout update cleanly."""
    h = _make_ship_harness(edmc_plugin, monkeypatch)
    state = _ship_state({"occupiedcryopod": 3}, docked=True, station_type="Orbis", market_id=202)
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "Orbis",
        {"event": "Cargo", "timestamp": "2026-12-05T00:00:01Z", "Vessel": "Ship", "Count": 3,
         "Inventory": [{"Name": "occupiedcryopod", "Count": 3}]},
        state,
    )
    settle_commander_links(h.plugin)
    _drain(h.plugin)

    # Top-level SearchAndRescue (EDMC does not subtract top-level Name/Count from state["Cargo"]).
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "Orbis",
        {"event": "SearchAndRescue", "timestamp": "2026-12-05T00:00:05Z",
         "Name": "occupiedcryopod", "Count": 2},
        state,
    )
    _drain(h.plugin)
    assert h.plugin.cargo == {"occupiedcryopod": 1}
    assert h.published[-1]["cargo"] == {"occupiedcryopod": 1}

    # MissionCompleted without CommodityReward is a no-op; with CommodityReward updates hold.
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "Orbis",
        {"event": "MissionCompleted", "timestamp": "2026-12-05T00:00:06Z", "Reward": 50000},
        _ship_state({"occupiedcryopod": 1}, docked=True, station_type="Orbis", market_id=202),
    )
    _drain(h.plugin)
    assert len(h.published) == 2

    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "Orbis",
        {"event": "MissionCompleted", "timestamp": "2026-12-05T00:00:07Z",
         "CommodityReward": [{"Name": "gold", "Count": 4}]},
        _ship_state({"occupiedcryopod": 1, "gold": 4}, docked=True, station_type="Orbis", market_id=202),
    )
    _drain(h.plugin)
    assert h.plugin.cargo == {"occupiedcryopod": 1, "gold": 4}
    assert h.published[-1]["cargo"] == {"occupiedcryopod": 1, "gold": 4}

    # Swapping to an unnamed ship clears the stale previous ship_display_name.
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "Orbis",
        {"event": "Loadout", "timestamp": "2026-12-05T00:00:10Z",
         "Ship": "cutter", "ShipName": "", "ShipIdent": "CT-99", "CargoCapacity": 728, "Modules": []},
        _ship_state({"occupiedcryopod": 1, "gold": 4}, docked=True, station_type="Orbis", market_id=202,
                    ship_type="cutter", ship_name="", ship_ident="CT-99", capacity=728),
    )
    _drain(h.plugin)
    assert h.published[-1]["name"] == "CT-99"
    assert h.published[-1]["type"] == "cutter"
    assert h.published[-1]["maxCargo"] == 728


def test_startup_with_srv_cargo_json_does_not_publish_srv_cargo_as_mothership(
    edmc_plugin: tuple[Any, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Non-ship CargoJSON on StartUp prevents publishing SRV cargo as the mothership hold."""
    h = _make_ship_harness(edmc_plugin, monkeypatch)
    srv_cargo_json = {
        "event": "Cargo",
        "Vessel": "SRV",
        "Count": 2,
        "Inventory": [{"Name": "gold", "Count": 2}],
    }
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "",
        {"event": "StartUp", "timestamp": "2026-12-05T00:00:01Z", "Docked": False},
        _ship_state({"gold": 2}, docked=False, extra={"CargoJSON": srv_cargo_json}),
    )
    settle_commander_links(h.plugin)
    _drain(h.plugin)

    assert h.plugin.cargo == {}
    assert h.plugin.fc_handler.ship_cargo_tracker.current_ship_cargo() is None
    assert h.published == []


def test_saving_settings_after_shutdown_does_not_republish_logged_out_cargo(
    edmc_plugin: tuple[Any, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Saving preferences after ShutDown must not republish cargo from the ended session."""
    h = _make_ship_harness(edmc_plugin, monkeypatch)
    state = _ship_state({"steel": 600}, docked=False)
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "",
        {"event": "Cargo", "timestamp": "2026-12-05T00:00:01Z", "Vessel": "Ship", "Count": 600,
         "Inventory": [{"Name": "steel", "Count": 600}]},
        state,
    )
    settle_commander_links(h.plugin)
    _drain(h.plugin)
    assert len(h.published) == 1

    h.load.journal_entry("Alpha", False, "Sol", "", {"event": "ShutDown", "timestamp": "2026-12-05T00:01:00Z"}, state)
    h.plugin.apply_saved_prefs_credentials("test-key", False, "Alpha")
    _drain(h.plugin)

    assert len(h.published) == 1


def test_fighter_and_srv_round_trips_preserve_delivered_cargo_deduction(
    edmc_plugin: tuple[Any, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Launching/docking a fighter or SRV must not reseed delivered cargo from stale EDMC state."""
    h = _make_ship_harness(edmc_plugin, monkeypatch)
    stale_100 = _ship_state({"steel": 100}, docked=False)
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "Orbital Construction Site",
        {"event": "Cargo", "timestamp": "2026-12-05T00:00:01Z", "Vessel": "Ship", "Count": 100,
         "Inventory": [{"Name": "steel", "Count": 100}]},
        stale_100,
    )
    settle_commander_links(h.plugin)
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "Orbital Construction Site",
        {"event": "ColonisationContribution", "timestamp": "2026-12-05T00:00:02Z", "MarketID": 505,
         "Contributions": [{"Name": "steel", "Amount": 40}]},
        stale_100,
    )
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "",
        {"event": "Undocked", "timestamp": "2026-12-05T00:00:03Z", "StationName": "Orbital Construction Site"},
        stale_100,
    )
    # Fighter round trip (including fighter destruction) + SRV round trip with SRV Cargo event.
    h.load.journal_entry(
        "Alpha", False, "Sol", "", {"event": "LaunchFighter", "timestamp": "2026-12-05T00:00:04Z"}, stale_100,
    )
    h.load.journal_entry(
        "Alpha", False, "Sol", "", {"event": "Died", "timestamp": "2026-12-05T00:00:05Z"}, stale_100,
    )
    h.load.journal_entry(
        "Alpha", False, "Sol", "", {"event": "DockFighter", "timestamp": "2026-12-05T00:00:06Z"}, stale_100,
    )
    h.load.journal_entry(
        "Alpha", False, "Sol", "", {"event": "LaunchSRV", "timestamp": "2026-12-05T00:00:07Z"}, stale_100,
    )
    h.load.journal_entry(
        "Alpha", False, "Sol", "",
        {"event": "Cargo", "timestamp": "2026-12-05T00:00:08Z", "Vessel": "SRV", "Count": 1,
         "Inventory": [{"Name": "gold", "Count": 1}]},
        stale_100,
    )
    h.load.journal_entry(
        "Alpha", False, "Sol", "",
        {"event": "EjectCargo", "timestamp": "2026-12-05T00:00:08Z", "Type": "gold", "Count": 1},
        stale_100,
    )
    h.load.journal_entry(
        "Alpha", False, "Sol", "", {"event": "DockSRV", "timestamp": "2026-12-05T00:00:09Z"}, stale_100,
    )
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "",
        {"event": "EjectCargo", "timestamp": "2026-12-05T00:00:10Z", "Type": "steel", "Count": 10},
        _ship_state({"steel": 90}, docked=False),
    )
    _drain(h.plugin)

    assert h.plugin.cargo == {"steel": 50}
    assert [item["cargo"] for item in h.published] == [{"steel": 100}, {"steel": 60}, {"steel": 50}]


def test_technology_broker_and_engineer_contribution_stay_accurate_while_diverged(
    edmc_plugin: tuple[Any, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Broker and engineer commodity debits stay projected while EDMC cargo is diverged."""
    h = _make_ship_harness(edmc_plugin, monkeypatch)
    initial = {"steel": 100, "ceramiccomposites": 10, "gold": 5}
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "Orbis",
        {"event": "Cargo", "timestamp": "2026-12-05T00:00:01Z", "Vessel": "Ship", "Count": 115,
         "Inventory": [
             {"Name": "steel", "Count": 100},
             {"Name": "ceramiccomposites", "Count": 10},
             {"Name": "gold", "Count": 5},
         ]},
        _ship_state(initial, docked=True, station_type="Orbis", market_id=202),
    )
    settle_commander_links(h.plugin)
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "Orbis",
        {"event": "ColonisationContribution", "timestamp": "2026-12-05T00:00:02Z", "MarketID": 202,
         "Contributions": [{"Name": "steel", "Amount": 40}]},
        _ship_state(initial, docked=True, station_type="Orbis", market_id=202),
    )
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "Orbis",
        {"event": "TechnologyBroker", "timestamp": "2026-12-05T00:00:03Z",
         "Commodities": [{"Name": "ceramiccomposites", "Count": 10}]},
        _ship_state({"steel": 100, "gold": 5}, docked=True, station_type="Orbis", market_id=202),
    )
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "Orbis",
        {"event": "EngineerContribution", "timestamp": "2026-12-05T00:00:04Z",
         "Commodity": "gold", "Quantity": 5},
        _ship_state({"steel": 100}, docked=True, station_type="Orbis", market_id=202),
    )
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "",
        {"event": "CollectCargo", "timestamp": "2026-12-05T00:00:05Z", "Type": "titanium"},
        _ship_state({"steel": 100, "titanium": 1}, docked=False),
    )
    _drain(h.plugin)

    assert h.plugin.cargo == {"steel": 60, "titanium": 1}
    assert h.published[-1]["cargo"] == {"steel": 60, "titanium": 1}


def test_construction_stealth_keeps_local_deduction_without_publishing_delivery_update(
    edmc_plugin: tuple[Any, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Construction stealth suppresses API updates on ColonisationContribution while keeping local cargo accurate."""
    h = _make_ship_harness(edmc_plugin, monkeypatch, stealth_construction=True)
    contributed: list[dict[str, Any]] = []
    monkeypatch.setattr(h.plugin.api_client, "contribute_cargo", lambda *a, **kw: (contributed.append({}), True)[1])
    dock_state = _ship_state({"steel": 100}, docked=True, station_type="Orbis", market_id=505)
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "Orbital Construction Site",
        {"event": "Cargo", "timestamp": "2026-12-05T00:00:01Z", "Vessel": "Ship", "Count": 100,
         "Inventory": [{"Name": "steel", "Count": 100}]},
        dock_state,
    )
    settle_commander_links(h.plugin)
    _drain(h.plugin)
    assert [item["cargo"] for item in h.published] == [{"steel": 100}]

    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "Orbital Construction Site",
        {"event": "ColonisationContribution", "timestamp": "2026-12-05T00:00:02Z", "MarketID": 505,
         "Contributions": [{"Name": "steel", "Amount": 40}]},
        dock_state,
    )
    _drain(h.plugin)

    assert h.plugin.cargo == {"steel": 60}
    assert contributed == []
    assert [item["cargo"] for item in h.published] == [{"steel": 100}]

    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "",
        {"event": "EjectCargo", "timestamp": "2026-12-05T00:00:05Z", "Type": "steel", "Count": 10},
        _ship_state({"steel": 90}, docked=False),
    )
    _drain(h.plugin)

    assert h.plugin.cargo == {"steel": 50}
    assert [item["cargo"] for item in h.published] == [{"steel": 100}]

    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "",
        {"event": "Cargo", "timestamp": "2026-12-05T00:00:06Z", "Vessel": "Ship", "Count": 50,
         "Inventory": [{"Name": "steel", "Count": 50}]},
        _ship_state({"steel": 50}, docked=False),
    )
    _drain(h.plugin)

    assert h.plugin.cargo == {"steel": 50}
    assert [item["cargo"] for item in h.published] == [{"steel": 100}, {"steel": 50}]


def test_enabling_construction_stealth_before_worker_drains_cancels_queued_contribution_upload(
    edmc_plugin: tuple[Any, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Enabling construction stealth before a queued ColonisationContribution upload runs suppresses the POST."""
    h = _make_ship_harness(edmc_plugin, monkeypatch, stealth_construction=False)
    dock_state = _ship_state({"steel": 100}, docked=True, station_type="Orbis", market_id=505)
    h.load.journal_entry(
        "Alpha", False, "Sol", "Orbital Construction Site",
        {"event": "Cargo", "timestamp": "2026-12-05T00:00:01Z", "Vessel": "Ship", "Count": 100,
         "Inventory": [{"Name": "steel", "Count": 100}]},
        dock_state,
    )
    settle_commander_links(h.plugin)
    _drain(h.plugin)
    assert [item["cargo"] for item in h.published] == [{"steel": 100}]

    # Delivery queues a contribution-derived currentShip upload, then user enables construction stealth before drain.
    h.load.journal_entry(
        "Alpha", False, "Sol", "Orbital Construction Site",
        {"event": "ColonisationContribution", "timestamp": "2026-12-05T00:00:02Z", "MarketID": 505,
         "Contributions": [{"Name": "steel", "Amount": 40}]},
        dock_state,
    )
    h.stealth["construction"] = True
    h.plugin.apply_saved_prefs_credentials("test-key", False, "Alpha")
    _drain(h.plugin)

    assert h.plugin.cargo == {"steel": 60}
    assert [item["cargo"] for item in h.published] == [{"steel": 100}]


def test_srv_cargo_transfer_updates_preserved_ship_hold_after_construction_deduction(
    edmc_plugin: tuple[Any, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """SRV transfers update the preserved diverged mothership hold without writing carrier stock."""
    h = _make_ship_harness(edmc_plugin, monkeypatch)
    carrier_writes: list[Any] = []
    monkeypatch.setattr(
        h.plugin.api_client,
        "supply_fc",
        lambda mid, diff: (carrier_writes.append((mid, diff)), {"steel": 380})[1],
    )
    stale_100 = _ship_state({"steel": 100}, docked=False)
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "Orbital Construction Site",
        {"event": "Cargo", "timestamp": "2026-12-05T00:00:01Z", "Vessel": "Ship", "Count": 100,
         "Inventory": [{"Name": "steel", "Count": 100}]},
        _ship_state({"steel": 100}, docked=True, station_type="Orbis", market_id=505),
    )
    settle_commander_links(h.plugin)
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "Orbital Construction Site",
        {"event": "ColonisationContribution", "timestamp": "2026-12-05T00:00:02Z", "MarketID": 505,
         "Contributions": [{"Name": "steel", "Amount": 40}]},
        _ship_state({"steel": 100}, docked=True, station_type="Orbis", market_id=505),
    )
    h.load.journal_entry(
        "Alpha", False, "Sol", "", {"event": "LaunchSRV", "timestamp": "2026-12-05T00:00:03Z"}, stale_100,
    )
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "",
        {"event": "CargoTransfer", "timestamp": "2026-12-05T00:00:04Z",
         "Transfers": [{"Type": "gold", "Count": 2, "Direction": "toship"}]},
        _ship_state({"steel": 100, "gold": 2}, docked=False, extra={"IsSRV": True}),
    )
    _drain(h.plugin)
    assert carrier_writes == []
    assert [item["cargo"] for item in h.published] == [{"steel": 100}, {"steel": 60}]

    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "",
        {"event": "DockSRV", "timestamp": "2026-12-05T00:00:05Z"},
        _ship_state({"steel": 100, "gold": 2}, docked=False),
    )
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "",
        {"event": "EjectCargo", "timestamp": "2026-12-05T00:00:06Z", "Type": "steel", "Count": 10},
        _ship_state({"steel": 90, "gold": 2}, docked=False),
    )
    _drain(h.plugin)

    assert carrier_writes == []
    assert h.plugin.cargo == {"steel": 50, "gold": 2}
    assert [item["cargo"] for item in h.published] == [
        {"steel": 100},
        {"steel": 60},
        {"steel": 50, "gold": 2},
    ]


def test_in_flight_publish_under_old_api_key_does_not_suppress_new_key_refresh(
    edmc_plugin: tuple[Any, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An in-flight upload completing under an old key must not suppress the queued new-key refresh."""
    h = _make_ship_harness(edmc_plugin, monkeypatch, api_key="old-key")
    keys_seen: list[str] = []
    rotated = [False]

    def publish_with_midflight_key_change(payload: dict[str, Any], *, api_key: str) -> bool:
        keys_seen.append(api_key)
        h.published.append(dict(payload))
        if not rotated[0]:
            rotated[0] = True
            h.cfg_key[0] = "new-key"
            h.plugin.apply_saved_prefs_credentials("new-key", False, "Alpha")
        return True

    monkeypatch.setattr(h.plugin.api_client, "publish_current_ship", publish_with_midflight_key_change)

    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "",
        {"event": "Cargo", "timestamp": "2026-12-05T00:00:01Z", "Vessel": "Ship", "Count": 300,
         "Inventory": [{"Name": "steel", "Count": 300}]},
        _ship_state({"steel": 300}, docked=False),
    )
    settle_commander_links(h.plugin)
    _drain(h.plugin)

    assert keys_seen == ["old-key", "new-key"]
    assert [item["cargo"] for item in h.published] == [{"steel": 300}, {"steel": 300}]


def test_startup_after_contribution_subtracts_missed_journal_delivery(
    edmc_plugin: tuple[Any, Any], monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """Startup catch-up reconciles trailing ColonisationContribution lines that EDMC did not deduct."""
    h = _make_ship_harness(edmc_plugin, monkeypatch)
    monkeypatch.setattr(
        h.load.config,
        "get_str",
        lambda key: (
            str(tmp_path) if key == "journaldir"
            else (h.cfg_key[0] if key == "ravencolonial_api_key" else "")
        ),
    )
    journal_lines = [
        {"timestamp": "2026-12-05T00:00:00Z", "event": "LoadGame", "Commander": "Alpha"},
        {"timestamp": "2026-12-05T00:00:01Z", "event": "Cargo", "Vessel": "Ship", "Count": 100,
         "Inventory": [{"Name": "steel", "Count": 100}]},
        {"timestamp": "2026-12-05T00:00:02Z", "event": "ColonisationContribution", "MarketID": 505,
         "Contributions": [{"Name": "$steel_name;", "Amount": 40}]},
    ]
    (tmp_path / "Journal.2026-12-05T000000.01.log").write_text(
        "\n".join(json.dumps(row) for row in journal_lines) + "\n",
        encoding="utf-8",
    )

    # EDMC catch-up still reports 100 steel because monitor.py ignores ColonisationContribution.
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "",
        {"event": "StartUp", "timestamp": "2026-12-05T00:00:03Z", "Docked": False},
        _ship_state({"steel": 100}, docked=False),
    )
    settle_commander_links(h.plugin)
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "",
        {"event": "EjectCargo", "timestamp": "2026-12-05T00:00:06Z", "Type": "steel", "Count": 10},
        _ship_state({"steel": 90}, docked=False),
    )
    _drain(h.plugin)

    assert h.plugin.cargo == {"steel": 50}
    assert [item["cargo"] for item in h.published] == [{"steel": 60}, {"steel": 50}]


@pytest.mark.parametrize("scenario", ["sparse-inventory", "on-foot-death", "covered-delivery", "rescue"])
def test_startup_reconciles_only_uncovered_cargo_changes(
    edmc_plugin: tuple[Any, Any], monkeypatch: pytest.MonkeyPatch, tmp_path: Path, scenario: str,
) -> None:
    """Startup keeps the latest verified inventory and replays only the missing changes after it."""
    h = _make_ship_harness(edmc_plugin, monkeypatch)
    monkeypatch.setattr(h.load.config, "get_str", lambda key: {
        "journaldir": str(tmp_path), "ravencolonial_api_key": "test-key",
    }.get(key, ""))
    commodity, initial = ("occupiedcryopod", 3) if scenario == "rescue" else ("steel", 100)
    amount_remaining = 1 if scenario == "rescue" else 60
    stamp = "2026-12-05T00:00:02Z"
    snapshot = {
        "event": "Cargo", "timestamp": "2026-12-05T00:00:01Z", "Vessel": "Ship", "Count": initial,
        "Inventory": [{"Name": commodity, "Count": initial}],
    }
    mutation = {"event": "ColonisationContribution", "timestamp": stamp,
                "Contributions": [{"Name": "steel", "Amount": 40}]}
    if scenario == "rescue":
        mutation = {"event": "SearchAndRescue", "timestamp": stamp, "Name": commodity, "Count": 2}
    rows = [snapshot, mutation]
    current = initial
    if scenario == "sparse-inventory":
        rows.append({"event": "Cargo", "timestamp": "2026-12-05T00:00:03Z", "Vessel": "Ship", "Count": 60})
    elif scenario == "on-foot-death":
        rows.extend({"event": event, "timestamp": f"2026-12-05T00:00:0{second}Z"}
                    for second, event in enumerate(("Disembark", "Died", "Embark"), start=3))
    elif scenario == "covered-delivery":
        snapshot = {**snapshot, "timestamp": stamp, "Count": 60, "Inventory": [{"Name": "steel", "Count": 60}]}
        current = 60
    (tmp_path / "Journal.2026-12-05T000000.01.log").write_text(
        "\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8",
    )
    h.load.journal_entry(
        "Alpha", False, "Sol", "",
        {"event": "StartUp", "timestamp": "2026-12-05T00:00:07Z", "Docked": False},
        _ship_state({commodity: current}, extra={"CargoJSON": snapshot}),
    )
    settle_commander_links(h.plugin)
    _drain(h.plugin)
    assert [item["cargo"] for item in h.published] == [{commodity: amount_remaining}]


def test_shutdown_does_not_drop_final_queued_cargo_update(
    edmc_plugin: tuple[Any, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A final empty Cargo update queued right before ShutDown must still be delivered."""
    h = _make_ship_harness(edmc_plugin, monkeypatch)
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "",
        {"event": "Cargo", "timestamp": "2026-12-05T00:00:01Z", "Vessel": "Ship", "Count": 300,
         "Inventory": [{"Name": "steel", "Count": 300}]},
        _ship_state({"steel": 300}, docked=False),
    )
    settle_commander_links(h.plugin)
    _drain(h.plugin)
    assert [item["cargo"] for item in h.published] == [{"steel": 300}]

    # Final Cargo(0) is still queued when ShutDown arrives.
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "",
        {"event": "Cargo", "timestamp": "2026-12-05T00:00:10Z", "Vessel": "Ship", "Count": 0, "Inventory": []},
        _ship_state({}, docked=False),
    )
    h.load.journal_entry(
        "Alpha",
        False,
        "Sol",
        "",
        {"event": "ShutDown", "timestamp": "2026-12-05T00:00:11Z"},
        _ship_state({}, docked=False),
    )
    _drain(h.plugin)

    assert [item["cargo"] for item in h.published] == [{"steel": 300}, {}]


def test_docking_srv_publishes_the_changed_ship_hold_before_flight(
    edmc_plugin: tuple[Any, Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Returning to the ship uploads the SRV transfer without waiting for another cargo event."""
    h = _make_ship_harness(edmc_plugin, monkeypatch)
    state = _ship_state({"steel": 60})
    h.load.journal_entry("Alpha", False, "Sol", "", {
        "event": "Cargo", "timestamp": "2026-12-05T00:00:01Z", "Vessel": "Ship", "Count": 60,
        "Inventory": [{"Name": "steel", "Count": 60}],
    }, state)
    h.load.journal_entry("Alpha", False, "Sol", "",
                         {"event": "LaunchSRV", "timestamp": "2026-12-05T00:00:02Z"}, state)
    h.load.journal_entry("Alpha", False, "Sol", "", {
        "event": "CargoTransfer", "timestamp": "2026-12-05T00:00:03Z",
        "Transfers": [{"Type": "gold", "Count": 2, "Direction": "toship"}],
    }, {**state, "IsSRV": True})
    settle_commander_links(h.plugin)
    _drain(h.plugin)
    assert [item["cargo"] for item in h.published] == [{"steel": 60}]

    h.load.journal_entry("Alpha", False, "Sol", "",
                         {"event": "DockSRV", "timestamp": "2026-12-05T00:00:04Z"}, state)
    _drain(h.plugin)
    assert [item["cargo"] for item in h.published] == [{"steel": 60}, {"steel": 60, "gold": 2}]
