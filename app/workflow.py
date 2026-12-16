"""Activity events, tasks and announcements."""
from datetime import date
from zoneinfo import ZoneInfo

from . import services
from .errors import ApiError
from .extensions import db
from .models import (ActivityEvent, Announcement, AnnouncementRecipient, CentralProperty, InventoryEntry, Task, UserAccount, utcnow)
from .permissions import can

TASK_STATUS = ("open", "in_progress", "done")
PRIORITY = ("low", "normal", "high")
CAIRO = ZoneInfo("Africa/Cairo")


# ---------------- activity ----------------
def emit(recipients, type_, description, link=None, property_code=None, actor=None, *, meta=None, allow_self=False):
    """Queue one event per recipient in the current transaction. Never emits to the actor unless allow_self=True."""
    seen = set()
    meta_dict = dict(meta) if isinstance(meta, dict) else {}
    for u in recipients or []:
        if u is None or u.id in seen or u.status != "active" or (not allow_self and actor is not None and u.id == actor.id):
            continue
        seen.add(u.id)
        db.session.add(ActivityEvent(account_id=u.id, type=type_, description=description[:300], link=link,
                                     property_code=property_code, related_account_code=actor.account_code if actor else None,
                                     meta=meta_dict))


def owner_account():
    return UserAccount.query.filter_by(role="owner").first()


def serialize_event(ev):
    return {"id": ev.id, "type": ev.type, "description": ev.description, "link": ev.link, "property_code": ev.property_code,
            "account": ev.related_account_code, "meta": ev.meta if isinstance(ev.meta, dict) else {},
            "created_at": services.iso(ev.created_at), "read": ev.read_at is not None}


def _incoming_whatsapp_summary(actor):
    """Lightweight summary of unread incoming WhatsApp messages visible to `actor`."""
    if not can(actor, "whatsapp.view_assigned"):
        return 0, [], []
    from sqlalchemy import func, or_
    from urllib.parse import urlparse
    from . import leads, messaging as ms
    from .models import ClientContact, Conversation, Message, MessageMedia, WhatsAppPhoneNumber

    if actor.role == "owner":
        # Owners receive notifications for their own dedicated WhatsApp line(s), chats directly
        # assigned to them, and unassigned shared-line chats — regardless of which inbox they
        # last inspected inside #whatsapp.
        own_lines = db.session.query(WhatsAppPhoneNumber.id).filter(WhatsAppPhoneNumber.agent_id == actor.id)
        shared_lines = db.session.query(WhatsAppPhoneNumber.id).filter(WhatsAppPhoneNumber.agent_id.is_(None))
        vis_q = Conversation.query.filter(
            or_(
                Conversation.number_id.in_(own_lines),
                (Conversation.assigned_account_id == actor.id) & Conversation.number_id.in_(shared_lines),
                Conversation.assigned_account_id.is_(None) & Conversation.number_id.in_(shared_lines),
            )
        )
    else:
        vis_q = ms.visible_conversations_query(actor)

    total_unread = int(
        vis_q.with_entities(func.coalesce(func.sum(Conversation.unread_count), 0)).scalar() or 0
    )
    all_unread_ids = [
        int(row[0])
        for row in vis_q.filter(Conversation.unread_count > 0).with_entities(Conversation.id).all()
    ]
    unread_convs = (
        vis_q.filter(Conversation.unread_count > 0)
        .order_by(Conversation.last_message_at.desc().nullslast())
        .limit(15)
        .all()
    )
    if not unread_convs:
        return total_unread, [], all_unread_ids

    conv_ids = [c.id for c in unread_convs]
    contacts = {
        x.id: x for x in ClientContact.query.filter(ClientContact.id.in_([c.contact_id for c in unread_convs])).all()
    }
    line_ids = [c.number_id for c in unread_convs if c.number_id]
    lines = {
        x.id: x for x in WhatsAppPhoneNumber.query.filter(WhatsAppPhoneNumber.id.in_(line_ids)).all()
    } if line_ids else {}
    agent_ids = {l.agent_id for l in lines.values() if l.agent_id} | {c.assigned_account_id for c in unread_convs if c.assigned_account_id}
    agents = {
        x.id: x for x in UserAccount.query.filter(UserAccount.id.in_(agent_ids)).all()
    } if agent_ids else {}

    recent_in = (
        Message.query.filter(
            Message.conversation_id.in_(conv_ids),
            Message.direction == "in",
            Message.msg_type != "reaction",
            Message.status != "read",
        )
        .order_by(Message.timestamp.desc(), Message.id.desc())
        .limit(40)
        .all()
    )
    msg_ids = [m.id for m in recent_in]
    media_by_msg = {}
    if msg_ids:
        for mm in MessageMedia.query.filter(MessageMedia.message_id.in_(msg_ids)).all():
            media_by_msg.setdefault(mm.message_id, mm)

    conv_map = {c.id: c for c in unread_convs}
    items = []
    for m in recent_in:
        meta = m.meta if isinstance(m.meta, dict) else {}
        if meta.get("deleted_on_whatsapp") or meta.get("is_historical"):
            continue
        c = conv_map.get(m.conversation_id)
        if not c:
            continue
        ct = contacts.get(c.contact_id)
        line = lines.get(c.number_id)
        line_agent = agents.get(line.agent_id) if line and line.agent_id else None
        assigned_agent = agents.get(c.assigned_account_id) if c.assigned_account_id else None
        inbox_agent = line_agent or assigned_agent
        inbox_code = inbox_agent.account_code if inbox_agent else ""
        channel_label = (line_agent.display_name if line_agent else None) or (assigned_agent.display_name if assigned_agent else "")
        avatar_url = ""
        if ct and getattr(ct, "avatar_stored_name", ""):
            ver = int(ct.avatar_updated_at.timestamp()) if getattr(ct, "avatar_updated_at", None) else 1
            avatar_url = f"/api/whatsapp/conversations/{c.id}/avatar?v={ver}"
            if actor.role == "owner" and inbox_code:
                avatar_url += f"&agent={inbox_code}"
        mm = media_by_msg.get(m.id)
        link_domain = ""
        if m.body:
            urls = leads.extract_urls(m.body)
            if urls:
                try:
                    link_domain = urlparse(urls[0]).netloc.lower().removeprefix("www.")
                except Exception:
                    link_domain = ""
        items.append({
            "id": m.id,
            "conversation_id": c.id,
            "contact_name": ct.label if ct else f"Chat #{c.id}",
            "contact_phone": ct.phone if ct else "",
            "avatar_url": avatar_url,
            "body": (m.body or "")[:240],
            "type": m.msg_type or "text",
            "media_filename": (mm.filename if mm else "") or "",
            "media_duration": meta.get("duration") or meta.get("seconds") or None,
            "link_domain": link_domain,
            "timestamp": services.iso(m.timestamp or m.created_at),
            "unread_count": int(c.unread_count or 0),
            "channel_label": channel_label if actor.role == "owner" else "",
            "agent_code": inbox_code if actor.role == "owner" else "",
        })
    return total_unread, items, all_unread_ids


def list_events(actor, args):
    q = ActivityEvent.query.filter_by(account_id=actor.id)  # only ever the caller's own events
    if args.get("unread") == "1":
        q = q.filter(ActivityEvent.read_at.is_(None))
    if args.get("after", "").isdigit():
        q = q.filter(ActivityEvent.id > int(args["after"]))
    rows = q.order_by(ActivityEvent.id.desc()).limit(50).all()
    unread = ActivityEvent.query.filter_by(account_id=actor.id, read_at=None).count()
    wa_unread, incoming, unread_conv_ids = _incoming_whatsapp_summary(actor)
    return {
        "items": [serialize_event(e) for e in rows],
        "unread": unread,
        "whatsapp_unread": wa_unread,
        "incoming_messages": incoming,
        "unread_conversation_ids": unread_conv_ids,
    }


def mark_read(actor, data):
    q = ActivityEvent.query.filter_by(account_id=actor.id, read_at=None)
    if isinstance(data, dict) and isinstance(data.get("ids"), list):
        ids = [i for i in data["ids"] if isinstance(i, int) and not isinstance(i, bool) and i > 0]
        q = q.filter(ActivityEvent.id.in_(ids))
    elif not (isinstance(data, dict) and data.get("all") is True):
        raise ApiError(400, "invalid_request", "Provide ids or all=true.")
    q.update({"read_at": utcnow()}, synchronize_session=False)
    db.session.commit()


# ---------------- tasks ----------------
def task_visible(actor, t):
    if t.is_draft:
        return t.creator_code == actor.account_code  # a draft is private to its author, the owner included
    if actor.role == "owner":
        return True  # administrative visibility
    if t.kind == "note":
        return t.account_id == actor.id  # a note belongs to the account that wrote it, nobody else
    return t.account_id == actor.id or actor.account_code in (t.shared_with or [])


def get_task(actor, task_id):
    t = db.session.get(Task, task_id)
    if not t or not task_visible(actor, t):
        raise ApiError(404, "not_found", "Task not found.")
    return t


def _name(code, names=None):
    if names is not None and code in names:
        return names[code]
    u = UserAccount.query.filter_by(account_code=code).first()
    return u.display_name if u else code


def serialize_task(t, *, owners=None, names=None):
    owner = owners[t.account_id] if owners and t.account_id in owners else db.session.get(UserAccount, t.account_id)
    return {"kind": t.kind, "creator_name": _name(t.creator_code, names),
            "forwarded_by": t.forward_history[-1]["by"] if t.forward_history else None,
            "forwarded_by_name": _name(t.forward_history[-1]["by"], names) if t.forward_history else None,
            "forward_history": [{"by": h["by"], "by_name": _name(h["by"], names), "to": h["to"], "to_name": _name(h["to"], names), "at": h["at"]} for h in t.forward_history or []],
            "id": t.id, "title": t.title, "description": t.description, "account": owner.account_code,
            "account_name": owner.display_name, "creator": t.creator_code, "property_code": t.property_code,
            "due_date": t.due_date.isoformat() if t.due_date else None, "status": t.status, "is_draft": t.is_draft, "draft_target": t.draft_target,
            "completed_at": services.iso(t.completed_at), "checklist": t.checklist, "notes": t.notes,
            "shared_with": t.shared_with, "created_at": services.iso(t.created_at),
            "overdue": bool(t.due_date and t.status != "done" and t.due_date < utcnow().astimezone(CAIRO).date())}


def property_reference(actor, target, code):
    """The canonical code of a property a task may point at, or None. Enforced here, so a hand-typed ID or a direct API
    call cannot reference what the sender or the assigned account may not see. Inventory entries belong to one account."""
    from .properties import visible_to
    p = CentralProperty.query.filter_by(code=code).first()
    if p and p.status != "deleted":
        return p.code if visible_to(actor, p) and visible_to(target, p) else None
    e = InventoryEntry.query.filter_by(code=code, status="active").first()
    if e and e.account_id == actor.id == target.id:
        return e.code
    return None


def referenceable_properties(actor, target, term=""):
    """What the property picker may offer: only properties the sender and the assigned account can both see."""
    from . import properties as pr
    out = []
    items = pr.list_properties(actor, {"q": term, "per_page": "40"})["items"]
    if items:
        rows_by_code = {
            r.code: r
            for r in CentralProperty.query.filter(CentralProperty.code.in_([p["code"] for p in items])).all()
        }
        for p in items:
            row = rows_by_code.get(p["code"])
            if row and pr.visible_to(target, row):
                out.append({"code": p["code"], "title": p["title"], "where": "HQ Inventory"})
    if target.id == actor.id:
        q = InventoryEntry.query.filter_by(account_id=actor.id, status="active")
        if term:
            q = q.filter(InventoryEntry.title.ilike(f"%{term}%") | InventoryEntry.code.ilike(f"%{term}%"))
        out += [{"code": e.code, "title": e.title or e.code, "where": "My inventory"} for e in q.limit(40)]
    return out[:60]


def _apply_task(t, data, actor, errors, target):
    if "title" in data:
        t.title = services.check_text(data, "title", 160, errors, required=True) or t.title
    if "description" in data:
        t.description = services.check_text(data, "description", 5000, errors)
    if "notes" in data:
        t.notes = services.check_text(data, "notes", 5000, errors)
    if "due_date" in data:
        try:
            t.due_date = date.fromisoformat(data["due_date"]) if data["due_date"] else None
        except (TypeError, ValueError):
            errors["due_date"] = "Use the date format YYYY-MM-DD."
    if "status" in data:
        if data["status"] in TASK_STATUS:
            if data["status"] == "done" and t.status != "done":
                t.completed_at = utcnow()
            elif data["status"] != "done":
                t.completed_at = None
            t.status = data["status"]
        else:
            errors["status"] = "Choose open, in_progress or done."
    if "checklist" in data:
        cl = data["checklist"]
        if (isinstance(cl, list) and len(cl) <= 50 and all(isinstance(i, dict) and isinstance(i.get("text"), str)
                                                          and 0 < len(i["text"].strip()) <= 200 for i in cl)):
            t.checklist = [{"text": i["text"].strip(), "done": bool(i.get("done"))} for i in cl]
        else:
            errors["checklist"] = "Provide up to 50 items with text."
    if "property_code" in data:
        code = data["property_code"]
        if not code:
            t.property_code = None
        else:
            ok = property_reference(actor, target, code) if isinstance(code, str) else None
            if not ok:
                errors["property_code"] = "Choose a property you and the assigned account are allowed to see."
            else:
                t.property_code = ok
    if "shared_with" in data and (actor.role == "owner" or t.creator_code == actor.account_code):
        codes = data["shared_with"]
        rows = UserAccount.query.filter(UserAccount.account_code.in_(codes), UserAccount.status == "active").all() \
            if isinstance(codes, list) and all(isinstance(c, str) for c in codes) else None
        if rows is None or len(rows) != len(set(codes)):
            errors["shared_with"] = "Share only with active accounts."
        else:
            t.shared_with = sorted(u.account_code for u in rows if u.id != t.account_id)


def create_task(actor, data):
    data = services._body(data)
    target = actor
    kind = "note" if data.get("kind") == "note" else "task"
    if kind == "note":  # a note is always the writer's own: never assigned or shared
        data = {k: v for k, v in data.items() if k in ("title", "description", "kind")}
    if data.get("account") and data["account"] != actor.account_code:
        if actor.role != "owner":
            raise ApiError(403, "forbidden", "You can only create tasks for your own account.")
        target = UserAccount.query.filter_by(account_code=data["account"], status="active").first()
        if not target:
            services._fail({"account": "Choose an active account."})
    if not can(actor, "task.create"):
        raise ApiError(403, "forbidden", "You do not have permission to create tasks.")
    errors = {}
    if not str(data.get("title") or "").strip():
        errors["title"] = "This field is required."
    draft = data.get("draft") is True and kind == "task"
    if draft:
        errors.pop("title", None)
        if not str(data.get("title") or "").strip():
            data = {**data, "title": "Untitled draft"}
        # a draft stays with its author, whoever it is meant for
        t = Task(account_id=actor.id, creator_code=actor.account_code, title="", kind=kind, forward_history=[], is_draft=True,
                 draft_target=target.account_code if target.id != actor.id else None)
    else:
        t = Task(account_id=target.id, creator_code=actor.account_code, title="", kind=kind, forward_history=[])
    _apply_task(t, data, actor, errors, target)
    if errors:
        services._fail(errors)
    db.session.add(t)
    db.session.flush()
    services.audit("task.draft" if draft else "task.create", actor, "task", str(t.id), {"account": target.account_code, "title": t.title})
    if draft:
        db.session.commit()
        return t
    if kind == "task":
        emit([target], "task.created", f"New task: {t.title}", "#tasks", t.property_code, actor)
    emit(UserAccount.query.filter(UserAccount.account_code.in_(t.shared_with or [])).all(), "task.shared",
         f"A task was shared with you: {t.title}", "#tasks", t.property_code, actor)
    db.session.commit()
    return t


def update_task(actor, t, data):
    data = services._body(data)
    if not can(actor, "task.manage_own") and actor.role != "owner":
        raise ApiError(403, "forbidden", "You do not have permission to update tasks.")
    was_done = t.status == "done"
    errors = {}
    forward_to = data.pop("forward_to", None) if isinstance(data, dict) else None
    submit = data.pop("submit", False) is True if isinstance(data, dict) else False
    if t.is_draft and t.creator_code != actor.account_code:
        raise ApiError(404, "not_found", "Task not found.")
    if t.kind == "note":
        data = {k: v for k, v in data.items() if k in ("title", "description")}
        if actor.role != "owner" and t.account_id != actor.id:
            raise ApiError(404, "not_found", "Task not found.")
    _apply_task(t, data, actor, errors, db.session.get(UserAccount, t.account_id))
    if errors:
        services._fail(errors)
    if submit and t.is_draft:
        submit_draft(actor, t)
        return t
    if forward_to and t.kind == "task":
        forward_task(actor, t, forward_to)
    done_now = t.status == "done" and not was_done
    services.audit("task.complete" if done_now else "task.update", actor, "task", str(t.id), {"fields": sorted(data)})
    interested = [db.session.get(UserAccount, t.account_id), UserAccount.query.filter_by(account_code=t.creator_code).first(),
                  *UserAccount.query.filter(UserAccount.account_code.in_(t.shared_with or [])).all()]
    if t.kind == "task":
        emit(interested, "task.completed" if done_now else "task.updated",
             f"Task {'completed' if done_now else 'updated'}: {t.title}", "#tasks", t.property_code, actor)
    db.session.commit()
    return t


def submit_draft(actor, t):
    """Turn a draft into a real task: assigned, notified, and only now visible to anyone else."""
    target = UserAccount.query.filter_by(account_code=t.draft_target, status="active").first() if t.draft_target else actor
    if not target:
        services._fail({"account": "The account this draft was meant for is no longer active."})
    errors = {}
    if not t.title.strip() or t.title == "Untitled draft":
        errors["title"] = "Give the task a title before submitting it."
    if t.property_code and not property_reference(actor, target, t.property_code):
        errors["property_code"] = "The assigned account cannot see the linked property."
    if errors:
        services._fail(errors)
    t.is_draft, t.account_id, t.draft_target = False, target.id, None
    services.audit("task.create", actor, "task", str(t.id), {"account": target.account_code, "title": t.title})
    emit([target], "task.created", f"New task: {t.title}", "#tasks", t.property_code, actor)
    emit(UserAccount.query.filter(UserAccount.account_code.in_(t.shared_with or [])).all(), "task.shared",
         f"A task was shared with you: {t.title}", "#tasks", t.property_code, actor)
    db.session.commit()


def forward_task(actor, t, code):
    """Hand a task to another account. The original creator is untouched; every hand-over is kept in order."""
    if actor.role != "owner" and t.account_id != actor.id and t.creator_code != actor.account_code:
        raise ApiError(403, "forbidden", "Only the owner, the task's current holder or its creator can forward it.")
    target = UserAccount.query.filter_by(account_code=code, status="active").first() if isinstance(code, str) else None
    if not target or target.role == "developer":
        services._fail({"forward_to": "Choose an active account."})
    if target.id == t.account_id:
        return
    if t.property_code and not property_reference(actor, target, t.property_code):
        services._fail({"forward_to": "That account is not allowed to see the property linked to this task."})
    t.forward_history = [*(t.forward_history or []), {"by": actor.account_code, "to": target.account_code, "at": services.iso(utcnow())}]
    t.account_id = target.id
    t.shared_with = sorted(c for c in (t.shared_with or []) if c != target.account_code)
    services.audit("task.forward", actor, "task", str(t.id), {"to": target.account_code})
    emit([target], "task.forwarded", f"{actor.display_name} forwarded you a task: {t.title}", "#tasks", t.property_code, actor)


def assignees(actor):
    """Accounts a task can be forwarded to."""
    return [{"code": u.account_code, "name": u.display_name} for u in UserAccount.query.filter(
        UserAccount.status == "active", UserAccount.role != "developer").order_by(UserAccount.id)]


def delete_task(actor, t):
    if actor.role != "owner" and t.creator_code != actor.account_code and not (t.kind == "note" and t.account_id == actor.id):
        raise ApiError(403, "forbidden", "Only the owner or the task's creator can delete it.")
    services.audit("task.delete", actor, "task", str(t.id), {"title": t.title})
    db.session.delete(t)
    db.session.commit()


def list_tasks(actor, args):
    kind = "note" if args.get("kind") == "note" else "task"
    q = Task.query.filter(Task.kind == kind)
    if actor.role != "owner":
        q = q.filter(Task.account_id == actor.id) if kind == "note" else \
            q.filter((Task.account_id == actor.id) | Task.shared_with.contains([actor.account_code]))
    elif kind == "note" and args.get("mine") == "1":
        q = q.filter(Task.account_id == actor.id)  # the activity panel shows the owner's own notes
    if actor.role == "owner" and args.get("account"):
        u = UserAccount.query.filter_by(account_code=args["account"]).first()
        q = q.filter(Task.account_id == (u.id if u else -1))
    if args.get("draft") == "1":
        q = q.filter(Task.is_draft.is_(True), Task.creator_code == actor.account_code)
    else:
        q = q.filter(Task.is_draft.is_(False))
    if args.get("q", "").strip():
        like = f"%{args['q'].strip()}%"
        q = q.filter(Task.title.ilike(like) | Task.description.ilike(like))
    if args.get("assigned_by"):
        q = q.filter(Task.creator_code == args["assigned_by"])
    if args.get("property_code"):
        q = q.filter(Task.property_code == args["property_code"])
    for key, op in (("due_from", "ge"), ("due_to", "le")):
        if args.get(key):
            try:
                d = date.fromisoformat(args[key])
            except ValueError:
                raise ApiError(400, "invalid_filter", f"{key} must be a date (YYYY-MM-DD).")
            q = q.filter(Task.due_date >= d if op == "ge" else Task.due_date <= d)
    if args.get("status") in TASK_STATUS:
        q = q.filter(Task.status == args["status"])
    elif args.get("status") == "pending":
        q = q.filter(Task.status != "done")
    rows = q.order_by(Task.status == "done", Task.due_date.asc().nulls_last(), Task.id.desc()).limit(200).all()
    if not rows:
        return []
    owner_ids = {t.account_id for t in rows}
    owners = {u.id: u for u in UserAccount.query.filter(UserAccount.id.in_(owner_ids)).all()}
    codes = {t.creator_code for t in rows if t.creator_code}
    for t in rows:
        for h in t.forward_history or []:
            if h.get("by"):
                codes.add(h["by"])
            if h.get("to"):
                codes.add(h["to"])
    names = {c: c for c in codes}
    if codes:
        for u in UserAccount.query.filter(UserAccount.account_code.in_(codes)).all():
            names[u.account_code] = u.display_name
    return [serialize_task(t, owners=owners, names=names) for t in rows]


# ---------------- announcements ----------------
def _announcement_input(data, draft):
    errors = {}
    title = services.check_text(data, "title", 120, errors, required=not draft) or ("Untitled draft" if draft else "")
    body = services.check_text(data, "body", 5000, errors, required=not draft) or ""
    audience = data.get("audience", "all")
    if audience not in ("all", "selected"):
        errors["audience"] = "Choose all agents or selected accounts."
    codes = data.get("accounts") if isinstance(data.get("accounts"), list) else []
    if any(not isinstance(c, str) for c in codes):
        errors["accounts"] = "Choose at least one active agent account."
    return errors, title, body, audience, codes


def _recipients(audience, codes, errors):
    agents = UserAccount.query.filter_by(role="agent", status="active")
    if audience == "selected":
        rows = agents.filter(UserAccount.account_code.in_(codes)).all() if codes else []
        if not rows or len(rows) != len(set(codes)):
            errors["accounts"] = "Choose at least one active agent account."
    else:
        rows = agents.all()
    return rows


def create_announcement(actor, data):
    data = services._body(data)
    draft = data.get("draft") is True
    errors, title, body, audience, codes = _announcement_input(data, draft)
    rows = [] if draft else _recipients(audience, codes, errors)
    if errors:
        services._fail(errors)
    a = Announcement(author_code=actor.account_code, title=title, body=body, audience=audience,
                     status="draft" if draft else "sent", draft_accounts=codes if draft else [])
    db.session.add(a)
    db.session.flush()
    if draft:
        services.audit("announcement.draft", actor, "announcement", str(a.id), {"title": title})
        db.session.commit()
        return a
    _deliver(actor, a, rows)
    db.session.commit()
    return a


def _deliver(actor, a, rows):
    for u in rows:
        db.session.add(AnnouncementRecipient(announcement_id=a.id, account_id=u.id))
    services.audit("announcement.create", actor, "announcement", str(a.id), {"audience": a.audience, "recipients": len(rows)})
    emit(rows, "announcement.new", f"Announcement: {a.title}", "#announcements", None, actor)


def get_draft_announcement(actor, announcement_id):
    a = db.session.get(Announcement, announcement_id)
    if not a or a.status != "draft" or a.author_code != actor.account_code:
        raise ApiError(404, "not_found", "Draft not found.")  # drafts exist only for their author
    return a


def update_announcement_draft(actor, announcement_id, data):
    a = get_draft_announcement(actor, announcement_id)
    data = {**{"title": a.title, "body": a.body, "audience": a.audience, "accounts": a.draft_accounts}, **services._body(data)}
    errors, title, body, audience, codes = _announcement_input(data, True)
    if errors:
        services._fail(errors)
    a.title, a.body, a.audience, a.draft_accounts = title, body, audience, codes
    db.session.commit()
    return a


def send_announcement(actor, announcement_id):
    """Send a saved draft. Only now does anyone else see it."""
    a = get_draft_announcement(actor, announcement_id)
    errors = {}
    if not a.title.strip() or a.title == "Untitled draft":
        errors["title"] = "This field is required."
    if not a.body.strip():
        errors["body"] = "This field is required."
    rows = _recipients(a.audience, a.draft_accounts or [], errors)
    if errors:
        services._fail(errors)
    a.status, a.draft_accounts, a.created_at = "sent", [], utcnow()
    _deliver(actor, a, rows)
    db.session.commit()
    return a


def delete_announcement_draft(actor, announcement_id):
    a = get_draft_announcement(actor, announcement_id)
    db.session.delete(a)
    db.session.commit()


def delete_announcement(actor, announcement_id):
    a = db.session.get(Announcement, announcement_id)
    if not a or a.status != "sent" or a.author_code != actor.account_code:
        raise ApiError(404, "not_found", "Announcement not found.")
    if (a.audience == "developer") != (actor.role == "developer"):
        raise ApiError(404, "not_found", "Announcement not found.")
    db.session.query(AnnouncementRecipient).filter_by(announcement_id=a.id).delete(synchronize_session=False)
    services.audit("announcement.delete", actor, "announcement", str(a.id), {"title": a.title})
    db.session.delete(a)
    db.session.commit()


def list_announcement_drafts(actor):
    rows = Announcement.query.filter_by(author_code=actor.account_code, status="draft").order_by(Announcement.id.desc()).all()
    return [{"id": a.id, "title": a.title, "body": a.body, "audience": a.audience, "accounts": a.draft_accounts, "status": "draft",
             "created_at": services.iso(a.created_at)} for a in rows]


def create_dev_announcement(actor, data):
    """Developer -> owner notice, shown on the owner's Announcements page."""
    data = services._body(data)
    errors = {}
    title = services.check_text(data, "title", 120, errors, required=True)
    body = services.check_text(data, "body", 5000, errors, required=True)
    if errors:
        services._fail(errors)
    owner = owner_account()
    a = Announcement(author_code=actor.account_code, title=title, body=body, audience="developer")
    db.session.add(a)
    db.session.flush()
    db.session.add(AnnouncementRecipient(announcement_id=a.id, account_id=owner.id))
    services.audit("dev.announcement", actor, "announcement", str(a.id), {"title": title})
    emit([owner], "announcement.dev", f"Developer announcement: {title}", "#announcements", None, actor)
    db.session.commit()
    return a


def list_dev_announcements(actor):
    rows = Announcement.query.filter_by(audience="developer").order_by(Announcement.id.desc()).limit(100).all()
    recipients = {r.announcement_id: r for r in AnnouncementRecipient.query.filter(
        AnnouncementRecipient.announcement_id.in_([a.id for a in rows] or [-1]))}
    return [{"id": a.id, "title": a.title, "body": a.body, "author": a.author_code, "created_at": services.iso(a.created_at),
             "read": recipients.get(a.id).read_at is not None if recipients.get(a.id) else False}
            for a in rows if actor.role != "owner" or (recipients.get(a.id) and not recipients[a.id].cleared_at)]


def list_announcements(actor):
    if actor.role == "owner":
        rows = Announcement.query.filter(Announcement.audience != "developer", Announcement.status == "sent").order_by(Announcement.id.desc()).limit(100).all()
        if not rows:
            return []
        recs_by_ann = {}
        own_rows = {}
        for r in AnnouncementRecipient.query.filter(AnnouncementRecipient.announcement_id.in_([a.id for a in rows])).all():
            if r.account_id == actor.id:
                own_rows[r.announcement_id] = r  # the owner's own pin state, not a real recipient
                continue
            recs_by_ann.setdefault(r.announcement_id, []).append(r)
        out = []
        for a in rows:
            recs = recs_by_ann.get(a.id, [])
            mine = own_rows.get(a.id)
            out.append({"id": a.id, "title": a.title, "body": a.body, "audience": a.audience, "author": a.author_code,
                        "created_at": services.iso(a.created_at), "recipients": len(recs), "read": sum(1 for r in recs if r.read_at),
                        "cleared": bool(mine and mine.cleared_at)})
        return out
    rows = (db.session.query(Announcement, AnnouncementRecipient).join(AnnouncementRecipient, AnnouncementRecipient.announcement_id == Announcement.id)
            .filter(AnnouncementRecipient.account_id == actor.id, AnnouncementRecipient.cleared_at.is_(None),
                Announcement.status == "sent").order_by(Announcement.id.desc()).limit(100).all())
    return [{"id": a.id, "title": a.title, "body": a.body, "audience": a.audience, "author": a.author_code,
             "created_at": services.iso(a.created_at), "read": r.read_at is not None} for a, r in rows]


def mark_announcement_read(actor, announcement_id):
    r = AnnouncementRecipient.query.filter_by(announcement_id=announcement_id, account_id=actor.id).first()
    if not r:
        raise ApiError(404, "not_found", "Announcement not found.")
    if not r.read_at:
        r.read_at = utcnow()
        db.session.commit()


def clear_announcement(actor, announcement_id):
    recipient = AnnouncementRecipient.query.filter_by(announcement_id=announcement_id, account_id=actor.id).first()
    if not recipient and actor.role == "owner":
        # the owner sees every sent announcement; clearing one only hides it from the owner's pinned list
        a = db.session.get(Announcement, announcement_id)
        if a and a.status == "sent":
            recipient = AnnouncementRecipient(announcement_id=a.id, account_id=actor.id)
            db.session.add(recipient)
    if not recipient:
        raise ApiError(404, "not_found", "Announcement not found.")
    if not recipient.cleared_at:
        recipient.cleared_at = utcnow()
        db.session.commit()
