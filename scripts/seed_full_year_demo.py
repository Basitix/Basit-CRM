"""Wipe active `mm_properties` database (after pg_dump backup) and seed a full 1-year realistic CRM dataset.

Covers every domain feature and edge case across 365 days in Africa/Cairo:
- Preserves existing Owner (A001) & Developer (A002) logins, AppSecrets, and core settings.
- 8 realistic agents covering top performer, high-volume non-admin, partial tracking history,
  disconnected + ongoing outage, single-point/low-volume, empty recent window, never-tracked
  unavailable, and disabled legacy agent.
- 120 CentralProperties across Egypt governorates/types/statuses/availabilities/commercial terms,
  custom fields (including private field), 4 fixed Inventories + linked & standalone entries,
  publishing access + edit permissions, and PropertyChange history.
- 35 FacebookPosts, 40 LinkPreviewCache rows (ready, pending, retrying, exhausted max 5 attempts),
  500 ClientContacts (including WhatsApp username IDs), ~1,260 Conversations, ~235,000+ Messages
  spanning 365 days (~100 incoming messages/day per active agent) including Cairo DST transitions
  (2026-04-24 & 2026-10-29), Cairo midnights, facebook_button context links, post_text codes,
  non-property chats, 24h-deduped & expired-window mentions, agent-started cold chats, pending <24h
  inquiries, failed sends, reactions, and historical 2-day import markers.
- SystemEvents (whatsapp_down closed + ongoing + full-day, scrape_failed resolved + unresolved).
- CustomerRequirements + RequirementChanges, Leads, CommissionAgreements, AIProcessingRuns +
  AIResponseDecisions, Tasks/Notes, Announcements, ActivityEvents, AuditLog.
- Derives and bulk-inserts PropertyInquiries & SyncCheckpoints chronologically (24h dedupe + replies).
"""
from __future__ import annotations

from collections import defaultdict
import hashlib
import random
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from flask_migrate import upgrade
from sqlalchemy import create_engine, insert, text
from werkzeug.security import generate_password_hash

from app import agents_data, create_app, link_analysis, ops, permissions as perms, services
from app.extensions import db
from app.integrations import evolution
from app.models import (
    AIProcessingRun,
    AIResponseDecision,
    ActivityEvent,
    Announcement,
    AnnouncementRecipient,
    AppSecret,
    ApplicationSetting,
    AuditLog,
    CentralProperty,
    ClientContact,
    CommissionAgreement,
    Conversation,
    ConversationAssignment,
    CustomFieldDefinition,
    CustomerRequirement,
    FacebookPost,
    IdCounter,
    Inventory,
    InventoryEntry,
    Lead,
    LinkPreviewCache,
    Message,
    PropertyAccess,
    PropertyChange,
    PropertyIdReservation,
    PropertyInquiry,
    RequirementChange,
    SyncCheckpoint,
    SystemEvent,
    Task,
    UserAccount,
    WhatsAppPhoneNumber,
)
from app.search_feasibility import InventoryStatsService

CAIRO = ZoneInfo("Africa/Cairo")
RNG = random.Random(20261121)

EGYPT_AREAS = [
    ("Cairo", "New Cairo · Fifth Settlement", ["Mivida", "Mountain View iCity", "Villette Sodic", "Madinaty", "Katameya Heights"]),
    ("Cairo", "Maadi · Degla", ["Degla Palms", "Sarayat El Maadi", "Zahraa El Maadi", "Corniche El Nile"]),
    ("Cairo", "Zamalek · Garden City", ["26th of July Axis", "Gezira Island", "Nile Corniche"]),
    ("Cairo", "Heliopolis · Nasr City", ["Korba Square", "Sheraton Residences", "Almaza Bay View", "Abbas El Akkad"]),
    ("Cairo", "New Administrative Capital", ["R7 Diplomatic Quarter", "Il Bosco City", "Midtown Sky", "Celia"]),
    ("Giza", "Sheikh Zayed", ["Zayed Dunes", "Allegria Sodic", "Beverly Hills", "Casa Arkan", "Belle Vie"]),
    ("Giza", "6th of October", ["Palm Hills October", "Badya", "O West Orascom", "Dreamland"]),
    ("Matrouh", "North Coast · Al Alamein", ["Marassi", "Hacienda White", "Fouka Bay", "Telal Sahel", "Mountain View Ras El Hekma"]),
    ("Alexandria", "San Stefano · Smouha", ["San Stefano Grand Plaza", "Glim Bay", "Kafr Abdo", "Antoniadis"]),
    ("Red Sea", "El Gouna · Hurghada", ["Ancient Sands", "Fanadir Marina", "Sahl Hasheesh", "Somabay"]),
    ("Suez", "Ain Sokhna", ["Telal El Sokhna", "Azha Sokhna", "Il Monte Galala", "La Vista Ray"]),
]

PROPERTY_TYPES = [
    ("apartment", 2400000, 9500000, 110, 240, 2, 4),
    ("villa", 12000000, 48000000, 320, 720, 4, 7),
    ("twin_house", 8500000, 22000000, 240, 360, 3, 5),
    ("townhouse", 7200000, 16500000, 195, 290, 3, 4),
    ("duplex", 5200000, 14000000, 210, 330, 3, 5),
    ("penthouse", 6500000, 19000000, 220, 380, 3, 4),
    ("chalet", 3800000, 13500000, 95, 190, 2, 4),
    ("studio", 1800000, 4200000, 55, 85, 1, 1),
    ("office", 4000000, 18000000, 80, 350, 0, 1),
    ("retail", 6000000, 28000000, 75, 280, 0, 1),
    ("clinic", 3200000, 9500000, 65, 160, 0, 1),
    ("land", 9000000, 65000000, 450, 1500, 0, 0),
]

EN_AR_TITLES = [
    ("Lagoon View Corner Villa", "فيلا كورنر تطل على اللاجون"),
    ("Garden Duplex with Private Pool", "دوبلكس بحديقة وحمام سباحة خاص"),
    ("Modern 3BR Finished Apartment", "شقة حديثة 3 غرف تشطيب كامل"),
    ("Sea-Front Penthouse Terrace", "بنتهاوس بحري بتراس واسع"),
    ("Prime Boulevard Ground Retail", "محل تجاري واجهة على البوليفارد"),
    ("Signature Lakefront Chalet", "شاليه صف أول على البحيرة"),
    ("Executive Administrative Suite", "مقر إداري متكامل بالتكييفات"),
    ("Sunlight Family Townhouse", "تاون هاوس عائلي فيو جاردن"),
    ("High-Yield Medical Clinic", "عيادة طبية بموقع استثماري"),
    ("Luxury Fully Furnished Flat", "شقة فاخرة مفروشة بالكامل"),
]

FIRST_NAMES = [
    ("Mohamed", "محمد"), ("Ahmed", "أحمد"), ("Khaled", "خالد"), ("Mahmoud", "محمود"),
    ("Sherif", "شريف"), ("Amr", "عمرو"), ("Tamer", "تامر"), ("Mostafa", "مصطفى"),
    ("Rania", "رانيا"), ("Dina", "دينا"), ("Mariam", "مريم"), ("Salma", "سلمى"),
    ("Noha", "نهى"), ("Farida", "فريدة"), ("Laila", "ليلى"), ("Youssef", "يوسف"),
    ("Hassan", "حسن"), ("Nader", "نادر"), ("Walid", "وليد"), ("Heba", "هبة"),
]
LAST_NAMES = [
    ("El-Shenawy", "الشناوي"), ("Kamel", "كامل"), ("Farouk", "فاروق"), ("Gaber", "جبر"),
    ("Reda", "رضا"), ("Metwally", "متولي"), ("Nassar", "نصار"), ("Fathy", "فتحي"),
    ("Shawky", "شوقي"), ("Helmy", "حلمي"), ("Soliman", "سليمان"), ("Zaki", "زكي"),
    ("Abdelrahman", "عبدالرحمن"), ("Rashad", "رشاد"), ("Barakat", "بركات"),
]


def _cairo_dt(d: date, hour: int, minute: int = 0, second: int = 0) -> datetime:
    return datetime(d.year, d.month, d.day, hour, minute, second, tzinfo=CAIRO).astimezone(timezone.utc)


def _snapshot_existing_credentials(app):
    """Read Owner/Developer accounts, encrypted secrets, and critical settings before wipe."""
    snap = {
        "owner": {
            "username": "Admin",
            "display_name": "Owner",
            "contact_info": "+20 100 000 0001",
            "password_hash": generate_password_hash("Admin1234!"),
            "settings": {},
        },
        "developer": {
            "username": "dev",
            "display_name": "Developer",
            "contact_info": "+20 100 000 0002",
            "password_hash": generate_password_hash("Dev1234!"),
            "settings": {},
        },
        "secrets": [],
        "settings": {},
    }
    with app.app_context():
        own = UserAccount.query.filter_by(role="owner").first()
        if own:
            snap["owner"] = {
                "username": own.username,
                "display_name": own.display_name,
                "contact_info": own.contact_info,
                "password_hash": own.password_hash,
                "settings": dict(own.settings or {}),
            }
        dev = UserAccount.query.filter_by(role="developer").first()
        if dev:
            snap["developer"] = {
                "username": dev.username,
                "display_name": dev.display_name,
                "contact_info": dev.contact_info,
                "password_hash": dev.password_hash,
                "settings": dict(dev.settings or {}),
            }
        snap["secrets"] = [
            {"name": s.name, "ciphertext": s.ciphertext}
            for s in AppSecret.query.filter(AppSecret.name.in_(["brightdata_tokens", "gemini_api_key:A001"])).all()
        ]
        preserve_keys = ("display_name", "whatsapp_provider", "brightdata_dataset_id", "ai_parse_working_model")
        for row in ApplicationSetting.query.filter(ApplicationSetting.key.in_(preserve_keys)).all():
            snap["settings"][row.key] = row.value
    return snap


def main():
    app = create_app()
    db_uri = app.config["SQLALCHEMY_DATABASE_URI"]

    print(f"[1/8] Checking pre-wipe backup ({db_uri.rsplit('/', 1)[-1]})...")
    with app.app_context():
        existing_dumps = sorted(Path("backups").glob("mm-*.dump"))
        if existing_dumps:
            print(f"      Reusing existing pre-wipe backup: {existing_dumps[-1]}")
        else:
            try:
                manifest, dump_path = ops.backup("backups")
                print(f"      Backup saved: {dump_path}")
            except Exception as exc:
                print(f"      Warning: backup skipped/failed ({exc})")
        snap = _snapshot_existing_credentials(app)

    print("[2/8] Wiping public schema and running fresh Alembic migrations...")
    eng = create_engine(db_uri, isolation_level="AUTOCOMMIT")
    with eng.connect() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    eng.dispose()

    app = create_app()
    with app.app_context():
        upgrade(directory=str(Path(app.root_path).parent / "migrations"))
        InventoryStatsService.clear()

        now_utc = datetime.now(timezone.utc).replace(microsecond=0)
        today_cairo = now_utc.astimezone(CAIRO).date()
        max_safe_ts = now_utc - timedelta(minutes=2)

        def clamp_ts(ts: datetime) -> datetime:
            return ts if ts <= max_safe_ts else max_safe_ts - timedelta(seconds=RNG.randint(5, 180))

        # ------------------------------------------------------------------
        # 3. Accounts, Secrets, Settings & WhatsApp Lines
        # ------------------------------------------------------------------
        print("[3/8] Creating Owner, Developer, 8 diverse Agents & WhatsApp lines...")
        db.session.add(IdCounter(scope="account", last_value=10))
        db.session.add(IdCounter(scope="AAA", last_value=120))
        for inv_code, inv_cnt in (("AAB", 28), ("AAC", 24), ("AAD", 18), ("AAE", 20)):
            db.session.add(IdCounter(scope=inv_code, last_value=inv_cnt))

        owner = UserAccount(
            account_code="A001",
            username=snap["owner"]["username"],
            display_name=snap["owner"]["display_name"],
            contact_info=snap["owner"]["contact_info"],
            role="owner",
            status="active",
            password_hash=snap["owner"]["password_hash"],
            must_change_password=False,
            permissions=list(perms.KEYS),
            settings=snap["owner"]["settings"],
            last_login_at=now_utc - timedelta(minutes=25),
            created_at=now_utc - timedelta(days=370),
        )
        dev = UserAccount(
            account_code="A002",
            username=snap["developer"]["username"],
            display_name=snap["developer"]["display_name"],
            contact_info=snap["developer"]["contact_info"],
            role="developer",
            status="active",
            password_hash=snap["developer"]["password_hash"],
            must_change_password=False,
            permissions=["agents.view"],
            settings=snap["developer"]["settings"],
            last_login_at=now_utc - timedelta(hours=3),
            created_at=now_utc - timedelta(days=370),
        )
        db.session.add_all([owner, dev])
        db.session.flush()

        for sec in snap["secrets"]:
            db.session.add(AppSecret(name=sec["name"], ciphertext=sec["ciphertext"]))

        wa_provider = snap["settings"].get("whatsapp_provider") or "evolution"
        base_settings = {
            "initial_setup_done": True,
            "display_name": snap["settings"].get("display_name") or "CoreCRM",
            "whatsapp_provider": wa_provider,
            "ai_enabled": True,
            "ai_global_mode": "approval",
            "ai_parse_working_model": snap["settings"].get("ai_parse_working_model") or "gemini-2.5-flash",
            "brightdata_dataset_id": snap["settings"].get("brightdata_dataset_id") or "",
            "wa_rate_agent_per_msg": "0.0085",
            "wa_rate_template_per_msg": "0.025",
            "wa_rate_ai_per_msg": "0.0085",
            "wa_rate_received_per_msg": "0.0",
        }
        for k, v in base_settings.items():
            db.session.add(ApplicationSetting(key=k, value=v))
        db.session.flush()

        agent_pw_hash = generate_password_hash("Agent1234!")
        agent_specs = [
            # code, username, display_name, status, days_tracked, connected, extra_perms, phone
            ("A003", "sara", "Sara El-Masry", "active", 365, True,
             [*perms.DEFAULT_ENABLED, "agents.view", "inventory.manage_entries", "property.add_hq", "property.view_private", "ai.review_suggestions", "ai.set_mode"],
             "+20 100 301 0003"),
            ("A004", "omar", "Omar Hassan", "active", 365, True,
             [*perms.DEFAULT_ENABLED, "inventory.manage_entries", "ai.review_suggestions"],
             "+20 100 301 0004"),
            ("A005", "nour", "Nourhan Tarek", "active", 75, True,
             [*perms.DEFAULT_ENABLED, "inventory.manage_entries", "property.add_hq", "ai.review_suggestions", "ai.set_mode"],
             "+20 100 301 0005"),
            ("A006", "karim", "Karim Mansour", "active", 12, False,
             [*perms.DEFAULT_ENABLED, "ai.review_suggestions"],
             "+20 100 301 0006"),
            ("A007", "yasmine", "Yasmine Adel", "active", 180, True,
             [*perms.DEFAULT_ENABLED, "inventory.manage_entries", "property.view_private"],
             "+20 100 301 0007"),
            ("A008", "mona", "Mona Sherif", "active", 40, True,
             [*perms.DEFAULT_ENABLED],
             "+20 100 301 0008"),
            ("A009", "tarek", "Tarek Nabil", "active", None, False,
             [*perms.DEFAULT_ENABLED],
             "+20 100 301 0009"),
            ("A010", "hani", "Hani Fawzy", "disabled", 365, False,
             [*perms.DEFAULT_ENABLED],
             "+20 100 301 0010"),
        ]

        agents_by_code: dict[str, UserAccount] = {}
        lines_by_code: dict[str, WhatsAppPhoneNumber] = {}
        track_start_by_line_id: dict[int, datetime | None] = {}

        owner_line = WhatsAppPhoneNumber(
            phone_number_id="evo:corecrm_owner",
            display_number="+20 100 300 0001",
            agent_id=owner.id,
            default_agent_id=None,
            verified_at=now_utc - timedelta(days=365),
            active=True,
        )
        db.session.add(owner_line)
        db.session.flush()
        evolution.set_instance_name(owner_line, "corecrm_owner")
        services.set_setting(f"wa_line_{owner_line.id}_evolution_connected", "1")
        services.set_setting(f"wa_line_{owner_line.id}_qr_paired_at", (now_utc - timedelta(days=365)).isoformat())
        services.set_setting(f"wa_last_webhook_at_{owner_line.id}", (now_utc - timedelta(minutes=8)).isoformat())
        lines_by_code["A001"] = owner_line
        track_start_by_line_id[owner_line.id] = _cairo_dt(today_cairo - timedelta(days=365), 0, 0)

        for code, uname, dname, status, days_tracked, connected, perm_list, phone in agent_specs:
            acc = UserAccount(
                account_code=code,
                username=uname,
                display_name=dname,
                contact_info=phone,
                role="agent",
                status=status,
                password_hash=agent_pw_hash,
                must_change_password=False,
                permissions=perm_list,
                settings={"ai_mode": "approval"},
                last_login_at=now_utc - timedelta(days=95 if status == "disabled" else 0, hours=RNG.randint(0, 12)),
                created_at=now_utc - timedelta(days=368 if days_tracked is None else max(days_tracked + 2, 10)),
                disabled_at=(now_utc - timedelta(days=90)) if status == "disabled" else None,
            )
            db.session.add(acc)
            db.session.flush()
            agents_by_code[code] = acc

            inst_name = f"corecrm_{uname}"
            t_start = _cairo_dt(today_cairo - timedelta(days=days_tracked), 0, 0) if days_tracked is not None else None
            line = WhatsAppPhoneNumber(
                phone_number_id=f"evo:{inst_name}" if days_tracked is not None else f"pending:{inst_name}",
                display_number=phone,
                agent_id=acc.id,
                verified_at=t_start if connected else (t_start if days_tracked is not None else None),
                active=(status == "active" and days_tracked is not None),
            )
            db.session.add(line)
            db.session.flush()
            lines_by_code[code] = line
            track_start_by_line_id[line.id] = t_start

            evolution.set_instance_name(line, inst_name)
            services.set_setting(f"wa_line_{line.id}_evolution_connected", "1" if connected else "0")
            if t_start is not None:
                services.set_setting(f"wa_line_{line.id}_qr_paired_at", t_start.isoformat())
                services.set_setting(f"wa_last_webhook_at_{line.id}", (now_utc - timedelta(minutes=RNG.randint(2, 120))).isoformat())

        db.session.flush()

        # ------------------------------------------------------------------
        # 4. Custom Fields, Fixed Inventories, 120 Properties & InventoryEntries
        # ------------------------------------------------------------------
        print("[4/8] Seeding custom fields, 4 fixed inventories & 120 properties over 365 days...")
        hq_fields = [
            CustomFieldDefinition(key="compound", label="Compound Name", data_type="text", scope="AAA", position=1),
            CustomFieldDefinition(key="finishing", label="Finishing", data_type="select", scope="AAA", position=2,
                                  options=["Core & Shell", "Semi-Finished", "Ultra Super Lux", "Fully Furnished"]),
            CustomFieldDefinition(key="view_type", label="View", data_type="select", scope="AAA", position=3,
                                  options=["Nile / Sea", "Lagoon", "Central Park", "Golf", "Main Street"]),
            CustomFieldDefinition(key="amenities", label="Amenities", data_type="multiselect", scope="AAA", position=4,
                                  options=["Private Pool", "Clubhouse", "Security 24/7", "Underground Garage", "Garden", "Elevator"]),
            CustomFieldDefinition(key="handover_ready", label="Ready to Move", data_type="boolean", scope="AAA", position=5),
            CustomFieldDefinition(key="viewing_date", label="Open House Date", data_type="date", scope="AAA", position=6),
            CustomFieldDefinition(key="brochure_url", label="Developer Brochure Link", data_type="link", scope="AAA", position=7),
            CustomFieldDefinition(key="owner_direct_mobile", label="Direct Owner Phone", data_type="text", scope="AAA", position=8, private=True),
            CustomFieldDefinition(key="broker_notes", label="Agent Desk Notes", data_type="description", scope="AAB", position=1),
            CustomFieldDefinition(key="target_discount", label="Cash Discount %", data_type="number", scope="AAC", position=1),
            CustomFieldDefinition(key="beach_row", label="Beach Row Distance", data_type="select", scope="AAD", position=1,
                                  options=["Front Row", "Second Row", "Lagoon Access", "Golf View"]),
        ]
        db.session.add_all(hq_fields)

        inv_specs = [
            ("AAB", "New Cairo & Fifth Settlement", "#2563eb"),
            ("AAC", "Sheikh Zayed & 6th of October", "#16a34a"),
            ("AAD", "North Coast & Sahel Resorts", "#d97706"),
            ("AAE", "Prime Maadi, Zamalek & Commercial", "#9333ea"),
        ]
        inventories: dict[str, Inventory] = {}
        for icode, iname, icolor in inv_specs:
            inv = Inventory(code=icode, name=iname, account_id=owner.id, status="active", color=icolor)
            db.session.add(inv)
            db.session.flush()
            inventories[icode] = inv

        props: list[CentralProperty] = []
        fb_posts: list[FacebookPost] = []
        active_agents = [agents_by_code[c] for c in ("A003", "A004", "A005", "A006", "A007", "A008", "A009")]

        for i in range(1, 121):
            pcode = f"A001-AAA-{i:06d}"
            created_days_ago = int(364 - (i - 1) * (360 / 119))
            created_at = _cairo_dt(today_cairo - timedelta(days=created_days_ago), RNG.randint(9, 19), RNG.randint(0, 59))

            loc_gov, loc_district, compounds = EGYPT_AREAS[i % len(EGYPT_AREAS)]
            compound = compounds[i % len(compounds)]
            ptype, p_min, p_max, a_min, a_max, b_min, b_max = PROPERTY_TYPES[(i * 7) % len(PROPERTY_TYPES)]
            tx = "rent" if (i % 6 == 0 and ptype != "land") else "sale"

            area = Decimal(str(RNG.randint(a_min, a_max)))
            if tx == "sale":
                price_val = RNG.randrange(p_min, p_max + 1, 50000)
                ppm = (Decimal(price_val) / area).quantize(Decimal("0.01"))
                dp = Decimal(int(price_val * RNG.choice([0.10, 0.15, 0.20, 0.25])))
                inst_yrs = Decimal(str(RNG.choice([0, 4, 6, 7, 8, 10])))
                deliv = RNG.choice(["Ready", "2026", "2027", "2028"])
            else:
                price_val = RNG.randrange(22000, 185000, 2500)
                ppm = None
                dp = None
                inst_yrs = None
                deliv = "Immediate"

            # Status & availability matrix covering all cases
            if i <= 92:
                status = "published"
                is_inc = False
                avail = "available" if i % 9 != 0 else RNG.choice(["reserved", "sold", "rented", "unavailable"])
            elif i <= 108:
                status = "draft"
                is_inc = (i % 2 == 0)
                avail = "available"
            else:
                status = "unpublished"
                is_inc = False
                avail = RNG.choice(["available", "sold", "rented"])

            en_t, ar_t = EN_AR_TITLES[i % len(EN_AR_TITLES)]
            title = f"{en_t} in {compound} — {ar_t}" if i % 3 == 0 else f"{en_t} · {compound}"
            bedrooms = RNG.randint(b_min, b_max) if b_max > 0 else None
            bathrooms = max(1, (bedrooms or 1)) if b_max > 0 else 1

            fb_links = []
            if i <= 35:
                fb_url = f"https://www.facebook.com/share/p/CoreProp{i:03d}/"
                fb_links = [fb_url]

            prop = CentralProperty(
                code=pcode,
                status=status,
                is_incomplete=is_inc,
                source=RNG.choice(["Facebook Ad", "Developer Direct", "Owner Referral", "Walk-in", "Broker Network"]),
                title=title[:160],
                address=f"{compound}, {loc_district}, Zone {(i % 8) + 1}",
                city=loc_gov if loc_gov == "Alexandria" else loc_district.split("·")[0].strip(),
                property_type=ptype,
                transaction=tx,
                price=Decimal(str(price_val)),
                price_per_meter=ppm,
                down_payment=dp,
                installments_years=inst_yrs,
                delivery_year=deliv,
                currency="EGP",
                bedrooms=bedrooms,
                bathrooms=bathrooms,
                area=area,
                area_unit="m2",
                floor="Ground" if ptype in ("villa", "twin_house", "townhouse", "retail") else str((i % 9) + 1),
                furnishing=RNG.choice(["furnished", "semi_furnished", "unfurnished", ""]),
                availability=avail,
                description=(
                    f"Prime {ptype.replace('_', ' ')} for {tx} at {compound} ({loc_district}, {loc_gov}). "
                    f"Area {int(area)} sqm, delivery {deliv}. Reference ID: {pcode}.\n"
                    f"وحدة {ptype} مميزة في {compound} ({loc_district}) بمساحة {int(area)} م² — كود العقار {pcode}."
                ),
                contact_info=f"+20 100 900 {i:04d}",
                commission_details="2.5% buyer commission; co-broke 50/50" if tx == "sale" else "1 month rental fee",
                internal_notes=f"Owner net ask {(int(price_val) * 0.96):,.0f} EGP. Call owner after 2 PM.",
                ai_instructions=f"Emphasize {deliv} handover in {compound}. Offer viewing Thu/Sat.",
                ai_enabled=(i % 15 != 0),
                facebook_urls=fb_links,
                custom={
                    "compound": compound,
                    "finishing": RNG.choice(["Core & Shell", "Semi-Finished", "Ultra Super Lux", "Fully Furnished"]),
                    "view_type": RNG.choice(["Nile / Sea", "Lagoon", "Central Park", "Golf", "Main Street"]),
                    "amenities": RNG.sample(["Private Pool", "Clubhouse", "Security 24/7", "Underground Garage", "Garden", "Elevator"], 3),
                    "handover_ready": deliv == "Ready",
                    "owner_direct_mobile": f"+20 111 888 {i:04d}",
                },
                created_by_code="A001" if i % 4 != 0 else "A003",
                created_at=created_at,
                updated_at=created_at + timedelta(days=RNG.randint(0, min(15, created_days_ago))),
                published_at=(created_at + timedelta(hours=2)) if status == "published" else None,
            )
            db.session.add(prop)
            db.session.add(PropertyIdReservation(code=pcode, kind="central", status="active", created_at=created_at))
            props.append(prop)

        db.session.flush()

        # Publishing access + inventory entries + property change history
        inv_seq = {"AAB": 0, "AAC": 0, "AAD": 0, "AAE": 0}
        for idx, prop in enumerate(props):
            if prop.status == "published":
                for ag in active_agents:
                    if ag.account_code in ("A003", "A004", "A005") or (idx + ag.id) % 2 == 0:
                        db.session.add(PropertyAccess(
                            property_id=prop.id,
                            account_id=ag.id,
                            editable_fields=["availability", "price"] if idx % 3 == 0 else [],
                            granted_at=prop.published_at or prop.created_at,
                        ))

            if idx < 85:
                if "Zayed" in prop.address or "October" in prop.address:
                    target_inv = "AAC"
                elif "Sahel" in prop.address or "Coast" in prop.address or "Marassi" in prop.address or "Gouna" in prop.address or "Sokhna" in prop.address:
                    target_inv = "AAD"
                elif prop.property_type in ("office", "retail", "clinic") or "Maadi" in prop.address or "Zamalek" in prop.address:
                    target_inv = "AAE"
                else:
                    target_inv = "AAB"
                inv_seq[target_inv] += 1
                ecode = f"A001-{target_inv}-{inv_seq[target_inv]:06d}"
                db.session.add(PropertyIdReservation(code=ecode, kind="entry", status="active", created_at=prop.created_at))
                db.session.add(InventoryEntry(
                    code=ecode,
                    inventory_id=inventories[target_inv].id,
                    account_id=owner.id,
                    central_property_id=prop.id,
                    overrides={"price": str(int(prop.price) + 150000)} if idx % 5 == 0 else {},
                    custom={"broker_notes": f"Hot listing in {inventories[target_inv].name}"} if target_inv == "AAB" else {},
                    notes="Priority inventory unit; client tour video available on request.",
                    status="active",
                    created_at=prop.created_at + timedelta(hours=3),
                    updated_at=prop.updated_at,
                ))

            if idx % 2 == 0:
                old_p = str(int(prop.price) + 200000)
                db.session.add(PropertyChange(
                    property_code=prop.code,
                    actor_code="A001" if idx % 4 != 0 else "A003",
                    created_at=prop.updated_at,
                    changes={
                        "price": {"from": old_p, "to": str(int(prop.price))},
                        "availability": {"from": "reserved" if prop.availability == "available" else "available", "to": prop.availability},
                    },
                ))

        # Update inventory IdCounters cleanly to actual allocated sequence
        for icode, cnt in inv_seq.items():
            row = db.session.get(IdCounter, icode)
            if row:
                row.last_value = cnt

        # ------------------------------------------------------------------
        # 5. FacebookPosts & LinkPreviewCache (all retry/ready/exhausted states)
        # ------------------------------------------------------------------
        print("[5/8] Seeding 35 Facebook posts & 40 Bright Data LinkPreviewCache entries...")
        for idx in range(35):
            prop = props[idx]
            fb_url = prop.facebook_urls[0]
            uhash = hashlib.sha256(fb_url.encode("utf-8")).hexdigest()
            attr_agent = agents_by_code[RNG.choice(["A003", "A004", "A005"])]
            posted_ts = prop.created_at + timedelta(hours=4)

            fb_post = FacebookPost(
                post_id=f"fb_post_{1000 + idx}",
                property_ref_id=prop.code,
                attributed_agent_id=attr_agent.id,
                raw_post_text=f"🔥 Exclusive {prop.title} — ID {prop.code}. Area {int(prop.area)}m². Message us directly on WhatsApp!",
                thumbnail_url="",
                engagement_score=RNG.randint(40, 480),
                posted_at=posted_ts,
                last_scraped_at=posted_ts + timedelta(hours=1),
                post_url=fb_url,
                url_hash=uhash,
                gallery_urls=[],
            )
            db.session.add(fb_post)

            # First 32 Facebook URLs are cached as 'ready'; #32..34 test pending/retry/exhausted states
            if idx < 32:
                lp_state, attempts, next_at, last_err = "ready", 0, None, ""
                p_codes = [prop.code]
            elif idx == 32:
                lp_state, attempts, next_at, last_err = "failed", 2, now_utc + timedelta(minutes=8), "Bright Data HTTP 503 retry scheduled"
                p_codes = []
            elif idx == 33:
                lp_state, attempts, next_at, last_err = "failed", 5, None, "Bright Data max attempts (5) exhausted"
                p_codes = []
            else:
                lp_state, attempts, next_at, last_err = "pending", 0, now_utc, ""
                p_codes = []

            db.session.add(LinkPreviewCache(
                url_hash=uhash,
                url=fb_url,
                state=lp_state,
                domain="www.facebook.com",
                title=f"{prop.title[:80]} | Facebook",
                description=fb_post.raw_post_text[:200],
                property_codes=p_codes,
                attempts=attempts,
                next_attempt_at=next_at,
                last_error=last_err,
                updated_at=posted_ts + timedelta(hours=1),
            ))

        # Extra non-property public/retrying LinkPreviewCache rows
        for extra_idx in range(5):
            eurl = f"https://www.facebook.com/share/p/UnresolvedPost{extra_idx}/"
            ehash = hashlib.sha256(eurl.encode("utf-8")).hexdigest()
            is_exhausted = extra_idx < 2
            db.session.add(LinkPreviewCache(
                url_hash=ehash,
                url=eurl,
                state="failed" if extra_idx < 4 else "pending",
                domain="www.facebook.com",
                title="",
                description="",
                property_codes=[],
                attempts=5 if is_exhausted else (extra_idx if extra_idx < 4 else 0),
                next_attempt_at=None if is_exhausted else (now_utc + timedelta(minutes=10)),
                last_error="Timed out fetching Facebook snapshot" if extra_idx < 4 else "",
                updated_at=now_utc - timedelta(hours=extra_idx + 1),
            ))

        db.session.flush()

        # ------------------------------------------------------------------
        # 6. Contacts, Full-Year Bulk Conversations & ~100 msgs/day per agent
        # ------------------------------------------------------------------
        print("[6/8] Generating 500 contacts, ~1,260 conversations & ~100 incoming msgs/day across 365 days...")
        contacts: list[ClientContact] = []
        for idx in range(500):
            fn_en, fn_ar = FIRST_NAMES[idx % len(FIRST_NAMES)]
            ln_en, ln_ar = LAST_NAMES[(idx * 3) % len(LAST_NAMES)]
            name = f"{fn_ar} {ln_ar}" if idx % 3 == 0 else f"{fn_en} {ln_en}"
            phone = f"EG.{282000000000 + idx}" if idx >= 490 else f"2010{idx % 10}{idx:07d}"
            primary_ag = active_agents[idx % len(active_agents)]
            c = ClientContact(
                phone=phone,
                name=name,
                primary_agent_id=primary_ag.id,
                agent_connected_at=now_utc - timedelta(days=RNG.randint(1, 360)),
                connection_source=RNG.choice(["facebook_button", "whatsapp_inbound", "direct_qr"]),
                created_at=now_utc - timedelta(days=RNG.randint(1, 364)),
            )
            contacts.append(c)
        db.session.add_all(contacts)
        db.session.flush()

        ready_fb_url_to_code: dict[str, str] = {
            props[idx].facebook_urls[0]: props[idx].code
            for idx in range(32)
            if props[idx].facebook_urls
        }

        conv_agent_codes = ("A003", "A004", "A005", "A006", "A007", "A008", "A010")
        convs_by_code: dict[str, list[Conversation]] = {code: [] for code in conv_agent_codes}
        conv_contact_by_id: dict[int, ClientContact] = {}
        conv_line_by_id: dict[int, WhatsAppPhoneNumber] = {}
        conv_agent_by_id: dict[int, UserAccount] = {}
        all_precreated_convs: list[Conversation] = []

        for c_idx_code, code in enumerate(conv_agent_codes):
            acc = agents_by_code[code]
            line = lines_by_code[code]
            offset = c_idx_code * 71
            for k in range(180):
                contact = contacts[(offset + k) % len(contacts)]
                conv = Conversation(
                    contact_id=contact.id,
                    number_id=line.id,
                    assigned_account_id=acc.id,
                    unread_count=0,
                    created_at=now_utc,
                )
                all_precreated_convs.append(conv)
                convs_by_code[code].append(conv)

        db.session.add_all(all_precreated_convs)
        db.session.flush()

        for code, conv_list in convs_by_code.items():
            line = lines_by_code[code]
            acc = agents_by_code[code]
            # Find original contact objects cheaply via id lookup
            contact_map = {c.id: c for c in contacts}
            for conv in conv_list:
                conv_contact_by_id[conv.id] = contact_map[conv.contact_id]
                conv_line_by_id[conv.id] = line
                conv_agent_by_id[conv.id] = acc

        msg_rows: list[dict] = []
        msg_counter = 0
        conv_first_ts: dict[int, datetime] = {}
        conv_last_ts: dict[int, datetime] = {}
        conv_last_in_ts: dict[int, datetime] = {}
        conv_unread: dict[int, int] = defaultdict(int)
        conv_cursors: dict[str, int] = defaultdict(int)
        touched_conv_ids: set[int] = set()
        sample_ai_refs: list[tuple[int, datetime, str, int, int, str]] = []

        PROP_QUESTIONS = (
            "السلام عليكم، بسأل على عقارات متاحة في {city}.",
            "Could we schedule a viewing on Saturday afternoon?",
            "What is the lowest cash price after discount?",
            "هل يوجد خصم كاش وما قيمة الصيانة؟",
            "ممكن اللوكيشن وصور إضافية للوحدة؟",
        )
        FOLLOWUP_TEXTS = (
            "ممكن نظام التقسيط والمقدم المتاح؟",
            "Are floor plans and delivery dates confirmed?",
            "هل الوحدة ما زالت متاحة للمعاينة الأسبوع ده؟",
            "Please share the brochure and payment schedule.",
        )

        def next_conv_for(agent_code: str) -> Conversation:
            idx = conv_cursors[agent_code]
            conv_cursors[agent_code] = idx + 1
            pool = convs_by_code[agent_code]
            return pool[idx % len(pool)]

        def append_msg(
            conv: Conversation,
            agent_code: str,
            contact: ClientContact,
            line: WhatsAppPhoneNumber,
            direction: str,
            ts: datetime,
            body: str,
            *,
            msg_type: str = "text",
            status: str = "received",
            error: str = "",
            sent_by_code: str | None = None,
            source: str = "evolution",
            meta: dict | None = None,
        ) -> int:
            nonlocal msg_counter
            msg_counter += 1
            m_id = msg_counter
            m_meta = meta if meta is not None else {}
            sender_p = contact.phone if direction == "in" else line.display_number
            recip_p = line.display_number if direction == "in" else contact.phone
            msg_rows.append({
                "id": m_id,
                "conversation_id": conv.id,
                "direction": direction,
                "provider_message_id": f"SEED_M_{m_id:08d}",
                "msg_type": msg_type,
                "body": body,
                "sender_phone": sender_p,
                "recipient_phone": recip_p,
                "timestamp": ts,
                "status": status,
                "error": error,
                "context_provider_id": None,
                "meta": m_meta,
                "sent_by_code": sent_by_code,
                "source": source,
                "created_at": ts,
            })
            touched_conv_ids.add(conv.id)
            prev_first = conv_first_ts.get(conv.id)
            if prev_first is None or ts < prev_first:
                conv_first_ts[conv.id] = ts
            prev_last = conv_last_ts.get(conv.id)
            if prev_last is None or ts > prev_last:
                conv_last_ts[conv.id] = ts
            if direction == "in" and msg_type != "reaction" and status != "failed":
                prev_in = conv_last_in_ts.get(conv.id)
                if prev_in is None or ts > prev_in:
                    conv_last_in_ts[conv.id] = ts
            return m_id

        def add_exchange_fast(
            agent_code: str,
            start_ts: datetime,
            *,
            conv: Conversation | None = None,
            unread_count: int = 0,
            prop: CentralProperty | None = None,
            source_mode: str = "plain",  # fb_button | post_text | plain | repeat_24h | repeat_after_24h | cold_agent_started
            reply_delay_sec: int | None = 120,
            inbound_turns: int = 1,
            turn_gap_sec: int = 22,
            is_historical: bool = False,
            include_failed: bool = False,
            include_reaction: bool = False,
            hard_cap_ts: datetime | None = None,
        ) -> Conversation:
            cap_ts = hard_cap_ts or max_safe_ts
            c_obj = conv or next_conv_for(agent_code)
            contact = conv_contact_by_id[c_obj.id]
            line = conv_line_by_id[c_obj.id]
            acc = conv_agent_by_id[c_obj.id]
            if unread_count:
                conv_unread[c_obj.id] = max(conv_unread[c_obj.id], unread_count)

            cur_ts = min(start_ts, cap_ts)
            if source_mode == "cold_agent_started":
                append_msg(
                    c_obj, agent_code, contact, line, "out", cur_ts,
                    f"Hello {contact.name}, following up on New Cairo launches this quarter.",
                    status="sent", sent_by_code=agent_code, source="manual",
                )
                cur_ts = min(cur_ts + timedelta(seconds=180), cap_ts)

            first_in_ts = cur_ts
            for t_idx in range(inbound_turns):
                if t_idx == 0:
                    in_ts = cur_ts
                elif source_mode == "repeat_24h":
                    in_ts = min(first_in_ts + timedelta(hours=2), cap_ts)
                elif source_mode == "repeat_after_24h":
                    in_ts = min(first_in_ts + timedelta(hours=26), cap_ts)
                else:
                    in_ts = min(cur_ts + timedelta(seconds=t_idx * turn_gap_sec), cap_ts)

                meta: dict = {}
                if is_historical:
                    meta["is_historical"] = True

                if t_idx == 0 and prop is not None:
                    if source_mode == "fb_button" and prop.facebook_urls:
                        meta["context_links"] = [prop.facebook_urls[0]]
                        body = f"Hi, I saw this Facebook listing ({prop.title[:40]}) and want details & payment plan."
                    elif source_mode == "post_text":
                        body = f"تفاصيل الوحدة كود {prop.code} في {prop.address} لو سمحت؟"
                    else:
                        body = f"السلام عليكم، بسأل على عقارات متاحة في {prop.city}."
                elif t_idx == 1 and prop is not None and source_mode in ("repeat_24h", "repeat_after_24h"):
                    body = f"Checking back on {prop.code}, are installments still available?"
                elif t_idx == 0:
                    body = PROP_QUESTIONS[(msg_counter) % len(PROP_QUESTIONS)].format(city="New Cairo")
                else:
                    body = FOLLOWUP_TEXTS[(msg_counter) % len(FOLLOWUP_TEXTS)]

                m_id = append_msg(
                    c_obj, agent_code, contact, line, "in", in_ts, body,
                    status="received", source="evolution", meta=meta,
                )
                if (
                    t_idx == 0
                    and prop is not None
                    and acc.status == "active"
                    and len(sample_ai_refs) < 40
                    and not is_historical
                ):
                    sample_ai_refs.append((m_id, in_ts, body, c_obj.id, acc.id, acc.account_code))

                if t_idx == 0 and include_reaction:
                    r_ts = min(in_ts + timedelta(seconds=8), cap_ts)
                    append_msg(
                        c_obj, agent_code, contact, line, "out", r_ts, "👍",
                        msg_type="reaction", status="sent", sent_by_code=agent_code, source="manual",
                    )

                if t_idx == 0 and include_failed:
                    f_ts = min(in_ts + timedelta(seconds=12), cap_ts)
                    append_msg(
                        c_obj, agent_code, contact, line, "out", f_ts, "Sending brochure...",
                        msg_type="text", status="failed", error="Transient Evolution socket disconnect",
                        sent_by_code=agent_code, source="manual",
                    )

                # Reply after the inbound burst (on single-turn or final turn of burst, or repeat_after_24h)
                should_reply = reply_delay_sec is not None and (
                    (inbound_turns == 1)
                    or (source_mode == "repeat_after_24h" and t_idx in (0, 1))
                    or (source_mode != "repeat_after_24h" and t_idx == inbound_turns - 1)
                )
                if should_reply:
                    out_ts = in_ts + timedelta(seconds=reply_delay_sec)
                    if out_ts <= cap_ts:
                        append_msg(
                            c_obj, agent_code, contact, line, "out", out_ts,
                            f"Sure {contact.name}! I've shared the full pricing & floor plan details. Ready for a call whenever suits you.",
                            status="read", sent_by_code=agent_code, source="manual",
                        )
            return c_obj

        def emit_day_volume(
            agent_code: str,
            day_start_utc: datetime,
            window_sec: int,
            target_incoming: int,
            *,
            delay_min: int,
            delay_max: int,
            unans_every: int,
            hard_cap_ts: datetime | None = None,
            unread_slots: int = 0,
            prop_limit: int = 32,
            day_seed: int = 0,
        ) -> None:
            """Distribute `target_incoming` inbound messages across bursts in `[day_start_utc, day_start_utc + window_sec]`."""
            if target_incoming <= 0:
                return
            pairs = max(0, min(45, target_incoming // 2))
            singles = target_incoming - (pairs * 2)
            total_bursts = pairs + singles
            burst_span = max(60, int(window_sec * 0.65))
            cap_ts = hard_cap_ts or max_safe_ts

            for b_i in range(total_bursts):
                turns = 2 if b_i < pairs else 1
                offset_sec = 10 + int((b_i / max(1, total_bursts)) * burst_span)
                b_ts = min(day_start_utc + timedelta(seconds=offset_sec), cap_ts - timedelta(seconds=45))
                if b_ts < day_start_utc:
                    b_ts = day_start_utc
                p_idx = (day_seed * 7 + b_i) % len(props)
                prop_pick = props[p_idx % prop_limit] if (b_i % 3 != 2) else None
                if prop_pick is None:
                    smode = "plain"
                elif b_i % 2 == 0 and p_idx % 32 < 32:
                    smode = "fb_button" if props[p_idx % 32].facebook_urls else "post_text"
                    prop_pick = props[p_idx % 32] if smode == "fb_button" else props[p_idx % len(props)]
                else:
                    smode = "post_text"
                    prop_pick = props[p_idx % len(props)]

                is_unans = (unans_every > 0 and (b_i % unans_every == unans_every - 1))
                delay = None if is_unans else RNG.randint(delay_min, delay_max)
                add_exchange_fast(
                    agent_code,
                    b_ts,
                    unread_count=1 if b_i < unread_slots else 0,
                    prop=prop_pick,
                    source_mode=smode,
                    reply_delay_sec=delay,
                    inbound_turns=turns,
                    turn_gap_sec=12,
                    hard_cap_ts=cap_ts,
                )

        # (A) Today's full 100 incoming messages/agent + live edge cases
        today_start_utc = _cairo_dt(today_cairo, 0, 0)
        elapsed_today_sec = max(300, int((max_safe_ts - today_start_utc).total_seconds()))
        karim_down_start = max(today_start_utc + timedelta(minutes=12), max_safe_ts - timedelta(minutes=6))
        karim_today_sec = max(240, int((karim_down_start - today_start_utc).total_seconds()) - 30)
        karim_cap_ts = karim_down_start - timedelta(seconds=10)

        # Sara special today cases (3 incoming total -> add 97 regular = 100 incoming today!)
        fail_url_32 = props[32].facebook_urls[0]
        fail_hash_32 = hashlib.sha256(fail_url_32.encode("utf-8")).hexdigest()
        sara_mid_ts = today_start_utc + timedelta(seconds=int(elapsed_today_sec * 0.40))
        add_exchange_fast("A003", today_start_utc + timedelta(seconds=int(elapsed_today_sec * 0.25)),
                          source_mode="cold_agent_started", reply_delay_sec=95, inbound_turns=1)
        add_exchange_fast("A003", sara_mid_ts, prop=props[32], source_mode="fb_button",
                          reply_delay_sec=110, inbound_turns=1, include_failed=True, include_reaction=True)
        add_exchange_fast("A003", max_safe_ts - timedelta(minutes=2), unread_count=1,
                          prop=props[5], source_mode="fb_button", reply_delay_sec=None, inbound_turns=1)

        # Omar special today case (1 incoming -> add 99 regular = 100 incoming today!)
        add_exchange_fast("A004", today_start_utc + timedelta(seconds=int(elapsed_today_sec * 0.30)),
                          source_mode="cold_agent_started", reply_delay_sec=180, inbound_turns=1)

        emit_day_volume("A003", today_start_utc, elapsed_today_sec, 97, delay_min=45, delay_max=190, unans_every=18, unread_slots=2, day_seed=901)
        emit_day_volume("A004", today_start_utc, elapsed_today_sec, 99, delay_min=240, delay_max=660, unans_every=7, unread_slots=4, day_seed=902)
        emit_day_volume("A005", today_start_utc, elapsed_today_sec, 100, delay_min=150, delay_max=420, unans_every=11, unread_slots=2, day_seed=903)
        emit_day_volume("A006", today_start_utc, karim_today_sec, 100, delay_min=180, delay_max=480, unans_every=5, unread_slots=4, hard_cap_ts=karim_cap_ts, day_seed=904)
        emit_day_volume("A007", today_start_utc, elapsed_today_sec, 100, delay_min=120, delay_max=360, unans_every=9, unread_slots=1, day_seed=905)

        # (B) Dedicated historical edge cases: >24h late reply, DST boundaries, 24h dedupe, historical import, fail #33
        add_exchange_fast("A004", max_safe_ts - timedelta(hours=36), unread_count=1,
                          prop=props[6], source_mode="post_text", reply_delay_sec=120000, inbound_turns=1)
        fail_url_33 = props[33].facebook_urls[0]
        fail_hash_33 = hashlib.sha256(fail_url_33.encode("utf-8")).hexdigest()
        add_exchange_fast("A004", now_utc - timedelta(days=2, hours=4),
                          prop=props[33], source_mode="fb_button", reply_delay_sec=650, inbound_turns=1)

        dst_extra_counts: dict[date, int] = defaultdict(int)
        for special_day in (date(2026, 4, 24), date(2026, 10, 29)):
            if special_day < today_cairo:
                add_exchange_fast("A003", _cairo_dt(special_day, 23, 55), prop=props[2], source_mode="post_text", reply_delay_sec=140, inbound_turns=1)
                add_exchange_fast("A004", _cairo_dt(special_day, 23, 0), prop=props[3], source_mode="post_text", reply_delay_sec=36000, inbound_turns=1)
                dst_extra_counts[special_day] = 1

        # First-login 2-day historical import sample on A005 before normal tracking window
        add_exchange_fast("A005", _cairo_dt(today_cairo - timedelta(days=76), 14, 0),
                          prop=props[0], source_mode="post_text", reply_delay_sec=180, inbound_turns=1, is_historical=True)

        # Explicit 24h dedupe + post-24h second inquiry cases
        add_exchange_fast("A003", _cairo_dt(today_cairo - timedelta(days=4), 11, 0),
                          prop=props[0], source_mode="repeat_24h", reply_delay_sec=90, inbound_turns=2)
        add_exchange_fast("A003", _cairo_dt(today_cairo - timedelta(days=6), 11, 0),
                          prop=props[1], source_mode="repeat_after_24h", reply_delay_sec=130, inbound_turns=2)
        add_exchange_fast("A005", _cairo_dt(today_cairo - timedelta(days=5), 13, 0),
                          prop=props[2], source_mode="repeat_after_24h", reply_delay_sec=210, inbound_turns=2)

        # (C) Dense 365-day historical volume: 100 incoming messages/day per active agent across all tracked days
        sara_down_day = today_cairo - timedelta(days=10)
        omar_down_day = today_cairo - timedelta(days=28)
        day_span_hist = 14 * 3600  # 08:00..22:00 Cairo

        for days_ago in range(1, 365):
            cur_d = today_cairo - timedelta(days=days_ago)
            d_start = _cairo_dt(cur_d, 8, 0)
            extra_sara = 2 if days_ago in (4, 6) else dst_extra_counts.get(cur_d, 0)
            extra_omar = 1 if days_ago == 2 else dst_extra_counts.get(cur_d, 0)
            extra_nour = 2 if days_ago == 5 else 0

            # Sara (365d tracked, 0 on full-day outage 10d ago)
            if cur_d != sara_down_day:
                emit_day_volume("A003", d_start, day_span_hist, 100 - extra_sara, delay_min=55, delay_max=280, unans_every=18, day_seed=days_ago)

            # Omar (365d tracked, 0 on full-day outage 28d ago)
            if cur_d != omar_down_day:
                emit_day_volume("A004", d_start, day_span_hist, 100 - extra_omar, delay_min=420, delay_max=1500, unans_every=7, day_seed=days_ago + 400)

            # Nour (75d tracked)
            if 1 <= days_ago <= 74:
                emit_day_volume("A005", d_start, day_span_hist, 100 - extra_nour, delay_min=200, delay_max=580, unans_every=10, day_seed=days_ago + 800)

            # Karim (12d tracked)
            if 1 <= days_ago <= 11:
                emit_day_volume("A006", d_start, day_span_hist, 100, delay_min=480, delay_max=1400, unans_every=5, day_seed=days_ago + 1200)

            # Yasmine (180d tracked)
            if 1 <= days_ago <= 179:
                emit_day_volume("A007", d_start, day_span_hist, 100, delay_min=220, delay_max=720, unans_every=9, day_seed=days_ago + 1600)

            # Mona (40d tracked, 100 incoming on day 35 -> empty in today/week/month, single-point on 6months!)
            if days_ago == 35:
                emit_day_volume("A008", d_start, day_span_hist, 100, delay_min=200, delay_max=500, unans_every=12, day_seed=days_ago + 2000)

            # Disabled legacy agent Hani (active months 3..12 ago: days 95..360)
            if 95 <= days_ago <= 360:
                emit_day_volume("A010", d_start, day_span_hist, 100, delay_min=360, delay_max=1200, unans_every=8, day_seed=days_ago + 2400)

        print(f"      Bulk-inserting {len(msg_rows):,} messages in 10,000-row batches...")
        for chunk_start in range(0, len(msg_rows), 10000):
            db.session.execute(insert(Message), msg_rows[chunk_start:chunk_start + 10000])
        db.session.execute(text("SELECT setval(pg_get_serial_sequence('messages', 'id'), COALESCE((SELECT MAX(id) FROM messages), 1))"))

        conversations_all: list[Conversation] = []
        for conv in all_precreated_convs:
            if conv.id in touched_conv_ids:
                conv.created_at = conv_first_ts[conv.id]
                conv.last_message_at = conv_last_ts[conv.id]
                conv.last_inbound_at = conv_last_in_ts.get(conv.id)
                conv.unread_count = conv_unread.get(conv.id, 0)
                conversations_all.append(conv)

        db.session.flush()

        # ------------------------------------------------------------------
        # 7. Infrastructure SystemEvents (WhatsApp Down & Scrape Failed)
        # ------------------------------------------------------------------
        print("[7/8] Recording SystemEvents, Leads, Requirements, AI Decisions, Tasks & Audit Logs...")
        # Sara: yesterday 04:00-06:00 Cairo (always visible in week) + today 04:00-06:00 if in past + 10d ago full-day
        yesterday_cairo = today_cairo - timedelta(days=1)
        down_04 = _cairo_dt(yesterday_cairo, 4, 0)
        down_06 = _cairo_dt(yesterday_cairo, 6, 0)
        db.session.add(SystemEvent(
            kind="whatsapp_down",
            line_id=lines_by_code["A003"].id,
            agent_id=agents_by_code["A003"].id,
            session_name="corecrm_sara",
            start_at=down_04,
            end_at=down_06,
            reason="Evolution socket timeout (auto-reconnected)",
        ))
        today_down_04 = _cairo_dt(today_cairo, 4, 0)
        today_down_06 = _cairo_dt(today_cairo, 6, 0)
        if today_down_06 <= now_utc:
            db.session.add(SystemEvent(
                kind="whatsapp_down",
                line_id=lines_by_code["A003"].id,
                agent_id=agents_by_code["A003"].id,
                session_name="corecrm_sara",
                start_at=today_down_04,
                end_at=today_down_06,
                reason="Morning webhook reconnect window",
            ))
        db.session.add(SystemEvent(
            kind="whatsapp_down",
            line_id=lines_by_code["A003"].id,
            agent_id=agents_by_code["A003"].id,
            session_name="corecrm_sara",
            start_at=_cairo_dt(sara_down_day, 0, 0),
            end_at=_cairo_dt(sara_down_day, 23, 59, 59),
            reason="Evolution container maintenance downtime",
        ))
        db.session.add(SystemEvent(
            kind="whatsapp_down",
            line_id=lines_by_code["A004"].id,
            agent_id=agents_by_code["A004"].id,
            session_name="corecrm_omar",
            start_at=_cairo_dt(omar_down_day, 0, 0),
            end_at=_cairo_dt(omar_down_day, 23, 59, 59),
            reason="Host reboot downtime",
        ))
        # Karim (A006): ongoing open disconnect (end_at=None -> partial unique index holds 1 open row per line)
        db.session.add(SystemEvent(
            kind="whatsapp_down",
            line_id=lines_by_code["A006"].id,
            agent_id=agents_by_code["A006"].id,
            session_name="corecrm_karim",
            start_at=karim_down_start,
            end_at=None,
            reason="Phone QR session closed (status 428)",
        ))

        # Scrape failed events: resolved earlier + ongoing retry + exhausted
        resolved_hash = hashlib.sha256(props[4].facebook_urls[0].encode("utf-8")).hexdigest()
        db.session.add_all([
            SystemEvent(
                kind="scrape_failed",
                line_id=lines_by_code["A003"].id,
                agent_id=agents_by_code["A003"].id,
                session_name="corecrm_sara",
                source_key=resolved_hash,
                start_at=now_utc - timedelta(days=5, hours=3),
                end_at=now_utc - timedelta(days=5, hours=2),
                reason="Transient Bright Data timeout (resolved on attempt 2)",
                meta={"url": props[4].facebook_urls[0], "resolved": True, "exhausted": False, "backfilled_inquiries": 1},
            ),
            SystemEvent(
                kind="scrape_failed",
                line_id=lines_by_code["A003"].id,
                agent_id=agents_by_code["A003"].id,
                session_name="corecrm_sara",
                source_key=fail_hash_32,
                start_at=sara_mid_ts,
                end_at=None,
                reason="Bright Data HTTP 503 retry scheduled",
                meta={"url": fail_url_32, "resolved": False, "exhausted": False},
            ),
            SystemEvent(
                kind="scrape_failed",
                line_id=lines_by_code["A004"].id,
                agent_id=agents_by_code["A004"].id,
                session_name="corecrm_omar",
                source_key=fail_hash_33,
                start_at=now_utc - timedelta(days=2, hours=4),
                end_at=now_utc - timedelta(days=2, hours=2),
                reason="Bright Data max attempts (5) exhausted",
                meta={"url": fail_url_33, "resolved": False, "exhausted": True},
            ),
        ])

        # CustomerRequirements (45 across statuses/intents/purposes) + RequirementChanges
        req_statuses = ("confirmed", "unverified", "closed", "fulfilled")
        req_intents = ("buy", "rent")
        req_purposes = ("residential", "investment", "commercial")
        for r_i in range(45):
            gov, dist, comps = EGYPT_AREAS[r_i % len(EGYPT_AREAS)]
            ptype, p_min, p_max, a_min, a_max, b_min, _ = PROPERTY_TYPES[r_i % len(PROPERTY_TYPES)]
            intent = "rent" if r_i % 5 == 0 else "buy"
            purpose = "commercial" if ptype in ("office", "retail", "clinic") else req_purposes[r_i % 3]
            bmin = Decimal(str(RNG.randrange(30000, 90000, 5000) if intent == "rent" else p_min))
            bmax = bmin + Decimal(str(50000 if intent == "rent" else 3000000))
            req = CustomerRequirement(
                contact_id=contacts[(r_i * 3) % len(contacts)].id,
                property_type=ptype,
                governorate=gov,
                city=dist.split("·")[0].strip(),
                address=comps[0],
                districts=[dist.split("·")[0].strip(), comps[0]],
                budget_min=bmin,
                budget_max=bmax,
                budget_target=(bmin + bmax) / 2,
                currency="EGP",
                area_min=Decimal(str(a_min)),
                area_max=Decimal(str(a_max)),
                area_target=Decimal(str((a_min + a_max) // 2)),
                bedrooms=max(1, b_min) if ptype not in ("office", "retail", "clinic", "land") else None,
                bathrooms=2 if ptype not in ("land", "studio") else 1,
                payment_preference=RNG.choice(["any", "cash", "installments"]),
                intent=intent,
                purpose=purpose,
                status=req_statuses[r_i % len(req_statuses)],
                notes=f"Client prefers {comps[0]} near services; serious buyer." if r_i % 2 == 0 else "العميل يفضل الدور الأرضي بحديقة.",
                created_by_code=RNG.choice(["A001", "A003", "A004", "A005"]),
                created_at=now_utc - timedelta(days=RNG.randint(1, 340)),
            )
            db.session.add(req)
            db.session.flush()
            if r_i < 25:
                db.session.add(RequirementChange(
                    requirement_id=req.id,
                    actor_code="A003" if r_i % 2 == 0 else "A004",
                    created_at=req.created_at + timedelta(days=2),
                    changes={"budget_max": {"from": str(bmax - 500000), "to": str(bmax)}, "status": {"from": "unverified", "to": req.status}},
                    notes="Updated after follow-up call",
                ))

        # Leads (120) & CommissionAgreements (12)
        for l_i in range(120):
            conv = conversations_all[l_i % len(conversations_all)]
            prop = props[l_i % len(props)]
            db.session.add(Lead(
                contact_id=conv.contact_id,
                conversation_id=conv.id,
                source="facebook" if prop.facebook_urls else "whatsapp",
                source_url=(prop.facebook_urls[0] if prop.facebook_urls else ""),
                property_id=prop.id,
                status=RNG.choice(["new", "contacted", "qualified", "viewing", "won", "lost"]),
                created_at=conv.created_at,
            ))

        for ca_i in range(12):
            prop = props[ca_i * 5]
            ag = agents_by_code[RNG.choice(["A003", "A004", "A005"])]
            db.session.add(CommissionAgreement(
                property_id=prop.id,
                account_id=ag.id,
                payer=RNG.choice(["developer", "client", "both"]),
                rate_percent=Decimal("2.500"),
                fixed_amount=None,
                currency="EGP",
                requires_owner_approval=True,
                status=RNG.choice(["draft", "approved", "active"]),
                notes=f"Brokerage agreement for {prop.code} ({ag.display_name})",
                created_at=prop.created_at + timedelta(days=1),
            ))

        # AIProcessingRuns & AIResponseDecisions (28 total, including 10 'pending' for approval queue)
        seen_ai_msg_ids = set()
        ai_created = 0
        for m_id, m_ts, m_body, conv_id, acc_id, acc_code in sample_ai_refs:
            if m_id in seen_ai_msg_ids or ai_created >= 28:
                continue
            seen_ai_msg_ids.add(m_id)
            run_ts = m_ts + timedelta(seconds=3)
            run = AIProcessingRun(
                message_id=m_id,
                status="done",
                attempts=1,
                model="gemini-2.5-flash",
                current_stage="done",
                created_at=m_ts,
                first_started_at=run_ts,
                started_at=run_ts,
                finished_at=run_ts + timedelta(seconds=2),
            )
            db.session.add(run)
            db.session.flush()
            dec_status = "pending" if ai_created < 10 else ("sent" if ai_created < 22 else "dismissed")
            matched_prop = props[ai_created % 20]
            db.session.add(AIResponseDecision(
                run_id=run.id,
                conversation_id=conv_id,
                decision="approval" if dec_status == "pending" else ("auto_send" if dec_status == "sent" else "no_action"),
                reason=f"Matched client query with {matched_prop.code} ({matched_prop.city}).",
                explanation=f"Budget and bedrooms align with {matched_prop.title[:60]}.",
                classification="property_request",
                language="ar" if any("\u0600" <= ch <= "\u06FF" for ch in m_body) else "en",
                mode="approval",
                suggested_reply=f"أهلاً بحضرتك! الوحدة المتاحة {matched_prop.code} في {matched_prop.address} بسعر {int(matched_prop.price):,} جنيه. تحب نحدد معاد معاينة؟",
                property_codes=[matched_prop.code, props[(ai_created + 1) % 20].code],
                requirements={"city": matched_prop.city, "property_type": matched_prop.property_type, "max_price": int(matched_prop.price) + 500000},
                status=dec_status,
                handled_by_code=acc_code if dec_status != "pending" else None,
                created_at=run_ts + timedelta(seconds=2),
            ))
            ai_created += 1

        # Tasks & Notes (36 total), Announcements (10), ActivityEvents (40), AuditLog (150)
        for t_i in range(36):
            assignee = active_agents[t_i % len(active_agents)]
            st = ("open", "in_progress", "done")[t_i % 3]
            pr_lvl = ("low", "normal", "high")[t_i % 3]
            created = now_utc - timedelta(days=RNG.randint(0, 120))
            db.session.add(Task(
                account_id=assignee.id,
                creator_code="A001" if t_i % 4 != 0 else assignee.account_code,
                title=f"Follow up viewing & down-payment sheet · {props[t_i % 40].code}" if t_i % 5 != 0 else f"Private note: client budget flexibility ({props[t_i % 20].code})",
                description="Prepare comparison of payment plans and arrange site visit.",
                property_code=props[t_i % 40].code,
                due_date=(today_cairo + timedelta(days=RNG.randint(-5, 14))),
                status=st,
                priority=pr_lvl,
                completed_at=(created + timedelta(days=2)) if st == "done" else None,
                checklist=[{"text": "Confirm owner availability", "done": True}, {"text": "Send floor plan", "done": st == "done"}],
                kind="note" if t_i % 5 == 0 else "task",
                shared_with=["A003"] if t_i % 6 == 0 and assignee.account_code != "A003" else [],
                forward_history=[{"by": "A001", "to": assignee.account_code, "at": created.isoformat()}] if t_i % 4 == 0 else [],
                created_at=created,
                updated_at=created + timedelta(hours=6),
            ))

        for a_i in range(10):
            aud = "all" if a_i < 6 else ("selected" if a_i < 8 else "developer")
            ann = Announcement(
                author_code="A001" if aud != "developer" else "A002",
                title=f"Q{((a_i % 4) + 1)} Brokerage Launch & Target Update #{a_i + 1}",
                body="New New Cairo and North Coast phases open for priority reservations. Keep inquiry response rate above 90%.",
                audience=aud,
                status="sent",
                created_at=now_utc - timedelta(days=a_i * 34 + 1),
            )
            db.session.add(ann)
            db.session.flush()
            recips = [owner] if aud == "developer" else (active_agents[:3] if aud == "selected" else active_agents)
            for r_acc in recips:
                db.session.add(AnnouncementRecipient(
                    announcement_id=ann.id,
                    account_id=r_acc.id,
                    read_at=(now_utc - timedelta(days=a_i * 30)) if a_i > 1 else None,
                ))

        for ev_i in range(40):
            target = owner if ev_i % 3 == 0 else active_agents[ev_i % len(active_agents)]
            ev_ts = now_utc - timedelta(days=RNG.randint(0, 45), hours=RNG.randint(0, 12))
            p_ref = props[ev_i % len(props)]
            db.session.add(ActivityEvent(
                account_id=target.id,
                type=RNG.choice(["ai.approval", "property.published", "whatsapp.message", "task.assigned"]),
                description=f"New activity on {p_ref.title[:50]} ({p_ref.code})",
                link=f"#workspace/{p_ref.code}",
                property_code=p_ref.code,
                related_account_code="A003",
                created_at=ev_ts,
                read_at=ev_ts + timedelta(hours=1) if ev_i >= 8 else None,
            ))

        audit_actions = [
            ("auth.login", "account", "A001"),
            ("property.create", "property", "A001-AAA-000001"),
            ("property.publish", "property", "A001-AAA-000002"),
            ("property.update", "property", "A001-AAA-000003"),
            ("inventory.update", "inventory", "AAB"),
            ("account.update", "account", "A003"),
            ("whatsapp.send", "conversation", "1"),
            ("ai.decision", "conversation", "2"),
            ("settings.update", "setting", "ai_global_mode"),
        ]
        for au_i in range(150):
            act, ttype, tid = audit_actions[au_i % len(audit_actions)]
            if ttype == "property":
                tid = props[au_i % len(props)].code
            elif ttype == "account":
                tid = RNG.choice(["A001", "A003", "A004", "A005"])
            au_ts = now_utc - timedelta(days=int(au_i * 364 / 150), hours=RNG.randint(0, 18))
            db.session.add(AuditLog(
                created_at=au_ts,
                actor_code=RNG.choice(["A001", "A002", "A003", "A004", "A005"]),
                action=act,
                target_type=ttype,
                target_id=tid,
                summary={"seeded_year": True, "seq": au_i + 1},
                ip="127.0.0.1",
            ))

        # Conversation assignments history
        for conv in conversations_all[:80]:
            db.session.add(ConversationAssignment(
                conversation_id=conv.id,
                account_id=conv.assigned_account_id,
                assigned_by_code="A001",
                created_at=conv.created_at,
            ))

        db.session.commit()

        # ------------------------------------------------------------------
        # 8. In-Memory PropertyInquiries (24h Dedupe + Replies) & SyncCheckpoints
        # ------------------------------------------------------------------
        print("[8/8] Deriving PropertyInquiries (24h dedupe + replies) & SyncCheckpoints...")
        conv_info: dict[int, tuple[int, int, int]] = {
            c.id: (c.contact_id, c.number_id, conv_agent_by_id[c.id].id)
            for c in conversations_all
        }

        msgs_by_conv: dict[int, list[dict]] = defaultdict(list)
        max_msg_by_line: dict[int, tuple[datetime, int]] = {}
        for m in msg_rows:
            cid = m["conversation_id"]
            msgs_by_conv[cid].append(m)
            cinfo = conv_info.get(cid)
            if cinfo is not None:
                lid = cinfo[1]
                cur = (m["timestamp"], m["id"])
                prev = max_msg_by_line.get(lid)
                if prev is None or cur > prev:
                    max_msg_by_line[lid] = cur

        next_out_by_msg_id: dict[int, dict] = {}
        for cid, clist in msgs_by_conv.items():
            clist.sort(key=lambda x: (x["timestamp"], x["id"]))
            last_valid_out: dict | None = None
            for m in reversed(clist):
                if m["direction"] == "out" and m["msg_type"] != "reaction" and m["status"] != "failed":
                    last_valid_out = m
                elif m["direction"] == "in" and m["msg_type"] != "reaction" and m["status"] != "failed":
                    if last_valid_out is not None:
                        next_out_by_msg_id[m["id"]] = last_valid_out

        msg_rows.sort(key=lambda x: (x["timestamp"], x["id"]))
        active_window_end: dict[tuple[int, str], datetime] = {}
        inq_rows: list[dict] = []
        inquiries_replied = 0

        for m in msg_rows:
            if m["direction"] != "in" or m["msg_type"] == "reaction" or m["status"] == "failed":
                continue
            m_meta = m["meta"] or {}
            if m_meta.get("is_historical"):
                continue
            cinfo = conv_info.get(m["conversation_id"])
            if cinfo is None:
                continue
            contact_id, lid, aid = cinfo
            t_start = track_start_by_line_id.get(lid)
            if t_start is None or m["timestamp"] < t_start:
                continue

            resolved_props: list[tuple[str, str, str]] = []
            seen_codes: set[str] = set()
            for u in (m_meta.get("context_links") or []):
                pcode = ready_fb_url_to_code.get(u)
                if pcode and pcode not in seen_codes:
                    seen_codes.add(pcode)
                    resolved_props.append((pcode, "facebook_button", u))

            body = m["body"] or ""
            if "A001-" in body:
                for pcode in link_analysis.extract_property_codes(body):
                    if pcode not in seen_codes:
                        seen_codes.add(pcode)
                        resolved_props.append((pcode, "post_text", ""))

            for pcode, src, src_url in resolved_props:
                key = (contact_id, pcode)
                prev_end = active_window_end.get(key)
                if prev_end is None or m["timestamp"] >= prev_end:
                    win_end = m["timestamp"] + agents_data.INQUIRY_WINDOW
                    active_window_end[key] = win_end
                    nout = next_out_by_msg_id.get(m["id"])
                    is_rep = bool(nout is not None and nout["timestamp"] <= win_end)
                    if is_rep:
                        inquiries_replied += 1
                    inq_rows.append({
                        "contact_id": contact_id,
                        "conversation_id": m["conversation_id"],
                        "line_id": lid,
                        "agent_id": aid,
                        "property_code": pcode,
                        "source": src,
                        "source_url": src_url,
                        "trigger_message_id": m["id"],
                        "inquired_at": m["timestamp"],
                        "window_end_at": win_end,
                        "replied_message_id": nout["id"] if is_rep else None,
                        "replied_at": nout["timestamp"] if is_rep else None,
                        "is_replied": is_rep,
                        "created_at": m["timestamp"],
                    })

        print(f"      Bulk-inserting {len(inq_rows):,} property inquiries in 5,000-row batches...")
        for chunk_start in range(0, len(inq_rows), 5000):
            db.session.execute(insert(PropertyInquiry), inq_rows[chunk_start:chunk_start + 5000])

        for lid, ts in track_start_by_line_id.items():
            if ts is None:
                continue
            line = db.session.get(WhatsAppPhoneNumber, lid)
            cp = agents_data.get_or_create_checkpoint(line, start_tracking_at=ts)
            max_pair = max_msg_by_line.get(lid)
            if max_pair:
                cp.last_message_at, cp.last_message_id = max_pair
                cp.last_historical_sync_at = max_pair[0]
            if line.id == lines_by_code["A003"].id:
                cp.last_disconnect_at = down_04
                cp.last_reconnect_at = down_06
            elif line.id == lines_by_code["A006"].id:
                cp.last_disconnect_at = karim_down_start
                cp.last_reconnect_at = now_utc - timedelta(days=3)

        db.session.commit()
        InventoryStatsService.clear()

        print(
            f"\nDONE! Bulk seeded {len(msg_rows):,} messages, "
            f"{len(inq_rows):,} property inquiries created ({inquiries_replied:,} replied)."
        )


if __name__ == "__main__":
    main()
