from datetime import date, datetime, timezone

from app import workflow
from tests.conftest import Client
from app.extensions import db
from app.models import ActivityEvent, Task, UserAccount, utcnow

TASKS = ["task.create", "task.manage_own"]


def test_tasks_belong_to_their_account_and_stay_private(owner, agent_client, make_agent):
    a1, c1 = agent_client("sara", permissions=TASKS)
    make_agent("tariq", "tariq-pass-1", TASKS)
    a2 = Client(a1.http.application)
    a2.login("tariq", "tariq-pass-1")
    t = a1.post("/api/tasks", {"title": "Call client", "priority": "high", "due_date": "2030-01-01"}).json["task"]
    assert t["account"] == c1
    assert a2.get("/api/tasks").json["tasks"] == []
    assert a2.patch(f"/api/tasks/{t['id']}", {"status": "done"}).status_code == 404
    assert a2.delete(f"/api/tasks/{t['id']}").status_code == 404
    assert len(owner.get("/api/tasks").json["tasks"]) == 1
    assert a1.post("/api/tasks", {"title": "For Tariq", "account": "A003"}).status_code == 403  # agents only create for themselves


def test_shared_tasks_follow_the_share(owner, agent_client, make_agent):
    a1, c1 = agent_client("sara", permissions=TASKS)
    c2, _ = make_agent("tariq", "tariq-pass-1", TASKS)
    a2 = Client(a1.http.application)
    a2.login("tariq", "tariq-pass-1")
    t = a1.post("/api/tasks", {"title": "Joint viewing", "shared_with": [c2]}).json["task"]
    assert [x["id"] for x in a2.get("/api/tasks").json["tasks"]] == [t["id"]]
    assert a2.patch(f"/api/tasks/{t['id']}", {"status": "in_progress"}).status_code == 200
    assert a2.delete(f"/api/tasks/{t['id']}").status_code == 403  # only the creator or owner deletes
    a1.patch(f"/api/tasks/{t['id']}", {"shared_with": []})
    assert a2.get("/api/tasks").json["tasks"] == []


def test_task_lifecycle_creates_events_and_completion_timestamp(owner, agent_client, make_property):
    agent, code = agent_client(permissions=TASKS + ["property.view_published"])
    central = make_property(publish_to=[code])
    t = owner.post("/api/tasks", {"title": "Prepare contract", "account": code, "property_code": central, "checklist": [{"text": "ID copy"}]}).json["task"]
    assert t["property_code"] == central
    assert "task.created" in [e["type"] for e in agent.get("/api/activity").json["items"]]
    done = agent.patch(f"/api/tasks/{t['id']}", {"status": "done"}).json["task"]
    assert done["status"] == "done" and done["completed_at"]
    assert "task.completed" in [e["type"] for e in owner.get("/api/activity").json["items"]]
    assert agent.patch(f"/api/tasks/{t['id']}", {"status": "open"}).json["task"]["completed_at"] is None
    assert owner.post("/api/tasks", {"title": "Bad", "account": code, "property_code": "A001-AAA-999999"}).status_code == 400
    assert agent.post("/api/tasks", {"title": "x", "due_date": "tomorrow"}).status_code == 400


def test_agent_without_task_permission_cannot_create(agent_client, dev):
    defaults = [p["key"] for p in dev.get("/api/dev/permissions").json["permissions"]
                if p["default"] and p["key"] != "task.create"]
    assert dev.call("PUT", "/api/dev/permissions", {"defaults": defaults}).status_code == 200
    agent, _ = agent_client(permissions=[])
    assert agent.post("/api/tasks", {"title": "x"}).status_code == 403


def test_task_overdue_uses_cairo_date_near_utc_midnight(app, owner, monkeypatch):
    fixed_utc = datetime(2026, 1, 1, 23, 30, tzinfo=timezone.utc)
    with app.app_context():
        account = UserAccount.query.filter_by(role="owner").one()
        task = Task(account_id=account.id, creator_code=account.account_code, title="Due today in Cairo",
                    status="open", kind="task", due_date=date(2026, 1, 1))
        monkeypatch.setattr(workflow, "utcnow", lambda: fixed_utc)
        assert workflow.serialize_task(task)["overdue"] is True


def test_announcements_reach_only_the_intended_accounts(owner, agent_client, make_agent):
    a1, c1 = agent_client("sara")
    c2, _ = make_agent("tariq", "tariq-pass-1")
    c3, _ = make_agent("mona", "mona-pass-1")
    a2, a3 = Client(a1.http.application), Client(a1.http.application)
    a2.login("tariq", "tariq-pass-1")
    a3.login("mona", "mona-pass-1")
    meeting = owner.post("/api/announcements", {"title": "Meeting", "body": "Friday 10am", "audience": "selected", "accounts": [c1, c2]})
    assert meeting.status_code == 201
    assert len(a1.get("/api/announcements").json["announcements"]) == 1
    assert len(a2.get("/api/announcements").json["announcements"]) == 1
    assert a3.get("/api/announcements").json["announcements"] == []
    meeting_id = meeting.json["id"]
    assert a1.post(f"/api/announcements/{meeting_id}/clear").status_code == 200
    assert all(item["id"] != meeting_id for item in a1.get("/api/announcements").json["announcements"])
    assert any(item["id"] == meeting_id for item in a2.get("/api/announcements").json["announcements"])
    assert any(item["id"] == meeting_id for item in owner.get("/api/announcements").json["announcements"])
    assert owner.post("/api/announcements", {"title": "All hands", "body": "Hi", "audience": "all"}).status_code == 201
    assert len(a3.get("/api/announcements").json["announcements"]) == 1
    assert a1.post("/api/announcements", {"title": "x", "body": "y"}).status_code == 403
    aid = a1.get("/api/announcements").json["announcements"][0]["id"]
    assert a3.post(f"/api/announcements/{aid}/read").status_code in (200, 404)
    assert a1.post(f"/api/announcements/{aid}/read").status_code == 200
    stats = [x for x in owner.get("/api/announcements").json["announcements"] if x["title"] == "Meeting"][0]
    assert stats["recipients"] == 2 and stats["read"] <= 1
    assert owner.post("/api/announcements", {"title": "x", "body": "y", "audience": "selected", "accounts": ["A001"]}).status_code == 400
    assert owner.delete(f"/api/announcements/{stats['id']}").status_code == 200
    assert all(x["title"] != "Meeting" for x in a1.get("/api/announcements").json["announcements"])


def test_activity_panel_is_account_scoped_with_read_tracking(owner, agent_client):
    agent, code = agent_client()
    owner.post("/api/announcements", {"title": "One", "body": "b", "audience": "all"})
    d = agent.get("/api/activity").json
    assert d["unread"] == 1 and d["items"][0]["read"] is False and d["items"][0]["link"] == "#announcements"
    assert agent.post("/api/activity/read", {"ids": [d["items"][0]["id"]]}).status_code == 200
    assert agent.get("/api/activity").json["unread"] == 0
    assert agent.post("/api/activity/read", {}).status_code == 400
    assert owner.get("/api/activity").json["items"] == [] or all(e["type"] != "announcement.new" for e in owner.get("/api/activity").json["items"])


def test_marking_one_activity_read_leaves_other_events_unread(app, agent_client):
    agent, code = agent_client()
    with app.app_context():
        account = UserAccount.query.filter_by(account_code=code).one()
        db.session.add_all([
            ActivityEvent(account_id=account.id, type="whatsapp.message", description="Opened chat",
                          link="#whatsapp/10", created_at=utcnow()),
            ActivityEvent(account_id=account.id, type="whatsapp.message", description="Another chat",
                          link="#whatsapp/11", created_at=utcnow()),
        ])
        db.session.commit()
    items = agent.get("/api/activity").json["items"]
    opened = next(item for item in items if item["link"] == "#whatsapp/10")
    other = next(item for item in items if item["link"] == "#whatsapp/11")
    assert agent.post("/api/activity/read", {"ids": [opened["id"]]}).status_code == 200
    refreshed = {item["id"]: item for item in agent.get("/api/activity").json["items"]}
    assert refreshed[opened["id"]]["read"] is True
    assert refreshed[other["id"]]["read"] is False
