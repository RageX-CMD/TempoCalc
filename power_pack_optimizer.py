from __future__ import annotations

import argparse
import csv
import json
import math
import sqlite3
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Tuple

USER_SETTINGS_PATH = Path(__file__).resolve().parent / "user_settings.json"
DEFAULT_SQLITE_DUMP_PATH = Path(__file__).resolve().parent / "dbtempo.sql"

try:
    import mysql.connector as mysql_connector
except ImportError:
    mysql_connector = None  # type: ignore

try:
    import tkinter as tk
    from tkinter import messagebox, scrolledtext, filedialog, simpledialog, ttk
except ImportError:
    tk = None  # type: ignore
    messagebox = None  # type: ignore
    scrolledtext = None  # type: ignore
    filedialog = None  # type: ignore
    simpledialog = None  # type: ignore
    ttk = None  # type: ignore


@dataclass(frozen=True)
class LevelRequirement:
    level: int
    cost_options: List[Dict[str, float]]
    speed_gain: float


@dataclass(frozen=True)
class PowerSystem:
    name: str
    display_name: str
    levels: List[LevelRequirement]


@dataclass(frozen=True)
class PackOption:
    pack_type: str
    description: str
    item_type: str
    item_count: int


@dataclass
class UpgradeSummary:
    system_name: str
    start_level: int
    end_level: int
    items_used: Dict[str, float]
    speed_gained: float


# -----------------------------------------------------------------------------
# User configuration block
# -----------------------------------------------------------------------------
# Set your available pack inventory for each pack type.
power_pack_inventory: Dict[str, int] = {
    "Kampfkraft Paket": 0,
    "Kampfkraft Paket 2": 0,
}

# Set your current progression levels for the tempo systems.
# Use the exact system names from the loaded tempo data. Veredelung is split into five separate item slots:
#   "veredelung_helm", "veredelung_klinge", "veredelung_ruestung", "veredelung_schriftrolle", "veredelung_kette".
# Leave a system out or set it to 0 if it has not been unlocked yet.
current_levels: Dict[str, int] = {
    "amulette": 0,
    "schriftsteine": 0,
    "geheimrollen": 0,
    "geister": 0,
    "teamarbeit": 0,
    "myoboku_balance": 0,
    "myoboku_control": 0,
    "myoboku_toad": 0,
    "myoboku_tai": 0,
    "myoboku_ninjutsu": 0,
    "veredelung_helm": 0,
    "veredelung_klinge": 0,
    "veredelung_ruestung": 0,
    "veredelung_schriftrolle": 0,
    "veredelung_kette": 0,
}

# Pack options for each pack type. Each pack can be redeemed for exactly one reward.
power_pack_type_options: Dict[str, List[PackOption]] = {
    "Kampfkraft Paket": [
        PackOption("Kampfkraft Paket", "Trainingstrank x25", "training_potion", 25),
        PackOption("Kampfkraft Paket", "Höhlenschlüssel x20", "cave_key", 20),
        PackOption("Kampfkraft Paket", "Geheimrollen-Fragmente x15", "secret_scroll_fragment", 15),
        PackOption("Kampfkraft Paket", "Flaschen der Wahrheit x12", "bottle_of_truth", 12),
        PackOption("Kampfkraft Paket", "Gabe des Myoboku-Bergs x25", "myoboku_balance", 25),
        PackOption("Kampfkraft Paket", "Weisheit des Myoboku-Bergs x25", "myoboku_control", 25),
        PackOption("Kampfkraft Paket", "Erfahrung des Myoboku-Bergs x25", "myoboku_toad", 25),
        PackOption("Kampfkraft Paket", "Niedrige Veredelungszeichen x20", "refine_mark_low", 20),
        PackOption("Kampfkraft Paket", "Mittlere Veredelungszeichen x12", "refine_mark_mid", 12),
        PackOption("Kampfkraft Paket", "Höhere Veredelungszeichen x6", "refine_mark_high", 6),
        PackOption("Kampfkraft Paket", "Top Veredelungszeichen x4", "refine_mark_top", 4),
        PackOption("Kampfkraft Paket", "Entsiegelungspakete x25", "unseal_mark", 250),
        PackOption("Kampfkraft Paket", "Amulettpaket x2", "amulet_stone", 2),
        # Other non-tempo rewards are intentionally omitted or treated as zero-value in this model.
    ],
    "Kampfkraft Paket 2": [
        PackOption("Kampfkraft Paket 2", "Trainingstrank x25", "training_potion", 25),
        PackOption("Kampfkraft Paket 2", "Höhlenschlüssel x20", "cave_key", 20),
        PackOption("Kampfkraft Paket 2", "Geheimrollen-Fragmente x13", "secret_scroll_fragment", 13),
        PackOption("Kampfkraft Paket 2", "Flaschen der Wahrheit x10", "bottle_of_truth", 10),
        PackOption("Kampfkraft Paket 2", "Gabe des Myoboku-Bergs x25", "myoboku_balance", 25),
        PackOption("Kampfkraft Paket 2", "Weisheit des Myoboku-Bergs x25", "myoboku_control", 25),
        PackOption("Kampfkraft Paket 2", "Erfahrung des Myoboku-Bergs x25", "myoboku_toad", 25),
        PackOption("Kampfkraft Paket 2", "Ernte auf dem Myoboku-Berg x25", "myoboku_tai", 25),
        PackOption("Kampfkraft Paket 2", "Niedrige Veredelungszeichen x20", "refine_mark_low", 20),
        PackOption("Kampfkraft Paket 2", "Mittlere Veredelungszeichen x12", "refine_mark_mid", 12),
        PackOption("Kampfkraft Paket 2", "Höhere Veredelungszeichen x6", "refine_mark_high", 6),
        PackOption("Kampfkraft Paket 2", "Top Veredelungszeichen x4", "refine_mark_top", 4),
        PackOption("Kampfkraft Paket 2", "Entsiegelungspakete x25", "unseal_mark", 250),
        PackOption("Kampfkraft Paket 2", "Amulettpaket x2", "amulet_stone", 2),
        # The following options are included as placeholders but do not currently contribute to the tempo systems.
        PackOption("Kampfkraft Paket 2", "Kampftaktikfragment-Auswahlpaket x1", "combat_tactic_fragment_choice_pack", 1),
    ],
}


# -----------------------------------------------------------------------------
# Power-system definitions
# -----------------------------------------------------------------------------

def _parse_int(value: str) -> int:
    if value is None:
        return 0
    text = str(value).strip().replace("%", "")
    if text == "" or text == "-":
        return 0
    return int(float(text))


def _parse_float(value: str) -> float:
    if value is None:
        return 0.0
    text = str(value).strip().replace("%", "")
    if text == "" or text == "-":
        return 0.0
    return float(text)


def _parse_target_level(level_field: str) -> int:
    field = str(level_field).strip()
    for separator in ("->", "→"):
        if separator in field:
            try:
                return int(field.split(separator)[-1].strip())
            except ValueError:
                break
    if field.isdigit():
        return int(field)
    raise ValueError(f"Cannot parse target level from '{level_field}'")


def _read_csv(path: Path, delimiter: str = ",") -> List[Dict[str, str]]:
    try:
        with path.open(mode="r", encoding="utf-8-sig", errors="replace") as f:
            rows = list(csv.reader(f, delimiter=delimiter))
    except FileNotFoundError:
        return []

    start = 0
    while start < len(rows) and all(str(value).strip() == "" for value in rows[start]):
        start += 1
    if start >= len(rows):
        return []

    header = rows[start]
    data_rows = rows[start + 1 :]
    result = []
    for row in data_rows:
        if not any(str(value).strip() for value in row):
            continue
        result.append({header[i]: row[i] if i < len(row) else "" for i in range(len(header))})
    return result


def _load_amulette(path: Path) -> PowerSystem:
    rows = _read_csv(path)
    levels = []
    for row in rows:
        level_field = str(row.get("LEVEL", "")).strip()
        try:
            target_level = _parse_target_level(level_field)
        except ValueError:
            continue
        cost = _parse_int(row.get("COST"))
        speed_gain = _parse_float(row.get("Tempo +"))
        levels.append(LevelRequirement(level=target_level, cost_options=[{"amulet_stone": cost}], speed_gain=speed_gain))
    return PowerSystem(name="amulette", display_name="Amulette", levels=levels)


def _load_teamarbeit(path: Path) -> PowerSystem:
    rows = _read_csv(path)
    levels = []
    for row in rows:
        level_field = str(row.get("Level", "")).strip()
        if not level_field.isdigit():
            continue
        target_level = int(level_field)
        cost = _parse_int(row.get("Pots Req."))
        speed_gain = _parse_float(row.get("Tempo Anstieg"))
        levels.append(LevelRequirement(level=target_level, cost_options=[{"training_potion": cost}], speed_gain=speed_gain))
    return PowerSystem(name="teamarbeit", display_name="Teamarbeit", levels=levels)


def _load_myoboku_system(path: Path, system_name: str, display_name: str, item_type: str) -> PowerSystem:
    rows = _read_csv(path)
    levels = []
    for row in rows:
        page = row.get("Seite")
        etappen = _parse_int(row.get("Etappen"))
        per_etappe = _parse_int(row.get("pro Etappe"))
        speed_gain = _parse_float(row.get("Tempo +"))
        if page is None or speed_gain <= 0 or etappen <= 0 or per_etappe <= 0:
            continue
        target_level = _parse_int(page)
        cost = etappen * per_etappe
        levels.append(LevelRequirement(level=target_level, cost_options=[{item_type: cost}], speed_gain=speed_gain))
    return PowerSystem(name=system_name, display_name=display_name, levels=levels)


def _load_geheimrollen(path: Path) -> PowerSystem:
    rows = _read_csv(path)
    levels = []
    for row in rows:
        level_field = str(row.get("Level", "")).strip()
        if not level_field.isdigit():
            continue
        target_level = int(level_field)
        cost_a = _parse_int(row.get("Geheimrollen-Fragment"))
        cost_b = _parse_int(row.get("Flasche der Wahrheit"))
        speed_gain = _parse_float(row.get("Tempo +"))
        options = []
        if cost_a > 0:
            options.append({"secret_scroll_fragment": cost_a})
        if cost_b > 0:
            options.append({"bottle_of_truth": cost_b})
        if not options:
            continue
        levels.append(LevelRequirement(level=target_level, cost_options=options, speed_gain=speed_gain))
    return PowerSystem(name="geheimrollen", display_name="Geheimrollen", levels=levels)


def _load_geister(path: Path) -> PowerSystem:
    rows = _read_csv(path)
    levels = []
    for index, row in enumerate(rows):
        target_level = index + 1
        cost_contracts = _parse_int(row.get("Beschwörungsverträge"))
        cost_signs = _parse_int(row.get("Entsiegelungszeichen"))
        speed_gain = _parse_float(row.get("Tempo +"))
        if cost_contracts == 0 and cost_signs == 0:
            continue
        levels.append(LevelRequirement(
            level=target_level,
            cost_options=[{"summon_contract": cost_contracts, "unseal_mark": cost_signs}],
            speed_gain=speed_gain,
        ))
    return PowerSystem(name="geister", display_name="Geister", levels=levels)


def _load_veredelung_systems(path: Path) -> List[PowerSystem]:
    rows = _read_csv(path)
    type_map = {
        "Niedrige Veredelungszeichen": "refine_mark_low",
        "Mittlere Veredelungszeichen": "refine_mark_mid",
        "Höhere Veredelungszeichen": "refine_mark_high",
        "Top Veredelungszeichen": "refine_mark_top",
    }
    levels = []
    for row in rows:
        level_field = str(row.get("Level", "")).strip()
        try:
            target_level = _parse_target_level(level_field)
        except ValueError:
            continue
        cost = _parse_int(row.get("Base Cost") or row.get("Discounted Cost"))
        item_label = str(row.get("Veredlungszeichen", "")).strip()
        item_type = type_map.get(item_label)
        if not item_type or cost == 0:
            continue
        speed_gain = _parse_float(row.get("Tempo +"))
        levels.append(LevelRequirement(level=target_level, cost_options=[{item_type: cost}], speed_gain=speed_gain))

    if not levels:
        return []

    system_templates = [
        ("veredelung_helm", "Veredelung Helm"),
        ("veredelung_klinge", "Veredelung Klinge"),
        ("veredelung_ruestung", "Veredelung Rüstung"),
        ("veredelung_schriftrolle", "Veredelung Schriftrolle"),
        ("veredelung_kette", "Veredelung Kette"),
    ]
    return [PowerSystem(name=name, display_name=display_name, levels=list(levels)) for name, display_name in system_templates]


def _load_schriftsteine(path: Path) -> PowerSystem:
    rows = _read_csv(path)
    levels = []
    for row in rows:
        level_field = str(row.get("Level", "")).strip()
        try:
            target_level = _parse_target_level(level_field)
        except ValueError:
            continue
        cost = _parse_float(row.get("Avg. Keys"))
        speed_gain = _parse_float(row.get("Tempo +"))
        if cost <= 0.0:
            continue
        levels.append(LevelRequirement(level=target_level, cost_options=[{"cave_key": cost}], speed_gain=speed_gain))
    return PowerSystem(name="schriftsteine", display_name="Schriftsteine", levels=levels)


def _connect_mysql(config: Dict[str, str]):
    if mysql_connector is None:
        raise RuntimeError("MySQL connector is not installed. Install mysql-connector-python to use MySQL input.")
    return mysql_connector.connect(
        host=config["host"],
        user=config["user"],
        password=config["password"],
        database=config["database"],
        port=int(config.get("port", 3306)),
    )


def _build_power_systems_from_mysql(config: Dict[str, str]) -> List[PowerSystem]:
    connection = _connect_mysql(config)
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute("SELECT id, name, display_name FROM tempo_system ORDER BY id")
        systems = []
        system_map = {}
        for row in cursor.fetchall():
            system = PowerSystem(name=row["name"], display_name=row["display_name"], levels=[])
            systems.append(system)
            system_map[row["id"]] = system

        cursor.execute("SELECT id, system_id, level, speed_gain FROM tempo_level ORDER BY system_id, level")
        level_map = {}
        for row in cursor.fetchall():
            system = system_map.get(row["system_id"])
            if system is None:
                continue
            requirement = LevelRequirement(
                level=int(row["level"]),
                cost_options=[],
                speed_gain=float(row["speed_gain"]),
            )
            system.levels.append(requirement)
            level_map[row["id"]] = requirement

        cursor.execute("SELECT level_id, item_type, item_count FROM tempo_cost_option ORDER BY id")
        for row in cursor.fetchall():
            requirement = level_map.get(row["level_id"])
            if requirement is None:
                continue
            requirement.cost_options.append({row["item_type"]: float(row["item_count"])})

        return [system for system in systems if system.levels]
    finally:
        connection.close()


def _build_cost_options_for_level(system_name: str, entries: List[Tuple[str, float]]) -> List[Dict[str, float]]:
    """Turn the raw (item_type, count) rows for one (system, level) into cost_options.

    Most systems have only one cost item per level, so this is trivial. Some systems
    need MULTIPLE items spent together (combined) to reach a level: "geister" needs
    summon contracts AND unseal marks at once, and "geheimrollen" needs scroll
    fragments AND bottles of truth at once (confirmed - these are not alternatives,
    both are required simultaneously for every level).
    """
    if not entries:
        return []
    if system_name in ("geister", "geheimrollen"):
        merged: Dict[str, float] = {}
        for item_type, count in entries:
            merged[item_type] = merged.get(item_type, 0.0) + count
        return [merged] if merged else []
    return [{item_type: count} for item_type, count in entries]


def _load_from_sqlite(sql_dump_path: Path) -> Tuple[List[PowerSystem], Dict[str, List[PackOption]]]:
    """Load tempo systems and pack options directly from the dbtempo.sql dump.

    dbtempo.sql is a SQLite text dump (BEGIN TRANSACTION / CREATE TABLE / INSERT / COMMIT),
    so it is executed against an in-memory SQLite database and then queried normally.
    """
    if not sql_dump_path.exists():
        raise RuntimeError(f"SQLite dump not found at {sql_dump_path}")

    script = sql_dump_path.read_text(encoding="utf-8")
    conn = sqlite3.connect(":memory:")
    try:
        conn.row_factory = sqlite3.Row
        conn.executescript(script)
        cur = conn.cursor()

        # --- tempo systems -------------------------------------------------
        cur.execute("SELECT id, name, display_name FROM tempo_system ORDER BY id")
        system_by_id = {row["id"]: {"name": row["name"], "display_name": row["display_name"]} for row in cur.fetchall()}

        cur.execute("SELECT system_id, level, item_type, item_count FROM tempo_cost_option ORDER BY system_id, level, id")
        raw_costs: Dict[Tuple[int, int], List[Tuple[str, float]]] = {}
        for row in cur.fetchall():
            key = (row["system_id"], row["level"])
            raw_costs.setdefault(key, []).append((row["item_type"], float(row["item_count"])))

        cur.execute("SELECT system_id, level, speed_gain FROM tempo_level ORDER BY system_id, level")
        levels_by_system: Dict[int, List[LevelRequirement]] = {}
        for row in cur.fetchall():
            sid = row["system_id"]
            info = system_by_id.get(sid)
            if info is None:
                continue
            entries = raw_costs.get((sid, row["level"]), [])
            cost_options = _build_cost_options_for_level(info["name"], entries)
            if not cost_options:
                # No known cost for this level -> can't be used in the optimizer.
                continue
            requirement = LevelRequirement(level=int(row["level"]), cost_options=cost_options, speed_gain=float(row["speed_gain"]))
            levels_by_system.setdefault(sid, []).append(requirement)

        power_systems_result: List[PowerSystem] = []
        for sid, info in system_by_id.items():
            lvls = levels_by_system.get(sid, [])
            if not lvls:
                continue
            lvls.sort(key=lambda requirement: requirement.level)
            power_systems_result.append(PowerSystem(name=info["name"], display_name=info["display_name"], levels=lvls))

        # --- pack options ----------------------------------------------------
        cur.execute(
            """
            SELECT pt.name AS pack_type, po.description AS description,
                   po.item_type AS item_type, po.item_count AS item_count
            FROM pack_option po
            JOIN pack_type pt ON po.pack_type_id = pt.id
            ORDER BY pt.id, po.id
            """
        )
        pack_type_options: Dict[str, List[PackOption]] = {}
        for row in cur.fetchall():
            pack_type_options.setdefault(row["pack_type"], []).append(
                PackOption(row["pack_type"], row["description"], row["item_type"], int(row["item_count"]))
            )

        return power_systems_result, pack_type_options
    finally:
        conn.close()


def _resolve_amulette_percentages(systems: List[PowerSystem], levels: Dict[str, int]) -> List[PowerSystem]:
    """Amulette's "speed_gain" is stored as a raw percentage (e.g. 15.0 == 15%) that
    buffs the player's current Schriftsteine tempo total, not a flat tempo value.

    This converts each Amulette level's stored percentage into an equivalent flat
    tempo number based on the tempo already earned from Schriftsteine at the given
    current level, so the rest of the optimizer (which assumes flat, additive
    speed_gain values) can treat it like any other system.

    Note: this is an approximation. If Schriftsteine is *also* leveled up within
    the same optimization run, Amulette's real bonus would grow accordingly, but
    the optimizer treats systems independently, so that extra coupling is not
    modeled here.
    """
    schriftsteine = next((s for s in systems if s.name == "schriftsteine"), None)
    schriftsteine_level = levels.get("schriftsteine", 0)
    schriftsteine_base = 0.0
    if schriftsteine is not None:
        schriftsteine_base = sum(req.speed_gain for req in schriftsteine.levels if req.level <= schriftsteine_level)

    resolved = []
    for system in systems:
        if system.name != "amulette":
            resolved.append(system)
            continue
        new_levels = [
            LevelRequirement(
                level=req.level,
                cost_options=req.cost_options,
                speed_gain=req.speed_gain / 100.0 * schriftsteine_base,
            )
            for req in system.levels
        ]
        resolved.append(PowerSystem(name=system.name, display_name=system.display_name, levels=new_levels))
    return resolved


def _build_power_systems() -> List[PowerSystem]:
    root = Path(__file__).resolve().parent
    systems = []
    systems.append(_load_amulette(root / "Tempo Systeme" / "Amulette" / "Daten für Tempo - Amulette Werte Fertig.csv"))
    systems.append(_load_schriftsteine(root / "Tempo Systeme" / "Schriftsteine" / "Daten für Tempo - Schriftsteine Werte Fertig.csv"))
    systems.append(_load_geheimrollen(root / "Tempo Systeme" / "Geheimrollen" / "Daten für Tempo - Geheimrollen Werte Fertig.csv"))
    systems.append(_load_geister(root / "Tempo Systeme" / "Geister" / "Daten für Tempo - Geister Werte Fertig.csv"))
    systems.append(_load_teamarbeit(root / "Tempo Systeme" / "Teamarbeit" / "Daten für Tempo - Teamarbeit Werte Fertig.csv"))
    systems.extend(_load_veredelung_systems(root / "Tempo Systeme" / "Veredelung" / "Daten für Tempo - Veredelung Werte Fertig.csv"))
    systems.append(_load_myoboku_system(root / "Tempo Systeme" / "Myobokuberg" / "Daten für Tempo - Gleichgewichtstraining Myoboku-Berg Fertig.csv", "myoboku_balance", "Myoboku Gleichgewichtstraining", "myoboku_balance"))
    systems.append(_load_myoboku_system(root / "Tempo Systeme" / "Myobokuberg" / "Daten für Tempo - Kontrolle Myoboku-Berg Fertig.csv", "myoboku_control", "Myoboku Kontrolle", "myoboku_control"))
    systems.append(_load_myoboku_system(root / "Tempo Systeme" / "Myobokuberg" / "Daten für Tempo - Krötenhandschlag Myoboku-Berg Fertig .csv", "myoboku_toad", "Myoboku Krötenhandschlag", "myoboku_toad"))
    systems.append(_load_myoboku_system(root / "Tempo Systeme" / "Myobokuberg" / "Daten für Tempo - Tai Training Myoboku-Berg Fertig.csv", "myoboku_tai", "Myoboku Tai Training", "myoboku_tai"))
    systems.append(_load_myoboku_system(root / "Tempo Systeme" / "Myobokuberg" / "Daten für Tempo - Nin-Jutsu-Spezialtraining Myoboku-Berg Fertig.csv", "myoboku_ninjutsu", "Myoboku Nin-Jutsu-Spezialtraining", "myoboku_ninjutsu"))
    return [system for system in systems if system.levels]


power_systems: List[PowerSystem] = []
# Unmodified systems as loaded from the data source (Amulette still holds raw
# percentages here). `power_systems` above is the version actually used for
# optimization, with Amulette's percentages resolved against the current
# Schriftsteine level via _resolve_amulette_percentages().
raw_power_systems: List[PowerSystem] = []


def _get_relevant_item_types() -> List[str]:
    item_types = set()
    for system in power_systems:
        for level in system.levels:
            for option in level.cost_options:
                item_types.update(option.keys())
    return sorted(item_types)


def _item_yield(pack_type_options: Dict[str, List[PackOption]], ptype: str, item: str) -> Tuple[float, str]:
    """Return (yield_count, description) for a given pack type + item, or (0, '') if none."""
    for opt in pack_type_options.get(ptype, []):
        if opt.item_type == item:
            return opt.item_count, opt.description
    return 0.0, ""


def _check_feasible_fast(
    items_needed: Dict[str, float],
    pack_inventory: Dict[str, int],
    pack_type_options: Dict[str, List[PackOption]],
) -> bool:
    """Fast feasibility check: can `items_needed` be covered by the available packs?

    This replaces a brute-force enumeration of every possible pack-count combination
    (which scales terribly with pack counts - effectively unusable above a few hundred
    packs) with a direct greedy "water-filling" computation over the (at most two) pack
    types. It solves the continuous relaxation of the covering problem exactly and
    optimally, then treats that as the feasibility answer.

    This is called extremely often (once per candidate state in the optimizer's search),
    so it must not depend on the magnitude of `pack_inventory` counts - only on the
    number of distinct item types and pack types involved, which is always small.

    Trade-off: because it's a continuous relaxation, it can be off by a handful of
    pack units at the integer-rounding boundary (never by more than the number of
    distinct items sharing a pool). For the sizes involved here (typically dozens to
    thousands of packs needed), this is negligible and vastly faster than an exact
    integer search.
    """
    pack_types = list(pack_inventory.keys())
    needed_items = {item: need for item, need in items_needed.items() if need > 0}
    if not needed_items:
        return True

    if len(pack_types) <= 1:
        ptype = pack_types[0] if pack_types else None
        if ptype is None:
            return False
        avail = pack_inventory[ptype]
        total_packs_needed = 0.0
        for item, need in needed_items.items():
            y, _ = _item_yield(pack_type_options, ptype, item)
            if y <= 0:
                return False
            total_packs_needed += need / y
        return total_packs_needed <= avail - len(needed_items)

    if len(pack_types) != 2:
        # Fallback for the (currently unused) case of >2 pack types: conservative
        # per-item best-yield estimate, summed. Not exact, but avoids blowing up.
        avail_total = sum(pack_inventory.values())
        total_packs_needed = 0.0
        for item, need in needed_items.items():
            best_yield = max((_item_yield(pack_type_options, pt, item)[0] for pt in pack_types), default=0.0)
            if best_yield <= 0:
                return False
            total_packs_needed += need / best_yield
        return total_packs_needed <= avail_total

    pA, pB = pack_types
    availA, availB = float(pack_inventory[pA]), float(pack_inventory[pB])

    forced_a = 0.0  # pool-A packs required by items only obtainable from pool A
    baseline_b = 0.0  # pool-B packs required if every dual-source item used only pool B
    dual_items = []  # (rate = B saved per A unit, max_useful_a, yA, yB)

    for item, need in needed_items.items():
        yA, _ = _item_yield(pack_type_options, pA, item)
        yB, _ = _item_yield(pack_type_options, pB, item)
        if yA <= 0 and yB <= 0:
            return False
        if yB <= 0:
            forced_a += need / yA
        elif yA <= 0:
            baseline_b += need / yB
        else:
            baseline_b += need / yB
            max_useful_a = need / yA
            rate = yA / yB  # B-packs saved per A-pack spent on this item
            dual_items.append((rate, max_useful_a))

    # Integer-rounding safety margin: since the real allocation must round every
    # item's pack usage up to a whole pack, the continuous relaxation below can
    # be off by roughly one pack per distinct item. Reserve that headroom so this
    # check never reports "feasible" for something the exact integer allocator
    # would actually reject (a false positive would surface later as an
    # inconsistent "optimal" result with no real allocation behind it).
    margin = float(len(needed_items) + 1)
    availA = max(0.0, availA - margin)
    availB = max(0.0, availB - margin)

    if forced_a > availA:
        return False
    remaining_a = availA - forced_a

    # Greedily spend remaining pool-A budget on whichever dual item saves the most
    # pool-B packs per pool-A pack spent (classic fractional-knapsack / water-filling).
    dual_items.sort(key=lambda entry: entry[0], reverse=True)
    total_b_needed = baseline_b
    for rate, max_useful_a in dual_items:
        if remaining_a <= 0:
            break
        use_a = min(remaining_a, max_useful_a)
        total_b_needed -= use_a * rate
        remaining_a -= use_a

    return total_b_needed <= availB


def _greedy_pack_allocation(
    items_needed: Dict[str, float],
    pack_inventory: Dict[str, int],
    pack_type_options: Dict[str, List[PackOption]],
) -> Tuple[bool, Dict[Tuple[str, str], int]]:
    """Build one concrete, integer pack allocation satisfying `items_needed`.

    Uses the same greedy water-filling idea as `_check_feasible_fast`, then rounds to
    integers and does a small local repair pass if rounding pushed any pool over its
    budget. Meant to be called once (on the final chosen result), not inside a hot loop.
    """
    pack_types = list(pack_inventory.keys())
    needed_items = {item: need for item, need in items_needed.items() if need > 0}
    allocation: Dict[Tuple[str, str], int] = {}
    if not needed_items:
        return True, allocation

    if len(pack_types) <= 1:
        ptype = pack_types[0] if pack_types else None
        if ptype is None:
            return False, {}
        used_total = 0
        for item, need in needed_items.items():
            y, desc = _item_yield(pack_type_options, ptype, item)
            if y <= 0:
                return False, {}
            use = math.ceil(need / y)
            used_total += use
            if use > 0:
                allocation[(ptype, desc)] = allocation.get((ptype, desc), 0) + use
        if used_total > pack_inventory[ptype]:
            return False, {}
        return True, allocation

    if len(pack_types) != 2:
        # Fall back to a straightforward per-item greedy across pools (not necessarily
        # optimal, but correct and simple) - only ever exercised if pack types > 2.
        remaining_inventory = dict(pack_inventory)
        for item, need in needed_items.items():
            remaining_need = need
            for ptype in pack_types:
                if remaining_need <= 0:
                    break
                y, desc = _item_yield(pack_type_options, ptype, item)
                if y <= 0:
                    continue
                avail = remaining_inventory.get(ptype, 0)
                use = min(avail, math.ceil(remaining_need / y))
                if use > 0:
                    allocation[(ptype, desc)] = allocation.get((ptype, desc), 0) + use
                    remaining_inventory[ptype] -= use
                    remaining_need -= use * y
            if remaining_need > 0:
                return False, {}
        return True, allocation

    pA, pB = pack_types
    availA, availB = float(pack_inventory[pA]), float(pack_inventory[pB])

    used_a: Dict[str, float] = {}
    forced_b: Dict[str, float] = {}
    dual_items = []  # (rate, max_useful_a, item, yA, yB)

    for item, need in needed_items.items():
        yA, _ = _item_yield(pack_type_options, pA, item)
        yB, _ = _item_yield(pack_type_options, pB, item)
        if yA <= 0 and yB <= 0:
            return False, {}
        if yB <= 0:
            used_a[item] = need / yA
        elif yA <= 0:
            forced_b[item] = need / yB
        else:
            dual_items.append((yA / yB, need / yA, item, yA, yB))

    if sum(used_a.values()) > availA:
        return False, {}
    remaining_a = availA - sum(used_a.values())

    dual_items.sort(key=lambda entry: entry[0], reverse=True)
    dual_a_used: Dict[str, float] = {}
    for rate, max_useful_a, item, yA, yB in dual_items:
        use_a = min(remaining_a, max_useful_a) if remaining_a > 0 else 0.0
        dual_a_used[item] = use_a
        remaining_a -= use_a

    # Now round every pool-A usage up to an integer pack count, then compute the
    # remaining pool-B need per item from what pool A didn't cover, rounded up too.
    total_a = 0
    for item, need in needed_items.items():
        yA, descA = _item_yield(pack_type_options, pA, item)
        yB, descB = _item_yield(pack_type_options, pB, item)
        a_amount = used_a.get(item, dual_a_used.get(item, 0.0))
        xa = math.ceil(a_amount) if a_amount > 0 else 0
        if yA > 0 and xa > 0:
            allocation[(pA, descA)] = allocation.get((pA, descA), 0) + xa
            total_a += xa
        covered = xa * yA if yA > 0 else 0.0
        remaining_need = max(0.0, need - covered)
        if remaining_need > 0:
            if yB <= 0:
                return False, {}
            xb = math.ceil(remaining_need / yB)
            allocation[(pB, descB)] = allocation.get((pB, descB), 0) + xb

    total_b = sum(count for (ptype, _), count in allocation.items() if ptype == pB)

    if total_a > pack_inventory[pA] or total_b > pack_inventory[pB]:
        # Rare integer-rounding overshoot right at the capacity boundary: shift a
        # unit of usage from the over-budget pool to the other pool item by item
        # until both pools fit, or give up if that's not possible.
        for _ in range(len(needed_items) + 2):
            over_a = total_a - pack_inventory[pA]
            over_b = total_b - pack_inventory[pB]
            if over_a <= 0 and over_b <= 0:
                break
            if over_a > 0:
                shifted = False
                for item in list(needed_items.keys()):
                    yA, descA = _item_yield(pack_type_options, pA, item)
                    yB, descB = _item_yield(pack_type_options, pB, item)
                    key_a = (pA, descA)
                    if yA > 0 and yB > 0 and allocation.get(key_a, 0) > 0:
                        allocation[key_a] -= 1
                        total_a -= 1
                        extra_b = math.ceil(yA / yB)
                        key_b = (pB, descB)
                        allocation[key_b] = allocation.get(key_b, 0) + extra_b
                        total_b += extra_b
                        shifted = True
                        break
                if not shifted:
                    return False, {}
            elif over_b > 0:
                return False, {}
        if total_a > pack_inventory[pA] or total_b > pack_inventory[pB]:
            return False, {}

    allocation = {k: v for k, v in allocation.items() if v > 0}
    return True, allocation


def _build_joint_amulette_schriftsteine_targets(
    schrift_system: PowerSystem,
    amulette_system: PowerSystem,
    curr_schrift_level: int,
    curr_amulette_level: int,
) -> List[Tuple[float, Dict[str, float], Dict[str, "UpgradeSummary"]]]:
    """Amulette's tempo bonus is a percentage of Schriftsteine's total tempo, so the two
    systems can't be optimized independently - the value of an Amulette level depends on
    which Schriftsteine level you end up at, and vice versa. This enumerates every
    (Schriftsteine end level x Amulette end level) pair - a few hundred combinations at
    most, not an explosion - and computes the true combined gain/cost for each, so the
    surrounding beam search can treat "Amulette+Schriftsteine" as a single joint step.
    """

    def schrift_total(level: int) -> float:
        return sum(req.speed_gain for req in schrift_system.levels if req.level <= level)

    def schrift_cost(from_level: int, to_level: int) -> Dict[str, float]:
        cost: Dict[str, float] = {}
        for req in schrift_system.levels:
            if from_level < req.level <= to_level:
                for opt in req.cost_options:  # Schriftsteine only ever has one cost option/level
                    for k, v in opt.items():
                        cost[k] = cost.get(k, 0.0) + v
        return cost

    def amulette_cum_pct(level: int) -> float:
        return sum(req.speed_gain for req in amulette_system.levels if req.level <= level)

    def amulette_cost(from_level: int, to_level: int) -> Dict[str, float]:
        cost: Dict[str, float] = {}
        for req in amulette_system.levels:
            if from_level < req.level <= to_level:
                for opt in req.cost_options:
                    for k, v in opt.items():
                        cost[k] = cost.get(k, 0.0) + v
        return cost

    schrift_end_options = sorted({curr_schrift_level} | {req.level for req in schrift_system.levels if req.level > curr_schrift_level})
    amulette_end_options = sorted({curr_amulette_level} | {req.level for req in amulette_system.levels if req.level > curr_amulette_level})

    base_schrift_total = schrift_total(curr_schrift_level)
    base_amulette_bonus = amulette_cum_pct(curr_amulette_level) / 100.0 * base_schrift_total

    targets: List[Tuple[float, Dict[str, float], Dict[str, UpgradeSummary]]] = [(0.0, {}, {})]

    for schrift_end in schrift_end_options:
        end_schrift_total = schrift_total(schrift_end)
        s_cost = schrift_cost(curr_schrift_level, schrift_end)
        s_gain = end_schrift_total - base_schrift_total

        for amulette_end in amulette_end_options:
            if schrift_end == curr_schrift_level and amulette_end == curr_amulette_level:
                continue

            a_cost = amulette_cost(curr_amulette_level, amulette_end)
            end_amulette_bonus = amulette_cum_pct(amulette_end) / 100.0 * end_schrift_total
            a_gain = end_amulette_bonus - base_amulette_bonus

            combined_cost: Dict[str, float] = dict(s_cost)
            for k, v in a_cost.items():
                combined_cost[k] = combined_cost.get(k, 0.0) + v

            summaries: Dict[str, UpgradeSummary] = {}
            if schrift_end != curr_schrift_level:
                summaries["schriftsteine"] = UpgradeSummary(
                    schrift_system.display_name, curr_schrift_level, schrift_end, s_cost, s_gain
                )
            if amulette_end != curr_amulette_level:
                summaries["amulette"] = UpgradeSummary(
                    amulette_system.display_name, curr_amulette_level, amulette_end, a_cost, a_gain
                )

            targets.append((s_gain + a_gain, combined_cost, summaries))

    return targets


def _build_system_targets(system: PowerSystem, curr_lvl: int) -> List[Tuple[float, Dict[str, float], "UpgradeSummary"]]:
    """Build (gain, cost, summary) targets for every level the given system could be
    upgraded to from curr_lvl, including every intermediate stopping point.

    For a level with several *alternative* cost options (e.g. Geheimrollen: pay with
    scroll fragments OR bottles of truth), the speed_gain for reaching a given end level
    is always the same regardless of which alternatives were chosen along the way - only
    the resulting cost vector differs. So instead of recursively branching into every
    combination of alternatives across every level (which is exponential: 2^18 for an
    18-level system with 2 options each), this keeps only the Pareto-frontier of
    cost vectors after each level (dropping any vector that uses at least as much of
    everything as another). That frontier grows at most linearly with the number of
    levels processed, since each level can only add one new "extreme" trade-off point.
    """
    remaining_levels = [req for req in system.levels if req.level > curr_lvl]
    targets: List[Tuple[float, Dict[str, float], UpgradeSummary]] = [(0.0, {}, None)]
    if not remaining_levels:
        return targets

    local_items = sorted({item for req in remaining_levels for opt in req.cost_options for item in opt})
    n_local = len(local_items)

    def vec_key(cost: Dict[str, float]) -> Tuple[float, ...]:
        return tuple(cost.get(item, 0.0) for item in local_items)

    def vec_to_dict(vec: Tuple[float, ...]) -> Dict[str, float]:
        return {local_items[i]: vec[i] for i in range(n_local) if vec[i] != 0}

    frontier = {vec_key({})}
    cumulative_gain = 0.0

    for req in remaining_levels:
        cumulative_gain += req.speed_gain
        candidate_vecs = set()
        for vec in frontier:
            base = vec_to_dict(vec)
            for opt in req.cost_options:
                new_cost = dict(base)
                for k, v in opt.items():
                    new_cost[k] = new_cost.get(k, 0.0) + v
                candidate_vecs.add(vec_key(new_cost))

        # Keep only the Pareto-minimal cost vectors (no vector that uses at least as
        # much of every item as another survives).
        candidates = list(candidate_vecs)
        pareto = []
        for v in candidates:
            dominated = False
            for other in candidates:
                if other == v:
                    continue
                if all(a <= b for a, b in zip(other, v)) and any(a < b for a, b in zip(other, v)):
                    dominated = True
                    break
            if not dominated:
                pareto.append(v)
        frontier = set(pareto)

        for vec in frontier:
            cost_dict = vec_to_dict(vec)
            summary = UpgradeSummary(system.display_name, curr_lvl, req.level, cost_dict, cumulative_gain)
            targets.append((cumulative_gain, cost_dict, summary))

    return targets


def optimize_pack_allocation(
    pack_inventory: Dict[str, int],
    pack_type_options: Dict[str, List[PackOption]],
    progress_callback=None
) -> Tuple[Dict[Tuple[str, str], int], float, Dict[str, UpgradeSummary]]:
    print("Starting optimization...")
    item_types = _get_relevant_item_types()
    if not item_types:
        return {}, 0.0, {}
        
    initial_items = tuple(0.0 for _ in item_types)
    states = {initial_items: (0.0, {})}
    memo_satisfiable = {}
    
    total_packs = sum(pack_inventory.values())
    max_yields = []
    for item in item_types:
        y = 0
        for ptype in pack_inventory:
            for opt in pack_type_options.get(ptype, []):
                if opt.item_type == item:
                    y = max(y, opt.item_count)
        max_yields.append(y)

    # Amulette and Schriftsteine are handled together as one joint step (see
    # _build_joint_amulette_schriftsteine_targets) instead of independently, since
    # Amulette's tempo bonus is a percentage of Schriftsteine's total tempo.
    schrift_system = next((s for s in power_systems if s.name == "schriftsteine"), None)
    amulette_system = next((s for s in power_systems if s.name == "amulette"), None)
    joint_pair_active = schrift_system is not None and amulette_system is not None

    processing_list: List = []
    joint_inserted = False
    for s in power_systems:
        if s.name in ("schriftsteine", "amulette"):
            if joint_pair_active:
                if not joint_inserted:
                    processing_list.append("__joint_amulette_schriftsteine__")
                    joint_inserted = True
            else:
                processing_list.append(s)
            continue
        processing_list.append(s)

    for system in processing_list:
        is_joint = system == "__joint_amulette_schriftsteine__"
        display_name = "Amulette + Schriftsteine (kombiniert)" if is_joint else system.display_name

        if progress_callback:
            progress_callback(f"Processing {display_name}... current states: {len(states)}")
        print(f"Processing {display_name}... current states: {len(states)}")

        if is_joint:
            curr_schrift = current_levels.get("schriftsteine", 0)
            curr_amulette = current_levels.get("amulette", 0)
            targets = _build_joint_amulette_schriftsteine_targets(
                schrift_system, amulette_system, curr_schrift, curr_amulette
            )
        else:
            curr_lvl = current_levels.get(system.name, 0)
            targets = _build_system_targets(system, curr_lvl)

        print(f"  Targets generated: {len(targets)}")
        
        new_states = {}
        for items_tuple, (tempo, summaries) in states.items():
            for target_gain, target_cost, target_summary in targets:
                new_items = list(items_tuple)
                for k, v in target_cost.items():
                    idx = item_types.index(k)
                    new_items[idx] += v
                new_items_tuple = tuple(new_items)
                
                # Fast pre-filter
                min_packs = 0.0
                impossible = False
                for i, val in enumerate(new_items_tuple):
                    if val > 0:
                        if max_yields[i] == 0:
                            impossible = True
                            break
                        min_packs += val / max_yields[i]
                if impossible or min_packs > total_packs:
                    continue
                
                if new_items_tuple not in memo_satisfiable:
                    items_needed_dict = {item_types[i]: val for i, val in enumerate(new_items_tuple) if val > 0}
                    memo_satisfiable[new_items_tuple] = _check_feasible_fast(items_needed_dict, pack_inventory, pack_type_options)
                
                is_sat = memo_satisfiable[new_items_tuple]
                
                if is_sat:
                    new_tempo = tempo + target_gain
                    if new_items_tuple not in new_states or new_tempo > new_states[new_items_tuple][0]:
                        new_summaries = dict(summaries)
                        if target_summary:
                            if isinstance(target_summary, dict):
                                new_summaries.update(target_summary)
                            else:
                                new_summaries[system.name] = target_summary
                        new_states[new_items_tuple] = (new_tempo, new_summaries)
                        
        print(f"  New states after combinations: {len(new_states)}")
        pruned_states = {}
        sorted_items = sorted(new_states.keys(), key=lambda k: new_states[k][0], reverse=True)
        for items_tuple in sorted_items:
            tempo = new_states[items_tuple][0]
            is_dominated = False
            for p_items in pruned_states.keys():
                p_tempo = pruned_states[p_items][0]
                if p_tempo >= tempo:
                    if all(p <= i for p, i in zip(p_items, items_tuple)):
                        is_dominated = True
                        break
            if not is_dominated:
                pruned_states[items_tuple] = new_states[items_tuple]
                
            if len(pruned_states) > 500: # Reduced beam size for speed
                break
                
        states = pruned_states
        print(f"  States after pruning: {len(states)}")

    if not states:
        return {}, 0.0, {}
        
    best_items = max(states.keys(), key=lambda k: states[k][0])
    best_tempo, best_summaries = states[best_items]
    
    best_items_needed = {item_types[i]: val for i, val in enumerate(best_items) if val > 0}
    is_sat, best_alloc = _greedy_pack_allocation(best_items_needed, pack_inventory, pack_type_options)
    if not is_sat:
        # Should not happen (best_items was already confirmed feasible by the fast
        # relaxation check above) - fail safe rather than crash.
        best_alloc = {}
    
    return best_alloc, best_tempo, best_summaries


def format_allocation_summary(
    allocation: Dict[Tuple[str, str], int],
    summaries: Dict[str, UpgradeSummary],
    total_speed_gain: float,
    title: str,
    total_packs: int,
) -> str:
    lines: List[str] = []
    lines.append(title)
    lines.append("=" * len(title))
    lines.append(f"Total packs available: {total_packs}")
    lines.append(f"Total estimated speed gain: {total_speed_gain:.1f}")
    lines.append("")
    if not allocation:
        lines.append("No positive tempo allocation was found for the available pack configuration.")
        return "\n".join(lines)

    lines.append("Pack selections:")
    for (pack_type, description), count in sorted(allocation.items()):
        lines.append(f"- {count} x {description} ({pack_type})")
    lines.append("")
    lines.append("Selected system upgrades:")
    for summary in summaries.values():
        lines.append(
            f"- {summary.system_name}: Level {summary.start_level} -> {summary.end_level}, "
            f"speed gain {summary.speed_gained:.1f}"
        )
        for item_type, used in summary.items_used.items():
            lines.append(f"   used {used:g} x {item_type}")
    return "\n".join(lines)


def _load_user_settings() -> Dict:
    if not USER_SETTINGS_PATH.exists():
        return {"active_profile": "Default", "profiles": {"Default": {"levels": {}, "pack_inventory": {}}}}
    try:
        with USER_SETTINGS_PATH.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        if "profiles" not in data:
            return {
                "active_profile": "Default",
                "profiles": {
                    "Default": {
                        "levels": {key: int(value) for key, value in data.get("levels", {}).items()},
                        "pack_inventory": {key: int(value) for key, value in data.get("pack_inventory", {}).items()},
                    }
                }
            }
        return data
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        return {"active_profile": "Default", "profiles": {"Default": {"levels": {}, "pack_inventory": {}}}}

def _save_user_settings(settings_data: Dict) -> None:
    try:
        with USER_SETTINGS_PATH.open("w", encoding="utf-8") as handle:
            json.dump(settings_data, handle, indent=2, ensure_ascii=False)
    except OSError:
        pass


def _show_error(message: str) -> None:
    if messagebox is not None:
        messagebox.showerror("Input error", message)
    else:
        print(f"ERROR: {message}")


def _build_gui(initial_pack_inventory: Dict[str, int], pack_type_options: Dict[str, List[PackOption]]) -> None:
    if tk is None or scrolledtext is None:
        print("Tkinter is not available. Please run the script with command-line arguments instead.")
        return

    root = tk.Tk()
    root.title("Naruto Online Tempo Pack Optimizer")
    root.geometry("950x800")

    settings_data = _load_user_settings()
    active_profile = tk.StringVar(value=settings_data.get("active_profile", "Default"))
    profiles = settings_data.get("profiles", {"Default": {"levels": {}, "pack_inventory": {}}})

    header = tk.Label(root, text="Naruto Online Tempo Pack Optimizer", font=("Segoe UI", 14, "bold"))
    header.pack(pady=10)
    
    # Profile Selection Frame
    profile_frame = tk.Frame(root)
    profile_frame.pack(fill=tk.X, padx=10, pady=5)
    tk.Label(profile_frame, text="Profile:").pack(side=tk.LEFT, padx=5)
    
    profile_cb = ttk.Combobox(profile_frame, textvariable=active_profile, state="readonly", values=list(profiles.keys()))
    profile_cb.pack(side=tk.LEFT, padx=5)
    
    current_level_vars: Dict[str, tk.StringVar] = {}
    pack_vars: Dict[str, tk.StringVar] = {}

    def _collect_gui_settings() -> Tuple[Dict[str, int], Dict[str, int]]:
        def _parse_int_value(value: str, field_name: str) -> int:
            value = str(value).strip()
            if value == "":
                return 0
            try:
                parsed = int(value)
                if parsed < 0: raise ValueError
                return parsed
            except ValueError:
                _show_error(f"Please enter a valid non-negative integer for {field_name}.")
                raise

        gui_current_levels = {
            system_name: _parse_int_value(var.get(), system_name)
            for system_name, var in current_level_vars.items()
        }
        gui_pack_inventory = {
            pack_type: _parse_int_value(var.get(), pack_type)
            for pack_type, var in pack_vars.items()
        }
        return gui_current_levels, gui_pack_inventory

    def _persist_gui_settings() -> None:
        try:
            levels, packs = _collect_gui_settings()
            prof_name = active_profile.get()
            profiles[prof_name] = {"levels": levels, "pack_inventory": packs}
            settings_data["profiles"] = profiles
            settings_data["active_profile"] = prof_name
            _save_user_settings(settings_data)
        except ValueError:
            pass

    def _on_profile_change(*args):
        _persist_gui_settings() # Save current before switching
        prof = active_profile.get()
        p_data = profiles.get(prof, {"levels": {}, "pack_inventory": {}})
        for system in power_systems:
            current_level_vars[system.name].set(str(p_data.get("levels", {}).get(system.name, 0)))
        for ptype in initial_pack_inventory.keys():
            pack_vars[ptype].set(str(p_data.get("pack_inventory", {}).get(ptype, 0)))

    profile_cb.bind("<<ComboboxSelected>>", _on_profile_change)
    
    def _new_profile():
        _persist_gui_settings()
        name = simpledialog.askstring("New Profile", "Enter new profile name:")
        if name and name not in profiles:
            profiles[name] = {"levels": {}, "pack_inventory": {}}
            profile_cb["values"] = list(profiles.keys())
            active_profile.set(name)
            _on_profile_change()
    
    tk.Button(profile_frame, text="New Profile", command=_new_profile).pack(side=tk.LEFT, padx=5)

    form_frame = tk.Frame(root)
    form_frame.pack(fill=tk.BOTH, expand=False, padx=10, pady=5)

    row = 0
    tk.Label(form_frame, text="Current Tempo System Levels:", font=("Segoe UI", 11, "bold")).grid(row=row, column=0, columnspan=2, sticky="w", pady=(0, 5))
    row += 1
    
    prof_data = profiles.get(active_profile.get(), {"levels": {}, "pack_inventory": {}})
    for system in power_systems:
        tk.Label(form_frame, text=f"{system.display_name}:", anchor="w", width=28).grid(row=row, column=0, sticky="w", padx=2, pady=2)
        var = tk.StringVar(value=str(prof_data.get("levels", {}).get(system.name, 0)))
        current_level_vars[system.name] = var
        entry = tk.Entry(form_frame, textvariable=var, width=10)
        entry.grid(row=row, column=1, sticky="w", padx=2, pady=2)
        row += 1

    pack_frame = tk.Frame(root)
    pack_frame.pack(fill=tk.BOTH, expand=False, padx=10, pady=10)
    tk.Label(pack_frame, text="Pack inventory:", font=("Segoe UI", 11, "bold")).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 5))
    pack_row = 1
    for pack_type in sorted(initial_pack_inventory):
        tk.Label(pack_frame, text=f"{pack_type}:", anchor="w", width=28).grid(row=pack_row, column=0, sticky="w", padx=2, pady=2)
        var = tk.StringVar(value=str(prof_data.get("pack_inventory", {}).get(pack_type, 0)))
        pack_vars[pack_type] = var
        entry = tk.Entry(pack_frame, textvariable=var, width=10)
        entry.grid(row=pack_row, column=1, sticky="w", padx=2, pady=2)
        pack_row += 1

    button_frame = tk.Frame(root)
    button_frame.pack(fill=tk.X, padx=10, pady=5)
    
    progress_bar = ttk.Progressbar(root, orient="horizontal", mode="indeterminate")
    
    output_box = scrolledtext.ScrolledText(root, width=110, height=18, wrap=tk.WORD)
    output_box.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 5))
    
    export_frame = tk.Frame(root)
    export_frame.pack(fill=tk.X, padx=10, pady=5)
    
    def _export_md():
        f = filedialog.asksaveasfilename(defaultextension=".md", filetypes=[("Markdown files", "*.md"), ("All files", "*.*")])
        if f:
            with open(f, "w", encoding="utf-8") as out:
                out.write(output_box.get("1.0", tk.END))
    
    def _export_txt():
        f = filedialog.asksaveasfilename(defaultextension=".txt", filetypes=[("Text files", "*.txt"), ("All files", "*.*")])
        if f:
            with open(f, "w", encoding="utf-8") as out:
                out.write(output_box.get("1.0", tk.END))
                
    btn_exp_md = tk.Button(export_frame, text="Export as Markdown", command=_export_md, state=tk.DISABLED)
    btn_exp_md.pack(side=tk.RIGHT, padx=5)
    btn_exp_txt = tk.Button(export_frame, text="Export as TXT", command=_export_txt, state=tk.DISABLED)
    btn_exp_txt.pack(side=tk.RIGHT, padx=5)

    status_label = tk.Label(root, text="Ready", anchor="w")
    status_label.pack(fill=tk.X, padx=10, pady=(0, 5))

    def _show_results(
        gui_pack_inventory: Dict[str, int],
        optimal_allocation: Dict[Tuple[str, str], int],
        optimal_gain: float,
        optimal_summaries: Dict[str, UpgradeSummary],
    ) -> None:
        total_packs = sum(gui_pack_inventory.values())
        output_box.delete("1.0", tk.END)
        output_box.insert(
            tk.END,
            format_allocation_summary(
                optimal_allocation, optimal_summaries, optimal_gain,
                "Optimal Pack Allocation", total_packs,
            ),
        )
        output_box.insert(tk.END, "\n\nNote: The optimizer uses loaded tempo data and the selectable tempo-relevant pack choices.")
        status_label.config(text="Completed")
        optimize_button.config(state=tk.NORMAL)
        progress_bar.pack_forget()
        progress_bar.stop()
        btn_exp_md.config(state=tk.NORMAL)
        btn_exp_txt.config(state=tk.NORMAL)

    def _run_optimization() -> None:
        global current_levels
        status_label.config(text="Running optimization...")
        optimize_button.config(state=tk.DISABLED)
        btn_exp_md.config(state=tk.DISABLED)
        btn_exp_txt.config(state=tk.DISABLED)
        
        try:
            gui_current_levels, gui_pack_inventory = _collect_gui_settings()
        except ValueError:
            status_label.config(text="Please fix invalid input values.")
            optimize_button.config(state=tk.NORMAL)
            return

        _persist_gui_settings()

        if not any(count > 0 for count in gui_pack_inventory.values()):
            output_box.delete("1.0", tk.END)
            output_box.insert(tk.END, "No packs available. Please enter the number of Kampfkraft packs and click Optimize.\n")
            status_label.config(text="Ready")
            optimize_button.config(state=tk.NORMAL)
            return

        current_levels = gui_current_levels
        total_packs = sum(gui_pack_inventory.values())

        progress_bar.pack(fill=tk.X, padx=10, pady=5, before=output_box)
        progress_bar.start(15)

        def worker() -> None:
            def update_progress(msg: str):
                root.after(0, lambda: status_label.config(text=msg))
                
            try:
                optimal_allocation, optimal_gain, optimal_summaries = optimize_pack_allocation(
                    gui_pack_inventory, pack_type_options, progress_callback=update_progress
                )
            except Exception as exc:
                def show_error() -> None:
                    output_box.delete("1.0", tk.END)
                    output_box.insert(tk.END, f"An unexpected error occurred during optimization:\n{exc}\n")
                    if messagebox is not None:
                        messagebox.showerror("Optimization error", str(exc))
                    status_label.config(text="Error")
                    optimize_button.config(state=tk.NORMAL)
                    progress_bar.pack_forget()
                    progress_bar.stop()

                root.after(0, show_error)
                return

            root.after(
                0,
                lambda: _show_results(
                    gui_pack_inventory,
                    optimal_allocation,
                    optimal_gain,
                    optimal_summaries,
                ),
            )

        threading.Thread(target=worker, daemon=True).start()

    optimize_button = tk.Button(button_frame, text="Optimize", command=_run_optimization, width=20)
    optimize_button.pack(side=tk.LEFT, padx=2)

    help_text = (
        "Enter your current system levels and available pack counts, then click Optimize.\n"
        "Leave a field empty to use 0. The optimizer will use the tempo data loaded from the provided CSV files."
    )
    help_label = tk.Label(button_frame, text=help_text, justify=tk.LEFT, wraplength=640)
    help_label.pack(side=tk.LEFT, padx=10)

    def _on_close() -> None:
        _persist_gui_settings()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", _on_close)
    root.mainloop()

def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Optimize Naruto Online tempo pack selection for available Kampfkraft packs."
    )
    parser.add_argument(
        "--kraft1",
        type=int,
        default=None,
        help="Number of Kampfkraft Paket available",
    )
    parser.add_argument(
        "--kraft2",
        type=int,
        default=None,
        help="Number of Kampfkraft Paket 2 available",
    )
    parser.add_argument(
        "--gui",
        action="store_true",
        help="Open an interactive GUI for entering current levels and pack counts",
    )
    parser.add_argument(
        "--use-mysql",
        action="store_true",
        help="Load tempo system data from MySQL instead of dbtempo.sql / local CSV files",
    )
    parser.add_argument(
        "--use-csv",
        action="store_true",
        help="Load tempo system data from the local CSV files instead of dbtempo.sql",
    )
    parser.add_argument(
        "--db",
        type=str,
        default=str(DEFAULT_SQLITE_DUMP_PATH),
        help="Path to the dbtempo.sql dump to load tempo/pack data from (default: dbtempo.sql next to this script)",
    )
    parser.add_argument("--mysql-host", type=str, default="localhost", help="MySQL host")
    parser.add_argument("--mysql-port", type=int, default=3306, help="MySQL port")
    parser.add_argument("--mysql-user", type=str, default="root", help="MySQL user")
    parser.add_argument("--mysql-password", type=str, default="", help="MySQL password")
    parser.add_argument("--mysql-database", type=str, default="tempo_data", help="MySQL database name")
    return parser.parse_args()


def main() -> None:
    global power_systems, raw_power_systems, current_levels
    args = parse_args()

    mysql_config = {
        "host": args.mysql_host,
        "port": args.mysql_port,
        "user": args.mysql_user,
        "password": args.mysql_password,
        "database": args.mysql_database,
    }

    pack_type_options = power_pack_type_options

    if args.use_mysql:
        try:
            power_systems = _build_power_systems_from_mysql(mysql_config)
        except Exception as exc:
            print(f"Error loading tempo data from MySQL: {exc}")
            return
    elif args.use_csv:
        power_systems = _build_power_systems()
    else:
        db_path = Path(args.db)
        try:
            power_systems, loaded_pack_type_options = _load_from_sqlite(db_path)
        except Exception as exc:
            print(f"Error loading tempo data from {db_path}: {exc}")
            return
        if loaded_pack_type_options:
            pack_type_options = loaded_pack_type_options

    if not power_systems:
        print("No tempo system data with both level and cost information could be loaded. Aborting.")
        return

    raw_power_systems = power_systems

    # Load saved profile (levels + pack inventory) so the CLI path behaves the
    # same as the GUI instead of silently using all-zero levels/inventory.
    settings_data = _load_user_settings()
    profiles = settings_data.get("profiles", {})
    active_profile_name = settings_data.get("active_profile", "Default")
    profile_data = profiles.get(active_profile_name, {})

    profile_levels = {k: int(v) for k, v in profile_data.get("levels", {}).items()}
    if profile_levels:
        current_levels = {**current_levels, **profile_levels}

    pack_inventory = dict(power_pack_inventory)
    profile_packs = {k: int(v) for k, v in profile_data.get("pack_inventory", {}).items()}
    if profile_packs:
        pack_inventory.update(profile_packs)
    for ptype in pack_type_options:
        pack_inventory.setdefault(ptype, 0)

    if args.kraft1 is not None:
        pack_inventory["Kampfkraft Paket"] = args.kraft1
    if args.kraft2 is not None:
        pack_inventory["Kampfkraft Paket 2"] = args.kraft2

    if not pack_inventory:
        pack_inventory = {"Kampfkraft Paket": 0, "Kampfkraft Paket 2": 0}

    if args.gui or (args.kraft1 is None and args.kraft2 is None):
        _build_gui(pack_inventory, pack_type_options)
        return

    print("Power Pack Optimization for Naruto Online Tempo Systems")
    print("=" * 55)
    print("Current tempo system levels:")
    for system in power_systems:
        print(f"  - {system.display_name}: Level {current_levels.get(system.name, 0)}")
    print("")
    print("Pack inventory:")
    for pack_type, count in pack_inventory.items():
        print(f"  - {pack_type}: {count}")
    print("")

    total_packs = sum(pack_inventory.values())

    optimal_allocation, optimal_gain, optimal_summaries = optimize_pack_allocation(
        pack_inventory, pack_type_options
    )
    print(format_allocation_summary(optimal_allocation, optimal_summaries, optimal_gain, "Optimal Pack Allocation", total_packs))
    print("")
    print("Note: The optimal allocation searches pack choices across available pack types and tempo-relevant items.")


if __name__ == "__main__":
    main()