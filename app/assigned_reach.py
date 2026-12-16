"""Phase 5: Append-only client property reach tracking, backfill, and read-only analytics."""
from __future__ import annotations

import csv
import io
import logging
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError

from . import agents_metrics, services
from .errors import ApiError
from .extensions import db
from .models import (
    AssignmentBatch,
    BatchAgent,
    CentralProperty,
    ClientContact,
    ClientPropertyRecord,
    PropertyAssignment,
    PropertyInquiry,
    UserAccount,
    utcnow,
)
from .permissions import can

logger = logging.getLogger(__name__)

CAIRO = agents_metrics.CAIRO
MAX_CATEGORY_SERIES = 6
MAX_RANGE_DAYS = 730


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _cairo_day(dt: datetime) -> date:
    return _as_utc(dt).astimezone(CAIRO).date()


def _cairo_day_bounds_utc(start_day: date, end_day: date) -> tuple[datetime, datetime]:
    start_local = datetime.combine(start_day, time.min, tzinfo=CAIRO)
    end_local = datetime.combine(end_day + timedelta(days=1), time.min, tzinfo=CAIRO)
    return start_local.astimezone(timezone.utc), end_local.astimezone(timezone.utc)


def _resolve_property_by_ref(property_id=None, property_code=None) -> CentralProperty | None:
    if property_id is not None:
        try:
            pid = int(property_id)
        except (TypeError, ValueError):
            pid = None
        if pid is not None:
            prop = db.session.get(CentralProperty, pid)
            if prop is not None:
                return prop
    clean_code = str(property_code or "").strip()
    if not clean_code:
        return None
    prop = CentralProperty.query.filter(CentralProperty.code == clean_code).first()
    if prop is None:
        prop = CentralProperty.query.filter(func.lower(CentralProperty.code) == clean_code.lower()).first()
    return prop


def find_assignment_for_reach(agent_id: int, property_id: int, occurred_at: datetime | None) -> PropertyAssignment | None:
    """Return the PropertyAssignment covering (agent_id, property_id) at `occurred_at`.

    Matches `starts_at <= t AND (ends_at IS NULL OR t < ends_at)` regardless of whether the row
    later expired or ended. When multiple assignments overlap, picks the most recent `starts_at`.
    """
    t = _as_utc(occurred_at) or utcnow()
    return (
        PropertyAssignment.query.filter(
            PropertyAssignment.agent_id == agent_id,
            PropertyAssignment.property_id == property_id,
            PropertyAssignment.starts_at <= t,
            or_(PropertyAssignment.ends_at.is_(None), PropertyAssignment.ends_at > t),
        )
        .order_by(PropertyAssignment.starts_at.desc(), PropertyAssignment.id.desc())
        .first()
    )


def record_client_property_reach(
    *,
    client_id: int | None,
    property_id: int | None = None,
    property_code: str | None = None,
    agent_id: int | None = None,
    message_id: int | None = None,
    channel: str = "whatsapp",
    occurred_at: datetime | None = None,
    backfilled: bool = False,
) -> ClientPropertyRecord | None:
    """Append one idempotent `client_property_records` row inside a nested savepoint.

    Runs in the caller's transaction so it commits atomically with inquiry creation, while
    catching and logging any exception so message handling can never fail.
    """
    try:
        if not client_id or not agent_id:
            return None
        prop = _resolve_property_by_ref(property_id=property_id, property_code=property_code)
        if prop is None:
            return None

        t = _as_utc(occurred_at) or utcnow()
        clean_channel = str(channel or "whatsapp").strip()[:32] or "whatsapp"

        with db.session.begin_nested():
            # Explicit idempotency check (also covers NULL message_id where PG UNIQUE treats NULLs as distinct).
            dup_q = ClientPropertyRecord.query.filter(
                ClientPropertyRecord.client_id == client_id,
                ClientPropertyRecord.property_id == prop.id,
                ClientPropertyRecord.agent_id == agent_id,
            )
            if message_id is None:
                dup_q = dup_q.filter(ClientPropertyRecord.message_id.is_(None))
            else:
                dup_q = dup_q.filter(ClientPropertyRecord.message_id == message_id)
            existing = dup_q.first()
            if existing is not None:
                return existing

            match = find_assignment_for_reach(agent_id, prop.id, t)
            batch_id = match.batch_id if match is not None else None
            was_assigned = match is not None

            contact = db.session.get(ClientContact, client_id)
            client_name_snap = (contact.label if contact is not None else f"Client #{client_id}")[:160]
            prop_code_snap = (prop.code or str(property_code or ""))[:64]
            prop_title_snap = (prop.title or "")[:200]

            batch_name_snap = ""
            if batch_id is not None:
                batch = db.session.get(AssignmentBatch, batch_id)
                batch_name_snap = (batch.name if (batch and batch.name) else f"Batch #{batch_id}")[:120]

            rec = ClientPropertyRecord(
                client_id=client_id,
                property_id=prop.id,
                agent_id=agent_id,
                message_id=message_id,
                channel=clean_channel,
                occurred_at=t,
                batch_id=batch_id,
                was_assigned=was_assigned,
                client_name_snapshot=client_name_snap,
                property_code_snapshot=prop_code_snap,
                property_title_snapshot=prop_title_snap,
                batch_name_snapshot=batch_name_snap,
                backfilled=bool(backfilled),
            )
            db.session.add(rec)
            db.session.flush()
            return rec
    except IntegrityError:
        logger.debug(
            "Duplicate client_property_records skipped (client=%s property=%s agent=%s msg=%s)",
            client_id, property_id or property_code, agent_id, message_id,
        )
        return None
    except Exception:
        logger.exception(
            "Failed to record client_property_records (client=%s property=%s agent=%s msg=%s)",
            client_id, property_id or property_code, agent_id, message_id,
        )
        return None


def backfill_assigned_reach(*, dry_run: bool = False) -> dict:
    """Backfill `client_property_records` for past `PropertyInquiry` rows falling inside an assignment window.

    Marks created rows with `backfilled=True`. Idempotent; never alters existing records.
    """
    inquiries = (
        PropertyInquiry.query.filter(PropertyInquiry.agent_id.isnot(None))
        .order_by(PropertyInquiry.inquired_at.asc(), PropertyInquiry.id.asc())
        .all()
    )
    scanned = 0
    matched = 0
    created = 0
    skipped_existing = 0

    for inq in inquiries:
        scanned += 1
        prop = _resolve_property_by_ref(property_code=inq.property_code)
        if prop is None:
            continue
        assignment = find_assignment_for_reach(inq.agent_id, prop.id, inq.inquired_at)
        if assignment is None:
            continue
        matched += 1

        exists = ClientPropertyRecord.query.filter(
            ClientPropertyRecord.client_id == inq.contact_id,
            ClientPropertyRecord.property_id == prop.id,
            ClientPropertyRecord.agent_id == inq.agent_id,
            ClientPropertyRecord.message_id == inq.trigger_message_id,
        ).first()
        if exists is not None:
            skipped_existing += 1
            continue

        if dry_run:
            created += 1
            continue

        rec = record_client_property_reach(
            client_id=inq.contact_id,
            property_id=prop.id,
            agent_id=inq.agent_id,
            message_id=inq.trigger_message_id,
            channel="whatsapp",
            occurred_at=inq.inquired_at,
            backfilled=True,
        )
        if rec is not None:
            created += 1

    if not dry_run:
        db.session.commit()

    return {
        "inquiries_scanned": scanned,
        "matched_assignments": matched,
        "records_created": created,
        "skipped_existing": skipped_existing,
        "dry_run": bool(dry_run),
    }


def _can_view_all_reach(actor: UserAccount) -> bool:
    return bool(actor and (actor.role == "owner" or can(actor, "properties.assign")))


def _resolve_agent_filter(actor: UserAccount, raw_agent_id) -> tuple[int | None, bool]:
    """Return `(effective_agent_id, can_view_all)` enforcing server-side permission scoping."""
    can_view_all = _can_view_all_reach(actor)
    clean = str(raw_agent_id or "").strip()

    if not can_view_all:
        if clean:
            # Reject explicit attempts by an agent to read another agent's reach.
            if clean.isdigit():
                if int(clean) != actor.id:
                    raise ApiError(403, "forbidden", "You can only view your own assigned reach.")
            elif clean.upper() != (actor.account_code or "").upper():
                raise ApiError(403, "forbidden", "You can only view your own assigned reach.")
        return actor.id, False

    if not clean or clean.lower() == "all":
        return None, True

    if clean.isdigit():
        return int(clean), True

    user = UserAccount.query.filter(func.upper(UserAccount.account_code) == clean.upper()).first()
    if user is None:
        raise ApiError(404, "not_found", "Agent not found.")
    return user.id, True


def _parse_batch_ids(raw_batch_ids) -> tuple[bool, list[int]]:
    """Return `(is_all, batch_id_list)`."""
    if not raw_batch_ids:
        return True, []
    tokens: list[str] = []
    if isinstance(raw_batch_ids, str):
        tokens = [t.strip() for t in raw_batch_ids.split(",") if t.strip()]
    else:
        for item in raw_batch_ids:
            for part in str(item or "").split(","):
                p = part.strip()
                if p:
                    tokens.append(p)
    if not tokens or any(t.lower() == "all" for t in tokens):
        return True, []
    out: list[int] = []
    seen = set()
    for t in tokens:
        try:
            bid = int(t)
        except ValueError as exc:
            raise ApiError(400, "invalid_batch_id", f"Invalid batch id: {t}") from exc
        if bid not in seen:
            seen.add(bid)
            out.append(bid)
    return False, out


def _parse_property_ids(raw_property_ids) -> list[int]:
    if not raw_property_ids:
        return []
    tokens: list[str] = []
    if isinstance(raw_property_ids, str):
        tokens = [t.strip() for t in raw_property_ids.split(",") if t.strip()]
    else:
        for item in raw_property_ids:
            for part in str(item or "").split(","):
                p = part.strip()
                if p:
                    tokens.append(p)
    if not tokens:
        return []
    int_ids: list[int] = []
    code_tokens: list[str] = []
    for t in tokens:
        if t.isdigit():
            int_ids.append(int(t))
        else:
            code_tokens.append(t)
    if code_tokens:
        props = CentralProperty.query.filter(CentralProperty.code.in_(code_tokens)).all()
        int_ids.extend(p.id for p in props)
        # Also match historical property_code_snapshot in case property was hard-deleted
        if len(props) < len(code_tokens):
            snap_ids = (
                db.session.query(ClientPropertyRecord.property_id)
                .filter(ClientPropertyRecord.property_code_snapshot.in_(code_tokens))
                .distinct()
                .all()
            )
            int_ids.extend(r[0] for r in snap_ids)
    # Deduplicate preserving order
    seen = set()
    out: list[int] = []
    for pid in int_ids:
        if pid not in seen:
            seen.add(pid)
            out.append(pid)
    # If caller specified property codes that matched nothing at all, return [-1] so filter yields empty
    return out if out else [-1]


def _parse_iso_day(raw: str | None, field_name: str) -> date | None:
    clean = str(raw or "").strip()
    if not clean:
        return None
    try:
        if len(clean) == 10:
            return date.fromisoformat(clean)
        dt = datetime.fromisoformat(clean.replace("Z", "+00:00"))
        return _cairo_day(dt)
    except ValueError as exc:
        raise ApiError(400, "invalid_date", f"Invalid {field_name} date. Use YYYY-MM-DD.") from exc


def _list_accessible_categories(effective_agent_id: int | None, now_utc: datetime) -> list[dict]:
    """Return available batches/categories for the UI multi-select (live batches + any historical record batches)."""
    q = AssignmentBatch.query
    if effective_agent_id is not None:
        batch_ids_from_ba = (
            db.session.query(BatchAgent.batch_id).filter(BatchAgent.agent_id == effective_agent_id)
        )
        batch_ids_from_pa = (
            db.session.query(PropertyAssignment.batch_id).filter(PropertyAssignment.agent_id == effective_agent_id)
        )
        batch_ids_from_rec = (
            db.session.query(ClientPropertyRecord.batch_id).filter(
                ClientPropertyRecord.agent_id == effective_agent_id,
                ClientPropertyRecord.was_assigned.is_(True),
                ClientPropertyRecord.batch_id.isnot(None),
            )
        )
        q = q.filter(
            or_(
                AssignmentBatch.id.in_(batch_ids_from_ba),
                AssignmentBatch.id.in_(batch_ids_from_pa),
                AssignmentBatch.id.in_(batch_ids_from_rec),
            )
        )

    batches = q.order_by(AssignmentBatch.starts_at.desc(), AssignmentBatch.id.desc()).all()
    by_id: dict[int, dict] = {}
    for b in batches:
        eff_status = b.status
        if eff_status == "active" and b.ends_at is not None and _as_utc(b.ends_at) <= now_utc:
            eff_status = "expired"
        by_id[b.id] = {
            "id": b.id,
            "name": b.name or f"Batch #{b.id}",
            "starts_at": services.iso(b.starts_at),
            "ends_at": services.iso(b.ends_at),
            "status": eff_status,
            "_starts_dt": _as_utc(b.starts_at),
            "_ends_dt": _as_utc(b.ends_at),
        }

    # Include any historical batch_id present in client_property_records whose batch was deleted
    hist_q = db.session.query(
        ClientPropertyRecord.batch_id,
        func.max(ClientPropertyRecord.batch_name_snapshot),
        func.min(ClientPropertyRecord.occurred_at),
        func.max(ClientPropertyRecord.occurred_at),
    ).filter(
        ClientPropertyRecord.was_assigned.is_(True),
        ClientPropertyRecord.batch_id.isnot(None),
    )
    if effective_agent_id is not None:
        hist_q = hist_q.filter(ClientPropertyRecord.agent_id == effective_agent_id)
    for bid, snap_name, min_t, max_t in hist_q.group_by(ClientPropertyRecord.batch_id).all():
        if bid not in by_id:
            by_id[bid] = {
                "id": bid,
                "name": snap_name or f"Batch #{bid}",
                "starts_at": services.iso(min_t),
                "ends_at": services.iso(max_t),
                "status": "ended",
                "_starts_dt": _as_utc(min_t),
                "_ends_dt": _as_utc(max_t),
            }

    return sorted(by_id.values(), key=lambda x: (x["_starts_dt"] or now_utc, x["id"]), reverse=True)


def _resolve_date_window(
    *,
    scope: str,
    raw_from: str | None,
    raw_to: str | None,
    range_key: str | None,
    categories: list[dict],
    is_all_batches: bool,
    selected_batch_ids: list[int],
    now_utc: datetime,
) -> tuple[date, date]:
    local_today = _cairo_day(now_utc)
    parsed_from = _parse_iso_day(raw_from, "from")
    parsed_to = _parse_iso_day(raw_to, "to")

    if parsed_from is not None or parsed_to is not None:
        end_day = parsed_to or local_today
        if end_day > local_today:
            end_day = local_today
        start_day = parsed_from or end_day
        if start_day > end_day:
            raise ApiError(400, "invalid_date", "Start date must be on or before end date.")
        if (end_day - start_day).days > MAX_RANGE_DAYS:
            raise ApiError(400, "invalid_date", "Date range cannot exceed 2 years.")
        return start_day, end_day

    if scope == "category":
        selected_cats = categories if is_all_batches else [c for c in categories if c["id"] in set(selected_batch_ids)]
        starts = [c["_starts_dt"] for c in selected_cats if c.get("_starts_dt") is not None]
        if starts:
            min_start = min(starts)
            end_candidates = []
            for c in selected_cats:
                e = c.get("_ends_dt")
                end_candidates.append(min(e, now_utc) if e is not None else now_utc)
            max_end = min(max(end_candidates), now_utc) if end_candidates else now_utc
            start_day = _cairo_day(min_start)
            end_day = _cairo_day(max_end)
            if end_day > local_today:
                end_day = local_today
            if start_day > end_day:
                start_day = end_day
            if (end_day - start_day).days > MAX_RANGE_DAYS:
                start_day = end_day - timedelta(days=MAX_RANGE_DAYS)
            return start_day, end_day
        # Fallback if no batches exist yet: current month window
        return max(local_today - timedelta(days=29), date(2020, 1, 1)), local_today

    rk = (range_key or "month").strip().lower()
    if rk in agents_metrics.VALID_RANGES and rk != "custom":
        rinfo = agents_metrics.resolve_range(rk, now_utc=now_utc)
        start_day = rinfo["start_date"]
        end_day = min(rinfo["end_date"], local_today)
        if start_day > end_day:
            start_day = end_day
        return start_day, end_day

    return local_today - timedelta(days=29), local_today


def _query_reach_records(
    *,
    effective_agent_id: int | None,
    is_all_batches: bool,
    selected_batch_ids: list[int],
    property_ids: list[int],
    start_utc: datetime,
    end_utc: datetime,
) -> list[ClientPropertyRecord]:
    q = ClientPropertyRecord.query.filter(
        ClientPropertyRecord.was_assigned.is_(True),
        ClientPropertyRecord.occurred_at >= start_utc,
        ClientPropertyRecord.occurred_at < end_utc,
    )
    if effective_agent_id is not None:
        q = q.filter(ClientPropertyRecord.agent_id == effective_agent_id)
    if not is_all_batches:
        q = q.filter(ClientPropertyRecord.batch_id.in_(selected_batch_ids))
    if property_ids:
        q = q.filter(ClientPropertyRecord.property_id.in_(property_ids))
    return q.order_by(ClientPropertyRecord.occurred_at.desc(), ClientPropertyRecord.id.desc()).all()


def get_assigned_reach(
    actor: UserAccount,
    *,
    agent_id=None,
    batch_ids=None,
    property_ids=None,
    date_from: str | None = None,
    date_to: str | None = None,
    range_key: str | None = None,
    scope: str = "time",
    bucket: str = "day",
    page: int = 1,
    per_page: int = 25,
    now_utc: datetime | None = None,
) -> dict:
    """Read-only analytics payload for Phase 5 Assigned Reach."""
    clean_bucket = (bucket or "day").strip().lower()
    if clean_bucket != "day":
        raise ApiError(400, "invalid_bucket", "Only bucket=day is supported.")
    clean_scope = (scope or "time").strip().lower()
    if clean_scope not in ("time", "category"):
        clean_scope = "time"

    try:
        page_num = max(1, int(page or 1))
    except (TypeError, ValueError):
        page_num = 1
    try:
        per_page_num = max(1, min(200, int(per_page or 25)))
    except (TypeError, ValueError):
        per_page_num = 25

    ref_now = _as_utc(now_utc) or utcnow()
    effective_agent_id, can_view_all = _resolve_agent_filter(actor, agent_id)
    is_all_batches, selected_batch_ids = _parse_batch_ids(batch_ids)
    parsed_prop_ids = _parse_property_ids(property_ids)

    categories_raw = _list_accessible_categories(effective_agent_id, ref_now)
    start_day, end_day = _resolve_date_window(
        scope=clean_scope,
        raw_from=date_from,
        raw_to=date_to,
        range_key=range_key,
        categories=categories_raw,
        is_all_batches=is_all_batches,
        selected_batch_ids=selected_batch_ids,
        now_utc=ref_now,
    )
    start_utc, end_utc = _cairo_day_bounds_utc(start_day, end_day)

    records = _query_reach_records(
        effective_agent_id=effective_agent_id,
        is_all_batches=is_all_batches,
        selected_batch_ids=selected_batch_ids,
        property_ids=parsed_prop_ids,
        start_utc=start_utc,
        end_utc=end_utc,
    )

    # Build day axis
    day_keys: list[str] = []
    cur = start_day
    while cur <= end_day:
        day_keys.append(cur.isoformat())
        cur += timedelta(days=1)

    # Aggregate total + per-batch daily metrics
    total_day_clients: dict[str, set[int]] = defaultdict(set)
    total_day_inquiries: dict[str, int] = defaultdict(int)
    total_unique_clients_all: set[int] = set()

    batch_day_clients: dict[int, dict[str, set[int]]] = defaultdict(lambda: defaultdict(set))
    batch_day_inquiries: dict[int, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    batch_unique_clients_all: dict[int, set[int]] = defaultdict(set)
    batch_total_inquiries: dict[int, int] = defaultdict(int)
    batch_names: dict[int, str] = {}

    prop_clients: dict[int, set[int]] = defaultdict(set)
    prop_inquiries: dict[int, int] = defaultdict(int)
    prop_first: dict[int, datetime] = {}
    prop_last: dict[int, datetime] = {}
    prop_meta: dict[int, tuple[str, str]] = {}

    for rec in records:
        d_key = _cairo_day(rec.occurred_at).isoformat()
        total_day_clients[d_key].add(rec.client_id)
        total_day_inquiries[d_key] += 1
        total_unique_clients_all.add(rec.client_id)

        bid = rec.batch_id if rec.batch_id is not None else 0
        batch_day_clients[bid][d_key].add(rec.client_id)
        batch_day_inquiries[bid][d_key] += 1
        batch_unique_clients_all[bid].add(rec.client_id)
        batch_total_inquiries[bid] += 1
        if bid not in batch_names or not batch_names[bid]:
            batch_names[bid] = rec.batch_name_snapshot or f"Batch #{bid}"

        pid = rec.property_id
        prop_clients[pid].add(rec.client_id)
        prop_inquiries[pid] += 1
        occ = _as_utc(rec.occurred_at)
        if pid not in prop_first or occ < prop_first[pid]:
            prop_first[pid] = occ
        if pid not in prop_last or occ > prop_last[pid]:
            prop_last[pid] = occ
        if pid not in prop_meta:
            prop_meta[pid] = (rec.property_code_snapshot, rec.property_title_snapshot)

    # Also ensure explicitly requested batches appear as zero-lines in category mode (up to cap)
    ordered_batch_ids = sorted(
        batch_total_inquiries.keys(),
        key=lambda bid: (-batch_total_inquiries[bid], -len(batch_unique_clients_all[bid]), bid),
    )
    if clean_scope == "category" and not is_all_batches:
        cat_name_map = {c["id"]: c["name"] for c in categories_raw}
        for bid in selected_batch_ids:
            if bid not in batch_total_inquiries:
                ordered_batch_ids.append(bid)
                batch_names[bid] = cat_name_map.get(bid) or f"Batch #{bid}"

    total_batches_count = len(ordered_batch_ids)
    capped_batch_ids = ordered_batch_ids[:MAX_CATEGORY_SERIES]

    series = []
    for bid in capped_batch_ids:
        pts = [
            {
                "date": dk,
                "unique_clients": len(batch_day_clients[bid].get(dk, ())),
                "inquiries": batch_day_inquiries[bid].get(dk, 0),
            }
            for dk in day_keys
        ]
        series.append({
            "batch_id": bid,
            "name": batch_names.get(bid) or f"Batch #{bid}",
            "total_unique_clients": len(batch_unique_clients_all.get(bid, ())),
            "total_inquiries": batch_total_inquiries.get(bid, 0),
            "points": pts,
        })

    total_series = {
        "total_unique_clients": len(total_unique_clients_all),
        "total_inquiries": len(records),
        "points": [
            {
                "date": dk,
                "unique_clients": len(total_day_clients.get(dk, ())),
                "inquiries": total_day_inquiries.get(dk, 0),
            }
            for dk in day_keys
        ],
    }

    by_property = []
    for pid, inq_count in prop_inquiries.items():
        code_snap, title_snap = prop_meta[pid]
        by_property.append({
            "property_id": pid,
            "code": code_snap,
            "title_snapshot": title_snap,
            "unique_clients": len(prop_clients[pid]),
            "inquiries": inq_count,
            "first_contact": services.iso(prop_first[pid]),
            "last_contact": services.iso(prop_last[pid]),
        })
    by_property.sort(key=lambda r: (-r["inquiries"], -r["unique_clients"], r["first_contact"] or "", r["code"]))

    # Paginate records & enrich with non-snapshot display metadata (agent code/name, live phone if available)
    total_records = len(records)
    total_pages = max(1, (total_records + per_page_num - 1) // per_page_num)
    if page_num > total_pages:
        page_num = total_pages
    offset = (page_num - 1) * per_page_num
    page_rows = records[offset : offset + per_page_num]

    agent_ids_needed = {r.agent_id for r in page_rows}
    client_ids_needed = {r.client_id for r in page_rows}
    agents_map = (
        {u.id: u for u in UserAccount.query.filter(UserAccount.id.in_(agent_ids_needed)).all()}
        if agent_ids_needed
        else {}
    )
    clients_map = (
        {c.id: c for c in ClientContact.query.filter(ClientContact.id.in_(client_ids_needed)).all()}
        if client_ids_needed
        else {}
    )

    records_out = []
    for r in page_rows:
        ag = agents_map.get(r.agent_id)
        cl = clients_map.get(r.client_id)
        raw_phone = str(cl.phone or "") if cl is not None else ""
        display_phone = f"+{raw_phone}" if (raw_phone.isdigit() and 7 <= len(raw_phone) <= 15) else ""
        records_out.append({
            "id": r.id,
            "client_id": r.client_id,
            "client_name": r.client_name_snapshot,
            "client_phone": display_phone,
            "property_id": r.property_id,
            "property_code": r.property_code_snapshot,
            "property_title": r.property_title_snapshot,
            "batch_id": r.batch_id,
            "category": r.batch_name_snapshot,
            "agent_id": r.agent_id,
            "agent_code": ag.account_code if ag else "",
            "agent_name": ag.display_name if ag else f"Agent #{r.agent_id}",
            "channel": r.channel,
            "occurred_at": services.iso(r.occurred_at),
            "backfilled": bool(r.backfilled),
        })

    categories_out = [
        {
            "id": c["id"],
            "name": c["name"],
            "starts_at": c["starts_at"],
            "ends_at": c["ends_at"],
            "status": c["status"],
        }
        for c in categories_raw
    ]

    return {
        "scope": clean_scope,
        "bucket": clean_bucket,
        "from": start_day.isoformat(),
        "to": end_day.isoformat(),
        "agent_id": effective_agent_id,
        "can_view_all": can_view_all,
        "can_export_csv": can_view_all,
        "max_series": MAX_CATEGORY_SERIES,
        "series_capped": total_batches_count > MAX_CATEGORY_SERIES,
        "total_categories_with_data": total_batches_count,
        "dates": day_keys,
        "series": series,
        "total": total_series,
        "by_property": by_property,
        "records": {
            "items": records_out,
            "page": page_num,
            "per_page": per_page_num,
            "total": total_records,
            "total_pages": total_pages,
        },
        "categories": categories_out,
    }


def export_assigned_reach_csv(
    actor: UserAccount,
    *,
    agent_id=None,
    batch_ids=None,
    property_ids=None,
    date_from: str | None = None,
    date_to: str | None = None,
    range_key: str | None = None,
    scope: str = "time",
    now_utc: datetime | None = None,
) -> bytes:
    """Export filtered assigned-reach records as UTF-8 with BOM CSV (owner and properties.assign only)."""
    if not _can_view_all_reach(actor):
        raise ApiError(403, "forbidden", "Only owners and users with properties.assign can export reach CSV.")

    ref_now = _as_utc(now_utc) or utcnow()
    clean_scope = (scope or "time").strip().lower()
    if clean_scope not in ("time", "category"):
        clean_scope = "time"

    effective_agent_id, _ = _resolve_agent_filter(actor, agent_id)
    is_all_batches, selected_batch_ids = _parse_batch_ids(batch_ids)
    parsed_prop_ids = _parse_property_ids(property_ids)
    categories_raw = _list_accessible_categories(effective_agent_id, ref_now)
    start_day, end_day = _resolve_date_window(
        scope=clean_scope,
        raw_from=date_from,
        raw_to=date_to,
        range_key=range_key,
        categories=categories_raw,
        is_all_batches=is_all_batches,
        selected_batch_ids=selected_batch_ids,
        now_utc=ref_now,
    )
    start_utc, end_utc = _cairo_day_bounds_utc(start_day, end_day)

    records = _query_reach_records(
        effective_agent_id=effective_agent_id,
        is_all_batches=is_all_batches,
        selected_batch_ids=selected_batch_ids,
        property_ids=parsed_prop_ids,
        start_utc=start_utc,
        end_utc=end_utc,
    )

    agent_ids_needed = {r.agent_id for r in records}
    client_ids_needed = {r.client_id for r in records}
    agents_map = (
        {u.id: u for u in UserAccount.query.filter(UserAccount.id.in_(agent_ids_needed)).all()}
        if agent_ids_needed
        else {}
    )
    clients_map = (
        {c.id: c for c in ClientContact.query.filter(ClientContact.id.in_(client_ids_needed)).all()}
        if client_ids_needed
        else {}
    )

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "Occurred At (UTC)",
        "Client",
        "Phone",
        "Property Code",
        "Property Title",
        "Category",
        "Agent",
        "Agent Code",
        "Channel",
    ])
    for r in records:
        ag = agents_map.get(r.agent_id)
        cl = clients_map.get(r.client_id)
        raw_phone = str(cl.phone or "") if cl is not None else ""
        display_phone = f"+{raw_phone}" if (raw_phone.isdigit() and 7 <= len(raw_phone) <= 15) else ""
        writer.writerow([
            services.iso(r.occurred_at) or "",
            r.client_name_snapshot,
            display_phone,
            r.property_code_snapshot,
            r.property_title_snapshot,
            r.batch_name_snapshot,
            ag.display_name if ag else f"Agent #{r.agent_id}",
            ag.account_code if ag else "",
            r.channel,
        ])

    return ("\ufeff" + buf.getvalue()).encode("utf-8")
