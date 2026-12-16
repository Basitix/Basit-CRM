"""Phase 6 backend tests: owner offline devices, remote revoke -> wipe, and append-only chat delta sync."""
from app.extensions import db
from app.models import ClientContact, Conversation, Message, UserAccount, WhatsAppPhoneNumber, utcnow


def _seed_owner_messages(app):
    with app.app_context():
        owner_u = UserAccount.query.filter_by(role="owner").one()
        line = WhatsAppPhoneNumber(
            phone_number_id="owner_test_line",
            display_number="201000000001",
            agent_id=owner_u.id,
            active=True,
        )
        db.session.add(line)
        db.session.flush()
        client = ClientContact(phone="201011122233", name="Hassan", primary_agent_id=owner_u.id)
        db.session.add(client)
        db.session.flush()
        conv = Conversation(contact_id=client.id, number_id=line.id, assigned_account_id=owner_u.id, last_inbound_at=utcnow())
        db.session.add(conv)
        db.session.flush()
        m1 = Message(conversation_id=conv.id, direction="in", msg_type="text", body="First msg", timestamp=utcnow())
        m2 = Message(conversation_id=conv.id, direction="out", msg_type="text", body="Second msg", timestamp=utcnow())
        db.session.add_all([m1, m2])
        db.session.commit()
        return conv.id, m1.id, m2.id


def test_owner_device_registration_list_revoke_and_delete(owner, agent_client):
    agent, _ = agent_client("sara", "sara-pass-1")

    # Owner requests snapshot with X-Device-Id -> device is registered.
    r_snap = owner.http.get(
        "/api/offline/snapshot",
        headers={"X-Device-Id": "owner-phone-1", "X-Device-Label": "Owner iPhone"},
    )
    assert r_snap.status_code == 200, r_snap.json

    # Agents cannot access owner device management endpoints.
    assert agent.get("/api/offline/devices").status_code == 403
    assert agent.post("/api/offline/devices/owner-phone-1/revoke").status_code == 403

    # Owner lists devices -> sees owner-phone-1 marked as current when header matches.
    r_list = owner.http.get("/api/offline/devices", headers={"X-Device-Id": "owner-phone-1"})
    assert r_list.status_code == 200
    devs = r_list.json["devices"]
    assert len(devs) == 1
    assert devs[0]["device_id"] == "owner-phone-1"
    assert devs[0]["label"] == "Owner iPhone"
    assert devs[0]["is_current"] is True
    assert devs[0]["revoked"] is False

    # Owner revokes the device.
    r_rev = owner.post("/api/offline/devices/owner-phone-1/revoke")
    assert r_rev.status_code == 200
    assert r_rev.json["device"]["revoked"] is True

    # Next snapshot contact from the revoked device returns 403 device_revoked with wipe=True!
    r_blocked = owner.http.get("/api/offline/snapshot", headers={"X-Device-Id": "owner-phone-1"})
    assert r_blocked.status_code == 403
    assert r_blocked.json["error"]["code"] == "device_revoked"
    assert r_blocked.json["wipe"] is True

    # Another non-revoked owner device still works normally.
    r_other = owner.http.get("/api/offline/snapshot", headers={"X-Device-Id": "owner-laptop-2"})
    assert r_other.status_code == 200

    # Owner can delete a device record.
    assert owner.delete("/api/offline/devices/owner-phone-1").status_code == 200
    remaining = owner.get("/api/offline/devices").json["devices"]
    assert [d["device_id"] for d in remaining] == ["owner-laptop-2"]


def test_auth_me_exposes_perm_version_and_increments_on_permission_change(owner, agent_client):
    agent, agent_code = agent_client("nadia", "nadia-pass-1", permissions=["property.view_published"])
    v1 = agent.get("/api/auth/me").json["user"]["perm_version"]
    assert isinstance(v1, int) and v1 >= 1

    # Owner grants an optional permission -> perm_version increments immediately.
    r_upd = owner.patch(f"/api/accounts/{agent_code}", {"permissions": ["property.view_published", "property.view_private"]})
    assert r_upd.status_code == 200, r_upd.json
    v2 = agent.get("/api/auth/me").json["user"]["perm_version"]
    assert v2 > v1


def test_owner_append_only_chat_delta_sync(app, owner):
    conv_id, m1_id, m2_id = _seed_owner_messages(app)

    # Initial full snapshot includes both messages.
    full = owner.get("/api/offline/snapshot").json
    assert {m["id"] for m in full["messages"]} == {m1_id, m2_id}

    # Add a third message later.
    with app.app_context():
        m3 = Message(conversation_id=conv_id, direction="in", msg_type="text", body="Third msg", timestamp=utcnow())
        db.session.add(m3)
        db.session.commit()
        m3_id = m3.id

    # Delta sync with after_id=m2_id&delta=1 returns only m3 without properties/clients.
    delta = owner.get(f"/api/offline/snapshot?after_id={m2_id}&delta=1").json
    assert delta["delta"] is True
    assert delta["after_id"] == m2_id
    assert delta["max_message_id"] == m3_id
    assert [m["id"] for m in delta["messages"]] == [m3_id]
    assert "properties" not in delta
    assert "clients" not in delta
