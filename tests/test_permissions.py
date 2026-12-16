from app import permissions


def test_agents_cannot_reach_owner_endpoints(agent_client):
    agent, code = agent_client(permissions=["task.create"])
    for method, url in [("GET", "/api/accounts"), ("POST", "/api/accounts"), ("GET", f"/api/accounts/{code}"),
                        ("DELETE", f"/api/accounts/{code}"), ("POST", f"/api/accounts/{code}/disable"),
                        ("GET", "/api/audit"), ("GET", "/api/settings"), ("PATCH", "/api/settings"),
                        ("GET", "/api/accounts/permissions")]:
        assert agent.call(method, url, {}).status_code == 403, (method, url)


def test_new_accounts_get_everyday_permissions_automatically(agent_client):
    agent, _ = agent_client(permissions=[])
    got = {p["key"] for p in agent.get("/api/dashboard").json["permissions"]}
    assert got == set(permissions.DEFAULT_ENABLED)
    assert "property.add_hq" not in got and "property.view_private" not in got


def test_owner_can_choose_ai_and_special_property_permissions(owner, agent_client):
    assert {p["key"] for p in owner.get("/api/accounts/permissions").json["permissions"]} == {
        "ai.review_suggestions", "ai.set_mode", "inventory.manage_entries",
        "property.add_hq", "property.delete_hq", "property.view_private", "properties.assign",
        "agents.view", "clients.manage_all", "surveys.manage", "viewings.notes_notify",
    }
    agent, code = agent_client(permissions=[])
    assert owner.patch(f"/api/accounts/{code}", {"permissions": ["property.view_private"]}).status_code == 200
    got = {p["key"] for p in agent.get("/api/dashboard").json["permissions"]}  # same session, no re-login
    assert got == set(permissions.DEFAULT_ENABLED) | {"property.view_private"}
    owner.patch(f"/api/accounts/{code}", {"permissions": []})  # the owner's list never removes everyday permissions
    assert {p["key"] for p in agent.get("/api/dashboard").json["permissions"]} == set(permissions.DEFAULT_ENABLED)


def test_permission_changes_are_audited(owner, agent_client):
    agent, code = agent_client(permissions=["property.add_hq"])
    owner.patch(f"/api/accounts/{code}", {"permissions": ["property.view_private"]})
    items = owner.get("/api/audit?action=account.update").json["items"]
    assert items[0]["summary"]["permissions"] == {"added": ["property.view_private"], "removed": ["property.add_hq"]}


def test_developer_defaults_apply_to_new_accounts_only(owner, dev, make_agent, agent_client):
    old, old_code = agent_client("sara", permissions=[])
    new_defaults = [k for k in permissions.DEFAULT_ENABLED if k != "task.create"]
    assert dev.call("PUT", "/api/dev/permissions", {"defaults": new_defaults}).status_code == 200
    code, _ = make_agent("tariq", "tariq-pass-1")
    assert "task.create" not in owner.get(f"/api/accounts/{code}").json["account"]["permissions"]
    assert "task.create" in owner.get(f"/api/accounts/{old_code}").json["account"]["permissions"]  # existing account untouched
    assert "task.create" in {p["key"] for p in owner.get("/api/accounts/permissions").json["permissions"]}  # now an optional one
    assert dev.call("PUT", "/api/dev/permissions", {"defaults": ["nope"]}).status_code == 400
    assert owner.call("PUT", "/api/dev/permissions", {"defaults": []}).status_code in (401, 403)


def test_unknown_permissions_rejected_and_agents_cannot_be_given_publish(owner, agent_client):
    agent, code = agent_client()
    assert owner.patch(f"/api/accounts/{code}", {"permissions": ["property.publish"]}).status_code == 400
    assert owner.patch(f"/api/accounts/{code}", {"permissions": "task.create"}).status_code == 400
    assert not any(k.split(".")[-1] in ("publish", "unpublish") for k in permissions.KEYS)


def test_owner_holds_everything_and_cannot_be_restricted(owner):
    me = owner.get("/api/auth/me").json["user"]
    assert set(me["permissions"]) == set(permissions.KEYS)
    assert owner.patch("/api/accounts/A001", {"permissions": []}).status_code == 400
    assert owner.post("/api/accounts/A001/disable").status_code == 403
    assert owner.delete("/api/accounts/A001").status_code == 403
