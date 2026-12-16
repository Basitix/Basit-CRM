#!/usr/bin/env python3
"""Idempotent importer for normalized Basit CRM real-estate datasets (MM Properties).

Pipeline:
  1. Sync sub-inventories from `inventories_schema.json` and verify HQ Inventory (`AAA`).
  2. Sync custom field definitions from `custom_fields_schema.json` into `custom_field_definitions`.
  3. Validate & upsert properties from `cleaned_properties.csv` into `central_properties`,
     allocate/preserve canonical IDs (`A001-AAA-XXXXXX`), sync `PropertyAccess` for published rows,
     and sync `InventoryEntry` links for each sub-inventory.

Usage:
  python3 scripts/import_basit_properties.py
  python3 scripts/import_basit_properties.py --bundle-dir basit_crm_import_bundle
  python3 scripts/import_basit_properties.py --dry-run
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
import re
import sys
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

# Ensure repository root is importable when invoked as `python3 scripts/import_basit_properties.py`
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from sqlalchemy import func  # noqa: E402

from app import create_app  # noqa: E402
from app import leads as leads_svc  # noqa: E402
from app import properties as props_svc  # noqa: E402
from app import services  # noqa: E402
from app import versioning  # noqa: E402
from app.extensions import db  # noqa: E402
from app.models import (  # noqa: E402
    ApplicationSetting,
    CentralProperty,
    CustomFieldDefinition,
    IdCounter,
    Inventory,
    InventoryEntry,
    PropertyAccess,
    UserAccount,
    utcnow,
)
from app.search_feasibility import InventoryStatsService  # noqa: E402

LEGACY_MAP_SETTING_KEY = "mm_properties_legacy_id_map"
HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
TRUE_STRINGS = {"true", "1", "yes", "y", "نعم"}
FALSE_STRINGS = {"false", "0", "no", "n", "لا"}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
log = logging.getLogger("import_basit_properties")


@dataclass
class ImportSummary:
    hq_verified: bool = False
    inventories_created: int = 0
    inventories_verified: int = 0
    custom_fields_created: int = 0
    custom_fields_verified: int = 0
    properties_inserted: int = 0
    properties_updated: int = 0
    properties_unchanged: int = 0
    status_counts: dict[str, int] = field(default_factory=lambda: {"published": 0, "draft": 0, "unpublished": 0})
    inventory_entries_created: int = 0
    inventory_entries_reactivated: int = 0
    inventory_entries_verified: int = 0
    inventory_entries_removed: int = 0
    location_warnings: int = 0
    warnings: list[str] = field(default_factory=list)
    skipped_rows: list[tuple[str, str]] = field(default_factory=list)

    def warn(self, msg: str) -> None:
        self.warnings.append(msg)
        log.warning(msg)


def resolve_bundle_dir(explicit_dir: str | None) -> Path:
    if explicit_dir:
        candidate = Path(explicit_dir).resolve()
        if not (candidate / "cleaned_properties.csv").is_file():
            raise FileNotFoundError(f"cleaned_properties.csv not found in {candidate}")
        return candidate
    for candidate in (REPO_ROOT / "basit_crm_import_bundle", REPO_ROOT):
        if (candidate / "cleaned_properties.csv").is_file():
            return candidate
    raise FileNotFoundError(
        "Could not locate cleaned_properties.csv in basit_crm_import_bundle/ or workspace root."
    )


def load_egypt_locations(locations_path: Path) -> dict[str, dict[str, set[str]]]:
    """Load egypt-locations.json into {governorate_en: {district_en: set(area_en)}}."""
    raw = json.loads(locations_path.read_text(encoding="utf-8"))
    catalog: dict[str, dict[str, set[str]]] = {}
    for gov in raw.get("governorates", []):
        gov_en = str(gov.get("en") or "").strip()
        if not gov_en:
            continue
        dist_map = catalog.setdefault(gov_en, {})
        for dist in gov.get("districts", []):
            dist_en = str(dist.get("en") or "").strip()
            if not dist_en:
                continue
            area_set = dist_map.setdefault(dist_en, set())
            for area in dist.get("areas", []):
                area_en = str(area.get("en") or "").strip()
                if area_en:
                    area_set.add(area_en)
    return catalog


def parse_bool(raw: Any, field_name: str, *, default: bool | None = None) -> bool | None:
    if raw is None:
        return default
    if isinstance(raw, bool):
        return raw
    s = str(raw).strip().lower()
    if s == "":
        return default
    if s in TRUE_STRINGS:
        return True
    if s in FALSE_STRINGS:
        return False
    raise ValueError(f"Invalid boolean value for {field_name}: {raw!r}")


def parse_facebook_urls(raw: str) -> list[str]:
    text_val = (raw or "").strip()
    if not text_val:
        return []
    items: list[str]
    if text_val.startswith("["):
        parsed = json.loads(text_val)
        if not isinstance(parsed, list):
            raise ValueError("facebook_urls JSON must be a list")
        items = [str(u).strip() for u in parsed if str(u or "").strip()]
    else:
        items = [part.strip() for part in re.split(r"[|\n,]+", text_val) if part.strip()]
    normalized: list[str] = []
    for url in items:
        norm = leads_svc.normalize_facebook_url(url)
        if norm is None:
            raise ValueError(f"Invalid Facebook URL: {url!r}")
        normalized.append(norm)
    return sorted(set(normalized))


def parse_custom_value(raw: str, field_def: CustomFieldDefinition) -> Any:
    """Cast a CSV string into the native Python value expected by Basit CRM custom fields."""
    text_val = (raw or "").strip()
    if text_val == "":
        return None
    dtype = field_def.data_type
    if dtype == "boolean":
        return parse_bool(text_val, field_def.key)
    if dtype in ("number", "currency"):
        try:
            dec = Decimal(text_val)
        except InvalidOperation as exc:
            raise ValueError(f"Invalid numeric value for {field_def.key}: {text_val!r}") from exc
        if not dec.is_finite():
            raise ValueError(f"Non-finite number for {field_def.key}: {text_val!r}")
        return int(dec) if dec == dec.to_integral_value() else float(dec)
    if dtype == "multiselect":
        parts = [p.strip() for p in text_val.split("|") if p.strip()]
        return parts or None
    return text_val


def ensure_hq_inventory_ready(summary: ImportSummary) -> None:
    """Verify the central HQ Inventory (`AAA`) allocator is present and ready.

    In Basit CRM, HQ Inventory (`AAA`) is backed directly by `central_properties`,
    `custom_field_definitions(scope='AAA')`, and `id_counters(scope='prop:AAA')`.
    The `inventories` table explicitly reserves `AAA` via `ck_inventory_code`.
    """
    counter = db.session.get(IdCounter, f"prop:{props_svc.CENTRAL}")
    if counter is None:
        max_existing = 0
        for (code,) in db.session.query(CentralProperty.code).all():
            if code and "-" in code:
                tail = code.rsplit("-", 1)[-1]
                if tail.isdigit():
                    max_existing = max(max_existing, int(tail))
        counter = IdCounter(scope=f"prop:{props_svc.CENTRAL}", last_value=max_existing)
        db.session.add(counter)
        db.session.flush()
    summary.hq_verified = True


def sync_inventories(
    owner: UserAccount,
    schema_path: Path,
    summary: ImportSummary,
) -> dict[str, Inventory]:
    """Step 1: Idempotently sync sub-inventories from inventories_schema.json."""
    items = json.loads(schema_path.read_text(encoding="utf-8"))
    if not isinstance(items, list):
        raise ValueError("inventories_schema.json must contain a JSON array.")

    ensure_hq_inventory_ready(summary)
    by_name: dict[str, Inventory] = {}
    seen_names: set[str] = set()

    for idx, item in enumerate(items, start=1):
        name = str(item.get("name") or "").strip()
        color_raw = str(item.get("color") or props_svc.DEFAULT_INV_COLOR).strip()
        if not name or len(name) > 80:
            raise ValueError(f"Invalid inventory name at index {idx}: {name!r}")
        if not HEX_COLOR_RE.fullmatch(color_raw):
            raise ValueError(f"Invalid hex color for inventory {name!r}: {color_raw!r}")
        color = color_raw.lower()
        if name in seen_names:
            summary.warn(f"Duplicate inventory name in inventories_schema.json: {name!r} (skipping duplicate entry)")
            continue
        seen_names.add(name)

        existing = (
            Inventory.query.filter(Inventory.name == name, Inventory.deleted_at.is_(None))
            .order_by(Inventory.id.asc())
            .first()
        )
        if existing:
            changed: dict[str, Any] = {}
            if (existing.color or "").lower() != color:
                changed["color"] = {"from": existing.color, "to": color}
                existing.color = color
            if existing.status != "active":
                changed["status"] = {"from": existing.status, "to": "active"}
                existing.status = "active"
            if changed:
                versioning.bump_and_log("inventory", existing, owner, changed, entity_id=existing.code)
            summary.inventories_verified += 1
            by_name[name] = existing
        else:
            inv = Inventory(
                code=props_svc.new_inventory_code(),
                name=name,
                account_id=owner.id,
                status="active",
                color=color,
                version=1,
                updated_by=owner.account_code,
            )
            db.session.add(inv)
            db.session.flush()
            versioning.bump_and_log(
                "inventory",
                inv,
                owner,
                {"_action": "create", "name": inv.name, "color": inv.color},
                entity_id=inv.code,
                bump=False,
            )
            summary.inventories_created += 1
            by_name[name] = inv

    return by_name


def sync_custom_fields(
    schema_path: Path,
    summary: ImportSummary,
) -> tuple[dict[str, CustomFieldDefinition], list[CustomFieldDefinition]]:
    """Step 2: Idempotently register/upsert all custom field definitions for HQ (`AAA`)."""
    items = json.loads(schema_path.read_text(encoding="utf-8"))
    if not isinstance(items, list):
        raise ValueError("custom_fields_schema.json must contain a JSON array.")

    by_column: dict[str, CustomFieldDefinition] = {}
    defs_list: list[CustomFieldDefinition] = []

    for pos, entry in enumerate(items, start=1):
        col = str(entry.get("column") or "").strip()
        if not col.startswith("custom__"):
            raise ValueError(f"Expected column starting with 'custom__', got {col!r}")
        key = col.removeprefix("custom__").strip()
        label = str(entry.get("label") or "").strip()
        dtype = str(entry.get("data_type") or "").strip()
        required = bool(entry.get("required", False))
        private = bool(entry.get("private", False))
        raw_opts = entry.get("options") or []
        options = [str(o).strip() for o in raw_opts if str(o or "").strip()]

        if not key or len(key) > 20:
            raise ValueError(f"Custom field key {key!r} exceeds 20-character DB limit.")
        if not label or len(label) > 60:
            raise ValueError(f"Custom field label {label!r} exceeds 60-character DB limit.")
        if dtype not in props_svc.FIELD_TYPES:
            raise ValueError(f"Unsupported custom field data_type {dtype!r} for {key!r}.")
        if dtype in ("select", "multiselect") and not options:
            raise ValueError(f"Choice custom field {key!r} must define at least one option.")

        fdef = CustomFieldDefinition.query.filter_by(key=key).first()
        if fdef is None:
            fdef = CustomFieldDefinition.query.filter(
                func.lower(CustomFieldDefinition.label) == label.lower(),
                CustomFieldDefinition.scope == props_svc.CENTRAL,
            ).first()

        if fdef is None:
            fdef = CustomFieldDefinition(
                key=key,
                label=label,
                data_type=dtype,
                required=required,
                private=private,
                scope=props_svc.CENTRAL,
                position=pos,
                options=options if dtype in ("select", "multiselect") else [],
                validation={},
                active=True,
            )
            db.session.add(fdef)
            db.session.flush()
            summary.custom_fields_created += 1
        else:
            if fdef.data_type != dtype:
                raise ValueError(
                    f"Existing custom field {fdef.key!r} has incompatible data_type {fdef.data_type!r} != {dtype!r}"
                )
            fdef.label = label
            fdef.required = required
            fdef.private = private
            fdef.scope = props_svc.CENTRAL
            fdef.position = pos
            fdef.options = options if dtype in ("select", "multiselect") else []
            fdef.active = True
            summary.custom_fields_verified += 1

        by_column[col] = fdef
        defs_list.append(fdef)

    return by_column, defs_list


def verify_location(
    legacy_id: str,
    city: str,
    district: str,
    area: str,
    location_catalog: dict[str, dict[str, set[str]]],
    summary: ImportSummary,
) -> None:
    if not city:
        summary.location_warnings += 1
        summary.warn(f"[{legacy_id}] Missing city/governorate.")
        return
    gov_districts = location_catalog.get(city)
    if gov_districts is None:
        summary.location_warnings += 1
        summary.warn(f"[{legacy_id}] City {city!r} not found in egypt-locations.json.")
        return
    if district:
        dist_areas = gov_districts.get(district)
        if dist_areas is None:
            summary.location_warnings += 1
            summary.warn(f"[{legacy_id}] District {district!r} not found under {city!r} in egypt-locations.json.")
            return
        if area and area not in dist_areas:
            summary.location_warnings += 1
            summary.warn(
                f"[{legacy_id}] Area {area!r} not found under {city!r} -> {district!r} in egypt-locations.json."
            )
    elif area:
        summary.location_warnings += 1
        summary.warn(f"[{legacy_id}] Area {area!r} specified without address_district.")


def sync_property_access(prop: CentralProperty, active_agents: list[UserAccount]) -> None:
    """Grant active agents read access for published properties; clear access for drafts."""
    existing = {row.account_id: row for row in PropertyAccess.query.filter_by(property_id=prop.id).all()}
    if prop.status == "published":
        active_ids = {a.id for a in active_agents}
        for agent in active_agents:
            if agent.id not in existing:
                db.session.add(PropertyAccess(property_id=prop.id, account_id=agent.id, editable_fields=[]))
        for aid, row in existing.items():
            if aid not in active_ids:
                db.session.delete(row)
    else:
        for row in existing.values():
            db.session.delete(row)


def sync_property_inventory_links(
    owner: UserAccount,
    prop: CentralProperty,
    raw_inventories: str,
    invs_by_name: dict[str, Inventory],
    legacy_id: str,
    summary: ImportSummary,
) -> None:
    """Idempotently link a CentralProperty to its sub-inventories via InventoryEntry."""
    desired_invs: list[Inventory] = []
    seen_inv_ids: set[int] = set()
    for token in (raw_inventories or "").split("|"):
        name = token.strip()
        if not name:
            continue
        inv = invs_by_name.get(name)
        if inv is None:
            summary.warn(f"[{legacy_id}] Sub-inventory {name!r} not found in inventories_schema.json; skipping link.")
            continue
        if inv.id not in seen_inv_ids:
            seen_inv_ids.add(inv.id)
            desired_invs.append(inv)

    existing_rows = InventoryEntry.query.filter_by(central_property_id=prop.id).all()
    by_inv_id = {e.inventory_id: e for e in existing_rows}

    for inv in desired_invs:
        entry = by_inv_id.get(inv.id)
        if entry is not None:
            if entry.status != "active":
                entry.status = "active"
                entry.updated_at = utcnow()
                summary.inventory_entries_reactivated += 1
            else:
                summary.inventory_entries_verified += 1
        else:
            entry = InventoryEntry(
                code=props_svc.new_entry_code(owner, inv, prop),
                inventory_id=inv.id,
                account_id=inv.account_id,
                central_property_id=prop.id,
                status="active",
            )
            db.session.add(entry)
            db.session.flush()
            summary.inventory_entries_created += 1

    # Deactivate links that are no longer present in the CSV row on re-runs
    for entry in existing_rows:
        if entry.status == "active" and entry.inventory_id not in seen_inv_ids:
            entry.status = "removed"
            entry.updated_at = utcnow()
            summary.inventory_entries_removed += 1


def _comparable(val: Any) -> Any:
    if isinstance(val, Decimal):
        return float(val)
    return val


def import_properties(
    owner: UserAccount,
    csv_path: Path,
    invs_by_name: dict[str, Inventory],
    cf_by_col: dict[str, CustomFieldDefinition],
    cf_defs: list[CustomFieldDefinition],
    location_catalog: dict[str, dict[str, set[str]]],
    summary: ImportSummary,
) -> dict[str, str]:
    """Step 3: Validate & idempotently upsert all property rows from cleaned_properties.csv."""
    active_agents = UserAccount.query.filter_by(role="agent", status="active").order_by(UserAccount.id.asc()).all()

    setting_row = db.session.get(ApplicationSetting, LEGACY_MAP_SETTING_KEY)
    legacy_map: dict[str, str] = dict(setting_row.value) if (setting_row and isinstance(setting_row.value, dict)) else {}

    # Preload existing non-deleted properties by code for O(1) lookup
    existing_by_code: dict[str, CentralProperty] = {
        p.code: p for p in CentralProperty.query.filter(CentralProperty.status != "deleted").all()
    }

    with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        rows = list(reader)

    if not rows:
        raise ValueError(f"CSV file {csv_path} contains no data rows.")

    for row_num, row in enumerate(rows, start=2):
        legacy_id = (row.get("legacy_id") or "").strip()
        if not legacy_id:
            msg = f"CSV line {row_num}: missing legacy_id"
            summary.skipped_rows.append((f"line:{row_num}", msg))
            log.error(msg)
            continue

        try:
            with db.session.begin_nested():
                # 1. Location cross-check against egypt-locations.json
                city = (row.get("city") or "").strip()
                district = (row.get("address_district") or "").strip()
                area_name = (row.get("address_area") or "").strip()
                street = (row.get("address_street") or "").strip()
                verify_location(legacy_id, city, district, area_name, location_catalog, summary)

                # Compose address fallback if address column is blank
                address = (row.get("address") or "").strip()
                if not address:
                    address = ", ".join(part for part in (district, area_name, street) if part)

                # 2. Core fields preparation & validation via Basit CRM's clean_core
                status = (row.get("status") or "draft").strip().lower()
                if status not in ("draft", "published", "unpublished"):
                    raise ValueError(f"Unsupported property status: {status!r}")

                core_input: dict[str, Any] = {
                    "title": (row.get("title") or "").strip(),
                    "property_type": (row.get("property_type") or "").strip(),
                    "transaction": (row.get("transaction") or "sale").strip() or "sale",
                    "price": (row.get("price") or "").strip(),
                    "currency": (row.get("currency") or "EGP").strip() or "EGP",
                    "price_per_meter": (row.get("price_per_meter") or "").strip(),
                    "down_payment": (row.get("down_payment") or "").strip(),
                    "installments_years": (row.get("installments_years") or "").strip(),
                    "delivery_year": (row.get("delivery_year") or "").strip(),
                    "area": (row.get("area") or "").strip(),
                    "area_unit": (row.get("area_unit") or "m2").strip() or "m2",
                    "bedrooms": (row.get("bedrooms") or "").strip(),
                    "bathrooms": (row.get("bathrooms") or "").strip(),
                    "floor": (row.get("floor") or "").strip(),
                    "furnishing": (row.get("furnishing") or "").strip(),
                    "availability": (row.get("availability") or "available").strip() or "available",
                    "city": city,
                    "address": address,
                    "description": (row.get("description") or "").strip(),
                    "ad": (row.get("ad") or "").strip(),
                    "contact_info": (row.get("contact_info") or "").strip(),
                    "source": (row.get("source") or "").strip(),
                    "ai_instructions": (row.get("ai_instructions") or "").strip(),
                }
                core_errors: dict[str, str] = {}
                cleaned_core = props_svc.clean_core(core_input, None, core_errors)
                if not cleaned_core.get("title"):
                    core_errors["title"] = "Title is required."
                if core_errors:
                    raise ValueError(f"Core field validation errors: {core_errors}")

                ai_enabled = parse_bool(row.get("ai_enabled"), "ai_enabled", default=(status == "published"))
                facebook_urls = parse_facebook_urls(row.get("facebook_urls") or "")

                # 3. Custom fields casting & validation via Basit CRM's clean_custom
                custom_raw: dict[str, Any] = {}
                for col, fdef in cf_by_col.items():
                    casted = parse_custom_value(row.get(col) or "", fdef)
                    if casted is not None:
                        custom_raw[fdef.key] = casted
                custom_errors: dict[str, str] = {}
                cleaned_custom_all = props_svc.clean_custom(custom_raw, cf_defs, custom_errors)
                if custom_errors:
                    raise ValueError(f"Custom field validation errors: {custom_errors}")
                cleaned_custom = {k: v for k, v in cleaned_custom_all.items() if v is not None}

                # 4. Lookup or allocate canonical CentralProperty
                mapped_code = legacy_map.get(legacy_id)
                prop = existing_by_code.get(mapped_code) if mapped_code else None
                is_new = prop is None

                if is_new:
                    canonical_code = props_svc.new_central_code(owner)
                    prop = CentralProperty(
                        code=canonical_code,
                        status=status,
                        title=cleaned_core["title"],
                        created_by_code=owner.account_code,
                        updated_by=owner.account_code,
                        version=1,
                    )
                    for k, v in cleaned_core.items():
                        setattr(prop, k, v)
                    prop.ai_enabled = bool(ai_enabled)
                    prop.facebook_urls = facebook_urls
                    prop.custom = cleaned_custom
                    prop.is_incomplete = bool(props_svc.missing_for_publish(prop))
                    prop.published_at = utcnow() if status == "published" else None

                    db.session.add(prop)
                    db.session.flush()
                    versioning.bump_and_log(
                        "property",
                        prop,
                        owner,
                        {"_action": "create", "title": prop.title, "legacy_id": legacy_id},
                        entity_id=prop.code,
                        bump=False,
                    )
                    legacy_map[legacy_id] = prop.code
                    existing_by_code[prop.code] = prop
                    summary.properties_inserted += 1
                else:
                    assert prop is not None
                    changes: dict[str, Any] = {}
                    for k, new_val in cleaned_core.items():
                        old_val = getattr(prop, k)
                        if _comparable(old_val) != _comparable(new_val):
                            changes[k] = {"from": _comparable(old_val), "to": _comparable(new_val)}
                            setattr(prop, k, new_val)

                    if prop.status != status:
                        changes["status"] = {"from": prop.status, "to": status}
                        prop.status = status
                        if status == "published" and prop.published_at is None:
                            prop.published_at = utcnow()
                        elif status != "published":
                            prop.published_at = None

                    if bool(prop.ai_enabled) != bool(ai_enabled):
                        changes["ai_enabled"] = {"from": bool(prop.ai_enabled), "to": bool(ai_enabled)}
                        prop.ai_enabled = bool(ai_enabled)

                    if list(prop.facebook_urls or []) != facebook_urls:
                        changes["facebook_urls"] = {"from": list(prop.facebook_urls or []), "to": facebook_urls}
                        prop.facebook_urls = facebook_urls

                    if dict(prop.custom or {}) != cleaned_custom:
                        changes["custom"] = {"from": dict(prop.custom or {}), "to": cleaned_custom}
                        prop.custom = cleaned_custom

                    new_incomplete = bool(props_svc.missing_for_publish(prop))
                    if bool(prop.is_incomplete) != new_incomplete:
                        changes["is_incomplete"] = {"from": bool(prop.is_incomplete), "to": new_incomplete}
                        prop.is_incomplete = new_incomplete

                    if changes:
                        versioning.bump_and_log("property", prop, owner, changes, entity_id=prop.code)
                        summary.properties_updated += 1
                    else:
                        summary.properties_unchanged += 1

                # 5. Sync agent access & sub-inventory links
                sync_property_access(prop, active_agents)
                sync_property_inventory_links(
                    owner=owner,
                    prop=prop,
                    raw_inventories=row.get("inventories") or "",
                    invs_by_name=invs_by_name,
                    legacy_id=legacy_id,
                    summary=summary,
                )
                summary.status_counts[status] = summary.status_counts.get(status, 0) + 1

        except Exception as exc:
            summary.skipped_rows.append((legacy_id, str(exc)))
            log.error("[%s] Skipped row due to error: %s", legacy_id, exc)

    services.set_setting(LEGACY_MAP_SETTING_KEY, legacy_map)
    return legacy_map


def print_verification_summary(summary: ImportSummary, *, dry_run: bool) -> None:
    total_props = summary.properties_inserted + summary.properties_updated + summary.properties_unchanged
    total_invs = summary.inventories_created + summary.inventories_verified
    total_cfs = summary.custom_fields_created + summary.custom_fields_verified
    total_links_active = (
        summary.inventory_entries_created
        + summary.inventory_entries_reactivated
        + summary.inventory_entries_verified
    )

    banner = "=== BASIT CRM IMPORT VERIFICATION SUMMARY (DRY RUN - ROLLED BACK) ===" if dry_run else "=== BASIT CRM IMPORT VERIFICATION SUMMARY ==="
    print("\n" + banner)
    print(
        f"Sub-Inventories : {total_invs} total "
        f"(created={summary.inventories_created}, verified={summary.inventories_verified}) "
        f"+ HQ Inventory (AAA)={'ready' if summary.hq_verified else 'MISSING'}"
    )
    print(
        f"Custom Fields   : {total_cfs} total "
        f"(created={summary.custom_fields_created}, verified={summary.custom_fields_verified})"
    )
    print(
        f"Properties      : {total_props} total "
        f"(inserted={summary.properties_inserted}, updated={summary.properties_updated}, "
        f"unchanged={summary.properties_unchanged})"
    )
    print(
        f"  By Status     : published={summary.status_counts.get('published', 0)}, "
        f"draft={summary.status_counts.get('draft', 0)}, "
        f"unpublished={summary.status_counts.get('unpublished', 0)}"
    )
    print(
        f"Inventory Links : {total_links_active} active sub-inventory links "
        f"(created={summary.inventory_entries_created}, reactivated={summary.inventory_entries_reactivated}, "
        f"verified={summary.inventory_entries_verified}, removed={summary.inventory_entries_removed}) "
        f"+ {total_props} HQ (AAA) records"
    )
    print(
        f"Warnings        : {len(summary.warnings)} "
        f"(location_warnings={summary.location_warnings})"
    )
    print(f"Skipped Rows    : {len(summary.skipped_rows)}")
    if summary.warnings:
        print("\nWarnings:")
        for w in summary.warnings[:25]:
            print(f"  - {w}")
    if summary.skipped_rows:
        print("\nSkipped Rows:")
        for lid, reason in summary.skipped_rows[:25]:
            print(f"  - {lid}: {reason}")
    print("=" * len(banner))


def run_import(bundle_dir: Path, *, dry_run: bool = False) -> ImportSummary:
    locations_path = REPO_ROOT / "app" / "static" / "data" / "egypt-locations.json"
    inv_schema_path = bundle_dir / "inventories_schema.json"
    cf_schema_path = bundle_dir / "custom_fields_schema.json"
    csv_path = bundle_dir / "cleaned_properties.csv"

    for required_file in (locations_path, inv_schema_path, cf_schema_path, csv_path):
        if not required_file.is_file():
            raise FileNotFoundError(f"Required file not found: {required_file}")

    location_catalog = load_egypt_locations(locations_path)
    summary = ImportSummary()

    app = create_app()
    with app.app_context():
        try:
            owner = UserAccount.query.filter_by(role="owner", status="active").first()
            if owner is None:
                raise RuntimeError("No active owner account found in user_accounts.")

            log.info("Using owner account %s (%s) and bundle %s", owner.account_code, owner.username, bundle_dir)

            # Step 1: Sync sub-inventories + verify HQ (AAA)
            invs_by_name = sync_inventories(owner, inv_schema_path, summary)
            log.info(
                "Step 1 complete: %d sub-inventories synced (created=%d, verified=%d) + HQ (AAA).",
                len(invs_by_name),
                summary.inventories_created,
                summary.inventories_verified,
            )

            # Step 2: Sync custom field definitions
            cf_by_col, cf_defs = sync_custom_fields(cf_schema_path, summary)
            log.info(
                "Step 2 complete: %d custom field definitions synced (created=%d, verified=%d).",
                len(cf_defs),
                summary.custom_fields_created,
                summary.custom_fields_verified,
            )

            # Step 3: Validate & import properties + inventory links
            import_properties(
                owner=owner,
                csv_path=csv_path,
                invs_by_name=invs_by_name,
                cf_by_col=cf_by_col,
                cf_defs=cf_defs,
                location_catalog=location_catalog,
                summary=summary,
            )

            if dry_run:
                db.session.rollback()
                log.info("Dry run enabled — transaction rolled back cleanly.")
            else:
                services.audit(
                    "properties.bulk_import",
                    owner,
                    "hq",
                    props_svc.CENTRAL,
                    {
                        "bundle": str(bundle_dir.name),
                        "inventories_created": summary.inventories_created,
                        "inventories_verified": summary.inventories_verified,
                        "custom_fields_created": summary.custom_fields_created,
                        "custom_fields_verified": summary.custom_fields_verified,
                        "properties_inserted": summary.properties_inserted,
                        "properties_updated": summary.properties_updated,
                        "properties_unchanged": summary.properties_unchanged,
                        "inventory_entries_created": summary.inventory_entries_created,
                        "skipped_rows": len(summary.skipped_rows),
                    },
                )
                db.session.commit()
                InventoryStatsService.invalidate()
                log.info("Import transaction committed successfully.")
        except Exception:
            db.session.rollback()
            log.exception("Fatal error during import; transaction rolled back.")
            raise

    print_verification_summary(summary, dry_run=dry_run)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Idempotent Basit CRM real-estate dataset importer.")
    parser.add_argument(
        "--bundle-dir",
        default=None,
        help="Directory containing cleaned_properties.csv, inventories_schema.json, and custom_fields_schema.json.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate and execute everything inside a transaction, then roll back without persisting.",
    )
    args = parser.parse_args()

    bundle_dir = resolve_bundle_dir(args.bundle_dir)
    summary = run_import(bundle_dir, dry_run=args.dry_run)
    return 1 if summary.skipped_rows else 0


if __name__ == "__main__":
    raise SystemExit(main())
