from collections import defaultdict, deque
from datetime import date, datetime, time, timedelta, timezone
from statistics import mean
from zoneinfo import ZoneInfo

from flask import Blueprint, jsonify, request
from sqlalchemy import case, func, or_

from .. import messaging as ms, permissions, services
from ..auth import current_user, login_required, owner_required
from ..extensions import db
from ..models import (ActivityEvent, AuditLog, CentralProperty, ClientContact, Conversation, Inventory,
                      InventoryEntry, Lead, Message, PropertyChange, Task, UserAccount, WhatsAppPhoneNumber, utcnow)

bp = Blueprint("dashboard", __name__, url_prefix="/api")
CAIRO = ZoneInfo("Africa/Cairo")

def _as_utc(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _standout_buckets(rows, key):
    ranked = sorted((row[key] for row in rows), reverse=True)
    peak, second = ranked[0], ranked[1] if len(ranked) > 1 else 0
    if peak < 2 or peak < second * 1.4:
        return []
    return [row["key"] for row in rows if row[key] == peak]


def _period_peak_summary(rows):
    summaries = []
    for key, label in (("incoming", "incoming"), ("replies", "response")):
        ranked = sorted((row[key] for row in rows), reverse=True)
        peak, second = ranked[0], ranked[1] if len(ranked) > 1 else 0
        if peak >= 2 and peak >= second * 1.4:
            row = next(item for item in rows if item[key] == peak)
            unit = "day" if len(row["key"]) == 10 else "month"
            summaries.append(f"Peak {label} {unit}: {row['label']} ({peak})")
    return " · ".join(summaries) if summaries else "No standout peak in this period"


def _hour_range(hours):
    hours = sorted(set(hours))
    if not hours:
        return None
    groups = []
    for hour in hours:
        if not groups or hour > groups[-1][-1] + 1:
            groups.append([hour])
        else:
            groups[-1].append(hour)
    label = lambda hour: datetime.combine(date.min, time(hour)).strftime("%I %p").lstrip("0")
    return ", ".join(f"{label(group[0])}–{label((group[-1] + 1) % 24)}" for group in groups)


def _monitoring_window(period, anchor):
    if period == "day":
        start = anchor
        bucket = "hour"
    elif period == "month":
        start = anchor.replace(day=1)
        next_month = date(anchor.year + (anchor.month == 12), anchor.month % 12 + 1, 1)
        end_exclusive = next_month
        bucket = "day"
    elif period == "6months":
        absolute_month = anchor.year * 12 + anchor.month - 1 - 5
        start = date(absolute_month // 12, absolute_month % 12 + 1, 1)
        bucket = "month"
    else:
        start = anchor.replace(month=1, day=1)
        bucket = "month"
    days = (anchor - start).days + 1
    if period != "month":
        end_exclusive = anchor + timedelta(days=1)
    return start, end_exclusive, days, bucket


def _bucket_rows(start, end_exclusive, bucket):
    rows = []
    if bucket == "hour":
        return [{"key": hour, "label": datetime.combine(start, time(hour)).strftime("%I %p").lstrip("0"),
                 "incoming": 0, "replies": 0} for hour in range(24)]
    current = start
    while current < end_exclusive:
        if bucket == "day":
            key = current.isoformat()
            label = str(current.day)
            current += timedelta(days=1)
        else:
            key = f"{current.year:04d}-{current.month:02d}"
            label = current.strftime("%b %Y")
            current = current.replace(day=1)
            current = date(current.year + (current.month == 12), current.month % 12 + 1, 1)
        rows.append({"key": key, "label": label, "incoming": 0, "replies": 0})
    return rows


@bp.get("/dashboard")
@login_required
def dashboard():
    u = current_user()
    granted = permissions.effective(u)
    out = {"account": services.serialize(u),
           "permissions": [{"key": p["key"], "label": p["label"]} for p in permissions.CATALOG if p["key"] in granted]}
    from .. import properties as pr
    props = pr.list_properties(u, {"per_page": "5", "sort": "updated_at", "status": "published", "availability": "available"})
    inv = Inventory.query.filter_by(account_id=u.id, status="active")
    pending = Task.query.filter(Task.status != "done", Task.kind == "task", Task.is_draft.is_(False))
    pending = pending if u.role == "owner" else pending.filter((Task.account_id == u.id) | Task.shared_with.contains([u.account_code]))
    visible_ids = ms.visible_conversations_query(u).with_entities(Conversation.id)
    if u.role == "owner":
        owner_line = ms.own_line(u)
        if owner_line:
            visible_ids = visible_ids.union(Conversation.query.filter_by(number_id=owner_line.id).with_entities(Conversation.id))
    visible_conversations = Conversation.query.filter(Conversation.id.in_(visible_ids))
    unread_conversations = visible_conversations.filter(Conversation.unread_count > 0)
    recent_conversations = (visible_conversations
                            .order_by(Conversation.last_message_at.desc().nulls_last(), Conversation.id.desc())
                            .limit(4).all())
    recent_chats = []
    if recent_conversations:
        conv_ids = [c.id for c in recent_conversations]
        last_ranked = (db.session.query(
            Message.id.label("message_id"),
            func.row_number().over(
                partition_by=Message.conversation_id,
                order_by=(Message.timestamp.desc(), Message.id.desc()),
            ).label("position"),
        ).filter(Message.conversation_id.in_(conv_ids)).subquery())
        last_by_conv = {
            m.conversation_id: m
            for m in db.session.query(Message).join(last_ranked, last_ranked.c.message_id == Message.id)
            .filter(last_ranked.c.position == 1).all()
        }
        contacts = {row.id: row for row in ClientContact.query.filter(
            ClientContact.id.in_({c.contact_id for c in recent_conversations})).all()}
        lines = {row.id: row for row in WhatsAppPhoneNumber.query.filter(
            WhatsAppPhoneNumber.id.in_({c.number_id for c in recent_conversations})).all()}
        acc_ids = {c.assigned_account_id for c in recent_conversations if c.assigned_account_id}
        acc_ids.update(line.agent_id for line in lines.values() if line.agent_id)
        accounts_map = {row.id: row for row in UserAccount.query.filter(UserAccount.id.in_(acc_ids or {-1})).all()}
        for conversation in recent_conversations:
            line = lines.get(conversation.number_id)
            recent_chats.append(ms.serialize_conversation(
                conversation,
                last_by_conv.get(conversation.id),
                contact=contacts.get(conversation.contact_id),
                agent=accounts_map.get(conversation.assigned_account_id),
                line=line,
                line_agent=accounts_map.get(line.agent_id) if line and line.agent_id else None,
            ))
    today_cairo = utcnow().astimezone(CAIRO).date()
    today_start_utc = datetime.combine(today_cairo, time.min, tzinfo=CAIRO).astimezone(timezone.utc)
    overdue = pending.filter(Task.due_date.isnot(None), Task.due_date < today_cairo).count()
    leads_query = Lead.query.filter(Lead.created_at >= today_start_utc)
    if u.role != "owner":
        leads_query = leads_query.filter(Lead.conversation_id.in_(visible_ids))
    todays_leads = leads_query.count()
    prop_codes = [p["code"] for p in props["items"]]
    changes_by_code = pr.last_changes_by_code(u, prop_codes)
    unread_hq_events = ActivityEvent.query.filter(
        ActivityEvent.account_id == u.id,
        ActivityEvent.read_at.is_(None),
        or_(ActivityEvent.type.like("property.%"), ActivityEvent.property_code.isnot(None)),
    ).order_by(ActivityEvent.id.desc()).all()
    recent_changed_props = [p for p in props["items"] if changes_by_code.get(p["code"])]
    hq_updates_count = len(unread_hq_events) if unread_hq_events else len(recent_changed_props)
    if unread_hq_events:
        hq_update_summary = unread_hq_events[0].description
    elif recent_changed_props:
        latest_prop = recent_changed_props[0]
        hq_update_summary = f"Updated: {latest_prop['title']}"
    else:
        hq_update_summary = "No recent HQ updates"

    unread_agent_messages = 0
    if u.role == "owner":
        agent_ids = [row.id for row in UserAccount.query.filter(
            UserAccount.role == "agent", UserAccount.status != "deleted"
        ).all()]
        agent_line_ids = [row.id for row in WhatsAppPhoneNumber.query.filter(
            WhatsAppPhoneNumber.agent_id.in_(agent_ids)
        ).all()] if agent_ids else []
        agent_conv_filters = []
        if agent_ids:
            agent_conv_filters.append(Conversation.assigned_account_id.in_(agent_ids))
        if agent_line_ids:
            agent_conv_filters.append(Conversation.number_id.in_(agent_line_ids))
        if agent_conv_filters:
            unread_agent_messages = int(db.session.query(
                func.coalesce(func.sum(Conversation.unread_count), 0)
            ).filter(or_(*agent_conv_filters), Conversation.unread_count > 0).scalar() or 0)

    wa_provider = str(services.get_setting("whatsapp_provider", "official") or "official").strip().lower()
    if wa_provider not in ("official", "evolution"):
        wa_provider = "official"
    out["overview"] = {
        "inventories": inv.count(),
        "linked_entries": InventoryEntry.query.filter_by(account_id=u.id, status="active").count(),
        "properties_available": props["total"],
        "hq_updates": hq_updates_count,
        "hq_update_summary": hq_update_summary,
        "unread_agent_messages": unread_agent_messages,
        "recent_properties": [{"code": p["code"], "title": p["title"], "updated_at": p["updated_at"],
                               "updated_by": changes_by_code.get(p["code"])} for p in props["items"]],
        "pending_tasks": pending.count(),
        "overdue_tasks": overdue,
        "unread_events": ActivityEvent.query.filter_by(account_id=u.id, read_at=None).count(),
        "unread_conversations": unread_conversations.count(),
        "todays_leads": todays_leads,
        "recent_chats": recent_chats,
        "whatsapp_provider": wa_provider,
    }
    if u.role == "owner":
        counts = dict(db.session.query(UserAccount.status, func.count()).filter(
            UserAccount.role == "agent").group_by(UserAccount.status).all())
        recent = AuditLog.query.order_by(AuditLog.id.desc()).limit(8).all()
        out["owner"] = {
            "agents": {"active": counts.get("active", 0), "disabled": counts.get("disabled", 0)},
            "recent_activity": [{"id": a.id, "action": a.action, "actor_code": a.actor_code,
                                 "target_id": a.target_id, "created_at": services.iso(a.created_at)}
                                for a in recent],
            "whatsapp_provider": wa_provider,
        }
    return jsonify(out)


@bp.get("/dashboard/whatsapp-monitoring")
@owner_required
def whatsapp_monitoring():
    period = request.args.get("period", "month")
    if period not in {"day", "month", "6months", "year"}:
        return jsonify(error={"code": "invalid_period", "message": "Choose day, month, 6months or year."}), 400
    accounts = (UserAccount.query.filter(UserAccount.role == "agent", UserAccount.status != "deleted")
                .order_by(UserAccount.display_name, UserAccount.id).all())
    now = _as_utc(utcnow())
    local_today = now.astimezone(CAIRO).date()
    requested_anchor = request.args.get("end")
    try:
        anchor = date.fromisoformat(requested_anchor) if requested_anchor else local_today
    except ValueError:
        return jsonify(error={"code": "invalid_date", "message": "Choose a valid date in YYYY-MM-DD format."}), 400
    if anchor > local_today:
        return jsonify(error={"code": "invalid_date", "message": "The monitoring date cannot be in the future."}), 400
    start_day, end_day, period_days, bucket = _monitoring_window(period, anchor)
    since_local = datetime.combine(start_day, time.min, tzinfo=CAIRO)
    since = since_local.astimezone(timezone.utc)
    until = datetime.combine(anchor + timedelta(days=1), time.min, tzinfo=CAIRO).astimezone(timezone.utc)
    account_ids = [a.id for a in accounts]
    lines_by_agent = {}
    conv_ids_by_account = defaultdict(set)
    unread_by_account = defaultdict(int)
    if account_ids:
        for ln in WhatsAppPhoneNumber.query.filter(
            WhatsAppPhoneNumber.agent_id.in_(account_ids),
            WhatsAppPhoneNumber.active.is_(True),
        ).all():
            lines_by_agent.setdefault(ln.agent_id, ln)
        effective_owner = func.coalesce(Conversation.assigned_account_id, WhatsAppPhoneNumber.agent_id)
        for cid, assigned_id, unread_cnt in db.session.query(
            Conversation.id, effective_owner, Conversation.unread_count
        ).outerjoin(WhatsAppPhoneNumber, WhatsAppPhoneNumber.id == Conversation.number_id).filter(
            effective_owner.in_(account_ids)
        ).all():
            conv_ids_by_account[assigned_id].add(cid)
            if unread_cnt and unread_cnt > 0:
                unread_by_account[assigned_id] += 1
    results = []
    for account in accounts:
        line = lines_by_agent.get(account.id)
        line_status = ms.setup_state(line) if line else {"complete": False, "last_webhook_at": None}
        conversation_ids = conv_ids_by_account[account.id]
        unread_chats = unread_by_account[account.id]
        msg_filters = [Message.sent_by_code == account.account_code]
        if conversation_ids:
            msg_filters.append(Conversation.id.in_(conversation_ids))
        messages = (Message.query.join(Conversation, Conversation.id == Message.conversation_id)
                    .filter(Message.timestamp >= since, Message.timestamp < until, or_(*msg_filters))
                    .order_by(Message.timestamp, Message.id).all())
        activity = _bucket_rows(start_day, end_day, bucket)
        activity_index = {row["key"]: row for row in activity}
        incoming_count = outgoing_count = response_count = 0
        pending_inbound, response_seconds = defaultdict(deque), []
        if conversation_ids:
            last_out_subq = (
                db.session.query(
                    Message.conversation_id.label("conversation_id"),
                    func.max(Message.timestamp).label("last_out_ts"),
                )
                .filter(
                    Message.conversation_id.in_(conversation_ids),
                    Message.direction == "out",
                    Message.msg_type != "reaction",
                    Message.status != "failed",
                    Message.timestamp < since,
                    or_(
                        Message.sent_by_code == account.account_code,
                        Message.source != "ai",
                    ),
                )
                .group_by(Message.conversation_id)
                .subquery()
            )
            unanswered_before_period = (
                db.session.query(Message)
                .outerjoin(last_out_subq, last_out_subq.c.conversation_id == Message.conversation_id)
                .filter(
                    Message.conversation_id.in_(conversation_ids),
                    Message.direction == "in",
                    Message.msg_type != "reaction",
                    Message.timestamp < since,
                    or_(
                        last_out_subq.c.last_out_ts.is_(None),
                        Message.timestamp > last_out_subq.c.last_out_ts,
                    ),
                )
                .order_by(Message.conversation_id, Message.timestamp, Message.id)
                .all()
            )
            for message in unanswered_before_period:
                pending_inbound[message.conversation_id].append(_as_utc(message.timestamp))
        latest_received = (Message.query.join(Conversation, Conversation.id == Message.conversation_id)
                          .filter(Conversation.id.in_(conversation_ids or {-1}), Message.direction == "in")
                          .order_by(Message.timestamp.desc(), Message.id.desc()).first())
        latest_sent = (Message.query.join(Conversation, Conversation.id == Message.conversation_id)
                       .filter(Message.direction == "out",
                               or_(Message.sent_by_code == account.account_code,
                                   Conversation.id.in_(conversation_ids or {-1})))
                       .order_by(Message.timestamp.desc(), Message.id.desc()).first())
        for message in messages:
            if message.msg_type == "reaction" or message.status == "failed":
                continue
            message_at = _as_utc(message.timestamp)
            local_timestamp = message_at.astimezone(CAIRO)
            in_period = since <= message_at < until
            if message.direction == "in" and message.conversation_id in conversation_ids:
                if in_period:
                    incoming_count += 1
                    bucket_key = local_timestamp.hour if bucket == "hour" else (
                        local_timestamp.date().isoformat() if bucket == "day"
                        else local_timestamp.strftime("%Y-%m"))
                    activity_index[bucket_key]["incoming"] += 1
                pending_inbound[message.conversation_id].append(message_at)
            elif message.direction == "out":
                is_agent_response = (
                    message.sent_by_code == account.account_code
                    or (message.conversation_id in conversation_ids and message.source != "ai" and not message.sent_by_code)
                )
                counts_for_account = is_agent_response or (message.source == "ai" and message.conversation_id in conversation_ids)
                if in_period and counts_for_account:
                    outgoing_count += 1
                    bucket_key = local_timestamp.hour if bucket == "hour" else (
                        local_timestamp.date().isoformat() if bucket == "day"
                        else local_timestamp.strftime("%Y-%m"))
                    if is_agent_response:
                        activity_index[bucket_key]["replies"] += 1
                        response_count += 1
                if is_agent_response:
                    inbound_queue = pending_inbound[message.conversation_id]
                    while inbound_queue and inbound_queue[0] > message_at:
                        inbound_queue.popleft()
                    inbound_at = inbound_queue.popleft() if inbound_queue else None
                    # Everything above a user's or agent's message is considered read/answered
                    while inbound_queue and inbound_queue[0] <= message_at:
                        inbound_queue.popleft()
                    if in_period and inbound_at and message_at >= inbound_at:
                        response_seconds.append((message_at - inbound_at).total_seconds())
                elif message.source == "ai" and message.conversation_id in conversation_ids:
                    inbound_queue = pending_inbound[message.conversation_id]
                    while inbound_queue and inbound_queue[0] <= message_at:
                        inbound_queue.popleft()
        peaks = {"incoming": _standout_buckets(activity, "incoming"),
                 "replies": _standout_buckets(activity, "replies")}
        webhook_at = None
        if line_status["last_webhook_at"]:
            try:
                webhook_at = datetime.fromisoformat(line_status["last_webhook_at"])
            except ValueError:
                webhook_at = None
        activity_times = [_as_utc(message.timestamp) for message in (latest_received, latest_sent) if message]
        if webhook_at:
            activity_times.append(_as_utc(webhook_at))
        total_messages = incoming_count + outgoing_count
        results.append({
            "account": {"id": account.account_code, "name": account.display_name, "status": account.status},
            "connection": "connected" if line_status["complete"] else "disconnected",
            "last_webhook_at": line_status["last_webhook_at"],
            "last_activity": services.iso(max(activity_times)) if activity_times else None,
            "unread_chats": unread_chats,
            "response_latency_seconds": round(mean(response_seconds)) if response_seconds else None,
            "response_latency_samples": len(response_seconds),
            "response_speed_seconds": round(mean(response_seconds)) if response_seconds else None,
            "response_speed_samples": len(response_seconds),
            "average_daily_messages": round(total_messages / period_days, 1),
            "daily_message_window_days": period_days,
            "average_daily_incoming": round(incoming_count / period_days, 1),
            "response_count": response_count,
            "daily_received": incoming_count,
            "daily_sent": outgoing_count,
            "activity": activity,
            "activity_bucket": bucket,
            "peak_buckets": peaks,
            "peak_summary": _peak_summary(activity, peaks) if bucket == "hour" else _period_peak_summary(activity),
        })
    return jsonify(accounts=results, timezone="Africa/Cairo", period=period, end=anchor.isoformat(),
                   start=start_day.isoformat(), period_days=period_days,
                   measured_since=services.iso(since))


def _peak_summary(hourly, peaks):
    incoming = _hour_range(peaks["incoming"])
    replies = _hour_range(peaks["replies"])
    summary = []
    if incoming:
        summary.append(f"Peak incoming hour: {incoming}")
    if replies:
        summary.append(f"Peak response hour: {replies}")
    return " · ".join(summary) if summary else "No standout peak hour"
