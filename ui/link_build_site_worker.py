"""Worker + finish helpers for Link Build Site (plan row → active project)."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Dict, Optional

from tkinter import messagebox

from ..api.client import (
    active_project_from_system_location_json,
    completed_project_hint_from_system_location_json,
    plan_site_put_body_fields,
    prepare_put_project_body,
    resolve_build_id,
)
from ..exc_utils import HTTP_CLIENT_ERRORS
from ..i18n import tr, trf
from ..plugin_config import PluginConfig
from ..http_session import new_http_session
from ..station_names import normalize_dock_station_name
from .plan_site_combo import plan_site_cache_matches_system

if TYPE_CHECKING:
    from .plugin_protocol import PluginProtocol

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class LinkBuildSiteContext:
    """Collect the data needed to link a build site."""

    site_id: Any
    site_obj: Dict[str, Any]
    build_name: str
    build_type: str
    arch_name: str
    market_id: int
    system_address: int
    depot_fields: Dict[str, Any]
    system_bodies: Any


def validate_link_build_site_inputs(
    p: "PluginProtocol",
    *,
    site_obj: Optional[Dict[str, Any]],
    mid: Optional[int],
    sa_cache: Optional[int],
    sa_cur: Optional[int],
) -> Optional[str]:
    """Return a user-facing error string, or None when inputs are valid."""
    if not site_obj or mid is None:
        return tr("Missing site selection or dock MarketID.")
    if sa_cache is None or sa_cur is None or int(sa_cache) != int(sa_cur):
        return tr("Plan sites cache does not match current system — refresh.")
    site_id = site_obj.get("id")
    build_type = str(site_obj.get("buildType") or "").strip()
    if not site_id or not build_type:
        return tr("Selected site is missing id or buildType.")
    plan_name = str(site_obj.get("name") or "").strip()
    dock_name = normalize_dock_station_name(getattr(p, "current_station", None))
    build_name = dock_name or plan_name
    if not build_name:
        return tr("Could not determine a build name from the dock station or selected plan site.")
    arch_name = (p.cmdr_name or "").strip()
    if not arch_name:
        return tr("No commander name — wait for LoadGame or restart EDMC with a journal.")
    return None


def prepare_link_build_site_context(
    p: "PluginProtocol",
    *,
    site_obj: Dict[str, Any],
    sa_cache: int,
    depot_fields: Dict[str, Any],
) -> LinkBuildSiteContext:
    """Prepare link build site context."""
    system_bodies = p.get_system_bodies(int(sa_cache))
    return build_link_build_site_context(
        p,
        site_obj=site_obj,
        mid=int(p.current_market_id),
        sa_cache=int(sa_cache),
        depot_fields=depot_fields,
        system_bodies=system_bodies,
    )


def build_link_build_site_context(
    p: "PluginProtocol",
    *,
    site_obj: Dict[str, Any],
    mid: int,
    sa_cache: int,
    depot_fields: Dict[str, Any],
    system_bodies: Any,
) -> LinkBuildSiteContext:
    """Build link build site context."""
    plan_name = str(site_obj.get("name") or "").strip()
    dock_name = normalize_dock_station_name(getattr(p, "current_station", None))
    build_name = dock_name or plan_name
    if dock_name:
        logger.debug(
            "Link Build Site buildName from dock station %r -> %r (plan row was %r)",
            p.current_station,
            build_name,
            plan_name or None,
        )
    else:
        logger.debug(
            "Link Build Site buildName from plan row %r (no dock station name)",
            build_name,
        )
    return LinkBuildSiteContext(
        site_id=site_obj.get("id"),
        site_obj=dict(site_obj),
        build_name=build_name,
        build_type=str(site_obj.get("buildType") or "").strip(),
        arch_name=(p.cmdr_name or "").strip(),
        market_id=int(mid),
        system_address=int(sa_cache),
        depot_fields=depot_fields,
        system_bodies=system_bodies,
    )


def _project_sites(session, url, headers):
    response = session.get(url, headers=headers, timeout=15)
    if not response.ok:
        raise ValueError(trf("Could not verify system sites (HTTP {code}).", code=response.status_code))
    rows = response.json()
    if isinstance(rows, dict):
        rows = rows.get("sites", rows.get("items"))
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError(tr("Could not verify system sites."))
    ids = [row["id"].strip() if isinstance(row.get("id"), str) else "" for row in rows]
    if "" in ids or len(set(ids)) != len(ids):
        raise ValueError(tr("Raven returned missing or duplicate site IDs."))
    return rows, ids


def _primary_port_warning(session, url, headers, api_key, primary, build_id, site_id, market_id):
    if not primary:
        return None
    try:
        for attempt in range(3):
            rows, ids = _project_sites(session, url, headers)
            if primary not in ids or not any(
                resolve_build_id(row) == build_id or row.get("id") == site_id or
                str(row.get("marketId")) == str(market_id) for row in rows
            ):
                break
            if ids[0] == primary:
                return None
            promoted = resolve_build_id(rows[0]) == build_id
            if attempt == 2 or not promoted or ids[1] != primary:
                break
            ids.remove(primary)
            response = session.put(
                url, headers={**headers, "rcc-key": api_key},
                json={"update": [], "delete": [], "orderIDs": [primary, *ids]}, timeout=15,
            )
            if not response.ok:
                break
    except HTTP_CLIENT_ERRORS as e:
        logger.warning("Primary port verification failed for %s: %s", build_id, e)
    return trf("Project {bid} was created. Check the primary port order on Raven before continuing.", bid=build_id)


def _project_preflight(session, base, headers, api_key, address, market_id, selected):
    sites_url = f"{base}/api/v2/system/{address}/sites"
    rows, ids = _project_sites(session, sites_url, headers)
    if selected is not None:
        site_id = str(selected.get("id") or "").strip()
        if site_id not in ids:
            raise ValueError(tr("Selected site is missing. Refresh plan sites and select it again."))
        live = rows[ids.index(site_id)]
        if str(live.get("status") or "").strip().lower() != "plan" or resolve_build_id(live):
            raise ValueError(tr("Selected site is no longer available for linking. Refresh plan sites."))
        if (any(live.get(k) != selected.get(k) for k in ("buildType", "name")) or
                plan_site_put_body_fields(live) != plan_site_put_body_fields(selected)):
            raise ValueError(tr("Selected site changed. Refresh plan sites and review it before linking."))
    if ids and not (api_key or "").strip():
        raise ValueError(tr("Save a Raven API key in settings to protect the existing primary port."))
    primary = ids[0] if ids else None
    url = f"{base}/api/system/{address}/{market_id}"
    response = session.get(url, headers=headers, timeout=15)
    blocked = _location_probe_result(response, q_url=url, status_code=response.status_code)
    return sites_url, primary, blocked


def _location_probe_result(
    response: Any,
    *,
    q_url: str,
    status_code: int,
) -> Optional[Dict[str, Any]]:
    if not response.ok and status_code != 404:
        return {
            "phase": "http_error",
            "detail": f"GET {q_url}: HTTP {status_code} {(getattr(response, 'text', None) or '')[:400]}",
        }
    try:
        data = response.json()
    except ValueError:
        data = (response.text or "").strip() or None
    if active_project_from_system_location_json(data) is not None:
        return {"phase": "exists"}
    if completed_project_hint_from_system_location_json(data) is not None:
        return {"phase": "exists_complete"}
    if status_code != 404 and "no active project" not in str(data).lower():
        return {"phase": "error", "detail": tr("Could not verify that this dock is free. Refresh and try again.")}
    return None


def _put_link_project(
    session: Any,
    *,
    base: str,
    ctx: LinkBuildSiteContext,
    body_fields: Optional[Dict[str, Any]],
    headers: Dict[str, str],
) -> Dict[str, Any]:
    put_base: Dict[str, Any] = {
        "marketId": ctx.market_id,
        "systemAddress": ctx.system_address,
        "buildName": ctx.build_name,
        "buildType": ctx.build_type,
        "systemSiteId": ctx.site_id,
        "architectName": ctx.arch_name,
    }
    if body_fields:
        put_base.update(body_fields)
    payload = prepare_put_project_body(put_base, ctx.depot_fields)
    pu = f"{base}/api/project"
    rp = session.put(pu, headers=headers, json=payload, timeout=15)
    if not rp.ok:
        return {"phase": "put_failed", "detail": (rp.text or "")[:500]}
    try:
        body = rp.json()
    except ValueError:
        body = {}
    build_id = resolve_build_id(body)
    if not build_id:
        return {"phase": "error", "detail": tr("Raven returned no build ID. Check the dock before retrying.")}
    return {
        "phase": "ok",
        "site_id": ctx.site_id,
        "build_id": build_id,
        "project": body,
    }


def run_link_build_site_worker(ctx: LinkBuildSiteContext, api_key) -> Dict[str, Any]:
    """HTTP PUT link payload (runs off the main thread)."""
    out: Dict[str, Any] = {"phase": "error", "detail": ""}
    base = PluginConfig.get_api_base().rstrip("/")
    ua = PluginConfig.get_user_agent()
    headers = {"User-Agent": ua, "Accept": "application/json", "Content-Type": "application/json"}
    session = new_http_session(timeout=15)
    try:
        sites_url, primary, blocked = _project_preflight(
            session, base, headers, api_key, ctx.system_address, ctx.market_id, ctx.site_obj,
        )
        if blocked is not None:
            return blocked
        result = _put_link_project(
            session,
            base=base,
            ctx=ctx,
            body_fields=plan_site_put_body_fields(ctx.site_obj, ctx.system_bodies),
            headers=headers,
        )
        if result["phase"] == "ok":
            result["warning"] = _primary_port_warning(
                session, sites_url, headers, api_key, primary, result["build_id"], ctx.site_id, ctx.market_id,
            )
        return result
    except HTTP_CLIENT_ERRORS as e:
        out["phase"] = "error"
        out["detail"] = str(e)
        return out


def depot_fields_error_message(p: "PluginProtocol") -> Optional[str]:
    """Return user-facing error when depot fields are missing, else None."""
    if p.construction_depot_data and p.construction_depot_data.get("ConstructionComplete"):
        return tr("This construction project is already complete.")
    if p.construction_depot_data and p.construction_depot_data.get("ConstructionFailed"):
        return tr("This construction project has failed.")
    if not p.construction_depot_data:
        return tr(
            "No ColonisationConstructionDepot data yet. Wait a few seconds after docking, then try again; "
            "if this persists, undock and dock again at the construction site so the journal can update."
        )
    return tr(
        "Could not read any required commodities from the depot snapshot. "
        "Wait for the next depot update, or undock and dock again at the construction site, then retry."
    )


def show_link_build_site_phase_dialog(res: Dict[str, Any]) -> bool:
    """Show modal for terminal failure phases. Returns True if the flow should stop."""
    phase = res.get("phase")
    if phase == "exists":
        messagebox.showinfo(
            tr("Link Build Site"),
            tr("A project already exists at this station — link cancelled."),
        )
        return True
    if phase == "exists_complete":
        messagebox.showinfo(
            tr("Link Build Site"),
            tr("A completed project record already exists at this station — link cancelled."),
        )
        return True
    if phase == "put_failed":
        detail = (res.get("detail") or "").strip()
        msg = tr("Server rejected create — see EDMC log.")
        if detail:
            msg = f"{msg}\n{detail[:400]}"
        messagebox.showerror(tr("Link Build Site"), msg)
        return True
    if phase != "ok" or not res.get("build_id"):
        messagebox.showerror(tr("Link Build Site"), res.get("detail") or tr("Unknown error"))
        return True
    return False


def apply_link_build_site_success(
    p: "PluginProtocol",
    res: Dict[str, Any],
    dock,
) -> None:
    """Apply link build site success."""
    bid = res["build_id"]
    p.maybe_clear_phantom_commodities(bid, res.get("project"))
    if dock[0] == p.cmdr_name and plan_site_cache_matches_system(p.plan_sites_system_key, dock[1]):
        p.plan_sites_rows = [
            r for r in p.plan_sites_rows
            if not (isinstance(r, dict) and str(r.get("id")) == str(res["site_id"]))
        ]
        if str(p.selected_plan_site_id) == str(res["site_id"]):
            p.selected_plan_site_id = None
            p.selected_plan_site_obj = None
    if dock == (p.cmdr_name, p.current_system_address, p.current_market_id):
        p.current_build_id = bid
        p.invalidate_project_location_cache()
    if res.get("warning"):
        messagebox.showwarning(tr("Link Build Site"), res["warning"])
    else:
        messagebox.showinfo(tr("Link Build Site"), trf("Linked plan site. buildId={bid}", bid=bid))
