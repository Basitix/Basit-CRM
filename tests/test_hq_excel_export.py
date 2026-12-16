import io
from pathlib import Path
import xml.etree.ElementTree as ET
import zipfile

from app import permissions, services
from app.extensions import db
from app.models import AuditLog, CentralProperty, CustomFieldDefinition, UserAccount
from tests.conftest import Client

_MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_NS = {"main": _MAIN_NS}


def _parse_xlsx(raw_bytes: bytes):
    """Parse an OOXML .xlsx byte payload into (rtl_flag, headers, rows_by_col, all_strings)."""
    with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
        names = set(zf.namelist())
        assert "[Content_Types].xml" in names
        assert "_rels/.rels" in names
        assert "xl/workbook.xml" in names
        assert "xl/styles.xml" in names
        assert "xl/worksheets/sheet1.xml" in names

        root = ET.fromstring(zf.read("xl/worksheets/sheet1.xml"))
        sheet_view = root.find(".//main:sheetView", _NS)
        rtl = sheet_view is not None and sheet_view.attrib.get("rightToLeft") == "1"

        rows = []
        all_strings = []
        for row_el in root.findall(".//main:sheetData/main:row", _NS):
            row_cells = []
            for c_el in row_el.findall("main:c", _NS):
                ctype = c_el.attrib.get("t", "")
                val = ""
                if ctype == "inlineStr":
                    t_el = c_el.find("main:is/main:t", _NS)
                    val = t_el.text if t_el is not None and t_el.text is not None else ""
                else:
                    v_el = c_el.find("main:v", _NS)
                    val = v_el.text if v_el is not None and v_el.text is not None else ""
                row_cells.append((ctype, val))
                all_strings.append(val)
            rows.append(row_cells)

    headers = [val for _, val in rows[0]] if rows else []
    data_rows = []
    for r in rows[1:]:
        data_rows.append({headers[i]: r[i][1] for i in range(min(len(headers), len(r)))})
    return rtl, headers, data_rows, rows, all_strings


def _add_custom_field(app, *, key, label, data_type="text", private=False, active=True, options=None):
    with app.app_context():
        f = CustomFieldDefinition(
            key=key,
            label=label,
            data_type=data_type,
            scope="AAA",
            position=CustomFieldDefinition.query.count() + 1,
            required=False,
            private=private,
            active=active,
            options=options or [],
        )
        db.session.add(f)
        db.session.commit()
        return f.key


def test_export_requires_auth_and_hq_access(app, anon, owner, agent_client):
    assert anon.get("/api/properties/export").status_code == 401

    with app.app_context():
        services.create_developer("devuser", "Dev-Pass-123")
    dev = Client(app)
    assert dev.login("devuser", "Dev-Pass-123").status_code == 200
    assert dev.get("/api/properties/export").status_code == 403

    # Strip HQ permissions directly from an agent and confirm 403
    agent, code = agent_client(username="nohq", password="agent-pass-1")
    with app.app_context():
        u = UserAccount.query.filter_by(account_code=code).one()
        u.permissions = ["task.create"]
        db.session.commit()
    assert agent.get("/api/properties/export").status_code == 403


def test_export_strictly_hides_private_owner_hidden_and_unshared_data(app, owner, agent_client, make_property):
    owner_phone_key = _add_custom_field(app, key="owner_phone", label="رقم المالك", data_type="text", private=True)
    finishing_key = _add_custom_field(app, key="finishing", label="التشطيب", data_type="text", private=False)
    _add_custom_field(app, key="archived_note", label="Archived Field", data_type="text", private=False, active=False)

    # Hide 'floor' core field to confirm hidden core fields are excluded
    assert owner.patch("/api/fields/core/floor", {"active": False}).status_code == 200

    standard_agent, standard_code = agent_client(
        username="std_agent",
        password="agent-pass-1",
        permissions=["property.view_published"],
    )
    priv_agent, priv_code = agent_client(
        username="priv_agent",
        password="agent-pass-2",
        permissions=["property.view_published", "property.view_private"],
    )
    _, third_code = agent_client(
        username="other_agent",
        password="agent-pass-3",
        permissions=["property.view_published"],
    )

    shared_code = make_property(
        title="Mansoura Shared & Formula =1+1",
        city="Dakahlia",
        address="حي الجامعة, شارع جيهان",
        price=2500000,
        area=140,
        floor="3",
        contact_info="01077766655",
        ai_instructions="OWNER SECRET AI PROMPT",
        ai_enabled=True,
        facebook_urls=["https://www.facebook.com/share/p/1SecretLink"],
        custom={
            owner_phone_key: "01099988877",
            finishing_key: "سوبر لوكس",
        },
        publish_to=[standard_code, priv_code],
    )
    # Inject archived custom value directly to verify archived custom fields are never exported
    with app.app_context():
        p = CentralProperty.query.filter_by(code=shared_code).one()
        p.custom = {**(p.custom or {}), "archived_note": "ARCHIVED_SECRET"}
        db.session.commit()

    # Published property restricted to third_agent only + Owner draft property
    unshared_code = make_property(
        title="Secret Unshared Villa",
        city="Giza",
        price=9000000,
        contact_info="01011112222",
        custom={owner_phone_key: "01033334444"},
        publish_to=[third_code],
    )
    draft_code = make_property(
        title="Owner Secret Draft",
        city="Dakahlia",
        price=1200000,
        custom={owner_phone_key: "01055556666"},
        draft=True,
    )
    assert unshared_code != draft_code

    # 1. Agent WITHOUT property.view_private
    res_std = standard_agent.get("/api/properties/export?lang=en&status=draft&" + f"{owner_phone_key}=01099988877")
    assert res_std.status_code == 200
    assert res_std.headers["Content-Type"].startswith("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    assert "hq-inventory-" in res_std.headers.get("Content-Disposition", "")
    assert res_std.headers.get("Content-Disposition", "").endswith('.xlsx"') or ".xlsx" in res_std.headers.get("Content-Disposition", "")

    rtl, headers, data_rows, raw_rows, all_strings = _parse_xlsx(res_std.data)
    assert rtl is False
    assert len(data_rows) == 1
    assert data_rows[0]["ID"] == shared_code
    assert data_rows[0]["Title"] == "Mansoura Shared & Formula =1+1"
    assert data_rows[0]["التشطيب"] == "سوبر لوكس"

    # Public number stays numeric; formula-like text stays literal inlineStr
    title_idx = headers.index("Title")
    price_idx = headers.index("Price")
    assert raw_rows[1][title_idx][0] == "inlineStr"
    assert raw_rows[1][price_idx][0] == "n"

    # Strict exclusions for unpermitted agent
    joined = "\n".join(all_strings)
    for forbidden_str in (
        "رقم المالك",
        "01099988877",
        "01077766655",
        "Contact",
        "OWNER SECRET AI PROMPT",
        "AI instructions",
        "1SecretLink",
        "Facebook links",
        "Status",
        "Visibility",
        "AI enabled",
        "Created by",
        "Secret Unshared Villa",
        "Owner Secret Draft",
        "01033334444",
        "01055556666",
        "ARCHIVED_SECRET",
        "Archived Field",
        "Floor",
        "Source",
        "Commission",
        "Internal notes",
    ):
        assert forbidden_str not in headers and forbidden_str not in joined

    # 2. Agent WITH property.view_private (sees owner_phone & contact_info on shared properties only)
    res_priv = priv_agent.get("/api/properties/export?lang=ar")
    assert res_priv.status_code == 200
    rtl_ar, headers_ar, data_ar, raw_ar, joined_ar = _parse_xlsx(res_priv.data)
    assert rtl_ar is True
    assert len(data_ar) == 1
    assert data_ar[0]["كود العقار"] == shared_code
    assert data_ar[0]["رقم المالك"] == "01099988877"
    assert data_ar[0]["بيانات التواصل"] == "01077766655"
    # Leading zero preserved as text cell
    phone_idx = headers_ar.index("رقم المالك")
    assert raw_ar[1][phone_idx][0] == "inlineStr"
    # Still never gets owner-only metadata or unshared/draft properties or hidden floor
    joined_ar_text = "\n".join(joined_ar)
    for still_forbidden in ("OWNER SECRET AI PROMPT", "1SecretLink", "Secret Unshared Villa", "Owner Secret Draft", "ARCHIVED_SECRET", "الدور"):
        assert still_forbidden not in headers_ar and still_forbidden not in joined_ar_text

    # 3. Owner sees all 3 non-deleted properties + private + owner-only fields, still excluding hidden/removed/archived fields
    res_owner = owner.get("/api/properties/export?lang=en")
    assert res_owner.status_code == 200
    _, headers_own, data_own, _, strings_own = _parse_xlsx(res_owner.data)
    assert len(data_own) == 3
    by_code = {r["ID"]: r for r in data_own}
    assert by_code[shared_code]["رقم المالك"] == "01099988877"
    assert by_code[shared_code]["Contact"] == "01077766655"
    assert by_code[shared_code]["AI instructions"] == "OWNER SECRET AI PROMPT"
    assert by_code[shared_code]["Status"] == "Published"
    assert "1SecretLink" in by_code[shared_code]["Facebook links"]
    assert by_code[draft_code]["Status"] == "Draft"
    assert by_code[draft_code]["Visibility"] == "Owner only"
    assert "Floor" not in headers_own
    assert "ARCHIVED_SECRET" not in "\n".join(strings_own)
    assert "Source" not in headers_own

    # Audit log recorded
    with app.app_context():
        export_logs = AuditLog.query.filter_by(action="property.export").all()
        assert len(export_logs) == 3


def test_export_respects_filters_and_sort(owner, make_property):
    c1 = make_property(title="Alpha Mansoura", city="Dakahlia", price=3000000, draft=False)
    c2 = make_property(title="Beta Mansoura", city="Dakahlia", price=1500000, draft=False)
    make_property(title="Cairo Unit", city="Cairo", price=2000000, draft=False)

    res = owner.get("/api/properties/export?city=Dakahlia&sort=price:asc")
    assert res.status_code == 200
    _, _, data_rows, _, _ = _parse_xlsx(res.data)
    assert [r["ID"] for r in data_rows] == [c2, c1]


def test_hq_export_ui_button_and_sw_bypass_wired():
    root = Path(__file__).resolve().parents[1]
    ws = (root / "app/static/js/workspace.js").read_text(encoding="utf-8")
    assert "hq-export-xlsx" in ws
    assert "Download as Excel sheet" in ws
    assert "/api/properties/export?" in ws
    assert 'has(user, "property.view_published") || has(user, "property.add_hq")' in ws

    ar_dict = (root / "app/static/js/ar_dict.js").read_text(encoding="utf-8")
    assert '"Download as Excel sheet": "تنزيل كملف إكسل"' in ar_dict

    sw = (root / "app/static/sw.js").read_text(encoding="utf-8")
    assert "/api/properties/export" in sw
