"""Unit and integration tests for the Multi-Agent WhatsApp Passive Mirroring Gateway."""
import importlib.util
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

_GATEWAY_APP_SPEC = importlib.util.spec_from_file_location("wa_gateway_app", BACKEND_DIR / "app.py")
_gateway_app_mod = importlib.util.module_from_spec(_GATEWAY_APP_SPEC)
assert _GATEWAY_APP_SPEC and _GATEWAY_APP_SPEC.loader
_GATEWAY_APP_SPEC.loader.exec_module(_gateway_app_mod)
create_app = _gateway_app_mod.create_app

from gap_scanner import scan_instance_gaps  # noqa: E402
from instance_manager import InstanceManager, PASSIVE_MIRROR_SETTINGS  # noqa: E402
from models import AgentInstance, MirroredChat, MirroredMessage, SyncDiagnosticLog, db  # noqa: E402
from recovery_manager import ConnectionRecoveryManager  # noqa: E402
from webhook_ingestor import process_webhook_payload  # noqa: E402


@pytest.fixture()
def app(tmp_path):
    app = create_app(
        test_config={
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path}/test_mirror.db",
            "MEDIA_STORAGE_DIR": str(tmp_path / "media"),
        },
        create_tables=True,
    )
    with app.app_context():
        yield app
        db.session.remove()
        db.drop_all()


def test_provision_enforces_passive_mirror_settings(app, monkeypatch):
    monkeypatch.setattr("instance_manager.publish_monitor_event", lambda *a, **kw: None)
    mock_client = MagicMock()
    mock_client.create_instance.return_value = {
        "instance": {"instanceId": "evo-uuid-1"},
        "qrcode": {"base64": "data:image/png;base64,AAA"},
    }
    mock_client.set_settings.return_value = {"ok": True}

    mgr = InstanceManager(client=mock_client)
    inst = mgr.provision_agent_instance(agent_id="42", agent_name="Sarah", phone_number="+20 100-555-0199")

    assert inst.instance_name == "agent_42_201005550199"
    assert inst.socket_status == "QR_REQUIRED"
    assert inst.mirror_settings["readMessages"] is False
    assert inst.mirror_settings["alwaysOnline"] is False
    assert inst.mirror_settings["groupsIgnore"] is True
    assert inst.mirror_settings["syncFullHistory"] is False

    create_payload = mock_client.create_instance.call_args[0][0]
    assert create_payload["readMessages"] is False
    assert create_payload["alwaysOnline"] is False
    assert create_payload["rejectCall"] is False
    assert create_payload["readStatus"] is False
    assert create_payload["groupsIgnore"] is True
    assert create_payload["syncFullHistory"] is False
    mock_client.set_settings.assert_called_once_with(inst.instance_name, dict(PASSIVE_MIRROR_SETTINGS))


def test_bidirectional_upsert_ack_revoke_and_edit_audit(app, monkeypatch):
    monkeypatch.setattr("webhook_ingestor.publish_monitor_event", lambda *a, **kw: None)
    monkeypatch.setattr("instance_manager.publish_monitor_event", lambda *a, **kw: None)

    inst = AgentInstance(
        agent_id="7",
        agent_name="Omar",
        phone_number="201112223334",
        instance_name="agent_7_201112223334",
        socket_status="OPEN",
    )
    db.session.add(inst)
    db.session.commit()

    # 1. Customer inbound + Agent reply from physical phone + duplicate replay
    upsert_payload = {
        "event": "messages.upsert",
        "instance": inst.instance_name,
        "data": [
            {
                "key": {"remoteJid": "201099988877@s.whatsapp.net", "fromMe": False, "id": "MSG_IN_1"},
                "pushName": "Client A",
                "message": {"conversation": "Is the villa still available?"},
                "messageTimestamp": 1730000000,
            },
            {
                "key": {"remoteJid": "201099988877@s.whatsapp.net", "fromMe": True, "id": "MSG_OUT_1"},
                "message": {"extendedTextMessage": {"text": "Yes, let me send details."}},
                "messageTimestamp": 1730000010,
            },
            {
                "key": {"remoteJid": "201099988877@s.whatsapp.net", "fromMe": False, "id": "MSG_IN_1"},
                "message": {"conversation": "Is the villa still available?"},
                "messageTimestamp": 1730000000,
            },
        ],
    }
    res = process_webhook_payload(upsert_payload)
    assert res["upsert"]["inserted_count"] == 2

    in_msg = MirroredMessage.query.filter_by(wa_message_id="MSG_IN_1").one()
    out_msg = MirroredMessage.query.filter_by(wa_message_id="MSG_OUT_1").one()
    assert in_msg.sender_role == "CUSTOMER"
    assert out_msg.sender_role == "AGENT_PHONE"
    assert InstanceManager.validate_chat_modify_target(inst.id, "201099988877@s.whatsapp.net", "MSG_OUT_1", True) is True
    assert InstanceManager.validate_chat_modify_target(inst.id, "201099988877@s.whatsapp.net", "NONEXISTENT", True) is False

    # 2. ACK update -> READ (4)
    process_webhook_payload(
        {
            "event": "messages.update",
            "instance": inst.instance_name,
            "data": [{"key": {"id": "MSG_OUT_1"}, "update": {"status": 4}}],
        }
    )
    db.session.refresh(out_msg)
    assert out_msg.ack_status == "READ"

    # 3. Edit message on phone -> edit_history preserved
    process_webhook_payload(
        {
            "event": "messages.upsert",
            "instance": inst.instance_name,
            "data": [
                {
                    "key": {"remoteJid": "201099988877@s.whatsapp.net", "fromMe": True, "id": "PROTO_EDIT_1"},
                    "message": {
                        "protocolMessage": {
                            "type": 14,
                            "key": {"id": "MSG_OUT_1"},
                            "editedMessage": {"conversation": "Yes, sending brochure now!"},
                        }
                    },
                }
            ],
        }
    )
    db.session.refresh(out_msg)
    assert out_msg.body == "Yes, sending brochure now!"
    assert len(out_msg.edit_history) == 1
    assert out_msg.edit_history[0]["previous_body"] == "Yes, let me send details."

    # 4. Revoke on phone -> Row NOT deleted, marked is_deleted_on_phone=True
    process_webhook_payload(
        {
            "event": "messages.upsert",
            "instance": inst.instance_name,
            "data": [
                {
                    "key": {"remoteJid": "201099988877@s.whatsapp.net", "fromMe": True, "id": "PROTO_DEL_1"},
                    "message": {"protocolMessage": {"type": 0, "key": {"id": "MSG_OUT_1"}}},
                }
            ],
        }
    )
    db.session.refresh(out_msg)
    assert out_msg.is_deleted_on_phone is True
    assert out_msg.deleted_at is not None


def test_gap_scanner_preserves_jid_and_recovers_missed_messages(app, monkeypatch):
    monkeypatch.setattr("webhook_ingestor.publish_monitor_event", lambda *a, **kw: None)
    monkeypatch.setattr("gap_scanner.publish_monitor_event", lambda *a, **kw: None)

    inst = AgentInstance(
        agent_id="8",
        agent_name="Laila",
        phone_number="201555666777",
        instance_name="agent_8_201555666777",
        socket_status="OPEN",
    )
    db.session.add(inst)
    db.session.commit()

    mock_evo = MagicMock()
    mock_evo.find_chats.return_value = [
        {"remoteJid": "201011122233@s.whatsapp.net", "name": "Buyer X", "conversationTimestamp": 1730000500}
    ]
    mock_evo.find_messages.return_value = [
        {
            "key": {"remoteJid": "201011122233@s.whatsapp.net", "fromMe": False, "id": "MISSED_BY_WEBHOOK_1"},
            "message": {"conversation": "Hello, missed during socket blip!"},
            "messageTimestamp": 1730000500,
        }
    ]

    summary = scan_instance_gaps(inst.id, trigger="TEST_POLL", client=mock_evo)
    assert summary["recovered_messages"] == 1
    mock_evo.find_messages.assert_called_once_with(
        instance_name=inst.instance_name,
        remote_jid="201011122233@s.whatsapp.net",
        page=1,
        offset=50,
    )

    msg = MirroredMessage.query.filter_by(wa_message_id="MISSED_BY_WEBHOOK_1").one()
    assert msg.sync_source == "ACTIVE_SCANNER_BACKFILL"
    diag = SyncDiagnosticLog.query.filter_by(instance_id=inst.id, event_type="SCANNER_RECOVERED").one()
    assert "Recovered 1 missed message" in diag.message


def test_recovery_matrix_disconnect_codes_and_reconnect_gap_scan(app, monkeypatch):
    monkeypatch.setattr("recovery_manager.publish_monitor_event", lambda *a, **kw: None)
    monkeypatch.setattr("instance_manager.publish_monitor_event", lambda *a, **kw: None)

    mock_evo = MagicMock()
    mock_celery = MagicMock()

    inst = AgentInstance(
        agent_id="9",
        agent_name="Karim",
        phone_number="201222333444",
        instance_name="agent_9_201222333444",
        socket_status="OPEN",
    )
    db.session.add(inst)
    db.session.commit()

    mgr = ConnectionRecoveryManager(client=mock_evo)

    # 428 -> backoff with jitter, NOT tight loop
    r428 = mgr.handle_connection_update(inst, {"state": "close", "statusCode": 428}, celery_sender=mock_celery)
    assert r428["action"].startswith("BACKOFF_428_")
    assert inst.reconnect_attempts == 1
    mock_celery.send_task.assert_called()

    # Transition back to OPEN -> re-enforces passive settings & triggers gap scan
    r_open = mgr.handle_connection_update(inst, {"state": "open"}, celery_sender=mock_celery)
    assert r_open["status"] == "OPEN"
    assert any(call.args[0] == "tasks.scan_instance_gaps" for call in mock_celery.send_task.call_args_list)

    # 440 -> CONFLICT halt immediately, no reconnect scheduled
    mock_celery.reset_mock()
    r440 = mgr.handle_connection_update(inst, {"state": "close", "statusCode": 440}, celery_sender=mock_celery)
    assert r440["action"] == "LOCKED_CONFLICT_440"
    assert inst.socket_status == "CONFLICT"
    mock_celery.send_task.assert_not_called()

    # 401 -> Logout wipe + QR_REQUIRED
    r401 = mgr.handle_connection_update(inst, {"state": "close", "statusCode": 401}, celery_sender=mock_celery)
    assert r401["action"] == "WIPED_QR_REQUIRED_401"
    assert inst.socket_status == "QR_REQUIRED"
    mock_evo.logout_instance.assert_called_with(inst.instance_name)

    # 500 twice within 60s -> first soft restart, second wipes to QR_REQUIRED
    inst.socket_status = "OPEN"
    db.session.commit()
    r500_1 = mgr.handle_connection_update(inst, {"state": "close", "statusCode": 500}, celery_sender=mock_celery)
    assert r500_1["action"] == "SOFT_RESTART_500"
    r500_2 = mgr.handle_connection_update(inst, {"state": "close", "statusCode": 500}, celery_sender=mock_celery)
    assert r500_2["action"] == "WIPED_QR_REQUIRED_500"
    assert inst.socket_status == "QR_REQUIRED"


def test_dev_console_rbac_and_webhook_http_endpoints(app, monkeypatch):
    monkeypatch.setattr("webhook_ingestor.publish_monitor_event", lambda *a, **kw: None)
    monkeypatch.setattr("instance_manager.publish_monitor_event", lambda *a, **kw: None)

    inst1 = AgentInstance(
        agent_id="101",
        agent_name="Agent One",
        phone_number="201000000001",
        instance_name="agent_101_201000000001",
        socket_status="OPEN",
    )
    inst2 = AgentInstance(
        agent_id="102",
        agent_name="Agent Two",
        phone_number="201000000002",
        instance_name="agent_102_201000000002",
        socket_status="OPEN",
    )
    db.session.add_all([inst1, inst2])
    db.session.commit()

    process_webhook_payload(
        {
            "event": "messages.upsert",
            "instance": inst1.instance_name,
            "data": {
                "key": {"remoteJid": "201999999999@s.whatsapp.net", "fromMe": False, "id": "HTTP_MSG_1"},
                "message": {"conversation": "RBAC check message"},
                "messageTimestamp": 1730001000,
            },
        }
    )

    client = app.test_client()
    assert client.get("/health").status_code == 200

    # OWNER sees all instances
    owner_resp = client.get("/api/dev/instances", headers={"X-Role": "OWNER"})
    assert owner_resp.status_code == 200
    assert len(owner_resp.get_json()["instances"]) == 2

    # AGENT 102 sees only their own instance and none of Agent 101's chats
    agent_resp = client.get("/api/dev/instances", headers={"X-Role": "AGENT", "X-Agent-Id": "102"})
    assert agent_resp.status_code == 200
    assert [i["agent_id"] for i in agent_resp.get_json()["instances"]] == ["102"]

    agent_chats = client.get("/api/dev/chats", headers={"X-Role": "AGENT", "X-Agent-Id": "102"})
    assert agent_chats.get_json()["chats"] == []

    # OWNER sees Agent 101's chat and messages
    owner_chats = client.get("/api/dev/chats", headers={"X-Role": "OWNER"}).get_json()["chats"]
    assert len(owner_chats) == 1
    chat_id = owner_chats[0]["id"]
    msgs_resp = client.get(f"/api/dev/chats/{chat_id}/messages", headers={"X-Role": "OWNER"})
    assert msgs_resp.status_code == 200
    assert msgs_resp.get_json()["messages"][0]["body"] == "RBAC check message"


def test_atomic_ack_no_downgrade_and_edit_blocked_after_delete(app, monkeypatch):
    monkeypatch.setattr("webhook_ingestor.publish_monitor_event", lambda *a, **kw: None)
    monkeypatch.setattr("instance_manager.publish_monitor_event", lambda *a, **kw: None)

    inst = AgentInstance(
        agent_id="200",
        agent_name="Nadia",
        phone_number="201777888999",
        instance_name="agent_200_201777888999",
        socket_status="OPEN",
    )
    db.session.add(inst)
    db.session.commit()

    # Inbound customer sets contact_name='VIP Client'
    process_webhook_payload(
        {
            "event": "messages.upsert",
            "instance": inst.instance_name,
            "data": {
                "key": {"remoteJid": "201888777666@s.whatsapp.net", "fromMe": False, "id": "RACE_IN_1"},
                "pushName": "VIP Client",
                "message": {"conversation": "Hi"},
                "messageTimestamp": 1730002000,
            },
        }
    )
    # Outbound agent reply must NOT clobber contact_name
    process_webhook_payload(
        {
            "event": "messages.upsert",
            "instance": inst.instance_name,
            "data": {
                "key": {"remoteJid": "201888777666@s.whatsapp.net", "fromMe": True, "id": "RACE_OUT_1"},
                "pushName": "Nadia Phone",
                "message": {"conversation": "Initial answer"},
                "messageTimestamp": 1730002010,
            },
        }
    )

    chat = MirroredChat.query.filter_by(instance_id=inst.id, remote_jid="201888777666@s.whatsapp.net").one()
    assert chat.contact_name == "VIP Client"

    # Upgrade ACK to READ (4), then replay out-of-order SERVER_ACK (2) -> must remain READ
    process_webhook_payload(
        {
            "event": "messages.update",
            "instance": inst.instance_name,
            "data": [{"key": {"id": "RACE_OUT_1"}, "update": {"status": 4}}],
        }
    )
    process_webhook_payload(
        {
            "event": "messages.update",
            "instance": inst.instance_name,
            "data": [{"key": {"id": "RACE_OUT_1"}, "update": {"status": 2}}],
        }
    )
    out_msg = MirroredMessage.query.filter_by(wa_message_id="RACE_OUT_1").one()
    assert out_msg.ack_status == "READ"
    assert out_msg.ack_code == 4

    # Delete on phone, then attempt late edit -> edit must NOT overwrite deleted record
    process_webhook_payload(
        {
            "event": "messages.delete",
            "instance": inst.instance_name,
            "data": [{"key": {"id": "RACE_OUT_1"}}],
        }
    )
    process_webhook_payload(
        {
            "event": "messages.update",
            "instance": inst.instance_name,
            "data": [{"key": {"id": "RACE_OUT_1"}, "update": {"message": {"conversation": "Tampered"}}}],
        }
    )
    db.session.refresh(out_msg)
    assert out_msg.is_deleted_on_phone is True
    assert out_msg.body == "Initial answer"


def test_nightly_evolution_db_cleanup_cross_db_verification(app, tmp_path):
    from sqlalchemy import create_engine, text
    from gap_scanner import nightly_evolution_db_cleanup

    evo_db_url = f"sqlite:///{tmp_path}/evo_internal.db"

    inst = AgentInstance(
        agent_id="300",
        agent_name="Tariq",
        phone_number="201444555666",
        instance_name="agent_300_201444555666",
        socket_status="OPEN",
    )
    db.session.add(inst)
    db.session.commit()

    # Archive ONLY OLD_ARCHIVED_1 in crm_mirror
    process_webhook_payload(
        {
            "event": "messages.upsert",
            "instance": inst.instance_name,
            "data": {
                "key": {"remoteJid": "201000111222@s.whatsapp.net", "fromMe": False, "id": "OLD_ARCHIVED_1"},
                "message": {"conversation": "Archived old msg"},
                "messageTimestamp": 1000,
            },
        }
    )

    # Populate separate Evolution DB with 1 archived old row, 1 unarchived old row, and 1 recent row
    evo_engine = create_engine(evo_db_url)
    with evo_engine.begin() as conn:
        conn.execute(text('CREATE TABLE "Instance" (id TEXT PRIMARY KEY, name TEXT)'))
        conn.execute(
            text(
                'CREATE TABLE "Message" (id TEXT PRIMARY KEY, "instanceId" TEXT, key TEXT, "messageTimestamp" INTEGER)'
            )
        )
        conn.execute(
            text('INSERT INTO "Instance" (id, name) VALUES (:id, :name)'),
            {"id": "evo-1", "name": inst.instance_name},
        )
        conn.execute(
            text('INSERT INTO "Message" (id, "instanceId", key, "messageTimestamp") VALUES (:id, :iid, :k, :ts)'),
            [
                {"id": "row-1", "iid": "evo-1", "k": '{"id": "OLD_ARCHIVED_1"}', "ts": 1000},
                {"id": "row-2", "iid": "evo-1", "k": '{"id": "OLD_UNARCHIVED_2"}', "ts": 1001},
                {"id": "row-3", "iid": "evo-1", "k": '{"id": "RECENT_MSG_3"}', "ts": 9999999999},
            ],
        )

    # SQLite JSON extraction uses json_extract(key, '$.id') instead of key->>'id', so run cleanup via sqlite-compatible test patch or verify query
    # Note: In SQLite 3.38+, ->> is natively supported! Let's run nightly_evolution_db_cleanup directly!
    res = nightly_evolution_db_cleanup(retention_days=14, batch_size=1, evolution_database_url=evo_db_url)
    assert res["verified_deleted"] == 1
    assert res["skipped_unverified"] == 1

    with evo_engine.connect() as conn:
        remaining = {r[0] for r in conn.execute(text('SELECT id FROM "Message"')).fetchall()}
    assert remaining == {"row-2", "row-3"}
    evo_engine.dispose()


def test_group_name_protection_unread_tracking_protocol_noise_and_media_persistence(app, monkeypatch):
    from evolution_client import EvolutionAPIError
    from webhook_ingestor import persist_media_for_message

    monkeypatch.setattr("webhook_ingestor.publish_monitor_event", lambda *a, **kw: None)
    monkeypatch.setattr("instance_manager.publish_monitor_event", lambda *a, **kw: None)

    inst = AgentInstance(
        agent_id="501",
        agent_name="Youssef",
        phone_number="201055500501",
        instance_name="agent_501_201055500501",
        socket_status="OPEN",
    )
    db.session.add(inst)
    db.session.commit()

    # 1. Group chat subject set via CHATS_UPSERT, then participant message arrives with personal pushName
    process_webhook_payload(
        {
            "event": "chats.upsert",
            "instance": inst.instance_name,
            "data": [{"id": "120363099999@g.us", "subject": "North Coast Investors VIP"}],
        }
    )
    process_webhook_payload(
        {
            "event": "messages.upsert",
            "instance": inst.instance_name,
            "data": [
                {
                    "key": {
                        "remoteJid": "120363099999@g.us",
                        "fromMe": False,
                        "id": "GRP_MSG_1",
                        "participant": "201011111111@s.whatsapp.net",
                    },
                    "pushName": "Participant Personal Name",
                    "message": {"conversation": "Interested in Sahel units"},
                    "messageTimestamp": 1730003000,
                },
                # Non-content protocol sync packet -> must be ignored, not inserted as blank message
                {
                    "key": {"remoteJid": "120363099999@g.us", "fromMe": False, "id": "PROTO_NOISE_1"},
                    "message": {"protocolMessage": {"type": "EPHEMERAL_SETTING"}},
                    "messageTimestamp": 1730003050,
                },
                # Reaction packet -> must NOT clobber chat last_message_preview
                {
                    "key": {"remoteJid": "120363099999@g.us", "fromMe": False, "id": "REACT_1"},
                    "message": {
                        "reactionMessage": {
                            "key": {"id": "GRP_MSG_1"},
                            "text": "👍",
                        }
                    },
                    "messageTimestamp": 1730003060,
                },
            ],
        }
    )

    grp_chat = MirroredChat.query.filter_by(instance_id=inst.id, remote_jid="120363099999@g.us").one()
    assert grp_chat.contact_name == "North Coast Investors VIP"
    assert grp_chat.last_message_preview == "Interested in Sahel units"
    assert grp_chat.unread_count == 1
    assert MirroredMessage.query.filter_by(wa_message_id="PROTO_NOISE_1").first() is None

    # Duplicate replay does NOT double-increment unread_count
    process_webhook_payload(
        {
            "event": "messages.upsert",
            "instance": inst.instance_name,
            "data": [
                {
                    "key": {"remoteJid": "120363099999@g.us", "fromMe": False, "id": "GRP_MSG_1"},
                    "message": {"conversation": "Interested in Sahel units"},
                    "messageTimestamp": 1730003000,
                }
            ],
        }
    )
    db.session.refresh(grp_chat)
    assert grp_chat.unread_count == 1

    # Outbound agent reply resets unread_count to 0 and updates preview
    process_webhook_payload(
        {
            "event": "messages.upsert",
            "instance": inst.instance_name,
            "data": [
                {
                    "key": {"remoteJid": "120363099999@g.us", "fromMe": True, "id": "GRP_OUT_1"},
                    "message": {"conversation": "Sending Sahel brochure"},
                    "messageTimestamp": 1730003100,
                }
            ],
        }
    )
    db.session.refresh(grp_chat)
    assert grp_chat.unread_count == 0
    assert grp_chat.last_message_preview == "Sending Sahel brochure"

    # Editing latest message via MESSAGES_UPDATE editedMessage wrapper updates chat preview
    process_webhook_payload(
        {
            "event": "messages.update",
            "instance": inst.instance_name,
            "data": [
                {
                    "key": {"id": "GRP_OUT_1"},
                    "update": {
                        "message": {
                            "editedMessage": {
                                "message": {"extendedTextMessage": {"text": "Sending Sahel brochure + payment plan"}}
                            }
                        }
                    },
                }
            ],
        }
    )
    db.session.refresh(grp_chat)
    assert grp_chat.last_message_preview == "Sending Sahel brochure + payment plan"

    # Media persistence writes into app.config["MEDIA_STORAGE_DIR"] (not hardcoded /data)
    process_webhook_payload(
        {
            "event": "messages.upsert",
            "instance": inst.instance_name,
            "data": [
                {
                    "key": {"remoteJid": "120363099999@g.us", "fromMe": False, "id": "IMG_MSG_1"},
                    "message": {"imageMessage": {"caption": "Floorplan", "mimetype": "image/png", "url": "https://mmg.whatsapp.net/x"}},
                    "messageTimestamp": 1730003200,
                }
            ],
        }
    )
    monkeypatch.setattr(
        "webhook_ingestor.EvolutionClient.get_base64_from_media_message",
        lambda self, inst_name, key: {"base64": "data:image/png;base64,iVBORw0KGgo=", "mimetype": "image/png"},
    )
    media_res = persist_media_for_message(inst.id, "IMG_MSG_1", {"id": "IMG_MSG_1"})
    assert media_res["status"] == "persisted"
    assert media_res["path"].startswith(app.config["MEDIA_STORAGE_DIR"])

    # Existing instance (409 on create_instance) still enforces webhook & passive settings
    mock_client = MagicMock()
    mock_client.create_instance.side_effect = EvolutionAPIError("Already exists", status_code=409)
    mgr = InstanceManager(client=mock_client)
    mgr.provision_agent_instance(agent_id="501", agent_name="Youssef", phone_number="201055500501", fetch_qr=False)
    mock_client.set_webhook.assert_called_once()
    mock_client.set_settings.assert_called_once()

    # Dev Console RBAC: AGENT with empty X-Agent-Id sees 0 instances/chats and cannot provision
    client = app.test_client()
    assert client.get("/api/dev/instances", headers={"X-Role": "AGENT"}).get_json()["instances"] == []
    assert client.get("/api/dev/chats", headers={"X-Role": "AGENT"}).get_json()["chats"] == []
    assert client.post("/api/dev/instances", headers={"X-Role": "AGENT", "X-Agent-Id": "501"}, json={}).status_code == 403

    # DEV_CONSOLE_API_KEY enforcement when configured
    app.config["DEV_CONSOLE_API_KEY"] = "secret-dev-key"
    try:
        assert client.get("/api/dev/instances", headers={"X-Role": "OWNER"}).status_code == 401
        assert (
            client.get("/api/dev/instances", headers={"X-Role": "OWNER", "X-Api-Key": "secret-dev-key"}).status_code
            == 200
        )
    finally:
        app.config.pop("DEV_CONSOLE_API_KEY", None)


def test_stateless_redis_routing_and_on_demand_media_proxy(app, monkeypatch):
    from routing_store import (
        ROUTING_TTL_SECONDS,
        bind_customer_to_device,
        bind_stanza_to_device,
        fast_dumps,
        fast_loads,
        resolve_device_by_customer,
        resolve_device_by_stanza,
    )

    monkeypatch.setattr("webhook_ingestor.publish_monitor_event", lambda *a, **kw: None)
    monkeypatch.setattr("instance_manager.publish_monitor_event", lambda *a, **kw: None)

    fake_redis_store = {}
    fake_ttls = {}

    class FakeRedis:
        def setex(self, k, ttl, v):
            fake_redis_store[k] = v
            fake_ttls[k] = ttl

        def get(self, k):
            return fake_redis_store.get(k)

    fake_r = FakeRedis()
    assert bind_stanza_to_device("STANZA_100", "device_alpha", redis_client=fake_r) is True
    assert bind_customer_to_device("201099988877@s.whatsapp.net", "device_alpha", redis_client=fake_r) is True
    assert resolve_device_by_stanza("STANZA_100", redis_client=fake_r) == "device_alpha"
    assert resolve_device_by_customer("201099988877@s.whatsapp.net", redis_client=fake_r) == "device_alpha"
    assert fake_ttls["wa_route:stanza:STANZA_100"] == ROUTING_TTL_SECONDS == 86400
    assert fake_ttls["wa_route:jid:201099988877@s.whatsapp.net"] == ROUTING_TTL_SECONDS == 86400

    # Zero-bloat orjson roundtrip
    raw_json = fast_dumps({"event": "messages.upsert", "ok": True})
    assert fast_loads(raw_json.encode("utf-8"))["event"] == "messages.upsert"

    # On-Demand Media Proxy: webhook ingestion does NOT download media; /api/dev/media/<id> downloads on demand
    inst = AgentInstance(
        agent_id="777",
        agent_name="OnDemand Agent",
        phone_number="201077777777",
        instance_name="agent_777_201077777777",
        socket_status="OPEN",
    )
    db.session.add(inst)
    db.session.commit()

    media_fetch_calls = []

    def fake_get_b64(self, inst_name, key):
        media_fetch_calls.append((inst_name, key))
        return {"base64": "data:image/png;base64,iVBORw0KGgo=", "mimetype": "image/png"}

    monkeypatch.setattr("webhook_ingestor.EvolutionClient.get_base64_from_media_message", fake_get_b64)

    mock_celery = MagicMock()
    process_webhook_payload(
        {
            "event": "messages.upsert",
            "instance": inst.instance_name,
            "data": [
                {
                    "key": {"remoteJid": "201012345678@s.whatsapp.net", "fromMe": False, "id": "ONDEMAND_IMG_1"},
                    "message": {"imageMessage": {"caption": "Brochure", "mimetype": "image/png"}},
                    "messageTimestamp": 1730004000,
                }
            ],
        },
        celery_sender=mock_celery,
    )
    # Neither Celery media task nor Evolution media download ran during webhook ingestion
    mock_celery.send_task.assert_not_called()
    assert media_fetch_calls == []

    msg = MirroredMessage.query.filter_by(wa_message_id="ONDEMAND_IMG_1").one()
    assert msg.media_local_path is None

    # Now device requests GET /api/dev/media/<msg.id> -> downloaded on demand and served
    client = app.test_client()
    media_resp = client.get(f"/api/dev/media/{msg.id}", headers={"X-Role": "OWNER"})
    assert media_resp.status_code == 200
    assert len(media_fetch_calls) == 1
    db.session.refresh(msg)
    assert msg.media_status == "PERSISTED"
    assert msg.media_local_path is not None


def test_gateway_zombie_404_halt_and_idle_sleep(app, monkeypatch):
    from datetime import timedelta
    from config import get_instance_sleep_state, touch_instance_activity
    from evolution_client import EvolutionAPIError
    from models import utcnow

    monkeypatch.setattr("recovery_manager.publish_monitor_event", lambda *a, **kw: None)
    monkeypatch.setattr("instance_manager.publish_monitor_event", lambda *a, **kw: None)

    mock_evo = MagicMock()
    mock_evo.connection_state.side_effect = EvolutionAPIError("Not found", status_code=404)

    inst = AgentInstance(
        agent_id="888",
        agent_name="Idle Agent",
        phone_number="201088880000",
        instance_name="agent_888_201088880000",
        socket_status="OPEN",
        last_message_at=utcnow() - timedelta(hours=2),
    )
    db.session.add(inst)
    db.session.commit()

    # Old last_message_at without live activity -> detected as sleeping
    assert get_instance_sleep_state(inst.id, inst.last_message_at, inst.socket_status) == "sleeping"

    # When 404 is returned on connectionState, zombie watchdog resets to CREATED cleanly without restart loop
    mgr = ConnectionRecoveryManager(client=mock_evo)
    res = mgr.check_zombie_sockets()
    assert res == [{"instance": inst.instance_name, "action": "missing_on_evolution", "status_code": 404}]
    mock_evo.restart_instance.assert_not_called()
    db.session.refresh(inst)
    assert inst.socket_status == "CREATED"
    assert get_instance_sleep_state(inst.id, inst.last_message_at, inst.socket_status) == "unopened"
    touch_instance_activity(inst.id)

