"""Tests for persistent DB LID -> phone mapping, split chat auto-merge, and one-off merge script."""
from datetime import datetime, timedelta, timezone

from app import clients_service
from app.extensions import db
from app.integrations import evolution
from app.models import (
    AIProcessingRun,
    AIResponseDecision,
    ClientContact,
    Conversation,
    EvolutionWebhookEvent,
    Lead,
    Message,
    MessageMedia,
    UserAccount,
    WhatsAppLidMapping,
    WhatsAppPhoneNumber,
    utcnow,
)


def _setup_evo_line(app, code: str, display_number: str, instance_name: str):
    with app.app_context():
        agent = UserAccount.query.filter_by(account_code=code).one()
        line = WhatsAppPhoneNumber(
            agent_id=agent.id,
            phone_number_id=f"evo:{instance_name}",
            display_number=display_number,
            verified_at=utcnow(),
            active=True,
        )
        db.session.add(line)
        db.session.flush()
        evolution.set_instance_name(line, instance_name)
        db.session.commit()
        return line.id, agent.id


def test_quoted_reply_learns_lid_mapping_merges_split_chat_and_resolves_future_inbound(app, agent_client, monkeypatch):
    monkeypatch.delenv("REDIS_URL", raising=False)
    _, code = agent_client("hisham_agent", "pass-1234", ["whatsapp.view_assigned", "whatsapp.send"])
    line_id, _ = _setup_evo_line(app, code, "201020889951", f"agent_{code.lower()}")
    inst = f"agent_{code.lower()}"
    base_ts = int(datetime(2026, 11, 25, 10, 0, 0, tzinfo=timezone.utc).timestamp())

    with app.app_context():
        # 1. Outbound message from linked phone arrives rewritten as @s.whatsapp.net
        evolution.handle_webhook_payload(
            {
                "event": "messages.upsert",
                "instance": inst,
                "data": {
                    "key": {
                        "id": "OUT_1",
                        "fromMe": True,
                        "remoteJid": "201018587669@s.whatsapp.net",
                        "remoteJidAlt": "201018587669@s.whatsapp.net",
                        "addressingMode": "lid",
                    },
                    "pushName": "OwnerPhone",
                    "message": {"conversation": "Hi Hisham"},
                    "messageTimestamp": base_ts,
                },
            }
        )
        # 2. Inbound message arrives as @lid without remoteJidAlt -> creates split lid: chat
        evolution.handle_webhook_payload(
            {
                "event": "messages.upsert",
                "instance": inst,
                "data": {
                    "key": {
                        "id": "IN_1",
                        "fromMe": False,
                        "remoteJid": "150263960748233@lid",
                        "addressingMode": "lid",
                    },
                    "pushName": "Hisham Mohamed",
                    "message": {"conversation": "Hello back"},
                    "messageTimestamp": base_ts + 30,
                },
            }
        )
        db.session.commit()

        assert ClientContact.query.filter_by(phone="201018587669").count() == 1
        assert ClientContact.query.filter_by(phone=f"lid:{code}:150263960748233").count() == 1
        assert Conversation.query.filter_by(number_id=line_id).count() == 2

        # 3. Outbound message quotes IN_1 with contextInfo.participant = 150263960748233@lid
        evolution.handle_webhook_payload(
            {
                "event": "messages.upsert",
                "instance": inst,
                "data": {
                    "key": {
                        "id": "OUT_2",
                        "fromMe": True,
                        "remoteJid": "201018587669@s.whatsapp.net",
                        "remoteJidAlt": "201018587669@s.whatsapp.net",
                        "addressingMode": "lid",
                    },
                    "pushName": "OwnerPhone",
                    "message": {
                        "extendedTextMessage": {
                            "text": "Got it!",
                            "contextInfo": {
                                "stanzaId": "IN_1",
                                "participant": "150263960748233@lid",
                                "quotedMessage": {"conversation": "Hello back"},
                            },
                        }
                    },
                    "messageTimestamp": base_ts + 60,
                },
            }
        )
        db.session.commit()

        # Mapping persisted in DB, split lid: contact & conversation merged into phone contact
        mapping = WhatsAppLidMapping.query.filter_by(line_id=line_id, lid="150263960748233").first()
        assert mapping is not None
        assert mapping.phone == "201018587669"
        assert ClientContact.query.filter_by(phone=f"lid:{code}:150263960748233").first() is None
        convs = Conversation.query.filter_by(number_id=line_id).all()
        assert len(convs) == 1
        merged_conv = convs[0]
        msgs = Message.query.filter_by(conversation_id=merged_conv.id).order_by(Message.timestamp.asc()).all()
        assert [(m.provider_message_id, m.direction) for m in msgs] == [
            ("OUT_1", "out"),
            ("IN_1", "in"),
            ("OUT_2", "out"),
        ]
        # Name copied from lid contact and unread_count reconciled to 0 (OUT_2 is newer than IN_1)
        winner = db.session.get(ClientContact, merged_conv.contact_id)
        assert winner.phone == "201018587669"
        assert winner.name == "Hisham Mohamed"
        assert merged_conv.unread_count == 0

        # 4. Future inbound @lid message (still no remoteJidAlt, no Redis) routes straight into merged_conv
        evolution.handle_webhook_payload(
            {
                "event": "messages.upsert",
                "instance": inst,
                "data": {
                    "key": {
                        "id": "IN_2",
                        "fromMe": False,
                        "remoteJid": "150263960748233@lid",
                        "addressingMode": "lid",
                    },
                    "pushName": "Hisham Mohamed",
                    "message": {"conversation": "Still same thread"},
                    "messageTimestamp": base_ts + 90,
                },
            }
        )
        db.session.commit()

        assert Conversation.query.filter_by(number_id=line_id).count() == 1
        assert ClientContact.query.filter(ClientContact.phone.like("lid:%")).count() == 0
        msgs_after = Message.query.filter_by(conversation_id=merged_conv.id).order_by(Message.timestamp.asc()).all()
        assert [m.provider_message_id for m in msgs_after] == ["OUT_1", "IN_1", "OUT_2", "IN_2"]
        assert msgs_after[-1].sender_phone == "201018587669"


def test_self_lid_never_mapped_to_client_and_pushname_alone_never_maps(app, agent_client, monkeypatch):
    monkeypatch.delenv("REDIS_URL", raising=False)
    _, code = agent_client("self_guard_ag", "pass-1234", ["whatsapp.view_assigned", "whatsapp.send"])
    line_id, _ = _setup_evo_line(app, code, "201020889951", f"agent_{code.lower()}")
    inst = f"agent_{code.lower()}"
    base_ts = int(datetime(2026, 11, 25, 11, 0, 0, tzinfo=timezone.utc).timestamp())

    with app.app_context():
        # Inbound @lid message quotes our own message -> teaches self_lid = 17029998342351
        evolution.handle_webhook_payload(
            {
                "event": "messages.upsert",
                "instance": inst,
                "data": {
                    "key": {"id": "SELF_Q_1", "fromMe": False, "remoteJid": "99887766554433@lid"},
                    "pushName": "Same Display Name",
                    "message": {
                        "extendedTextMessage": {
                            "text": "Replying to you",
                            "contextInfo": {"stanzaId": "OLD_OUT_1", "participant": "17029998342351@lid"},
                        }
                    },
                    "messageTimestamp": base_ts,
                },
            }
        )
        # PN chat with IDENTICAL pushName quotes our own message (self_lid) -> must NOT map self_lid or pushName!
        evolution.handle_webhook_payload(
            {
                "event": "messages.upsert",
                "instance": inst,
                "data": {
                    "key": {"id": "PN_OUT_1", "fromMe": True, "remoteJid": "201097283081@s.whatsapp.net"},
                    "pushName": "Same Display Name",
                    "message": {
                        "extendedTextMessage": {
                            "text": "Quoting my own message",
                            "contextInfo": {"stanzaId": "OLD_OUT_2", "participant": "17029998342351@lid"},
                        }
                    },
                    "messageTimestamp": base_ts + 20,
                },
            }
        )
        # CONTACTS_UPSERT with same pushName on PN and LID (no shared ID) must NOT map either
        evolution.handle_webhook_payload(
            {
                "event": "contacts.upsert",
                "instance": inst,
                "data": [
                    {"remoteJid": "201097283081@s.whatsapp.net", "pushName": "Same Display Name"},
                    {"remoteJid": "99887766554433@lid", "pushName": "Same Display Name"},
                ],
            }
        )
        db.session.commit()

        line = db.session.get(WhatsAppPhoneNumber, line_id)
        assert evolution.get_line_self_lid(line) == "17029998342351"
        assert WhatsAppLidMapping.query.filter_by(line_id=line_id).count() == 0
        assert Conversation.query.filter_by(number_id=line_id).count() == 2

        # Hex Baileys message IDs (e.g. 3EB0...) or Prisma CUIDs in `id` must NEVER be parsed as phone numbers
        assert evolution._extract_jid_pair_from_payload(
            "150263960748233@lid",
            {"id": "3EB0E0CA82D06D8A8EE391", "remoteJid": "150263960748233@lid"},
            {"id": "cmx2dthju005omv5awq4xecvc"},
        ) == ("", "")


def test_messages_update_device_lid_and_shared_message_id_merge_without_duplicates(app, agent_client, monkeypatch):
    monkeypatch.delenv("REDIS_URL", raising=False)
    _, code = agent_client("dup_merge_ag", "pass-1234", ["whatsapp.view_assigned", "whatsapp.send"])
    line_id, _ = _setup_evo_line(app, code, "201020889951", f"agent_{code.lower()}")
    inst = f"agent_{code.lower()}"
    base_ts = int(datetime(2026, 11, 25, 12, 0, 0, tzinfo=timezone.utc).timestamp())

    with app.app_context():
        # Create PN chat and LID chat that BOTH contain a colliding provider_message_id + FKs (AI decision, media, lead)
        c_pn = ClientContact(phone="201033228813", name="Moruto Mohamed")
        c_lid = ClientContact(phone=f"lid:{code}:253236187517163", name="Mohamed")
        db.session.add_all([c_pn, c_lid])
        db.session.flush()

        conv_pn = Conversation(contact_id=c_pn.id, number_id=line_id, last_message_at=utcnow())
        conv_lid = Conversation(contact_id=c_lid.id, number_id=line_id, last_message_at=utcnow())
        db.session.add_all([conv_pn, conv_lid])
        db.session.flush()

        db.session.add_all([
            Lead(contact_id=c_pn.id, conversation_id=conv_pn.id, source="whatsapp"),
            Lead(contact_id=c_lid.id, conversation_id=conv_lid.id, source="whatsapp"),
        ])

        t1 = datetime.fromtimestamp(base_ts, tz=timezone.utc)
        t2 = datetime.fromtimestamp(base_ts + 30, tz=timezone.utc)
        m_pn_dup = Message(
            conversation_id=conv_pn.id, direction="in", provider_message_id="SHARED_1",
            msg_type="image", body="Photo", sender_phone=c_pn.phone, timestamp=t1, status="received",
            meta={"remote_jid": "201033228813@s.whatsapp.net"},
        )
        m_lid_dup = Message(
            conversation_id=conv_lid.id, direction="in", provider_message_id="SHARED_1",
            msg_type="image", body="Photo", sender_phone=c_lid.phone, timestamp=t1, status="read",
            meta={"remote_jid": "253236187517163@lid", "lid_jid": "253236187517163@lid"},
        )
        m_lid_only = Message(
            conversation_id=conv_lid.id, direction="in", provider_message_id="LID_ONLY_2",
            msg_type="text", body="Only in LID", sender_phone=c_lid.phone, timestamp=t2, status="received",
            meta={"remote_jid": "253236187517163@lid"},
        )
        db.session.add_all([m_pn_dup, m_lid_dup, m_lid_only])
        db.session.flush()

        db.session.add(MessageMedia(message_id=m_lid_dup.id, media_id="m1", mime="image/jpeg", filename="a.jpg", status="stored", stored_name="stored_a.jpg"))
        run = AIProcessingRun(message_id=m_lid_only.id, status="done")
        db.session.add(run)
        db.session.flush()
        db.session.add(AIResponseDecision(run_id=run.id, conversation_id=conv_lid.id, decision="approval", status="pending", suggested_reply="Hi"))
        db.session.commit()

        # MESSAGES_UPDATE arrives with device-suffixed LID matching SHARED_1 -> learns mapping & merges cleanly!
        evolution.handle_webhook_payload(
            {
                "event": "messages.update",
                "instance": inst,
                "data": {
                    "keyId": "SHARED_1",
                    "remoteJid": "253236187517163:19@lid",
                    "status": "READ",
                },
            }
        )
        db.session.commit()

        mapping = WhatsAppLidMapping.query.filter_by(line_id=line_id, lid="253236187517163").first()
        assert mapping is not None and mapping.phone == "201033228813"
        assert ClientContact.query.filter_by(phone=f"lid:{code}:253236187517163").first() is None
        assert Conversation.query.filter_by(number_id=line_id).count() == 1

        merged_msgs = Message.query.filter_by(conversation_id=conv_pn.id).order_by(Message.timestamp.asc()).all()
        assert [m.provider_message_id for m in merged_msgs] == ["SHARED_1", "LID_ONLY_2"]
        # Media and higher status survived dedupe; AI decision moved cleanly to conv_pn
        assert merged_msgs[0].status == "read"
        assert MessageMedia.query.filter_by(message_id=merged_msgs[0].id).one().stored_name == "stored_a.jpg"
        assert AIResponseDecision.query.filter_by(conversation_id=conv_pn.id).count() == 1
        assert Lead.query.filter_by(conversation_id=conv_pn.id).count() == 1


def test_contacts_payload_renames_lid_only_contact_in_place_and_lines_stay_isolated(app, agent_client, monkeypatch):
    monkeypatch.delenv("REDIS_URL", raising=False)
    _, code_a = agent_client("iso_a", "pass-1234", ["whatsapp.view_assigned", "whatsapp.send"])
    _, code_b = agent_client("iso_b", "pass-1234", ["whatsapp.view_assigned", "whatsapp.send"])
    line_a_id, _ = _setup_evo_line(app, code_a, "201011111111", f"agent_{code_a.lower()}")
    line_b_id, _ = _setup_evo_line(app, code_b, "201022222222", f"agent_{code_b.lower()}")
    inst_a = f"agent_{code_a.lower()}"
    inst_b = f"agent_{code_b.lower()}"
    base_ts = int(datetime(2026, 11, 25, 13, 0, 0, tzinfo=timezone.utc).timestamp())

    with app.app_context():
        # Inbound LID-only message on line A before any PN contact exists
        evolution.handle_webhook_payload(
            {
                "event": "messages.upsert",
                "instance": inst_a,
                "data": {
                    "key": {"id": "A_IN_1", "fromMe": False, "remoteJid": "55566677788899@lid"},
                    "pushName": "Nadia",
                    "message": {"conversation": "Salam"},
                    "messageTimestamp": base_ts,
                },
            }
        )
        db.session.commit()
        c_before = ClientContact.query.filter_by(phone=f"lid:{code_a}:55566677788899").one()
        orig_cid = c_before.id

        # CONTACTS_UPSERT exposes both lid and phoneNumber on line A -> renames in-place!
        evolution.handle_webhook_payload(
            {
                "event": "contacts.upsert",
                "instance": inst_a,
                "data": [{"id": "55566677788899@lid", "phoneNumber": "201055566677@s.whatsapp.net", "pushName": "Nadia"}],
            }
        )
        db.session.commit()

        c_after = db.session.get(ClientContact, orig_cid)
        assert c_after is not None and c_after.phone == "201055566677"
        assert WhatsAppLidMapping.query.filter_by(line_id=line_a_id, lid="55566677788899").one().phone == "201055566677"

        # Same LID arriving on line B must NOT inherit line A's mapping
        evolution.handle_webhook_payload(
            {
                "event": "messages.upsert",
                "instance": inst_b,
                "data": {
                    "key": {"id": "B_IN_1", "fromMe": False, "remoteJid": "55566677788899@lid"},
                    "pushName": "Someone Else",
                    "message": {"conversation": "Hi B"},
                    "messageTimestamp": base_ts + 10,
                },
            }
        )
        db.session.commit()
        assert ClientContact.query.filter_by(phone=f"lid:{code_b}:55566677788899").first() is not None
        assert WhatsAppLidMapping.query.filter_by(line_id=line_b_id, lid="55566677788899").first() is None


def test_merge_script_dry_run_and_apply_idempotent(app, agent_client):
    from scripts import merge_split_lid_conversations as merge_script

    _, code = agent_client("script_ag", "pass-1234", ["whatsapp.view_assigned", "whatsapp.send"])
    line_id, _ = _setup_evo_line(app, code, "201020889951", f"agent_{code.lower()}")
    inst = f"agent_{code.lower()}"
    t0 = utcnow() - timedelta(hours=1)

    with app.app_context():
        # Seed split pair (no quoted message, linked ONLY via MESSAGES_SET vs MESSAGES_UPSERT in evolution_webhook_events)
        c_pn = ClientContact(phone="201018587669", name="Hisham")
        c_lid = ClientContact(phone=f"lid:{code}:150263960748233", name="Hisham")
        c_ok = ClientContact(phone="201097283081", name="Unaffected")
        db.session.add_all([c_pn, c_lid, c_ok])
        db.session.flush()
        conv_pn = Conversation(contact_id=c_pn.id, number_id=line_id, last_message_at=t0)
        conv_lid = Conversation(contact_id=c_lid.id, number_id=line_id, last_message_at=t0 + timedelta(minutes=1))
        conv_ok = Conversation(contact_id=c_ok.id, number_id=line_id, last_message_at=t0)
        db.session.add_all([conv_pn, conv_lid, conv_ok])
        db.session.flush()
        db.session.add_all([
            Message(conversation_id=conv_pn.id, direction="out", provider_message_id="M_OUT_1", body="hi", timestamp=t0, status="sent"),
            Message(conversation_id=conv_lid.id, direction="in", provider_message_id="M_IN_1", body="yo", timestamp=t0 + timedelta(minutes=1), status="received"),
            Message(conversation_id=conv_ok.id, direction="in", provider_message_id="OK_1", body="ok", timestamp=t0, status="received"),
        ])
        db.session.add_all([
            EvolutionWebhookEvent(
                instance_name=inst, line_id=line_id, event_type="MESSAGES_UPSERT", status="done",
                payload={"event": "messages.upsert", "instance": inst, "data": {"key": {"id": "M_OUT_1", "fromMe": True, "remoteJid": "201018587669@s.whatsapp.net"}}},
            ),
            EvolutionWebhookEvent(
                instance_name=inst, line_id=line_id, event_type="MESSAGES_SET", status="done",
                payload={"event": "messages.set", "instance": inst, "data": {"messages": [{"key": {"id": "M_OUT_1", "fromMe": True, "remoteJid": "150263960748233@lid"}}]}},
            ),
        ])
        db.session.commit()

        line = db.session.get(WhatsAppPhoneNumber, line_id)
        mappings = merge_script._discover_mappings_for_line(line, self_lid="", use_evolution_api=False)
        assert "150263960748233" in mappings
        assert mappings["150263960748233"][0] == "201018587669"

        # Dry-run leaves DB untouched
        dry_res = clients_service.merge_lid_contact_into_phone(line, "150263960748233", "201018587669", dry_run=True)
        assert dry_res["action"] == "merge"
        assert Conversation.query.filter_by(number_id=line_id).count() == 3

        # Apply merges split pair and leaves unaffected chat untouched
        rec_res = evolution.record_lid_mapping(line, "150263960748233", "201018587669", source="backfill", auto_merge=True)
        db.session.commit()
        assert rec_res["saved"] is True
        assert rec_res["merge"]["action"] == "merged"
        assert Conversation.query.filter_by(number_id=line_id).count() == 2
        assert Message.query.filter_by(conversation_id=conv_pn.id).count() == 2
        assert Message.query.filter_by(conversation_id=conv_ok.id).count() == 1

        # Second run is a clean no-op
        rec_res_2 = evolution.record_lid_mapping(line, "150263960748233", "201018587669", source="backfill", auto_merge=True)
        assert rec_res_2["saved"] is False
        assert rec_res_2["merge"]["action"] == "noop"
