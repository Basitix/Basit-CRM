import pytest
import time

from app import link_analysis
from app.models import LinkPreviewCache, UserAccount
from tests.helpers import inbound, post_webhook


def test_fetch_stops_a_trickling_response_at_the_total_deadline(monkeypatch):
    class SlowResponse:
        status = 200

        def getheader(self, name, default=None):
            return {"Content-Encoding": "identity", "Content-Type": "text/html"}.get(name, default)

        def read1(self, amount):
            time.sleep(0.03)
            return b"x"

    class Connection:
        def __init__(self, *args, **kwargs):
            self.sock = self

        def request(self, *args, **kwargs):
            pass

        def getresponse(self):
            return SlowResponse()

        def settimeout(self, value):
            pass

        def close(self):
            pass

    monkeypatch.setattr(link_analysis, "_public_destination", lambda url: ("example.com", [None], "/"))
    monkeypatch.setattr(link_analysis, "_PinnedHTTPSConnection", Connection)
    started = time.monotonic()
    with pytest.raises(TimeoutError):
        link_analysis._fetch("https://example.com", accept="text/html", max_bytes=1024, timeout=0.1)
    assert time.monotonic() - started < 0.5


def test_link_metadata_and_property_codes_are_extracted(monkeypatch):
    page = b"""<html><head><title>Fallback</title>
      <meta property="og:title" content="Nile View">
      <meta property="og:description" content="A bright Cairo apartment">
      <meta property="og:image" content="https://example.com/photo.jpg">
      </head><body>A001-AAA-000001</body></html>"""
    monkeypatch.setattr(link_analysis, "_fetch", lambda *args, **kwargs: (
        "https://example.com/post", "text/html", page,
    ))
    monkeypatch.setattr(link_analysis, "_image", lambda url: (b"\xff\xd8\xffdata", "image/jpeg"))
    result = link_analysis.analyze_url("https://example.com/post")
    assert result["state"] == "ready"
    assert result["title"] == "Nile View"
    assert result["description"] == "A bright Cairo apartment"
    assert result["property_codes"] == ["A001-AAA-000001"]
    assert result["image_mime"] == "image/jpeg"


def test_metadata_free_pages_and_private_destinations_fail_safely(monkeypatch):
    monkeypatch.setattr(link_analysis, "_fetch", lambda *args, **kwargs: (
        "https://example.com/page", "text/html", b"<html><body>No preview tags</body></html>",
    ))
    assert link_analysis.analyze_url("https://example.com/page")["state"] == "unavailable"
    with pytest.raises(ValueError):
        link_analysis._public_destination("https://127.0.0.1/admin")
    with pytest.raises(ValueError):
        link_analysis._public_destination("http://example.com/")
    with pytest.raises(ValueError):
        link_analysis._public_destination("https://localhost/")


def test_link_preview_is_queued_processed_and_authorized_per_viewer(
    app, owner, anon, net, make_property, monkeypatch
):
    code = make_property()
    image = b"\xff\xd8\xffsafe-image"
    monkeypatch.setattr(link_analysis, "analyze_url", lambda url: {
        "state": "ready", "title": "Property listing", "description": "Public listing",
        "domain": "example.com", "image_data": image, "image_mime": "image/jpeg",
        "property_codes": [code],
    })
    assert post_webhook(anon, inbound(text="Please see https://example.com/listing")).status_code == 200
    cid = owner.get("/api/whatsapp/conversations").json["conversations"][0]["id"]
    first = owner.get(f"/api/whatsapp/conversations/{cid}").json["messages"][0]["link_previews"][0]
    assert first["state"] == "pending"

    with app.app_context():
        assert link_analysis.process_pending() == 1
        viewer = UserAccount.query.filter_by(role="owner").one()
        reference = link_analysis.resolve_property_reference(viewer, code)
        assert reference["available"] and reference["details_available"]

    preview = owner.get(f"/api/whatsapp/conversations/{cid}").json["messages"][0]["link_previews"][0]
    assert preview["state"] == "ready" and preview["title"] == "Property listing"
    assert preview["properties"][0]["details_available"] is True
    response = owner.get(preview["image_url"])
    assert response.status_code == 200 and response.data == image and response.mimetype == "image/jpeg"


def test_failed_preview_never_prevents_the_incoming_message_from_appearing(
    app, owner, anon, net, monkeypatch
):
    def inaccessible(url):
        raise ValueError("private or inaccessible destination")

    monkeypatch.setattr(link_analysis, "analyze_url", inaccessible)
    assert post_webhook(anon, inbound(text="Here is https://example.com/private")).status_code == 200
    cid = owner.get("/api/whatsapp/conversations").json["conversations"][0]["id"]
    with app.app_context():
        assert link_analysis.process_pending() == 1
        assert LinkPreviewCache.query.one().state == "failed"
    message = owner.get(f"/api/whatsapp/conversations/{cid}").json["messages"][0]
    assert message["body"] == "Here is https://example.com/private"
    assert message["link_previews"][0]["state"] == "failed"


def test_shared_agent_property_has_reference_pills_but_no_private_details(
    app, owner, agent_client
):
    creator, _ = agent_client("creator", permissions=["property.add_hq"])
    viewer, viewer_code = agent_client("viewer", permissions=["property.view_published"])
    created = creator.post("/api/properties", {
        "title": "Agent-only context",
        "city": "Cairo",
        "property_type": "apartment",
        "price": 900000,
        "bedrooms": 2,
        "bathrooms": 1,
        "area": 90,
        "description": "Do not expose this shared owner's description.",
    })
    assert created.status_code == 201
    code = created.json["property"]["code"]
    assert owner.post(f"/api/properties/{code}/publish", {"accounts": [viewer_code]}).status_code == 200

    with app.app_context():
        account = UserAccount.query.filter_by(username="viewer").one()
        ref = link_analysis.resolve_property_reference(account, code)
        assert ref["available"] is True
        assert ref["details_available"] is False
        assert "details" not in ref and ref["image_url"] is None
        assert ref["user"] == "Creator"


def test_unpublished_property_reference_does_not_disclose_inventory_or_owner(
    app, owner, agent_client, make_property
):
    viewer, _ = agent_client(permissions=["property.view_published"])
    code = make_property()
    with app.app_context():
        account = UserAccount.query.filter_by(username="sara").one()
        ref = link_analysis.resolve_property_reference(account, code)
        assert ref == {"code": code, "available": False, "details_available": False}
