"""Tests for sending images & videos in WhatsApp chat and forwarding properties with their images & videos."""
import io

from PIL import Image

from app import services
from app.extensions import db
from app.integrations import evolution, whatsapp as wa
from app.models import ClientContact, Conversation, Message, MessageMedia, UserAccount, WhatsAppPhoneNumber, utcnow


def _jpeg_bytes(color=(200, 40, 40)):
    buf = io.BytesIO()
    Image.new("RGB", (24, 24), color).save(buf, "JPEG")
    return buf.getvalue()


def _webp_bytes(color=(40, 120, 200)):
    buf = io.BytesIO()
    Image.new("RGB", (20, 20), color).save(buf, "WEBP")
    return buf.getvalue()


def _mp4_bytes():
    return b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom" + b"\x00" * 64


def _setup_evolution_chat(app, phone="201012345678"):
    with app.app_context():
        owner = UserAccount.query.filter_by(role="owner").one()
        services.set_setting("whatsapp_provider", "evolution")
        line = WhatsAppPhoneNumber(
            phone_number_id="evo:owner_line",
            display_number="201099999999",
            agent_id=owner.id,
            active=True,
        )
        db.session.add(line)
        db.session.flush()
        services.set_setting(f"wa_line_{line.id}_evolution_instance", "owner_line")
        contact = ClientContact(phone=phone, name="Client A", primary_agent_id=owner.id)
        db.session.add(contact)
        db.session.flush()
        now = utcnow()
        conv = Conversation(
            contact_id=contact.id,
            number_id=line.id,
            assigned_account_id=None,
            last_inbound_at=now,
            last_message_at=now,
        )
        db.session.add(conv)
        db.session.flush()
        db.session.add(Message(
            conversation_id=conv.id,
            direction="in",
            msg_type="text",
            body="Hello, show me units",
            sender_phone=phone,
            recipient_phone=line.display_number,
            status="received",
            timestamp=now,
        ))
        db.session.commit()
        return conv.id, owner.account_code


def _setup_official_chat(app, phone="201055551111"):
    with app.app_context():
        owner = UserAccount.query.filter_by(role="owner").one()
        services.set_setting("whatsapp_provider", "official")
        from app import secrets_store
        secrets_store.set_secret("whatsapp_access_token", "test-meta-token")
        secrets_store.set_secret("whatsapp_phone_number_id", "9988776655")
        line = WhatsAppPhoneNumber(
            phone_number_id="9988776655",
            display_number="201088888888",
            default_agent_id=owner.id,
            active=True,
        )
        db.session.add(line)
        db.session.flush()
        contact = ClientContact(phone=phone, name="Meta Client", primary_agent_id=owner.id)
        db.session.add(contact)
        db.session.flush()
        now = utcnow()
        conv = Conversation(
            contact_id=contact.id,
            number_id=line.id,
            assigned_account_id=None,
            last_inbound_at=now,
            last_message_at=now,
        )
        db.session.add(conv)
        db.session.flush()
        db.session.add(Message(
            conversation_id=conv.id,
            direction="in",
            msg_type="text",
            body="Hi from Meta",
            sender_phone=phone,
            recipient_phone=line.display_number,
            status="received",
            timestamp=now,
        ))
        db.session.commit()
        return conv.id


def test_send_image_and_video_via_evolution(app, owner, monkeypatch):
    cid, owner_code = _setup_evolution_chat(app)
    sent_calls = []

    def fake_send_media(line, recipient_phone, *, media_type, file_bytes, mime, filename="", caption=""):
        sent_calls.append({
            "recipient": recipient_phone,
            "media_type": media_type,
            "size": len(file_bytes),
            "mime": mime,
            "filename": filename,
            "caption": caption,
        })
        return f"evo_media_{len(sent_calls)}"

    monkeypatch.setattr(evolution, "send_media", fake_send_media)

    img_data = _jpeg_bytes()
    r_img = owner.http.post(
        f"/api/whatsapp/conversations/{cid}/media?agent={owner_code}",
        data={"file": (io.BytesIO(img_data), "living_room.jpg", "image/jpeg"), "caption": "Main hall"},
        content_type="multipart/form-data",
        headers={"X-CSRF-Token": owner.csrf},
    )
    assert r_img.status_code == 201, r_img.get_json()
    m_img = r_img.get_json()["message"]
    assert m_img["type"] == "image"
    assert m_img["body"] == "Main hall"
    assert m_img["status"] == "sent"
    assert m_img["media"]["status"] == "stored"
    assert m_img["media"]["mime"] == "image/jpeg"
    assert sent_calls[0]["media_type"] == "image"
    assert sent_calls[0]["caption"] == "Main hall"

    # Media endpoint serves the stored outbound image
    dl = owner.http.get(f"/api/whatsapp/media/{m_img['media']['id']}?agent={owner_code}")
    assert dl.status_code == 200
    assert dl.data == img_data

    # Send MP4 video
    vid_data = _mp4_bytes()
    r_vid = owner.http.post(
        f"/api/whatsapp/conversations/{cid}/media?agent={owner_code}",
        data={"file": (io.BytesIO(vid_data), "tour.mp4", "video/mp4"), "caption": "Walkthrough"},
        content_type="multipart/form-data",
        headers={"X-CSRF-Token": owner.csrf},
    )
    assert r_vid.status_code == 201, r_vid.get_json()
    m_vid = r_vid.get_json()["message"]
    assert m_vid["type"] == "video"
    assert m_vid["body"] == "Walkthrough"
    assert m_vid["status"] == "sent"
    assert m_vid["media"]["mime"] == "video/mp4"
    assert sent_calls[1]["media_type"] == "video"
    assert sent_calls[1]["size"] == len(vid_data)


def test_send_webp_and_video_via_meta_cloud_api(app, owner, monkeypatch):
    cid = _setup_official_chat(app)
    uploads = []
    sends = []

    def fake_upload(cfg, phone_number_id, file_bytes, mime, filename):
        uploads.append({"mime": mime, "filename": filename, "size": len(file_bytes)})
        return f"meta_mid_{len(uploads)}"

    def fake_send(cfg, phone_number_id, payload):
        sends.append(payload)
        return f"wamid.{len(sends)}"

    monkeypatch.setattr(wa, "upload_media", fake_upload)
    monkeypatch.setattr(wa, "send", fake_send)

    # WebP image should be converted to JPEG for Meta Cloud API
    r_webp = owner.http.post(
        f"/api/whatsapp/conversations/{cid}/media",
        data={"file": (io.BytesIO(_webp_bytes()), "photo.webp", "image/webp"), "caption": "Balcony"},
        content_type="multipart/form-data",
        headers={"X-CSRF-Token": owner.csrf},
    )
    assert r_webp.status_code == 201, r_webp.get_json()
    assert uploads[0]["mime"] == "image/jpeg"
    assert sends[0]["type"] == "image"
    assert sends[0]["image"]["id"] == "meta_mid_1"
    assert sends[0]["image"]["caption"] == "Balcony"

    # MP4 video uploaded as-is
    r_vid = owner.http.post(
        f"/api/whatsapp/conversations/{cid}/media",
        data={"file": (io.BytesIO(_mp4_bytes()), "clip.mp4", "video/mp4")},
        content_type="multipart/form-data",
        headers={"X-CSRF-Token": owner.csrf},
    )
    assert r_vid.status_code == 201, r_vid.get_json()
    assert uploads[1]["mime"] == "video/mp4"
    assert sends[1]["type"] == "video"
    assert sends[1]["video"]["id"] == "meta_mid_2"


def test_send_media_rejects_bad_types_and_spoofed_magic(app, owner):
    cid, owner_code = _setup_evolution_chat(app)
    r_bad_mime = owner.http.post(
        f"/api/whatsapp/conversations/{cid}/media?agent={owner_code}",
        data={"file": (io.BytesIO(b"hello"), "note.txt", "text/plain")},
        content_type="multipart/form-data",
        headers={"X-CSRF-Token": owner.csrf},
    )
    assert r_bad_mime.status_code == 415

    r_spoof = owner.http.post(
        f"/api/whatsapp/conversations/{cid}/media?agent={owner_code}",
        data={"file": (io.BytesIO(b"not a real jpeg"), "fake.jpg", "image/jpeg")},
        content_type="multipart/form-data",
        headers={"X-CSRF-Token": owner.csrf},
    )
    assert r_spoof.status_code == 415


def test_forward_property_includes_ad_images_and_videos(app, owner, monkeypatch):
    cid, owner_code = _setup_evolution_chat(app)
    with app.app_context():
        services.set_setting("outbound_hourly_cap", 50)
        db.session.commit()
    sent_texts = []
    sent_media = []

    def fake_send_text(line, recipient_phone, text):
        sent_texts.append(text)
        return f"evo_txt_{len(sent_texts)}"

    def fake_send_media(line, recipient_phone, *, media_type, file_bytes, mime, filename="", caption=""):
        sent_media.append({"type": media_type, "filename": filename, "mime": mime, "size": len(file_bytes)})
        return f"evo_med_{len(sent_media)}"

    monkeypatch.setattr(evolution, "send_message", fake_send_text)
    monkeypatch.setattr(evolution, "send_media", fake_send_media)

    # Create a property with an ad, 2 images, and 1 video
    p_res = owner.post("/api/properties", {
        "title": "Zamalek Penthouse",
        "city": "Cairo",
        "property_type": "apartment",
        "price": 12000000,
        "area": 240,
        "bedrooms": 4,
        "availability": "available",
        "ad": "Luxury penthouse in Zamalek with full Nile view!",
    })
    assert p_res.status_code == 201, p_res.json
    code = p_res.json["property"]["code"]

    m1 = owner.http.post(
        f"/api/properties/{code}/media",
        data={"file": (io.BytesIO(_jpeg_bytes((200, 10, 10))), "view1.jpg", "image/jpeg")},
        content_type="multipart/form-data",
        headers={"X-CSRF-Token": owner.csrf},
    )
    assert m1.status_code == 201
    m2 = owner.http.post(
        f"/api/properties/{code}/media",
        data={"file": (io.BytesIO(_jpeg_bytes((10, 200, 10))), "view2.jpg", "image/jpeg")},
        content_type="multipart/form-data",
        headers={"X-CSRF-Token": owner.csrf},
    )
    assert m2.status_code == 201
    m3 = owner.http.post(
        f"/api/properties/{code}/media",
        data={"file": (io.BytesIO(_mp4_bytes()), "penthouse_tour.mp4", "video/mp4")},
        content_type="multipart/form-data",
        headers={"X-CSRF-Token": owner.csrf},
    )
    assert m3.status_code == 201

    # Forward the property to the WhatsApp conversation
    fwd = owner.post(f"/api/whatsapp/conversations/{cid}/forward-property?agent={owner_code}", {
        "property_code": code,
    })
    assert fwd.status_code == 201, fwd.json
    assert fwd.json["property_code"] == code
    assert fwd.json["media_count"] == 3
    assert len(fwd.json["messages"]) == 4
    assert sent_texts == ["Luxury penthouse in Zamalek with full Nile view!"]
    assert [m["type"] for m in sent_media] == ["image", "image", "video"]
    assert [m["filename"] for m in sent_media] == ["view1.jpg", "view2.jpg", "penthouse_tour.mp4"]

    # Forwarding with a subset of media_ids and custom text
    m1_id = m1.get_json()["media"]["id"]
    m3_id = m3.get_json()["media"]["id"]
    fwd2 = owner.post(f"/api/whatsapp/conversations/{cid}/forward-property?agent={owner_code}", {
        "property_code": code,
        "text": "Custom caption for VIP client",
        "media_ids": [m1_id, m3_id],
    })
    assert fwd2.status_code == 201, fwd2.json
    assert fwd2.json["media_count"] == 2
    assert len(fwd2.json["messages"]) == 3
    assert sent_texts[-1] == "Custom caption for VIP client"
    assert [m["filename"] for m in sent_media[-2:]] == ["view1.jpg", "penthouse_tour.mp4"]


def test_forward_existing_media_message_between_chats(app, owner, monkeypatch):
    cid1, owner_code = _setup_evolution_chat(app, phone="201011112222")
    with app.app_context():
        owner_acc = UserAccount.query.filter_by(role="owner").one()
        line = WhatsAppPhoneNumber.query.filter_by(agent_id=owner_acc.id).one()
        c2 = ClientContact(phone="201033334444", name="Client B", primary_agent_id=owner_acc.id)
        db.session.add(c2)
        db.session.flush()
        now = utcnow()
        conv2 = Conversation(contact_id=c2.id, number_id=line.id, assigned_account_id=owner_acc.id,
                             last_inbound_at=now, last_message_at=now)
        db.session.add(conv2)
        db.session.flush()
        db.session.add(Message(conversation_id=conv2.id, direction="in", msg_type="text", body="Hi",
                               sender_phone=c2.phone, recipient_phone=line.display_number, status="received", timestamp=now))
        db.session.commit()
        cid2 = conv2.id

    sent_media = []
    monkeypatch.setattr(
        evolution,
        "send_media",
        lambda line, phone, *, media_type, file_bytes, mime, filename="", caption="": (
            sent_media.append((phone, media_type, caption)) or f"evo_fwd_{len(sent_media)}"
        ),
    )

    r_img = owner.http.post(
        f"/api/whatsapp/conversations/{cid1}/media?agent={owner_code}",
        data={"file": (io.BytesIO(_jpeg_bytes()), "floorplan.jpg", "image/jpeg"), "caption": "Floor plan"},
        content_type="multipart/form-data",
        headers={"X-CSRF-Token": owner.csrf},
    )
    assert r_img.status_code == 201
    mid1 = r_img.get_json()["message"]["id"]

    r_fwd = owner.post(f"/api/whatsapp/conversations/{cid2}/messages/{mid1}/forward?agent={owner_code}", {})
    assert r_fwd.status_code == 201, r_fwd.json
    fwd_msg = r_fwd.json["message"]
    assert fwd_msg["type"] == "image"
    assert fwd_msg["body"] == "Floor plan"
    assert fwd_msg["meta"].get("manually_forwarded") is True
    assert sent_media[-1] == ("201033334444", "image", "Floor plan")


def test_length_based_typing_delay_and_meta_typing_indicator(app, owner, monkeypatch):
    from app import outbound_config, outbound_queue

    with app.app_context():
        cfg = outbound_config.get_config()
        assert cfg.cooldown_enabled is False
        assert outbound_queue.compute_typing_duration("", cfg) == 0.0
        assert outbound_queue.compute_typing_duration("Hi", cfg) == 0.5
        short_d = outbound_queue.compute_typing_duration("Short reply", cfg)
        long_d = outbound_queue.compute_typing_duration("A" * 160, cfg)
        max_d = outbound_queue.compute_typing_duration("A" * 1000, cfg)
        assert short_d < long_d <= max_d == cfg.typing_max_s

    cid = _setup_official_chat(app, phone="201055552222")
    with app.app_context():
        last_in = Message.query.filter_by(conversation_id=cid, direction="in").one()
        last_in.provider_message_id = "wamid.inbound.typing1"
        db.session.commit()

    typing_calls = []
    monkeypatch.setattr(
        wa,
        "send_typing",
        lambda cfg, pid, mid: typing_calls.append((pid, mid)) or {"success": True},
    )
    monkeypatch.setattr(wa, "send", lambda cfg, pid, payload: "wamid.out.typing1")

    r = owner.post(f"/api/whatsapp/conversations/{cid}/messages", {"text": "Hello, here are the apartment details!"})
    assert r.status_code == 201, r.json
    assert typing_calls == [("9988776655", "wamid.inbound.typing1")]
    pacing = (r.json["message"].get("meta") or {}).get("pacing") or {}
    assert pacing.get("typing_shown") is True
    assert pacing.get("typing_duration_s", 0) > 0.5
    assert pacing.get("read_delay_s") == 0.0
