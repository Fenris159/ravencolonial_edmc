"""
Dialog for creating new Ravencolonial colonization projects.

This module handles the UI and logic for creating new colonization tracking projects
when docked at a construction ship.
"""

import tkinter as tk
from tkinter import ttk, messagebox
import logging
import time
from threading import Thread
import webbrowser
from typing import Any, Dict, Optional, Tuple, TYPE_CHECKING

if TYPE_CHECKING:
    from .load import RavencolonialPlugin

from .api.client import prepare_put_project_body, resolve_build_id
from .exc_utils import HTTP_CLIENT_ERRORS
from .i18n import tr, trf
from .orbital_allowlist import normalize_build_type
from .plugin_config.settings import edmc_log_path_hint
from .ui.edmc_theme import apply_theme_to_widget_subtree
from .ui.link_build_site_worker import (
    _primary_port_warning, _project_preflight, depot_fields_error_message, show_link_build_site_phase_dialog,
)

# Get logger
logger = logging.getLogger(__name__)

# Hierarchical construction types: Tier/Category -> Model -> Ravencolonial API buildType.
# Kept aligned with RavenColonialWeb src/site-data.ts and SrvSurvey colonization-costs2.json.
CONSTRUCTION_TYPES: Dict[str, Dict[str, str]] = {
    # Tier 3 Starports
    "Tier 3: Ocellus Starport": {"Ocellus": "ocellus"},
    "Tier 3: Orbis Starport": {
        "Apollo": "apollo",
        "Artemis": "artemis",
    },
    "Tier 3: Dodec Starport": {
        "Dodec": "dodec",
        "Quint truss": "quint_truss",
        "Dec truss": "dec_truss",
    },
    "Tier 3: Large Planetary Port": {
        "Aphrodite": "aphrodite",
        "Hera": "hera",
        "Poseidon": "poseidon",
        "Zeus": "zeus",
    },
    # Tier 2 Starports
    "Tier 2: Coriolis Starport": {
        "No truss": "no_truss",
        "Dual truss": "dual_truss",
        "Quad truss": "quad_truss",
    },
    "Tier 2: Asteroid Starport": {"Asteroid": "asteroid"},
    # Tier 1 Outposts
    "Tier 1: Civilian Outpost": {"Vesta": "vesta"},
    "Tier 1: Commercial Outpost": {"Plutus": "plutus"},
    "Tier 1: Industrial Outpost": {"Vulcan": "vulcan"},
    "Tier 1: Military Outpost": {"Nemesis": "nemesis"},
    "Tier 1: Scientific Outpost": {"Prometheus": "prometheus"},
    "Tier 1: Pirate Outpost": {"Dysnomia": "dysnomia"},
    # Tier 1 Small Installations
    "Tier 1: Satellite Installation": {
        "Angelia": "angelia",
        "Eirene": "eirene",
        "Hermes": "hermes",
    },
    "Tier 1: Communication Installation": {
        "Aletheia": "aletheia",
        "Pistis": "pistis",
        "Soter": "soter",
    },
    "Tier 1: Space Farm": {"Demeter": "demeter"},
    "Tier 1: Pirate Base Installation": {
        "Apate": "apate",
        "Laverna": "laverna",
    },
    "Tier 1: Mining/Industrial Installation": {
        "Euthenia": "euthenia",
        "Phorcys": "phorcys",
    },
    "Tier 1: Relay Installation": {
        "Enodia": "enodia",
        "Ichnaea": "ichnaea",
    },
    # Tier 1 Surface Outposts
    "Tier 1: Civilian Surface Outpost": {
        "Atropos": "atropos",
        "Clotho": "clotho",
        "Decima": "decima",
        "Hestia": "hestia",
        "Lachesis": "lachesis",
        "Nona": "nona",
    },
    "Tier 1: Industrial Surface Outpost": {
        "Bia": "bia",
        "Hephaestus": "hephaestus",
        "Mefitis": "mefitis",
        "Opis": "opis",
        "Ponos": "ponos",
        "Tethys": "tethys",
    },
    "Tier 1: Scientific Surface Outpost": {
        "Ananke": "ananke",
        "Antevorta": "antevorta",
        "Fauna": "fauna",
        "Necessitas": "necessitas",
        "Porrima": "porrima",
        "Providentia": "providentia",
    },
    # Tier 1 Settlements
    "Tier 1: Agriculture Settlement: Small": {"Consus": "consus"},
    "Tier 1: Agriculture Settlement: Medium": {
        "Annona": "annona",
        "Picumnus": "picumnus",
    },
    "Tier 1: Mining Settlement: Small": {"Ourea": "ourea"},
    "Tier 1: Mining Settlement: Medium": {
        "Mantus": "mantus",
        "Orcus": "orcus",
    },
    "Tier 1: Industrial Settlement: Small": {"Fontus": "fontus"},
    "Tier 1: Industrial Settlement: Medium": {
        "Meteope": "meteope",
        "Minthe": "minthe",
        "Palici": "palici",
    },
    "Tier 1: Military Settlement: Small": {"Ioke": "ioke"},
    "Tier 1: Military Settlement: Medium": {
        "Bellona": "bellona",
        "Enyo": "enyo",
        "Polemos": "polemos",
    },
    # Tier 2 Installations
    "Tier 2: Military Installation": {
        "Alastor": "alastor",
        "Vacuna": "vacuna",
    },
    "Tier 2: Security Installation": {
        "Dicaeosyne": "dicaeosyne",
        "Eunomia": "eunomia",
        "Nomos": "nomos",
        "Poena": "poena",
    },
    "Tier 2: Government Installation": {"Harmonia": "harmonia"},
    "Tier 2: Medical Installation": {
        "Asclepius": "asclepius",
        "Eupraxia": "eupraxia",
    },
    "Tier 2: Research Installation": {
        "Astraeus": "astraeus",
        "Coeus": "coeus",
        "Dione": "dione",
        "Dodona": "dodona",
    },
    "Tier 2: Tourist Installation": {
        "Hedone": "hedone",
        "Opora": "opora",
        "Pasithea": "pasithea",
    },
    "Tier 2: Space Bar Installation": {
        "Bacchus": "bacchus",
        "Dionysus": "dionysus",
    },
    # Tier 2 Settlements
    "Tier 2: Agriculture Settlement: Large": {
        "Ceres": "ceres",
        "Fornax": "fornax",
    },
    "Tier 2: Mining Settlement: Large": {
        "Aerecura": "aerecura",
        "Erebus": "erebus",
    },
    "Tier 2: Industrial Settlement: Large": {"Gaea": "gaea"},
    "Tier 2: Military Settlement: Large": {"Minerva": "minerva"},
    "Tier 2: Bio Settlement: Small": {"Pheobe": "pheobe"},
    "Tier 2: Bio Settlement: Medium": {
        "Asteria": "asteria",
        "Caerus": "caerus",
    },
    "Tier 2: Bio Settlement: Large": {"Chronos": "chronos"},
    "Tier 2: Tourist Settlement: Small": {"Aergia": "aergia"},
    "Tier 2: Tourist Settlement: Medium": {
        "Comus": "comus",
        "Gelos": "gelos",
    },
    "Tier 2: Tourist Settlement: Large": {"Fufluns": "fufluns"},
    # Tier 2 Hubs
    "Tier 2: Extraction Hub": {"Tartarus": "tartarus"},
    "Tier 2: Civilian Hub": {"Aegle": "aegle"},
    "Tier 2: Exploration Hub": {"Tellus": "tellus_e"},
    "Tier 2: Outpost Hub": {"Io": "io"},
    "Tier 2: Scientific Hub": {
        "Athena": "athena",
        "Caelus": "caelus",
    },
    "Tier 2: Military Hub": {
        "Alala": "alala",
        "Ares": "ares",
    },
    "Tier 2: Refinery Hub": {"Silenus": "silenus"},
    "Tier 2: High Tech Hub": {"Janus": "janus"},
    "Tier 2: Industrial Hub": {
        "Eunostus": "eunostus",
        "Molae": "molae",
        "Tellus": "tellus_i",
    },
}

# Unambiguous 1-to-1 legacy/typo aliases that identify a single canonical model.
BUILD_TYPE_ALIASES: Dict[str, str] = {
    "no truss": "no_truss",
    "comos": "comus",
    "phoebe": "pheobe",
}

# Family-only aliases where the category is known but the model variant must be chosen explicitly.
FAMILY_ONLY_BUILD_TYPES: Dict[str, str] = {
    "coriolis": "Tier 2: Coriolis Starport",
    "orbis": "Tier 3: Orbis Starport",
}


def _find_canonical_construction_type(
    canonical: str,
    catalog: Dict[str, Dict[str, str]],
) -> Optional[Tuple[str, str]]:
    """Return ``(category, model_name)`` matching ``canonical`` in ``catalog``."""
    for category, models in catalog.items():
        for model_name, model_value in models.items():
            if model_value.lower() == canonical:
                return category, model_name
    return None


def resolve_construction_type(
    build_type: Optional[str],
    construction_types: Optional[Dict[str, Dict[str, str]]] = None,
) -> Optional[Tuple[str, Optional[str]]]:
    """Resolve a Ravencolonial ``buildType`` to ``(category, model_name)``.

    Returns ``(category, None)`` when only the construction family is known (for
    example ``coriolis``, ``orbis``, or any uncertain ``?``-suffixed guess) so the
    caller can pre-select the category while requiring the user to choose a
    confirmed model. Returns ``None`` for ambiguous or unknown types such as
    legacy ``tellus``, ``outpost?``, or ``installation?``.
    """
    normalized = normalize_build_type(build_type)
    if not normalized:
        return None
    uncertain = normalized.endswith("?")
    key = normalized.rstrip("?").strip() if uncertain else normalized
    if not key:
        return None
    catalog = CONSTRUCTION_TYPES if construction_types is None else construction_types
    family_category = FAMILY_ONLY_BUILD_TYPES.get(key)
    if family_category is not None:
        return (family_category, None) if family_category in catalog else None
    match = _find_canonical_construction_type(BUILD_TYPE_ALIASES.get(key, key), catalog)
    if match is None:
        return None
    return match[0], (None if uncertain else match[1])


def _themed_tk_text_colors() -> Dict[str, str]:
    """
    Map the active ttk palette (TEntry / TLabel) onto tk.Text options so multiline.

    Notes match single-line ttk.Entry fields in light and dark EDMC themes.
    """
    st = ttk.Style()
    out: Dict[str, str] = {}

    bg = st.lookup("TEntry", "fieldbackground") or st.lookup("TFrame", "background")
    if bg:
        out["bg"] = bg
        out["highlightbackground"] = bg

    fg = st.lookup("TEntry", "foreground") or st.lookup("TLabel", "foreground")
    if fg:
        out["fg"] = fg
        out["insertbackground"] = fg

    sel_bg = st.lookup("TEntry", "selectbackground")
    if sel_bg:
        out["selectbackground"] = sel_bg
    sel_fg = st.lookup("TEntry", "selectforeground")
    if sel_fg:
        out["selectforeground"] = sel_fg

    hi = st.lookup("TEntry", "lightcolor") or st.lookup("TEntry", "bordercolor") or fg
    if hi:
        out["highlightcolor"] = hi

    return out


def open_url(url: str) -> None:
    """Open URL in browser."""
    webbrowser.open(url)


class BodySiteMapper:
    """Map body dropdown values and pre-planned site IDs into project payloads."""

    @staticmethod
    def apply_body_fields(
        project_data: Dict[str, Any],
        selected_body_display: str,
        plugin: 'RavencolonialPlugin',
    ) -> None:
        """Apply body fields."""
        logger.debug("Selected body from dropdown: '%s'", selected_body_display)
        if selected_body_display:
            if ' [ID: ' in selected_body_display:
                body_part = selected_body_display.split(' [ID:')[0]
                body_num_str = selected_body_display.split(' [ID:')[1].rstrip(']')
                if ' (' in body_part and ')' in body_part:
                    selected_body_name = body_part.split(' (')[0]
                else:
                    selected_body_name = body_part
                try:
                    body_num = int(body_num_str)
                    project_data["bodyNum"] = body_num
                    project_data["bodyName"] = selected_body_name
                    logger.debug(
                        "Set bodyNum to: %s, bodyName to: '%s'",
                        body_num,
                        selected_body_name,
                    )
                except ValueError:
                    logger.warning("Could not parse bodyNum from: '%s'", body_num_str)
                    project_data["bodyName"] = selected_body_name
            else:
                logger.warning("Unexpected body format: '%s'", selected_body_display)
                project_data["bodyName"] = selected_body_display
        elif plugin.body_num:
            project_data["bodyNum"] = int(plugin.body_num)
            if plugin.body_name:
                project_data["bodyName"] = plugin.body_name
        elif plugin.body_name:
            project_data["bodyName"] = plugin.body_name

    @staticmethod
    def apply_site_id(
        project_data: Dict[str, Any],
        system_sites: Any,
        site_var: tk.StringVar,
        site_id_map: Dict[str, Any],
    ) -> None:
        """Apply site id."""
        if not system_sites:
            return
        selected_site = site_var.get()
        site_id = site_id_map.get(selected_site)
        if site_id:
            project_data["systemSiteId"] = site_id


class CreateProjectDialog:
    """Dialog for creating a new colonization project."""

    @staticmethod
    def _first_body_number(record: Dict[str, Any], keys: tuple[str, ...]) -> Any:
        for key in keys:
            value = record.get(key)
            if value is not None:
                return value
        return None

    def _apply_dialog_background(self) -> None:
        try:
            from theme import theme  # type: ignore[import-untyped]

            if getattr(theme, "current", None):
                self.dialog.configure(bg=theme.current["background"])
            else:
                shell = ttk.Style().lookup("TFrame", "background")
                if shell:
                    self.dialog.configure(bg=shell)
        except (ImportError, tk.TclError, KeyError):
            pass

    def __init__(self, parent: tk.Widget, plugin: 'RavencolonialPlugin') -> None:
        self.plugin = plugin
        self.result = None

        # Create top-level window
        self.dialog = tk.Toplevel(parent)
        self.dialog.title(tr("Create Colonization Project"))
        self.dialog.geometry("550x650")
        self.dialog.transient(parent)
        self.dialog.grab_set()
        self._apply_dialog_background()

        # Fetch available system sites and bodies
        self.system_sites = []
        self.system_bodies = []
        logger.debug(f"Dialog initialization - current_system: {plugin.current_system}")
        if plugin.current_system:
            logger.debug(f"Fetching system sites for: {plugin.current_system}")
            self.system_sites = plugin.get_system_sites(plugin.current_system)

            # Filter out completed and build sites
            original_count = len(self.system_sites)
            self.system_sites = [
                site for site in self.system_sites if str(site.get('status')).strip().lower() == 'plan'
            ]
            filtered_count = original_count - len(self.system_sites)
            if filtered_count > 0:
                logger.debug(f"Filtered out {filtered_count} completed/build sites")

            logger.debug(f"Fetched {len(self.system_sites)} system sites")
            if self.system_sites:
                logger.debug(f"Sample site data: {self.system_sites[0]}")
            else:
                logger.debug("No system sites returned - API may be empty or failed")
        else:
            logger.debug("No current_system available - cannot fetch system sites")

        # Get system address - try from plugin state first, then from journal
        system_address = plugin.current_system_address
        if not system_address:
            logger.debug("No system_address in plugin state, checking journal")
            system_address = plugin.get_system_address_from_journal()
            if system_address:
                logger.debug(f"Got system_address from journal: {system_address}")
                # Store it for future use
                plugin.current_system_address = system_address

        # Fetch bodies from Ravencolonial using system address
        if system_address:
            logger.debug(f"Fetching bodies from Ravencolonial for system address: {system_address}")
            self.system_bodies = plugin.get_system_bodies(system_address)
            logger.debug(f"Received {len(self.system_bodies)} bodies from Ravencolonial")
        else:
            logger.debug("No system address available, cannot fetch bodies")

        # Combine data from both APIs
        self.available_bodies = {}  # Map of bodyNum to body info
        self._combine_body_data()

        self._create_widgets()
        self._populate_fields()

        self.dialog.columnconfigure(0, weight=1)
        self.dialog.rowconfigure(0, weight=1)

    def _combine_body_data(self) -> None:
        """Combine body data from both /bodies and /sites APIs."""
        logger.debug("Combining body data from bodies and sites APIs")

        # First, get all bodies from the /bodies API with their names
        bodies_by_num = {}
        for body in self.system_bodies:
            # Note: Must check explicitly for None, not use 'or' chain, because 0 is falsy
            body_num = self._first_body_number(body, ('id', 'num', 'bodyId'))
            body_name = body.get('name', '')
            body_type = body.get('type', '')

            if body_num is not None:
                body_num_str = str(body_num)
                bodies_by_num[body_num_str] = {
                    'name': body_name,
                    'type': body_type,
                    'num': body_num
                }
                logger.debug(f"Body from /bodies API: {body_num_str} = {body_name} ({body_type})")

        # Then, add bodies that have pre-planned sites from /sites API
        site_bodies = set()
        for site in self.system_sites:
            # Try different possible field names for bodyNum
            # Note: Must check explicitly for None, not use 'or' chain, because 0 is falsy
            body_num = self._first_body_number(site, ('bodyNum', 'body_id', 'bodyId', 'body_num'))

            if body_num is not None:
                body_num_str = str(body_num)
                site_bodies.add(body_num_str)
                logger.debug(f"Body from /sites API: {body_num_str}")

        # Combine: Always show all bodies from the bodies API
        # (Pre-planned sites are just for auto-population, not filtering)
        self.available_bodies = bodies_by_num.copy()
        logger.debug(f"Using all {len(bodies_by_num)} bodies from bodies API")

        # Also add any bodies from sites API that aren't in bodies API
        if site_bodies:
            for body_num_str in site_bodies:
                if body_num_str not in self.available_bodies:
                    # Body has site but not in bodies API, add with generic name
                    self.available_bodies[body_num_str] = {
                        'name': trf("Body {num}", num=body_num_str),
                        'type': tr("Unknown"),
                        'num': int(body_num_str)
                    }
                    logger.debug(f"Added body with site (not in bodies API): {body_num_str}")

        logger.debug(f"Combined data: {len(self.available_bodies)} unique bodies available")

    def _create_widgets(self) -> None:
        """Create dialog widgets."""
        # tk.Frame so EDMC theme.update paints the same background as the Toplevel (ttk.Frame
        # often stays light on Windows dark theme — same issue as the main plugin strip).
        main_frame = tk.Frame(self.dialog, highlightthickness=0, borderwidth=0)
        main_frame.grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N, tk.S), padx=10, pady=10)
        main_frame.columnconfigure(1, weight=1)

        row = 0

        # Title
        ttk.Label(main_frame, text=tr("New Colonization Project"),
                  font=('TkDefaultFont', 12, 'bold')).grid(row=row, column=0, columnspan=2, pady=(0, 10))
        row += 1

        # Location info (read-only)
        ttk.Label(main_frame, text=tr("System:")).grid(row=row, column=0, sticky=tk.W, pady=2)
        self.system_label = ttk.Label(main_frame, text=self.plugin.current_system or tr("Unknown"))
        self.system_label.grid(row=row, column=1, sticky=tk.W, pady=2)
        row += 1

        ttk.Label(main_frame, text=tr("Station:")).grid(row=row, column=0, sticky=tk.W, pady=2)
        self.station_label = ttk.Label(main_frame, text=self.plugin.current_station or tr("Unknown"))
        self.station_label.grid(row=row, column=1, sticky=tk.W, pady=2)
        row += 1

        ttk.Separator(main_frame, orient=tk.HORIZONTAL).grid(row=row, column=0, columnspan=2,
                                                             sticky=(tk.W, tk.E), pady=10)
        row += 1

        # Construction Type (two-dropdown system like SRVSurvey)
        # Hierarchical structure: Tier/Category -> Model -> API Code
        self.construction_types = CONSTRUCTION_TYPES

        # First dropdown: Construction Type (Tier + Category)
        ttk.Label(main_frame, text=tr("Construction Type:")).grid(row=row, column=0, sticky=tk.W, pady=2)
        self.category_var = tk.StringVar()
        self.category_combo = ttk.Combobox(main_frame, textvariable=self.category_var,
                                           state='readonly', width=40)
        self.category_combo['values'] = list(self.construction_types.keys())
        self.category_combo.bind('<<ComboboxSelected>>', self._on_category_selected)
        self.category_combo.grid(row=row, column=1, sticky=(tk.W, tk.E), pady=2)
        row += 1

        # Second dropdown: Model/Variant
        ttk.Label(main_frame, text=tr("Model:")).grid(row=row, column=0, sticky=tk.W, pady=2)
        self.model_var = tk.StringVar()
        self.model_combo = ttk.Combobox(main_frame, textvariable=self.model_var,
                                        state='readonly', width=40)
        self.model_combo.grid(row=row, column=1, sticky=(tk.W, tk.E), pady=2)
        row += 1

        # Project Name
        ttk.Label(main_frame, text=tr("Project Name:")).grid(row=row, column=0, sticky=tk.W, pady=2)
        self.name_var = tk.StringVar()
        self.name_entry = ttk.Entry(main_frame, textvariable=self.name_var, width=42)
        self.name_entry.grid(row=row, column=1, sticky=(tk.W, tk.E), pady=2)
        row += 1

        # Body Selection (populated from combined bodies/sites data)
        ttk.Label(main_frame, text=tr("Body:")).grid(row=row, column=0, sticky=tk.W, pady=2)
        self.body_var = tk.StringVar()
        self.body_combo = ttk.Combobox(main_frame, textvariable=self.body_var, width=40)
        # Populate with bodies from combined data
        body_options = [tr("<None>")]  # Add <None> option at the beginning
        logger.debug(f"Creating body dropdown from {len(self.available_bodies)} combined bodies")

        for body_num, body_info in self.available_bodies.items():
            body_name = body_info.get('name', f'Body {body_num}')
            body_type = body_info.get('type', '')
            # Display format: "Body Name (Body Type) [ID: 123]" to show both name and bodyNum
            if body_type:
                display_name = f"{body_name} ({body_type}) [ID: {body_num}]"
            else:
                display_name = f"{body_name} [ID: {body_num}]"
            body_options.append(display_name)
            logger.debug(f"Added body option: {display_name}")

        # Sort body options (excluding <None>) by body name for better UX
        none_option = body_options[0]
        body_list = body_options[1:]
        body_list.sort(key=lambda x: x.split(' [ID:')[0])
        body_options = [none_option] + body_list

        if body_options:
            self.body_combo['values'] = body_options
            self.body_combo.bind('<<ComboboxSelected>>', self._on_body_selected)
            logger.debug(f"Body dropdown populated with {len(body_options)} options from combined data")

            # Default to <None> to show all pre-planned sites
            self.body_var.set(none_option)
            logger.debug(f"Default body selection: {none_option}")
        else:
            logger.warning("No body options available from combined data")

        self.body_combo.grid(row=row, column=1, sticky=(tk.W, tk.E), pady=2)
        row += 1

        # Architect Name
        ttk.Label(main_frame, text=tr("Architect:")).grid(row=row, column=0, sticky=tk.W, pady=2)

        # Try to get architect from system API, otherwise use CMDR name
        architect_name = self.plugin.cmdr_name or ""
        if self.plugin.current_system_address:
            system_architect = self.plugin.get_system_architect(self.plugin.current_system_address)
            if system_architect:
                architect_name = system_architect
                logger.info(f"Found system architect: {system_architect}")

        self.architect_var = tk.StringVar(value=architect_name)
        self.architect_entry = ttk.Entry(main_frame, textvariable=self.architect_var, width=42)
        self.architect_entry.grid(row=row, column=1, sticky=(tk.W, tk.E), pady=2)
        row += 1

        # Pre-planned Site Selection (if available)
        if self.system_sites:
            ttk.Label(main_frame, text=tr("Pre-planned Site:")).grid(row=row, column=0, sticky=tk.W, pady=2)
            self.site_var = tk.StringVar()
            self.site_combo = ttk.Combobox(main_frame, textvariable=self.site_var,
                                           state='readonly', width=40)

            # Populate initial site list (unsorted)
            self._populate_site_list()

            self.site_combo.bind('<<ComboboxSelected>>', self._on_site_selected)
            self.site_combo.grid(row=row, column=1, sticky=(tk.W, tk.E), pady=2)

            # Add alphabetical sort checkbox
            self.site_sort_var = tk.BooleanVar(value=False)
            sort_checkbox = ttk.Checkbutton(main_frame, text=tr("Alphabetical Sort"),
                                            variable=self.site_sort_var,
                                            command=self._on_site_sort_changed)
            sort_checkbox.grid(row=row, column=2, sticky=tk.W, padx=(5, 0), pady=2)
            row += 1

        # Notes (tk.Text — no ttk multiline widget; colors follow TEntry/TLabel theme)
        ttk.Label(main_frame, text=tr("Notes:")).grid(row=row, column=0, sticky=(tk.W, tk.N), pady=2)
        text_opts: Dict[str, Any] = {
            "width": 40,
            "height": 6,
            "wrap": tk.WORD,
            "relief": tk.FLAT,
            "highlightthickness": 1,
        }
        text_opts.update(_themed_tk_text_colors())
        self.notes_text = tk.Text(main_frame, **text_opts)
        self.notes_text.grid(row=row, column=1, sticky=(tk.W, tk.E), pady=2)
        row += 1

        # Discord Link
        ttk.Label(main_frame, text=tr("Discord Link:")).grid(row=row, column=0, sticky=tk.W, pady=2)
        self.discord_var = tk.StringVar()
        self.discord_entry = ttk.Entry(main_frame, textvariable=self.discord_var, width=42)
        self.discord_entry.grid(row=row, column=1, sticky=(tk.W, tk.E), pady=2)
        row += 1

        # Buttons
        button_frame = tk.Frame(main_frame, highlightthickness=0, borderwidth=0)
        button_frame.grid(row=row, column=0, columnspan=2, pady=10)

        self.create_button = ttk.Button(button_frame, text=tr("Create"), command=self._on_create)
        self.create_button.pack(side=tk.LEFT, padx=5)
        self.cancel_button = ttk.Button(button_frame, text=tr("Cancel"), command=self._on_cancel)
        self.cancel_button.pack(side=tk.LEFT, padx=5)
        self.dialog.protocol("WM_DELETE_WINDOW", self._on_cancel)

        apply_theme_to_widget_subtree(self.dialog)

    def _on_category_selected(self, event: Any = None) -> None:
        """Handle category selection - populate model dropdown."""
        category = self.category_var.get()
        if category and category in self.construction_types:
            models = list(self.construction_types[category].keys())
            self.model_combo['values'] = models
            if models:
                self.model_var.set(models[0])  # Auto-select first model
        else:
            self.model_combo['values'] = []
            self.model_var.set('')

    def _populate_site_list(self, filtered_body_num: Optional[int] = None) -> None:
        """Populate the Pre-Planned Sites list with optional body filtering and sorting.

        Args:
        ----
            filtered_body_num: If provided, only show sites for this body number
        """
        site_options = [tr("<None - Create New>")]
        self.site_id_map = {tr("<None - Create New>"): None}
        self.site_data_map = {"<None - Create New>": None}

        # Build list of sites
        sites_to_display = []
        for site in self.system_sites:
            # Filter by bodyNum if specified
            if filtered_body_num is not None:
                site_body_num = site.get('bodyNum')
                if site_body_num != filtered_body_num:
                    continue

            site_name = site.get('name', 'Unknown')
            site_type = site.get('buildType', '')
            display_name = f"{site_name} ({site_type})"
            sites_to_display.append((display_name, site))

        # Sort alphabetically if checkbox is checked
        if hasattr(self, 'site_sort_var') and self.site_sort_var.get():
            sites_to_display.sort(key=lambda x: x[0])
            logger.debug("Sites sorted alphabetically")
        else:
            logger.debug("Sites in default order")

        # Add to options
        for display_name, site in sites_to_display:
            site_options.append(display_name)
            self.site_id_map[display_name] = site.get('id')
            self.site_data_map[display_name] = site

        # Update combo box
        self.site_combo['values'] = site_options
        self.site_combo.current(0)

        logger.debug(f"Populated {len(site_options) - 1} sites" +
                     (f" for body {filtered_body_num}" if filtered_body_num else ""))

    def _on_site_sort_changed(self) -> None:
        """Handle alphabetical sort checkbox toggle."""
        # Get current body filter if active
        filtered_body_num = None
        selected_body_display = self.body_var.get()

        # Check if a specific body is selected (not <None>)
        if selected_body_display and selected_body_display != "<None>" and '[ID:' in selected_body_display:
            try:
                body_num_str = selected_body_display.split('[ID:')[1].split(']')[0].strip()
                filtered_body_num = int(body_num_str)
            except (ValueError, IndexError):
                pass

        # Repopulate list with new sorting
        self._populate_site_list(filtered_body_num)
        logger.info(f"Site sort changed: alphabetical={self.site_sort_var.get()}")

    def _on_body_selected(self, event: Any = None) -> None:
        """Handle body selection - filter pre-planned sites by selected body."""
        if not hasattr(self, 'site_combo'):
            return  # No site combo exists, nothing to filter

        selected_body_display = self.body_var.get()
        logger.debug(f"Body selected: '{selected_body_display}'")

        # Check if <None> is selected
        if selected_body_display == "<None>":
            # Show all sites (no filter)
            self._populate_site_list(None)
            logger.debug("Showing all pre-planned sites (no body filter)")
            return

        # Extract bodyNum from display name format: "Body Name [ID: 123]"
        selected_body_num = None
        if '[ID:' in selected_body_display:
            try:
                body_num_str = selected_body_display.split('[ID:')[1].split(']')[0].strip()
                selected_body_num = int(body_num_str)
                logger.debug(f"Extracted bodyNum: {selected_body_num}")
            except (ValueError, IndexError) as e:
                logger.warning(f"Failed to extract bodyNum from '{selected_body_display}': {e}")
                return

        # Use helper method to populate with current sort setting
        self._populate_site_list(selected_body_num)

    def _on_site_selected(self, event: Any = None) -> None:
        """Handle pre-planned site selection - auto-populate construction type, model, and body."""
        selected_display = self.site_var.get()

        # If "<None - Create New>" is selected, clear the fields
        if selected_display == "<None - Create New>":
            return

        # Get the site data
        site_data = self.site_data_map.get(selected_display)
        if not site_data:
            return

        build_type = site_data.get('buildType', '')
        logger.debug(f"Site selected with buildType: {build_type}")
        logger.debug(f"Full site data: {site_data}")

        # Search through construction_types to find matching category and model
        resolved = resolve_construction_type(build_type, self.construction_types)
        if resolved is not None:
            category, model_name = resolved
            logger.debug(f"Found match: category={category}, model={model_name}")

            # Set the category
            self.category_var.set(category)

            # Populate models for this category
            model_list = list(self.construction_types[category].keys())
            self.model_combo['values'] = model_list

            # Set the specific model, or leave blank when the variant is uncertain/unspecified
            self.model_var.set(model_name or '')

            # Set the body if available in site data
            self._set_body_from_site(site_data)
            return

        # Clear stale selections when a plan row is ambiguous (e.g. legacy 'tellus') or unknown
        self.category_var.set('')
        self.model_combo['values'] = []
        self.model_var.set('')
        self._set_body_from_site(site_data)
        logger.warning(f"No unambiguous construction type found for buildType: {build_type}")

    def _set_body_from_site(self, site_data: Dict[str, Any]) -> None:
        """Set the body dropdown based on site data."""
        # Show all available fields in site data for debugging
        logger.debug(f"Site data available fields: {list(site_data.keys())}")

        # Try to get bodyNum from the site (this is what Ravencolonial uses)
        # Note: Must check explicitly for None, not use 'or' chain, because 0 is falsy
        site_body_num = site_data.get('bodyNum')
        if site_body_num is None:
            site_body_num = site_data.get('body_id')
        if site_body_num is None:
            site_body_num = site_data.get('bodyId')
        if site_body_num is None:
            site_body_num = site_data.get('body_num')

        logger.debug(f"Site bodyNum: {site_body_num} (type: {type(site_body_num)})")

        if site_body_num is None:
            logger.debug("No bodyNum found in site data, checking all fields...")
            # Log all fields that might contain body information
            for key, value in site_data.items():
                if 'body' in key.lower():
                    logger.debug(f"Potential body field '{key}': {value}")
            return

        # Search through body options to find matching body by bodyNum
        body_options = list(self.body_combo['values'])
        logger.debug(f"Available body options: {body_options}")

        # Look for the body with matching bodyNum using new format [ID: 123]
        # Convert to string to ensure consistent comparison
        target_display = f"[ID: {str(site_body_num)}]"
        logger.debug(f"Searching for target: '{target_display}'")

        for body_option in body_options:
            if body_option and target_display in body_option:
                logger.debug(f"Found matching body by bodyNum: '{body_option}'")
                self.body_var.set(body_option)
                logger.info(f"Successfully set body to: '{body_option}'")
                return

        logger.warning(f"Could not find matching body for site bodyNum: {site_body_num}")
        logger.warning(f"Target was: '{target_display}'")

    def _populate_fields(self) -> None:
        """Auto-populate fields from current game state."""
        from .station_names import normalize_dock_station_name

        station_name = normalize_dock_station_name(self.plugin.current_station)
        if station_name:
            self.name_var.set(station_name)

    def _validate_create_inputs(self) -> bool:
        """Return True when required form and plugin state are present."""
        if not self.category_var.get():
            messagebox.showerror(tr("Error"), tr("Please select a construction type"))
            return False
        if not self.model_var.get():
            messagebox.showerror(tr("Error"), tr("Please select a model"))
            return False
        if not self.name_var.get():
            messagebox.showerror(tr("Error"), tr("Please enter a project name"))
            return False
        if not self.plugin.current_market_id:
            messagebox.showerror(
                tr("Error"),
                tr("Market ID not available. Please re-dock at the construction ship."),
            )
            return False
        if not self.plugin.current_system:
            messagebox.showerror(
                tr("Error"),
                tr("System name not available. Please re-dock or restart EDMC while in-game."),
            )
            return False
        return True

    def _ensure_system_address(self) -> bool:
        if self.plugin.current_system_address:
            return True
        logger.debug("System address missing, attempting to fetch from journal")
        self.plugin.current_system_address = self.plugin.get_system_address_from_journal()
        if self.plugin.current_system_address:
            return True
        messagebox.showerror(
            tr("Error"),
            tr("System address not available. Please re-dock or restart EDMC while in-game."),
        )
        return False

    def _resolve_selected_build_type(self) -> Optional[str]:
        category = self.category_var.get()
        model = self.model_var.get()
        return self.construction_types.get(category, {}).get(model)

    def _load_depot_fields_for_create(self) -> Optional[Dict[str, Any]]:
        depot_fields = self.plugin.build_depot_project_fields(refresh=True)
        if depot_fields:
            return depot_fields
        messagebox.showerror(tr("Error"), depot_fields_error_message(self.plugin))
        return None

    def _build_base_project_data(self, build_type_api: str, arch_name: str) -> Dict[str, Any]:
        project_data: Dict[str, Any] = {
            "buildType": build_type_api,
            "buildName": self.name_var.get(),
            "marketId": int(self.plugin.current_market_id),
            "systemAddress": int(self.plugin.current_system_address),
            "systemName": self.plugin.current_system,
            "starPos": self.plugin.star_pos or [0.0, 0.0, 0.0],
            "architectName": arch_name,
            "commanders": {arch_name: []},
        }
        notes = self.notes_text.get("1.0", tk.END).strip()
        if notes:
            project_data["notes"] = notes
        return project_data

    def _apply_discord_link(self, project_data: Dict[str, Any]) -> None:
        discord_link = self.discord_var.get()
        project_data["discordLink"] = discord_link if discord_link else None

    def _submit_created_project(
        self,
        project_data: Dict[str, Any],
        depot_fields: Dict[str, Any],
    ) -> None:
        api = self.plugin.api_client
        api_key = api.api_key
        selected = self.site_data_map.get(self.site_var.get()) if hasattr(self, "site_var") else None
        address, market_id = project_data["systemAddress"], project_data["marketId"]
        dock = self.plugin._begin_project_submission(depot_fields)
        if dock is None:
            messagebox.showinfo(tr("Create Build Project"), tr("A project request is already in progress here."))
            return
        self.create_button.configure(state=tk.DISABLED, text=tr("Creating…"))
        self.cancel_button.configure(state=tk.DISABLED)

        def run():
            result = warning = blocked = None
            try:
                sites_url, primary, blocked = _project_preflight(
                    api.session, api.api_base, {}, api_key, address, market_id, selected,
                )
                if not blocked:
                    result = api.create_project(prepare_put_project_body(project_data, depot_fields))
                    build_id = resolve_build_id(result)
                    if build_id:
                        warning = _primary_port_warning(
                            api.session, sites_url, {}, api_key, primary, build_id,
                            project_data.get("systemSiteId"), market_id,
                        )
            except HTTP_CLIENT_ERRORS as e:
                blocked = {"phase": "error", "detail": str(e)}
            if self.plugin.schedule_after(0, lambda: self._finish_created_project(
                result, blocked, warning, dock,
            )) is None:
                self.plugin._pending_projects.pop(dock, None)

        Thread(target=run, daemon=True).start()

    def _finish_created_project(self, result, blocked, warning, dock):
        build_id = resolve_build_id(result)
        self.plugin._finish_project_submission(dock, build_id)
        if build_id:
            self.plugin.maybe_clear_phantom_commodities(build_id, result)
        if not self.dialog.winfo_exists():
            return
        self.create_button.configure(state=tk.NORMAL, text=tr("Create"))
        self.cancel_button.configure(state=tk.NORMAL)
        if blocked:
            show_link_build_site_phase_dialog(blocked)
            return
        if not result:
            error_msg = trf(
                "Failed to create project error body",
                api_base=self.plugin.api_client.api_base,
                log_path=edmc_log_path_hint(),
            ).replace("\\n", "\n")
            messagebox.showerror(tr("Error"), error_msg)
            return
        if not build_id:
            messagebox.showerror(tr("Error"), tr("Raven returned no build ID. Check the dock before retrying."))
            return
        if warning:
            messagebox.showwarning(tr("Create Build Project"), warning)
        if dock == (
            self.plugin.cmdr_name, self.plugin.current_system_address, self.plugin.current_market_id,
        ):
            self.plugin.invalidate_project_location_cache()
            self.plugin._project_location_cache = (dock[1], dock[2], result, time.monotonic())
            self.plugin.current_build_id = build_id
            self.plugin.update_create_button()
        open_url(f"https://ravencolonial.com/#build={build_id}")
        self.result = result
        self.dialog.destroy()

    def _on_create(self) -> None:
        """Handle create button click."""
        if not self._validate_create_inputs():
            return
        if not self._ensure_system_address():
            return

        build_type_api = self._resolve_selected_build_type()
        if not build_type_api:
            messagebox.showerror(tr("Error"), tr("Invalid construction type/model selected"))
            return

        depot_fields = self._load_depot_fields_for_create()
        if depot_fields is None:
            return

        arch_name = self.architect_var.get() or self.plugin.cmdr_name or "Unknown"
        project_data = self._build_base_project_data(build_type_api, arch_name)
        BodySiteMapper.apply_body_fields(project_data, self.body_var.get(), self.plugin)
        self._apply_discord_link(project_data)
        if hasattr(self, 'site_var'):
            BodySiteMapper.apply_site_id(
                project_data,
                self.system_sites,
                self.site_var,
                self.site_id_map,
            )
        self._submit_created_project(project_data, depot_fields)

    def _on_cancel(self) -> None:
        """Handle cancel button click."""
        if not self.cancel_button.instate(["disabled"]):
            self.dialog.destroy()
