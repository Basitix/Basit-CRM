"""CoreChat Natural Language Interpreter.

Transforms natural language input (English, Arabic, and Egyptian Colloquial Arabic)
into a structured CoreChatAIProposal (Schema v2.0).
Uses Gemini when configured, with a robust deterministic fallback rule-based parser
for testing and offline reliability.
"""
import json
import logging
import os
import re
from typing import Any, Dict, List, Optional, Tuple

from app.integrations import gemini
from .catalog import (
    CUSTOM_FIELD_TYPE_SPECS,
    format_catalog_for_prompt,
    get_active_inventories,
    get_catalog,
    get_visible_custom_fields,
)
from .geo import (
    get_canonical_governorate,
    get_canonical_locality,
    is_city,
    is_governorate,
    norm_ar,
)
from .schema import CoreChatAIProposal, FilterChange, TypedFilter

logger = logging.getLogger(__name__)

# Cached model name to avoid rediscovering on every call
_RESOLVED_MODEL: Optional[str] = None


def build_system_prompt(actor: Any = None) -> str:
    catalog_str = format_catalog_for_prompt(actor=actor)
    return f"""You are CoreChat, an internal CRM Intelligence Copilot for an Egyptian real estate brokerage.
Your role is to interpret natural-language questions (Egyptian Arabic, Standard Arabic, English, or Mixed) into a structured analytical query plan following Schema v2.0.

Core Architectural Principles:
1. Flexible Interpretation: Understand custom and analytical questions even if exact wording has never been seen before.
2. Geographic Semantic Intelligence: Egypt follows the hierarchy: Country -> Governorate -> City -> District -> Address.
   - Dakahlia is a Governorate.
   - Mansoura, Talkha, Mit Ghamr are Cities inside Dakahlia.
   - Cairo is a Governorate and Capital City; New Cairo, Maadi, Nasr City are Districts.
   - Never confuse governorate-level counts with city-level counts or individual property records.
3. Distinguish Analytical Operations:
   - Record retrieval ("search" / "filter"): Returning listings or specific cards.
   - Counting ("count"): Total records matching conditions (e.g. "عندنا كام عقار متاح للبيع؟").
   - Distinct counting ("count_distinct"): Counting unique categories/entities (e.g. "في كام محافظة عندنا فيها حاليا عقارات؟").
   - Aggregations ("avg", "sum", "min", "max", "distribution"): Average property price, total volume, price distributions.
   - Grouping & Ranking ("group_by", "rank"): Grouping records and finding top/lowest (e.g. "ايه اكتر مدينة عندنا فيها شقق؟", "أنهي محافظة فيها أكبر عدد عقارات؟").
   - Comparison & Unmet Demand ("compare", "unmet_demand"): Comparing inventory vs customer demand deficits or comparing agent workloads.

{catalog_str}

Output strictly valid JSON with this exact structure:
{{
  "schema_version": "2.0",
  "intent": "search" | "aggregate" | "count" | "count_distinct" | "group_by" | "rank" | "compare" | "filter_update" | "restart" | "greeting" | "unsupported",
  "domain": "properties" | "demand" | "contacts" | "agents" | "messages" | "tasks",
  "target_domains": ["<domain>"],
  "operation": "search" | "count" | "count_distinct" | "sum" | "avg" | "min" | "max" | "distribution" | "group_by" | "rank" | "compare" | "percentage",
  "target_field": "<field_name_or_null>",
  "group_by_fields": ["<field_name>"],
  "order_by": "count" | "value" | null,
  "order_direction": "desc" | "asc",
  "limit": <number_or_null>,
  "include_breakdown": true | false,
  "filter_changes": [
    {{
      "operation": "add" | "modify" | "remove" | "clear",
      "domain": "<domain>",
      "field": "<field_name>",
      "operator": "equals" | "contains" | "gte" | "lte" | "between" | "in",
      "value": "<normalized_value>",
      "data_type": "text" | "number" | "enum" | "date",
      "label": "<Friendly label>",
      "display_value": "<Readable display value>",
      "icon": "📍"
    }}
  ],
  "requires_clarification": false,
  "clarification_prompt": null
}}

Examples:
- "في كام محافظة عندنا فيها حاليا عقارات؟":
  intent: "aggregate", domain: "properties", operation: "count_distinct", target_field: "governorate", include_breakdown: true
- "ايه اكتر مدينة عندنا فيها شقق؟":
  intent: "rank", domain: "properties", operation: "group_by", target_field: "city", group_by_fields: ["city"], order_by: "count", order_direction: "desc", limit: 1, filter_changes: [field: "property_type", value: "apartment"]
- "عندنا كام عقار متاح للبيع؟":
  intent: "count", domain: "properties", operation: "count", filter_changes: [field: "transaction", value: "sale"], [field: "availability", value: "available"]
- "متوسط سعر العقارات عندنا كام؟":
  intent: "aggregate", domain: "properties", operation: "avg", target_field: "price"
- "مين اكتر وكيل عنده عملاء مش متابَعين؟":
  intent: "rank", domain: "agents", operation: "rank", target_field: "unanswered_conversations", limit: 1
- "كام عميل ميزانيته فوق 5 مليون؟":
  intent: "count", domain: "demand", operation: "count", filter_changes: [field: "budget_max", operator: "gte", value: 5000000]
- "ايه اكتر نوع عقار العملاء بيدوروا عليه؟":
  intent: "rank", domain: "demand", operation: "group_by", target_field: "property_type", group_by_fields: ["property_type"], order_by: "count", limit: 1
- "ايه المناطق اللي الطلب عليها عالي والمخزون فيها قليل؟":
  intent: "compare", domain: "demand", operation: "unmet_demand"
- "شقق سوبر لوكس فيها عداد غاز ومباني بعد 2018":
  intent: "search", domain: "properties", operation: "search", filter_changes: [field: "property_type", value: "apartment"], [field: "finishing", operator: "equals", value: "سوبر لوكس"], [field: "meters", operator: "contains", value: "عداد الغاز"], [field: "build_year", operator: "gte", value: 2018]
- "شقق من 2 ل 4 مليون":
  intent: "search", domain: "properties", operation: "search", filter_changes: [field: "property_type", value: "apartment"], [field: "price", operator: "between", value: [2000000, 4000000]]
- "شقق مساحة من 120 ل 180 متر":
  intent: "search", domain: "properties", operation: "search", filter_changes: [field: "property_type", value: "apartment"], [field: "area", operator: "between", value: [120, 180]]
"""


SYSTEM_PROMPT = build_system_prompt()


def normalize_text(text: str) -> str:
    """Normalize input text for reliable rule-based parsing."""
    s = str(text or "").strip().lower()
    s = s.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
    s = re.sub(r"[\u064b-\u065f\u0640]", "", s)
    s = s.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
    s = s.replace("ة", "ه").replace("ى", "ي")
    s = re.sub(r"\s+", " ", s)
    return s


def extract_price(text: str) -> Optional[Tuple[str, float]]:
    """Extract price and operator (lte for under/less than, gte for above/more than, equals otherwise)."""
    norm = normalize_text(text)
    operator = "equals"
    if any(k in norm for k in ["اقل من", "تحت", "وتحت", "و تحت", "ونازل", "و نازل", "فاقل", "فما دون", "حد اقصى", "حد أقصى", "بحد اقصى", "under", "less than", "or less", "and below", "max", "below", "up to"]):
        operator = "lte"
    elif any(k in norm for k in ["اكثر من", "أكثر من", "فوق", "وفوق", "و فوق", "وطالع", "و طالع", "فاكثر", "فما فوق", "اعلى من", "أعلى من", "حد ادنى", "حد أدنى", "above", "more than", "or more", "and up", "and above", "min", "starting from", "over", "exceeding"]):
        operator = "gte"

    # Strip out down payment and price per meter phrases so they aren't confused with total property price
    price_norm = re.sub(r"(?:مقدم|مقدمه|دفعه اولي|دفعة أولى)\s*(?:اقل من|تحت|حد اقصي|حد اقصى)?\s*\d+(?:\.\d+)?\s*(?:مليون|ملايين|الف|الاف|k|thousand|m|million)?", "", norm)
    price_norm = re.sub(r"(?:سعر المتر|سعر متر|المتر بـ?|المتر)\s*(?:اقل من|تحت|حد اقصي|حد اقصى)?\s*\d+(?:\.\d+)?\s*(?:مليون|ملايين|الف|الاف|k|thousand|m|million)?", "", price_norm)

    # Match millions: e.g. "5 مليون", "5.5 مليون", "5m", "5 million"
    m_millions = re.search(r"(\d+(?:\.\d+)?)\s*(?:مليون|ملايين|m|million)", price_norm)
    if m_millions:
        val = float(m_millions.group(1)) * 1_000_000
        m_k = re.search(r"(?:مليون|ملايين)\s*(?:و)?\s*(\d+(?:\.\d+)?)\s*(?:الف|الاف|k)", price_norm)
        if m_k:
            val += float(m_k.group(1)) * 1_000
        return operator, val

    # Match thousands: e.g. "500 الف", "500k", "500 thousand"
    m_k = re.search(r"(\d+(?:\.\d+)?)\s*(?:الف|الاف|k|thousand)", price_norm)
    if m_k:
        val = float(m_k.group(1)) * 1_000
        return operator, val

    # Match raw digits: e.g. "5000000", "5,000,000"
    m_raw = re.search(r"(\d{1,3}(?:,\d{3})+|\d{5,})", price_norm)
    if m_raw:
        clean = m_raw.group(1).replace(",", "")
        try:
            return operator, float(clean)
        except ValueError:
            pass

    return None


def _scale_price_unit(num_val: float, unit: str) -> float:
    u = (unit or "").strip().lower()
    if u in ("مليون", "ملايين", "م", "m", "million"):
        return num_val * 1_000_000
    if u in ("الف", "الاف", "k", "thousand"):
        return num_val * 1_000
    return num_val


def extract_price_range(text: str) -> Optional[Tuple[float, float]]:
    """Extract between min and max price (supports Arabic & English ranges, e.g. من 2 ل 4 مليون, بين 500 الف ومليون, from 2M to 4M)."""
    norm = normalize_text(text)
    # Strip non-total-price ranges so they are never confused with total property price
    cleaned = re.sub(r"(?:مقدم|مقدمه|دفعه اولي|دفعة أولى)\s*(?:من|بين|اقل من|تحت|حد اقصي|حد اقصى)?\s*\d+(?:\.\d+)?(?:\s*(?:ل|الى|و|-|to|and)\s*\d+(?:\.\d+)?)?\s*(?:مليون|ملايين|الف|الاف|k|thousand|m|million)?", "", norm)
    cleaned = re.sub(r"(?:سعر المتر|سعر متر|المتر بـ?|المتر)\s*(?:من|بين|اقل من|تحت|حد اقصي|حد اقصى)?\s*\d+(?:\.\d+)?(?:\s*(?:ل|الى|و|-|to|and)\s*\d+(?:\.\d+)?)?\s*(?:مليون|ملايين|الف|الاف|k|thousand|m|million)?", "", cleaned)
    cleaned = re.sub(r"(?:مباني|بناء|انشاء|سنه البناء|built)\s*(?:من|بين)?\s*(?:19|20)\d{2}\s*(?:ل|الى|و|-|to|and)\s*(?:19|20)\d{2}", "", cleaned)
    cleaned = re.sub(r"(?:مساحه|بمساحه)\s*(?:من|بين)?\s*\d+(?:\.\d+)?\s*(?:ل|الى|و|-|to|and)\s*\d+(?:\.\d+)?\s*(?:متر|م2|m2)?", "", cleaned)

    unit_pat = r"(مليون|ملايين|الف|الاف|million|thousand|m|k)"
    num_pat = r"(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)"
    non_price_suffix = r"(?!\s*(?:غرف|غرفه|اوض|حمام|حمامات|متر|م2|m2|سنين|سنه|ادوار))"
    bound_pat = rf"(?:{num_pat}\s*{unit_pat}?{non_price_suffix}|(مليون))"
    # Connectors: ل / لـ / لحد / لغاية / لغايه / الي / الى / حتي / حتى / - / – / — / to
    to_conn = r"(?:لحد|لغاي[ةه]|لـ?|ال[ىي]|حت[ىي]|[-–—]|to)"
    # Pattern 1: "بين X و Y" / "between X and Y"
    pat_between = rf"(?:بين|between)\s*{bound_pat}\s*(?:و|and|[-–—])\s*{bound_pat}"
    # Pattern 2: "من X ل/لحد/لغاية/إلى/حتى/- Y" / "from X to/- Y" (never "اقل من" / "اكثر من")
    pat_from = rf"(?<!اقل\s)(?<!اكثر\s)(?<!اكتر\s)(?<!اعلي\s)(?<!اعلى\s)(?<!ازيد\s)(?:من|from)\s*{bound_pat}\s*{to_conn}\s*{bound_pat}"

    m = re.search(pat_between, cleaned) or re.search(pat_from, cleaned)
    if not m:
        # Compact range with explicit unit on second bound, e.g. "2M - 4M", "2-3 مليون", "2 لحد 3 مليون"
        m2 = re.search(
            rf"{num_pat}\s*{unit_pat}?{non_price_suffix}\s*{to_conn}\s*{num_pat}\s*{unit_pat}{non_price_suffix}",
            cleaned,
        )
        if not m2:
            return None
        n1_s, u1, n2_s, u2 = m2.group(1), m2.group(2) or "", m2.group(3), m2.group(4) or ""
        p1 = _scale_price_unit(float(n1_s.replace(",", "")), u1 or u2)
        p2 = _scale_price_unit(float(n2_s.replace(",", "")), u2 or u1)
        return min(p1, p2), max(p1, p2)

    n1_s, u1, bare_m1, n2_s, u2, bare_m2 = m.groups()
    if bare_m1:
        v1, eff_u1 = 1.0, "مليون"
    else:
        v1 = float(n1_s.replace(",", ""))
        eff_u1 = u1 or ""
    if bare_m2:
        v2, eff_u2 = 1.0, "مليون"
    else:
        v2 = float(n2_s.replace(",", ""))
        eff_u2 = u2 or ""

    has_unit = bool(eff_u1 or eff_u2)
    has_price_word = bool(re.search(r"(?:سعر|اسعار|ميزانيه|جنيه|ج\.م|price|budget|egp)", cleaned))
    if not has_unit and not has_price_word and max(v1, v2) < 10_000:
        return None

    p1 = _scale_price_unit(v1, eff_u1 or eff_u2)
    p2 = _scale_price_unit(v2, eff_u2 or eff_u1)
    return min(p1, p2), max(p1, p2)


def _clean_area_text(norm: str) -> str:
    # Strip price-per-meter, street-width, and net-area phrases so they are never confused with gross property area
    cleaned = re.sub(r"(?:سعر\s*المتر|سعر\s*متر|المتر\s*بـ?)\s*(?:فوق|اكبر\s*من|اكتر\s*من|اعلي\s*من|تحت|اقل\s*من)?\s*\d+(?:\.\d+)?\s*(?:مليون|الف|الاف|k|m)?", "", norm)
    cleaned = re.sub(r"(?:عرض\s*الشارع|شارع\s*(?:بعرض|عرضه?)?)\s*(?:فوق|اكبر\s*من|اكتر\s*من|اعلي\s*من|تحت|اقل\s*من)?\s*\d+(?:\.\d+)?\s*(?:متر|م\b)", "", cleaned)
    cleaned = re.sub(r"(?:صافي\s*المساحه|المساحه\s*الصافيه|مساحه\s*صافيه|صافي)\s*(?:فوق|اكبر\s*من|اكتر\s*من|اعلي\s*من|تحت|اقل\s*من|من|بين)?\s*\d+(?:\.\d+)?(?:\s*(?:لـ?|الي|و|-|to|and)\s*\d+(?:\.\d+)?)?\s*(?:متر|م2|م²|m2|م\b)?", "", cleaned)
    return cleaned


def extract_area_range(text: str) -> Optional[Tuple[float, float]]:
    """Extract area range (e.g. مساحة من 120 لحد 180 متر, 100-150 متر, between 120 and 180 sqm)."""
    cleaned = _clean_area_text(normalize_text(text))
    unit = r"(?:متر\s*(?:مربع)?|م2|م²|m2|m²|sqm|sq\.?\s*m)"
    num = r"(\d+(?:\.\d+)?)"
    conn = r"(?:لحد|لغاي[ةه]|لـ?|ال[ىي]|حت[ىي]|و|[-–—]|to|and)"
    # Pattern 1: "مساحة/area من/بين X و/ل/لحد/إلى Y" (unit optional when area keyword is explicit)
    m1 = re.search(
        rf"(?:مساحه|بمساحه|area)\s*(?:من|بين|from|between)?\s*{num}\s*(?:{unit}|م)?\s*{conn}\s*{num}\s*(?:{unit}|م)?",
        cleaned,
    )
    if m1:
        a1, a2 = float(m1.group(1)), float(m1.group(2))
        return min(a1, a2), max(a1, a2)

    # Pattern 2: "من/بين X ل/لحد/إلى/و Y متر" or "X - Y sqm"
    m2 = re.search(
        rf"(?:(?<!اقل\s)(?<!اكثر\s)(?<!اكتر\s)(?<!اعلي\s)(?<!اعلى\s)(?:من|بين|from|between)\s*)?{num}\s*(?:{unit})?\s*{conn}\s*{num}\s*(?:{unit}|م\b)",
        cleaned,
    )
    if m2:
        # Ensure "و" only acts as range connector when paired with "بين"/"between"
        matched = m2.group(0)
        if " و " in matched and not any(k in matched for k in ("بين", "between")):
            return None
        a1, a2 = float(m2.group(1)), float(m2.group(2))
        return min(a1, a2), max(a1, a2)

    return None


def extract_area(text: str) -> Optional[Tuple[str, float]]:
    """Extract single-bound or exact area (gte/lte/equals) from text."""
    cleaned = _clean_area_text(normalize_text(text))
    unit = r"(?:متر\s*(?:مربع)?|م2|م²|m2|m²|sqm|sq\.?\s*m)"
    num = r"(\d+(?:\.\d+)?)"

    m_lte = re.search(
        rf"(?:مساحه|بمساحه|area)?\s*(?:تحت|اقل\s*من|اصغر\s*من|حد\s*اقصي|ما\s*تزيدش\s*عن|under|below|less\s*than|up\s*to|max(?:imum)?|<=)\s*{num}\s*(?:{unit}|م\b)",
        cleaned,
    )
    if m_lte:
        return "lte", float(m_lte.group(1))

    m_gte = re.search(
        rf"(?:مساحه|بمساحه|area)?\s*(?:فوق|اكثر\s*من|اكبر\s*من|اعلى\s*من|بدايه\s*من|لا\s*تقل\s*عن|(?<!اقل\s)(?<!اصغر\s)من|above|over|more\s*than|at\s*least|min(?:imum)?|>=)\s*{num}\s*(?:{unit}|م\b)",
        cleaned,
    )
    if m_gte:
        return "gte", float(m_gte.group(1))

    m_lte_trail = re.search(
        rf"{num}\s*(?:{unit}|م\b)\s*(?:و\s*تحت|و\s*نازل|ف\s*اقل|فما\s*دون|و\s*اقل|or\s*less|and\s*under|and\s*below)",
        cleaned,
    )
    if m_lte_trail:
        return "lte", float(m_lte_trail.group(1))

    m_gte_trail = re.search(
        rf"{num}\s*(?:{unit}|م\b)\s*(?:و\s*فوق|و\s*طالع|ف\s*اكثر|فما\s*فوق|و\s*اكثر|و\s*اعلي|or\s*more|and\s*up|and\s*above|\+)",
        cleaned,
    )
    if m_gte_trail:
        return "gte", float(m_gte_trail.group(1))

    m_eq = re.search(rf"(?:مساحه|بمساحه|area)\s*{num}\s*(?:{unit}|م\b)?|{num}\s*{unit}", cleaned)
    if m_eq:
        val_str = m_eq.group(1) or m_eq.group(2)
        return "equals", float(val_str)

    return None


def extract_bedrooms(text: str) -> Optional[int]:
    """Extract bedroom count from text."""
    norm = normalize_text(text)
    if "غرفتين" in norm or "اوضتين" in norm or "2 bedrooms" in norm or "2 beds" in norm or "2 bed" in norm:
        return 2
    if "تلات غرف" in norm or "تلات اوض" in norm or "3 bedrooms" in norm or "3 beds" in norm or "3 bed" in norm:
        return 3
    if "اربع غرف" in norm or "اربع اوض" in norm or "4 bedrooms" in norm or "4 beds" in norm:
        return 4
    if "غرفه واحده" in norm or "غرفه" in norm and "استوديو" not in norm:
        if re.search(r"\b1\s*(?:غرفه|غرف|اوضه|bed|bedroom)\b", norm):
            return 1

    m = re.search(r"(\d+)\s*(?:غرف|اوض|غرفه|beds?|bedrooms?)", norm)
    if m:
        try:
            return int(m.group(1))
        except ValueError:
            pass
    return None


def extract_bathrooms(text: str) -> Optional[int]:
    """Extract bathroom count from Arabic or English text."""
    norm = normalize_text(text)
    if any(k in norm for k in ["حمامين", "2 حمام", "2 bathrooms", "2 baths", "2 bath"]):
        return 2
    if any(k in norm for k in ["تلات حمامات", "ثلاث حمامات", "3 حمام", "3 bathrooms", "3 baths"]):
        return 3
    if any(k in norm for k in ["اربع حمامات", "4 حمام", "4 bathrooms", "4 baths"]):
        return 4
    m = re.search(r"(\d+)\s*(?:حمامات|حمام|baths?|bathrooms?)", norm)
    if m:
        try:
            val = int(m.group(1))
            if 1 <= val <= 20:
                return val
        except ValueError:
            pass
    return None


_AR_FLOOR_ORDINALS = [
    ("الثالث عشر", "13"), ("ثالث عشر", "13"),
    ("الثاني عشر", "12"), ("ثاني عشر", "12"),
    ("الحادي عشر", "11"), ("حادي عشر", "11"),
    ("العاشر", "10"), ("عاشر", "10"),
    ("التاسع", "9"), ("تاسع", "9"),
    ("الثامن", "8"), ("التامن", "8"), ("ثامن", "8"), ("تامن", "8"),
    ("السابع", "7"), ("سابع", "7"),
    ("السادس", "6"), ("سادس", "6"),
    ("الخامس", "5"), ("خامس", "5"),
    ("الرابع", "4"), ("رابع", "4"),
    ("الثالث", "3"), ("التالت", "3"), ("ثالث", "3"), ("تالت", "3"),
    ("الثاني", "2"), ("التاني", "2"), ("ثاني", "2"), ("تاني", "2"),
    ("الاول", "1"), ("اول", "1"),
    ("الارضي", "G"), ("ارضي", "G"), ("ground", "G"),
    ("السحري", "السحري"), ("سحري", "السحري"),
]


def extract_floor(text: str) -> Optional[Tuple[str, Any]]:
    """Extract floor filter (operator, value) from Arabic or English text."""
    norm = normalize_text(text)
    # Range: "من الدور 1 ل 4" / "floors 1 to 4"
    m_rng = re.search(r"(?:الدور|دور|ادوار|floor|floors)\s*(?:من|بين|from|between)?\s*(\d{1,2})\s*(?:لـ?|الي|حتي|و|-|to|and)\s*(\d{1,2})", norm)
    if m_rng:
        f1, f2 = int(m_rng.group(1)), int(m_rng.group(2))
        return "between", [min(f1, f2), max(f1, f2)]
    m_lte = re.search(r"(?:تحت|اقل من|حتي|below|under|max)\s*(?:الدور|دور|floor)\s*(\d{1,2})", norm)
    if m_lte:
        return "lte", int(m_lte.group(1))
    m_gte = re.search(r"(?:فوق|اعلي من|اكتر من|above|over|min)\s*(?:الدور|دور|floor)\s*(\d{1,2})", norm)
    if m_gte:
        return "gte", int(m_gte.group(1))
    # Explicit numeric floor: "الدور 5" / "دور 3" / "floor 5"
    m_num = re.search(r"(?:الدور|دور|floor)\s*(?:رقم\s*)?(\d{1,2})\b", norm)
    if m_num:
        return "equals", m_num.group(1)
    # Ordinal / named floor with context keyword
    if any(k in norm for k in ["الدور", "دور", "ارضي", "الارضي", "السحري", "floor", "ground"]):
        for word, code in _AR_FLOOR_ORDINALS:
            if re.search(rf"(?:الدور|دور|في|ف|on|at)?\s*{re.escape(word)}\b", norm):
                # Avoid matching "اول" from "من اول 2 مليون" or "التجمع الاول"
                if word in ("اول", "الاول") and not re.search(r"(?:الدور|دور)\s*(?:ال)?اول\b", norm):
                    continue
                if word == "ground" and "floor" not in norm and "ground" not in norm:
                    continue
                return "equals", code
    return None


def extract_furnishing(text: str) -> Optional[str]:
    norm = normalize_text(text)
    if any(k in norm for k in ["نصف مفروش", "نص مفروش", "semi furnished", "semi-furnished"]):
        return "semi_furnished"
    if any(k in norm for k in ["بدون فرش", "بدون عفش", "غير مفروش", "غير مفروشه", "unfurnished"]):
        return "unfurnished"
    if any(k in norm for k in ["مفروش", "مفروشه", "بالفرش", "furnished"]):
        return "furnished"
    return None


def extract_availability(text: str) -> Optional[str]:
    norm = normalize_text(text)
    if any(k in norm for k in ["غير متاح", "غير متاحه", "unavailable"]):
        return "unavailable"
    if any(k in norm for k in ["محجوز", "محجوزه", "reserved"]):
        return "reserved"
    if any(k in norm for k in ["مباع", "مباعه", "تم بيعها", "اتبااعت", "اتباعت", "sold"]):
        return "sold"
    if any(k in norm for k in ["مؤجر", "مؤجره", "متاجر", "متاجره", "rented"]):
        return "rented"
    if any(k in norm for k in ["متاح", "متاحه", "available"]):
        return "available"
    return None


def extract_status(text: str) -> Optional[str]:
    norm = normalize_text(text)
    if any(k in norm for k in ["غير منشور", "غير منشوره", "unpublished"]):
        return "unpublished"
    if any(k in norm for k in ["مسوده", "مسودات", "draft", "drafts"]):
        return "draft"
    if any(k in norm for k in ["منشور", "منشوره", "published"]):
        return "published"
    return None


def extract_currency(text: str) -> Optional[str]:
    norm = normalize_text(text)
    if any(k in norm for k in ["دولار", "usd", "$"]):
        return "USD"
    if any(k in norm for k in ["يورو", "eur"]):
        return "EUR"
    if any(k in norm for k in ["ريال سعودي", "ريال", "sar"]):
        return "SAR"
    if any(k in norm for k in ["درهم", "aed"]):
        return "AED"
    return None


def extract_property_code(text: str) -> Optional[str]:
    m = re.search(r"\b(A\d{3,}-[A-Z]{3}-\d{4,})\b", str(text or ""), re.IGNORECASE)
    return m.group(1).upper() if m else None


def extract_source(text: str) -> Optional[str]:
    norm = normalize_text(text)
    if any(k in norm for k in ["دوبيزل", "dubizzle", "olx", "اوليكس"]):
        return "Dubizzle"
    if any(k in norm for k in ["مباشر من المالك", "مصدر مباشر", "source direct", "source: direct"]):
        return "Direct"
    return None


def extract_has_media(text: str) -> Optional[bool]:
    norm = normalize_text(text)
    if any(k in norm for k in ["بدون صور", "من غير صور", "without photos", "no photos", "no images"]):
        return False
    if any(k in norm for k in ["فيها صور", "بصور", "مع صور", "عندها صور", "with photos", "has photos", "with images"]):
        return True
    return None


def extract_inventory_filter(text: str, actor: Any = None) -> Optional[str]:
    """Match an active sub-inventory name or explicit 3-letter inventory code visible to `actor` in the query."""
    inventories = get_active_inventories(actor)
    if not inventories:
        return None
    norm = normalize_text(text)
    # 1. Explicit code mention: "مخزون AAC" / "inventory AAF"
    m_code = re.search(r"(?:مخزون|تصنيف|inventory|bucket)\s+([a-z]{3})\b", norm, re.IGNORECASE)
    if m_code:
        cand = m_code.group(1).upper()
        for inv in inventories:
            if inv.code.upper() == cand:
                return inv.name
    # 2. Match inventory names (longest first). Skip generic type buckets unless explicitly prefixed with مخزون/تصنيف
    generic_type_invs = {"الشقق", "شقق", "البيوت", "بيوت"}
    explicit_inv_ctx = any(k in norm for k in ["مخزون", "قائمه", "تصنيف", "inventory"])
    for inv in sorted(inventories, key=lambda x: len(x.name or ""), reverse=True):
        inv_norm = normalize_text(inv.name)
        if not inv_norm or len(inv_norm) < 3:
            continue
        if inv_norm in generic_type_invs and not explicit_inv_ctx:
            continue
        # Strip leading "ال" variant for natural Arabic matching (e.g. "مشاية" vs "المشاية")
        if inv_norm in norm:
            return inv.name
    return None


def extract_dynamic_custom_filters(text: str, actor: Any = None) -> List[FilterChange]:
    """Dynamically extract filters for ANY active CustomFieldDefinition visible to `actor` across all 13 FIELD_TYPES."""
    custom_defs = get_visible_custom_fields(actor)
    if not custom_defs:
        return []
    norm = normalize_text(text)
    out: List[FilterChange] = []
    seen_keys: set = set()

    # Known domain-specific synonym helpers for real-estate custom fields
    select_synonyms: Dict[str, List[Tuple[List[str], str]]] = {
        "finishing": [
            (["على الطوب", "علي الطوب", "ع الطوب", "طوب احمر", "على الاحمر", "علي الاحمر", "بدون تشطيب"], "على الطوب"),
            (["محاره", "محارة", "علي المحاره", "على المحاره"], "محارة"),
            (["نصف تشطيب", "نص تشطيب", "semi finished", "semi-finished"], "نصف تشطيب"),
            (["3/4 تشطيب", "تلات اربع تشطيب", "ثلاث ارباع تشطيب"], "3/4 تشطيب"),
            (["سوبر لوكس", "super lux", "superlux"], "سوبر لوكس"),
            (["تشطيب لوكس", "لوكس", "lux"], "لوكس"),
        ],
        "legal_status": [
            (["رخصه وتصالح", "رخصه و تصالح", "مرخص وتصالح"], "رخصة وتصالح"),
            (["غير مرخص", "بدون رخصه", "مش مرخص", "بدون ترخيص"], "غير مرخص"),
            (["مسجل شهر عقاري", "شهر عقاري", "مسجل"], "مسجل شهر عقاري"),
            (["مكلفه رسميه", "مكلفه"], "مكلفة رسمية"),
            (["كردون مباني", "كردون"], "كردون مباني"),
            (["تصالح", "متصالح", "معمول تصالح"], "تصالح"),
            (["مرخص", "مرخصه", "برخصه", "رخصه مباني", "licensed"], "مرخص"),
        ],
    }

    multiselect_synonyms: Dict[str, List[Tuple[List[str], str]]] = {
        "utilities": [
            (["اسانسير", "مصعد", "elevator"], "أسانسير"),
            (["حصه بالارض", "حصه في الارض", "حصه ارض", "حصة بالارض"], "حصة بالأرض"),
            (["غاز", "غاز طبيعي", "عداد غاز", "gas"], "غاز"),
            (["مياه", "ميه", "عداد ميه", "عداد مياه", "water"], "مياه"),
            (["كهرباء", "كهربا", "عداد كهربا", "عداد كهرباء", "electricity"], "كهرباء"),
        ],
    }

    for cdef in custom_defs:
        key = cdef.key.lower()
        dtype = (cdef.data_type or "text").lower()
        # Skip legacy fields already handled by dedicated rules unless they have live options not covered
        if key in ("finishing", "meters", "build_year"):
            continue
        spec = CUSTOM_FIELD_TYPE_SPECS.get(dtype, CUSTOM_FIELD_TYPE_SPECS["text"])
        label_parts = [normalize_text(p) for p in re.split(r"[/|()]", cdef.label or "") if len(normalize_text(p)) >= 3]
        label_parts = [p for p in label_parts if p not in ("سري", "م2", "private")]
        short_lbl = cdef.label.split("/")[0].strip() if "/" in (cdef.label or "") else (cdef.label or key)

        # 1. SELECT fields: match synonyms first, then exact normalized options
        if dtype == "select":
            opts = list(cdef.options or [])
            matched_opt = None
            for kws, target_opt in select_synonyms.get(key, []):
                if any(k in norm for k in kws):
                    # Verify target_opt (or normalized equivalent) exists in live options
                    matched_opt = next((o for o in opts if normalize_text(o) == normalize_text(target_opt)), None)
                    if matched_opt:
                        break
            if not matched_opt:
                for opt in sorted(opts, key=len, reverse=True):
                    o_norm = normalize_text(opt)
                    if o_norm and len(o_norm) >= 3 and o_norm in norm:
                        matched_opt = opt
                        break
            if matched_opt:
                seen_keys.add(key)
                out.append(FilterChange(
                    operation="add",
                    domain="properties",
                    field=f"custom:{cdef.key}",
                    operator="equals",
                    value=matched_opt,
                    data_type="text",
                    label=short_lbl,
                    display_value=matched_opt,
                    icon=spec["icon"],
                ))

        # 2. MULTISELECT fields: match all mentioned options
        elif dtype == "multiselect":
            opts = list(cdef.options or [])
            matched_opts: List[str] = []
            for kws, target_opt in multiselect_synonyms.get(key, []):
                if any(k in norm for k in kws):
                    live_opt = next((o for o in opts if normalize_text(o) == normalize_text(target_opt)), None)
                    if live_opt and live_opt not in matched_opts:
                        matched_opts.append(live_opt)
            for opt in sorted(opts, key=len, reverse=True):
                o_norm = normalize_text(opt)
                if o_norm and len(o_norm) >= 3 and o_norm in norm and opt not in matched_opts:
                    matched_opts.append(opt)
            if matched_opts:
                seen_keys.add(key)
                out.append(FilterChange(
                    operation="add",
                    domain="properties",
                    field=f"custom:{cdef.key}",
                    operator="contains",
                    value=matched_opts,
                    data_type="multiselect",
                    label=short_lbl,
                    display_value="، ".join(matched_opts),
                    icon=spec["icon"],
                ))

        # 3. BOOLEAN fields
        elif dtype == "boolean":
            bool_val: Optional[bool] = None
            if key == "dual_transaction" and any(k in norm for k in ["بيع وايجار", "بيع و ايجار", "بيع/ايجار", "dual sale", "sale and rent"]):
                bool_val = True
            elif key == "installment_avail" and any(k in norm for k in ["متاح تقسيط", "فيها تقسيط", "يقبل تقسيط"]):
                bool_val = True
            else:
                for lp in label_parts:
                    if lp in norm:
                        # Check for negation directly before label
                        if re.search(rf"(?:بدون|غير|مش|لا|no|not|without)\s+{re.escape(lp)}", norm):
                            bool_val = False
                        else:
                            bool_val = True
                        break
            if bool_val is not None:
                seen_keys.add(key)
                out.append(FilterChange(
                    operation="add",
                    domain="properties",
                    field=f"custom:{cdef.key}",
                    operator="equals",
                    value=bool_val,
                    data_type="boolean",
                    label=short_lbl,
                    display_value="نعم" if bool_val else "لا",
                    icon=spec["icon"],
                ))

        # 4. NUMBER / CURRENCY fields (e.g. net_area: "صافي المساحة فوق 120", "صافي 130 متر")
        elif dtype in ("number", "currency"):
            triggers = list(label_parts)
            if key == "net_area":
                triggers.extend(["صافي المساحه", "المساحه الصافيه", "مساحه صافيه", "صافي", "net area"])
            for trig in sorted(set(triggers), key=len, reverse=True):
                if trig not in norm:
                    continue
                # Range: "<trig> من X ل Y"
                m_rng = re.search(rf"{re.escape(trig)}\s*(?:من|بين|from|between)?\s*(\d+(?:\.\d+)?)\s*(?:لـ?|الي|و|-|to|and)\s*(\d+(?:\.\d+)?)", norm)
                if m_rng:
                    v1, v2 = float(m_rng.group(1)), float(m_rng.group(2))
                    seen_keys.add(key)
                    out.append(FilterChange(
                        operation="add", domain="properties", field=f"custom:{cdef.key}",
                        operator="between", value=[min(v1, v2), max(v1, v2)],
                        data_type="number", label=short_lbl, display_value=f"{min(v1, v2):g}–{max(v1, v2):g}", icon=spec["icon"],
                    ))
                    break
                m_op = re.search(
                    rf"{re.escape(trig)}\s*(فوق|اكتر من|اكبر من|اعلي من|من|above|over|min|>=|تحت|اقل من|اصغر من|حتي|under|below|max|<=)?\s*(\d+(?:\.\d+)?)",
                    norm,
                )
                if m_op:
                    op_w = (m_op.group(1) or "").strip()
                    num_v = float(m_op.group(2))
                    if op_w in ("فوق", "اكتر من", "اكبر من", "اعلي من", "من", "above", "over", "min", ">="):
                        c_op = "gte"
                    elif op_w in ("تحت", "اقل من", "اصغر من", "حتي", "under", "below", "max", "<="):
                        c_op = "lte"
                    else:
                        c_op = "equals"
                    seen_keys.add(key)
                    out.append(FilterChange(
                        operation="add", domain="properties", field=f"custom:{cdef.key}",
                        operator=c_op, value=num_v, data_type="number", label=short_lbl,
                        display_value=f"{num_v:g}", icon=spec["icon"],
                    ))
                    break

        # 5. DATE fields (e.g. added_date: "تاريخ الاضافة بعد 2026-11-01")
        elif dtype == "date":
            triggers = list(label_parts)
            if key == "added_date":
                triggers.extend(["تاريخ الاضافه", "مضاف", "اضيفت", "date added"])
            for trig in sorted(set(triggers), key=len, reverse=True):
                if trig not in norm:
                    continue
                m_d_rng = re.search(rf"{re.escape(trig)}\s*(?:من|بين|from|between)?\s*(\d{{4}}-\d{{2}}-\d{{2}})\s*(?:لـ?|الي|و|-|to|and)\s*(\d{{4}}-\d{{2}}-\d{{2}})", norm)
                if m_d_rng:
                    seen_keys.add(key)
                    out.append(FilterChange(
                        operation="add", domain="properties", field=f"custom:{cdef.key}",
                        operator="between", value=[m_d_rng.group(1), m_d_rng.group(2)],
                        data_type="date", label=short_lbl, display_value=f"{m_d_rng.group(1)} – {m_d_rng.group(2)}", icon=spec["icon"],
                    ))
                    break
                m_d = re.search(rf"{re.escape(trig)}\s*(بعد|من|after|since|>=|قبل|حتي|before|until|<=)?\s*(\d{{4}}-\d{{2}}-\d{{2}})", norm)
                if m_d:
                    op_w = (m_d.group(1) or "").strip()
                    d_str = m_d.group(2)
                    c_op = "after" if op_w in ("بعد", "after") else "gte" if op_w in ("من", "since", ">=") else "before" if op_w in ("قبل", "before") else "lte" if op_w in ("حتي", "until", "<=") else "equals"
                    seen_keys.add(key)
                    out.append(FilterChange(
                        operation="add", domain="properties", field=f"custom:{cdef.key}",
                        operator=c_op, value=d_str, data_type="date", label=short_lbl, display_value=d_str, icon=spec["icon"],
                    ))
                    break

        # 6. IMAGE / VIDEO / LINK fields: presence/absence or URL substring
        elif dtype in ("image", "video", "link"):
            triggers = list(label_parts)
            if key == "media_link":
                triggers.extend(["لينك الميديا", "لينك ميديا", "رابط ميديا", "media link"])
            elif dtype == "video":
                triggers.extend(["فيديو", "video"])
            elif dtype == "image":
                triggers.extend(["صوره", "صور", "image"])
            for trig in sorted(set(triggers), key=len, reverse=True):
                if trig not in norm:
                    continue
                if re.search(rf"(?:بدون|من غير|مافيش|لا يوجد|without|no)\s+{re.escape(trig)}", norm):
                    seen_keys.add(key)
                    out.append(FilterChange(
                        operation="add", domain="properties", field=f"custom:{cdef.key}",
                        operator="exists", value=False, data_type="boolean", label=short_lbl, display_value="غير متوفر", icon=spec["icon"],
                    ))
                    break
                if re.search(rf"(?:فيها|بـ?|مع|يوجد|عندها|with|has)\s*{re.escape(trig)}", norm):
                    seen_keys.add(key)
                    out.append(FilterChange(
                        operation="add", domain="properties", field=f"custom:{cdef.key}",
                        operator="exists", value=True, data_type="boolean", label=short_lbl, display_value="متوفر", icon=spec["icon"],
                    ))
                    break

        # 7. TEXT / DESCRIPTION / MULTILINE / ADDRESS fields
        elif dtype in ("text", "description", "multiline", "address"):
            # Special numeric-in-text fields: street_width ("عرض الشارع فوق 10 متر" / "شارع 12 متر")
            if key == "street_width":
                m_sw = re.search(r"(?:عرض الشارع|شارع عرضه?|شارع بعرض)\s*(فوق|اكبر من|اكتر من|اعلي من|تحت|اقل من)?\s*(\d+(?:\.\d+)?)\s*(?:متر|م\b)?", norm)
                if m_sw:
                    op_w = (m_sw.group(1) or "").strip()
                    num_v = float(m_sw.group(2))
                    c_op = "gte" if op_w in ("فوق", "اكبر من", "اكتر من", "اعلي من") else "lte" if op_w in ("تحت", "اقل من") else "gte"
                    seen_keys.add(key)
                    out.append(FilterChange(
                        operation="add", domain="properties", field=f"custom:{cdef.key}",
                        operator=c_op, value=num_v, data_type="number", label=short_lbl, display_value=f"{num_v:g} متر", icon=spec["icon"],
                    ))
                    continue
            # Special private owner_phone search (ONLY reached when actor has can_view_private!)
            if key == "owner_phone":
                m_ph = re.search(r"(?:رقم المالك|تليفون المالك|موبايل المالك|المالك رقم|owner phone)\s*:?\s*(01\d{8,9}|\d{7,15})", norm)
                if m_ph:
                    seen_keys.add(key)
                    out.append(FilterChange(
                        operation="add", domain="properties", field=f"custom:{cdef.key}",
                        operator="contains", value=m_ph.group(1), data_type="text", label=short_lbl, display_value=m_ph.group(1), icon="🔒",
                    ))
                    continue
            if key == "owner_name":
                m_on = re.search(r"(?:اسم المالك|المالك|الوسيط|owner name)\s*:?\s*([^\d،,\n]{2,30})", norm)
                if m_on:
                    cand_name = m_on.group(1).strip()
                    if cand_name and cand_name not in ("رقم", "تليفون", "موبايل"):
                        seen_keys.add(key)
                        out.append(FilterChange(
                            operation="add", domain="properties", field=f"custom:{cdef.key}",
                            operator="contains", value=cand_name, data_type="text", label=short_lbl, display_value=cand_name, icon="🔒",
                        ))
                        continue
            if key == "building_code":
                m_bc = re.search(r"(?:كود العماره|كود الاعلان|building code)\s*:?\s*([a-z0-9\-_/#]+)", norm, re.IGNORECASE)
                if m_bc:
                    seen_keys.add(key)
                    out.append(FilterChange(
                        operation="add", domain="properties", field=f"custom:{cdef.key}",
                        operator="contains", value=m_bc.group(1), data_type="text", label=short_lbl, display_value=m_bc.group(1), icon=spec["icon"],
                    ))
                    continue
            # Generic "<label>: <value>" or "<key>: <value>"
            for trig in [key, *label_parts]:
                m_kv = re.search(rf"{re.escape(trig)}\s*[:=]\s*([^\n،,]+)", norm)
                if m_kv:
                    val_txt = m_kv.group(1).strip()
                    if val_txt:
                        seen_keys.add(key)
                        out.append(FilterChange(
                            operation="add", domain="properties", field=f"custom:{cdef.key}",
                            operator="contains", value=val_txt, data_type="text", label=short_lbl, display_value=val_txt, icon=spec["icon"],
                        ))
                        break

    return out


def extract_property_type(text: str) -> Optional[str]:
    """Extract standard property type."""
    norm = normalize_text(text)
    # Strip false-positive phrases that contain type nouns ("الدور الأرضي", "حصة بالأرض", "كود العمارة")
    clean = re.sub(r"(?:الدور\s*الارضي|دور\s*ارضي|حصه\s*(?:بالارض|في\s*الارض)|كود\s*العماره|ادوار\s*العماره)", " ", norm)
    if any(k in clean for k in ["بدروم", "سرداب", "basement"]):
        return "basement"
    if any(k in clean for k in ["ستوديو", "استوديو", "studio"]):
        return "studio"
    if any(k in clean for k in ["تاون هاوس", "townhouse", "town house"]):
        return "townhouse"
    if any(k in clean for k in ["توين هاوس", "twin house", "twinhouse"]):
        return "twin_house"
    if any(k in clean for k in ["مكتب اداري", "مكتب إداري", "مكتب", "مكاتب", "office", "اداري"]):
        return "office"
    if any(k in clean for k in ["منزل", "بيت", "بيوت", "دار", "house"]):
        return "house"
    if any(k in clean for k in ["عياده", "عيادة", "عيادات", "clinic"]):
        return "clinic"
    if any(k in clean for k in ["مخزن", "مخازن", "مستودع", "warehouse"]):
        return "warehouse"
    if any(k in clean for k in ["مبني", "مبنى", "عمارة", "عماره", "building"]):
        return "building"
    if any(k in clean for k in ["شقه", "شقق", "apartment", "flat", "apartments"]):
        return "apartment"
    if any(k in clean for k in ["فيلا", "فلل", "فيلل", "villa", "villas"]):
        return "villa"
    if any(k in clean for k in ["دوبلكس", "duplex"]):
        return "duplex"
    if any(k in clean for k in ["بنتهاوس", "penthouse", "رووف", "روف"]):
        return "penthouse"
    if any(k in clean for k in ["شاليه", "شاليهات", "chalet"]):
        return "chalet"
    if any(k in clean for k in ["محل", "محلات", "تجاري", "commercial", "shop"]):
        return "commercial"
    if any(k in clean for k in ["ارض", "اراضي", "land"]):
        return "land"
    return None


def extract_transaction(text: str) -> Optional[str]:
    """Extract transaction type (sale or rent)."""
    norm = normalize_text(text)
    if any(k in norm for k in ["بيع وايجار", "بيع و ايجار", "بيع/ايجار", "sale and rent"]):
        return None
    if any(k in norm for k in ["ايجار", "للايجار", "rent", "for rent"]):
        return "rent"
    if any(k in norm for k in ["شراء", "بيع", "للبيع", "تمليك", "sale", "buy", "for sale"]):
        return "sale"
    return None


def extract_location(text: str) -> Tuple[Optional[str], Optional[str]]:
    """Extract (governorate, city_or_locality). Preserves hierarchy without flattening."""
    norm = normalize_text(text)

    # 1. Check for governorates first
    for gov, data in [
        ("Dakahlia", ["الدقهلية", "الدقهليه", "دقهلية", "دقهليه", "دقلهليه", "الدقلهليه", "dakahlia", "dakahlya"]),
        ("Cairo", ["القاهرة", "القاهره", "قاهرة", "قاهره", "cairo"]),
        ("Giza", ["الجيزة", "الجيزه", "جيزة", "جيزه", "giza"]),
        ("Alexandria", ["الاسكندرية", "الإسكندرية", "الاسكندريه", "اسكندرية", "alexandria", "alex"]),
        ("Damietta", ["دمياط", "damietta"]),
        ("Gharbia", ["الغربية", "الغربيه", "غربية", "غربه", "gharbia"]),
        ("Sharkia", ["الشرقية", "الشرقيه", "شرقية", "شرقيه", "sharkia"]),
        ("Kalyoubia", ["القليوبية", "القليوبيه", "قليوبية", "qalyubia"]),
        ("Menoufia", ["المنوفية", "المنوفيه", "منوفية", "menoufia"]),
        ("Behera", ["البحيرة", "البحيره", "بحيرة", "behera"]),
        ("Red Sea", ["البحر الاحمر", "البحر الأحمر", "red sea"]),
        ("Matrouh", ["مطروح", "مرسى مطروح", "matrouh"]),
        ("Suez", ["السويس", "suez"]),
        ("Ismailia", ["الاسماعيلية", "الإسماعيلية", "ismailia"]),
        ("Port Said", ["بورسعيد", "بور سعيد", "port said"]),
    ]:
        for alias in sorted(data, key=len, reverse=True):
            pattern = r"(?:\b|\A)" + re.escape(normalize_text(alias)) + r"(?:\b|\Z)"
            if re.search(pattern, norm):
                return gov, None

    # 2. Check for localities / cities
    for loc, (parent_gov, level, aliases) in [
        ("Mansoura", ("Dakahlia", "city", ["المنصورة", "المنصوره", "منصورة", "منصوره", "mansoura"])),
        ("Talkha", ("Dakahlia", "city", ["طلخا", "talkha"])),
        ("Mit Ghamr", ("Dakahlia", "city", ["ميت غمر", "mit ghamr"])),
        ("New Cairo", ("Cairo", "district", ["التجمع الخامس", "التجمع الاول", "التجمع", "القاهرة الجديدة", "القاهره الجديده", "new cairo", "tagamoa"])),
        ("Sheikh Zayed", ("Giza", "city", ["الشيخ زايد", "زايد", "sheikh zayed", "zayed"])),
        ("6th of October", ("Giza", "city", ["6 أكتوبر", "6 اكتوبر", "اكتوبر", "أكتوبر", "october"])),
        ("Maadi", ("Cairo", "district", ["المعادي", "المعادى", "maadi"])),
        ("Nasr City", ("Cairo", "district", ["مدينة نصر", "مدينه نصر", "nasr city"])),
        ("Heliopolis", ("Cairo", "district", ["مصر الجديدة", "مصر الجديده", "heliopolis"])),
        ("Tanta", ("Gharbia", "city", ["طنطا", "tanta"])),
        ("Zagazig", ("Sharkia", "city", ["الزقازيق", "zagazig"])),
        ("El Gouna", ("Red Sea", "city", ["الجونة", "الجونه", "el gouna", "gouna"])),
        ("Hurghada", ("Red Sea", "city", ["الغردقة", "الغردقه", "hurghada"])),
        ("North Coast", ("Matrouh", "district", ["الساحل الشمالي", "الساحل", "north coast"])),
    ]:
        for alias in sorted(aliases, key=len, reverse=True):
            pattern = r"(?:\b|\A)" + re.escape(normalize_text(alias)) + r"(?:\b|\Z)"
            if re.search(pattern, norm):
                return parent_gov, loc

    return None, None


def rule_based_interpret(
    user_text: str,
    active_domain: Optional[str] = None,
    active_filters: Optional[List[TypedFilter]] = None,
    actor: Any = None,
) -> CoreChatAIProposal:
    """Deterministic rule-based interpretation fallback with full analytical and open-ended query understanding."""
    norm = normalize_text(user_text)
    active_filters = active_filters or []

    # 1. Restart / Clear Intent
    if any(k in norm for k in ["restart", "reset", "clear", "اعاده تعيين", "ابدا من جديد", "مسح الكل", "الغاء"]):
        return CoreChatAIProposal(
            schema_version="2.0",
            intent="restart",
            domain=active_domain or "properties",
            target_domains=[active_domain or "properties"],
            operation="search",
            filter_changes=[FilterChange(operation="clear", domain=active_domain or "properties", field="*")],
        )

    # 2. Pure Greeting
    if len(norm.split()) <= 3 and any(g in norm for g in ["سلام", "مرحبا", "صباح", "مساء", "ازيك", "شكرا", "hello", "hi", "hey"]):
        return CoreChatAIProposal(
            schema_version="2.0",
            intent="greeting",
            domain=active_domain or "properties",
            target_domains=[active_domain or "properties"],
            operation="search",
        )

    # =========================================================================
    # 3. OPEN-ENDED ANALYTICAL QUERY UNDERSTANDING
    # =========================================================================

    # A. Distinct Governorate Count (Section 5 Example)
    # "في كام محافظة عندنا فيها حاليا عقارات؟" / "كم محافظة" / "عدد المحافظات" / "how many governorates"
    if any(k in norm for k in ["كام محافظه", "كم محافظه", "في كام محافظه", "في كم محافظه", "عدد المحافظات", "how many governorates"]):
        changes = []
        if any(k in norm for k in ["متاح", "حاليا", "available", "currently", "نشط"]):
            changes.append(FilterChange(operation="add", domain="properties", field="availability", operator="equals", value="available", data_type="enum", label="Availability", display_value="Available", icon="🟢"))
        return CoreChatAIProposal(
            schema_version="2.0",
            intent="aggregate",
            domain="properties",
            target_domains=["properties"],
            operation="count_distinct",
            target_field="governorate",
            group_by_fields=["governorate"],
            include_breakdown=True,
            filter_changes=changes,
        )

    # B. Distinct Cities Count
    # "في كام مدينة عندنا عقارات؟" / "how many cities have properties"
    if any(k in norm for k in ["كام مدينه", "كم مدينه", "في كام مدينه", "في كم مدينه", "عدد المدن", "how many cities"]):
        return CoreChatAIProposal(
            schema_version="2.0",
            intent="aggregate",
            domain="properties",
            target_domains=["properties"],
            operation="count_distinct",
            target_field="city",
            group_by_fields=["city"],
            include_breakdown=True,
        )

    # C. City Ranking (Most properties / apartments in a city)
    # "ايه اكتر مدينة عندنا فيها شقق؟" / "which city has the most apartments"
    if any(k in norm for k in ["اكتر مدينه", "اكثر مدينه", "انهي مدينه", "which city has the most"]):
        p_type = extract_property_type(user_text) or "apartment"
        return CoreChatAIProposal(
            schema_version="2.0",
            intent="rank",
            domain="properties",
            target_domains=["properties"],
            operation="group_by",
            target_field="city",
            group_by_fields=["city"],
            order_by="count",
            order_direction="desc",
            limit=1,
            include_breakdown=True,
            filter_changes=[FilterChange(operation="add", domain="properties", field="property_type", operator="equals", value=p_type, data_type="enum", label="Type", display_value=p_type.capitalize(), icon="🏢")],
        )

    # D. Governorate Ranking (Which governorate has the most properties)
    # "أنهي محافظة فيها أكبر عدد عقارات؟" / "which governorate has the most properties"
    if any(k in norm for k in ["انهي محافظه فيها اكبر", "اكتر محافظه فيها عقارات", "اكثر محافظه فيها عقارات", "which governorate has the most properties"]):
        return CoreChatAIProposal(
            schema_version="2.0",
            intent="rank",
            domain="properties",
            target_domains=["properties"],
            operation="group_by",
            target_field="governorate",
            group_by_fields=["governorate"],
            order_by="count",
            order_direction="desc",
            limit=1,
            include_breakdown=True,
        )

    # E. Property Distribution Across Governorates
    # "ايه توزيع العقارات على المحافظات؟" / "كام عقار متاح حاليا في كل محافظة؟" / "property distribution"
    if any(k in norm for k in ["توزيع العقارات على المحافظات", "توزيع العقارات علي المحافظات", "توزيع العقارات", "في كل محافظه", "في كل محافظة", "property distribution across governorates", "property distribution"]):
        changes = []
        if any(k in norm for k in ["متاح", "حاليا", "available"]):
            changes.append(FilterChange(operation="add", domain="properties", field="availability", operator="equals", value="available", data_type="enum", label="Availability", display_value="Available", icon="🟢"))
        return CoreChatAIProposal(
            schema_version="2.0",
            intent="aggregate",
            domain="properties",
            target_domains=["properties"],
            operation="distribution",
            target_field="governorate",
            group_by_fields=["governorate"],
            include_breakdown=True,
            filter_changes=changes,
        )

    # F. Average Price per Meter
    # "متوسط سعر المتر" / "what is the average price per meter"
    if any(k in norm for k in ["متوسط سعر المتر", "متوسط سعر متر", "average price per meter", "average price/m2"]):
        changes = []
        p_type = extract_property_type(user_text)
        if p_type:
            changes.append(FilterChange(operation="add", domain="properties", field="property_type", operator="equals", value=p_type, data_type="enum", label="Type", display_value=p_type.capitalize(), icon="🏢"))
        return CoreChatAIProposal(
            schema_version="2.0",
            intent="aggregate",
            domain="properties",
            target_domains=["properties"],
            operation="avg",
            target_field="price_per_meter",
            include_breakdown=False,
            filter_changes=changes,
        )

    # G. Average Property Price
    # "متوسط سعر العقارات عندنا كام؟" / "what is the average property price"
    if any(k in norm for k in ["متوسط سعر العقارات", "متوسط السعر", "متوسط اسعار", "average property price", "average price"]):
        changes = []
        p_type = extract_property_type(user_text)
        if p_type:
            changes.append(FilterChange(operation="add", domain="properties", field="property_type", operator="equals", value=p_type, data_type="enum", label="Type", display_value=p_type.capitalize(), icon="🏢"))
        return CoreChatAIProposal(
            schema_version="2.0",
            intent="aggregate",
            domain="properties",
            target_domains=["properties"],
            operation="avg",
            target_field="price",
            include_breakdown=False,
            filter_changes=changes,
        )

    # G. Maximum / Highest Property Price
    # "اعلى سعر عقار" / "highest property price" / "max price"
    if any(k in norm for k in [
        "اعلى سعر", "أعلى سعر", "اعلي سعر", "أعلي سعر",
        "اغلى عقار", "اغلي عقار", "أغلى عقار", "أغلي عقار",
        "highest property price", "highest price", "maximum price", "max price"
    ]):
        return CoreChatAIProposal(
            schema_version="2.0",
            intent="aggregate",
            domain="properties",
            target_domains=["properties"],
            operation="max",
            target_field="price",
            include_breakdown=False,
        )

    # H. Percentage of Inventory (e.g. Apartments)
    # "نسبة الشقق" / "what percentage of inventory consists of apartments"
    if any(k in norm for k in ["نسبه الشقق", "نسبة الشقق", "percentage of inventory", "percentage of apartments"]):
        return CoreChatAIProposal(
            schema_version="2.0",
            intent="aggregate",
            domain="properties",
            target_domains=["properties"],
            operation="percentage",
            target_field="property_type",
            filter_changes=[FilterChange(operation="add", domain="properties", field="property_type", operator="equals", value="apartment", data_type="enum", label="Type", display_value="Apartment", icon="🏢")],
        )

    # I. Counting Properties by Category / Criteria
    # "عندنا كام عقار متاح للبيع؟" / "how many available properties for sale"
    if any(k in norm for k in ["كام عقار متاح للبيع", "كم عقار متاح للبيع", "عدد العقارات المتاحه للبيع", "how many available properties for sale"]):
        return CoreChatAIProposal(
            schema_version="2.0",
            intent="count",
            domain="properties",
            target_domains=["properties"],
            operation="count",
            filter_changes=[
                FilterChange(operation="add", domain="properties", field="availability", operator="equals", value="available", data_type="enum", label="Availability", display_value="Available", icon="🟢"),
                FilterChange(operation="add", domain="properties", field="transaction", operator="equals", value="sale", data_type="enum", label="Purpose", display_value="For Sale", icon="🏷️"),
            ],
        )

    # "كام عقار بين 2 مليون و 5 مليون" / "how many properties between 2M and 5M"
    p_range = extract_price_range(user_text)
    if p_range and any(k in norm for k in ["كام عقار", "كم عقار", "how many properties"]):
        min_p, max_p = p_range
        return CoreChatAIProposal(
            schema_version="2.0",
            intent="count",
            domain="properties",
            target_domains=["properties"],
            operation="count",
            filter_changes=[
                FilterChange(operation="add", domain="properties", field="price_min", operator="gte", value=min_p, data_type="number", label="Min Price", display_value=f"{min_p:,.0f} EGP", icon="💰"),
                FilterChange(operation="add", domain="properties", field="price_max", operator="lte", value=max_p, data_type="number", label="Max Price", display_value=f"{max_p:,.0f} EGP", icon="💰"),
            ],
        )

    # J. Customer Demand Analytics
    # "كام عميل ميزانيته فوق 5 مليون؟" / "how many customers have a budget exceeding 5M"
    if any(k in norm for k in [
        "ميزانيته فوق 5 مليون", "ميزانيته اعلى من 5 مليون", "ميزانيته اعلي من 5 مليون",
        "ميزانيه فوق 5 مليون", "ميزانية فوق 5 مليون", "budget exceeding 5m", "budget over 5m"
    ]):
        return CoreChatAIProposal(
            schema_version="2.0",
            intent="count",
            domain="demand",
            target_domains=["demand"],
            operation="count",
            target_field="budget_max",
            filter_changes=[FilterChange(operation="add", domain="demand", field="budget_max", operator="gte", value=5000000.0, data_type="number", label="Min Budget", display_value="5,000,000 EGP", icon="💰")],
        )

    # "كام عميل بيدوروا على شقق" / "how many customers are looking for apartments"
    if any(k in norm for k in [
        "بيدوروا على شقق", "بيدوروا علي شقق", "بيدور علي شقق", "بيدور على شقق",
        "يبحثون عن شقق", "يبحث عن شقق", "يدوروا على شقق", "يدوروا علي شقق",
        "شقق للعملاء", "looking for apartments", "seeking apartments"
    ]) or (any(c in norm for c in ["عميل", "عملاء", "customers", "clients"]) and any(b in norm for b in ["بيدور", "بيدوروا", "يبحث", "يبحثون", "عايز", "عايزين", "محتاج", "محتاجين", "looking for"]) and any(s in norm for s in ["شقق", "شقه", "شقة", "apartments", "apartment"])):
        return CoreChatAIProposal(
            schema_version="2.0",
            intent="count",
            domain="demand",
            target_domains=["demand"],
            operation="count",
            target_field="property_type",
            filter_changes=[FilterChange(operation="add", domain="demand", field="property_type", operator="equals", value="apartment", data_type="enum", label="Type", display_value="Apartment", icon="🏢")],
        )

    # "ايه اكتر نوع عقار العملاء بيدوروا عليه؟" / "most demanded property type"
    if any(k in norm for k in ["اكتر نوع عقار العملاء بيدوروا عليه", "اكثر نوع عقار مطلوب", "most common property type demanded", "highest demand property type"]):
        return CoreChatAIProposal(
            schema_version="2.0",
            intent="rank",
            domain="demand",
            target_domains=["demand"],
            operation="group_by",
            target_field="property_type",
            group_by_fields=["property_type"],
            order_by="count",
            order_direction="desc",
            limit=1,
            include_breakdown=True,
        )

    # "ايه المناطق اللي الطلب عليها عالي والمخزون فيها قليل؟" / "unmet demand" / "inventory deficit"
    if any(k in norm for k in ["الطلب عليها عالي والمخزون فيها قليل", "الطلب عالي والمخزون قليل", "نقص المخزون", "عجز المخزون", "unmet demand", "inventory deficit", "no available inventory match"]):
        return CoreChatAIProposal(
            schema_version="2.0",
            intent="compare",
            domain="demand",
            target_domains=["demand"],
            operation="unmet_demand",
            include_breakdown=True,
        )

    # "ايه المناطق الاكثر طلبا" / "locations have highest demand"
    if any(k in norm for k in ["المناطق الاكثر طلبا", "اكتر مناطق عليها طلب", "highest demand locations", "locations have the highest demand"]):
        return CoreChatAIProposal(
            schema_version="2.0",
            intent="rank",
            domain="demand",
            target_domains=["demand"],
            operation="group_by",
            target_field="city",
            group_by_fields=["city"],
            order_by="count",
            order_direction="desc",
            limit=5,
            include_breakdown=True,
        )

    # "متوسط ميزانية العملاء" / "most common customer budget"
    if any(k in norm for k in ["متوسط ميزانيه العملاء", "متوسط ميزانية العملاء", "most common customer budget", "common customer budget"]):
        return CoreChatAIProposal(
            schema_version="2.0",
            intent="aggregate",
            domain="demand",
            target_domains=["demand"],
            operation="avg",
            target_field="budget_max",
            include_breakdown=False,
        )

    # K. Agent Analytics
    # "مين اكتر وكيل عنده مهام معلقة؟" / "which agent has the most pending tasks"
    if any(k in norm for k in ["عنده مهام معلقه", "عنده مهام معلقة", "عنده تاسكات", "most pending tasks"]):
        return CoreChatAIProposal(
            schema_version="2.0",
            intent="rank",
            domain="agents",
            target_domains=["agents"],
            operation="rank",
            target_field="pending_tasks",
            order_by="count",
            order_direction="desc",
            limit=1,
            include_breakdown=True,
        )

    # "مين اسرع وكيل في الرد" / "fastest human response time"
    if any(k in norm for k in ["اسرع وكيل", "اسرع وكيل في الرد", "fastest human response time", "fastest response"]):
        return CoreChatAIProposal(
            schema_version="2.0",
            intent="rank",
            domain="agents",
            target_domains=["agents"],
            operation="rank",
            target_field="response_time",
            order_by="value",
            order_direction="asc",
            limit=1,
            include_breakdown=True,
        )

    # "كام عميل مسند لكل وكيل" / "how many customers are assigned to each agent"
    if any(k in norm for k in ["عميل مسند لكل وكيل", "عملاء كل وكيل", "assigned to each agent", "customers per agent"]):
        return CoreChatAIProposal(
            schema_version="2.0",
            intent="aggregate",
            domain="agents",
            target_domains=["agents"],
            operation="group_by",
            target_field="assigned_clients",
            group_by_fields=["agent"],
            include_breakdown=True,
        )

    # L. Communication Analytics
    # "توزيع المحادثات غير الردود عليها" / "distribution of unanswered conversations"
    if any(k in norm for k in ["توزيع المحادثات غير", "توزيع المحادثات بدون رد", "distribution of unanswered conversations"]):
        return CoreChatAIProposal(
            schema_version="2.0",
            intent="aggregate",
            domain="messages",
            target_domains=["messages"],
            operation="distribution",
            target_field="agent",
            group_by_fields=["agent"],
            include_breakdown=True,
            filter_changes=[FilterChange(operation="add", domain="messages", field="unanswered", operator="equals", value="true", data_type="enum", label="Unanswered", display_value="Unanswered", icon="⏳")],
        )

    # "كام محادثة مستنية رد بشري" / "how many conversations are awaiting a human response"
    if any(k in norm for k in ["مستنيه رد", "مستنية رد", "awaiting a human response", "awaiting response", "waiting response"]):
        return CoreChatAIProposal(
            schema_version="2.0",
            intent="count",
            domain="messages",
            target_domains=["messages"],
            operation="count",
            filter_changes=[FilterChange(operation="add", domain="messages", field="unanswered", operator="equals", value="true", data_type="enum", label="Unanswered", display_value="Awaiting Reply", icon="⏳")],
        )

    # "كام رد ارسله كل وكيل اليوم" / "how many replies did each agent send today"
    if any(k in norm for k in ["رد ارسله كل وكيل اليوم", "ردود الوكلاء اليوم", "replies did each agent send today"]):
        return CoreChatAIProposal(
            schema_version="2.0",
            intent="aggregate",
            domain="messages",
            target_domains=["messages"],
            operation="group_by",
            target_field="agent",
            group_by_fields=["agent"],
            include_breakdown=True,
            filter_changes=[
                FilterChange(operation="add", domain="messages", field="direction", operator="equals", value="out", data_type="enum", label="Direction", display_value="Outbound", icon="🔄"),
                FilterChange(operation="add", domain="messages", field="date", operator="equals", value="today", data_type="date", label="Date", display_value="Today", icon="📅"),
            ],
        )

    # "كام رد الي تم ارساله" / "how many automated replies were sent"
    if any(k in norm for k in ["رد الي", "رد آلي", "automated replies"]):
        return CoreChatAIProposal(
            schema_version="2.0",
            intent="count",
            domain="messages",
            target_domains=["messages"],
            operation="count",
            filter_changes=[FilterChange(operation="add", domain="messages", field="source", operator="equals", value="auto", data_type="enum", label="Source", display_value="Automated", icon="🤖")],
        )

    # "وريني العملاء اللي لسه مستنيين رد من الوكيل المسؤول عنهم" / "customers awaiting response from assigned agent"
    if any(k in norm for k in ["مستنيين رد من الوكيل", "مستنيين رد", "waiting for agent reply", "awaiting agent"]):
        return CoreChatAIProposal(
            schema_version="2.0",
            intent="search",
            domain="messages",
            target_domains=["messages"],
            operation="search",
            filter_changes=[FilterChange(operation="add", domain="messages", field="unanswered", operator="equals", value="true", data_type="enum", label="Status", display_value="Awaiting Response", icon="⏳")],
        )

    # =========================================================================
    # 4. STANDARD RECORD FILTERING & RETRIEVAL (BACKWARDS-COMPATIBILITY)
    # =========================================================================

    target_domain = None
    if any(k in norm for k in ["رسائل", "شات", "محادثات", "غير مقروءه", "غير مقروء", "واتساب", "لم يرد", "بدون رد", "messages", "message", "chat", "unread", "whatsapp", "unanswered"]):
        target_domain = "messages"
    elif any(k in norm for k in ["مهام", "مهمه", "مهامي", "تاسك", "تاسكات", "معلقه", "متأخره", "متابعات", "task", "tasks", "todo", "follow up", "overdue"]):
        target_domain = "tasks"
    elif any(k in norm for k in ["طلب", "طلبات", "الطلب", "مطلوبة", "عجز", "demand"]):
        target_domain = "demand"
    elif any(k in norm for k in ["سرعة الرد", "معدل الرد", "وكيل", "وكلاء", "agents", "workload"]):
        target_domain = "agents"
    elif any(k in norm for k in ["عملاء", "عميل", "جهات اتصال", "contact", "contacts", "client", "clients", "lead"]):
        target_domain = "contacts"
    elif any(k in norm for k in ["عقار", "عقارات", "شقه", "شقق", "فيلا", "فلل", "دوبلكس", "مكتب", "شاليه", "محل", "property", "properties", "apartment", "villa", "هات", "وريني"]):
        target_domain = "properties"
    else:
        target_domain = active_domain or "properties"

    changes: List[FilterChange] = []

    # Domain-specific filters
    if target_domain == "messages":
        if any(k in norm for k in ["غير مقروءه", "غير مقروء", "unread"]):
            changes.append(FilterChange(operation="add", domain="messages", field="read_state", operator="equals", value="unread", data_type="enum", label="Status", display_value="Unread", icon="📩"))

    elif target_domain == "tasks":
        if any(k in norm for k in ["متأخره", "متأخرة", "متأخر", "overdue"]):
            changes.append(FilterChange(operation="add", domain="tasks", field="overdue", operator="equals", value="true", data_type="enum", label="Status", display_value="Overdue", icon="⚠️"))
        elif any(k in norm for k in ["معلقه", "مفتوحه", "open", "pending"]):
            changes.append(FilterChange(operation="add", domain="tasks", field="status", operator="equals", value="open", data_type="enum", label="Task Status", display_value="Open", icon="⚡"))

    elif target_domain == "contacts":
        # Removals
        if any(k in norm for k in ["remove city", "امسح المدينه"]):
            changes.append(FilterChange(operation="remove", domain="contacts", field="city", operator="equals", value=""))

    elif target_domain == "properties":
        # Removals
        if any(k in norm for k in ["remove price", "امسح السعر", "شيل السعر", "بدون سعر"]):
            changes.append(FilterChange(operation="remove", domain="properties", field="price", operator="lte", value=0))
        if any(k in norm for k in ["remove area", "امسح المساحه", "شيل المساحه", "بدون مساحه"]):
            changes.append(FilterChange(operation="remove", domain="properties", field="area", operator="gte", value=0))

        # Property type
        p_type = extract_property_type(user_text)
        if p_type:
            changes.append(
                FilterChange(
                    operation="add",
                    domain="properties",
                    field="property_type",
                    operator="equals",
                    value=p_type,
                    data_type="enum",
                    label="Type",
                    display_value=p_type.capitalize(),
                    icon="🏢",
                )
            )

        # Transaction
        tx = extract_transaction(user_text)
        if tx:
            changes.append(
                FilterChange(
                    operation="add",
                    domain="properties",
                    field="transaction",
                    operator="equals",
                    value=tx,
                    data_type="enum",
                    label="Purpose",
                    display_value="For Sale" if tx == "sale" else "For Rent",
                    icon="🏷️",
                )
            )

        # Price (range first, then single-bound price)
        price_range = extract_price_range(user_text)
        if price_range:
            lo_p, hi_p = price_range
            changes.append(
                FilterChange(
                    operation="add",
                    domain="properties",
                    field="price",
                    operator="between",
                    value=[lo_p, hi_p],
                    data_type="number",
                    label="Price",
                    display_value=f"{int(round(lo_p)):,}–{int(round(hi_p)):,} EGP",
                    icon="💰",
                )
            )
        else:
            price_tuple = extract_price(user_text)
            if price_tuple:
                op, val = price_tuple
                field_name = "price_min" if op == "gte" else "price_max" if op == "lte" else "price"
                label = "Min Price" if op == "gte" else "Max Price" if op == "lte" else "Price"
                changes.append(
                    FilterChange(
                        operation="add",
                        domain="properties",
                        field=field_name,
                        operator=op,
                        value=val,
                        data_type="number",
                        label=label,
                        display_value=f"{val:,.0f} EGP",
                        icon="💰",
                    )
                )

        # Bedrooms
        beds = extract_bedrooms(user_text)
        if beds is not None:
            changes.append(
                FilterChange(
                    operation="add",
                    domain="properties",
                    field="bedrooms",
                    operator="gte",
                    value=beds,
                    data_type="number",
                    label="Bedrooms",
                    display_value=f"{beds}+ Beds",
                    icon="🛏️",
                )
            )

        # Bathrooms
        baths = extract_bathrooms(user_text)
        if baths is not None:
            changes.append(
                FilterChange(
                    operation="add",
                    domain="properties",
                    field="bathrooms",
                    operator="gte",
                    value=baths,
                    data_type="number",
                    label="Bathrooms",
                    display_value=f"{baths}+ Baths",
                    icon="🚿",
                )
            )

        # Floor (الدور)
        floor_res = extract_floor(user_text)
        if floor_res:
            fl_op, fl_val = floor_res
            changes.append(
                FilterChange(
                    operation="add",
                    domain="properties",
                    field="floor",
                    operator=fl_op,
                    value=fl_val,
                    data_type="number" if fl_op in ("between", "gte", "lte") else "text",
                    label="Floor",
                    display_value="أرضي" if fl_val == "G" else (f"{fl_val[0]}–{fl_val[1]}" if isinstance(fl_val, list) else str(fl_val)),
                    icon="🏢",
                )
            )

        # Furnishing (الفرش)
        furn = extract_furnishing(user_text)
        if furn:
            changes.append(
                FilterChange(
                    operation="add",
                    domain="properties",
                    field="furnishing",
                    operator="equals",
                    value=furn,
                    data_type="enum",
                    label="Furnishing",
                    display_value=furn,
                    icon="🛋️",
                )
            )

        # Availability (الحالة)
        avail = extract_availability(user_text)
        if avail:
            changes.append(
                FilterChange(
                    operation="add",
                    domain="properties",
                    field="availability",
                    operator="equals",
                    value=avail,
                    data_type="enum",
                    label="Availability",
                    display_value=avail,
                    icon="🟢",
                )
            )

        # Status (حالة النشر)
        st_val = extract_status(user_text)
        if st_val:
            changes.append(
                FilterChange(
                    operation="add",
                    domain="properties",
                    field="status",
                    operator="equals",
                    value=st_val,
                    data_type="enum",
                    label="Status",
                    display_value=st_val,
                    icon="⚡",
                )
            )

        # Currency
        curr = extract_currency(user_text)
        if curr:
            changes.append(
                FilterChange(
                    operation="add",
                    domain="properties",
                    field="currency",
                    operator="equals",
                    value=curr,
                    data_type="enum",
                    label="Currency",
                    display_value=curr,
                    icon="💱",
                )
            )

        # Canonical Property Code
        pcode = extract_property_code(user_text)
        if pcode:
            changes.append(
                FilterChange(
                    operation="add",
                    domain="properties",
                    field="code",
                    operator="equals",
                    value=pcode,
                    data_type="text",
                    label="Code",
                    display_value=pcode,
                    icon="#️⃣",
                )
            )

        # Source
        src = extract_source(user_text)
        if src:
            changes.append(
                FilterChange(
                    operation="add",
                    domain="properties",
                    field="source",
                    operator="contains",
                    value=src,
                    data_type="text",
                    label="Source",
                    display_value=src,
                    icon="🔗",
                )
            )

        # Media presence
        has_media = extract_has_media(user_text)
        if has_media is not None:
            changes.append(
                FilterChange(
                    operation="add",
                    domain="properties",
                    field="has_media",
                    operator="equals",
                    value=has_media,
                    data_type="boolean",
                    label="Media",
                    display_value="بصور" if has_media else "بدون صور",
                    icon="🖼️",
                )
            )

        # Sub-Inventory match (from live inventories table scoped to actor)
        inv_match = extract_inventory_filter(user_text, actor=actor)
        if inv_match:
            changes.append(
                FilterChange(
                    operation="add",
                    domain="properties",
                    field="inventory",
                    operator="equals",
                    value=inv_match,
                    data_type="text",
                    label="Inventory",
                    display_value=inv_match,
                    icon="📦",
                )
            )

        # Area (range first, then single-bound / exact)
        area_range = extract_area_range(user_text)
        if area_range:
            lo_a, hi_a = area_range
            lo_disp = int(lo_a) if lo_a.is_integer() else lo_a
            hi_disp = int(hi_a) if hi_a.is_integer() else hi_a
            changes.append(
                FilterChange(
                    operation="add",
                    domain="properties",
                    field="area",
                    operator="between",
                    value=[lo_a, hi_a],
                    data_type="number",
                    label="Area",
                    display_value=f"{lo_disp}–{hi_disp} m²",
                    icon="📐",
                )
            )
        else:
            area_tuple = extract_area(user_text)
            if area_tuple:
                a_op, a_val = area_tuple
                a_disp = int(a_val) if a_val.is_integer() else a_val
                disp = f"{a_disp}+ m²" if a_op == "gte" else f"≤ {a_disp} m²" if a_op == "lte" else f"{a_disp} m²"
                changes.append(
                    FilterChange(
                        operation="add",
                        domain="properties",
                        field="area",
                        operator=a_op,
                        value=a_val,
                        data_type="number",
                        label="Area",
                        display_value=disp,
                        icon="📐",
                    )
                )

        # Price per meter
        m_ppm = re.search(r"(?:سعر المتر|سعر متر|المتر بـ?|المتر)\s*(?:اقل من|تحت|حد اقصي)?\s*(\d+(?:\.\d+)?)\s*(الف|الاف)?", norm)
        if m_ppm:
            val = float(m_ppm.group(1))
            if m_ppm.group(2) or val < 1000:
                val *= 1_000
            changes.append(
                FilterChange(
                    operation="add",
                    domain="properties",
                    field="price_per_meter",
                    operator="lte",
                    value=val,
                    data_type="number",
                    label="Max Price/m²",
                    display_value=f"{val:,.0f} EGP/m²",
                    icon="📏",
                )
            )

        # Down payment
        m_down = re.search(r"(?:مقدم|مقدمه|دفعه اولي|دفعة أولى)\s*(?:اقل من|تحت|حد اقصي)?\s*(\d+(?:\.\d+)?)\s*(مليون|ملايين|الف|الاف)?", norm)
        if m_down:
            val = float(m_down.group(1))
            unit = m_down.group(2) or ""
            if "مليون" in unit or "ملايين" in unit:
                val *= 1_000_000
            elif "الف" in unit or "الاف" in unit or val < 1000:
                val *= 1_000
            changes.append(
                FilterChange(
                    operation="add",
                    domain="properties",
                    field="down_payment",
                    operator="lte",
                    value=val,
                    data_type="number",
                    label="Max Down Payment",
                    display_value=f"{val:,.0f} EGP",
                    icon="💵",
                )
            )

        # Installments
        m_inst = re.search(r"(?:تقسيط|قسط|علي|على)\s*(\d+)\s*(?:سنين|سنوات|سنه|سنة)", norm)
        if m_inst:
            years = int(m_inst.group(1))
            changes.append(
                FilterChange(
                    operation="add",
                    domain="properties",
                    field="installments_years",
                    operator="gte",
                    value=years,
                    data_type="number",
                    label="Min Installments",
                    display_value=f"{years}+ Years",
                    icon="📅",
                )
            )

        # Delivery
        if any(k in norm for k in ["استلام فوري", "فوري"]):
            changes.append(
                FilterChange(
                    operation="add",
                    domain="properties",
                    field="delivery_year",
                    operator="equals",
                    value="فوري",
                    data_type="text",
                    label="Delivery",
                    display_value="Immediate",
                    icon="🔑",
                )
            )
        else:
            m_deliv = re.search(r"استلام\s*(?:سنه|سنة)?\s*(20\d\d)", norm)
            if m_deliv:
                yr = m_deliv.group(1)
                changes.append(
                    FilterChange(
                        operation="add",
                        domain="properties",
                        field="delivery_year",
                        operator="equals",
                        value=yr,
                        data_type="text",
                        label="Delivery Year",
                        display_value=yr,
                        icon="🔑",
                    )
                )

        # Finishing level (مستوى التشطيب) — order matters: unfinished/specific phrases before general "تشطيب"
        finishing_rules = [
            (["مش متشطبه", "مش متشطب", "غير متشطبه", "غير متشطب", "من غير تشطيب", "بدون تشطيب", "unfinished"], "in", ["على الطوب", "على الأحمر", "محارة"]),
            (["على الطوب", "علي الطوب", "ع الطوب", "طوب احمر", "على الاحمر", "علي الاحمر", "ع الاحمر", "core and shell", "red brick"], "in", ["على الطوب", "على الأحمر"]),
            (["محاره", "محارة", "على المحاره", "علي المحاره", "ع المحاره"], "equals", "محارة"),
            (["الترا سوبر لوكس", "الترا لوكس", "هاي لوكس", "اكسترا سوبر لوكس", "ultra super lux", "ultra lux"], "in", ["الترا سوبر لوكس", "سوبر لوكس"]),
            (["سوبر لوكس", "سوبرلوكس", "تشطيب سوبر", "super lux", "superlux"], "equals", "سوبر لوكس"),
            (["3/4 تشطيب", "٣/٤ تشطيب", "تلات اربع تشطيب", "تلت اربع تشطيب", "ثلاث ارباع تشطيب", "ثلاثه ارباع تشطيب", "3 ارباع تشطيب", "3/4 finishing"], "equals", "3/4 تشطيب"),
            (["نصف تشطيب", "نص تشطيب", "semi finished", "semi-finished", "half finished"], "equals", "نصف تشطيب"),
            (["مفروش بالكامل"], "equals", "مفروش بالكامل"),
            (["تشطيب لوكس", "لوكس", "lux"], "equals", "لوكس"),
            (["تشطيب كامل", "متشطبه", "متشطب", "متشطبين", "كامل التشطيب", "كامله التشطيب", "بالتشطيب", "فيها تشطيب", "تشطيب عالي", "تشطيب ممتاز", "تشطيب فاخر", "تشطيب جديد", "تشطيب حديث", "fully finished", "finished"], "in", ["لوكس", "سوبر لوكس", "الترا سوبر لوكس"]),
        ]
        matched_finishing = False
        for kws, f_op, f_val in finishing_rules:
            if any(normalize_text(k) in norm for k in kws):
                disp_fin = (
                    "بدون تشطيب" if isinstance(f_val, list) and "على الطوب" in f_val
                    else "تشطيب كامل" if isinstance(f_val, list)
                    else str(f_val)
                )
                changes.append(
                    FilterChange(
                        operation="add",
                        domain="properties",
                        field="finishing",
                        operator=f_op,
                        value=f_val,
                        data_type="text",
                        label="Finishing",
                        display_value=disp_fin,
                        icon="🎨",
                    )
                )
                matched_finishing = True
                break
        # Standalone "تشطيب" (e.g. "شقة تشطيب") when no specific level was mentioned
        if not matched_finishing and re.search(r"(?<![\u0600-\u06FF])(?:ب)?تشطيب(?![\u0600-\u06FF])", norm):
            changes.append(
                FilterChange(
                    operation="add",
                    domain="properties",
                    field="finishing",
                    operator="in",
                    value=["لوكس", "سوبر لوكس", "الترا سوبر لوكس"],
                    data_type="text",
                    label="Finishing",
                    display_value="تشطيب كامل",
                    icon="🎨",
                )
            )

        # Utility meters (العدادات) — only emit `meters` when DB doesn't exclusively use `utilities`
        live_cf_keys = {c.key.lower() for c in get_visible_custom_fields(actor)}
        use_legacy_meters = ("meters" in live_cf_keys) or ("utilities" not in live_cf_keys)
        if use_legacy_meters:
            meters_wanted: List[str] = []
            if any(k in norm for k in ["عدادات كامله", "كامله العدادات", "كامل العدادات", "كل العدادات", "جميع العدادات", "all meters", "full meters"]):
                meters_wanted = ["عداد الكهربا", "عداد الميه", "عداد الغاز"]
            else:
                if any(k in norm for k in ["عداد ميه", "عداد مياه", "عداد ماء", "ميه", "مياه", "water meter"]):
                    meters_wanted.append("عداد الميه")
                if any(k in norm for k in ["عداد غاز", "غاز طبيعي", "غاز", "gas meter"]):
                    meters_wanted.append("عداد الغاز")
                if any(k in norm for k in ["عداد كهربا", "عداد كهرباء", "كهربا", "كهرباء", "كودي", "electricity meter"]):
                    meters_wanted.append("عداد الكهربا")

            if meters_wanted:
                m_op = "in" if len(meters_wanted) > 1 else "contains"
                m_val: Any = meters_wanted if len(meters_wanted) > 1 else meters_wanted[0]
                changes.append(
                    FilterChange(
                        operation="add",
                        domain="properties",
                        field="meters",
                        operator=m_op,
                        value=m_val,
                        data_type="text",
                        label="Meters",
                        display_value=", ".join(meters_wanted),
                        icon="⚡",
                    )
                )

        # Building construction year (سنة البناء)
        m_yr_between = re.search(
            r"(?:مباني|بناء|انشاء|سنه البناء|سنة البناء|built)\s*(?:من|بين)?\s*((?:19|20)\d{2})\s*(?:ل|الى|إلى|و|-)\s*((?:19|20)\d{2})",
            norm,
        )
        m_yr_gte = re.search(
            r"(?:مباني|بناء|انشاء|سنه البناء|سنة البناء|built)\s*(?:بعد|من|فوق|احدث من|أحدث من|after|since|from)\s*((?:19|20)\d{2})",
            norm,
        )
        m_yr_lte = re.search(
            r"(?:مباني|بناء|انشاء|سنه البناء|سنة البناء|built)\s*(?:قبل|تحت|اقدم من|أقدم من|before|until)\s*((?:19|20)\d{2})",
            norm,
        )
        m_yr_eq = re.search(
            r"(?:مباني|بناء|انشاء|سنه البناء|سنة البناء|built(?:\s+in)?)\s*(?:سنه|عام|in)?\s*((?:19|20)\d{2})",
            norm,
        )
        if m_yr_between:
            y1, y2 = int(m_yr_between.group(1)), int(m_yr_between.group(2))
            lo_y, hi_y = min(y1, y2), max(y1, y2)
            changes.append(
                FilterChange(
                    operation="add",
                    domain="properties",
                    field="build_year",
                    operator="between",
                    value=[lo_y, hi_y],
                    data_type="number",
                    label="Build Year",
                    display_value=f"{lo_y}–{hi_y}",
                    icon="🏗️",
                )
            )
        elif m_yr_gte:
            yr = int(m_yr_gte.group(1))
            changes.append(
                FilterChange(
                    operation="add",
                    domain="properties",
                    field="build_year",
                    operator="gte",
                    value=yr,
                    data_type="number",
                    label="Build Year",
                    display_value=f"{yr}+",
                    icon="🏗️",
                )
            )
        elif m_yr_lte:
            yr = int(m_yr_lte.group(1))
            changes.append(
                FilterChange(
                    operation="add",
                    domain="properties",
                    field="build_year",
                    operator="lte",
                    value=yr,
                    data_type="number",
                    label="Build Year",
                    display_value=f"≤ {yr}",
                    icon="🏗️",
                )
            )
        elif m_yr_eq:
            yr = int(m_yr_eq.group(1))
            changes.append(
                FilterChange(
                    operation="add",
                    domain="properties",
                    field="build_year",
                    operator="equals",
                    value=yr,
                    data_type="number",
                    label="Build Year",
                    display_value=str(yr),
                    icon="🏗️",
                )
            )
        elif any(k in norm for k in ["مباني حديثه", "بناء حديث", "عماير حديثه", "newly built"]):
            changes.append(
                FilterChange(
                    operation="add",
                    domain="properties",
                    field="build_year",
                    operator="gte",
                    value=2018,
                    data_type="number",
                    label="Build Year",
                    display_value="2018+",
                    icon="🏗️",
                )
            )

        # Dynamic custom fields across all 13 Basit CRM FIELD_TYPES (RBAC-filtered by actor)
        dynamic_cf_changes = extract_dynamic_custom_filters(user_text, actor=actor)
        if dynamic_cf_changes:
            changes.extend(dynamic_cf_changes)

    return CoreChatAIProposal(
        schema_version="2.0",
        intent="filter_update" if (active_filters and changes) else "search",
        domain=target_domain,
        target_domains=[target_domain],
        operation="search",
        filter_changes=changes,
    )


def interpret_query(
    user_text: str,
    active_domain: Optional[str] = None,
    active_filters: Optional[List[TypedFilter]] = None,
    actor: Any = None,
) -> CoreChatAIProposal:
    """Main interpreter entry point. Uses Gemini with dynamic schema awareness or deterministic fallback."""
    from app import services
    configured_model = services.get_setting("ai_model", "") or os.environ.get("GEMINI_MODEL", "")
    cfg = gemini.config(configured_model or None)

    # Auto-resolve capable Gemini model if key is present but model setting is empty
    if cfg.get("key") and not cfg.get("model"):
        global _RESOLVED_MODEL
        if not _RESOLVED_MODEL:
            try:
                available = gemini.discover_models(cfg["key"])
                _RESOLVED_MODEL = available[0] if available else "gemini-2.5-flash"
            except Exception:
                _RESOLVED_MODEL = "gemini-2.5-flash"
        cfg["model"] = _RESOLVED_MODEL

    if cfg.get("key") and cfg.get("model"):
        try:
            active_filters_json = [f.model_dump() for f in (active_filters or [])]
            user_payload = {
                "user_text": user_text,
                "active_domain": active_domain,
                "active_filters": active_filters_json,
            }
            prompt = build_system_prompt(actor=actor)
            raw = gemini.generate_json(cfg, prompt, json.dumps(user_payload, ensure_ascii=False))
            proposal = CoreChatAIProposal.model_validate(raw)
            return proposal
        except Exception as e:
            logger.warning("Gemini CoreChat interpretation failed: %s; falling back to rule-based parser.", e)

    return rule_based_interpret(user_text, active_domain=active_domain, active_filters=active_filters, actor=actor)
