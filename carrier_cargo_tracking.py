"""Attribute ship inventory changes without counting journal movements twice."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping, Optional

from .api.client import normalize_commodity_key


def cargo_change_missing_from_edmc(entry: Mapping[str, Any]) -> bool:
    """Return True when EDMC does not mirror this event's cargo delta into state['Cargo']."""
    event = entry.get('event')
    if event == 'ColonisationContribution':
        return True
    return event == 'SearchAndRescue' and not isinstance(entry.get('Items'), list)


def main_ship_from_journal(entry: Mapping[str, Any]) -> Optional[bool]:
    """Return the vehicle mode established by this row, if any."""
    event = entry.get('event')
    if event == 'LoadGame':
        ship = str(entry.get('Ship') or '').lower()
        return not any(kind in ship for kind in ('suit', 'buggy', 'fighter'))
    if event in {'LaunchSRV', 'LaunchFighter'} and entry.get('PlayerControlled') is not False:
        return False
    if event in {'Disembark', 'JoinACrew'}:
        return False
    if event in {'DockSRV', 'DockFighter', 'QuitACrew'}:
        return True
    if event == 'Embark':
        return not any(entry.get(key) for key in ('SRV', 'Taxi', 'Multicrew'))
    return None


def ship_cargo_sidecar(state: Mapping[str, Any]) -> Optional[Mapping[str, Any]]:
    """Return a complete EDMC sidecar for the main ship."""
    sidecar = state.get('CargoJSON')
    if (isinstance(sidecar, Mapping) and sidecar.get('Vessel') == 'Ship'
            and complete_cargo_inventory(sidecar) is not None):
        return sidecar
    return None


def _startup_ship_cargo(state: Mapping[str, Any], *, journal_empty: bool) -> Optional[dict[str, int]]:
    """EDMC has already replayed the journal when it synthesizes StartUp."""
    sidecar = state.get('CargoJSON')
    if isinstance(sidecar, Mapping) and str(sidecar.get('Vessel') or 'Ship').lower() != 'ship':
        return None
    raw = state.get('Cargo')
    if not isinstance(raw, Mapping):
        return None
    cargo = cargo_counts(raw)
    if cargo or journal_empty or isinstance(sidecar, Mapping) and complete_cargo_inventory(sidecar) == {}:
        return cargo
    return None


def cargo_counts(cargo: Mapping[str, Any]) -> dict[str, int]:
    """Normalize a ship snapshot, retaining an observed empty hold."""
    result: dict[str, int] = {}
    for raw_key, raw_value in cargo.items():
        key = normalize_commodity_key(str(raw_key).lower())
        try:
            amount = int(raw_value)
        except (TypeError, ValueError):
            continue
        if key and amount > 0:
            result[key] = result.get(key, 0) + amount
    return result


def _positive_count(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def read_market_cargo_snapshot(entry: Mapping[str, Any], journal_dir: Optional[str]) -> Optional[dict[str, int]]:
    """Read a complete main-ship inventory belonging to this trade, never a past or future event."""
    if not journal_dir or not entry.get("timestamp"):
        return None
    try:
        data = json.loads((Path(journal_dir) / "Cargo.json").read_text(encoding="utf-8"))
        if not isinstance(data, Mapping):
            return None
        if (data.get("timestamp") != entry["timestamp"] or data.get("Vessel") != "Ship"
                or data.get("event") != "Cargo"):
            return None
        return _complete_file_inventory(data)
    except (OSError, UnicodeError, ValueError, TypeError, KeyError):
        return None


def complete_cargo_inventory(data: Mapping[str, Any]) -> Optional[dict[str, int]]:
    """Validate and aggregate a complete Inventory/Count payload, summing duplicate commodity stacks."""
    inventory = data.get("Inventory")
    if not isinstance(inventory, list) or not _nonnegative_integer(data.get("Count")):
        return None
    cargo: dict[str, int] = {}
    for item in inventory:
        if not isinstance(item, Mapping):
            return None
        name = item.get("Name")
        amount = item.get("Count")
        if not isinstance(name, str) or not _nonnegative_integer(amount):
            return None
        key = normalize_commodity_key(name)
        if not key:
            return None
        cargo[key] = cargo.get(key, 0) + amount
    if sum(cargo.values()) != data["Count"]:
        return None
    return cargo_counts(cargo)


_complete_file_inventory = complete_cargo_inventory


def _nonnegative_integer(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _event_time(value: Any) -> Optional[float]:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.timestamp() if parsed.tzinfo is not None else None
    except ValueError:
        return None


def _add_signed(target: dict[str, int], changes: Mapping[str, int], sign: int = 1) -> None:
    for key, amount in changes.items():
        value = target.get(key, 0) + sign * amount
        if value:
            target[key] = value
        else:
            target.pop(key, None)


@dataclass
class InventoryWindow:
    """Retain one physical interval until its attribution can be proved safely."""

    before: dict[str, int]
    cargo: Optional[dict[str, int]]
    time: Optional[float]
    known: dict[str, int]
    reason: str


@dataclass
class CargoDecision:
    """Checkpoint this movement and its exact evidence together before dispatch."""

    ship: Optional[dict[str, int]] = None
    delta: dict[str, int] = field(default_factory=dict)
    evidence: Optional[dict[str, Any]] = None
    generation: int = 0


class CarrierShipCargoTracker:
    """Own ship freshness and one conservative bank-inference window."""

    def __init__(self) -> None:
        self.in_main_ship = True
        self.reset()

    def reset(self, cargo: Optional[Mapping[str, Any]] = None) -> None:
        """Start a new dock/vehicle context without replaying the previous context's evidence."""
        self._before = cargo_counts(cargo) if cargo is not None else None
        self._ship = None if self._before is None else dict(self._before)
        self._point_time: Optional[float] = None
        self._point_complete = False
        self._bank_baseline_trusted = False
        self._covered_intervals: list[tuple[Optional[float], float]] = []
        self._preserved_origin_credits: dict[float, dict[str, int]] = {}
        self._ship_time: Optional[float] = None
        self._ship_complete = False
        self._ship_trusted = True
        self._origin_time: Optional[float] = None
        self._origin_inventory: Optional[dict[str, int]] = None
        self._origin_known = cargo is not None
        self._known: dict[str, int] = {}
        self._known_time: Optional[float] = None
        self._ship_known: dict[str, int] = {}
        self._ship_ambiguous = False
        self._pending: Optional[InventoryWindow] = None
        self._manual_cutoff: Optional[float] = None
        self._manual = False
        self._journal_time: Optional[float] = None
        self._generation = getattr(self, '_generation', 0) + 1

    def context_generation(self) -> int:
        """Identify the dock lifetime owning the returned checkpoint."""
        return self._generation

    def point_time(self) -> Optional[float]:
        """Return the timestamp of the last accepted bank-reconciliation point."""
        return self._point_time

    def current_ship_cargo(self) -> Optional[dict[str, int]]:
        """Return the last known main-ship hold, preserving confirmed empty holds distinct from None."""
        return None if self._ship is None else dict(self._ship)

    def seed_ship_cargo(
        self, state: Mapping[str, Any], missed_changes: list[dict[str, Any]], *, journal_empty: bool,
    ) -> Optional[dict[str, int]]:
        """Seed from EDMC's hold after accounting for deliveries since the last ship inventory."""
        if not self.is_main_ship(state) or (cargo := _startup_ship_cargo(state, journal_empty=journal_empty)) is None:
            return None
        for entry in missed_changes:
            _add_signed(cargo, self._ship_changes(entry))
        self.reset(cargo)
        return self.current_ship_cargo()

    def reset_dock(self, fallback: Optional[Mapping[str, Any]] = None) -> None:
        """Clear carrier reconciliation while retaining the last ship observation."""
        ship, stamp, complete = self._ship, self._ship_time, self._ship_complete
        known, ambiguous, trusted = self._ship_known, self._ship_ambiguous, self._ship_trusted
        self.reset(ship if ship is not None and not (known or ambiguous or not trusted) else fallback)
        if ship is not None:
            self._ship, self._ship_time, self._ship_complete = ship, stamp, complete
            self._ship_known, self._ship_ambiguous, self._ship_trusted = known, ambiguous, trusted

    def promote_to_bank(self, *, had_deferred_trades: bool = False) -> None:
        """Clear an untrusted non-bank baseline after deferred trades, preserving trustworthy boundaries."""
        if not had_deferred_trades or self._bank_baseline_trusted:
            return
        self._preserve_origin_credit()
        self._before = None
        self._point_time = None
        self._point_complete = False
        self._origin_time = None
        self._origin_inventory = None
        self._origin_known = False
        self._known.clear()
        self._known_time = None
        self._pending = None
        self._generation += 1

    def _preserve_origin_credit(self) -> None:
        if (self._origin_known or self._origin_time is None
                or self._origin_inventory is None or self._before is None):
            return
        credited = {
            key: value
            for key in self._origin_inventory.keys() | self._before.keys()
            if (value := self._origin_inventory.get(key, 0) - self._before.get(key, 0))
        }
        if credited:
            bucket = self._preserved_origin_credits.setdefault(self._origin_time, {})
            _add_signed(bucket, credited)

    def is_main_ship(self, state: Optional[Mapping[str, Any]] = None) -> bool:
        """Exclude on-foot, SRV and fighter state from mothership cargo."""
        state = state or {}
        ship = str(state.get('ShipType') or '').lower()
        return self.in_main_ship and not (
            'buggy' in ship or 'fighter' in ship or 'suit' in ship or state.get('Captain')
            or state.get('OnFoot') or state.get('IsSRV') or state.get('Taxi') or state.get('Multicrew')
        )

    def observe_dashboard(self, entry: Mapping[str, Any]) -> None:
        """Reset context when Elite's vehicle flags leave the main ship."""
        flags = int(entry.get('Flags', 0))
        flags2 = int(entry.get('Flags2', 0))
        if flags & ((1 << 24) | (1 << 25) | (1 << 26)) or flags2 & 7:
            self._set_main_ship(bool(flags & (1 << 24)) and not bool(flags2 & 7))

    def _set_main_ship(self, in_main_ship: bool) -> None:
        if self.in_main_ship != in_main_ship:
            self.in_main_ship = in_main_ship
            self.reset_dock()

    def observe_journal(self, entry: Mapping[str, Any], state: Mapping[str, Any], market_id: Any) -> None:
        """Consume context changes only; process owns every movement exactly once."""
        event = entry.get('event')
        in_main_ship = main_ship_from_journal(entry)
        if in_main_ship is not None:
            self._set_main_ship(in_main_ship)
        if event in {'LoadGame', 'ShutDown', 'ShipyardSwap', 'ShipyardBuy'}:
            self.reset()
        elif event == 'Died' and self.is_main_ship(state):
            self.reset({})
            self._ship_time = _event_time(entry.get('timestamp'))
        else:
            self._observe_dock_context(event, entry, state, market_id)

    def _observe_dock_context(
        self, event: Any, entry: Mapping[str, Any], state: Mapping[str, Any], market_id: Any,
    ) -> None:
        if event in {'Docked', 'Location', 'Undocked'}:
            self.reset_dock(self._dock_fallback(state))
        elif event == 'StartUp':
            self.reset_dock()
        elif event in {'MarketBuy', 'MarketSell'} and str(entry.get('MarketID')) != str(market_id):
            self.reset(self._dock_fallback(state))

    def _dock_fallback(self, state: Mapping[str, Any]) -> Optional[Mapping[str, Any]]:
        cargo = state.get('Cargo')
        if self.is_main_ship(state) and isinstance(cargo, Mapping) and cargo_counts(cargo):
            return cargo
        return None

    def cover_manifest(self) -> None:
        """Capture attribution coverage when a full correction is reserved, rather than acknowledged."""
        cutoff = max((point for point in (self._ship_time, self._journal_time) if point is not None), default=None)
        ship = None if self._ship is None else dict(self._ship)
        point = (None if self._ship is None or self._pending is not None or self._ship_ambiguous
                 else dict(self._ship))
        if point is not None:
            _add_signed(point, self._ship_known)
            point = cargo_counts(point)
        self.reset(point)
        self._ship = point if point is not None else ship
        self._ship_trusted = point is not None
        self._bank_baseline_trusted = point is not None
        self._manual = True
        self._manual_cutoff = cutoff
        self._point_time = self._ship_time = cutoff

    @staticmethod
    def _ship_changes(entry: Mapping[str, Any]) -> dict[str, int]:
        event = entry.get('event')
        if event == 'CargoTransfer':
            return CarrierShipCargoTracker._transfer_changes(entry)
        if event == 'ColonisationContribution':
            return CarrierShipCargoTracker._item_list_changes(entry.get('Contributions'), 'Name', 'Amount', -1)
        if event == 'SearchAndRescue':
            return CarrierShipCargoTracker._search_and_rescue_changes(entry)
        if event == 'MissionCompleted':
            return CarrierShipCargoTracker._item_list_changes(entry.get('CommodityReward'), 'Name', 'Count', 1, 1)
        if event == 'TechnologyBroker':
            return CarrierShipCargoTracker._item_list_changes(entry.get('Commodities'), 'Name', 'Count', -1)
        if event == 'EngineerContribution':
            return CarrierShipCargoTracker._item_list_changes([entry], 'Commodity', 'Quantity', -1)
        if event in {'BuyDrones', 'SellDrones'}:
            count = _positive_count(entry.get('Count'))
            return {'drones': count if event == 'BuyDrones' else -count} if count else {}
        signs = {'MarketBuy': 1, 'MarketSell': -1, 'EjectCargo': -1, 'CollectCargo': 1, 'MiningRefined': 1}
        key = normalize_commodity_key(str(entry.get('Type') or '').lower())
        count = _positive_count(entry.get('Count', 1))
        return {key: signs[event] * count} if event in signs and key and count else {}

    @staticmethod
    def _item_list_changes(
        items: Any, name_key: str, count_key: str, sign: int, default_count: int = 0,
    ) -> dict[str, int]:
        result: dict[str, int] = {}
        if not isinstance(items, list):
            return result
        for item in items:
            if not isinstance(item, Mapping):
                continue
            key = normalize_commodity_key(str(item.get(name_key) or '').lower())
            count = _positive_count(item.get(count_key, default_count))
            if key and count:
                _add_signed(result, {key: sign * count})
        return result

    @staticmethod
    def _search_and_rescue_changes(entry: Mapping[str, Any]) -> dict[str, int]:
        items = entry.get('Items')
        if isinstance(items, list):
            return CarrierShipCargoTracker._item_list_changes(items, 'Name', 'Count', -1, 1)
        key = normalize_commodity_key(str(entry.get('Name') or '').lower())
        count = _positive_count(entry.get('Count', 1))
        return {key: -count} if key and count else {}

    @staticmethod
    def _transfer_changes(
        entry: Mapping[str, Any], directions: tuple[str, str] = ('toship', 'tocarrier'),
    ) -> dict[str, int]:
        result: dict[str, int] = {}
        for transfer in entry.get('Transfers') or []:
            if not isinstance(transfer, Mapping):
                continue
            key = normalize_commodity_key(str(transfer.get('Type') or '').lower())
            direction = str(transfer.get('Direction') or '').lower()
            count = _positive_count(transfer.get('Count'))
            if key and count and direction in directions:
                _add_signed(result, {key: count if direction == 'toship' else -count})
        return result

    def process_srv_transfer(self, entry: Mapping[str, Any]) -> CargoDecision:
        """Keep ship-to-SRV transfers out of carrier accounting."""
        stamp = _event_time(entry.get('timestamp'))
        changes = self._transfer_changes(entry, ('toship', 'tosrv'))
        if not changes or not self._partial_stamp_allowed(stamp, allow_same_second=True):
            return self._decision()
        ship = self._project_ship_from_known(changes)
        if ship is None:
            return self._decision()
        observed = self._ship_observation(ship, stamp, complete=False)
        self.reset_dock()
        return self._decision(observed)

    def pre_point_debits(
        self, entry: Mapping[str, Any], state: Mapping[str, Any], *, complete: bool, bank: bool, point_time: float,
    ) -> dict[str, int]:
        """Return negative ship-only changes that definitively precede the last accepted bank point."""
        event = entry.get('event')
        if (not bank or complete or not self.is_main_ship(state)
                or event in {'Cargo', 'MarketBuy', 'MarketSell', 'CargoTransfer'}
                or self._pending is not None or self._before is None or self._point_time != point_time):
            return {}
        stamp = _event_time(entry.get('timestamp'))
        if stamp is None or stamp >= self._point_time:
            return {}
        if self._manual_covers(stamp) or (self._journal_time is not None and stamp < self._journal_time):
            return {}
        if not self._origin_known and self._origin_time is not None and stamp <= self._origin_time:
            return {}
        return {key: value for key, value in self._ship_changes(entry).items() if value < 0}

    def process(
        self, entry: Mapping[str, Any], state: Mapping[str, Any], cargo: Optional[Mapping[str, int]],
        *, complete: bool, carrier: bool, bank: bool, available: Optional[Mapping[str, int]],
        offset: Optional[Mapping[str, int]] = None, may_promote_to_bank: bool = False,
    ) -> CargoDecision:
        """Return the ship observation, signed delivery and evidence for one ordered journal callback."""
        if entry.get('event') == 'Cargo' and str(entry.get('Vessel') or 'Ship').lower() != 'ship':
            return self._decision()
        if not self.is_main_ship(state):
            return self._decision()
        event = entry.get('event')
        stamp = _event_time(entry.get('timestamp'))
        changes = self._ship_changes(entry)
        trade = event in {'MarketBuy', 'MarketSell', 'CargoTransfer'}
        explicit = {key: -value for key, value in changes.items()} if trade and carrier else {}
        if trade and not changes:
            return self._decision()
        if not self._ordered(event, stamp):
            return self._decision()
        observed = self._observe_inventory(entry, cargo, stamp, complete)
        if not bank:
            return self._nonbank_event(
                entry, state, observed, stamp, explicit, allow_unseeded=not may_promote_to_bank,
            )
        decision = self._bank_event(
            entry, state, observed if complete else None, stamp, explicit, available, offset=offset,
        )
        if observed is not None:
            decision.ship = observed
        return decision

    def _observe_inventory(
        self, entry: Mapping[str, Any], cargo: Optional[Mapping[str, int]], stamp: Optional[float], complete: bool,
    ) -> Optional[dict[str, int]]:
        valid_view = (entry.get('event') == 'Cargo' and bool(cargo)
                      and sum(cargo_counts(cargo).values()) == _positive_count(entry.get('Count')))
        return (self._ship_observation(cargo, stamp, complete=True)
                if cargo is not None and (complete or valid_view) else None)

    def _nonbank_event(
        self, entry: Mapping[str, Any], state: Mapping[str, Any], observed: Optional[dict[str, int]],
        stamp: Optional[float], explicit: dict[str, int], *, allow_unseeded: bool = False,
    ) -> CargoDecision:
        from_file = observed is not None
        changes = self._ship_changes(entry)
        if observed is None and changes:
            observed = self._project_nonbank_ship(entry, state, stamp, changes, allow_unseeded=allow_unseeded)
        if observed is not None:
            self._ship_observation(observed, stamp, complete=from_file)
            if self._pending is not None:
                # Leave persisted uncertainty opaque until resync; do not bind it to the new point.
                self._generation += 1
            self._accept(observed, stamp, complete=from_file, bank_trusted=False)
            self._origin_known = True
        elif changes:
            self._record_ship_known(changes, stamp)
            self._bank_baseline_trusted = False
        return self._decision(observed, explicit)

    def _project_nonbank_ship(
        self, entry: Mapping[str, Any], state: Mapping[str, Any], stamp: Optional[float],
        changes: Mapping[str, int], *, allow_unseeded: bool,
    ) -> Optional[dict[str, int]]:
        if self._pending is not None:
            return None
        state_exempt = cargo_change_missing_from_edmc(entry)
        sidecar = ship_cargo_sidecar(state) if state_exempt else None
        covered_by_sidecar = sidecar is not None and _event_time(sidecar.get('timestamp')) == stamp
        allow_same_second = not self._ship_complete or (state_exempt and not covered_by_sidecar)
        if not self._partial_stamp_allowed(stamp, allow_same_second=allow_same_second):
            return None
        if self._ship is None and allow_unseeded and not state_exempt:
            raw = state.get('Cargo')
            return (cargo_counts(raw) or None) if isinstance(raw, Mapping) else None
        return self._project_ship_from_known(changes, clamp_zero=state_exempt)

    def _ordered(self, event: Any, stamp: Optional[float]) -> bool:
        if (self._manual and stamp is not None and self._manual_cutoff is not None
                and stamp < self._manual_cutoff):
            return False
        if event != 'Cargo' and stamp is not None:
            if self._journal_time is not None and stamp < self._journal_time:
                self._hold(None, self._point_time, 'journal_order')
                return False
            self._journal_time = stamp
        return True

    def _bank_event(
        self, entry: Mapping[str, Any], state: Mapping[str, Any], observed: Optional[dict[str, int]],
        stamp: Optional[float], explicit: dict[str, int], available: Optional[Mapping[str, int]],
        *, offset: Optional[Mapping[str, int]] = None,
    ) -> CargoDecision:
        if self._pending is not None and self._pending.reason == 'journal_order':
            return self._decision(observed)
        changes = self._ship_changes(entry)
        trade = entry.get('event') in {'MarketBuy', 'MarketSell', 'CargoTransfer'}
        if self._manual_covers(stamp):
            if changes:
                self._hold(None, self._manual_cutoff, 'manual_order')
            return self._decision(observed)
        if entry.get('event') == 'Cargo':
            delta = self._snapshot(observed, stamp, available) if observed is not None else {}
            return self._decision(observed, delta)
        historical = (not self._origin_known and self._origin_time is not None
                      and stamp is not None and stamp <= self._origin_time)
        if historical:
            return self._historical(changes, observed, stamp, explicit, available)
        if self._before is None:
            return self._known_without_bank_baseline(entry, state, observed, stamp, explicit, available)
        if not trade:
            return self._ship_only(changes, observed, stamp, available, offset=offset)
        return self._trade(entry, state, observed, stamp, explicit, available)

    def _apply_preserved_origin_credit(
        self, changes: Mapping[str, int], observed: Optional[dict[str, int]],
        stamp: Optional[float], explicit: dict[str, int], available: Optional[Mapping[str, int]],
    ) -> Optional[CargoDecision]:
        if stamp is None or stamp not in self._preserved_origin_credits or not changes:
            return None
        origin_credit = self._preserved_origin_credits[stamp]
        inferred = {key: origin_credit.pop(key, 0) for key in changes if key in origin_credit}
        if not origin_credit:
            self._preserved_origin_credits.pop(stamp, None)
        delta = dict(explicit)
        _add_signed(delta, inferred, -1)
        self._hold(None, self._point_time if self._point_time is not None else stamp, 'origin')
        return self._decision(observed, delta if self._funded(delta, available) else {})

    def _record_covered_interval(self, start: Optional[float], end: float) -> None:
        if start is not None and end <= start:
            return
        if self._covered_intervals:
            prev_start, prev_end = self._covered_intervals[-1]
            if start is None or start <= prev_end:
                merged_start = None if (prev_start is None or start is None) else min(prev_start, start)
                self._covered_intervals[-1] = (merged_start, max(prev_end, end))
                return
        self._covered_intervals.append((start, end))

    def _covered_before_baseline(
        self, stamp: Optional[float], observed: Optional[dict[str, int]], explicit: dict[str, int],
    ) -> bool:
        if not (explicit and stamp is not None and self._covered_intervals):
            return False
        matching = [
            (start, end) for start, end in self._covered_intervals
            if (start is None or stamp > start) and (stamp < end or (observed is None and stamp == end))
        ]
        if not matching:
            return False
        if self._pending is None and any(stamp == end for _, end in matching):
            self._hold(None, stamp, 'ambiguous')
        return True

    def _known_without_bank_baseline(
        self, entry: Mapping[str, Any], state: Mapping[str, Any], observed: Optional[dict[str, int]],
        stamp: Optional[float], explicit: dict[str, int], available: Optional[Mapping[str, int]] = None,
    ) -> CargoDecision:
        changes = self._ship_changes(entry)
        preserved = self._apply_preserved_origin_credit(changes, observed, stamp, explicit, available)
        if preserved is not None:
            return preserved
        if self._covered_before_baseline(stamp, observed, explicit):
            return self._decision()
        if observed is not None and self._pending is None:
            self._seed_baseline(observed, stamp)
        elif self._pending is not None:
            self._record_known(changes, stamp, ship_updated=observed is not None)
        elif observed is None and not explicit:
            self._record_ship_known(changes, stamp)
        if observed is None and explicit:
            candidate = self._partial_ship(entry, state, stamp)
            if candidate is not None and (not self._ship_trusted or self._matches_ship(candidate, changes)):
                observed = self._ship_observation(candidate, stamp, complete=False)
            else:
                self._record_ship_known(changes, stamp)
        return self._decision(observed, explicit)

    def _manual_covers(self, stamp: Optional[float]) -> bool:
        return self._manual and (stamp is None or self._manual_cutoff is not None and stamp <= self._manual_cutoff)

    def _historical(
        self, changes: Mapping[str, int], observed: Optional[dict[str, int]], stamp: Optional[float],
        explicit: dict[str, int], available: Optional[Mapping[str, int]],
    ) -> CargoDecision:
        preserved = self._apply_preserved_origin_credit(changes, observed, stamp, explicit, available)
        if preserved is not None:
            return preserved
        if stamp != self._origin_time or self._origin_inventory is None:
            return self._decision(observed, explicit)
        inferred = {key: self._origin_inventory.get(key, 0) - (self._before or {}).get(key, 0)
                    for key in changes}
        delta = dict(explicit)
        _add_signed(delta, inferred, -1)
        for key in changes:
            self._origin_inventory[key] = (self._before or {}).get(key, 0)
        self._hold(None, self._point_time, 'origin')
        return self._decision(observed, delta if self._funded(delta, available) else {})

    def _ship_only(
        self, changes: Mapping[str, int], observed: Optional[dict[str, int]],
        stamp: Optional[float], available: Optional[Mapping[str, int]],
        *, offset: Optional[Mapping[str, int]] = None,
    ) -> CargoDecision:
        if offset:
            adjusted = dict(changes)
            _add_signed(adjusted, offset, -1)
            changes = adjusted
            if not changes:
                return self._decision(observed)
        if (observed is None and self._pending is None and stamp is not None
                and self._point_time is not None and stamp < self._point_time):
            if self._funded(changes, available):
                return self._decision(None, dict(changes))
            self._hold(dict(self._before or {}), self._point_time, 'funds', known=dict(changes))
            return self._decision()
        if observed is not None:
            return self._ship_only_with_file(changes, observed, stamp, available)
        self._record_known(changes, stamp, defer_same=True, ship_updated=False)
        return self._decision()

    def _ship_only_with_file(
        self, changes: Mapping[str, int], observed: dict[str, int],
        stamp: Optional[float], available: Optional[Mapping[str, int]],
    ) -> CargoDecision:
        same_accepted = (
            stamp is not None and self._point_time is not None
            and stamp == self._point_time and observed == self._before
        )
        if same_accepted:
            if self._pending is None:
                _add_signed(self._known, changes)
            else:
                self._record_known(changes, stamp, defer_same=False, ship_updated=True)
            return self._decision(observed, self._snapshot(observed, stamp, available))
        self._record_known(changes, stamp, defer_same=False, ship_updated=True)
        known = dict(self._pending.known) if self._pending is not None else {}
        _add_signed(known, self._known)
        self._reconcile_ship_only_observation(observed, known, stamp)
        return self._decision(observed)

    def _reconcile_ship_only_observation(
        self, observed: dict[str, int], known: Mapping[str, int], stamp: Optional[float],
    ) -> None:
        if self._pending is None:
            if not self._movement(observed, known):
                self._accept(observed, stamp)
            else:
                self._hold(None, stamp, 'ambiguous')
            return
        if self._pending.reason != 'funds' or self._pending.cargo == observed:
            return
        ordered = self._known_time is None or (stamp is not None and stamp >= self._known_time)
        if ordered and not self._movement(observed, known):
            self._accept(observed, stamp)
        else:
            self._defer_placement()

    def _trade(
        self, entry: Mapping[str, Any], state: Mapping[str, Any], observed: Optional[dict[str, int]],
        stamp: Optional[float], explicit: dict[str, int], available: Optional[Mapping[str, int]],
    ) -> CargoDecision:
        if self._pending is not None and (observed is None or self._pending.reason in {'origin', 'manual_order'}):
            return self._trade_in_window(entry, observed, stamp, explicit)
        if observed is not None:
            if self._matches_explicit_snapshot(observed, stamp, explicit):
                self._accept(observed, stamp)
                return self._decision(observed, explicit)
            return self._decision(observed, self._snapshot(observed, stamp, available))
        if stamp is not None and self._point_time is not None and stamp <= self._point_time:
            return self._trade_at_or_before_point(entry, stamp, explicit)
        return self._partial_trade(entry, state, stamp, explicit)

    def _trade_at_or_before_point(
        self, entry: Mapping[str, Any], stamp: float, explicit: dict[str, int],
    ) -> CargoDecision:
        if stamp == self._point_time:
            if self._after_reported_partial(stamp):
                self._record_known(self._ship_changes(entry), stamp)
                self._hold(None, stamp, 'ambiguous')
                return self._decision(None, explicit)
            self._hold(None, stamp, 'ambiguous')
        return self._decision()

    def _partial_trade(
        self, entry: Mapping[str, Any], state: Mapping[str, Any], stamp: Optional[float], explicit: dict[str, int],
    ) -> CargoDecision:
        changes = self._ship_changes(entry)
        observed = self._partial_ship(entry, state, stamp)
        if observed is not None and self._movement(observed, self._known) == explicit:
            self._accept(observed, stamp, complete=False)
            self._ship_observation(observed, stamp, complete=False)
            return self._decision(observed, explicit)
        ship_observed = (self._ship_observation(observed, stamp, complete=False)
                         if observed is not None and self._matches_ship(observed, changes) else None)
        self._record_known(changes, stamp, ship_updated=ship_observed is not None)
        self._hold(None, stamp, 'ambiguous')
        return self._decision(ship_observed, explicit)

    def _matches_explicit_snapshot(
        self, observed: Mapping[str, int], stamp: Optional[float], explicit: Mapping[str, int],
    ) -> bool:
        if self._pending is not None:
            return False
        if self._known_time is not None and (stamp is None or stamp < self._known_time):
            return False
        if stamp is not None and self._point_time is not None and stamp < self._point_time:
            return False
        return self._movement(observed, self._known) == explicit

    def _trade_in_window(
        self, entry: Mapping[str, Any], observed: Optional[dict[str, int]], stamp: Optional[float],
        explicit: dict[str, int],
    ) -> CargoDecision:
        pending = self._pending
        if (pending.reason == 'funds' and stamp is not None
                and self._point_time is not None and stamp <= self._point_time
                and not self._after_reported_partial(stamp)):
            if stamp == self._point_time:
                self._defer_placement()
            return self._decision(observed)
        if pending.reason == 'funds' or self._after_reported_partial(stamp) or (
                stamp is not None and pending.time is not None and stamp > pending.time):
            self._record_known(self._ship_changes(entry), stamp, ship_updated=observed is not None)
            return self._decision(observed, explicit)
        self._defer_placement()
        return self._decision(observed)

    def _after_reported_partial(self, stamp: Optional[float]) -> bool:
        return stamp is not None and stamp == self._point_time and not self._point_complete

    def _defer_placement(self) -> None:
        """Require fresh inventory without weakening a barrier that needs authoritative resync."""
        if self._pending is not None and self._pending.reason == 'funds':
            self._pending.reason = 'ambiguous'

    def _ship_observation(
        self, cargo: Mapping[str, int], stamp: Optional[float], *, complete: bool = True,
    ) -> Optional[dict[str, int]]:
        if stamp is not None and self._ship_time is not None and stamp < self._ship_time:
            return None
        self._ship = cargo_counts(cargo)
        self._ship_time = stamp
        self._ship_complete = complete
        self._ship_trusted = True
        self._ship_known.clear()
        self._ship_ambiguous = False
        return dict(self._ship)

    def _record_ship_known(self, changes: Mapping[str, int], stamp: Optional[float]) -> None:
        if not changes or self._ship is None:
            return
        if stamp is not None and (self._ship_time is None or stamp > self._ship_time):
            _add_signed(self._ship_known, changes)
        elif stamp is None or stamp == self._ship_time:
            self._ship_ambiguous = True

    def _matches_ship(self, observed: Mapping[str, int], changes: Mapping[str, int]) -> bool:
        if self._ship is None or self._ship_ambiguous:
            return False
        expected = dict(self._ship)
        _add_signed(expected, self._ship_known)
        _add_signed(expected, changes)
        return all(value >= 0 for value in expected.values()) and observed == cargo_counts(expected)

    def _partial_ship(
        self, entry: Mapping[str, Any], state: Mapping[str, Any], stamp: Optional[float],
        *, allow_same_second: bool = False,
    ) -> Optional[dict[str, int]]:
        if self._ship is None or self._pending is not None:
            return None
        if not self._partial_stamp_allowed(stamp, allow_same_second=allow_same_second):
            return None
        raw = state.get('Cargo')
        if isinstance(raw, Mapping):
            return cargo_counts(raw)
        return self._project_ship_from_known(self._ship_changes(entry))

    def _partial_stamp_allowed(self, stamp: Optional[float], *, allow_same_second: bool) -> bool:
        if stamp is None or self._ship_time is None:
            return True
        if stamp < self._ship_time:
            return False
        return stamp > self._ship_time or allow_same_second

    def _project_ship_from_known(
        self, changes: Mapping[str, int], *, clamp_zero: bool = False,
    ) -> Optional[dict[str, int]]:
        if self._ship is None or not self._ship_trusted or self._ship_ambiguous:
            return None
        observed = dict(self._ship)
        _add_signed(observed, self._ship_known)
        _add_signed(observed, changes)
        if not clamp_zero and any(value < 0 for value in observed.values()):
            return None
        return cargo_counts(observed)

    def _record_known(
        self, changes: Mapping[str, int], stamp: Optional[float],
        *, defer_same: bool = True, ship_updated: bool = False,
    ) -> None:
        if not ship_updated:
            self._record_ship_known(changes, stamp)
        if self._pending is not None and (stamp is None or self._pending.time is None or stamp <= self._pending.time):
            _add_signed(self._pending.known, changes)
            if defer_same and stamp == self._pending.time:
                self._defer_placement()
        else:
            _add_signed(self._known, changes)
            self._known_time = max((time for time in (self._known_time, stamp) if time is not None), default=None)
            if (self._pending is None and stamp is not None
                    and self._point_time is not None and stamp <= self._point_time):
                self._hold(None, self._point_time, 'ambiguous')

    def _snapshot(
        self, cargo: Mapping[str, int], stamp: Optional[float], available: Optional[Mapping[str, int]],
    ) -> dict[str, int]:
        if self._known_time is not None and (stamp is None or stamp < self._known_time):
            return {}
        pending = self._pending
        if pending is not None:
            if pending.reason in {'journal_order', 'manual_order', 'origin'}:
                return {}
            if pending.reason == 'ambiguous' and not (
                    stamp is not None and (pending.time is None or stamp > pending.time)):
                return {}
        known = dict(pending.known) if pending is not None else {}
        _add_signed(known, self._known)
        if self._before is None:
            self._seed_baseline(cargo, stamp)
            return {}
        delta = self._movement(cargo, known)
        if not self._funded(delta, available):
            self._hold(cargo_counts(cargo), stamp, 'funds', known=known)
            return {}
        self._accept(cargo, stamp)
        return delta

    def _movement(self, cargo: Mapping[str, int], known: Mapping[str, int]) -> dict[str, int]:
        before = self._before or {}
        return {key: value for key in before.keys() | cargo.keys() | known.keys()
                if (value := before.get(key, 0) - cargo.get(key, 0) + known.get(key, 0))}

    @staticmethod
    def _funded(delta: Mapping[str, int], available: Optional[Mapping[str, int]]) -> bool:
        return all(value >= 0 or available is not None and available.get(key, 0) >= -value
                   for key, value in delta.items())

    def _seed_baseline(self, cargo: Mapping[str, int], stamp: Optional[float]) -> None:
        self._origin_time = stamp
        self._origin_inventory = cargo_counts(cargo)
        self._accept(cargo, stamp, accounted=False)

    def _accept(
        self, cargo: Mapping[str, int], stamp: Optional[float],
        *, complete: bool = True, bank_trusted: bool = True, accounted: bool = True,
    ) -> None:
        if complete and bank_trusted and accounted and stamp is not None:
            start = None if self._origin_known else self._origin_time
            if self._origin_known or start is not None:
                self._record_covered_interval(start, stamp)
        self._before = cargo_counts(cargo)
        self._point_time = stamp
        self._point_complete = complete
        self._bank_baseline_trusted = bank_trusted
        self._known.clear()
        self._known_time = None
        self._pending = None

    def _hold(
        self, cargo: Optional[dict[str, int]], stamp: Optional[float], reason: str,
        *, known: Optional[dict[str, int]] = None,
    ) -> None:
        if self._pending is None:
            self._pending = InventoryWindow(dict(self._before or {}), cargo, stamp,
                                            dict(self._known if known is None else known), reason)
        else:
            self._pending.cargo = cargo
            self._pending.time = stamp
            self._pending.reason = reason
            if known is not None:
                self._pending.known = dict(known)
        self._known.clear()
        self._known_time = None

    def retry_pending_inventory(self, available: Mapping[str, int]) -> Optional[CargoDecision]:
        """Release only an unambiguous complete observation after its stock becomes available."""
        pending = self._pending
        if pending is None or pending.reason != 'funds' or pending.cargo is None:
            return None
        delta = self._movement(pending.cargo, pending.known)
        if not self._funded(delta, available):
            return None
        later, later_time = dict(self._known), self._known_time
        self._accept(pending.cargo, pending.time)
        if self._ship_time == pending.time and not later:
            self._ship_ambiguous = False
        self._known, self._known_time = later, later_time
        return self._decision(None, delta)

    def _decision(
        self, ship: Optional[dict[str, int]] = None, delta: Optional[dict[str, int]] = None,
    ) -> CargoDecision:
        evidence = None
        if self._pending is not None:
            window = self._pending
            evidence = {'before': dict(window.before), 'cargo': window.cargo, 'inventory_time': window.time,
                        'accounted': dict(window.known), 'later_known': dict(self._known),
                        'known_through': self._known_time, 'reason': window.reason}
        return CargoDecision(ship, delta or {}, evidence, self._generation)
