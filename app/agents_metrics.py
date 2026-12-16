"""Agents analytics & metrics engine (Africa/Cairo DST boundaries, plain elapsed latency)."""
from __future__ import annotations

import calendar
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from statistics import median
from zoneinfo import ZoneInfo

from sqlalchemy import func

from . import messaging as ms, services
from .extensions import db
from .models import (
    CentralProperty,
    ClientPropertyRecord,
    Conversation,
    Inventory,
    InventoryEntry,
    Message,
    PropertyAssignment,
    PropertyInquiry,
    SyncCheckpoint,
    SystemEvent,
    UserAccount,
    WhatsAppPhoneNumber,
    utcnow,
)

CAIRO = ZoneInfo("Africa/Cairo")
VALID_RANGES = ("today", "week", "month", "6months", "year", "custom")
BEST_AGENT_MIN_RECEIVED = 10
RESPONSE_WINDOW = timedelta(hours=24)


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def resolve_range(
    range_key: str,
    anchor_date: date | None = None,
    now_utc: datetime | None = None,
    start_date: date | None = None,
) -> dict:
    """Resolve `today | week | month | 6months | year | custom` boundaries in Africa/Cairo with DST."""
    now_dt = _as_utc(now_utc or utcnow())
    local_today = now_dt.astimezone(CAIRO).date()
    anchor = anchor_date or local_today

    if range_key == "custom" or start_date is not None:
        eff_start = start_date or anchor
        if eff_start > anchor:
            eff_start, anchor = anchor, eff_start
        span_days = (anchor - eff_start).days
        if span_days == 0:
            bucket_unit = "hour"
        elif span_days <= 45:
            bucket_unit = "day"
        elif span_days <= 200:
            bucket_unit = "week"
        else:
            bucket_unit = "month"
        range_key = "custom"
        start_date = eff_start
    elif range_key == "today":
        start_date = anchor
        bucket_unit = "hour"
    elif range_key == "week":
        # Saturday-start week (Saturday=5 in Python weekday())
        offset = (anchor.weekday() - 5) % 7
        start_date = anchor - timedelta(days=offset)
        bucket_unit = "day"
    elif range_key == "month":
        start_date = anchor.replace(day=1)
        bucket_unit = "day"
    elif range_key == "6months":
        y, m = anchor.year, anchor.month - 6
        if m <= 0:
            y -= 1
            m += 12
        start_date = date(y, m, min(anchor.day, calendar.monthrange(y, m)[1]))
        bucket_unit = "week"
    elif range_key == "year":
        start_date = anchor.replace(month=1, day=1)
        bucket_unit = "month"
    else:
        raise ValueError(f"Unsupported range: {range_key}")

    since_utc = datetime.combine(start_date, time.min, tzinfo=CAIRO).astimezone(timezone.utc)
    until_utc = datetime.combine(anchor + timedelta(days=1), time.min, tzinfo=CAIRO).astimezone(timezone.utc)
    effective_until_utc = min(until_utc, now_dt)
    return {
        "range": range_key,
        "timezone": "Africa/Cairo",
        "start_date": start_date,
        "end_date": anchor,
        "bucket_unit": bucket_unit,
        "since_utc": since_utc,
        "until_utc": until_utc,
        "effective_until_utc": effective_until_utc,
        "now_utc": now_dt,
    }


def build_buckets(range_info: dict) -> list[dict]:
    """Build exact Cairo-calendar buckets (handles 23h/24h/25h DST days automatically)."""
    unit = range_info["bucket_unit"]
    since_utc = range_info["since_utc"]
    until_utc = range_info["until_utc"]
    start_date: date = range_info["start_date"]
    end_date: date = range_info["end_date"]
    buckets: list[dict] = []

    if unit == "hour":
        cur = since_utc
        while cur < until_utc:
            nxt = cur + timedelta(hours=1)
            local_start = cur.astimezone(CAIRO)
            buckets.append({
                "key": local_start.isoformat(),
                "label": local_start.strftime("%H:%M"),
                "start_at": cur,
                "end_at": nxt,
            })
            cur = nxt
    elif unit == "day":
        d = start_date
        while d <= end_date:
            b_start = datetime.combine(d, time.min, tzinfo=CAIRO).astimezone(timezone.utc)
            b_end = datetime.combine(d + timedelta(days=1), time.min, tzinfo=CAIRO).astimezone(timezone.utc)
            buckets.append({
                "key": d.isoformat(),
                "label": d.strftime("%d %b"),
                "start_at": b_start,
                "end_at": b_end,
            })
            d += timedelta(days=1)
    elif unit == "week":
        offset = (start_date.weekday() - 5) % 7
        w = start_date - timedelta(days=offset)
        while w <= end_date:
            raw_start = datetime.combine(w, time.min, tzinfo=CAIRO).astimezone(timezone.utc)
            raw_end = datetime.combine(w + timedelta(days=7), time.min, tzinfo=CAIRO).astimezone(timezone.utc)
            b_start = max(since_utc, raw_start)
            b_end = min(until_utc, raw_end)
            if b_end > b_start:
                local_start = b_start.astimezone(CAIRO).date()
                buckets.append({
                    "key": local_start.isoformat(),
                    "label": local_start.strftime("%d %b"),
                    "start_at": b_start,
                    "end_at": b_end,
                })
            w += timedelta(days=7)
    else:  # month
        y, m = start_date.year, start_date.month
        while (y, m) <= (end_date.year, end_date.month):
            m_start = date(y, m, 1)
            next_m = date(y + (m == 12), (m % 12) + 1, 1)
            b_start = max(since_utc, datetime.combine(m_start, time.min, tzinfo=CAIRO).astimezone(timezone.utc))
            b_end = min(until_utc, datetime.combine(next_m, time.min, tzinfo=CAIRO).astimezone(timezone.utc))
            if b_end > b_start:
                buckets.append({
                    "key": f"{y:04d}-{m:02d}",
                    "label": m_start.strftime("%b %Y"),
                    "start_at": b_start,
                    "end_at": b_end,
                })
            y, m = next_m.year, next_m.month

    return buckets


def _merge_intervals(intervals: list[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    cleaned = sorted((s, e) for s, e in intervals if s is not None and e is not None and e > s)
    if not cleaned:
        return []
    merged = [cleaned[0]]
    for s, e in cleaned[1:]:
        prev_s, prev_e = merged[-1]
        if s <= prev_e:
            merged[-1] = (prev_s, max(prev_e, e))
        else:
            merged.append((s, e))
    return merged


def _overlap_seconds(a_start: datetime, a_end: datetime, intervals: list[tuple[datetime, datetime]]) -> float:
    if a_end <= a_start or not intervals:
        return 0.0
    total = 0.0
    for s, e in intervals:
        if e <= a_start:
            continue
        if s >= a_end:
            break
        ov_s = max(a_start, s)
        ov_e = min(a_end, e)
        if ov_e > ov_s:
            total += (ov_e - ov_s).total_seconds()
    return total


def _is_fully_covered(a_start: datetime, a_end: datetime, intervals: list[tuple[datetime, datetime]]) -> bool:
    if a_end <= a_start:
        return False
    dur = (a_end - a_start).total_seconds()
    return _overlap_seconds(a_start, a_end, intervals) >= dur - 1e-6


def _agent_data_bounds(
    line: WhatsAppPhoneNumber | None,
    checkpoint: SyncCheckpoint | None,
    earliest_msg_ts: datetime | None,
) -> datetime | None:
    tracking_started = _as_utc(checkpoint.tracking_started_at) if checkpoint and checkpoint.tracking_started_at else None
    if tracking_started is None and line and line.verified_at:
        tracking_started = _as_utc(line.verified_at)
    earliest = _as_utc(earliest_msg_ts)
    if tracking_started is not None and earliest is not None:
        return min(tracking_started, earliest)
    return tracking_started or earliest


def _load_agent_context(accounts: list[UserAccount]) -> dict:
    account_ids = [a.id for a in accounts]
    lines_by_agent: dict[int, WhatsAppPhoneNumber] = {}
    checkpoints_by_line: dict[int, SyncCheckpoint] = {}
    convs_by_agent: dict[int, list[tuple[int, int, int]]] = defaultdict(list)

    if account_ids:
        for ln in WhatsAppPhoneNumber.query.filter(
            WhatsAppPhoneNumber.agent_id.in_(account_ids),
            WhatsAppPhoneNumber.active.is_(True),
        ).order_by(WhatsAppPhoneNumber.id.asc()).all():
            lines_by_agent.setdefault(ln.agent_id, ln)

        line_ids = [ln.id for ln in lines_by_agent.values()]
        if line_ids:
            for cp in SyncCheckpoint.query.filter(SyncCheckpoint.line_id.in_(line_ids)).all():
                checkpoints_by_line[cp.line_id] = cp

        eff_owner = func.coalesce(Conversation.assigned_account_id, WhatsAppPhoneNumber.agent_id)
        rows = (
            db.session.query(Conversation.id, eff_owner, Conversation.contact_id, Conversation.unread_count, Conversation.counts_for_analytics)
            .outerjoin(WhatsAppPhoneNumber, WhatsAppPhoneNumber.id == Conversation.number_id)
            .filter(eff_owner.in_(account_ids))
            .all()
        )
        for cid, owner_id, contact_id, unread_cnt, counts_flag in rows:
            convs_by_agent[owner_id].append((cid, contact_id, int(unread_cnt or 0), bool(counts_flag)))

    return {
        "lines_by_agent": lines_by_agent,
        "checkpoints_by_line": checkpoints_by_line,
        "convs_by_agent": convs_by_agent,
    }


def _compute_agent_metrics(
    account: UserAccount,
    line: WhatsAppPhoneNumber | None,
    checkpoint: SyncCheckpoint | None,
    conv_tuples: list[tuple],
    range_info: dict,
    *,
    include_detail: bool = False,
    batch_id: str | int | None = None,
) -> tuple[dict, list[float]]:
    since_utc = range_info["since_utc"]
    until_utc = range_info["until_utc"]
    eff_until_utc = range_info["effective_until_utc"]
    now_utc = range_info["now_utc"]

    conv_ids = [c[0] for c in conv_tuples]
    conv_contact = {c[0]: c[1] for c in conv_tuples}
    live_unread = sum(1 for c in conv_tuples if c[2] > 0 and (c[3] if len(c) > 3 else True))

    line_status = ms.setup_state(line) if line else {"complete": False, "last_webhook_at": None}
    connection = "connected" if line_status.get("complete") else "disconnected"

    # Load system events for this session/line
    wa_down_events: list[SystemEvent] = []
    scrape_failed_events: list[SystemEvent] = []
    if line is not None:
        ev_rows = (
            SystemEvent.query.filter(
                SystemEvent.line_id == line.id,
                SystemEvent.start_at < until_utc,
                (SystemEvent.end_at.is_(None)) | (SystemEvent.end_at > since_utc),
            )
            .order_by(SystemEvent.start_at.asc(), SystemEvent.id.asc())
            .all()
        )
        for ev in ev_rows:
            if ev.kind == "whatsapp_down":
                wa_down_events.append(ev)
            elif ev.kind == "scrape_failed" and not (ev.meta or {}).get("resolved"):
                scrape_failed_events.append(ev)

    wa_down_intervals = _merge_intervals([
        (max(_as_utc(ev.start_at), since_utc), min(_as_utc(ev.end_at) or now_utc, eff_until_utc))
        for ev in wa_down_events
        if min(_as_utc(ev.end_at) or now_utc, eff_until_utc) > max(_as_utc(ev.start_at), since_utc)
    ])

    earliest_msg_ts = None
    if conv_ids:
        earliest_msg_ts = (
            db.session.query(func.min(Message.timestamp))
            .filter(
                Message.conversation_id.in_(conv_ids),
                Message.msg_type != "reaction",
                Message.status != "failed",
                Message.counts_for_analytics.is_(True),
            )
            .scalar()
        )

    data_available_from = _agent_data_bounds(line, checkpoint, earliest_msg_ts)
    if data_available_from is None or eff_until_utc <= data_available_from:
        availability = "unavailable"
        unavailable_reason = "No tracking data for this period"
    elif _is_fully_covered(since_utc, eff_until_utc, wa_down_intervals):
        availability = "unavailable"
        unavailable_reason = "WhatsApp disconnected for the entire period"
    elif data_available_from > since_utc or wa_down_intervals:
        availability = "partial"
        unavailable_reason = None
    else:
        availability = "full"
        unavailable_reason = None

    # Fetch messages only if we have conversations and period is not fully unavailable
    messages: list[Message] = []
    agent_started_conv_ids: set[int] = set()
    if conv_ids and availability != "unavailable":
        first_ranked = (
            db.session.query(
                Message.conversation_id.label("conversation_id"),
                Message.direction.label("direction"),
                func.row_number()
                .over(
                    partition_by=Message.conversation_id,
                    order_by=(Message.timestamp.asc(), Message.id.asc()),
                )
                .label("rn"),
            )
            .filter(
                Message.conversation_id.in_(conv_ids),
                Message.msg_type != "reaction",
                Message.status != "failed",
                Message.counts_for_analytics.is_(True),
            )
            .subquery()
        )
        agent_started_conv_ids = {
            row[0]
            for row in db.session.query(first_ranked.c.conversation_id)
            .filter(first_ranked.c.rn == 1, first_ranked.c.direction == "out")
            .all()
        }

        tail_until = min(until_utc + RESPONSE_WINDOW, now_utc)
        messages = (
            db.session.query(
                Message.id,
                Message.conversation_id,
                Message.direction,
                Message.timestamp,
                Message.meta["is_historical"].astext.label("is_historical"),
            )
            .filter(
                Message.conversation_id.in_(conv_ids),
                Message.msg_type != "reaction",
                Message.status != "failed",
                Message.counts_for_analytics.is_(True),
                Message.timestamp >= since_utc,
                Message.timestamp <= tail_until,
            )
            .order_by(Message.timestamp.asc(), Message.id.asc())
            .all()
        )

    # Conversation anchors, latency, response rate, incoming message count, and daily contacts
    by_conv: dict[int, list] = defaultdict(list)
    incoming_messages = 0
    contacts_by_cairo_day: dict[date, set[int]] = defaultdict(set)
    period_messages: list[tuple[datetime, object]] = []

    for m in messages:
        m_ts = _as_utc(m.timestamp)
        by_conv[m.conversation_id].append(m)
        if since_utc <= m_ts < eff_until_utc:
            period_messages.append((m_ts, m))
            if m.direction == "in":
                incoming_messages += 1
                c_day = m_ts.astimezone(CAIRO).date()
                contacts_by_cairo_day[c_day].add(conv_contact[m.conversation_id])

    received_conversations = 0
    answered = 0
    unanswered = 0
    pending = 0
    latency_samples: list[float] = []

    for cid, conv_msgs in by_conv.items():
        if cid in agent_started_conv_ids:
            continue
        anchor = next(
            (m for m in conv_msgs if m.direction == "in" and since_utc <= _as_utc(m.timestamp) < eff_until_utc),
            None,
        )
        if anchor is None:
            continue
        received_conversations += 1
        anchor_ts = _as_utc(anchor.timestamp)
        first_reply = next(
            (
                m
                for m in conv_msgs
                if m.direction == "out"
                and (_as_utc(m.timestamp), m.id) > (anchor_ts, anchor.id)
                and _as_utc(m.timestamp) <= now_utc
            ),
            None,
        )
        deadline = anchor_ts + RESPONSE_WINDOW
        if first_reply is not None:
            reply_ts = _as_utc(first_reply.timestamp)
            elapsed = max(0.0, (reply_ts - anchor_ts).total_seconds())
            latency_samples.append(elapsed)
            if reply_ts <= deadline:
                answered += 1
            else:
                unanswered += 1
        else:
            if now_utc < deadline:
                pending += 1
            else:
                unanswered += 1

    denom = answered + unanswered
    resp_pct = round(100.0 * answered / denom, 1) if denom > 0 else None
    median_lat = round(median(latency_samples)) if latency_samples else None

    # People per day (Cairo days; exclude pre-tracking days, future days, and full whatsapp_down days)
    eligible_days = 0
    excluded_downtime_days = 0
    total_daily_people = 0
    d = range_info["start_date"]
    while d <= range_info["end_date"]:
        d_start = datetime.combine(d, time.min, tzinfo=CAIRO).astimezone(timezone.utc)
        d_end = datetime.combine(d + timedelta(days=1), time.min, tzinfo=CAIRO).astimezone(timezone.utc)
        d_eff_end = min(d_end, now_utc)
        if d_start < now_utc and data_available_from is not None and d_eff_end > data_available_from:
            if _is_fully_covered(d_start, d_eff_end, wa_down_intervals):
                excluded_downtime_days += 1
            else:
                eligible_days += 1
                total_daily_people += len(contacts_by_cairo_day.get(d, ()))
        d += timedelta(days=1)

    people_per_day = round(total_daily_people / eligible_days, 2) if eligible_days > 0 else None

    if availability == "unavailable":
        summary = {
            "account": {
                "code": account.account_code,
                "name": account.display_name,
                "status": account.status,
            },
            "connection": connection,
            "availability": availability,
            "unavailable_reason": unavailable_reason,
            "live_unread_conversations": live_unread,
            "incoming_messages": None,
            "received_conversations": None,
            "median_latency_seconds": None,
            "people_per_day": None,
            "excluded_downtime_days": excluded_downtime_days,
            "response_rate": {
                "pct": None,
                "answered": None,
                "denominator": None,
                "pending": None,
            },
        }
    else:
        summary = {
            "account": {
                "code": account.account_code,
                "name": account.display_name,
                "status": account.status,
            },
            "connection": connection,
            "availability": availability,
            "unavailable_reason": None,
            "live_unread_conversations": live_unread,
            "incoming_messages": incoming_messages,
            "received_conversations": received_conversations,
            "median_latency_seconds": median_lat,
            "people_per_day": people_per_day,
            "excluded_downtime_days": excluded_downtime_days,
            "response_rate": {
                "pct": resp_pct,
                "answered": answered,
                "denominator": denom,
                "pending": pending,
            },
        }

    if not include_detail:
        return summary, latency_samples

    # Graph buckets
    buckets = build_buckets(range_info)
    for b in buckets:
        b["incoming"] = 0
        b["replies"] = 0
        b["has_historical"] = False

    b_idx = 0
    n_buckets = len(buckets)
    for m_ts, m in period_messages:
        while b_idx < n_buckets and m_ts >= buckets[b_idx]["end_at"]:
            b_idx += 1
        if b_idx >= n_buckets:
            break
        b = buckets[b_idx]
        if m_ts >= b["start_at"]:
            if m.direction == "in":
                b["incoming"] += 1
            elif m.direction == "out":
                b["replies"] += 1
            is_hist = getattr(m, "is_historical", None)
            if is_hist is None and isinstance(getattr(m, "meta", None), dict):
                is_hist = m.meta.get("is_historical")
            if str(is_hist or "").strip().lower() in ("true", "1"):
                b["has_historical"] = True

    # Assigned property interactions line: unique people per bucket matched by property ID
    from . import assigned_reach

    raw_campaigns = assigned_reach._list_accessible_categories(account.id, now_utc)
    campaigns_out = [
        {
            "id": c["id"],
            "name": c["name"],
            "status": c["status"],
            "starts_at": c["starts_at"],
            "ends_at": c["ends_at"],
        }
        for c in raw_campaigns
    ]
    raw_bid = str(batch_id or "").strip().lower()
    if raw_bid == "none":
        selected_campaign: str | int = "none"
    elif raw_bid and raw_bid != "all" and raw_bid.isdigit():
        selected_campaign = int(raw_bid)
    else:
        selected_campaign = "all"

    selected_campaign_name = ""
    if isinstance(selected_campaign, int):
        hit = next((c for c in campaigns_out if c["id"] == selected_campaign), None)
        selected_campaign_name = hit["name"] if hit else f"Batch #{selected_campaign}"

    show_campaign_line = selected_campaign != "none" and bool(campaigns_out)
    bucket_assigned_clients: list[set[int]] = [set() for _ in range(len(buckets))]
    total_assigned_clients: set[int] = set()
    if show_campaign_line and buckets:
        # 1. Primary source: append-only client_property_records (attributed by property_id & assignment window)
        cpr_q = ClientPropertyRecord.query.filter(
            ClientPropertyRecord.agent_id == account.id,
            ClientPropertyRecord.was_assigned.is_(True),
            ClientPropertyRecord.occurred_at >= since_utc,
            ClientPropertyRecord.occurred_at < until_utc,
        )
        if isinstance(selected_campaign, int):
            cpr_q = cpr_q.filter(ClientPropertyRecord.batch_id == selected_campaign)
        for rec in cpr_q.all():
            occ = _as_utc(rec.occurred_at)
            if occ is None:
                continue
            for idx_b, b_item in enumerate(buckets):
                if b_item["start_at"] <= occ < b_item["end_at"]:
                    bucket_assigned_clients[idx_b].add(rec.client_id)
                    total_assigned_clients.add(rec.client_id)
                    break

        # 2. Also match any PropertyInquiry by property_code -> CentralProperty.id assigned in that window
        pa_q = (
            db.session.query(PropertyAssignment, CentralProperty.code)
            .join(CentralProperty, CentralProperty.id == PropertyAssignment.property_id)
            .filter(PropertyAssignment.agent_id == account.id)
        )
        if isinstance(selected_campaign, int):
            pa_q = pa_q.filter(PropertyAssignment.batch_id == selected_campaign)
        assigned_windows_by_code: dict[str, list[tuple[datetime, datetime | None]]] = defaultdict(list)
        for pa_row, p_code in pa_q.all():
            if p_code:
                assigned_windows_by_code[p_code.lower()].append((_as_utc(pa_row.starts_at), _as_utc(pa_row.ends_at)))

        if assigned_windows_by_code:
            inq_assigned_rows = PropertyInquiry.query.filter(
                PropertyInquiry.agent_id == account.id,
                PropertyInquiry.counts_for_analytics.is_(True),
                PropertyInquiry.inquired_at >= since_utc,
                PropertyInquiry.inquired_at < until_utc,
            ).all()
            for inq_r in inq_assigned_rows:
                wins = assigned_windows_by_code.get(str(inq_r.property_code or "").lower())
                if not wins:
                    continue
                occ = _as_utc(inq_r.inquired_at)
                if occ is None:
                    continue
                if any(s is not None and s <= occ and (e is None or occ < e) for s, e in wins):
                    for idx_b, b_item in enumerate(buckets):
                        if b_item["start_at"] <= occ < b_item["end_at"]:
                            bucket_assigned_clients[idx_b].add(inq_r.contact_id)
                            total_assigned_clients.add(inq_r.contact_id)
                            break

    serialized_buckets = []
    ok_points = 0
    has_data = False
    for idx_b, b in enumerate(buckets):
        b_start, b_end = b["start_at"], b["end_at"]
        camp_val: int | None = None
        if b_start >= now_utc:
            status = "future"
            inc, rep = None, None
        elif data_available_from is None or min(b_end, now_utc) <= data_available_from:
            status = "unavailable"
            inc, rep = None, None
        else:
            cov = _overlap_seconds(b_start, b_end, wa_down_intervals) / max(1.0, (b_end - b_start).total_seconds())
            if cov > 0.5:
                status = "whatsapp_down"
                inc, rep = None, None
            else:
                status = "ok"
                inc, rep = b["incoming"], b["replies"]
                if show_campaign_line:
                    camp_val = len(bucket_assigned_clients[idx_b])
                ok_points += 1
                if inc > 0 or rep > 0 or (camp_val is not None and camp_val > 0):
                    has_data = True
        serialized_buckets.append({
            "key": b["key"],
            "label": b["label"],
            "start_at": services.iso(b_start),
            "end_at": services.iso(b_end),
            "incoming": inc,
            "replies": rep,
            "assigned_people": camp_val,
            "campaign_messages": camp_val,
            "status": status,
            "has_historical": b["has_historical"],
        })

    bands = []
    for ev in wa_down_events + scrape_failed_events:
        ev_start = max(_as_utc(ev.start_at), since_utc)
        ev_end_raw = _as_utc(ev.end_at)
        ev_end = min(ev_end_raw, until_utc) if ev_end_raw is not None else min(now_utc, until_utc)
        if ev_end <= ev_start:
            continue
        bands.append({
            "kind": ev.kind,
            "start_at": services.iso(ev_start),
            "end_at": services.iso(ev_end),
            "ongoing": ev.end_at is None,
            "reason": ev.reason,
        })
    bands.sort(key=lambda x: x["start_at"])

    # Property inquiries table
    inq_rows = (
        PropertyInquiry.query.filter(
            PropertyInquiry.agent_id == account.id,
            PropertyInquiry.counts_for_analytics.is_(True),
            PropertyInquiry.inquired_at >= since_utc,
            PropertyInquiry.inquired_at < until_utc,
        )
        .order_by(PropertyInquiry.inquired_at.desc(), PropertyInquiry.id.desc())
        .all()
    )
    grouped_props: dict[str, dict] = {}
    for row in inq_rows:
        grp = grouped_props.get(row.property_code)
        inq_at = _as_utc(row.inquired_at)
        win_end = _as_utc(row.window_end_at)
        if grp is None:
            grp = {
                "property_code": row.property_code,
                "inquiries": 0,
                "replied": 0,
                "pending": 0,
                "unreplied": 0,
                "last_received_at": inq_at,
                "latest_conversation_id": row.conversation_id,
            }
            grouped_props[row.property_code] = grp
        grp["inquiries"] += 1
        if row.is_replied:
            grp["replied"] += 1
        elif now_utc < win_end:
            grp["pending"] += 1
        else:
            grp["unreplied"] += 1
        if inq_at > grp["last_received_at"]:
            grp["last_received_at"] = inq_at
            grp["latest_conversation_id"] = row.conversation_id

    prop_codes = list(grouped_props.keys())
    central_codes = set()
    entry_inv_map: dict[str, str] = {}
    if prop_codes:
        central_codes = {
            r[0]
            for r in db.session.query(CentralProperty.code)
            .filter(CentralProperty.code.in_(prop_codes), CentralProperty.status != "deleted")
            .all()
        }
        for e_code, inv_code in (
            db.session.query(InventoryEntry.code, Inventory.code)
            .join(Inventory, Inventory.id == InventoryEntry.inventory_id)
            .filter(InventoryEntry.code.in_(prop_codes), InventoryEntry.status == "active")
            .all()
        ):
            entry_inv_map[e_code] = inv_code

    properties_incomplete = bool(scrape_failed_events)
    properties_list = []
    for pcode, grp in grouped_props.items():
        p_denom = grp["replied"] + grp["unreplied"]
        p_pct = round(100.0 * grp["replied"] / p_denom, 1) if p_denom > 0 else None
        if pcode in central_codes:
            href = f"#workspace/{pcode}"
        elif pcode in entry_inv_map:
            href = f"#inventories/{entry_inv_map[pcode]}/{pcode}"
        else:
            href = f"#whatsapp/{grp['latest_conversation_id']}"
        properties_list.append({
            "property_code": pcode,
            "inquiries": grp["inquiries"],
            "replied": grp["replied"],
            "pending": grp["pending"],
            "denominator": p_denom,
            "response_rate_pct": p_pct,
            "last_received_at": services.iso(grp["last_received_at"]),
            "href": href,
            "incomplete": properties_incomplete,
        })

    properties_list.sort(key=lambda x: (-x["inquiries"], x["last_received_at"] or "", x["property_code"]))

    detail = {
        **summary,
        "timezone": range_info["timezone"],
        "range": range_info["range"],
        "start": range_info["start_date"].isoformat(),
        "end": range_info["end_date"].isoformat(),
        "data_available_from": services.iso(data_available_from) if data_available_from else None,
        "graph": {
            "bucket_unit": range_info["bucket_unit"],
            "availability": availability,
            "point_count": ok_points,
            "has_data": has_data,
            "buckets": serialized_buckets,
            "bands": bands,
            "campaigns": campaigns_out,
            "selected_campaign": selected_campaign,
            "selected_campaign_name": selected_campaign_name,
            "assigned_people_total": len(total_assigned_clients) if show_campaign_line else None,
        },
        "properties": properties_list,
        "properties_incomplete": properties_incomplete,
    }
    return detail, latency_samples


def get_agents_overview(
    range_key: str,
    anchor_date: date | None = None,
    now_utc: datetime | None = None,
    start_date: date | None = None,
) -> dict:
    range_info = resolve_range(range_key, anchor_date=anchor_date, now_utc=now_utc, start_date=start_date)
    accounts = (
        UserAccount.query.filter(UserAccount.role == "agent", UserAccount.status != "deleted")
        .order_by(UserAccount.display_name.asc(), UserAccount.id.asc())
        .all()
    )
    ctx = _load_agent_context(accounts)

    all_latency_samples: list[float] = []
    agents_out: list[dict] = []
    seen_unread_conv_ids: set[int] = set()
    total_live_unread = 0

    for acc in accounts:
        line = ctx["lines_by_agent"].get(acc.id)
        cp = ctx["checkpoints_by_line"].get(line.id) if line else None
        conv_tuples = ctx["convs_by_agent"].get(acc.id, [])
        for cid, _, unread_cnt, counts_flag in conv_tuples:
            if counts_flag and unread_cnt > 0 and cid not in seen_unread_conv_ids:
                seen_unread_conv_ids.add(cid)
                total_live_unread += 1
        summary, samples = _compute_agent_metrics(acc, line, cp, conv_tuples, range_info, include_detail=False)
        agents_out.append(summary)
        all_latency_samples.extend(samples)

    overall_median_latency = round(median(all_latency_samples)) if all_latency_samples else None

    eligible = []
    for ag in agents_out:
        received = ag["received_conversations"]
        rr = ag["response_rate"]
        denom = rr.get("denominator")
        answered = rr.get("answered")
        if received is not None and received >= BEST_AGENT_MIN_RECEIVED and denom and denom > 0 and answered is not None:
            eligible.append(ag)

    best_agent = None
    if eligible:
        eligible.sort(
            key=lambda a: (
                -(a["response_rate"]["answered"] / a["response_rate"]["denominator"]),
                a["median_latency_seconds"] if a["median_latency_seconds"] is not None else float("inf"),
                -(a["received_conversations"] or 0),
                a["account"]["code"],
            )
        )
        top = eligible[0]
        best_agent = {
            "code": top["account"]["code"],
            "name": top["account"]["name"],
            "response_rate_pct": top["response_rate"]["pct"],
            "answered": top["response_rate"]["answered"],
            "denominator": top["response_rate"]["denominator"],
            "median_latency_seconds": top["median_latency_seconds"],
            "received_conversations": top["received_conversations"],
        }

    from . import surveys
    ratings_by_agent = surveys.get_agent_rating_summaries(now=now_utc)
    id_by_code = {a.account_code: a.id for a in accounts}
    for row in agents_out:
        aid = id_by_code.get(row["account"]["code"])
        row["survey_rating"] = ratings_by_agent.get(aid) or {
            "avg_rating": None,
            "response_count": 0,
            "hidden_below_threshold": True,
            "min_threshold": surveys.AGENT_RATING_MIN_RESPONSES,
            "window_days": surveys.AGENT_RATING_WINDOW_DAYS,
        }

    return {
        "timezone": range_info["timezone"],
        "range": range_info["range"],
        "start": range_info["start_date"].isoformat(),
        "end": range_info["end_date"].isoformat(),
        "kpis": {
            "live_unread_conversations": total_live_unread,
            "overall_median_latency_seconds": overall_median_latency,
            "best_agent": best_agent,
            "best_agent_min_received": BEST_AGENT_MIN_RECEIVED,
        },
        "agents": agents_out,
    }


def get_agent_detail(
    account: UserAccount,
    range_key: str,
    anchor_date: date | None = None,
    now_utc: datetime | None = None,
    start_date: date | None = None,
    batch_id: str | int | None = None,
) -> dict:
    range_info = resolve_range(range_key, anchor_date=anchor_date, now_utc=now_utc, start_date=start_date)
    ctx = _load_agent_context([account])
    line = ctx["lines_by_agent"].get(account.id)
    cp = ctx["checkpoints_by_line"].get(line.id) if line else None
    conv_tuples = ctx["convs_by_agent"].get(account.id, [])
    detail, _ = _compute_agent_metrics(
        account, line, cp, conv_tuples, range_info, include_detail=True, batch_id=batch_id,
    )
    from . import surveys
    detail["survey_rating"] = surveys.get_agent_rating_summary(account.id, now=now_utc)
    return detail
