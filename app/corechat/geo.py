"""CoreChat Geographic Semantic Intelligence & Egyptian Location Hierarchy.

Strict hierarchy:
  Country (مصر / Egypt)
    └── Governorate (المحافظة)
          └── City (المدينة / المركز)
                └── District / Neighborhood (الحي / المنطقة)
                      └── Address (العنوان التفصيلي)

Guarantees:
- Governorates and cities are NEVER flattened into interchangeable synonyms.
- "Dakahlia" is recognized as a governorate.
- "Mansoura", "Talkha", "Mit Ghamr" are recognized as cities inside Dakahlia.
- Governorate-level queries evaluate governorate data.
- City-level queries evaluate city-level data.
- Structured controlled normalization layer maps legacy unstructured addresses.
"""
from __future__ import annotations
import re
from typing import Dict, List, Optional, Set, Tuple


def norm_ar(s: str) -> str:
    """Normalize Arabic text for resilient location matching."""
    s = str(s or "").strip().lower()
    s = re.sub(r"[\u064b-\u065f\u0640]", "", s)
    s = s.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
    s = s.replace("ة", "ه").replace("ى", "ي")
    s = re.sub(r"\s+", " ", s)
    return s


# All 27 Egyptian Governorates (Canonical English Name -> {ar_canonical, aliases})
EGYPTIAN_GOVERNORATES: Dict[str, Dict[str, any]] = {
    "Alexandria": {
        "ar": "الإسكندرية",
        "aliases": ["الاسكندرية", "الإسكندرية", "الاسكندريه", "alexandria", "alex"],
    },
    "Assiut": {
        "ar": "أسيوط",
        "aliases": ["اسيوط", "أسيوط", "assiut", "asyut"],
    },
    "Aswan": {
        "ar": "أسوان",
        "aliases": ["اسوان", "أسوان", "aswan"],
    },
    "Behera": {
        "ar": "البحيرة",
        "aliases": ["البحيرة", "البحيره", "بحيرة", "بحيره", "behera", "beheira"],
    },
    "Beni Suef": {
        "ar": "بني سويف",
        "aliases": ["بني سويف", "بنى سويف", "beni suef", "beni souef"],
    },
    "Cairo": {
        "ar": "القاهرة",
        "aliases": ["القاهرة", "القاهره", "قاهرة", "قاهره", "cairo"],
    },
    "Dakahlia": {
        "ar": "الدقهلية",
        "aliases": ["الدقهلية", "الدقهليه", "دقهلية", "دقهليه", "دقلهليه", "الدقلهليه", "dakahlia", "dakahlya"],
    },
    "Damietta": {
        "ar": "دمياط",
        "aliases": ["دمياط", "damietta"],
    },
    "Fayoum": {
        "ar": "الفيوم",
        "aliases": ["الفيوم", "فيوم", "fayoum", "faiyum"],
    },
    "Gharbia": {
        "ar": "الغربية",
        "aliases": ["الغربية", "الغربيه", "غربية", "غربه", "gharbia", "gharbeya"],
    },
    "Giza": {
        "ar": "الجيزة",
        "aliases": ["الجيزة", "الجيزه", "جيزة", "جيزه", "giza"],
    },
    "Ismailia": {
        "ar": "الإسماعيلية",
        "aliases": ["الاسماعيلية", "الإسماعيلية", "الاسماعيليه", "ismailia"],
    },
    "Kafr El-Shikh": {
        "ar": "كفر الشيخ",
        "aliases": ["كفر الشيخ", "kafr el shikh", "kafr el sheikh"],
    },
    "Kalyoubia": {
        "ar": "القليوبية",
        "aliases": ["القليوبية", "القليوبيه", "قليوبية", "قليوبيه", "kalyoubia", "qalyubia"],
    },
    "Luxor": {
        "ar": "الأقصر",
        "aliases": ["الاقصر", "الأقصر", "luxor"],
    },
    "Matrouh": {
        "ar": "مطروح",
        "aliases": ["مطروح", "مرسى مطروح", "matrouh", "marsa matrouh"],
    },
    "Menia": {
        "ar": "المنيا",
        "aliases": ["المنيا", "منيا", "menia", "minya"],
    },
    "Menoufia": {
        "ar": "المنوفية",
        "aliases": ["المنوفية", "المنوفيه", "منوفية", "منوفيه", "menoufia", "monufia"],
    },
    "New Valley": {
        "ar": "الوادي الجديد",
        "aliases": ["الوادي الجديد", "الوادى الجديد", "new valley"],
    },
    "North Sinai": {
        "ar": "شمال سيناء",
        "aliases": ["شمال سيناء", "north sinai"],
    },
    "Port Said": {
        "ar": "بورسعيد",
        "aliases": ["بورسعيد", "بور سعيد", "port said"],
    },
    "Qena": {
        "ar": "قنا",
        "aliases": ["قنا", "qena"],
    },
    "Red Sea": {
        "ar": "البحر الأحمر",
        "aliases": ["البحر الاحمر", "البحر الأحمر", "red sea"],
    },
    "Sharkia": {
        "ar": "الشرقية",
        "aliases": ["الشرقية", "الشرقيه", "شرقية", "شرقيه", "sharkia", "sharqia"],
    },
    "South Sinai": {
        "ar": "جنوب سيناء",
        "aliases": ["جنوب سيناء", "south sinai"],
    },
    "Suez": {
        "ar": "السويس",
        "aliases": ["السويس", "سويس", "suez"],
    },
    "Suhag": {
        "ar": "سوهاج",
        "aliases": ["سوهاج", "suhag", "sohag"],
    },
}

# Mapping of Cities & Districts to their Parent Governorate
# Key: canonical City/District Name -> (Governorate, Level: "city" | "district", Aliases)
EGYPTIAN_LOCALITIES: Dict[str, Tuple[str, str, List[str]]] = {
    # Dakahlia Cities
    "Mansoura": ("Dakahlia", "city", ["المنصورة", "المنصوره", "منصورة", "منصوره", "mansoura", "el mansoura", "el mansora", "el mansora 1", "e mansora 2", "qism el-mansoura", "قسم اول المنصورة", "قسم ثان المنصورة", "قسم المنصورة", "مركز المنصورة"]),
    "Talkha": ("Dakahlia", "city", ["طلخا", "talkha", "مركز طلخا", "مدينة طلخا"]),
    "Mit Ghamr": ("Dakahlia", "city", ["ميت غمر", "mit ghamr"]),
    "Gamasa": ("Dakahlia", "city", ["جمصة", "جمصه", "gamasa"]),
    "Bilqas": ("Dakahlia", "city", ["بلقاس", "bilqas", "belqas"]),
    "Senbelawein": ("Dakahlia", "city", ["السنبلاوين", "سنبلاوين", "senbelawein"]),
    "Sherbin": ("Dakahlia", "city", ["شربين", "sherbin"]),
    "Dikirnis": ("Dakahlia", "city", ["دكرنس", "dikirnis"]),
    "Aga": ("Dakahlia", "city", ["أجا", "اجا", "aga"]),
    "Minyat El Nasr": ("Dakahlia", "city", ["منية النصر", "minyat el nasr"]),
    "Nabaroh": ("Dakahlia", "city", ["نبروه", "نبرو", "nabaroh", "nebro"]),

    # Cairo Districts & Localities
    "New Cairo": ("Cairo", "district", ["التجمع الخامس", "التجمع الاول", "التجمع الثالث", "التجمع", "القاهرة الجديدة", "القاهره الجديده", "new cairo", "fifth settlement", "tagamoa"]),
    "Nasr City": ("Cairo", "district", ["مدينة نصر", "مدينه نصر", "nasr city"]),
    "Heliopolis": ("Cairo", "district", ["مصر الجديدة", "مصر الجديده", "heliopolis", "korba"]),
    "Maadi": ("Cairo", "district", ["المعادي", "المعادى", "maadi"]),
    "El Shorouk": ("Cairo", "city", ["الشروق", "el shorouk", "shorouk"]),
    "Madinaty": ("Cairo", "district", ["مدينتي", "مدينتى", "madinaty"]),
    "Al Rehab": ("Cairo", "district", ["الرحاب", "rehab", "al rehab"]),
    "New Administrative Capital": ("Cairo", "city", ["العاصمة الإدارية", "العاصمه الاداريه", "العاصمة الادارية", "new capital", "new administrative capital"]),
    "Mokattam": ("Cairo", "district", ["المقطم", "mokattam"]),
    "Helwan": ("Cairo", "district", ["حلوان", "helwan"]),
    "Zamalek": ("Cairo", "district", ["الزمالك", "zamalek"]),
    "Downtown Cairo": ("Cairo", "district", ["وسط البلد", "downtown"]),
    "Shubra": ("Cairo", "district", ["شبرا", "shubra"]),
    "Badr City": ("Cairo", "city", ["مدينة بدر", "مدينه بدر", "بدر", "badr"]),

    # Giza Cities & Districts
    "Sheikh Zayed": ("Giza", "city", ["الشيخ زايد", "زايد", "sheikh zayed", "zayed"]),
    "6th of October": ("Giza", "city", ["6 أكتوبر", "6 اكتوبر", "السادس من اكتوبر", "أكتوبر", "اكتوبر", "october", "6th of october"]),
    "Hadayek Al Ahram": ("Giza", "district", ["حدائق الأهرام", "حدائق الاهرام", "hadayek al ahram"]),
    "Hadayek October": ("Giza", "district", ["حدائق أكتوبر", "حدائق اكتوبر", "hadayek october"]),
    "Mohandessin": ("Giza", "district", ["المهندسين", "mohandessin"]),
    "Dokki": ("Giza", "district", ["الدقي", "الدقى", "dokki"]),
    "Agouza": ("Giza", "district", ["العجوزة", "العجوزه", "agouza"]),
    "Haram": ("Giza", "district", ["الهرم", "haram"]),
    "Faisal": ("Giza", "district", ["فيصل", "faisal"]),
    "Imbaba": ("Giza", "district", ["إمبابة", "امبابة", "imbaba"]),

    # Alexandria Districts
    "Smouha": ("Alexandria", "district", ["سموحة", "سموحه", "smouha"]),
    "Miami": ("Alexandria", "district", ["ميامي", "ميامى", "miami"]),
    "Sidi Bishr": ("Alexandria", "district", ["سيدي بشر", "سيدى بشر", "sidi bishr"]),
    "Montaza": ("Alexandria", "district", ["المنتزه", "المنتزة", "montaza"]),
    "Agami": ("Alexandria", "district", ["العجمي", "العجمى", "agami"]),
    "Borg El Arab": ("Alexandria", "city", ["برج العرب", "borg el arab"]),
    "Stanley": ("Alexandria", "district", ["ستانلي", "stanley"]),
    "Glim": ("Alexandria", "district", ["جليم", "glim"]),
    "San Stefano": ("Alexandria", "district", ["سان ستيفانو", "san stefano"]),
    "Roushdy": ("Alexandria", "district", ["رشدي", "roushdy"]),

    # Gharbia Cities
    "Tanta": ("Gharbia", "city", ["طنطا", "tanta"]),
    "El Mahalla": ("Gharbia", "city", ["المحلة الكبرى", "المحله الكبري", "المحلة", "mahalla", "el mahalla"]),
    "Kafr El Zayat": ("Gharbia", "city", ["كفر الزيات", "kafr el zayat"]),
    "Zifta": ("Gharbia", "city", ["زفتى", "zifta"]),
    "Samanoud": ("Gharbia", "city", ["سمنود", "samanoud"]),

    # Sharkia Cities
    "Zagazig": ("Sharkia", "city", ["الزقازيق", "zagazig"]),
    "10th of Ramadan": ("Sharkia", "city", ["العاشر من رمضان", "10th of ramadan"]),
    "Belbeis": ("Sharkia", "city", ["بلبيس", "belbeis"]),
    "Minya El Qamh": ("Sharkia", "city", ["منيا القمح", "minya el qamh"]),
    "Faqous": ("Sharkia", "city", ["فاقوس", "faqous"]),

    # Kalyoubia Cities
    "Banha": ("Kalyoubia", "city", ["بنها", "banha"]),
    "Obour": ("Kalyoubia", "city", ["العبور", "obour"]),
    "Shubra El Kheima": ("Kalyoubia", "city", ["شبرا الخيمة", "شبرا الخيمه", "shubra el kheima"]),
    "Qalyub": ("Kalyoubia", "city", ["قليوب", "qalyub"]),

    # Menoufia Cities
    "Shebin El Kom": ("Menoufia", "city", ["شبين الكوم", "shebin el kom"]),
    "Sadat City": ("Menoufia", "city", ["مدينة السادات", "السادات", "sadat city"]),
    "Menouf": ("Menoufia", "city", ["منوف", "menouf"]),
    "Ashmoun": ("Menoufia", "city", ["أشمون", "اشمون", "ashmoun"]),

    # Behera Cities
    "Damanhour": ("Behera", "city", ["دمنهور", "damanhour"]),
    "Kafr El Dawwar": ("Behera", "city", ["كفر الدوار", "kafr el dawwar"]),
    "Rashid": ("Behera", "city", ["رشيد", "rosetta", "rashid"]),

    # Damietta Cities
    "New Damietta": ("Damietta", "city", ["دمياط الجديدة", "دمياط الجديده", "new damietta"]),
    "Ras El Bar": ("Damietta", "city", ["رأس البر", "راس البر", "ras el bar"]),
    "Damietta City": ("Damietta", "city", ["مدينة دمياط", "دمياط القديمة"]),

    # Matrouh & Coast
    "North Coast": ("Matrouh", "district", ["الساحل الشمالي", "الساحل الشمالى", "الساحل", "north coast", "sahel"]),
    "New Alamein": ("Matrouh", "city", ["العلمين الجديدة", "العلمين الجديده", "new alamein"]),
    "Alamein": ("Matrouh", "city", ["العلمين", "alamein"]),
    "Marsa Matrouh City": ("Matrouh", "city", ["مرسى مطروح", "مرسي مطروح"]),
    "Sidi Abdel Rahman": ("Matrouh", "district", ["سيدي عبد الرحمن", "سيدى عبد الرحمن", "sidi abdel rahman"]),
    "Ras El Hekma": ("Matrouh", "district", ["رأس الحكمة", "راس الحكمه", "ras el hekma"]),

    # Red Sea Cities
    "Hurghada": ("Red Sea", "city", ["الغردقة", "الغردقه", "hurghada"]),
    "El Gouna": ("Red Sea", "city", ["الجونة", "الجونه", "el gouna", "gouna"]),
    "Sahl Hasheesh": ("Red Sea", "district", ["سهل حشيش", "sahl hasheesh"]),
    "Marsa Alam": ("Red Sea", "city", ["مرسى علم", "marsa alam"]),

    # South Sinai Cities
    "Sharm El Sheikh": ("South Sinai", "city", ["شرم الشيخ", "sharm el sheikh"]),
    "Dahab": ("South Sinai", "city", ["دهب", "dahab"]),
    "Ras Sudr": ("South Sinai", "city", ["رأس سدر", "راس سدر", "ras sudr"]),

    # Suez & Canal
    "Ain Sokhna": ("Suez", "city", ["العين السخنة", "العين السخنه", "السخنة", "ain sokhna", "sokhna"]),
    "Ismailia City": ("Ismailia", "city", ["مدينة الإسماعيلية", "مدينة الاسماعيلية"]),
    "Port Fouad": ("Port Said", "city", ["بورفؤاد", "بور فؤاد", "port fouad"]),
}


def is_governorate(name: str) -> bool:
    """Check if the provided name refers to an Egyptian governorate."""
    norm = norm_ar(name)
    for gov, data in EGYPTIAN_GOVERNORATES.items():
        if norm == norm_ar(gov) or norm == norm_ar(data["ar"]):
            return True
        for a in data["aliases"]:
            if norm == norm_ar(a):
                return True
    return False


def is_city(name: str) -> bool:
    """Check if the provided name refers to a city or locality below governorate level."""
    norm = norm_ar(name)
    for loc, (_, _, aliases) in EGYPTIAN_LOCALITIES.items():
        if norm == norm_ar(loc):
            return True
        for a in aliases:
            if norm == norm_ar(a):
                return True
    return False


def get_canonical_governorate(name: str) -> Optional[str]:
    """Resolve an alias or Arabic name to the canonical English governorate name."""
    norm = norm_ar(name)
    for gov, data in EGYPTIAN_GOVERNORATES.items():
        if norm == norm_ar(gov) or norm == norm_ar(data["ar"]):
            return gov
        for a in data["aliases"]:
            if norm == norm_ar(a):
                return gov
    return None


def get_canonical_locality(name: str) -> Optional[Tuple[str, str, str]]:
    """Resolve a city/district alias to (canonical_locality_name, parent_governorate, level)."""
    norm = norm_ar(name)
    for loc, (parent_gov, level, aliases) in EGYPTIAN_LOCALITIES.items():
        if norm == norm_ar(loc):
            return loc, parent_gov, level
        for a in aliases:
            if norm == norm_ar(a):
                return loc, parent_gov, level
    return None


def get_governorate_for_locality(name: str) -> Optional[str]:
    """Get the parent governorate for a city or district."""
    resolved = get_canonical_locality(name)
    return resolved[1] if resolved else None


def get_localities_for_governorate(gov_name: str, level: Optional[str] = None) -> List[str]:
    """Return all known cities/districts within a governorate."""
    canon_gov = get_canonical_governorate(gov_name) or gov_name
    results = []
    for loc, (parent_gov, loc_level, _) in EGYPTIAN_LOCALITIES.items():
        if parent_gov.lower() == canon_gov.lower():
            if level is None or loc_level == level:
                results.append(loc)
    return results


def resolve_property_governorate(city_val: str, address_val: str = "") -> Optional[str]:
    """Controlled normalization resolving governorate from property records.

    Hierarchical Resolution Order:
    1. If `city` matches a known governorate (CRM convention stores governorate in city), use it.
    2. If `city` matches a known city/locality, lookup its parent governorate.
    3. If `address` contains a known governorate, use it.
    4. If `address` contains a known city/locality, lookup its parent governorate.
    5. Returns None if unnormalized or unrecognized.
    """
    city_norm = norm_ar(city_val)
    addr_norm = norm_ar(address_val)

    # 1. City is governorate
    gov = get_canonical_governorate(city_val)
    if gov:
        return gov

    # 2. City is locality
    loc_res = get_canonical_locality(city_val)
    if loc_res:
        return loc_res[1]

    # 3. Address contains governorate
    for g, data in EGYPTIAN_GOVERNORATES.items():
        for a in data["aliases"]:
            pattern = r"(?:\b|\A)" + re.escape(norm_ar(a)) + r"(?:\b|\Z)"
            if re.search(pattern, addr_norm):
                return g

    # 4. Address contains locality
    for loc, (parent_gov, _, aliases) in EGYPTIAN_LOCALITIES.items():
        for a in aliases:
            pattern = r"(?:\b|\A)" + re.escape(norm_ar(a)) + r"(?:\b|\Z)"
            if re.search(pattern, addr_norm):
                return parent_gov

    return None


def resolve_property_city(city_val: str, address_val: str = "") -> Optional[str]:
    """Controlled normalization resolving the city level from property records.

    If `city` is already a city (e.g. "Mansoura"), return canonical city name.
    If `city` is a governorate, look inside `address` for city-level identifiers.
    """
    loc_res = get_canonical_locality(city_val)
    if loc_res and loc_res[2] == "city":
        return loc_res[0]

    addr_norm = norm_ar(address_val)
    for loc, (_, level, aliases) in EGYPTIAN_LOCALITIES.items():
        if level == "city":
            for a in aliases:
                pattern = r"(?:\b|\A)" + re.escape(norm_ar(a)) + r"(?:\b|\Z)"
                if re.search(pattern, addr_norm):
                    return loc

    return None
