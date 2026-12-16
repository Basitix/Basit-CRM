"""
Intense Real Estate Seed Script for Estra CRM
Populates the database with realistic Egyptian agents, prime properties, architectural images,
intense WhatsApp client dialogues, media files, AI suggestions, tasks, and announcements.
"""
import os
import re
import uuid
import hashlib
import random
from datetime import datetime, timezone, timedelta, date
from decimal import Decimal
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from werkzeug.security import generate_password_hash
from sqlalchemy import text

from app import create_app
from app.extensions import db
from app.models import (
    UserAccount, Inventory, CentralProperty, PropertyMedia, PropertyAccess,
    PropertyIdReservation, CustomFieldDefinition, PropertyChange, InventoryEntry,
    Task, ActivityEvent, Announcement, AnnouncementRecipient,
    WhatsAppPhoneNumber, ClientContact, Conversation, ConversationAssignment,
    Message, MessageMedia, Lead, AIProcessingRun, AIResponseDecision,
    LinkPreviewCache, IdCounter, MediaJob, MediaPendingDeletion, MessageStatusEvent
)
import app.services as services
import app.properties as pr
import app.messaging as ms
import app.media_store as store
import app.permissions as permissions

app = create_app()

def utcnow():
    return datetime.now(timezone.utc)

NOW = utcnow()

# ----------------- Image Generation Helpers -----------------
def get_fonts():
    try:
        f_title = ImageFont.truetype('/usr/share/fonts/google-noto/NotoSans-Bold.ttf', 32)
        f_sub = ImageFont.truetype('/usr/share/fonts/google-noto/NotoSans-SemiBold.ttf', 20)
        f_badge = ImageFont.truetype('/usr/share/fonts/google-noto/NotoSans-Bold.ttf', 14)
        f_cad = ImageFont.truetype('/usr/share/fonts/google-noto/NotoSans-Regular.ttf', 14)
    except Exception:
        f_title = f_sub = f_badge = f_cad = ImageFont.load_default()
    return f_title, f_sub, f_badge, f_cad

FONTS = get_fonts()

def render_villa(title, location, specs, palette=0):
    f_title, f_sub, f_badge, _ = FONTS
    w, h = 1200, 800
    palettes = [
        {"sky_top": (15, 23, 42), "sky_bot": (30, 58, 95), "ground": (20, 28, 22), "pool": (20, 140, 180), "wall": (235, 230, 220), "glass": (60, 110, 150)},
        {"sky_top": (40, 20, 50), "sky_bot": (90, 45, 80), "ground": (24, 26, 28), "pool": (25, 160, 200), "wall": (240, 235, 225), "glass": (80, 120, 160)},
        {"sky_top": (12, 35, 64), "sky_bot": (28, 75, 120), "ground": (18, 30, 24), "pool": (30, 175, 210), "wall": (230, 225, 215), "glass": (70, 130, 175)},
    ]
    p = palettes[palette % len(palettes)]
    im = Image.new('RGB', (w, h), p["sky_top"])
    d = ImageDraw.Draw(im)
    
    # Sky gradient
    for y in range(450):
        t = y / 450.0
        r = int(p["sky_top"][0] + (p["sky_bot"][0] - p["sky_top"][0]) * t)
        g = int(p["sky_top"][1] + (p["sky_bot"][1] - p["sky_top"][1]) * t)
        b = int(p["sky_top"][2] + (p["sky_bot"][2] - p["sky_top"][2]) * t)
        d.line([(0, y), (w, y)], fill=(r, g, b))
        
    # Ground & Terrace
    d.rectangle([(0, 450), (w, h)], fill=p["ground"])
    d.rectangle([(0, 540), (w, h)], fill=(45, 52, 60))
    
    # Infinity Pool
    d.polygon([(180, 600), (1020, 600), (1160, 780), (40, 780)], fill=(15, 70, 100))
    d.polygon([(200, 610), (1000, 610), (1130, 770), (70, 770)], fill=p["pool"])
    
    # Modern Villa Main Building
    d.rectangle([(240, 220), (960, 540)], fill=p["wall"])
    d.rectangle([(320, 130), (880, 310)], fill=(245, 242, 236))
    
    # Dark Roof overhangs
    d.rectangle([(220, 210), (980, 225)], fill=(35, 38, 42))
    d.rectangle([(300, 120), (900, 135)], fill=(35, 38, 42))
    
    # Architectural Glass Openings
    d.rectangle([(350, 150), (540, 290)], fill=p["glass"])
    d.rectangle([(580, 150), (850, 290)], fill=p["glass"])
    d.rectangle([(270, 340), (600, 530)], fill=p["glass"])
    d.rectangle([(660, 340), (930, 530)], fill=p["glass"])
    
    # Modern Timber louvers / accents
    for x in range(610, 650, 6):
        d.line([(x, 340), (x, 530)], fill=(160, 105, 55), width=3)
        
    # Luxury Card Badge
    d.rectangle([(40, 40), (560, 125)], fill=(15, 23, 42))
    d.rectangle([(40, 40), (560, 125)], outline=(200, 160, 90), width=2)
    d.text((60, 52), title.upper()[:30], fill=(255, 255, 255), font=f_title)
    d.text((60, 92), f"{location.upper()} • {specs.upper()} • LUXURY VILLA", fill=(210, 175, 110), font=f_badge)
    return im

def render_penthouse(title, location, specs, palette=0):
    f_title, f_sub, f_badge, _ = FONTS
    w, h = 1200, 800
    im = Image.new('RGB', (w, h), (10, 15, 28))
    d = ImageDraw.Draw(im)
    
    # Twilight sky gradient
    for y in range(480):
        t = y / 480.0
        r = int(12 + (60 - 12) * t)
        g = int(18 + (35 - 18) * t)
        b = int(35 + (85 - 35) * t)
        d.line([(0, y), (w, y)], fill=(r, g, b))
        
    # City Skyline Silhouette
    buildings = [(40, 220, 90), (150, 180, 70), (240, 250, 110), (380, 160, 85),
                 (490, 210, 120), (640, 140, 95), (760, 190, 130), (910, 170, 80), (1010, 230, 140)]
    for bx, by, bw in buildings:
        d.rectangle([(bx, by), (bx + bw, 480)], fill=(20, 25, 40))
        # Building lights
        for lx in range(bx + 10, bx + bw - 10, 15):
            for ly in range(by + 15, 470, 25):
                if (lx + ly) % 7 != 0:
                    d.rectangle([(lx, ly), (lx + 6, ly + 10)], fill=(250, 220, 140, 180))
                    
    # Terrace Floor (Polished concrete / marble)
    d.rectangle([(0, 480), (w, h)], fill=(32, 36, 45))
    for ty in range(480, h, 60):
        d.line([(0, ty), (w, ty)], fill=(45, 50, 62), width=2)
        
    # Glass Balustrade
    d.rectangle([(0, 460), (w, 480)], fill=(80, 130, 170, 120))
    d.line([(0, 460), (w, 460)], fill=(180, 210, 240), width=4)
    for px in range(0, w, 100):
        d.line([(px, 460), (px, 480)], fill=(200, 220, 250), width=3)
        
    # Outdoor Jacuzzi / Lounge
    d.rectangle([(750, 560), (1120, 750)], fill=(22, 28, 38))
    d.rectangle([(770, 580), (1100, 730)], fill=(25, 140, 190))
    
    # Badge
    d.rectangle([(40, 40), (560, 125)], fill=(15, 23, 42))
    d.rectangle([(40, 40), (560, 125)], outline=(96, 165, 250), width=2)
    d.text((60, 52), title.upper()[:30], fill=(255, 255, 255), font=f_title)
    d.text((60, 92), f"{location.upper()} • {specs.upper()} • SKY PENTHOUSE", fill=(147, 197, 253), font=f_badge)
    return im

def render_coastal(title, location, specs, palette=0):
    f_title, f_sub, f_badge, _ = FONTS
    w, h = 1200, 800
    im = Image.new('RGB', (w, h), (180, 220, 245))
    d = ImageDraw.Draw(im)
    
    # Mediterranean sunny sky
    for y in range(350):
        t = y / 350.0
        r = int(120 + (220 - 120) * t)
        g = int(180 + (240 - 180) * t)
        b = int(240 + (255 - 240) * t)
        d.line([(0, y), (w, y)], fill=(r, g, b))
        
    # Turquoise sea
    d.rectangle([(0, 350), (w, 500)], fill=(0, 168, 204))
    for sy in range(360, 500, 20):
        d.line([(0, sy), (w, sy)], fill=(32, 190, 225), width=2)
        
    # White Sand Beach & Deck
    d.rectangle([(0, 500), (w, h)], fill=(245, 235, 215))
    d.polygon([(100, 560), (1100, 560), (1200, 800), (0, 800)], fill=(210, 180, 140))
    
    # Greek / Mediterranean White & Blue Chalet
    d.rectangle([(260, 260), (940, 560)], fill=(255, 255, 255))
    d.rectangle([(240, 250), (960, 270)], fill=(12, 85, 170)) # Aegean blue trim
    # Windows & Arch
    d.rectangle([(320, 320), (500, 480)], fill=(12, 85, 170))
    d.rectangle([(540, 320), (880, 540)], fill=(30, 120, 190))
    # Pergola
    for px in range(200, 1000, 40):
        d.line([(px, 230), (px + 40, 270)], fill=(180, 140, 95), width=4)
        
    # Badge
    d.rectangle([(40, 40), (560, 125)], fill=(12, 45, 90))
    d.rectangle([(40, 40), (560, 125)], outline=(0, 180, 220), width=2)
    d.text((60, 52), title.upper()[:30], fill=(255, 255, 255), font=f_title)
    d.text((60, 92), f"{location.upper()} • {specs.upper()} • CHALET", fill=(160, 230, 255), font=f_badge)
    return im

def render_floorplan(title, location, specs, *args):
    f_title, f_sub, f_badge, f_cad = FONTS
    w, h = 1200, 800
    im = Image.new('RGB', (w, h), (18, 30, 45))
    d = ImageDraw.Draw(im)
    
    # CAD Grid lines
    for x in range(0, w, 40):
        d.line([(x, 0), (x, h)], fill=(26, 42, 62), width=1)
    for y in range(0, h, 40):
        d.line([(0, y), (w, y)], fill=(26, 42, 62), width=1)
        
    # Outer walls
    d.rectangle([(160, 150), (1040, 690)], outline=(96, 165, 250), width=6)
    # Rooms partitions
    d.rectangle([(160, 150), (580, 420)], outline=(96, 165, 250), width=4, fill=(24, 38, 58))
    d.rectangle([(580, 150), (1040, 420)], outline=(96, 165, 250), width=4, fill=(27, 44, 66))
    d.rectangle([(160, 420), (460, 690)], outline=(96, 165, 250), width=4, fill=(25, 40, 60))
    d.rectangle([(460, 420), (760, 690)], outline=(96, 165, 250), width=4, fill=(24, 38, 58))
    d.rectangle([(760, 420), (1040, 690)], outline=(96, 165, 250), width=4, fill=(22, 35, 54))
    
    # Labels
    d.text((220, 240), "MASTER SUITE\n6.80m x 5.20m", fill=(220, 235, 255), font=f_sub)
    d.text((680, 240), "GRAND RECEPTION & SALON\n9.00m x 6.50m", fill=(220, 235, 255), font=f_sub)
    d.text((210, 520), "BEDROOM 2\n4.60m x 4.20m", fill=(190, 215, 245), font=f_cad)
    d.text((510, 520), "CHEF KITCHEN\n4.80m x 3.60m", fill=(190, 215, 245), font=f_cad)
    d.text((810, 520), "PANORAMIC TERRACE\n5.60m x 3.80m", fill=(147, 197, 253), font=f_cad)
    
    # Blueprint stamp badge
    d.rectangle([(40, 35), (560, 115)], fill=(12, 22, 36))
    d.rectangle([(40, 35), (560, 115)], outline=(59, 130, 246), width=2)
    d.text((60, 45), title.upper()[:28], fill=(255, 255, 255), font=f_title)
    d.text((60, 82), f"{location.upper()} • {specs.upper()} • ARCHITECTURAL CAD", fill=(147, 197, 253), font=f_badge)
    return im

def render_commercial(title, location, specs, *args):
    f_title, f_sub, f_badge, _ = FONTS
    w, h = 1200, 800
    im = Image.new('RGB', (w, h), (16, 24, 36))
    d = ImageDraw.Draw(im)
    
    # Modern Glass Tower Facade
    for y in range(400):
        t = y / 400.0
        d.line([(0, y), (w, y)], fill=(int(20 + 30 * t), int(30 + 40 * t), int(45 + 50 * t)))
        
    d.rectangle([(0, 520), (w, h)], fill=(35, 40, 48))
    # Office Tower Windows Grid
    for wx in range(120, 1080, 80):
        d.rectangle([(wx, 160), (wx + 65, 520)], fill=(45, 95, 140))
        for wy in range(160, 520, 50):
            d.line([(wx, wy), (wx + 65, wy)], fill=(80, 150, 200), width=2)
            
    # Ground Plaza
    d.rectangle([(80, 520), (1120, 550)], fill=(18, 22, 28))
    
    # Badge
    d.rectangle([(40, 40), (560, 125)], fill=(15, 23, 42))
    d.rectangle([(40, 40), (560, 125)], outline=(245, 158, 11), width=2)
    d.text((60, 52), title.upper()[:30], fill=(255, 255, 255), font=f_title)
    d.text((60, 92), f"{location.upper()} • {specs.upper()} • COMMERCIAL / OFFICE", fill=(251, 191, 36), font=f_badge)
    return im

def save_property_image(prop_id, render_fn, title, location, specs, *args):
    im = render_fn(title, location, specs, *args)
    p_dir = pr.media_dir()
    p_dir.mkdir(parents=True, exist_ok=True)
    stored = uuid.uuid4().hex + ".jpg"
    dest = p_dir / stored
    im.save(dest, format="JPEG", quality=88)
    size = dest.stat().st_size
    filename = f"{re.sub(r'[^a-zA-Z0-9]+', '_', title.lower())[:30]}.jpg"
    m = PropertyMedia(
        property_id=prop_id,
        kind="image",
        filename=filename,
        stored_name=stored,
        mime="image/jpeg",
        size=size
    )
    db.session.add(m)
    return m

def save_chat_image(msg_id, render_fn, title, location, specs, *args):
    im = render_fn(title, location, specs, *args)
    w_dir = ms.media_dir()
    w_dir.mkdir(parents=True, exist_ok=True)
    stored = uuid.uuid4().hex + ".jpg"
    dest = w_dir / stored
    im.save(dest, format="JPEG", quality=85)
    size = dest.stat().st_size
    sha256 = hashlib.sha256(dest.read_bytes()).hexdigest()
    
    # Thumbnail & Preview
    t_dir = w_dir / "thumbnails"
    p_dir = w_dir / "previews"
    t_dir.mkdir(parents=True, exist_ok=True)
    p_dir.mkdir(parents=True, exist_ok=True)
    t_name = f"thumbnails/{uuid.uuid4().hex}.webp"
    p_name = f"previews/{uuid.uuid4().hex}.webp"
    
    im_thumb = im.copy()
    im_thumb.thumbnail((240, 240))
    im_thumb.save(w_dir / t_name, format="WEBP", quality=80)
    
    im_prev = im.copy()
    im_prev.thumbnail((600, 600))
    im_prev.save(w_dir / p_name, format="WEBP", quality=82)
    
    filename = f"spec_{re.sub(r'[^a-zA-Z0-9]+', '_', title.lower())[:25]}.jpg"
    media = MessageMedia(
        message_id=msg_id,
        media_id=f"med_{uuid.uuid4().hex[:16]}",
        mime="image/jpeg",
        filename=filename,
        sha256=sha256,
        stored_name=stored,
        size=size,
        status="stored",
        received_at=utcnow(),
        thumb_name=t_name,
        preview_name=p_name,
        format="jpeg",
        width=1200,
        height=800,
        original_size=size,
        original_width=1200,
        original_height=800,
        checksum=sha256,
        opt_status="done"
    )
    db.session.add(media)
    return media

# -------------------------------------------------------------
# Main Seed Execution
# -------------------------------------------------------------
def run():
    with app.app_context():
        print("==================================================")
        print("  Starting Intense Real Estate Database Seeding   ")
        print("==================================================")
        
        # 1. Clean previous dummy demo data (keeping Admin id=1, dev id=2, Sief id=3, and properties 8, 9, 10)
        print("\n--> Cleaning up previous test and demo data...")
        
        # Delete dependent tables in reverse FK order
        db.session.query(AIResponseDecision).delete()
        db.session.query(AIProcessingRun).delete()
        db.session.query(MediaJob).delete()
        db.session.query(MediaPendingDeletion).delete()
        db.session.query(MessageStatusEvent).delete()
        db.session.query(MessageMedia).delete()
        db.session.query(Message).delete()
        db.session.query(Lead).delete()
        db.session.query(ConversationAssignment).delete()
        db.session.query(Conversation).delete()
        db.session.query(ClientContact).delete()
        db.session.query(Task).delete()
        db.session.query(AnnouncementRecipient).delete()
        db.session.query(Announcement).delete()
        db.session.query(ActivityEvent).delete()
        db.session.query(InventoryEntry).delete()
        db.session.query(PropertyAccess).delete()
        db.session.query(PropertyChange).delete()
        
        # Clean demo properties (1 through 7)
        for p in CentralProperty.query.filter(CentralProperty.id.notin_([8, 9, 10])).all():
            db.session.query(PropertyMedia).filter_by(property_id=p.id).delete()
            db.session.delete(p)
            
        # Clean old demo inventories
        db.session.query(Inventory).delete()
        
        # Clean demo whatsapp phone numbers (keep line 1)
        db.session.query(WhatsAppPhoneNumber).filter(WhatsAppPhoneNumber.id != 1).delete()
        
        # Clean demo agents (keep 1, 2, 3)
        db.session.query(UserAccount).filter(UserAccount.id.notin_([1, 2, 3])).delete()
        
        db.session.commit()
        print("Previous demo artifacts cleaned successfully.")
        
        # 2. Configure Real Egyptian Agent Team
        print("\n--> Setting up Real Egyptian Agent Team...")
        admin = db.session.get(UserAccount, 1)
        sief = db.session.get(UserAccount, 3)
        if sief:
            sief.display_name = "Sief Mohamed"
            sief.contact_info = "01020889951"
            sief.status = "active"
            sief.password_hash = generate_password_hash("Agent@2026!")
            sief.permissions = list(permissions.KEYS)
        
        agent_specs = [
            ("karim_shamy", "Karim El-Shamy", "01001234567", "A004", "Senior Luxury Consultant - New Cairo"),
            ("nourhan_abdelrahman", "Nourhan Abdelrahman", "01112345678", "A005", "Primary Sales Lead - Sheikh Zayed"),
            ("omar_mansour", "Omar Mansour", "01223456789", "A006", "Commercial & New Capital Investment Advisor"),
            ("dina_wakil", "Dina El-Wakil", "01098765432", "A007", "North Coast & Sahel Specialist"),
            ("tarek_kady", "Tarek El-Kady", "01551234567", "A008", "Corporate & Administrative Hubs Director"),
            ("mariam_hassan", "Mariam Hassan", "01145678901", "A009", "High-End Resale Specialist - Maadi & Zamalek"),
            ("khaled_soliman", "Khaled Soliman", "01287654321", "A010", "Red Sea & El Gouna Portfolio Manager"),
            ("yasmine_farag", "Yasmine Farag", "01019283746", "A011", "Client Relations & Penthouses Broker"),
            ("mostafa_nour", "Mostafa Nour", "01198237465", "A012", "Senior Broker - Madinaty & Shorouk"),
            ("salma_badawi", "Salma Badawi", "01201928374", "A013", "Luxury Townhouses & Compounds Consultant"),
            ("ahmed_ezzat", "Ahmed Ezzat", "01056789123", "A014", "Delta & Mansoura Luxury Real Estate"),
        ]
        
        all_perms = list(permissions.KEYS)
        agents = [sief] if sief else []
        for uname, dname, phone, code, bio in agent_specs:
            u = UserAccount.query.filter_by(username=uname).first()
            if not u:
                u = UserAccount(
                    account_code=code,
                    username=uname,
                    display_name=dname,
                    contact_info=phone,
                    role="agent",
                    status="active",
                    permissions=all_perms,
                    password_hash=generate_password_hash("Agent@2026!"),
                    must_change_password=False,
                    settings={"language": "ar", "title": bio}
                )
                db.session.add(u)
                db.session.flush()
            else:
                u.account_code = code
                u.display_name = dname
                u.contact_info = phone
                u.permissions = all_perms
                u.password_hash = generate_password_hash("Agent@2026!")
            agents.append(u)
            
        # Update IdCounter for account
        db.session.execute(text("INSERT INTO id_counters (scope, last_value) VALUES ('account', 14) "
                                "ON CONFLICT (scope) DO UPDATE SET last_value = 14"))
        db.session.commit()
        print(f"Registered {len(agents)} active Egyptian agents.")

        # 3. Dedicated Agent WhatsApp Phone Lines
        print("\n--> Setting up WhatsApp Phone Lines...")
        main_line = db.session.get(WhatsAppPhoneNumber, 1)
        if main_line:
            main_line.display_number = "+20 2 2790 0000"
            main_line.default_agent_id = sief.id if sief else admin.id
            main_line.active = True
            
        lines_by_agent = {}
        if main_line and sief:
            lines_by_agent[sief.id] = main_line

        for agent in agents:
            if agent.id == (sief.id if sief else -1):
                continue
            line = WhatsAppPhoneNumber.query.filter_by(agent_id=agent.id).first()
            if not line:
                line = WhatsAppPhoneNumber(
                    phone_number_id=f"LINE_{agent.account_code}",
                    display_number=f"+20 {agent.contact_info[:3]} {agent.contact_info[3:7]} {agent.contact_info[7:]}",
                    agent_id=agent.id,
                    active=True,
                    verified_at=utcnow()
                )
                db.session.add(line)
                db.session.flush()
            lines_by_agent[agent.id] = line
            
        db.session.commit()
        print("Configured company and agent direct WhatsApp lines.")

        # 4. Custom Field Definitions
        print("\n--> Registering Real Estate Custom Fields...")
        custom_fields_data = [
            ("finishing", "مستوى التشطيب", "select", 1, True, ["بدون تشطيب", "نصف تشطيب", "سوبر لوكس", "الترا سوبر لوكس", "مفروش بالكامل"]),
            ("delivery_year", "تاريخ الاستلام", "select", 2, True, ["فوري", "2026", "2027", "2028", "2029"]),
            ("down_payment", "المقدم (%)", "number", 3, False, []),
            ("installments", "سنوات التقسيط", "select", 4, False, ["كاش فقط", "3 سنوات", "5 سنوات", "7 سنوات", "8 سنوات", "10 سنوات"]),
            ("maintenance_fee", "وديعة الصيانة (%)", "number", 5, False, []),
            ("meters", "العدادات", "multiselect", 6, False, ["عداد الميه", "عداد الغاز", "عداد الكهربا", "عداد الكهربا (كودي) او (قديم)"]),
        ]
        for key, label, dtype, pos, req, opts in custom_fields_data:
            fdef = CustomFieldDefinition.query.filter_by(key=key).first()
            if not fdef:
                fdef = CustomFieldDefinition(
                    key=key,
                    label=label,
                    data_type=dtype,
                    position=pos,
                    required=req,
                    options=opts,
                    active=True,
                    scope="AAA"
                )
                db.session.add(fdef)
            else:
                fdef.label = label
                fdef.data_type = dtype
                fdef.options = opts
                fdef.required = req
        db.session.commit()
        print("Registered custom fields (compound, finishing, delivery, payment terms).")

        # 5. Inventories
        print("\n--> Setting up Brokerage Inventories...")
        inv_specs = [
            ("AAB", "كمبوندات القاهرة الجديدة والتجمع", "#1d4ed8", admin.id),
            ("AAC", "الشيخ زايد و 6 أكتوبر", "#059669", admin.id),
            ("AAD", "العاصمة الإدارية - تجاري وإداري", "#7c3aed", admin.id),
            ("AAE", "الساحل الشمالي والجونة", "#0284c7", admin.id),
            ("AAF", "إيجارات مفروشة ديلوكس", "#d97706", admin.id),
            ("AAG", "المنصورة والدلتا الفاخرة", "#dc2626", admin.id),
        ]
        inventories = {}
        for code, name, color, acc_id in inv_specs:
            inv = Inventory.query.filter_by(code=code).first()
            if not inv:
                inv = Inventory(code=code, name=name, color=color, account_id=acc_id, status="active")
                db.session.add(inv)
                db.session.flush()
            inventories[code] = inv
        db.session.commit()
        print(f"Created {len(inventories)} agency inventories.")

        # 6. Central Properties (Rich Egyptian Real Estate Portfolio)
        print("\n--> Generating 25+ High-End Egyptian Properties & Architectural Visuals...")
        raw_properties = [
            {
                "code_seq": 1,
                "title": "فيلا مستقلة فاخرة بحمام سباحة خاص - ميفيدا القاهرة الجديدة",
                "address": "كمبوند ميفيدا - التجمع الخامس - بجوار الجامعة الأمريكية",
                "city": "القاهرة الجديدة",
                "property_type": "فيلا",
                "transaction": "sale",
                "price": Decimal("38500000.00"),
                "bedrooms": 5,
                "bathrooms": 6,
                "area": Decimal("550.00"),
                "floor": "أرضي وأول وروف",
                "furnishing": "semi_furnished",
                "description": "فيلا ستاند ألون مميزة جداً بتصميم عصري راقٍ في قلب ميفيدا إعمار. حديقة واسعة 350م² مع حمام سباحة انفينيتي مجهز بنظام تدفئة. ريسبشن كبير 4 قطع بأرضيات رخام إمبرادور إسباني. جناح نوم رئيسي مع دريسنج رووم وحمام جاكوزي. غرفة مربية بحمام خاص، غرفة سائق، وموقف لسيارتين مغطى. استلام فوري وتقسيط متاح حتى 7 سنوات.",
                "commission_details": "2.5% من المشتري - عمولة الشركة مناصفة مع الوكيل العقاري المسؤول.",
                "internal_notes": "المالك متواجد في القاهرة وجاد جداً في البيع. إمكانية تفاوض بنسبة 3% في حالة الدفع كاش فوري خلال 15 يوماً.",
                "ai_instructions": "ركز على التقسيط على 7 سنوات بدون فوائد مع إمكانية استلام فوري، واذكر أن اشتراك النادي الرياضي مشمول مجاناً.",
                "facebook_urls": ["https://www.facebook.com/estra.properties/posts/102938472910"],
                "custom": {"compound": "Mivida - Emaar", "finishing": "الترا سوبر لوكس", "delivery_year": "فوري", "down_payment": 15, "installments": "7 سنوات", "maintenance_fee": 8},
                "inv_code": "AAB",
                "render_style": "villa",
                "assigned_agent": agents[0] # Sief
            },
            {
                "code_seq": 2,
                "title": "تاون هاوس كورنر بحري - بادية بالم هيلز 6 أكتوبر",
                "address": "كمبوند بادية - وصلة دهشور - 6 أكتوبر",
                "city": "6 أكتوبر",
                "property_type": "تاون هاوس",
                "transaction": "sale",
                "price": Decimal("16800000.00"),
                "bedrooms": 4,
                "bathrooms": 4,
                "area": Decimal("320.00"),
                "floor": "أرضي + أول + روف",
                "furnishing": "unfurnished",
                "description": "تاون هاوس كورنر موقع استثنائي غير مجروح بفيو مفتوح على المساحات الخضراء والبحيرة الصناعية. حديقة خاصة على شكل حرف L بمساحة 140م². روف مجهز بجاكوزي خارجي وبرجولة خشبية. نظام منزل ذكي بالكامل Smart Home. مقدم 10% فقط وتقسيط مريح على 8 سنوات بأقساط متساوية.",
                "commission_details": "2.5% عمولة بيع قياسية.",
                "internal_notes": "الوحدة من أفضل مواقع المرحلة الأولى في بادية، جاهزة للتعاقد الفوري مع المطور.",
                "ai_instructions": "وضح أن نظام التقسيط ممتد لـ 8 سنوات، مع إمكانية دفع أقساط ربع سنوية متساوية دون أي مصاريف إدارية.",
                "facebook_urls": ["https://www.facebook.com/estra.properties/posts/102938472911"],
                "custom": {"compound": "Badya Palm Hills", "finishing": "نصف تشطيب", "delivery_year": "2026", "down_payment": 10, "installments": "8 سنوات", "maintenance_fee": 7},
                "inv_code": "AAC",
                "render_style": "villa",
                "assigned_agent": agents[1] # Karim
            },
            {
                "code_seq": 3,
                "title": "سكاي بنتهاوس بتراس بانورامي - زد إيست التجمع الخامس",
                "address": "كمبوند زد إيست أورا - الدائري الأوسطي - التجمع الخامس",
                "city": "القاهرة الجديدة",
                "property_type": "بنتهاوس",
                "transaction": "sale",
                "price": Decimal("21500000.00"),
                "bedrooms": 4,
                "bathrooms": 5,
                "area": Decimal("340.00"),
                "floor": "الدور الرابع والروف",
                "furnishing": "furnished",
                "description": "بنتهاوس حصري بتصميم المهندس نجيب ساويرس ومجموعة أورا العالمية. تشطيب كامل ألترا سوبر لوكس بالتكييفات وخزائن المطبخ المستوردة. تراس روف بمساحة 90م² مزود بحمام سباحة خاص وإطلالة بانورامية 360 درجة على الكلوب هاوس والحديقة المركزية.",
                "commission_details": "2.5% من المشتري.",
                "internal_notes": "مالك الوحدة مهندس استشاري، التشطيب تم بإشراف هندسي خاص وخامات إيطالية.",
                "ai_instructions": "أكد على أن الوحدة مفروشة بالكامل وجاهزة للسكن الفوري، والمطبخ مجهز بأجهزة Miele الألمانية.",
                "facebook_urls": ["https://www.facebook.com/estra.properties/posts/102938472912"],
                "custom": {"compound": "Zed East - Ora", "finishing": "الترا سوبر لوكس", "delivery_year": "فوري", "down_payment": 20, "installments": "5 سنوات", "maintenance_fee": 8},
                "inv_code": "AAB",
                "render_style": "penthouse",
                "assigned_agent": agents[2] # Nourhan
            },
            {
                "code_seq": 4,
                "title": "دوبلكس أرضي بحديقة خاصة 120م - ماونتن فيو آي سيتي",
                "address": "ماونتن فيو آي سيتي - التجمع الخامس - جولدن سكوير",
                "city": "القاهرة الجديدة",
                "property_type": "دوبلكس",
                "transaction": "sale",
                "price": Decimal("13200000.00"),
                "bedrooms": 3,
                "bathrooms": 3,
                "area": Decimal("280.00"),
                "floor": "أرضي ومنخفض بحديقة",
                "furnishing": "semi_furnished",
                "description": "دوبلكس آي فيلا (iVilla Garden) بتصميم فريد يوفر خصوصية الفيلا المستقلة. مدخل خاص وحديقة مزروعة بالكامل مع نظام ري أوتوماتيكي. ريسبشن مفتوح مع بار أمريكي، 3 غرف نوم من بينها ماستر بحمام خاص وغرفة ملابس. استلام قريب جداً مع تسهيلات في السداد.",
                "commission_details": "2.5% من المشتري.",
                "internal_notes": "العميل الأصلي قام بسداد 60% من قيمة الوحدة بدون أي تأخيرات.",
                "ai_instructions": "أوضح أن الآي فيلا تتميز بمدخل خاص للسيارة وحديقة شاسعة مناسبة للعائلات.",
                "facebook_urls": ["https://www.facebook.com/estra.properties/posts/102938472913"],
                "custom": {"compound": "Mountain View iCity", "finishing": "سوبر لوكس", "delivery_year": "2026", "down_payment": 25, "installments": "5 سنوات", "maintenance_fee": 8},
                "inv_code": "AAB",
                "render_style": "villa",
                "assigned_agent": agents[3] # Omar
            },
            {
                "code_seq": 5,
                "title": "فيلا صف أول على اللاجون مباشرة - فنادير باي الجونة",
                "address": "فنادير باي - الجونة - البحر الأحمر",
                "city": "الجونة",
                "property_type": "فيلا",
                "transaction": "sale",
                "price": Decimal("48000000.00"),
                "bedrooms": 5,
                "bathrooms": 6,
                "area": Decimal("420.00"),
                "floor": "أرضي وأول",
                "furnishing": "furnished",
                "description": "فيلا واجهة مائية استثنائية على مياه اللاجون الصافية في أرقى أحياء الجونة (Fanadir Bay). رصيف مراكب خاص يتسع ليخت 40 قدم. مفروشة ومصممة بأحدث صيحات الديكور النوبي العصري. 5 أجنحة فندقية بحمامات رخامية خاصة، وتراس واسع مظلل مع شواء خارجي ومسبح مدفأ.",
                "commission_details": "2.5% عمولة دولية / محلية.",
                "internal_notes": "المالك أجنبي ويقبل سداد المبلغ بالجنيه المصري أو ما يعادله بالدولار أو اليورو.",
                "ai_instructions": "أبرز ميزة الرصيف الخاص باليخوت والخصوصية الفائقة على اللاجون المباشر.",
                "facebook_urls": ["https://www.facebook.com/estra.properties/posts/102938472914"],
                "custom": {"compound": "Fanadir Bay - El Gouna", "finishing": "مفروش بالكامل", "delivery_year": "فوري", "down_payment": 50, "installments": "كاش فقط", "maintenance_fee": 10},
                "inv_code": "AAE",
                "render_style": "coastal",
                "assigned_agent": agents[6] # Khaled Soliman
            },
            {
                "code_seq": 6,
                "title": "شاليه أرضي بحديقة فيو بحر ولاجون - مراسي بلانكا الساحل الشمالي",
                "address": "قرية مراسي - سيدي عبد الرحمن - الكيلو 129 الساحل الشمالي",
                "city": "الساحل الشمالي",
                "property_type": "شاليه",
                "transaction": "sale",
                "price": Decimal("23500000.00"),
                "bedrooms": 3,
                "bathrooms": 2,
                "area": Decimal("165.00"),
                "floor": "أرضي بحديقة",
                "furnishing": "furnished",
                "description": "شاليه أرضي مميز جداً في بلانكا مراسي إعمار. خطوات من اللاجون الكريستالي والشاطئ الرملي. حديقة خاصة 85م² مزروعة نجيل طبيعي وبيرجولا مظللة. الشاليه مفروش بالكامل بأرقى أثاث كابيتال فرنتشر، ومجهز بجميع الأجهزة الكهربائية وتكييفات إنفرتر.",
                "commission_details": "2.5% عمولة إعمار ريسيل.",
                "internal_notes": "دخل إيجار صيفي مثبت يتجاوز 1.5 مليون جنيه في الموسم (3 أشهر). فرصة استثمارية رائعة.",
                "ai_instructions": "أبرز العائد الاستثماري المرتفع للإيجار في مراسي وميزة القرب المباشر من البحر واللاجون.",
                "facebook_urls": ["https://www.facebook.com/estra.properties/posts/102938472915"],
                "custom": {"compound": "Marassi - Emaar", "finishing": "مفروش بالكامل", "delivery_year": "فوري", "down_payment": 30, "installments": "3 سنوات", "maintenance_fee": 10},
                "inv_code": "AAE",
                "render_style": "coastal",
                "assigned_agent": agents[4] # Dina El-Wakil
            },
            {
                "code_seq": 7,
                "title": "مكتب إداري فاخر بفيو البرج الأيقوني - حي المال والأعمال العاصمة الإدارية",
                "address": "منطقة الأعمال المركزية CBD - أمام البرج الأيقوني مباشرة - العاصمة الإدارية",
                "city": "العاصمة الإدارية",
                "property_type": "إداري",
                "transaction": "sale",
                "price": Decimal("14600000.00"),
                "bedrooms": 0,
                "bathrooms": 2,
                "area": Decimal("135.00"),
                "floor": "الدور الثاني عشر",
                "furnishing": "unfurnished",
                "description": "مقر إداري مرموق داخل برج أيقوني في منطقة CBD العاصمة الإدارية. واجهة زجاجية كاملة كورتن وول تطل مباشرة على البرج الأيقوني والنهر الأخضر. المبنى حاصل على شهادة المباني الخضراء LEED ومجهز بـ 8 مصاعد فائقة السرعة وقاعات اجتماعات تنفيذية مشتركة ونظام أمني ذكي.",
                "commission_details": "2.5% من المشتري.",
                "internal_notes": "المطور يقدم عقد إيجار إلزامي لمدة 5 سنوات بعائد استثماري سنوي 12%.",
                "ai_instructions": "أكد على الإطلالة المباشرة على البرج الأيقوني وعقد الإيجار الإلزامي المضمون للمستثمرين.",
                "facebook_urls": ["https://www.facebook.com/estra.properties/posts/102938472916"],
                "custom": {"compound": "CBD Iconic Towers", "finishing": "تشطيب كامل بالتكييفات", "delivery_year": "2026", "down_payment": 10, "installments": "8 سنوات", "maintenance_fee": 10},
                "inv_code": "AAD",
                "render_style": "commercial",
                "assigned_agent": agents[5] # Tarek El-Kady
            },
            {
                "code_seq": 11,
                "title": "دوبلكس فاخر مفروش للإيجار بفيو نيل ساحر - الزمالك شارع أبو الفدا",
                "address": "شارع أبو الفدا - الزمالك - القاهرة",
                "city": "القاهرة",
                "property_type": "دوبلكس",
                "transaction": "rent",
                "price": Decimal("95000.00"),
                "bedrooms": 3,
                "bathrooms": 3,
                "area": Decimal("270.00"),
                "floor": "الدور الثامن والتاسع",
                "furnishing": "furnished",
                "description": "دوبلكس ألترا لوكس مفروش بالكامل على أعلى مستوى، واجهة نيلية مباشرة لا تحجب. تصميم كلاسيكي حديث مع صالون كبير ومدفأة رخامية وتراس واسع يطل على النيل وجزيرة الزمالك. مطبخ مجهز بالكامل وغرفة خادمة. عمارة راقية بمدخل فندقي وحراسة 24 ساعة ومصعدين.",
                "commission_details": "شهر إيجار عمولة مكتب للمدة التي تزيد عن سنة.",
                "internal_notes": "المستأجر المفضل: سفارات، دبلوماسيون، أو مسؤولو شركات متعددة الجنسيات.",
                "ai_instructions": "أكد على الإطلالة النيلية البانورامية المباشرة والتأمين الفندقي 24 ساعة في أرقى أحياء الزمالك.",
                "facebook_urls": ["https://www.facebook.com/estra.properties/posts/102938472917"],
                "custom": {"compound": "Zamalek Waterfront", "finishing": "مفروش بالكامل", "delivery_year": "فوري", "down_payment": 2, "installments": "كاش فقط", "maintenance_fee": 0},
                "inv_code": "AAF",
                "render_style": "penthouse",
                "assigned_agent": agents[7] # Mariam Hassan
            },
            {
                "code_seq": 12,
                "title": "توين هاوس مودرن بحري - فيليت سوديك التجمع الخامس",
                "address": "كمبوند فيليت سوديك - شارع التسعين الجنوبي - التجمع الخامس",
                "city": "القاهرة الجديدة",
                "property_type": "توين هاوس",
                "transaction": "sale",
                "price": Decimal("27000000.00"),
                "bedrooms": 4,
                "bathrooms": 4,
                "area": Decimal("360.00"),
                "floor": "أرضي وأول وروف",
                "furnishing": "semi_furnished",
                "description": "توين هاوس تحفة معمارية في فيليت سوديك. حديقة خاصة واسعة 160م² مواجهة للشمال البحري. ليفنج رووم منفصل في كل طابق. غرفة ماستر رئيسية خيالية مع تراس كبير على البارك. موقع مميز على بعد خطوات من النادي الاجتماعي والملاعب الرياضية.",
                "commission_details": "2.5% عمولة بيع.",
                "internal_notes": "السعر شامل اشتراك النادي ومصاريف الصيانة المدفوعة بالكامل.",
                "ai_instructions": "أبرز سمعة مطور سوديك وجودة مجتمع فيليت وشمول سعر الوحدة لوديعة الصيانة والنادي.",
                "facebook_urls": ["https://www.facebook.com/estra.properties/posts/102938472918"],
                "custom": {"compound": "Villette - Sodic", "finishing": "نصف تشطيب", "delivery_year": "فوري", "down_payment": 20, "installments": "4 سنوات", "maintenance_fee": 7},
                "inv_code": "AAB",
                "render_style": "villa",
                "assigned_agent": agents[1] # Karim El-Shamy
            },
            {
                "code_seq": 13,
                "title": "شقة سكنية راقية استلام فوري - هايد بارك التجمع الخامس",
                "address": "كمبوند هايد بارك - شارع التسعين - التجمع الخامس",
                "city": "القاهرة الجديدة",
                "property_type": "شقة",
                "transaction": "sale",
                "price": Decimal("9800000.00"),
                "bedrooms": 3,
                "bathrooms": 3,
                "area": Decimal("205.00"),
                "floor": "الدور الثالث",
                "furnishing": "unfurnished",
                "description": "شقة فاخرة بحري صريح تطل على أكبر حديقة مركزية في التجمع (Central Park 140 فدان). تراس رئيسي واسع، 3 غرف نوم كبيرة منها ماستر بحمام ملحق ودريسنج. غرفة مربية بحمام. عمارة مزودة بجراج سفلي ومصعدين ومولد كهرباء للطوارئ.",
                "commission_details": "2.5% من المشتري.",
                "internal_notes": "العميل جاهز للتنازل الفوري في مقر الشركة المالكة بدون أي متأخرات.",
                "ai_instructions": "اذكر الإطلالة المباشرة على الحديقة المركزية الكبرى والتسليم الفوري مع إمكانية المعاينة اليومية.",
                "facebook_urls": ["https://www.facebook.com/estra.properties/posts/102938472919"],
                "custom": {"compound": "Hyde Park", "finishing": "نصف تشطيب", "delivery_year": "فوري", "down_payment": 35, "installments": "3 سنوات", "maintenance_fee": 8},
                "inv_code": "AAB",
                "render_style": "villa",
                "assigned_agent": agents[0] # Sief
            },
            {
                "code_seq": 14,
                "title": "شاليه صف أول فيو بحر وجولف - هاسيندا باي الساحل الشمالي",
                "address": "قرية هاسيندا باي - سيدي عبد الرحمن - الكيلو 124",
                "city": "الساحل الشمالي",
                "property_type": "شاليه",
                "transaction": "sale",
                "price": Decimal("18200000.00"),
                "bedrooms": 3,
                "bathrooms": 3,
                "area": Decimal("210.00"),
                "floor": "الدور الأول بتراس",
                "furnishing": "furnished",
                "description": "شاليه سينيور بروف خاص في أرقى مناطق هاسيندا باي بالم هيلز. إطلالة مزدوجة على ملاعب الجولف العالمية ذات الـ 18 حفرة ومياه البحر المتوسط الفيروزية. مفروش ومجهز بالكامل بالفرش الإيطالي والتكييفات المركزية.",
                "commission_details": "2.5% عمولة ريسيل.",
                "internal_notes": "الشاليه مؤجر مسبقاً لشهر يوليو القادم بـ 600 ألف جنيه، يمكن تحويل العقد للمشتري الجديد.",
                "ai_instructions": "ركز على ميزة الجولف فيو المزدوج وتراس الروف المجهز بالكامل للشواء والاسترخاء.",
                "facebook_urls": ["https://www.facebook.com/estra.properties/posts/102938472920"],
                "custom": {"compound": "Hacienda Bay - Palm Hills", "finishing": "مفروش بالكامل", "delivery_year": "فوري", "down_payment": 40, "installments": "3 سنوات", "maintenance_fee": 9},
                "inv_code": "AAE",
                "render_style": "coastal",
                "assigned_agent": agents[4] # Dina El-Wakil
            },
            {
                "code_seq": 15,
                "title": "شقة ألترا سوبر لوكس بالمنصورة - توريل الجديدة فيو حدائق",
                "address": "حي توريل الجديدة - شارع سعد زغلول الرئيسي - المنصورة",
                "city": "المنصورة",
                "property_type": "شقة",
                "transaction": "sale",
                "price": Decimal("6800000.00"),
                "bedrooms": 3,
                "bathrooms": 3,
                "area": Decimal("230.00"),
                "floor": "الدور السادس",
                "furnishing": "semi_furnished",
                "description": "شقة العمر في أرقى أحياء مدينة المنصورة (توريل الجديدة). برج حديث البناء بمدخل فندقي من الرخام الإيطالي المستورد وأمن وحراسة وكاميرات مراقبة. ريسبشن 4 قطع باركيه زان طبيعي، مطبخ خشمونيوم حديث، عزل كامل للصوت والحرارة. حصة في الأرض وجراج خاص.",
                "commission_details": "2% عمولة بيع.",
                "internal_notes": "المالك أستاذ جامعي ويبيع للسفر للخارج، عقد ملكية مسجل شهر عقاري بدون أي توكيلات.",
                "ai_instructions": "أكد على ندرة الموقع في توريل الجديدة ووجود حصة بالأرض وجراج سيارة خاص مسجل.",
                "facebook_urls": ["https://www.facebook.com/estra.properties/posts/102938472921"],
                "custom": {"compound": "Toriel Luxury Towers", "finishing": "الترا سوبر لوكس", "delivery_year": "فوري", "down_payment": 50, "installments": "سنة واحدة", "maintenance_fee": 5},
                "inv_code": "AAG",
                "render_style": "villa",
                "assigned_agent": agents[10] # Ahmed Ezzat
            },
            {
                "code_seq": 16,
                "title": "مقر تجاري واجهة مباشرة على الشارع الرئيسي - قناة السويس المنصورة",
                "address": "شارع قناة السويس الرئيسي - المنصورة - الدقهلية",
                "city": "المنصورة",
                "property_type": "تجاري",
                "transaction": "sale",
                "price": Decimal("17500000.00"),
                "bedrooms": 0,
                "bathrooms": 2,
                "area": Decimal("220.00"),
                "floor": "أرضي وميزانين",
                "furnishing": "unfurnished",
                "description": "معرض ومقر تجاري استثنائي في أعلى شوارع المنصورة كثافة تجارية وحركة مرورية. واجهة زجاجية عريضة 14 متر على شارع قناة السويس مباشرة. يصلح للبنوك، التوكيلات العالمية، المقرات الإدارية الكبرى، أو المراكز الطبية المتخصصة. عدادات كهرباء تجارية 3 فاز ومصعد داخلي.",
                "commission_details": "2.5% من المشتري.",
                "internal_notes": "معروض للإيجار أيضاً بمبلغ 120,000 جنيه شهرياً في حالة رغبة العميل في الاستئجار.",
                "ai_instructions": "وضح الموقع التجاري الاستراتيجي على شارع قناة السويس والواجهة العريضة البالغة 14 متراً.",
                "facebook_urls": ["https://www.facebook.com/estra.properties/posts/102938472922"],
                "custom": {"compound": "Suez Canal Commercial Center", "finishing": "نصف تشطيب", "delivery_year": "فوري", "down_payment": 40, "installments": "سنتين", "maintenance_fee": 5},
                "inv_code": "AAG",
                "render_style": "commercial",
                "assigned_agent": agents[10] # Ahmed Ezzat
            },
            {
                "code_seq": 17,
                "title": "فيلا مستقلة على ملاعب الجولف - أليجريا سوديك الشيخ زايد",
                "address": "كمبوند أليجريا - بيفرلي هيلز - الشيخ زايد",
                "city": "الشيخ زايد",
                "property_type": "فيلا",
                "transaction": "sale",
                "price": Decimal("34000000.00"),
                "bedrooms": 5,
                "bathrooms": 5,
                "area": Decimal("480.00"),
                "floor": "أرضي وأول وروف",
                "furnishing": "semi_furnished",
                "description": "فيلا منفصلة بتصميم معماري رائع توقيع المهندس جريج نورمان. فيو مباشر لا يحجب على مساحات الجولف الخضراء والبحيرات. حديقة هادئة 380م² بها مسبح خاص ومطبخ شواء خارجي. غرفة مكتب تنفيذية، غرفة سائق، وموقف لـ 3 سيارات.",
                "commission_details": "2.5% عمولة زايد للوساطة.",
                "internal_notes": "الفيلا مستأجرة حالياً وتنتهي فترة الإيجار خلال شهرين. المعاينة بموعد مسبق 24 ساعة.",
                "ai_instructions": "أبرز تميز كمبوند أليجريا كأرقى كمبوند جولف في غرب القاهرة مع إطلالة الفيلا المباشرة.",
                "facebook_urls": ["https://www.facebook.com/estra.properties/posts/102938472923"],
                "custom": {"compound": "Allegria - Sodic", "finishing": "سوبر لوكس", "delivery_year": "فوري", "down_payment": 30, "installments": "3 سنوات", "maintenance_fee": 8},
                "inv_code": "AAC",
                "render_style": "villa",
                "assigned_agent": agents[2] # Nourhan
            },
            {
                "code_seq": 18,
                "title": "شقة سكنية عصرية فيو بحيرة - مدينتي B12 فور سيزونز",
                "address": "مدينة مدينتي - مجموعة 120 - أمام مشروع فور سيزونز الخاص",
                "city": "القاهرة",
                "property_type": "شقة",
                "transaction": "sale",
                "price": Decimal("7200000.00"),
                "bedrooms": 3,
                "bathrooms": 2,
                "area": Decimal("180.00"),
                "floor": "الدور الرابع",
                "furnishing": "unfurnished",
                "description": "شقة نموذج مميز جداً بأحدث مراحل مدينتي B12. إطلالة مفتوحة على الوايد جاردن والبحيرات الصناعية. تشطيب شركة طلعت مصطفى سوبر لوكس فاخر. قريبة جداً من الخدمات والسنترال بارك ومجمع المطاعم والنوادي الرياضية.",
                "commission_details": "2% من المشتري.",
                "internal_notes": "شاملة وديعة الصيانة وموقف السيارة الخاص بالجراج، الأقساط المتبقية صغيرة جداً.",
                "ai_instructions": "أكد على حداثة مرحلة B12 في مدينتي والتشطيب المباشر من مجموعة طلعت مصطفى.",
                "facebook_urls": ["https://www.facebook.com/estra.properties/posts/102938472924"],
                "custom": {"compound": "Madinaty B12", "finishing": "سوبر لوكس", "delivery_year": "فوري", "down_payment": 40, "installments": "3 سنوات", "maintenance_fee": 8},
                "inv_code": "AAB",
                "render_style": "villa",
                "assigned_agent": agents[8] # Mostafa Nour
            },
            {
                "code_seq": 19,
                "title": "شاطئ خاص وفيلا صف أول - سيلفر ساندس نجيب ساويرس رأس الحكمة",
                "address": "سيلفر ساندس أورا - خليج رأس الحكمة - الساحل الشمالي",
                "city": "الساحل الشمالي",
                "property_type": "فيلا",
                "transaction": "sale",
                "price": Decimal("55000000.00"),
                "bedrooms": 6,
                "bathrooms": 7,
                "area": Decimal("580.00"),
                "floor": "أرضي وأول وروف",
                "furnishing": "furnished",
                "description": "قمة الرفاهية في أفضل وأرقى بقاع البحر المتوسط بمنطقة رأس الحكمة العالمية. فيلا صف أول على الرمال البيضاء الناعمة مباشرة مع شاطئ خاص. تشطيبات وتجهيزات فندقية من أورا العالمية. حمام سباحة لا متناهي يمتزج بلون البحر، وجاكوزي، وتراس للاحتفالات الخاصة.",
                "commission_details": "2.5% عمولة حصرية.",
                "internal_notes": "أحد أكثر المشروعات طلباً على المستوى الدولي بعد توقيع شراكة تطوير رأس الحكمة.",
                "ai_instructions": "أكد على الموقع الاستثنائي في رأس الحكمة والشاطئ الخاص والفيو المباشر على البحر المتوسط.",
                "facebook_urls": ["https://www.facebook.com/estra.properties/posts/102938472925"],
                "custom": {"compound": "Silversands - Ora", "finishing": "مفروش بالكامل", "delivery_year": "2026", "down_payment": 20, "installments": "6 سنوات", "maintenance_fee": 10},
                "inv_code": "AAE",
                "render_style": "coastal",
                "assigned_agent": agents[4] # Dina El-Wakil
            },
            {
                "code_seq": 20,
                "title": "محل تجاري براند استثماري - أركان بلازا ستريب مول الشيخ زايد",
                "address": "امتداد أركان بلازا - مدخل الشيخ زايد 2 - محور 26 يوليو",
                "city": "الشيخ زايد",
                "property_type": "تجاري",
                "transaction": "sale",
                "price": Decimal("28500000.00"),
                "bedrooms": 0,
                "bathrooms": 1,
                "area": Decimal("95.00"),
                "floor": "أرضي أوت دور",
                "furnishing": "unfurnished",
                "description": "فرصة استثمارية ذهبية في أرقى وأهم مجمع تجاري وإداري في غرب القاهرة. محل واجهة مباشرة على ممشى المطاعم والمقاهي الرئيسي مع مساحة خارجية مرخصة 45م². مؤجر حالياً لفرانشايز كافيه شهير بعقد 9 سنوات وقيمة إيجارية شهرية 180,000 جنيه بزيادة سنوية 10%.",
                "commission_details": "2.5% من المشتري.",
                "internal_notes": "عائد إيجاري فوري مضمون 8% سنوياً مع التزام المستأجر بتقديم شيكات بنكية لمدة سنتين مقدماً.",
                "ai_instructions": "ركز على أن الوحدة مؤجرة بالفعل لفرانشايز عالمي بعائد إيجاري شهري 180 ألف جنيه.",
                "facebook_urls": ["https://www.facebook.com/estra.properties/posts/102938472926"],
                "custom": {"compound": "Arkan Plaza Strip", "finishing": "تشطيب كامل", "delivery_year": "فوري", "down_payment": 50, "installments": "سنتين", "maintenance_fee": 10},
                "inv_code": "AAC",
                "render_style": "commercial",
                "assigned_agent": agents[5] # Tarek El-Kady
            }
        ]

        created_props = []
        for pdata in raw_properties:
            seq = pdata["code_seq"]
            code = f"A001-AAA-{seq:06d}"
            
            # Ensure PropertyIdReservation
            res = PropertyIdReservation.query.filter_by(code=code).first()
            if not res:
                res = PropertyIdReservation(code=code, kind="central", status="active")
                db.session.add(res)
                
            p = CentralProperty.query.filter_by(code=code).first()
            if not p:
                p = CentralProperty(
                    code=code,
                    status="published",
                    is_incomplete=False,
                    title=pdata["title"],
                    address=pdata["address"],
                    city=pdata["city"],
                    property_type=pdata["property_type"],
                    transaction=pdata["transaction"],
                    price=pdata["price"],
                    currency="EGP",
                    bedrooms=pdata["bedrooms"],
                    bathrooms=pdata["bathrooms"],
                    area=pdata["area"],
                    area_unit="m2",
                    floor=pdata["floor"][:20],
                    furnishing=pdata["furnishing"],
                    availability="available",
                    description=pdata["description"],
                    contact_info="01020889951",
                    commission_details=pdata["commission_details"],
                    internal_notes=pdata["internal_notes"],
                    ai_instructions=pdata["ai_instructions"],
                    ai_enabled=True,
                    facebook_urls=pdata["facebook_urls"],
                    custom=pdata["custom"],
                    created_by_code="A001",
                    published_at=utcnow() - timedelta(days=random.randint(5, 30))
                )
                db.session.add(p)
                db.session.flush()
            else:
                p.title = pdata["title"]
                p.address = pdata["address"]
                p.city = pdata["city"]
                p.property_type = pdata["property_type"]
                p.transaction = pdata["transaction"]
                p.price = pdata["price"]
                p.bedrooms = pdata["bedrooms"]
                p.bathrooms = pdata["bathrooms"]
                p.area = pdata["area"]
                p.floor = pdata["floor"][:20]
                p.furnishing = pdata["furnishing"]
                p.description = pdata["description"]
                p.commission_details = pdata["commission_details"]
                p.internal_notes = pdata["internal_notes"]
                p.ai_instructions = pdata["ai_instructions"]
                p.facebook_urls = pdata["facebook_urls"]
                p.custom = pdata["custom"]
                p.status = "published"
                
            created_props.append((p, pdata))
            
            # Access granted to all agents
            for agent in agents:
                acc = PropertyAccess.query.filter_by(property_id=p.id, account_id=agent.id).first()
                if not acc:
                    acc = PropertyAccess(
                        property_id=p.id,
                        account_id=agent.id,
                        editable_fields=["price", "description", "availability", "contact_info"]
                    )
                    db.session.add(acc)
                    
            # Link into Inventory
            inv = inventories.get(pdata["inv_code"])
            if inv:
                entry_code = f"A001-{inv.code}-{seq:06d}"
                res_e = PropertyIdReservation.query.filter_by(code=entry_code).first()
                if not res_e:
                    db.session.add(PropertyIdReservation(code=entry_code, kind="entry", status="active"))
                entry = InventoryEntry.query.filter_by(inventory_id=inv.id, central_property_id=p.id).first()
                if not entry:
                    entry = InventoryEntry(
                        code=entry_code,
                        inventory_id=inv.id,
                        account_id=admin.id,
                        central_property_id=p.id,
                        notes="وحدة حصرية معروضة في محفظة الشركة الرئيسية",
                        status="active"
                    )
                    db.session.add(entry)
                    
            # Generate 2 to 3 architectural images per property
            has_media = PropertyMedia.query.filter_by(property_id=p.id).count()
            if has_media < 2:
                style = pdata.get("render_style", "villa")
                renderer = render_villa
                if style == "penthouse":
                    renderer = render_penthouse
                elif style == "coastal":
                    renderer = render_coastal
                elif style == "commercial":
                    renderer = render_commercial
                    
                # Photo 1: Exterior / Main View
                save_property_image(p.id, renderer, p.title, p.city, f"{p.area}m2 • {p.price:,.0f} EGP", seq)
                # Photo 2: Architectural CAD Blueprint Floor Plan
                save_property_image(p.id, render_floorplan, f"{p.title} Floor Plan", p.city, f"{p.area}m2 Layout")
                
        # Update prop:AAA counter
        db.session.execute(text("INSERT INTO id_counters (scope, last_value) VALUES ('prop:AAA', 28) "
                                "ON CONFLICT (scope) DO UPDATE SET last_value = GREATEST(id_counters.last_value, 28)"))
        db.session.commit()
        print(f"Successfully populated {len(created_props)} properties with high-res images and inventory links.")

        # 7. Intense WhatsApp Chats & Client Dialogues
        print("\n--> Creating Realistic Egyptian Client Contacts & WhatsApp Chat Dialogues...")
        clients_data = [
            ("201011223344", "د. أحمد زهران", agents[0], created_props[0][0]), # Mivida Villa
            ("201288776655", "م. هاني البدري", agents[1], created_props[1][0]), # Badya Townhouse
            ("201144556677", "أ. شريف القاضي", agents[2], created_props[2][0]), # Zed East Penthouse
            ("201099887766", "د. رانيا المنشاوي", agents[3], created_props[3][0]), # Mountain View Duplex
            ("201233221100", "المستشار طارق سليم", agents[4], created_props[5][0]), # Marassi Chalet
            ("201555667788", "م. عمر الشريف", agents[5], created_props[6][0]), # CBD Iconic Office
            ("201033445566", "د. مروان توفيق", agents[6], created_props[4][0]), # Fanadir Bay Gouna
            ("201122334455", "أ. نيفين غالي", agents[7], created_props[7][0]), # Zamalek Duplex
            ("201266778899", "م. خالد الدسوقي", agents[1], created_props[8][0]), # Villette Sodic
            ("201077889900", "د. سارة فوزي", agents[0], created_props[9][0]), # Hyde Park
            ("201511223344", "م. هيثم عبد العظيم", agents[4], created_props[10][0]), # Hacienda Bay
            ("201155667788", "أ. عصام الجندي", agents[10], created_props[11][0]), # Mansoura Toriel
            ("201299001122", "د. ليلى الشواربي", agents[10], created_props[12][0]), # Mansoura Showroom
            ("201044556677", "م. كريم حجازي", agents[2], created_props[13][0]), # Allegria Zayed
            ("201188990011", "أ. دينا زكي", agents[8], created_props[14][0]), # Madinaty B12
            ("201066778899", "د. مدحت فهمي", agents[4], created_props[15][0]), # Silversands
            ("201211002233", "م. سامح عزب", agents[5], created_props[16][0]), # Arkan Plaza
            ("201199881122", "أ. لمياء بدر", agents[0], created_props[0][0]), # Mivida
            ("201588990011", "د. زياد غانم", agents[1], created_props[1][0]), # Badya
            ("201088774433", "م. أيمن رشوان", agents[3], created_props[3][0]), # Mountain View
        ]

        chat_scenarios = [
            # Scenario 0: Dr. Ahmed Zahran & Sief (Villa Mivida negotiation & site visit)
            [
                ("in", "سلام عليكم يا فندم، كنت بستفسر عن الفيلا المعروضة في ميفيدا التجمع الخامس اللي سعرها 38.5 مليون.. هل السعر ده كاش فقط ولا متاح فيها تقسيط؟"),
                ("out", "وعليكم السلام ورحمة الله وبركاته يا دكتور أحمد! أهلاً بحضرتك مع إسترا العقارية. الفيلا متاحة حالياً بموقع استثنائي في ميفيدا إعمار، وبالنسبة للسداد متاح نظام تقسيط مريح جداً بمقدم 15% وتسهيلات حتى 7 سنوات بأقساط متساوية بدون فوائد."),
                ("in", "ممتاز جداً.. ومساحة الحديقة كام بالظبط؟ وهل حمام السباحة شغال ومجهز بتدفئة؟ لأني محتاج أستلم في أسرع وقت للسكن العائلي."),
                ("out", "مساحة الحديقة الخاصة 350م² نجيل طبيعي وسيستم ري إلكتروني، وحمام السباحة انفينيتي مجهز بسخان كامل وفلاتر حديثة. والفيلا جاهزة للاستلام الفوري بدون أي انتظار."),
                ("out", "هبعت لحضرتك حالياً المخطط الهندسي لتوزيع الغرف والأدوار (Architectural Blueprint) عشان تشوف التقسيمة الداخلية بدقة.", "media"),
                ("in", "ما شاء الله التقسيمة ممتازة جداً والمساحات مستغلة صح.. حابب أحدد موعد للمعاينة على الطبيعة يوم السبت بعد الظهر، هل يناسبكم؟"),
                ("out", "يشرفنا جداً يا دكتور. السبت الساعة 3 بعد الظهر مناسب جداً. هكون في انتظار حضرتك عند البوابة الرئيسية لميفيدا ورقم تصريح الدخول هيتبعت لحضرتك قبلها بساعة."),
                ("in", "تمام يا بشمهندس سيف، متفقين إن شاء الله. شكراً لاهتمامك.")
            ],
            # Scenario 1: Eng. Hany El-Badry & Karim (Badya Townhouse installment & clubhouse)
            [
                ("in", "مساء الخير، شفت إعلانكم على الفيسبوك بخصوص تاون هاوس بادية بالم هيلز 6 أكتوبر: https://www.facebook.com/estra.properties/posts/102938472911 .. هل لسه متاح؟"),
                ("out", "مساء النور يا بشمهندس هاني! أهلاً بحضرتك. نعم الوحدة متاحة وهي من أميز وحدات الكورنر في بادية بفيو مفتوح على اللاجون والحديقة."),
                ("in", "طب بالنسبة لنظام الـ 8 سنين.. المقدم كام بالظبط ومواعيد الاستلام إيه؟"),
                ("out", "المقدم 10% فقط يعني حوالي 1,680,000 جنيه، والباقي بتدفع أقساط ربع سنوية متساوية على 8 سنوات، والاستلام محدد له الربع الأخير من 2026 مع انتهاء أعمال اللاندسكيب."),
                ("out", "هشارك مع حضرتك كروكي موقع الوحدة في الماستر بلان وصور الواجهة الحديثة.", "media"),
                ("in", "حلو أوي.. طب هل اشتراك النادي إجباري مع التعاقد؟"),
                ("out", "اشتراك نادي بالم هيلز بادية مشمول بالفعل ضمن خطة السداد بدون أي مصاريف إضافية، ونقدر نحدد جلسة زووم أو مقابلة في مقرنا بالشيخ زايد لشرح جدول الأقساط بالتفصيل.")
            ],
            # Scenario 2: Sherif El-Kady & Nourhan (Zed East Penthouse luxury furnishing)
            [
                ("in", "أهلاً يا نورهان.. كنت حابب أعرف تفاصيل بنتهاوس زد إيست المعروض بـ 21.5 مليون، هل معروض بالفرش ولا بدون؟"),
                ("out", "أهلاً بك يا أستاذ شريف! البنتهاوس معروض بالفرش الكامل الفاخر ألترا سوبر لوكس، ويشمل التكييفات المركزية وأجهزة المطبخ الإيطالية بالكامل، بالإضافة لمسبح خاص على الروف وتراس بانورامي 360 درجة."),
                ("in", "هل في إمكانية لدفع 40% كاش والباقي على سنتين؟"),
                ("out", "بالتأكيد يا فندم، المالك مرحب جداً بهذا العرض وفي حالة الجدية ممكن نحصل لحضرتك على خصم إضافي 3% من إجمالي القيمة."),
                ("out", "مرفق لحضرتك صور التقسيم المعماري للروف وجناح النوم الرئيسي.", "media"),
                ("in", "عظيم جداً، هراجع الأمر مع المدام وأرجعلك بكرة لتنسيق موعد كتابة العقد الأولي.")
            ],
            # Scenario 3: Dr. Rania & Omar (Mountain View iCity Duplex for kids)
            [
                ("in", "مساء الخير، لو سمحت مهتمة بدوبلكس ماونتن فيو آي سيتي 280م.. هل الحديقة خاصة ومستقلة تماماً عشان الأولاد؟"),
                ("out", "أهلاً بحضرتك يا دكتورة رانيا. أيوة الحديقة مساحتها 120م² ومحاطة بسياج نباتي خاص ومدخل مستقل تماماً عن مدخل العمارة، وأمان جداً للأطفال."),
                ("in", "طب والصيانة السنوية كام تقريباً؟ وميعاد الاستلام؟"),
                ("out", "وديعة الصيانة 8% تدفع لمرة واحدة عند الاستلام، والاستلام خلال سنة واحدة في 2026 مع تشطيب فاخر للواجهات ومداخل الرخام."),
                ("in", "ممتاز، ممكن ننسق معاينة يوم الخميس القادم الساعة 5؟"),
                ("out", "تمام ومثبت عندي في الأجندة، هكون في انتظار حضرتك يوم الخميس بإذن الله.")
            ],
            # Scenario 4: Counselor Tarek Selim & Dina (Marassi Chalet Summer Rental / Buy)
            [
                ("in", "سلام عليكم، أنا مهتم بشاليه مراسي بلانكا كود A001-AAA-000006، هل عليه أي متأخرات لإعمار؟"),
                ("out", "وعليكم السلام يا سيادة المستشار. الشاليه خالص بالكامل لشركة إعمار بدون أي متأخرات، ومسدد وديعة الصيانة ورسوم التنازل جاهزة."),
                ("in", "طب هل متاح تأجيره صيف 2027 لو اشتريته كاستثمار؟"),
                ("out", "بالتأكيد، الشاليه كان مؤجر الصيف اللي فات بمتوسط 18,000 جنيه لليوم الواحد في الموسم، وقسم إدارة الإيجارات عندنا يقدر يديره لحضرتك بالكامل."),
                ("in", "تمام جداً.. ابعتيلي صورة الشيكات المطلوبة وجدول الدفعات.")
            ],
            # Scenario 5: Eng. Omar El-Sherif & Tarek (CBD Iconic Office investment)
            [
                ("in", "مرحبا أستاذ طارق.. شفت تفاصيل المكتب الإداري في CBD العاصمة الإدارية.. هل الإيجار الإلزامي موثق في العقد؟"),
                ("out", "مرحباً يا بشمهندس عمر! نعم، عقد الإيجار الإلزامي موثق وملحق بعقد البيع النهائي مع شركة إدارة دولية بعائد 12% سنوياً لمدة 5 سنوات قابلة للتجديد."),
                ("in", "ده ممتاز جداً.. المتر واقف بكام في الدور الـ 12؟"),
                ("out", "سعر المتر حوالي 108,000 جنيه بمقدم 10% وتقسيط على 8 سنوات، ويعتبر من أفضل الأسعار التنافسية أمام البرج الأيقوني مباشرة."),
                ("out", "مرفق لحضرتك المخطط الداخلي لتوزيع المكاتب التنفيذية وقاعات الاجتماعات.", "media"),
                ("in", "جميل، هحجز موعد بكرة في مقر الشركة لمراجعة بنود العقد.")
            ],
        ]

        # Add link preview cache for Facebook posts
        fb_urls = [
            "https://www.facebook.com/estra.properties/posts/102938472910",
            "https://www.facebook.com/estra.properties/posts/102938472911",
            "https://www.facebook.com/estra.properties/posts/102938472912",
        ]
        for fbu in fb_urls:
            uhash = hashlib.sha256(fbu.encode("utf-8")).hexdigest()
            lpc = db.session.get(LinkPreviewCache, uhash)
            if not lpc:
                lpc = LinkPreviewCache(
                    url_hash=uhash,
                    url=fbu,
                    state="ready",
                    domain="facebook.com",
                    title="فيلا فاخرة للبيع في القاهرة الجديدة - إسترا العقارية",
                    description="استلام فوري وتقسيط حتى 7 سنوات في أميز كمبوندات التجمع الخامس والشيخ زايد",
                    image_mime="image/jpeg",
                    property_codes=["A001-AAA-000001", "A001-AAA-000002"]
                )
                db.session.add(lpc)

        db.session.commit()

        # Seed conversations and messages
        created_conversations = []
        for i, (phone, cname, agent, prop) in enumerate(clients_data):
            contact = ClientContact.query.filter_by(phone=phone).first()
            if not contact:
                contact = ClientContact(phone=phone, name=cname, created_at=utcnow() - timedelta(days=random.randint(10, 45)))
                db.session.add(contact)
                db.session.flush()
                
            line = lines_by_agent.get(agent.id) or main_line
            conv = Conversation.query.filter_by(contact_id=contact.id, number_id=line.id).first()
            if not conv:
                conv = Conversation(
                    contact_id=contact.id,
                    number_id=line.id,
                    assigned_account_id=agent.id,
                    unread_count=random.choice([0, 0, 0, 1, 2]),
                    created_at=contact.created_at
                )
                db.session.add(conv)
                db.session.flush()
                
                db.session.add(ConversationAssignment(
                    conversation_id=conv.id,
                    account_id=agent.id,
                    assigned_by_code=admin.account_code,
                    created_at=conv.created_at
                ))
                
                db.session.add(Lead(
                    contact_id=contact.id,
                    conversation_id=conv.id,
                    source=random.choice(["whatsapp", "facebook", "website", "referral"]),
                    source_url=f"https://www.facebook.com/estra.properties/posts/1029384729{i%10}",
                    property_id=prop.id,
                    status="new",
                    created_at=conv.created_at
                ))
                
            created_conversations.append((conv, contact, agent, prop))
            
            # Select scenario dialog
            scenario = chat_scenarios[i % len(chat_scenarios)]
            start_time = utcnow() - timedelta(days=random.randint(1, 14), hours=random.randint(2, 8))
            current_time = start_time
            
            for m_dir, m_body, *extras in scenario:
                current_time += timedelta(minutes=random.randint(5, 45))
                mtype = "text"
                has_media = bool(extras and extras[0] == "media")
                if has_media:
                    mtype = "image"
                    
                msg = Message(
                    conversation_id=conv.id,
                    direction=m_dir,
                    provider_message_id=f"wamid_{uuid.uuid4().hex[:24]}",
                    msg_type=mtype,
                    body=m_body,
                    sender_phone=phone if m_dir == "in" else line.display_number,
                    recipient_phone=line.display_number if m_dir == "in" else phone,
                    timestamp=current_time,
                    status="delivered" if m_dir == "out" else "received",
                    sent_by_code=agent.account_code if m_dir == "out" else None,
                    source="manual"
                )
                db.session.add(msg)
                db.session.flush()
                
                if has_media:
                    save_chat_image(msg.id, render_floorplan, f"{prop.title} Layout", prop.city, f"{prop.area}m2")
                    
                conv.last_message_at = current_time
                if m_dir == "in":
                    conv.last_inbound_at = current_time
                    
            # Create AI Response Decision for 6 active conversations
            if i < 6:
                first_in_msg = Message.query.filter_by(conversation_id=conv.id, direction="in").first()
                if first_in_msg:
                    run = AIProcessingRun.query.filter_by(message_id=first_in_msg.id).first()
                    if not run:
                        run = AIProcessingRun(
                            message_id=first_in_msg.id,
                            status="done",
                            model="gemini-1.5-flash",
                            finished_at=first_in_msg.timestamp + timedelta(seconds=12)
                        )
                        db.session.add(run)
                        db.session.flush()
                        
                    dec = AIResponseDecision.query.filter_by(run_id=run.id).first()
                    if not dec:
                        ai_reply = f"أهلاً بحضرتك يا فندم! الوحدة في {prop.title[:35]} متاحة حالياً بمساحة {prop.area}م² وسعر {prop.price:,.0f} جنيه. نظام السداد متاح بمقدم يبدأ من {prop.custom.get('down_payment', 15)}% وتقسيط حتى {prop.custom.get('installments', '7 سنوات')}. يسعدنا ترتيب موعد لمعاينة الوحدة على الطبيعة، هل يناسب حضرتك هذا الأسبوع؟"
                        dec = AIResponseDecision(
                            run_id=run.id,
                            conversation_id=conv.id,
                            decision=random.choice(["approval", "approval", "auto_send", "escalate"]),
                            reason="استفسار رسمي عن مواعيد المعاينة وتفاصيل التقسيط",
                            explanation="العميل يبدي اهتماماً كبيراً بالوحدة ويستفسر عن نسبة المقدم والاستلام الفوري.",
                            classification="property_inquiry",
                            language="ar",
                            mode="approval",
                            suggested_reply=ai_reply,
                            property_codes=[prop.code],
                            requirements={"bedrooms": prop.bedrooms, "compound": prop.custom.get("compound", ""), "city": prop.city, "max_price": float(prop.price)},
                            status="pending"
                        )
                        db.session.add(dec)

        db.session.commit()
        print(f"Generated {len(created_conversations)} WhatsApp conversations with multi-turn dialogues and AI review suggestions.")

        # 8. Tasks & Checklists
        print("\n--> Creating Real Estate Operational Tasks...")
        tasks_data = [
            (agents[0], "معاينة فيلا ميفيدا مع د. أحمد زهران", "تنسيق تصريح الدخول ومرافقة العميل لمعاينة الفيلا والمسبح ومطابقة المواصفات.", created_props[0][0].code, "high", date.today() + timedelta(days=1), [
                {"text": "تأكيد الموعد هاتفياً مع العميل", "done": True},
                {"text": "إصدار تصريح دخول البوابة من أمن إعمار", "done": True},
                {"text": "طباعة جدول الأقساط والمخطط المعماري", "done": False},
                {"text": "المعاينة ومتابعة انطباع العميل بعد الجولة", "done": False}
            ]),
            (agents[1], "متابعة شيكات التعاقد لتاون هاوس بادية كود A001-AAA-000002", "استلام شيكات الدفعة المقدمة 10% من م. هاني البدري وتوريدها لحساب المطور.", created_props[1][0].code, "high", date.today() + timedelta(days=2), [
                {"text": "مراجعة صياغة الشيكات البنكية ومطابقة الأرقام", "done": True},
                {"text": "تسليم إيصال الاستلام للعميل", "done": True},
                {"text": "تسجيل المعاملة في قسم الحسابات", "done": False}
            ]),
            (agents[2], "جلسة توقيع عقد بنتهاوس زد إيست أورا", "التنسيق بين المشتري والمالك لإنهاء التنازل الرسمي في مقر شركة أورا.", created_props[2][0].code, "normal", date.today() + timedelta(days=3), [
                {"text": "مراجعة براءة الذمة ومخالصة الصيانة", "done": True},
                {"text": "تجهيز أصول التوكيلات والبطاقات الشخصية", "done": False},
                {"text": "تأكيد موعد الشهر العقاري", "done": False}
            ]),
            (agents[4], "معاينة واستلام مفاتيح شاليه مراسي بلانكا", "استلام الشاليه من فريق الصيانة بعد إنهاء الدهانات وتجهيزه للموسم الصيفي.", created_props[5][0].code, "normal", date.today() + timedelta(days=5), [
                {"text": "فحص أجهزة التكييف والإنارة", "done": True},
                {"text": "مراجعة نظافة المسبح والحديقة", "done": True},
                {"text": "تسليم نسخة المفاتيح لإدارة الإيجارات", "done": False}
            ]),
            (agents[5], "إرسال كراسة شروط مقر CBD الإداري لشركة الدلتا للاستثمار", "إعداد العرض الفني والمالي المتكامل لمقر الشركة في العاصمة الإدارية.", created_props[6][0].code, "high", date.today(), [
                {"text": "تجهيز دراسة الجدوى والعائد الإيجاري الإلزامي 12%", "done": True},
                {"text": "إرسال العرض عبر البريد الإلكتروني والواتساب", "done": True},
                {"text": "الاتصال بالمدير التنفيذي لمناقشة التفاصيل", "done": False}
            ]),
            (agents[10], "تحديث أسعار شقق توريل بالمنصورة للربع الأخير", "حصر التغيرات السعرية في منطقة توريل والمشاية وتحديث قاعدة بيانات الشركة.", created_props[11][0].code, "low", date.today() + timedelta(days=7), [
                {"text": "مراجعة مبيعات الشهر السابق في الدقهلية", "done": False},
                {"text": "تعديل أسعار المتر في السيستم", "done": False}
            ]),
        ]

        for tagent, ttitle, tdesc, pcode, tpriority, tdue, chk in tasks_data:
            t = Task(
                account_id=tagent.id,
                creator_code=admin.account_code,
                title=ttitle,
                description=tdesc,
                property_code=pcode,
                priority=tpriority,
                due_date=tdue,
                status="open",
                checklist=chk,
                shared_with=[admin.account_code, tagent.account_code]
            )
            db.session.add(t)
        db.session.commit()
        print(f"Created {len(tasks_data)} real estate operational tasks with checklists.")

        # 9. Company Announcements
        print("\n--> Posting Company Announcements...")
        announcements_data = [
            ("تحديث نظام العمولات والحوافز للربع الأخير 2026", "السادة فريق المبيعات المحترمون، يسر الإدارة الإعلان عن رفع نسبة عمولة الوكيل المباشر إلى 60% على مشروعات الساحل الشمالي ورأس الحكمة والعاصمة الإدارية حتى نهاية العام الجاري. نتمنى للجميع التوفيق وتحقيق المستهدفات البيعية.", "all"),
            ("طرح مرحلة جديدة في كمبوند بادية بالم هيلز - شروط حصرية", "تم فتح باب الحجز لمرحلة التاون هاوس الجديدة في بادية 6 أكتوبر بمقدم 10% وتقسيط حتى 8 سنوات. يرجى التواصل مع العملاء المهتمين وترتيب زيارات الـ Sales Center.", "all"),
            ("تحديث سياسات المعاينات الميدانية وإصدار تصاريح الدخول", "يرجى من جميع الزملاء تقديم طلبات تصاريح الدخول لكمبوندات إعمار وسوديك وبالم هيلز قبل موعد المعاينة بـ 24 ساعة لضمان استخراج التصاريح الإلكترونية في الوقت المناسب دون أي تأخير للعملاء.", "all"),
        ]

        for atitle, abody, aaud in announcements_data:
            ann = Announcement(
                author_code=admin.account_code,
                title=atitle,
                body=abody,
                audience=aaud,
                status="sent",
                created_at=utcnow() - timedelta(days=random.randint(2, 10))
            )
            db.session.add(ann)
            db.session.flush()
            for agent in agents:
                rec = AnnouncementRecipient(
                    announcement_id=ann.id,
                    account_id=agent.id,
                    read_at=utcnow() - timedelta(hours=random.randint(1, 20)) if random.random() > 0.3 else None
                )
                db.session.add(rec)
        db.session.commit()
        print("Company announcements posted to all active agents.")

        # 10. Activity Events
        print("\n--> Generating Timeline Activity Events...")
        for p, _ in created_props[:8]:
            db.session.add(ActivityEvent(
                account_id=admin.id,
                type="property.created",
                description=f"تم نشر عقار جديد: {p.title}",
                link=f"#workspace/{p.code}",
                property_code=p.code,
                created_at=p.published_at or utcnow()
            ))
            
        for conv, contact, agent, prop in created_conversations[:12]:
            db.session.add(ActivityEvent(
                account_id=agent.id,
                type="whatsapp.message",
                description=f"محادثة جديدة مع {contact.label} بخصوص {prop.title[:30]}",
                link=f"#whatsapp/{conv.id}",
                property_code=prop.code,
                created_at=conv.last_message_at or utcnow()
            ))
            
        db.session.commit()
        print("Timeline activity events generated.")

        print("\n==================================================")
        print(" Database successfully filled with intense data!   ")
        print("==================================================")

if __name__ == "__main__":
    run()
