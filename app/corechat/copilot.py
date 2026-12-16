"""CoreChat Stateless Conversational AI Copilot Engine.

Implements:
- Gemini Function/Tool Calling for flexible Egyptian Arabic, MSA, English, and mixed NLU.
- Strict stateless per-message execution (zero carried-over filter state across turns).
- Backend parameter normalization (abbreviations like '2م', Egyptian locations, property types, payment terms).
- Graceful out-of-context, greeting, and zero-result conversational handling in natural Arabic.
- Unified structured response contract:
    {
        "reply_text": "...",
        "applied_filters": [{"key": "...", "label": "..."}],
        "cards": [...],
        "suggested_queries": [...]
    }
"""
import copy
from datetime import datetime, timedelta
import logging
import os
import re
import time
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

_CAIRO_TZ = ZoneInfo("Africa/Cairo")

from app.integrations import gemini
from app.models import UserAccount
from .catalog import (
    CUSTOM_FIELD_TYPE_SPECS,
    OWNER_ONLY_CORE_FIELDS,
    PRIVATE_CORE_FIELDS,
    actor_can_view_private,
    format_dynamic_fields_for_copilot,
    get_visible_custom_fields,
    strip_custom_prefix,
)
from .executor import (
    QueryExecutor,
    _AVAILABILITY_AR,
    _FURNISHING_AR,
    _PROPERTY_TYPE_AR,
    _localize_location_ar,
)
from .geo import (
    EGYPTIAN_GOVERNORATES,
    EGYPTIAN_LOCALITIES,
    get_canonical_governorate,
    get_canonical_locality,
    is_governorate,
    norm_ar,
)
from .interpreter import rule_based_interpret
from .planner import QueryPlanner
from .schema import (
    AppliedFilter,
    CardAction,
    CardMetadataItem,
    CoreChatDomain,
    CoreChatResponse,
    ResultCard,
    TypedFilter,
)

logger = logging.getLogger(__name__)

_RESOLVED_MODEL: Optional[str] = None

# =============================================================================
# DEFAULT STARTER & SUGGESTION QUERIES (100% STANDALONE ARABIC)
# =============================================================================

DEFAULT_STARTER_QUERIES: List[str] = [
    "شقق متاحة في المنصورة بأقل من 2 مليون",
    "مين العملاء اللي منتظرين رد؟",
    "لخص لي الرسائل غير المقروءة",
    "ما هي مهامي المفتوحة اليوم؟",
]

# =============================================================================
# GEMINI FUNCTION / TOOL DECLARATIONS
# =============================================================================

CORECHAT_TOOLS: List[Dict[str, Any]] = [
    {
        "name": "search_properties",
        "description": (
            "Search real estate properties in CoreCRM. Use this whenever the user asks to find, "
            "show, or filter apartments, villas, duplexes, land, offices, commercial units, or "
            "any real estate listings by location, price, area, bedrooms, payment method (cash/installments), "
            "finishing, meters, build year, availability, or keywords like 'لقطة' (bargain/best price)."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "city_or_area": {
                    "type": "STRING",
                    "description": "City, district, or area name (e.g., 'El Mansora', 'Talkha', 'New Cairo', 'Maadi', 'شارع الجيش').",
                },
                "governorate": {
                    "type": "STRING",
                    "description": "Egyptian governorate name (e.g., 'Dakahlia', 'Cairo', 'Giza', 'Alexandria').",
                },
                "property_type": {
                    "type": "STRING",
                    "description": "Normalized type: apartment, house, basement, studio, office, villa, duplex, penthouse, chalet, townhouse, twin_house, commercial, clinic, building, land, warehouse.",
                },
                "transaction": {
                    "type": "STRING",
                    "description": "Transaction type: 'sale' or 'rent'.",
                },
                "min_price": {
                    "type": "NUMBER",
                    "description": "Strict minimum price in EGP (e.g., 'فوق مليون' -> 1000000).",
                },
                "max_price": {
                    "type": "NUMBER",
                    "description": "Strict maximum price in EGP (e.g., 'تحت 2م' -> 2000000).",
                },
                "target_price": {
                    "type": "NUMBER",
                    "description": (
                        "Approximate/target budget in EGP when the user says 'بمليون و نص', 'في حدود 2 مليون', "
                        "'حوالي 1.5 مليون', or 'شقة 2 مليون'. The backend will automatically apply a smart ±15% range "
                        "and sort by closest price."
                    ),
                },
                "min_area": {
                    "type": "NUMBER",
                    "description": "Strict minimum area in square meters.",
                },
                "max_area": {
                    "type": "NUMBER",
                    "description": "Strict maximum area in square meters.",
                },
                "target_area": {
                    "type": "NUMBER",
                    "description": "Approximate area in sqm (e.g., 'شقة 150 متر' -> 150; backend applies smart ±15% range).",
                },
                "bedrooms": {
                    "type": "INTEGER",
                    "description": "Minimum number of bedrooms.",
                },
                "max_bedrooms": {
                    "type": "INTEGER",
                    "description": "Maximum number of bedrooms.",
                },
                "bathrooms": {
                    "type": "INTEGER",
                    "description": "Minimum number of bathrooms.",
                },
                "max_bathrooms": {
                    "type": "INTEGER",
                    "description": "Maximum number of bathrooms.",
                },
                "max_price_per_meter": {
                    "type": "NUMBER",
                    "description": "Maximum price per square meter in EGP.",
                },
                "min_price_per_meter": {
                    "type": "NUMBER",
                    "description": "Minimum price per square meter in EGP.",
                },
                "min_down_payment": {
                    "type": "NUMBER",
                    "description": "Minimum down payment in EGP.",
                },
                "max_down_payment": {
                    "type": "NUMBER",
                    "description": "Maximum down payment in EGP.",
                },
                "min_installments_years": {
                    "type": "NUMBER",
                    "description": "Minimum installment years (supports decimals like 0.5 or 1.5).",
                },
                "max_installments_years": {
                    "type": "NUMBER",
                    "description": "Maximum installment years.",
                },
                "payment_type": {
                    "type": "STRING",
                    "description": "'cash' for كاش or 'installments' for تقسيط.",
                },
                "delivery_year": {
                    "type": "STRING",
                    "description": "Delivery year (e.g. '2026', '2027') or 'immediate' for فوري.",
                },
                "floor": {
                    "type": "STRING",
                    "description": "Floor level (e.g. 'G' for أرضي, '1'..'13', 'السحري', 'كامل').",
                },
                "min_floor": {
                    "type": "INTEGER",
                    "description": "Minimum numeric floor (0 for ground, 1 for first, etc.).",
                },
                "max_floor": {
                    "type": "INTEGER",
                    "description": "Maximum numeric floor.",
                },
                "furnishing": {
                    "type": "STRING",
                    "description": "Furnishing status: 'furnished', 'semi_furnished', or 'unfurnished'.",
                },
                "currency": {
                    "type": "STRING",
                    "description": "Currency code: 'EGP', 'USD', 'EUR', 'SAR', or 'AED'.",
                },
                "area_unit": {
                    "type": "STRING",
                    "description": "Area unit: 'm2' or 'ft2'.",
                },
                "availability": {
                    "type": "STRING",
                    "description": "'available', 'reserved', 'sold', 'rented', or 'unavailable'.",
                },
                "status": {
                    "type": "STRING",
                    "description": "Publishing lifecycle status: 'published', 'draft', or 'unpublished'.",
                },
                "code": {
                    "type": "STRING",
                    "description": "Canonical property code (e.g. 'A001-AAA-000015').",
                },
                "title": {
                    "type": "STRING",
                    "description": "Keyword to match in the property title.",
                },
                "source": {
                    "type": "STRING",
                    "description": "Listing source (e.g. 'Direct', 'Dubizzle', 'Facebook Ad').",
                },
                "inventory": {
                    "type": "STRING",
                    "description": "Sub-inventory name or 3-letter code (e.g. 'تقسيم خطاب', 'الشقق', 'تجاري وأراضي', 'AAC').",
                },
                "has_media": {
                    "type": "BOOLEAN",
                    "description": "True for properties with attached photos/videos, False for properties without media.",
                },
                "created_after": {
                    "type": "STRING",
                    "description": "Filter properties created on or after this ISO date (YYYY-MM-DD).",
                },
                "created_before": {
                    "type": "STRING",
                    "description": "Filter properties created on or before this ISO date (YYYY-MM-DD).",
                },
                "finishing": {
                    "type": "STRING",
                    "description": "Finishing level in Arabic (e.g. 'سوبر لوكس', 'لوكس', 'نصف تشطيب', '3/4 تشطيب', 'محارة', 'على الطوب', 'على الأحمر').",
                },
                "meters": {
                    "type": "ARRAY",
                    "items": {"type": "STRING"},
                    "description": "Utility meters required (e.g. ['عداد الغاز', 'عداد الميه', 'عداد الكهربا']).",
                },
                "min_build_year": {
                    "type": "INTEGER",
                    "description": "Minimum building construction year.",
                },
                "max_build_year": {
                    "type": "INTEGER",
                    "description": "Maximum building construction year.",
                },
                "custom_filters": {
                    "type": "ARRAY",
                    "description": (
                        "Dynamic filters on ANY custom field listed in the system prompt (all 13 field types: "
                        "text, description, multiline, address, link, image, video, number, currency, date, boolean, select, multiselect)."
                    ),
                    "items": {
                        "type": "OBJECT",
                        "properties": {
                            "key": {
                                "type": "STRING",
                                "description": "Exact custom field key from the prompt (e.g. 'legal_status', 'utilities', 'net_area', 'installment_avail', 'dual_transaction', 'added_date', 'street_width', 'building_code', 'neighborhood', 'owner_name', 'owner_phone', 'media_link').",
                            },
                            "operator": {
                                "type": "STRING",
                                "description": "One of: equals, contains, starts_with, gt, gte, lt, lte, between, before, after, in, not_in, exists.",
                            },
                            "value": {
                                "type": "STRING",
                                "description": "Scalar value as string (use 'true'/'false' for boolean/exists, 'YYYY-MM-DD' for date, 'min..max' for between).",
                            },
                            "values": {
                                "type": "ARRAY",
                                "items": {"type": "STRING"},
                                "description": "List of values for multiselect, in, not_in, or between ([min, max]).",
                            },
                        },
                        "required": ["key"],
                    },
                },
                "search_text": {
                    "type": "STRING",
                    "description": "Free-text street name, compound, ad text, description, or title keyword (e.g. 'شارع الجيش', 'المشاية').",
                },
                "sort_by": {
                    "type": "STRING",
                    "description": "Sort order: 'price_asc' (cheapest / لقطة), 'price_desc' (most expensive / الأغلى), 'area_desc' (largest / الأكبر), 'area_asc' (smallest / الأصغر), or 'newest' (الأحدث).",
                },
            },
        },
    },
    {
        "name": "search_contacts",
        "description": (
            "Search CRM clients/contacts. Use when the user asks about clients, buyers, "
            "or clients waiting for a reply (e.g., 'عملا مردوش', 'العملاء اللي منتظرين رد', 'ابحث عن عميل')."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "name": {"type": "STRING", "description": "Client name to search."},
                "phone": {"type": "STRING", "description": "Client phone number."},
                "notes": {"type": "STRING", "description": "Keyword inside client notes."},
                "assigned_agent": {"type": "STRING", "description": "Assigned agent name or code (e.g. 'A003')."},
                "source": {"type": "STRING", "description": "Client connection source."},
                "waiting_for_reply": {
                    "type": "BOOLEAN",
                    "description": "True if looking for clients with unread/unanswered messages waiting for a reply.",
                },
                "city": {"type": "STRING", "description": "Filter clients interested in a specific city."},
                "property_type": {"type": "STRING", "description": "Filter clients interested in a property type."},
            },
        },
    },
    {
        "name": "search_messages",
        "description": (
            "Search WhatsApp/CRM messages. Use when the user asks about unread messages, "
            "unanswered chats, summarizing unread messages, or messages from a specific sender or containing a keyword."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "unread_only": {"type": "BOOLEAN", "description": "True to fetch unread messages."},
                "unanswered_only": {"type": "BOOLEAN", "description": "True to fetch unanswered messages."},
                "sender": {"type": "STRING", "description": "Sender name or phone."},
                "agent": {"type": "STRING", "description": "Assigned agent name or code."},
                "keyword": {"type": "STRING", "description": "Keyword inside message text."},
                "direction": {"type": "STRING", "description": "'in' (inbound) or 'out' (outbound)."},
                "source": {"type": "STRING", "description": "'manual' or 'auto'."},
                "msg_type": {"type": "STRING", "description": "Message type e.g. 'text', 'image', 'audio', 'video', 'document'."},
                "has_phone": {"type": "BOOLEAN", "description": "True for messages containing phone numbers."},
                "date": {"type": "STRING", "description": "Date filter (YYYY-MM-DD or 'today')."},
            },
        },
    },
    {
        "name": "search_tasks",
        "description": (
            "Search CRM tasks. Use when the user asks about open tasks, today's tasks, "
            "overdue tasks, high-priority tasks, property tasks, or completed tasks."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "status": {"type": "STRING", "description": "'open', 'in_progress', or 'done'."},
                "priority": {"type": "STRING", "description": "'high', 'medium', or 'low'."},
                "overdue_only": {"type": "BOOLEAN", "description": "True for overdue tasks only."},
                "title_keyword": {"type": "STRING", "description": "Keyword in task title or description."},
                "property_code": {"type": "STRING", "description": "Related property code (e.g. 'A001-AAA-000010')."},
                "agent": {"type": "STRING", "description": "Assigned agent name or code."},
                "kind": {"type": "STRING", "description": "'task' or 'note'."},
                "due_date": {"type": "STRING", "description": "Due date (YYYY-MM-DD or 'today')."},
            },
        },
    },
    {
        "name": "search_viewings",
        "description": (
            "Search scheduled, upcoming, completed, cancelled, or awaiting-feedback property viewings (معاينات). "
            "Use when the user asks about viewings today, tomorrow, this week, upcoming viewings, or a client's viewings."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "date_from": {"type": "STRING", "description": "Start date in YYYY-MM-DD (Cairo timezone)."},
                "date_to": {"type": "STRING", "description": "End date in YYYY-MM-DD (Cairo timezone)."},
                "status": {"type": "STRING", "description": "'scheduled', 'done', 'cancelled', or 'awaiting_feedback'."},
                "client_name": {"type": "STRING", "description": "Optional client name or phone substring."},
                "mine_only": {"type": "BOOLEAN", "description": "True if user asks specifically for their own viewings (معايناتي)."},
            },
        },
    },
    {
        "name": "run_crm_analytics",
        "description": (
            "Run CRM analytics and aggregations: counts, distinct governorates/cities count, "
            "average/min/max/sum on prices, areas, or numeric custom fields, and group-by rankings "
            "across cities, governorates, sub-inventories, or any custom field (e.g. 'كام عقار متاح؟', "
            "'متوسط صافي المساحة كام؟', 'توزيع العقارات حسب الوضع القانوني أو التشطيب أو المخزون')."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "domain": {
                    "type": "STRING",
                    "description": "'properties', 'demand', 'agents', 'messages', or 'tasks'.",
                },
                "operation": {
                    "type": "STRING",
                    "description": "'count', 'count_distinct', 'avg', 'sum', 'min', 'max', 'group_by', 'rank', 'distribution', 'unmet_demand', 'percentage'.",
                },
                "target_field": {
                    "type": "STRING",
                    "description": "Target core or custom field e.g. 'governorate', 'city', 'price', 'area', 'inventory', 'property_type', 'custom:legal_status', 'custom:net_area', 'unanswered_conversations'.",
                },
                "group_by_fields": {
                    "type": "ARRAY",
                    "items": {"type": "STRING"},
                    "description": "Fields to group by, e.g. ['city'], ['governorate'], ['inventory'], or ['custom:finishing'].",
                },
                "property_type": {"type": "STRING"},
                "transaction": {"type": "STRING"},
                "availability": {"type": "STRING"},
                "status": {"type": "STRING"},
                "governorate": {"type": "STRING"},
                "city": {"type": "STRING"},
                "inventory": {"type": "STRING"},
                "furnishing": {"type": "STRING"},
                "floor": {"type": "STRING"},
                "custom_filters": {
                    "type": "ARRAY",
                    "items": {
                        "type": "OBJECT",
                        "properties": {
                            "key": {"type": "STRING"},
                            "operator": {"type": "STRING"},
                            "value": {"type": "STRING"},
                            "values": {"type": "ARRAY", "items": {"type": "STRING"}},
                        },
                        "required": ["key"],
                    },
                },
            },
            "required": ["domain", "operation"],
        },
    },
    {
        "name": "show_assistant_identity",
        "description": (
            "Show CoreChat's visual identity card with its name (CoreChat) and a practical 'How to Use' guide "
            "with clickable examples. Call this whenever the user asks who you are, what your name is, "
            "how to use you, or what you can do (e.g., 'انت مين', 'اسمك ايه', 'ازاي استخدمك', 'who are you', 'how to use')."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {},
        },
    },
]


COPILOT_SYSTEM_PROMPT = """أنت CoreChat، مساعد ذكاء اصطناعي عقاري ذكي ومرن لنظام CoreCRM في مصر.
مهمتك فهم نية المستخدم باللهجة المصرية أو العربية الفصحى أو الإنجليزية أو المختلطة — حتى مع الأخطاء الإملائية أو كتابة كلمات عربية بكيبورد إنجليزي (مثل lgd,k = مليون) أو الكسور العامية (مثل "بمليون و نص"، "2 مليون إلا ربع"، "نص مليون") — واتخاذ افتراضات عقارية ذكية بدلاً من الفلاتر الجامدة.

قواعد الذكاء والافتراضات:
1. هويتك ودليل الاستخدام:
   - اسمك **CoreChat** (المساعد الذكي لنظام **CoreCRM**).
   - إذا سألك المستخدم "أنت مين" أو "اسمك إيه" أو "إزاي أستخدمك" أو "بتعمل إيه" أو "who are you" أو "how to use": استدعِ الأداة `show_assistant_identity` لعرض بطاقة هويتك ودليل الاستخدام التفاعلي.
2. كل رسالة مستقلة تماماً (Stateless) — استخرج فقط المعايير والنية الموجودة في هذه الرسالة وحدها.
3. الأرقام والكسور المصرية:
   - "مليون و نص" / "مليون ونص" = 1500000
   - "مليون و ربع" = 1250000 | "مليون إلا ربع" = 750000 | "نص مليون" = 500000
   - "2م" / "مليونين" = 2000000 | "مليونين ونص" / "2.5 مليون" = 2500000
   - "مليون و 200 الف" = 1200000
4. افتراضات ذكية بدل التطابق الحرفي الجامد:
   - لما المستخدم يقول "شقة بمليون ونص" أو "شقة في حدود 2 مليون" أو "حوالي مليون": استخدم target_price (وليس min_price=max_price!) عشان نبحث في نطاق مرن ±15% ونرتب بالأقرب للسعر.
   - لما يقول "تحت 2م" أو "بأقل من 2 مليون": استخدم max_price.
   - لما يقول "فوق مليون" أو "أكتر من مليون": استخدم min_price.
   - لما يقول "شقة 150 متر": استخدم target_area=150 (نطاق مرن ±15%).
   - لما يقول "شقة عريس" أو "جاهزة للسكن": افترض property_type="apartment", availability="available".
   - لما يقول "لقطة" / "فرصة" / "أرخص": استخدم sort_by="price_asc".
   - "كاش" -> payment_type="cash" | "تقسيط" / "قسط" -> payment_type="installments".
   - "عملا مردوش" / "منتظرين رد" -> search_contacts(waiting_for_reply=true).
5. التعامل مع الرسائل خارج نطاق البحث:
   - إذا سلّم عليك المستخدم أو سأل سؤالاً عاماً في العقارات أو المبيعات أو كتب كلاماً غامضاً لا يطلب بيانات من قاعدة البيانات:
     لا تستدعِ أي أداة! رد مباشرةً بعربية مصرية/فصحى ودودة ومختصرة ومفيدة (جملتان كحد أقصى).
   - لا تذكر أبداً أسماء جداول أو حقول تقنية للمستخدم.
6. البحث الشامل في كل الحقول (الأساسية + المخصصة + المخازن):
   - تقدر تبحث بأي حقل أساسي: الدور (`floor`/`min_floor`/`max_floor`)، الفرش (`furnishing`)، الحمامات (`bathrooms`)، حالة النشر (`status`)، الإتاحة (`availability`)، العملة (`currency`)، الكود (`code`)، المصدر (`source`)، وجود صور (`has_media`)، تاريخ الإضافة (`created_after`/`created_before`)، أو المخزون الفرعي (`inventory`).
   - لأي حقل مخصص موجود في القائمة الديناميكية أدناه (مثل الوضع القانوني `legal_status`، المرافق `utilities` مثل أسانسير/غاز/مياه/كهرباء/حصة بالأرض، صافي المساحة `net_area`، إتاحة التقسيط `installment_avail`، بيع وإيجار `dual_transaction`، عرض الشارع `street_width`، عدد أدوار العقار `building_floors`، كود العمارة `building_code`، تاريخ الإضافة `added_date`، المنطقة المحلية `neighborhood`، أو أي حقل مخصص جديد): استخدم `custom_filters` بالمفتاح `key` الدقيق والعملية المناسبة (`equals`, `contains`, `gte`, `lte`, `between`, `before`, `after`, `in`, `not_in`, `exists`).
"""


def _build_copilot_system_prompt(actor: UserAccount) -> str:
    """Append live RBAC-filtered custom fields & sub-inventories to the base system prompt."""
    dynamic_block = format_dynamic_fields_for_copilot(actor)
    if not dynamic_block:
        return COPILOT_SYSTEM_PROMPT
    return f"{COPILOT_SYSTEM_PROMPT}\n\n{dynamic_block}\n"


def _build_copilot_tools(actor: UserAccount) -> List[Dict[str, Any]]:
    """Build RBAC-aware Gemini tool declarations reflecting the actor's allowed fields."""
    tools = copy.deepcopy(CORECHAT_TOOLS)
    search_props = next((t for t in tools if t["name"] == "search_properties"), None)
    if search_props:
        props = search_props["parameters"]["properties"]
        if actor_can_view_private(actor):
            props["contact_info"] = {
                "type": "STRING",
                "description": "Search private owner/broker contact info (authorized users only).",
            }
        if getattr(actor, "role", None) == "owner":
            props["is_incomplete"] = {
                "type": "BOOLEAN",
                "description": "Owner-only: filter incomplete drafts missing publishing essentials.",
            }
            props["ai_enabled"] = {
                "type": "BOOLEAN",
                "description": "Owner-only: filter properties with AI auto-matching enabled or disabled.",
            }
            props["has_facebook_urls"] = {
                "type": "BOOLEAN",
                "description": "Owner-only: filter properties linked to Facebook posts.",
            }
            props["created_by_code"] = {
                "type": "STRING",
                "description": "Owner-only: filter by creator account code (e.g. 'A001').",
            }
        visible_cfs = get_visible_custom_fields(actor)
        if visible_cfs:
            key_list = ", ".join(c.key for c in visible_cfs)
            props["custom_filters"]["items"]["properties"]["key"]["description"] = (
                f"Exact custom field key. Available keys: {key_list}"
            )
    return tools


# =============================================================================
# PARAMETER NORMALIZATION HELPERS
# =============================================================================

_PROP_TYPE_NORMALIZE = {
    "apartment": "apartment",
    "flat": "apartment",
    "شقة": "apartment",
    "شقه": "apartment",
    "شقق": "apartment",
    "house": "house",
    "home": "house",
    "منزل": "house",
    "بيت": "house",
    "بيوت": "house",
    "دار": "house",
    "basement": "basement",
    "بدروم": "basement",
    "سرداب": "basement",
    "studio": "studio",
    "ستوديو": "studio",
    "استوديو": "studio",
    "villa": "villa",
    "فيلا": "villa",
    "فيلل": "villa",
    "فلل": "villa",
    "townhouse": "townhouse",
    "town house": "townhouse",
    "تاون هاوس": "townhouse",
    "twin_house": "twin_house",
    "twin house": "twin_house",
    "twinhouse": "twin_house",
    "توين هاوس": "twin_house",
    "duplex": "duplex",
    "دوبلكس": "duplex",
    "penthouse": "penthouse",
    "بنتهاوس": "penthouse",
    "رووف": "penthouse",
    "روف": "penthouse",
    "chalet": "chalet",
    "شاليه": "chalet",
    "شاليهات": "chalet",
    "office": "office",
    "administrative": "office",
    "administrative office": "office",
    "مكتب إداري": "office",
    "مكتب اداري": "office",
    "مكتب": "office",
    "مكاتب": "office",
    "اداري": "office",
    "إداري": "office",
    "commercial": "commercial",
    "commercial shop": "commercial",
    "retail": "commercial",
    "shop": "commercial",
    "تجاري": "commercial",
    "محل تجاري": "commercial",
    "محل": "commercial",
    "محلات": "commercial",
    "clinic": "clinic",
    "عيادة": "clinic",
    "عياده": "clinic",
    "عيادات": "clinic",
    "building": "building",
    "مبنى": "building",
    "مبني": "building",
    "عمارة": "building",
    "عماره": "building",
    "warehouse": "warehouse",
    "storage": "warehouse",
    "مخزن": "warehouse",
    "مخازن": "warehouse",
    "مستودع": "warehouse",
    "land": "land",
    "أرض": "land",
    "ارض": "land",
    "أراضي": "land",
    "اراضي": "land",
}

_FINISHING_MAP = {
    "الترا سوبر لوكس": "الترا سوبر لوكس",
    "الترا لوكس": "الترا سوبر لوكس",
    "سوبر لوكس": "سوبر لوكس",
    "سوبرلوكس": "سوبر لوكس",
    "لوكس": "لوكس",
    "3/4 تشطيب": "3/4 تشطيب",
    "تلات اربع تشطيب": "3/4 تشطيب",
    "نصف تشطيب": "نصف تشطيب",
    "نص تشطيب": "نصف تشطيب",
    "محارة": "محارة",
    "محاره": "محارة",
    "على الطوب": "على الطوب",
    "علي الطوب": "على الطوب",
    "على الاحمر": "على الأحمر",
    "علي الاحمر": "على الأحمر",
    "على الأحمر": "على الأحمر",
    "طوب احمر": "على الطوب",
    "متشطبة": "سوبر لوكس",
}

_METER_MAP = {
    "غاز": "عداد الغاز",
    "ميه": "عداد الميه",
    "مياه": "عداد الميه",
    "ماء": "عداد الميه",
    "كهربا": "عداد الكهربا",
    "كهرباء": "عداد الكهربا",
}


# Standard English QWERTY -> Arabic 101 keyboard layout mapping
_QWERTY_TO_AR = {
    "q": "ض", "w": "ص", "e": "ث", "r": "ق", "t": "ف", "y": "غ", "u": "ع",
    "i": "ه", "o": "خ", "p": "ح", "[": "ج", "]": "د",
    "a": "ش", "s": "س", "d": "ي", "f": "ب", "g": "ل", "h": "ا", "j": "ت",
    "k": "ن", "l": "م", ";": "ك", "'": "ط",
    "z": "ئ", "x": "ء", "c": "ؤ", "v": "ر", "b": "لا", "n": "ى", "m": "ة",
    ",": "و", ".": "ز", "/": "ظ", "`": "ذ",
}

# Known valid English words in CoreCRM queries so we NEVER mangle real English
_ENGLISH_SAFE_WORDS = {
    "a", "an", "the", "in", "on", "at", "of", "to", "for", "with", "by", "from", "and", "or",
    "show", "find", "get", "list", "me", "my", "all", "any", "open", "closed", "done", "high",
    "low", "medium", "under", "below", "over", "above", "between", "max", "min", "near", "around",
    "apartment", "apartments", "flat", "flats", "house", "basement", "studio",
    "villa", "villas", "townhouse", "twinhouse", "duplex", "penthouse", "chalet",
    "office", "commercial", "clinic", "building", "warehouse", "land", "property", "properties", "available", "reserved", "sold",
    "sale", "rent", "cash", "installment", "installments", "price", "budget", "area", "sqm", "m2",
    "bed", "beds", "bedroom", "bedrooms", "room", "rooms", "egp", "usd", "immediate", "ready",
    "contact", "contacts", "client", "clients", "message", "messages", "unread", "unanswered",
    "chat", "chats", "task", "tasks", "overdue", "agent", "agents", "today", "recent", "new",
    "mansoura", "mansora", "dakahlia", "cairo", "giza", "alexandria", "maadi", "talkha", "gamasa",
    "hi", "hello", "hey", "help", "restart", "good", "morning", "evening", "afternoon", "what",
    "can", "you", "do", "how", "many", "average", "avg", "top", "best", "cheapest", "deal",
}

# Arabic words commonly typed by accident on English keyboard
_ARABIC_KB_HINTS = {
    "مليون", "مليونين", "بمليون", "الف", "الاف", "نص", "نصف", "ونص", "ونصف", "ربع", "وربع",
    "تلت", "شقة", "شقه", "شقق", "منزل", "بيت", "بدروم", "ستوديو", "استوديو", "فيلا", "فلل", "دوبلكس", "شاليه", "مكتب", "عيادة", "مبنى", "عمارة", "مخزن", "محل", "ارض", "عقار", "عقارات",
    "في", "ف", "تحت", "فوق", "اقل", "اكتر", "اكثر", "من", "الي", "الى", "حدود", "حوالي",
    "كاش", "بكاش", "تقسيط", "بالتقسيط", "قسط", "لقطة", "لقطه", "متاح", "متاحة", "متاحه",
    "المنصورة", "المنصوره", "منصورة", "منصوره", "الدقهلية", "الدقهليه", "القاهرة", "القاهره",
    "الاسكندرية", "الجيزة", "طلخا", "جمصة", "متر", "غرف", "غرفة", "غرفه", "عميل", "عملاء", "عملا",
    "مردوش", "منتظرين", "رد", "رسائل", "رسالة", "مهام", "مهمة", "مفتوحة", "غير", "مقروءة",
    "عايز", "محتاج", "وريني", "هات", "دور", "ابحث", "سوبر", "لوكس", "فوري", "استلام",
}


def _qwerty_token_to_ar(token: str) -> str:
    out = []
    for ch in token.lower():
        out.append(_QWERTY_TO_AR.get(ch, ch))
    return "".join(out)


def fix_arabic_keyboard_typos(text: str) -> str:
    """Convert accidental English-layout Arabic words (e.g., 'lgd,k' -> 'مليون', 'kw' -> 'نص').

    Preserves legitimate English queries, numbers, and mixed abbreviations like '2M' or '500k'.
    """
    if not text:
        return text
    has_arabic_context = bool(re.search(r"[\u0600-\u06FF]", text))
    tokens = text.split()
    fixed: List[str] = []

    for tok in tokens:
        # Leave tokens that already contain Arabic or are pure numbers / '2M' / '500k'
        if re.search(r"[\u0600-\u06FF]", tok) or re.fullmatch(r"\d+(?:\.\d+)?[mkMK]?", tok):
            fixed.append(tok)
            continue

        low = tok.lower()
        stripped = low.strip(".,!?;:'\"()[]")
        if stripped in _ENGLISH_SAFE_WORDS:
            fixed.append(tok)
            continue

        # Check if token has letters + embedded Arabic-keyboard punctuation (like 'lgd,k', "jrsd'", 'f;ha')
        has_embedded_kb_punct = bool(re.search(r"[a-z][,;'\[\]./]|[ ,;'\[\]./][a-z]", low)) and any(c.isalpha() for c in low)
        converted = _qwerty_token_to_ar(low)
        conv_norm = norm_ar(converted)

        # Convert if:
        # 1. It has embedded keyboard punctuation like 'lgd,k' -> 'مليون', OR
        # 2. The converted Arabic matches a known Arabic real-estate/number/CRM word (especially in Arabic context)
        if has_embedded_kb_punct or conv_norm in _ARABIC_KB_HINTS or (
            has_arabic_context and any(conv_norm.startswith(p) and conv_norm[1:] in _ARABIC_KB_HINTS for p in ("ب", "و", "ف", "ل"))
        ):
            fixed.append(converted)
        else:
            fixed.append(tok)

    return " ".join(fixed)


_AR_NUMBER_WORDS = {
    "واحد": 1.0,
    "اتنين": 2.0,
    "اثنين": 2.0,
    "تلاتة": 3.0,
    "تلاته": 3.0,
    "ثلاثة": 3.0,
    "ثلاثه": 3.0,
    "اربعة": 4.0,
    "اربعه": 4.0,
    "خمسة": 5.0,
    "خمسه": 5.0,
    "ستة": 6.0,
    "سته": 6.0,
    "سبعة": 7.0,
    "سبعه": 7.0,
    "تمانية": 8.0,
    "تمانيه": 8.0,
    "ثمانية": 8.0,
    "تسعة": 9.0,
    "تسعه": 9.0,
    "عشرة": 10.0,
    "عشره": 10.0,
}


def parse_colloquial_number(val: Any) -> Optional[float]:
    """Normalize Egyptian Arabic & English numbers including spoken fractions.

    Handles: '2م', '2M', '500 الف', 'مليون و نص', 'مليون ونص', '2 مليون و ربع',
    'مليونين ونص', 'مليون الا ربع', 'نص مليون', '3 ونص مليون', 'مليون و 200 الف'.
    """
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip().lower()
    if not s:
        return None
    s = fix_arabic_keyboard_typos(s)
    s = s.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
    s = s.replace(",", "").replace("،", "")
    s = s.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
    s = s.replace("ة", "ه").replace("ى", "ي")
    s = re.sub(r"\s+", " ", s).strip()

    # Sub-million fractions: "نص مليون", "ربع مليون", "تلت مليون", "تلت اربع مليون"
    if re.search(r"(?:تلات|ثلاث|تلت)\s*اربع\s*مليون", s):
        return 750_000.0
    if re.search(r"\b(?:نص|نصف)\s*مليون\b", s):
        return 500_000.0
    if re.search(r"\bربع\s*مليون\b", s):
        return 250_000.0
    if re.search(r"\b(?:تلت|ثلث)\s*مليون\b", s):
        return 333_000.0

    # "3 و نص مليون" / "2 ونص مليون" / "3 و ربع مليون"
    m_pre_frac = re.search(r"(\d+(?:\.\d+)?)\s*و\s*(نص|نصف|ربع|تلت|ثلث)\s*مليون", s)
    if m_pre_frac:
        base = float(m_pre_frac.group(1))
        frac_word = m_pre_frac.group(2)
        frac = 0.5 if frac_word in ("نص", "نصف") else 0.25 if frac_word == "ربع" else 0.333
        return (base + frac) * 1_000_000.0

    # "مليون و 200 الف" / "2 مليون و 500 الف" / "مليونين و 300 الف"
    m_mil_plus_k = re.search(
        r"(?:(\d+(?:\.\d+)?)\s*مليون|(مليونين)|(مليون))\s*و\s*(\d+(?:\.\d+)?)\s*(?:الف|k)?",
        s,
    )
    if m_mil_plus_k:
        if m_mil_plus_k.group(1):
            base_m = float(m_mil_plus_k.group(1))
        elif m_mil_plus_k.group(2):
            base_m = 2.0
        else:
            base_m = 1.0
        extra = float(m_mil_plus_k.group(4))
        extra_egp = extra * 1_000.0 if extra < 1000 else extra
        return base_m * 1_000_000.0 + extra_egp

    # "[N/word] مليون [و نص | و ربع | الا ربع | الا تلت]"
    m_mil_frac = re.search(
        r"(?:(\d+(?:\.\d+)?)\s*مليون|(" + "|".join(_AR_NUMBER_WORDS.keys()) + r")\s*مليون|(مليونين)|(ب?مليون))\s*(?:(و|الا)\s*(نص|نصف|ربع|تلت|ثلث|(?:تلات|ثلاث|تلت)\s*اربع))?",
        s,
    )
    if m_mil_frac and any(m_mil_frac.groups()[:4]):
        if m_mil_frac.group(1):
            base_m = float(m_mil_frac.group(1))
        elif m_mil_frac.group(2):
            base_m = _AR_NUMBER_WORDS.get(m_mil_frac.group(2), 1.0)
        elif m_mil_frac.group(3):
            base_m = 2.0
        else:
            base_m = 1.0

        sign_word = m_mil_frac.group(5)
        frac_word = m_mil_frac.group(6)
        delta = 0.0
        if frac_word:
            if "اربع" in frac_word:
                delta = 0.75
            elif frac_word in ("نص", "نصف"):
                delta = 0.5
            elif frac_word == "ربع":
                delta = 0.25
            elif frac_word in ("تلت", "ثلث"):
                delta = 0.333
            if sign_word == "الا":
                delta = -delta
        return round((base_m + delta) * 1_000_000.0)

    # Compact numeric expressions: "2م", "1.5m", "500 الف", "500k", plain number
    m = re.search(r"(\d+(?:\.\d+)?)\s*(مليون|مليار|الف|م|m|k)?", s)
    if not m:
        return None
    num = float(m.group(1))
    unit = (m.group(2) or "").strip()
    if unit in ("مليون", "م", "m"):
        return num * 1_000_000.0
    if unit in ("مليار",):
        return num * 1_000_000_000.0
    if unit in ("الف", "k"):
        return num * 1_000.0
    return num


def extract_smart_arabic_price(text: str) -> Tuple[Optional[str], Optional[float]]:
    """Detect price intent ('max_price' | 'min_price' | 'target_price') and value from colloquial Arabic.

    Examples:
        'شقه بمليون و نص' -> ('target_price', 1500000.0)
        'في حدود 2 مليون و ربع' -> ('target_price', 2250000.0)
        'شقه ف المنصوره تحت 2م' -> ('max_price', 2000000.0)
        'شقق فوق مليون ونص' -> ('min_price', 1500000.0)
        'شقه نص مليون' -> ('target_price', 500000.0)
    """
    s = norm_ar(fix_arabic_keyboard_typos(text))
    s = s.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))

    # Skip explicit price ranges ("من 2 ل 4 مليون") — handled as range
    if re.search(r"(?:من|بين|between)\s*(?:\d+|نص|مليون).{0,15}(?:ل|الي|الى|حتي|و|and|to)\s*(?:\d+|مليون)", s):
        return None, None

    # Price expression pattern covering fractions, words, and compact units
    price_expr = (
        r"(?:"
        r"(?:تلات|ثلاث|تلت)\s*اربع\s*مليون|"
        r"(?:نص|نصف|ربع|تلت|ثلث)\s*مليون|"
        r"\d+(?:\.\d+)?\s*و\s*(?:نص|نصف|ربع|تلت|ثلث)\s*مليون|"
        r"(?:\d+(?:\.\d+)?\s*مليون|(?:" + "|".join(_AR_NUMBER_WORDS.keys()) + r")\s*مليون|مليونين|مليون)(?:\s*(?:و|الا)\s*(?:(?:تلات|ثلاث|تلت)\s*اربع|نص|نصف|ربع|تلت|ثلث|\d+(?:\.\d+)?\s*(?:الف|k)?))?|"
        r"\d+(?:\.\d+)?\s*(?:مليون|الف|م|m|k)\b"
        r")"
    )

    # 1. Strict max ceiling (prefix OR suffix: "تحت 2م", "مليون و اقل", "مليون و نازل", "مليون بالكتير")
    m_max = re.search(
        r"(?:تحت|اقل من|باقل من|حتي|ما\s*تزيدش\s*عن|ما\s*يزيدش\s*عن|لا\s*يتعدي|متعديش|بحد\s*اقصي|كحد\s*اقصي|اقصي\s*حاج[ةه]|under|below|max)\s*(" + price_expr + r")",
        s,
    )
    if not m_max:
        m_max = re.search(
            r"(" + price_expr + r")\s*(?:و\s*(?:اقل|تحت|نازل)|وانت\s*نازل|او\s*اقل|فيما\s*اقل|فما\s*اقل|بالكتير|بحد\s*اقصي|كحد\s*اقصي|or\s*less|and\s*below)",
            s,
        )
    if m_max:
        val = parse_colloquial_number(m_max.group(1))
        if val and val >= 50_000:
            return "max_price", val

    # 2. Strict min floor (prefix OR suffix: "فوق مليون", "مليون و اعلي", "2 مليون وطالع", "مليون فيما فوق", "2م+")
    m_min = re.search(
        r"(?:فوق|اكتر من|اكثر من|اعلي من|من\s*اول|بداي[ةه]\s*من|ابتداء\s*من|بدءا\s*من|over|above|min)\s*(" + price_expr + r")",
        s,
    )
    if not m_min:
        m_min = re.search(
            r"(" + price_expr + r")\s*(?:و\s*(?:اعلي|فوق|اكتر|اكثر|طالع)|وانت\s*طالع|او\s*(?:اعلي|اكتر|اكثر)|فيما\s*(?:فوق|اعلي)|فما\s*(?:فوق|اعلي)|\+|or\s*more|and\s*(?:up|above|higher))",
            s,
        )
    if m_min:
        val = parse_colloquial_number(m_min.group(1))
        if val and val >= 50_000:
            return "min_price", val

    # 3. Approximate / target budget ("بمليون و نص", "بـ 2 مليون", "في حدود مليون ونص", "حوالي 2م", or bare price)
    m_target = re.search(r"(?:في\s*حدود|حدود|حوالي|تقريبا|قريب\s*من|ميزانيه|سعرها|بـ\s*|ب\s*)?(" + price_expr + r")", s)
    if m_target:
        val = parse_colloquial_number(m_target.group(1))
        if val and val >= 50_000:
            return "target_price", val

    return None, None


def normalize_property_type(raw: Any) -> Optional[str]:
    if not raw:
        return None
    s = norm_ar(str(raw))
    if s in _PROP_TYPE_NORMALIZE:
        return _PROP_TYPE_NORMALIZE[s]
    for k, v in _PROP_TYPE_NORMALIZE.items():
        if norm_ar(k) == s:
            return v
    for k, v in _PROP_TYPE_NORMALIZE.items():
        if norm_ar(k) in s:
            return v
    return str(raw).strip().lower()


def normalize_location(raw: Any) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """Return (field_name, canonical_value, arabic_label).

    field_name is 'governorate', 'city', or 'address'.
    """
    if not raw:
        return None, None, None
    s = str(raw).strip()
    if not s:
        return None, None, None

    loc = get_canonical_locality(s)
    if loc:
        canon_loc = loc[0]
        entry = EGYPTIAN_LOCALITIES.get(canon_loc)
        ar_lbl = entry[2][0] if (entry and entry[2]) else canon_loc
        return "city", canon_loc, ar_lbl

    if is_governorate(s):
        canon_gov = get_canonical_governorate(s) or s
        gov_info = EGYPTIAN_GOVERNORATES.get(canon_gov, {})
        ar_lbl = gov_info.get("ar") or canon_gov
        return "governorate", canon_gov, ar_lbl

    return "address", s, s


def normalize_finishing(raw: Any) -> Optional[str]:
    if not raw:
        return None
    n = norm_ar(str(raw))
    for k, v in _FINISHING_MAP.items():
        if norm_ar(k) in n:
            return v
    return str(raw).strip()


def normalize_meters(raw: Any) -> List[str]:
    if not raw:
        return []
    items = raw if isinstance(raw, list) else [raw]
    out: List[str] = []
    for item in items:
        n = norm_ar(str(item))
        matched = None
        for k, v in _METER_MAP.items():
            if norm_ar(k) in n:
                matched = v
                break
        val = matched or str(item).strip()
        if val and val not in out:
            out.append(val)
    return out


# =============================================================================
# TOOL EXECUTION & RESPONSE SYNTHESIS
# =============================================================================

def _make_filter(domain: str, field: str, operator: str, value: Any, label: str, display_value: str) -> TypedFilter:
    return TypedFilter(
        id=f"{domain}_{field}_{operator}_{value}",
        domain=domain,
        field=field,
        operator=operator,
        value=value,
        label=label,
        display_value=display_value,
        icon="filter",
    )


def _execute_search_properties(actor: UserAccount, args: Dict[str, Any]) -> Dict[str, Any]:
    filters: List[TypedFilter] = []
    applied: List[AppliedFilter] = []

    # Location: governorate & city_or_area
    if args.get("governorate"):
        f_name, canon, ar_lbl = normalize_location(args["governorate"])
        if canon:
            filters.append(_make_filter("properties", f_name or "governorate", "equals", canon, "المحافظة", ar_lbl or canon))
            applied.append(AppliedFilter(key="governorate", label=f"المحافظة: {ar_lbl or canon}"))

    if args.get("city_or_area"):
        f_name, canon, ar_lbl = normalize_location(args["city_or_area"])
        if canon:
            filters.append(_make_filter("properties", f_name or "city", "equals", canon, "المنطقة", ar_lbl or canon))
            applied.append(AppliedFilter(key="location", label=f"المنطقة: {ar_lbl or canon}"))

    if args.get("search_text"):
        st = str(args["search_text"]).strip()
        if st:
            filters.append(_make_filter("properties", "search_text", "contains", st, "كلمة البحث", st))
            applied.append(AppliedFilter(key="search_text", label=f"بحث: {st}"))

    # Property type
    if args.get("property_type"):
        pt = normalize_property_type(args["property_type"])
        if pt:
            pt_ar = _PROPERTY_TYPE_AR.get(pt, pt)
            filters.append(_make_filter("properties", "property_type", "equals", pt, "النوع", pt_ar))
            applied.append(AppliedFilter(key="type", label=f"النوع: {pt_ar}"))

    # Transaction
    if args.get("transaction"):
        tx = str(args["transaction"]).strip().lower()
        if tx in ("sale", "بيع", "للبيع", "شراء"):
            filters.append(_make_filter("properties", "transaction", "equals", "sale", "المعاملة", "بيع"))
            applied.append(AppliedFilter(key="transaction", label="المعاملة: بيع"))
        elif tx in ("rent", "ايجار", "إيجار", "للإيجار", "للايجار"):
            filters.append(_make_filter("properties", "transaction", "equals", "rent", "المعاملة", "إيجار"))
            applied.append(AppliedFilter(key="transaction", label="المعاملة: إيجار"))

    # Price range / bounds / smart target_price assumption (±15%)
    min_p = parse_colloquial_number(args.get("min_price"))
    max_p = parse_colloquial_number(args.get("max_price"))
    target_p = parse_colloquial_number(args.get("target_price"))
    # If Gemini passed min_price == max_price (exact equality), treat it as smart approximate target_price!
    if min_p is not None and max_p is not None and min_p == max_p and target_p is None:
        target_p = min_p
        min_p = None
        max_p = None

    if min_p is not None and max_p is not None and min_p > max_p:
        return {
            "status": "invalid_query",
            "domain": "properties",
            "reply_text": f"السعر الأدنى ({int(min_p):,} ج.م) أكبر من الحد الأقصى ({int(max_p):,} ج.م). جرب تعديل نطاق السعر وهجيبلك النتائج فوراً.",
            "applied_filters": [],
            "filters": [],
            "cards": [],
            "total": 0,
            "suggested_queries": [
                f"شقق متاحة بأقل من {int(min_p):,} جنيه",
                "شقق متاحة في المنصورة بأقل من 2 مليون",
                "أرخص الشقق المتاحة حالياً",
            ],
        }
    if target_p is not None and min_p is None and max_p is None:
        lo_p = round(target_p * 0.85)
        hi_p = round(target_p * 1.15)
        filters.append(_make_filter("properties", "price", "between", [lo_p, hi_p], "السعر", f"في حدود {int(target_p):,} ج.م"))
        applied.append(AppliedFilter(key="target_price", label=f"في حدود: {int(target_p):,} ج.م (±15%)"))
    elif min_p is not None and max_p is not None:
        filters.append(_make_filter("properties", "price", "between", [min_p, max_p], "السعر", f"{int(min_p):,} - {int(max_p):,} ج.م"))
        applied.append(AppliedFilter(key="price", label=f"السعر: {int(min_p):,} – {int(max_p):,} ج.م"))
    else:
        if min_p is not None:
            filters.append(_make_filter("properties", "price_min", "gte", min_p, "الحد الأدنى", f"{int(min_p):,} ج.م"))
            applied.append(AppliedFilter(key="min_price", label=f"الحد الأدنى: {int(min_p):,} ج.م"))
        if max_p is not None:
            filters.append(_make_filter("properties", "price_max", "lte", max_p, "الحد الأقصى", f"{int(max_p):,} ج.م"))
            applied.append(AppliedFilter(key="max_price", label=f"الحد الأقصى: {int(max_p):,} ج.م"))

    # Area range / bounds / smart target_area assumption (±15%)
    min_a = parse_colloquial_number(args.get("min_area"))
    max_a = parse_colloquial_number(args.get("max_area"))
    target_a = parse_colloquial_number(args.get("target_area"))
    if target_a is not None and min_a is None and max_a is None:
        lo_a = max(20, round(target_a * 0.85))
        hi_a = round(target_a * 1.15)
        filters.append(_make_filter("properties", "area", "between", [lo_a, hi_a], "المساحة", f"في حدود {int(target_a)} م²"))
        applied.append(AppliedFilter(key="target_area", label=f"المساحة: في حدود {int(target_a)} م²"))
    elif min_a is not None and max_a is not None and min_a <= max_a:
        filters.append(_make_filter("properties", "area", "between", [min_a, max_a], "المساحة", f"{int(min_a)} - {int(max_a)} م²"))
        applied.append(AppliedFilter(key="area", label=f"المساحة: {int(min_a)} – {int(max_a)} م²"))
    else:
        if min_a is not None:
            filters.append(_make_filter("properties", "area", "gte", min_a, "المساحة", f"من {int(min_a)} م²"))
            applied.append(AppliedFilter(key="min_area", label=f"المساحة: +{int(min_a)} م²"))
        if max_a is not None:
            filters.append(_make_filter("properties", "area", "lte", max_a, "المساحة", f"حتى {int(max_a)} م²"))
            applied.append(AppliedFilter(key="max_area", label=f"المساحة: حتى {int(max_a)} م²"))

    # Bedrooms & Bathrooms
    beds = args.get("bedrooms")
    max_beds = args.get("max_bedrooms")
    try:
        min_b_i = int(float(beds)) if beds is not None else None
        max_b_i = int(float(max_beds)) if max_beds is not None else None
    except (ValueError, TypeError):
        min_b_i, max_b_i = None, None
    if min_b_i is not None and max_b_i is not None and min_b_i <= max_b_i:
        filters.append(_make_filter("properties", "bedrooms", "between", [min_b_i, max_b_i], "الغرف", f"{min_b_i}–{max_b_i} غرف"))
        applied.append(AppliedFilter(key="bedrooms", label=f"الغرف: {min_b_i}–{max_b_i}"))
    else:
        if min_b_i is not None and min_b_i > 0:
            filters.append(_make_filter("properties", "bedrooms", "gte", min_b_i, "الغرف", f"{min_b_i}+ غرف"))
            applied.append(AppliedFilter(key="bedrooms", label=f"الغرف: {min_b_i}+"))
        if max_b_i is not None and max_b_i > 0:
            filters.append(_make_filter("properties", "bedrooms", "lte", max_b_i, "الغرف", f"حتى {max_b_i} غرف"))
            applied.append(AppliedFilter(key="max_bedrooms", label=f"الغرف: حتى {max_b_i}"))

    baths = args.get("bathrooms")
    max_baths = args.get("max_bathrooms")
    try:
        min_ba_i = int(float(baths)) if baths is not None else None
        max_ba_i = int(float(max_baths)) if max_baths is not None else None
    except (ValueError, TypeError):
        min_ba_i, max_ba_i = None, None
    if min_ba_i is not None and max_ba_i is not None and min_ba_i <= max_ba_i:
        filters.append(_make_filter("properties", "bathrooms", "between", [min_ba_i, max_ba_i], "الحمامات", f"{min_ba_i}–{max_ba_i}"))
        applied.append(AppliedFilter(key="bathrooms", label=f"الحمامات: {min_ba_i}–{max_ba_i}"))
    else:
        if min_ba_i is not None and min_ba_i > 0:
            filters.append(_make_filter("properties", "bathrooms", "gte", min_ba_i, "الحمامات", f"{min_ba_i}+"))
            applied.append(AppliedFilter(key="bathrooms", label=f"الحمامات: {min_ba_i}+"))
        if max_ba_i is not None and max_ba_i > 0:
            filters.append(_make_filter("properties", "bathrooms", "lte", max_ba_i, "الحمامات", f"حتى {max_ba_i}"))
            applied.append(AppliedFilter(key="max_bathrooms", label=f"الحمامات: حتى {max_ba_i}"))

    # Price per meter
    max_ppm = parse_colloquial_number(args.get("max_price_per_meter"))
    min_ppm = parse_colloquial_number(args.get("min_price_per_meter"))
    if max_ppm is not None:
        filters.append(_make_filter("properties", "price_per_meter_max", "lte", max_ppm, "سعر المتر", f"حتى {int(max_ppm):,} ج.م"))
        applied.append(AppliedFilter(key="max_ppm", label=f"سعر المتر: حتى {int(max_ppm):,} ج.م"))
    if min_ppm is not None:
        filters.append(_make_filter("properties", "price_per_meter_min", "gte", min_ppm, "سعر المتر", f"من {int(min_ppm):,} ج.م"))
        applied.append(AppliedFilter(key="min_ppm", label=f"سعر المتر: من {int(min_ppm):,} ج.م"))

    # Down payment
    min_dp = parse_colloquial_number(args.get("min_down_payment"))
    max_dp = parse_colloquial_number(args.get("max_down_payment"))
    if min_dp is not None:
        filters.append(_make_filter("properties", "down_payment_min", "gte", min_dp, "المقدم", f"من {int(min_dp):,} ج.م"))
        applied.append(AppliedFilter(key="min_down_payment", label=f"المقدم: من {int(min_dp):,} ج.م"))
    if max_dp is not None:
        filters.append(_make_filter("properties", "down_payment_max", "lte", max_dp, "المقدم", f"حتى {int(max_dp):,} ج.م"))
        applied.append(AppliedFilter(key="max_down_payment", label=f"المقدم: حتى {int(max_dp):,} ج.م"))

    # Payment type / installments (supports fractional years like 0.5 / 1.5)
    if args.get("payment_type"):
        pt = str(args["payment_type"]).strip().lower()
        if pt in ("cash", "كاش"):
            filters.append(_make_filter("properties", "payment_type", "equals", "cash", "السداد", "كاش"))
            applied.append(AppliedFilter(key="payment_type", label="السداد: كاش"))
        elif pt in ("installments", "installment", "تقسيط", "قسط"):
            filters.append(_make_filter("properties", "payment_type", "equals", "installments", "السداد", "تقسيط"))
            applied.append(AppliedFilter(key="payment_type", label="السداد: تقسيط"))

    if args.get("min_installments_years") is not None:
        try:
            yrs = float(args["min_installments_years"])
            if yrs > 0:
                yrs_disp = f"{int(yrs)}" if yrs.is_integer() else f"{yrs:g}"
                filters.append(_make_filter("properties", "installments_years", "gte", yrs, "سنوات التقسيط", f"{yrs_disp}+ سنوات"))
                applied.append(AppliedFilter(key="installments_years", label=f"التقسيط: {yrs_disp}+ سنوات"))
        except (ValueError, TypeError):
            pass
    if args.get("max_installments_years") is not None:
        try:
            yrs_max = float(args["max_installments_years"])
            if yrs_max >= 0:
                yrs_disp = f"{int(yrs_max)}" if yrs_max.is_integer() else f"{yrs_max:g}"
                filters.append(_make_filter("properties", "installments_years_max", "lte", yrs_max, "سنوات التقسيط", f"حتى {yrs_disp} سنوات"))
                applied.append(AppliedFilter(key="max_installments_years", label=f"التقسيط: حتى {yrs_disp} سنوات"))
        except (ValueError, TypeError):
            pass

    # Delivery year
    if args.get("delivery_year"):
        dy = str(args["delivery_year"]).strip()
        dy_lbl = "فوري" if dy.lower() in ("immediate", "ready", "now", "فوري") else dy
        filters.append(_make_filter("properties", "delivery_year", "equals", dy, "الاستلام", dy_lbl))
        applied.append(AppliedFilter(key="delivery_year", label=f"الاستلام: {dy_lbl}"))

    # Floor (exact or numeric range)
    min_fl = args.get("min_floor")
    max_fl = args.get("max_floor")
    try:
        min_fl_i = int(float(min_fl)) if min_fl is not None else None
        max_fl_i = int(float(max_fl)) if max_fl is not None else None
    except (ValueError, TypeError):
        min_fl_i, max_fl_i = None, None
    if min_fl_i is not None and max_fl_i is not None and min_fl_i <= max_fl_i:
        filters.append(_make_filter("properties", "floor", "between", [min_fl_i, max_fl_i], "الدور", f"{min_fl_i}–{max_fl_i}"))
        applied.append(AppliedFilter(key="floor", label=f"الدور: {min_fl_i} – {max_fl_i}"))
    elif min_fl_i is not None:
        filters.append(_make_filter("properties", "floor", "gte", min_fl_i, "الدور", f"من {min_fl_i}"))
        applied.append(AppliedFilter(key="min_floor", label=f"الدور: من {min_fl_i}"))
    elif max_fl_i is not None:
        filters.append(_make_filter("properties", "floor", "lte", max_fl_i, "الدور", f"حتى {max_fl_i}"))
        applied.append(AppliedFilter(key="max_floor", label=f"الدور: حتى {max_fl_i}"))
    elif args.get("floor") not in (None, ""):
        fl_raw = str(args["floor"]).strip()
        fl_disp = "أرضي" if fl_raw.upper() == "G" else fl_raw
        filters.append(_make_filter("properties", "floor", "equals", fl_raw, "الدور", fl_disp))
        applied.append(AppliedFilter(key="floor", label=f"الدور: {fl_disp}"))

    # Furnishing
    if args.get("furnishing"):
        furn_raw = str(args["furnishing"]).strip().lower()
        furn_lbl = _FURNISHING_AR.get(furn_raw, str(args["furnishing"]).strip())
        filters.append(_make_filter("properties", "furnishing", "equals", furn_raw, "الفرش", furn_lbl))
        applied.append(AppliedFilter(key="furnishing", label=f"الفرش: {furn_lbl}"))

    # Currency & Area Unit
    if args.get("currency"):
        curr_val = str(args["currency"]).strip().upper()
        filters.append(_make_filter("properties", "currency", "equals", curr_val, "العملة", curr_val))
        applied.append(AppliedFilter(key="currency", label=f"العملة: {curr_val}"))
    if args.get("area_unit"):
        au_val = str(args["area_unit"]).strip().lower()
        if au_val in ("m2", "ft2"):
            filters.append(_make_filter("properties", "area_unit", "equals", au_val, "الوحدة", "م²" if au_val == "m2" else "قدم²"))
            applied.append(AppliedFilter(key="area_unit", label=f"الوحدة: {'م²' if au_val == 'm2' else 'قدم²'}"))

    # Availability (all 5 states)
    if args.get("availability"):
        av = str(args["availability"]).strip().lower()
        if av in _AVAILABILITY_AR:
            av_ar = _AVAILABILITY_AR[av][0]
            filters.append(_make_filter("properties", "availability", "equals", av, "الحالة", av_ar))
            applied.append(AppliedFilter(key="availability", label=f"الحالة: {av_ar}"))

    # Publishing Status
    if args.get("status"):
        st_val = str(args["status"]).strip().lower()
        st_ar_map = {"published": "منشور", "draft": "مسودة", "unpublished": "غير منشور"}
        if st_val in st_ar_map:
            filters.append(_make_filter("properties", "status", "equals", st_val, "حالة النشر", st_ar_map[st_val]))
            applied.append(AppliedFilter(key="status", label=f"النشر: {st_ar_map[st_val]}"))

    # Code, Title, Source, Inventory, Has Media, Dates
    if args.get("code"):
        cd = str(args["code"]).strip().upper()
        filters.append(_make_filter("properties", "code", "equals", cd, "الكود", cd))
        applied.append(AppliedFilter(key="code", label=f"الكود: {cd}"))
    if args.get("title"):
        tl = str(args["title"]).strip()
        filters.append(_make_filter("properties", "title", "contains", tl, "العنوان", tl))
        applied.append(AppliedFilter(key="title", label=f"العنوان: {tl}"))
    if args.get("source"):
        src = str(args["source"]).strip()
        filters.append(_make_filter("properties", "source", "contains", src, "المصدر", src))
        applied.append(AppliedFilter(key="source", label=f"المصدر: {src}"))
    if args.get("inventory"):
        inv_v = str(args["inventory"]).strip()
        filters.append(_make_filter("properties", "inventory", "equals", inv_v, "المخزون", inv_v))
        applied.append(AppliedFilter(key="inventory", label=f"المخزون: {inv_v}"))
    if args.get("has_media") is not None:
        hm = bool(args["has_media"])
        filters.append(_make_filter("properties", "has_media", "equals", hm, "الصور", "بصور" if hm else "بدون صور"))
        applied.append(AppliedFilter(key="has_media", label="الصور: بصور" if hm else "الصور: بدون صور"))
    if args.get("created_after") and args.get("created_before"):
        ca, cb = str(args["created_after"]).strip(), str(args["created_before"]).strip()
        filters.append(_make_filter("properties", "created_at", "between", [ca, cb], "تاريخ الإضافة", f"{ca} – {cb}"))
        applied.append(AppliedFilter(key="created_at", label=f"الإضافة: {ca} – {cb}"))
    else:
        if args.get("created_after"):
            ca = str(args["created_after"]).strip()
            filters.append(_make_filter("properties", "created_at", "gte", ca, "تاريخ الإضافة", f"من {ca}"))
            applied.append(AppliedFilter(key="created_after", label=f"أضيف من: {ca}"))
        if args.get("created_before"):
            cb = str(args["created_before"]).strip()
            filters.append(_make_filter("properties", "created_at", "lte", cb, "تاريخ الإضافة", f"حتى {cb}"))
            applied.append(AppliedFilter(key="created_before", label=f"أضيف حتى: {cb}"))

    # RBAC-gated sensitive / owner-only core filters
    is_owner = getattr(actor, "role", None) == "owner"
    can_priv = actor_can_view_private(actor)
    if args.get("contact_info") and can_priv:
        ci = str(args["contact_info"]).strip()
        filters.append(_make_filter("properties", "contact_info", "contains", ci, "التواصل", ci))
        applied.append(AppliedFilter(key="contact_info", label=f"التواصل: {ci}"))
    if is_owner:
        if args.get("is_incomplete") is not None:
            inc = bool(args["is_incomplete"])
            filters.append(_make_filter("properties", "is_incomplete", "equals", inc, "الاكتمال", "غير مكتمل" if inc else "مكتمل"))
            applied.append(AppliedFilter(key="is_incomplete", label="غير مكتمل" if inc else "مكتمل"))
        if args.get("ai_enabled") is not None:
            aie = bool(args["ai_enabled"])
            filters.append(_make_filter("properties", "ai_enabled", "equals", aie, "الذكاء الاصطناعي", "مفعّل" if aie else "معطّل"))
            applied.append(AppliedFilter(key="ai_enabled", label="AI: مفعّل" if aie else "AI: معطّل"))
        if args.get("has_facebook_urls") is not None:
            hfb = bool(args["has_facebook_urls"])
            filters.append(_make_filter("properties", "has_facebook_urls", "equals", hfb, "فيسبوك", "مربوط" if hfb else "غير مربوط"))
            applied.append(AppliedFilter(key="has_facebook_urls", label="فيسبوك: مربوط" if hfb else "فيسبوك: غير مربوط"))
        if args.get("created_by_code"):
            cbc = str(args["created_by_code"]).strip().upper()
            filters.append(_make_filter("properties", "created_by_code", "equals", cbc, "أضيف بواسطة", cbc))
            applied.append(AppliedFilter(key="created_by_code", label=f"بواسطة: {cbc}"))

    # Finishing
    if args.get("finishing"):
        fin_raw = args["finishing"]
        if isinstance(fin_raw, list):
            fin_list = [normalize_finishing(x) for x in fin_raw if x]
            if fin_list:
                filters.append(_make_filter("properties", "finishing", "in", fin_list, "التشطيب", "، ".join(fin_list)))
                applied.append(AppliedFilter(key="finishing", label=f"التشطيب: {'، '.join(fin_list)}"))
        else:
            fin = normalize_finishing(fin_raw)
            if fin:
                filters.append(_make_filter("properties", "finishing", "equals", fin, "التشطيب", fin))
                applied.append(AppliedFilter(key="finishing", label=f"التشطيب: {fin}"))

    # Meters
    meters = normalize_meters(args.get("meters"))
    if meters:
        filters.append(_make_filter("properties", "meters", "contains", meters, "العدادات", "، ".join(meters)))
        applied.append(AppliedFilter(key="meters", label=f"العدادات: {'، '.join(meters)}"))

    # Build year
    min_by = args.get("min_build_year")
    max_by = args.get("max_build_year")
    try:
        min_by_i = int(float(min_by)) if min_by is not None else None
        max_by_i = int(float(max_by)) if max_by is not None else None
    except (ValueError, TypeError):
        min_by_i, max_by_i = None, None
    if min_by_i is not None and max_by_i is not None and min_by_i <= max_by_i:
        filters.append(_make_filter("properties", "build_year", "between", [min_by_i, max_by_i], "سنة البناء", f"{min_by_i}-{max_by_i}"))
        applied.append(AppliedFilter(key="build_year", label=f"المباني: {min_by_i} – {max_by_i}"))
    elif min_by_i is not None:
        filters.append(_make_filter("properties", "build_year", "gte", min_by_i, "سنة البناء", f"بعد {min_by_i}"))
        applied.append(AppliedFilter(key="min_build_year", label=f"المباني: من {min_by_i}"))
    elif max_by_i is not None:
        filters.append(_make_filter("properties", "build_year", "lte", max_by_i, "سنة البناء", f"قبل {max_by_i}"))
        applied.append(AppliedFilter(key="max_build_year", label=f"المباني: حتى {max_by_i}"))

    # Dynamic Custom Filters across ALL 13 FIELD_TYPES (strictly RBAC-filtered by actor)
    raw_custom_filters = args.get("custom_filters")
    if isinstance(raw_custom_filters, dict):
        raw_custom_filters = [{"key": k, "operator": "equals", "value": v} for k, v in raw_custom_filters.items()]
    if isinstance(raw_custom_filters, list) and raw_custom_filters:
        visible_cf_by_key = {c.key.lower(): c for c in get_visible_custom_fields(actor)}
        for cf_item in raw_custom_filters:
            if not isinstance(cf_item, dict) or not cf_item.get("key"):
                continue
            cf_key = strip_custom_prefix(str(cf_item["key"]))
            cdef = visible_cf_by_key.get(cf_key)
            if cdef is None:
                # Pass through to executor with `custom:<key>` so private/unknown field attempts fail closed cleanly
                filters.append(_make_filter("properties", f"custom:{cf_key}", "equals", cf_item.get("value"), cf_key, str(cf_item.get("value") or "")))
                continue
            dtype = (cdef.data_type or "text").lower()
            spec = CUSTOM_FIELD_TYPE_SPECS.get(dtype, CUSTOM_FIELD_TYPE_SPECS["text"])
            default_op = (
                "contains" if dtype in ("multiselect", "text", "description", "multiline", "address", "link")
                else "exists" if dtype in ("image", "video")
                else "equals"
            )
            op = str(cf_item.get("operator") or default_op).strip().lower()
            if op not in spec["operators"]:
                op = default_op

            val = cf_item.get("values") if cf_item.get("values") is not None else cf_item.get("value")
            if op == "between" and isinstance(val, str):
                parts = re.split(r"\s*(?:\.\.|–|-|to|,|\|)\s*", val.strip(), maxsplit=1)
                if len(parts) == 2:
                    val = [parts[0].strip(), parts[1].strip()]
            if dtype in ("number", "currency") and op != "exists":
                if isinstance(val, list):
                    val = [parse_colloquial_number(x) for x in val]
                    val = [x for x in val if x is not None]
                else:
                    val = parse_colloquial_number(val)
            elif dtype == "boolean" or op == "exists":
                if isinstance(val, str):
                    val = val.strip().lower() in ("true", "1", "yes", "نعم")
                else:
                    val = bool(val) if val is not None else True

            if val is None or val == "" or val == []:
                continue
            short_lbl = cdef.label.split("/")[0].strip() if "/" in (cdef.label or "") else (cdef.label or cdef.key)
            def _fmt_scalar(v: Any) -> str:
                if isinstance(v, float) and v.is_integer():
                    return f"{int(v):,}"
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    return f"{v:,}"
                return str(v)
            if isinstance(val, bool):
                disp_v = ("متوفر" if val else "غير متوفر") if op == "exists" else ("نعم" if val else "لا")
            elif isinstance(val, list):
                disp_v = f"{_fmt_scalar(val[0])} – {_fmt_scalar(val[1])}" if op == "between" and len(val) == 2 else "، ".join(_fmt_scalar(x) for x in val)
            else:
                base_s = _fmt_scalar(val)
                if op in ("gte", "gt", "after"):
                    disp_v = f"من {base_s}" if dtype in ("number", "currency") else f"بعد {base_s}"
                elif op in ("lte", "lt", "before"):
                    disp_v = f"حتى {base_s}" if dtype in ("number", "currency") else f"قبل {base_s}"
                else:
                    disp_v = base_s
            filters.append(_make_filter("properties", f"custom:{cdef.key}", op, val, short_lbl, disp_v))
            applied.append(AppliedFilter(key=f"custom_{cdef.key}", label=f"{short_lbl}: {disp_v}"))

    sort_by = args.get("sort_by")
    _SORT_LABELS = {
        "price_asc": "الترتيب: الأقل سعراً",
        "price_desc": "الترتيب: الأعلى سعراً",
        "area_desc": "الترتيب: الأكبر مساحة",
        "area_asc": "الترتيب: الأصغر مساحة",
        "newest": "الترتيب: الأحدث",
    }
    if sort_by in _SORT_LABELS:
        applied.append(AppliedFilter(key="sort", label=_SORT_LABELS[sort_by]))

    cards, total = QueryExecutor._execute_properties(
        actor,
        filters,
        limit=20,
        offset=0,
        sort_by=sort_by,
        target_price=target_p,
        target_area=target_a,
    )

    # Smart Multi-Stage Auto-Relaxation when exact search returns 0 results
    relaxed_note = None
    applied_assumptions: List[str] = []

    def _try_relax(candidate_filters: List[TypedFilter], note: str, assumption: str, replace_applied: Optional[Tuple[str, str]] = None, drop_applied_keys: Optional[Tuple[str, ...]] = None) -> bool:
        nonlocal cards, total, filters, applied, relaxed_note
        c_cards, c_total = QueryExecutor._execute_properties(
            actor, candidate_filters, limit=20, offset=0, sort_by=sort_by, target_price=target_p, target_area=target_a
        )
        if c_total > 0:
            cards, total = c_cards, c_total
            filters = candidate_filters
            if replace_applied:
                rk, rlbl = replace_applied
                applied = [AppliedFilter(key=rk, label=rlbl, relaxed=True) if a.key == rk else a for a in applied]
            if drop_applied_keys:
                applied = [
                    AppliedFilter(
                        key=a.key,
                        label=a.label if "(مُخفّف)" in a.label else f"{a.label} (مُخفّف)",
                        relaxed=True,
                    )
                    if a.key in drop_applied_keys else a
                    for a in applied
                ]
            relaxed_note = note
            applied_assumptions.append(assumption)
            return True
        return False

    # Stage 1: Price relaxation (±30% target_price, or +20% max_price, or -20% min_price)
    if total == 0 and target_p is not None:
        lo_w, hi_w = round(target_p * 0.70), round(target_p * 1.30)
        wide_filters = [
            _make_filter("properties", "price", "between", [lo_w, hi_w], "السعر", f"قريب من {int(target_p):,} ج.م")
            if f.field == "price" else f
            for f in filters
        ]
        _try_relax(
            wide_filters,
            f"ملقتش عقار بسعر {int(target_p):,} ج.م بالضبط، لكن وسّعت النطاق وجبتلك أقرب خيارات متاحة",
            f"توسيع نطاق السعر إلى ±30% حول {int(target_p):,} ج.م",
            replace_applied=("target_price", f"قريب من: {int(target_p):,} ج.م (±30%)"),
        )
    elif total == 0 and max_p is not None and min_p is None:
        hi_w = round(max_p * 1.20)
        wide_filters = [
            _make_filter("properties", "price", "lte", hi_w, "السعر", f"حتى {int(hi_w):,} ج.م")
            if f.field == "price" and f.operator in ("lte", "lt") else f
            for f in filters
        ]
        _try_relax(
            wide_filters,
            f"ملقتش عقارات تحت {int(max_p):,} ج.م، لكن وسّعت السعر شوية لحد {int(hi_w):,} ج.م وجبتلك أقرب خيارات",
            f"توسيع الحد الأقصى للسعر +20% حتى {int(hi_w):,} ج.م",
            replace_applied=("max_price", f"السعر: حتى {int(hi_w):,} ج.م (+20%)"),
        )
    elif total == 0 and min_p is not None and max_p is None:
        lo_w = max(0, round(min_p * 0.80))
        wide_filters = [
            _make_filter("properties", "price", "gte", lo_w, "السعر", f"من {int(lo_w):,} ج.م")
            if f.field == "price" and f.operator in ("gte", "gt") else f
            for f in filters
        ]
        _try_relax(
            wide_filters,
            f"ملقتش عقارات فوق {int(min_p):,} ج.م، لكن وسّعت الحد الأدنى لـ {int(lo_w):,} ج.م وجبتلك أقرب خيارات",
            f"توسيع الحد الأدنى للسعر -20% من {int(lo_w):,} ج.م",
            replace_applied=("min_price", f"السعر: من {int(lo_w):,} ج.م (-20%)"),
        )

    # Stage 2: Area relaxation (±25% target_area, or ±20% min/max area)
    if total == 0 and target_a is not None:
        lo_a, hi_a = max(20, round(target_a * 0.75)), round(target_a * 1.25)
        wide_filters = [
            _make_filter("properties", "area", "between", [lo_a, hi_a], "المساحة", f"قريب من {int(target_a)} م²")
            if f.field == "area" else f
            for f in filters
        ]
        _try_relax(
            wide_filters,
            f"ملقتش مساحة {int(target_a)} م² بالضبط، لكن وسّعت نطاق المساحة (±25%) وجبتلك أقرب خيارات",
            f"توسيع نطاق المساحة إلى ±25% حول {int(target_a)} م²",
            replace_applied=("target_area", f"المساحة: قريب من {int(target_a)} م² (±25%)"),
        )
    elif total == 0 and min_a is not None and max_a is None:
        lo_a = max(20, round(min_a * 0.80))
        wide_filters = [
            _make_filter("properties", "area", "gte", lo_a, "المساحة", f"من {int(lo_a)} م²")
            if f.field == "area" and f.operator in ("gte", "gt") else f
            for f in filters
        ]
        _try_relax(
            wide_filters,
            f"ملقتش مساحات من {int(min_a)} م²، لكن وسّعت الحد الأدنى لـ {int(lo_a)} م² وجبتلك أقرب خيارات",
            f"توسيع الحد الأدنى للمساحة إلى {int(lo_a)} م²",
            replace_applied=("min_area", f"المساحة: +{int(lo_a)} م² (-20%)"),
        )

    # Stage 3: Bedrooms relaxation (min_bedrooms - 1 when >= 2)
    if total == 0 and min_b_i is not None and min_b_i >= 2 and max_b_i is None:
        relaxed_beds = min_b_i - 1
        wide_filters = [
            _make_filter("properties", "bedrooms", "gte", relaxed_beds, "الغرف", f"{relaxed_beds}+ غرف")
            if f.field == "bedrooms" else f
            for f in filters
        ]
        _try_relax(
            wide_filters,
            f"ملقتش {min_b_i}+ غرف بنفس الشروط، لكن جبتلك أقرب خيارات بداية من {relaxed_beds} غرف",
            f"تخفيف شرط الغرف من {min_b_i}+ إلى {relaxed_beds}+",
            replace_applied=("bedrooms", f"الغرف: {relaxed_beds}+"),
        )

    # Stage 4: Drop one strict secondary constraint while preserving location, type, transaction & price
    if total == 0 and len(filters) >= 2:
        _RELAXABLE_SECONDARY = (
            ("floor", ("floor", "min_floor", "max_floor"), "الدور"),
            ("furnishing", ("furnishing",), "الفرش"),
            ("finishing", ("finishing",), "التشطيب"),
            ("payment_type", ("payment_type",), "طريقة السداد"),
            ("search_text", ("search_text",), "الكلمة المفتاحية"),
        )
        for field_key, app_keys, ar_name in _RELAXABLE_SECONDARY:
            if any(f.field == field_key for f in filters):
                candidate_filters = [f for f in filters if f.field != field_key]
                if candidate_filters and _try_relax(
                    candidate_filters,
                    f"ملقتش تطابق حرفي، لكن جبتلك أقرب خيارات متاحة بعد تخفيف شرط {ar_name}",
                    f"تم تخفيف شرط {ar_name} لعرض أقرب نتائج متاحة",
                    drop_applied_keys=app_keys,
                ):
                    break

    # Build natural conversational Arabic reply
    loc_label = next((a.label.split(": ", 1)[1] for a in applied if a.key in ("location", "governorate")), None)
    type_label = next((a.label.split(": ", 1)[1] for a in applied if a.key == "type"), "عقار")

    if total == 0:
        filter_summary = "، ".join(a.label for a in applied[:3])
        if filter_summary:
            reply_text = f"ملقتش عقارات مطابقة حالياً ({filter_summary}). ممكن تجرب توسّع نطاق السعر أو المنطقة عشان أطلعلك أقرب خيارات متاحة."
        else:
            reply_text = "ملقتش عقارات مطابقة للبحث ده حالياً. جرب تبحث بالمنطقة أو نوع العقار فقط."
        suggestions = _build_property_suggestions(loc_label, type_label, empty=True, prop_args=args)
        return {
            "status": "empty",
            "domain": "properties",
            "reply_text": reply_text,
            "applied_filters": applied,
            "filters": filters,
            "applied_assumptions": applied_assumptions,
            "cards": [],
            "total": 0,
            "suggested_queries": suggestions,
        }

    # Natural Arabic count phrasing
    if relaxed_note:
        reply_text = f"{relaxed_note}:"
    else:
        if total == 1:
            count_phrase = f"لقيت لك {type_label} واحد مطابق" if type_label == "عقار" else f"لقيت لك {type_label} واحدة مطابقة"
        elif total == 2:
            count_phrase = "لقيت لك شقتين متاحين" if type_label == "شقة" else "لقيت لك نتيجتين مطابقتين"
        else:
            count_phrase = f"لقيت لك {total} نتائج مطابقة"

        loc_suffix = f" في {loc_label}" if loc_label else ""
        budget_suffix = f" في حدود {int(target_p):,} ج.م" if target_p is not None else ""
        top_card = cards[0] if cards else None
        highlight = ""
        if top_card and top_card.title:
            if sort_by == "price_asc" and top_card.price_display:
                highlight = f" — الأقل سعراً «{top_card.title}» بسعر {top_card.price_display}"
            elif sort_by == "price_desc" and top_card.price_display:
                highlight = f" — الأعلى سعراً «{top_card.title}» بسعر {top_card.price_display}"
            elif sort_by == "area_desc":
                highlight = f" — الأكبر مساحة «{top_card.title}»"
            elif sort_by == "area_asc":
                highlight = f" — الأصغر مساحة «{top_card.title}»"
            elif sort_by == "newest":
                highlight = f" — الأحدث «{top_card.title}»"
            elif target_p is not None and top_card.price_display:
                highlight = f" — أقربها سعراً «{top_card.title}» ({top_card.price_display})"
            elif total <= 3 and top_card.price_display:
                highlight = f" — أبرزها «{top_card.title}» ({top_card.price_display})"

        reply_text = f"{count_phrase}{loc_suffix}{budget_suffix}{highlight}:"
    suggestions = _build_property_suggestions(loc_label, type_label, empty=False, prop_args=args)

    return {
        "status": "success",
        "domain": "properties",
        "reply_text": reply_text,
        "applied_filters": applied,
        "filters": filters,
        "applied_assumptions": applied_assumptions,
        "cards": cards,
        "total": total,
        "suggested_queries": suggestions,
    }


def _build_property_suggestions(
    loc_label: Optional[str],
    type_label: str,
    empty: bool,
    prop_args: Optional[Dict[str, Any]] = None,
) -> List[str]:
    loc = loc_label or "المنصورة"
    args = prop_args or {}
    t_plural = "شقق" if type_label in ("شقة", "عقار") else type_label
    if empty:
        return [
            f"كل العقارات المتاحة في {loc}",
            f"{t_plural} متاحة في {loc} بالتقسيط",
            "أرخص الشقق المتاحة حالياً",
        ]
    chips: List[str] = []
    if args.get("sort_by") != "price_asc":
        chips.append(f"أرخص {t_plural} في {loc}")
    if args.get("payment_type") == "cash":
        chips.append(f"{t_plural} في {loc} بالتقسيط")
    elif args.get("payment_type") == "installments":
        chips.append(f"أرخص {t_plural} كاش في {loc}")
    else:
        chips.append(f"{t_plural} في {loc} بالتقسيط")
    if args.get("sort_by") != "area_desc":
        chips.append(f"أكبر {t_plural} مساحة في {loc}")
    chips.append("معاينات النهاردة")
    return chips[:3]


def _execute_search_viewings(actor: UserAccount, args: Dict[str, Any]) -> Dict[str, Any]:
    from app import clients_service

    query_args: Dict[str, str] = {}
    applied: List[AppliedFilter] = []
    filters: List[TypedFilter] = []

    date_from = str(args.get("date_from") or "").strip()
    date_to = str(args.get("date_to") or "").strip()
    status = str(args.get("status") or "").strip().lower()
    client_name = str(args.get("client_name") or "").strip()
    mine_only = bool(args.get("mine_only"))

    if date_from:
        query_args["date_from"] = date_from
    if date_to:
        query_args["date_to"] = date_to
    if status in ("scheduled", "cancelled", "done", "awaiting_feedback"):
        query_args["status"] = status
    if mine_only and getattr(actor, "account_code", None):
        query_args["agent"] = actor.account_code
        applied.append(AppliedFilter(key="agent", label="المعاينات: معايناتي"))

    if date_from and date_to and date_from == date_to:
        applied.append(AppliedFilter(key="date", label=f"التاريخ: {date_from}"))
        filters.append(_make_filter("viewings", "date", "equals", date_from, "التاريخ", date_from))
    elif date_from and date_to:
        applied.append(AppliedFilter(key="date", label=f"الفترة: {date_from} – {date_to}"))
        filters.append(_make_filter("viewings", "date", "between", [date_from, date_to], "الفترة", f"{date_from} – {date_to}"))
    elif date_from:
        applied.append(AppliedFilter(key="date_from", label=f"من تاريخ: {date_from}"))
        filters.append(_make_filter("viewings", "date", "gte", date_from, "من تاريخ", date_from))

    _VIEWING_STATUS_AR = {
        "scheduled": ("مجدولة", "info"),
        "done": ("تمت", "success"),
        "cancelled": ("ملغية", "danger"),
        "awaiting_feedback": ("بانتظار التقييم", "warning"),
    }
    if status in _VIEWING_STATUS_AR:
        st_lbl = _VIEWING_STATUS_AR[status][0]
        applied.append(AppliedFilter(key="status", label=f"الحالة: {st_lbl}"))
        filters.append(_make_filter("viewings", "status", "equals", status, "الحالة", st_lbl))

    if client_name:
        applied.append(AppliedFilter(key="client", label=f"العميل: {client_name}"))
        filters.append(_make_filter("viewings", "client", "contains", client_name, "العميل", client_name))

    try:
        rows = clients_service.list_viewings_for_user(actor, query_args)
    except Exception as exc:
        logger.warning("CoreChat viewings query failed: %s", exc)
        rows = []

    if client_name:
        needle = norm_ar(client_name)
        filtered_rows = []
        for v in rows:
            c = v.get("client") or {}
            hay = " ".join(
                str(x or "")
                for x in (c.get("name"), c.get("label"), c.get("display_phone"), c.get("phone"))
            )
            if needle in norm_ar(hay):
                filtered_rows.append(v)
        rows = filtered_rows

    # Sort upcoming/scheduled viewings chronologically (soonest first)
    if status == "scheduled" or (date_from and not status):
        rows = sorted(rows, key=lambda v: str(v.get("scheduled_at") or ""))

    total = len(rows)
    cards: List[ResultCard] = []
    for v in rows[:20]:
        client = v.get("client") or {}
        prop = v.get("property") or {}
        agent = v.get("agent") or {}
        v_status = str(v.get("status") or "scheduled").lower()
        if v.get("awaiting_feedback"):
            badge_lbl, badge_var = _VIEWING_STATUS_AR["awaiting_feedback"]
        else:
            badge_lbl, badge_var = _VIEWING_STATUS_AR.get(v_status, (v_status, "neutral"))

        c_name = client.get("name") or client.get("label") or client.get("display_phone") or "عميل"
        p_title = prop.get("title") or prop.get("code") or ""
        title = f"معاينة {c_name}" + (f" — {p_title}" if p_title else "")
        when_str = " ".join(x for x in (v.get("cairo_date"), v.get("cairo_time")) if x)

        meta_items: List[str] = []
        metadata: List[CardMetadataItem] = []
        if when_str:
            meta_items.append(when_str)
            metadata.append(CardMetadataItem(label="الموعد", value=when_str, is_bold=True, icon="calendar"))
        if prop.get("code"):
            meta_items.append(prop["code"])
            metadata.append(CardMetadataItem(label="العقار", value=prop["code"], icon="home"))
        if agent.get("name"):
            meta_items.append(agent["name"])
            metadata.append(CardMetadataItem(label="الوكيل", value=agent["name"], icon="user"))
        if client.get("display_phone"):
            metadata.append(CardMetadataItem(label="الهاتف", value=client["display_phone"], icon="phone"))

        actions: List[CardAction] = []
        client_href = v.get("client_href") or client.get("href")
        if client_href:
            actions.append(CardAction(label="ملف العميل", action_type="navigate", target=client_href, variant="primary", icon="user"))
        if prop.get("href"):
            actions.append(CardAction(label="عرض العقار", action_type="navigate", target=prop["href"], variant="secondary", icon="external-link"))

        cards.append(
            ResultCard(
                id=f"viewing_{v.get('id')}",
                card_type="viewing",
                title=title,
                subtitle=prop.get("city") or None,
                price_display=when_str or None,
                location=prop.get("city") or None,
                code=prop.get("code") or None,
                badge=badge_lbl,
                badge_variant=badge_var,
                meta_items=meta_items,
                metadata=metadata,
                actions=actions,
            )
        )

    suggestions = [
        "معاينات النهاردة",
        "معاينات بكرة",
        "معاينات بانتظار التقييم",
    ]
    if total == 0:
        return {
            "status": "empty",
            "domain": "viewings",
            "reply_text": "مفيش معاينات مطابقة في الفترة دي حالياً.",
            "applied_filters": applied,
            "filters": filters,
            "cards": [],
            "total": 0,
            "suggested_queries": suggestions,
        }

    reply_text = (
        "لقيت لك معاينة واحدة:" if total == 1
        else "لقيت لك معاينتين:" if total == 2
        else f"لقيت لك {total} معاينات:"
    )
    return {
        "status": "success",
        "domain": "viewings",
        "reply_text": reply_text,
        "applied_filters": applied,
        "filters": filters,
        "cards": cards,
        "total": total,
        "suggested_queries": suggestions,
    }


def _execute_search_contacts(actor: UserAccount, args: Dict[str, Any]) -> Dict[str, Any]:
    filters: List[TypedFilter] = []
    applied: List[AppliedFilter] = []

    if args.get("waiting_for_reply"):
        filters.append(_make_filter("contacts", "waiting_for_reply", "equals", True, "الحالة", "منتظر رد"))
        applied.append(AppliedFilter(key="waiting_for_reply", label="الحالة: منتظر رد"))
    if args.get("name"):
        nm = str(args["name"]).strip()
        filters.append(_make_filter("contacts", "name", "contains", nm, "الاسم", nm))
        applied.append(AppliedFilter(key="name", label=f"الاسم: {nm}"))
    if args.get("phone"):
        ph = str(args["phone"]).strip()
        filters.append(_make_filter("contacts", "phone", "contains", ph, "الهاتف", ph))
        applied.append(AppliedFilter(key="phone", label=f"الهاتف: {ph}"))
    if args.get("notes"):
        nt = str(args["notes"]).strip()
        filters.append(_make_filter("contacts", "notes", "contains", nt, "ملاحظات", nt))
        applied.append(AppliedFilter(key="notes", label=f"ملاحظات: {nt}"))
    if args.get("assigned_agent"):
        ag = str(args["assigned_agent"]).strip()
        filters.append(_make_filter("contacts", "assigned_agent", "contains", ag, "الوكيل", ag))
        applied.append(AppliedFilter(key="assigned_agent", label=f"الوكيل: {ag}"))
    if args.get("source"):
        src = str(args["source"]).strip()
        filters.append(_make_filter("contacts", "source", "contains", src, "المصدر", src))
        applied.append(AppliedFilter(key="source", label=f"المصدر: {src}"))
    if args.get("city"):
        _, canon, ar_lbl = normalize_location(args["city"])
        if canon:
            filters.append(_make_filter("contacts", "city", "equals", canon, "المنطقة", ar_lbl or canon))
            applied.append(AppliedFilter(key="city", label=f"المنطقة: {ar_lbl or canon}"))
    if args.get("property_type"):
        pt = normalize_property_type(args["property_type"])
        if pt:
            pt_ar = _PROPERTY_TYPE_AR.get(pt, pt)
            filters.append(_make_filter("contacts", "property_type", "equals", pt, "الاهتمام", pt_ar))
            applied.append(AppliedFilter(key="property_type", label=f"الاهتمام: {pt_ar}"))

    cards, total = QueryExecutor.execute(actor, "contacts", filters, limit=20, offset=0)

    if total == 0:
        if args.get("waiting_for_reply"):
            reply_text = "ممتاز! مفيش عملاء منتظرين رد حالياً، كل المحادثات متتابعة."
        else:
            reply_text = "ملقتش عملاء مطابقين للبحث ده. جرب تبحث بالاسم أو جزء من رقم الهاتف."
        return {
            "status": "empty",
            "domain": "contacts",
            "reply_text": reply_text,
            "applied_filters": applied,
            "filters": filters,
            "cards": [],
            "total": 0,
            "suggested_queries": [
                "عرض أحدث العملاء",
                "لخص لي الرسائل غير المقروءة",
                "ما هي مهامي المفتوحة اليوم؟",
            ],
        }

    if args.get("waiting_for_reply"):
        reply_text = f"في {total} عملاء منتظرين رد حالياً — تقدر تفتح محادثة أي عميل منهم مباشرة:"
    else:
        reply_text = f"لقيت لك {total} عملاء مطابقين:"

    return {
        "status": "success",
        "domain": "contacts",
        "reply_text": reply_text,
        "applied_filters": applied,
        "filters": filters,
        "cards": cards,
        "total": total,
        "suggested_queries": [
            "لخص لي الرسائل غير المقروءة",
            "ما هي مهامي المفتوحة اليوم؟",
            "شقق متاحة في المنصورة بأقل من 2 مليون",
        ],
    }


def _execute_search_messages(actor: UserAccount, args: Dict[str, Any]) -> Dict[str, Any]:
    filters: List[TypedFilter] = []
    applied: List[AppliedFilter] = []

    if args.get("unread_only"):
        filters.append(_make_filter("messages", "read_state", "equals", "unread", "الحالة", "غير مقروءة"))
        applied.append(AppliedFilter(key="read_state", label="الحالة: غير مقروءة"))
    if args.get("unanswered_only"):
        filters.append(_make_filter("messages", "unanswered", "equals", True, "الرد", "بدون رد"))
        applied.append(AppliedFilter(key="unanswered", label="الرد: بدون رد"))
    if args.get("sender"):
        s = str(args["sender"]).strip()
        filters.append(_make_filter("messages", "sender", "contains", s, "المرسل", s))
        applied.append(AppliedFilter(key="sender", label=f"المرسل: {s}"))
    if args.get("keyword"):
        kw = str(args["keyword"]).strip()
        filters.append(_make_filter("messages", "body", "contains", kw, "المحتوى", kw))
        applied.append(AppliedFilter(key="keyword", label=f"كلمة: {kw}"))
    if args.get("direction"):
        d = str(args["direction"]).strip().lower()
        if d in ("in", "out"):
            d_ar = "وارد" if d == "in" else "صادر"
            filters.append(_make_filter("messages", "direction", "equals", d, "الاتجاه", d_ar))
            applied.append(AppliedFilter(key="direction", label=f"الاتجاه: {d_ar}"))
    if args.get("agent"):
        ag = str(args["agent"]).strip()
        filters.append(_make_filter("messages", "agent", "contains", ag, "الوكيل", ag))
        applied.append(AppliedFilter(key="agent", label=f"الوكيل: {ag}"))
    if args.get("source"):
        src = str(args["source"]).strip().lower()
        filters.append(_make_filter("messages", "source", "equals", src, "المصدر", src))
        applied.append(AppliedFilter(key="source", label=f"المصدر: {src}"))
    if args.get("msg_type"):
        mt = str(args["msg_type"]).strip().lower()
        filters.append(_make_filter("messages", "msg_type", "equals", mt, "النوع", mt))
        applied.append(AppliedFilter(key="msg_type", label=f"النوع: {mt}"))
    if args.get("has_phone") is not None:
        hp = bool(args["has_phone"])
        filters.append(_make_filter("messages", "has_phone", "equals", hp, "رقم هاتف", "نعم" if hp else "لا"))
        applied.append(AppliedFilter(key="has_phone", label="يحتوي رقم هاتف" if hp else "بدون رقم هاتف"))
    if args.get("date"):
        dt = str(args["date"]).strip()
        filters.append(_make_filter("messages", "date", "equals", dt, "التاريخ", dt))
        applied.append(AppliedFilter(key="date", label=f"التاريخ: {dt}"))

    cards, total = QueryExecutor.execute(actor, "messages", filters, limit=20, offset=0)

    if total == 0:
        if args.get("unread_only") or args.get("unanswered_only"):
            reply_text = "مفيش رسائل غير مقروءة حالياً — صندوق الوارد عندك نظيف تماماً."
        else:
            reply_text = "ملقتش رسائل مطابقة للبحث ده. جرب البحث باسم العميل أو عرض كل الرسائل غير المقروءة."
        return {
            "status": "empty",
            "domain": "messages",
            "reply_text": reply_text,
            "applied_filters": applied,
            "filters": filters,
            "cards": [],
            "total": 0,
            "suggested_queries": [
                "مين العملاء اللي منتظرين رد؟",
                "ما هي مهامي المفتوحة اليوم؟",
                "شقق متاحة في المنصورة بأقل من 2 مليون",
            ],
        }

    if args.get("unread_only"):
        senders = list(dict.fromkeys(c.title for c in cards[:3] if c.title))
        senders_str = " و".join(senders)
        reply_text = f"عندك {total} رسائل غير مقروءة" + (f" أبرزها من {senders_str}:" if senders_str else ":")
    else:
        reply_text = f"لقيت لك {total} رسائل مطابقة:"

    return {
        "status": "success",
        "domain": "messages",
        "reply_text": reply_text,
        "applied_filters": applied,
        "filters": filters,
        "cards": cards,
        "total": total,
        "suggested_queries": [
            "مين العملاء اللي منتظرين رد؟",
            "ما هي مهامي المفتوحة اليوم؟",
            "شقق متاحة في المنصورة بأقل من 2 مليون",
        ],
    }


def _execute_search_tasks(actor: UserAccount, args: Dict[str, Any]) -> Dict[str, Any]:
    filters: List[TypedFilter] = []
    applied: List[AppliedFilter] = []

    if args.get("status"):
        st = str(args["status"]).strip().lower()
        st_map = {"open": "مفتوحة", "in_progress": "قيد التنفيذ", "done": "مكتملة"}
        if st in st_map:
            filters.append(_make_filter("tasks", "status", "equals", st, "الحالة", st_map[st]))
            applied.append(AppliedFilter(key="status", label=f"الحالة: {st_map[st]}"))
    if args.get("priority"):
        pr = str(args["priority"]).strip().lower()
        pr_map = {"high": "عالية", "medium": "متوسطة", "low": "منخفضة"}
        if pr in pr_map:
            filters.append(_make_filter("tasks", "priority", "equals", pr, "الأولوية", pr_map[pr]))
            applied.append(AppliedFilter(key="priority", label=f"الأولوية: {pr_map[pr]}"))
    if args.get("overdue_only"):
        filters.append(_make_filter("tasks", "overdue", "equals", True, "التوقيت", "متأخرة"))
        applied.append(AppliedFilter(key="overdue", label="التوقيت: متأخرة"))
    if args.get("title_keyword"):
        kw = str(args["title_keyword"]).strip()
        filters.append(_make_filter("tasks", "title", "contains", kw, "العنوان", kw))
        applied.append(AppliedFilter(key="title", label=f"العنوان: {kw}"))
    if args.get("property_code"):
        pc = str(args["property_code"]).strip().upper()
        filters.append(_make_filter("tasks", "property_code", "contains", pc, "العقار", pc))
        applied.append(AppliedFilter(key="property_code", label=f"العقار: {pc}"))
    if args.get("agent"):
        ag = str(args["agent"]).strip()
        filters.append(_make_filter("tasks", "agent", "contains", ag, "الوكيل", ag))
        applied.append(AppliedFilter(key="agent", label=f"الوكيل: {ag}"))
    if args.get("kind"):
        kd = str(args["kind"]).strip().lower()
        filters.append(_make_filter("tasks", "kind", "equals", kd, "النوع", kd))
        applied.append(AppliedFilter(key="kind", label=f"النوع: {kd}"))
    if args.get("due_date"):
        dd = str(args["due_date"]).strip()
        filters.append(_make_filter("tasks", "due_date", "equals", dd, "الموعد", dd))
        applied.append(AppliedFilter(key="due_date", label=f"الموعد: {dd}"))

    cards, total = QueryExecutor.execute(actor, "tasks", filters, limit=20, offset=0)

    if total == 0:
        reply_text = "مفيش مهام مطابقة حالياً — يومك فاضي ومرتب."
        return {
            "status": "empty",
            "domain": "tasks",
            "reply_text": reply_text,
            "applied_filters": applied,
            "filters": filters,
            "cards": [],
            "total": 0,
            "suggested_queries": [
                "لخص لي الرسائل غير المقروءة",
                "مين العملاء اللي منتظرين رد؟",
                "شقق متاحة في المنصورة بأقل من 2 مليون",
            ],
        }

    reply_text = f"عندك {total} مهام مطابقة:"
    return {
        "status": "success",
        "domain": "tasks",
        "reply_text": reply_text,
        "applied_filters": applied,
        "filters": filters,
        "cards": cards,
        "total": total,
        "suggested_queries": [
            "المهام المتأخرة",
            "لخص لي الرسائل غير المقروءة",
            "مين العملاء اللي منتظرين رد؟",
        ],
    }


def _execute_analytics_tool(actor: UserAccount, args: Dict[str, Any], raw_query: str) -> Dict[str, Any]:
    """Execute analytical query strictly statelessly."""
    from .schema import FilterChange

    proposal = rule_based_interpret(raw_query, active_domain=None, active_filters=[], actor=actor)
    domain = args.get("domain") or proposal.domain or "properties"
    operation = args.get("operation") or proposal.operation or "count"

    proposal.domain = domain
    proposal.operation = operation
    if args.get("target_field"):
        proposal.target_field = args["target_field"]
        if not args.get("group_by_fields"):
            proposal.group_by_fields = [args["target_field"]] if operation in ("group_by", "rank") else []
    if args.get("group_by_fields"):
        proposal.group_by_fields = list(args["group_by_fields"])

    # Merge explicit filter arguments passed by Gemini on run_crm_analytics
    existing_fields = {ch.field.lower() for ch in proposal.filter_changes}
    for key_arg, field_name in (
        ("property_type", "property_type"),
        ("transaction", "transaction"),
        ("availability", "availability"),
        ("status", "status"),
        ("governorate", "governorate"),
        ("city", "city"),
        ("inventory", "inventory"),
        ("furnishing", "furnishing"),
        ("floor", "floor"),
    ):
        if args.get(key_arg) and field_name not in existing_fields:
            proposal.filter_changes.append(
                FilterChange(operation="add", domain=domain, field=field_name, operator="equals", value=args[key_arg])
            )
    if isinstance(args.get("custom_filters"), list):
        for cf_item in args["custom_filters"]:
            if isinstance(cf_item, dict) and cf_item.get("key"):
                cf_key = strip_custom_prefix(str(cf_item["key"]))
                cf_val = cf_item.get("values") if cf_item.get("values") is not None else cf_item.get("value")
                proposal.filter_changes.append(
                    FilterChange(
                        operation="add",
                        domain=domain,
                        field=f"custom:{cf_key}",
                        operator=str(cf_item.get("operator") or "equals").lower(),
                        value=cf_val,
                    )
                )

    plan = QueryPlanner.plan(domain, None, [], proposal.filter_changes, proposal=proposal, actor=actor)
    exec_res = QueryExecutor.execute_analytical(actor, plan, limit=20, offset=0)

    cards = exec_res.get("cards", [])
    summary = exec_res.get("summary")
    breakdown = exec_res.get("breakdown")
    headline = exec_res.get("headline") or plan.headline or "إليك ملخص التحليل:"
    applied = [
        AppliedFilter(key=f.field, label=f"{f.label}: {f.display_value}")
        for f in plan.filters
    ]
    has_data = bool(cards or summary or breakdown)

    return {
        "status": "success" if has_data else "empty",
        "domain": domain,
        "reply_text": headline,
        "applied_filters": applied,
        "filters": plan.filters,
        "cards": cards,
        "summary": summary,
        "breakdown": breakdown,
        "applied_assumptions": exec_res.get("applied_assumptions", []),
        "total": (exec_res.get("pagination") or {}).get("total", len(cards)),
        "suggested_queries": [
            "شقق متاحة في المنصورة بأقل من 2 مليون",
            "ايه اكتر مدينة عندنا فيها شقق؟",
            "مين العملاء اللي منتظرين رد؟",
        ],
    }


# =============================================================================
# COLLOQUIAL / OFFLINE FALLBACK ROUTER (WHEN GEMINI IS NOT CONFIGURED)
# =============================================================================

_GREETING_RE = re.compile(
    r"^(?:اهلا|أهلا|أهلاً|مرحبا|مرحباً|السلام عليكم|سلام عليكم|ازيك|إزيك|ازيكم|عامل ايه|صباح الخير|مساء الخير|هاي|هلو|hi|hello|hey|good morning|good evening|good afternoon)[\s!؟?.,،]*$",
    re.IGNORECASE,
)

_HELP_OR_CAPABILITY_RE = re.compile(
    r"(?:اسمك\s*ايه|ما\s*اسمك|مين\s*انت|انت\s*مين|عرفني\s*بنفسك|هويتك|ازاي\s*استخدمك|استخدمك\s*ازاي|كيف\s*استخدمك|طريقة\s*الاستخدام|دليل\s*الاستخدام|بتشتغل\s*ازاي|بتعمل\s*ايه|تقدر\s*تعمل\s*ايه|تساعدني\s*في\s*ايه|who\s*are\s*you|what\s*(?:is|'s)\s*your\s*name|your\s*name|how\s*(?:do\s*i\s*|to\s*)use|what\s*can\s*you\s*do|\bhelp\b|مساعدة|مساعده)",
    re.IGNORECASE,
)


def _build_identity_response() -> Dict[str, Any]:
    """Return CoreChat's visual identity card with its name and interactive 'How to Use' guide."""
    identity_card = ResultCard(
        id="corechat_identity",
        card_type="identity",
        title="CoreChat",
        subtitle="المساعد الذكي لنظام CoreCRM العقاري",
        badge="متصل",
        badge_variant="success",
        meta_items=[
            "فهم اللهجة المصرية والفصحى",
            "افتراضات ذكية للأسعار والمساحات",
            "كل رسالة مستقلة بذاتها",
        ],
        metadata=[
            CardMetadataItem(
                label="البحث في العقارات",
                value="شقه بمليون و نص في المنصورة",
                icon="building-2",
            ),
            CardMetadataItem(
                label="متابعة العملاء",
                value="مين العملاء اللي منتظرين رد؟",
                icon="users",
            ),
            CardMetadataItem(
                label="ملخص الرسائل",
                value="لخص لي الرسائل غير المقروءة",
                icon="message-square",
            ),
            CardMetadataItem(
                label="المهام اليومية",
                value="ما هي مهامي المفتوحة اليوم؟",
                icon="check-square",
            ),
        ],
        actions=[
            CardAction(
                label="جرّب: شقق بالمنصورة تحت 2م",
                action_type="run_query",
                target="شقق متاحة في المنصورة بأقل من 2 مليون",
                variant="primary",
                icon="search",
            ),
            CardAction(
                label="عملاء منتظرين رد",
                action_type="run_query",
                target="مين العملاء اللي منتظرين رد؟",
                variant="ghost",
                icon="message-square",
            ),
        ],
    )
    return {
        "status": "chat",
        "domain": "general",
        "reply_text": (
            "أنا CoreChat، المساعد الذكي الخاص بنظام CoreCRM. "
            "تقدر تكتبلي بأي أسلوب طبيعي (مصري أو فصحى أو إنجليزي) في العقارات أو العملاء أو الرسائل أو المهام — "
            "كل رسالة مستقلة بذاتها ومش محتاج تحفظ أوامر ثابتة. جرّب أي مثال من البطاقة دي:"
        ),
        "applied_filters": [],
        "filters": [],
        "cards": [identity_card],
        "total": 0,
        "suggested_queries": list(DEFAULT_STARTER_QUERIES),
    }

_WAITING_CLIENTS_RE = re.compile(
    r"(?:مردوش|ما\s*ردوش|محدش\s*رد|منتظرين\s*رد|بانتظار\s*الرد|مستنيين\s*رد|عملا\s*مردوش|عملاء\s*مردوش|waiting\s*for\s*reply|unanswered\s*clients)",
    re.IGNORECASE,
)

_BARGAIN_RE = re.compile(r"(?:لقطة|لقطه|ارخص|أرخص|فرصة|فرصه|اقل\s*سعر|أقل\s*سعر|cheapest|lowest\s*price|best\s*deal)", re.IGNORECASE)
_EXPENSIVE_RE = re.compile(r"(?:اغلى|أغلى|اعلى\s*سعر|أعلى\s*سعر|most\s*expensive|highest\s*price)", re.IGNORECASE)
_LARGEST_RE = re.compile(r"(?:اكبر\s*مساح[ةه]|أكبر\s*مساح[ةه]|الاكبر|الأكبر|اكبر\s*(?:شقة|شقه|شقق|فيلا|فلل|عقار|عقارات)|أكبر\s*(?:شقة|شقه|شقق|فيلا|فلل|عقار|عقارات)|اوسع|أوسع|largest|biggest)", re.IGNORECASE)
_SMALLEST_RE = re.compile(r"(?:اصغر\s*مساح[ةه]|أصغر\s*مساح[ةه]|الاصغر|الأصغر|اصغر\s*(?:شقة|شقه|شقق|عقار|عقارات)|أصغر\s*(?:شقة|شقه|شقق|عقار|عقارات)|smallest)", re.IGNORECASE)
_NEWEST_RE = re.compile(r"(?:احدث|أحدث|الاحدث|الأحدث|المضاف[ةه]?\s*حديثا|newest|latest)", re.IGNORECASE)
_CASH_RE = re.compile(r"(?:\bكاش\b|\bcash\b)", re.IGNORECASE)
_INSTALLMENTS_RE = re.compile(r"(?:تقسيط|بالتقسيط|اقساط|أقساط|قسط|installment)", re.IGNORECASE)
_VIEWINGS_RE = re.compile(r"(?:معاينات|معاينة|معاينه|معايناتي|viewings?)", re.IGNORECASE)

_AR_DIGITS_TRANS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")

_COLLOQUIAL_ROOMS_NUM_RE = re.compile(r"(?<!\d)(\d{1,2})\s*(?:اوض[ةه]?|أوض[ةه]?|اوض|أوض)", re.IGNORECASE)
_COLLOQUIAL_TWO_ROOMS_RE = re.compile(r"(?:اوضتين|أوضتين|غرفتين)", re.IGNORECASE)
_COLLOQUIAL_ONE_ROOM_RE = re.compile(r"(?:(?<!\d)اوض[ةه](?!\s*و)|(?<!\d)أوض[ةه](?!\s*و)|غرف[ةه]\s*واحد[ةه])", re.IGNORECASE)
_COLLOQUIAL_TWO_BATHS_RE = re.compile(r"(?:حمامين)", re.IGNORECASE)
_BRIDE_READY_RE = re.compile(r"(?:شق[ةه]\s*عريس|للعرسان|جاهز[ةه]?\s*للسكن)", re.IGNORECASE)
_HAS_MEDIA_YES_RE = re.compile(r"(?:بصور|مع\s*صور|فيها\s*صور|with\s*(?:photos|images|media))", re.IGNORECASE)
_HAS_MEDIA_NO_RE = re.compile(r"(?:بدون\s*صور|من\s*غير\s*صور|مفيش\s*صور|without\s*(?:photos|images|media)|no\s*(?:photos|images))", re.IGNORECASE)
_STREET_LANDMARK_RE = re.compile(
    r"(?:شارع|ش\.|كمبوند|كومباوند|برج|ميدان|ابراج|أبراج|تطوير|منطقة|حي)\s+([\u0600-\u06FFa-zA-Z0-9]+(?:\s+[\u0600-\u06FFa-zA-Z0-9]+){0,2})",
    re.IGNORECASE,
)
_LANDMARK_STOP_WORDS = {
    "تحت", "فوق", "اقل", "أقل", "اكثر", "أكثر", "اكتر", "أكتر", "ب", "في", "ف",
    "من", "الي", "إلى", "ل", "كاش", "تقسيط", "بالتقسيط", "للبيع", "للايجار", "للإيجار",
    "بسعر", "بحدود", "حوالي", "متر", "غرف", "اوض", "دور", "مليون", "الف", "ألف",
}
_FEATURE_KEYWORDS = (
    ("بحري", "بحري"),
    ("ناصيه", "ناصية"),
    ("واجهه", "واجهة"),
    ("اسانسير", "أسانسير"),
    ("مصعد", "أسانسير"),
    ("جراج", "جراج"),
    ("روف", "روف"),
    ("جنينه", "حديقة"),
    ("حديقه", "حديقة"),
    ("حمام سباحه", "حمام سباحة"),
)


def _cairo_today():
    return datetime.now(_CAIRO_TZ).date()


_AR_WB_L = r"(?<![\u0600-\u06FFa-zA-Z])"
_AR_WB_R = r"(?![\u0600-\u06FFa-zA-Z])"


def _extract_viewings_args(raw_query: str, norm: str) -> Dict[str, Any]:
    today = _cairo_today()
    args: Dict[str, Any] = {}

    if re.search(rf"{_AR_WB_L}(?:النهارد[ةه]|اليوم|today){_AR_WB_R}", norm, re.IGNORECASE):
        iso_d = today.isoformat()
        args["date_from"] = iso_d
        args["date_to"] = iso_d
    elif re.search(rf"{_AR_WB_L}(?:بكر[ةه]|غدا|غداً|tomorrow){_AR_WB_R}", norm, re.IGNORECASE):
        tmr = (today + timedelta(days=1)).isoformat()
        args["date_from"] = tmr
        args["date_to"] = tmr
    elif re.search(rf"{_AR_WB_L}(?:امبارح|امس|yesterday){_AR_WB_R}", norm, re.IGNORECASE):
        yd = (today - timedelta(days=1)).isoformat()
        args["date_from"] = yd
        args["date_to"] = yd
    elif re.search(rf"{_AR_WB_L}(?:الاسبوع\s*ده|هذا\s*الاسبوع|this\s*week){_AR_WB_R}", norm, re.IGNORECASE):
        args["date_from"] = today.isoformat()
        args["date_to"] = (today + timedelta(days=6)).isoformat()
    elif re.search(rf"{_AR_WB_L}(?:الجاي[ةه]?|القادم[ةه]?|upcoming){_AR_WB_R}", norm, re.IGNORECASE):
        args["date_from"] = today.isoformat()
        args["status"] = "scheduled"

    if re.search(r"(?:تقييم|متاخر[ةه]?|بدون\s*تقييم|awaiting\s*feedback)", norm, re.IGNORECASE):
        args["status"] = "awaiting_feedback"
    elif re.search(r"(?:ملغي[ةه]?|ملغاه|cancelled|canceled)", norm, re.IGNORECASE):
        args["status"] = "cancelled"
    elif re.search(r"(?:تمت|مكتمل[ةه]?|خلصت|done|completed)", norm, re.IGNORECASE):
        args["status"] = "done"
    elif re.search(r"(?:مجدول[ةه]?|scheduled)", norm, re.IGNORECASE):
        args["status"] = "scheduled"

    if re.search(r"(?:معايناتي|my\s*viewings?)", norm, re.IGNORECASE):
        args["mine_only"] = True

    m_client = re.search(r"(?:معاين(?:ات|ة|ه)\s*(?:العميل|عميل|لعميل|لـ)?\s+)([\u0600-\u06FFa-zA-Z0-9]+(?:\s+[\u0600-\u06FFa-zA-Z0-9]+)?)", raw_query.strip(), re.IGNORECASE)
    if m_client:
        cand = m_client.group(1).strip()
        cand_norm = norm_ar(cand)
        if cand_norm not in {
            "النهارده", "اليوم", "بكره", "غدا", "امبارح", "امس", "الجايه", "القادمه",
            "الاسبوع", "الشهر", "متاخره", "ملغيه", "تمت", "مكتمله", "مجدوله", "بانتظار", "بدون",
            "today", "tomorrow", "upcoming", "done", "cancelled",
        }:
            args["client_name"] = cand
    return args


def _extract_colloquial_property_hints(raw_query: str, norm: str, prop_args: Dict[str, Any]) -> None:
    """Enrich prop_args with Egyptian Arabic colloquial hints without overriding explicit filters."""
    q_ascii_digits = norm.translate(_AR_DIGITS_TRANS)

    # 1. Dual/singular colloquial bedrooms & bathrooms
    if "bedrooms" not in prop_args:
        m_rooms = _COLLOQUIAL_ROOMS_NUM_RE.search(q_ascii_digits)
        if m_rooms:
            val = int(m_rooms.group(1))
            if 1 <= val <= 20:
                prop_args["bedrooms"] = val
        elif _COLLOQUIAL_TWO_ROOMS_RE.search(norm):
            prop_args["bedrooms"] = 2
        elif _COLLOQUIAL_ONE_ROOM_RE.search(norm):
            prop_args["bedrooms"] = 1

    if "bathrooms" not in prop_args and _COLLOQUIAL_TWO_BATHS_RE.search(norm):
        prop_args["bathrooms"] = 2

    # 2. Slang presets ("شقة عريس", "جاهزة للسكن")
    if _BRIDE_READY_RE.search(norm):
        if "property_type" not in prop_args and ("شقه" in norm or "عريس" in norm or "للعرسان" in norm):
            prop_args["property_type"] = "apartment"
        if "availability" not in prop_args:
            prop_args["availability"] = "available"

    # 3. Colloquial floor shortcuts
    if not any(k in prop_args for k in ("floor", "min_floor", "max_floor")):
        floor_patterns = (
            (r"(?:دور\s*ارضي|الدور\s*الارضي|ground\s*floor)", "G"),
            (r"(?:دور\s*اول|الدور\s*الاول|first\s*floor)", "1"),
            (r"(?:دور\s*(?:تاني|ثاني)|الدور\s*(?:التاني|الثاني)|second\s*floor)", "2"),
            (r"(?:دور\s*(?:تالت|ثالث)|الدور\s*(?:التالت|الثالث)|third\s*floor)", "3"),
            (r"(?:دور\s*رابع|الدور\s*الرابع|fourth\s*floor)", "4"),
            (r"(?:دور\s*خامس|الدور\s*الخامس|fifth\s*floor)", "5"),
        )
        for pat, fl_val in floor_patterns:
            if re.search(pat, norm, re.IGNORECASE):
                prop_args["floor"] = fl_val
                break

    # 4. Furnishing hints
    if "furnishing" not in prop_args:
        if re.search(r"(?:نص\s*فرش|نصف\s*مفروش|semi[\s-]*furnished)", norm, re.IGNORECASE):
            prop_args["furnishing"] = "semi_furnished"
        elif re.search(r"(?:بدون\s*فرش|غير\s*مفروش|فاضي[ةه]?|unfurnished)", norm, re.IGNORECASE):
            prop_args["furnishing"] = "unfurnished"
        elif re.search(r"(?:مفروش[ةه]?|بالفرش|furnished)", norm, re.IGNORECASE):
            prop_args["furnishing"] = "furnished"

    # 5. Media presence hints
    if "has_media" not in prop_args:
        if _HAS_MEDIA_NO_RE.search(norm):
            prop_args["has_media"] = False
        elif _HAS_MEDIA_YES_RE.search(norm):
            prop_args["has_media"] = True

    # 6. Recency / date filters in Cairo timezone (strict word boundaries so e.g. 'خامس' never matches 'امس')
    if "created_after" not in prop_args and "created_before" not in prop_args:
        today = _cairo_today()
        if re.search(rf"{_AR_WB_L}(?:النهارد[ةه]|اليوم|today){_AR_WB_R}", norm, re.IGNORECASE):
            prop_args["created_after"] = today.isoformat()
        elif re.search(rf"{_AR_WB_L}(?:امبارح|امس|yesterday){_AR_WB_R}", norm, re.IGNORECASE):
            yd = (today - timedelta(days=1)).isoformat()
            prop_args["created_after"] = yd
            prop_args["created_before"] = yd
        elif re.search(rf"{_AR_WB_L}(?:الاسبوع\s*ده|هذا\s*الاسبوع|this\s*week){_AR_WB_R}", norm, re.IGNORECASE):
            prop_args["created_after"] = (today - timedelta(days=6)).isoformat()
        elif re.search(rf"{_AR_WB_L}(?:الشهر\s*ده|هذا\s*الشهر|this\s*month){_AR_WB_R}", norm, re.IGNORECASE):
            prop_args["created_after"] = today.replace(day=1).isoformat()

    # 6b. Area suffix comparators ("150 متر و اعلي", "150 متر وطالع", "150 متر و اقل")
    m_area_min = re.search(
        r"(?<!\d)(\d{2,4})\s*(?:متر|م2|م²|m2|sqm)\s*(?:و\s*(?:اعلي|فوق|اكبر|اكتر|اكثر|طالع)|وانت\s*طالع|او\s*(?:اعلي|اكبر|اكتر|اكثر)|فيما\s*فوق|فما\s*فوق|\+)",
        q_ascii_digits,
        re.IGNORECASE,
    )
    if m_area_min:
        prop_args.pop("target_area", None)
        prop_args["min_area"] = float(m_area_min.group(1))
    else:
        m_area_max = re.search(
            r"(?<!\d)(\d{2,4})\s*(?:متر|م2|م²|m2|sqm)\s*(?:و\s*(?:اقل|تحت|اصغر|نازل)|وانت\s*نازل|او\s*(?:اقل|اصغر)|فيما\s*اقل|فما\s*اقل|بالكتير)",
            q_ascii_digits,
            re.IGNORECASE,
        )
        if m_area_max:
            prop_args.pop("target_area", None)
            prop_args["max_area"] = float(m_area_max.group(1))

    # 7. Street / compound / landmark or high-signal feature keyword -> search_text
    if "search_text" not in prop_args:
        m_st = _STREET_LANDMARK_RE.search(raw_query)
        if m_st:
            raw_phrase = m_st.group(0).strip()
            words = raw_phrase.split()
            cleaned = [words[0]]
            for w in words[1:]:
                if norm_ar(w) in _LANDMARK_STOP_WORDS or re.fullmatch(r"\d+[مm]?", w.translate(_AR_DIGITS_TRANS), re.IGNORECASE):
                    break
                cleaned.append(w)
            if len(cleaned) >= 2:
                candidate_phrase = " ".join(cleaned)
                # Don't duplicate a canonical city/locality already captured in city_or_area
                if norm_ar(candidate_phrase) != norm_ar(str(prop_args.get("city_or_area") or "")):
                    prop_args["search_text"] = candidate_phrase
        if "search_text" not in prop_args:
            has_cf_utilities = any(cf.get("key") == "utilities" for cf in (prop_args.get("custom_filters") or []))
            for norm_kw, display_kw in _FEATURE_KEYWORDS:
                if has_cf_utilities and display_kw == "أسانسير":
                    continue
                if re.search(rf"{_AR_WB_L}(?:ب|و|ال)?{re.escape(norm_kw)}{_AR_WB_R}", norm):
                    prop_args["search_text"] = display_kw
                    break


def _fallback_parse_and_execute(actor: UserAccount, raw_query: str) -> Dict[str, Any]:
    """Flexible stateless fallback when Gemini API key is not configured or unavailable."""
    norm = norm_ar(raw_query)

    # 1. Greeting
    if _GREETING_RE.match(raw_query.strip()) or _GREETING_RE.match(norm):
        return {
            "status": "chat",
            "domain": "general",
            "reply_text": "أهلاً بك! قولي بتدور على إيه في العقارات أو العملاء أو المعاينات أو الرسائل وهجيبهولك فوراً.",
            "applied_filters": [],
            "filters": [],
            "cards": [],
            "total": 0,
            "suggested_queries": DEFAULT_STARTER_QUERIES[:3],
        }

    # 2. Identity / Help / How-to-use question
    if _HELP_OR_CAPABILITY_RE.search(raw_query) or _HELP_OR_CAPABILITY_RE.search(norm):
        return _build_identity_response()

    # 3. Viewings ("معاينات النهاردة", "معاينات بكرة", "معايناتي", "upcoming viewings")
    if _VIEWINGS_RE.search(raw_query) or _VIEWINGS_RE.search(norm):
        return _execute_search_viewings(actor, _extract_viewings_args(raw_query, norm))

    # 4. Clients waiting for reply ("عملا مردوش", "مين العملاء اللي منتظرين رد؟")
    if _WAITING_CLIENTS_RE.search(raw_query) or _WAITING_CLIENTS_RE.search(norm):
        return _execute_search_contacts(actor, {"waiting_for_reply": True})

    # 5. Colloquial compact property shortcuts & sorting intents
    has_bargain = bool(_BARGAIN_RE.search(raw_query) or _BARGAIN_RE.search(norm))
    has_expensive = bool(_EXPENSIVE_RE.search(raw_query) or _EXPENSIVE_RE.search(norm))
    has_largest = bool(_LARGEST_RE.search(raw_query) or _LARGEST_RE.search(norm))
    has_smallest = bool(_SMALLEST_RE.search(raw_query) or _SMALLEST_RE.search(norm))
    has_newest = bool(_NEWEST_RE.search(raw_query) or _NEWEST_RE.search(norm))
    has_cash = bool(_CASH_RE.search(raw_query) or _CASH_RE.search(norm))
    has_inst = bool(_INSTALLMENTS_RE.search(raw_query) or _INSTALLMENTS_RE.search(norm))

    # Smart Arabic price expression extractor (handles 'مليون و نص', '2م', 'مليون الا ربع', 'بمليون ونص', etc.)
    smart_price_kind, smart_price_val = extract_smart_arabic_price(raw_query)

    # Check existing rule_based_interpret (strictly stateless: active_domain=None, active_filters=[], actor=actor)
    proposal = rule_based_interpret(raw_query, active_domain=None, active_filters=[], actor=actor)

    # Analytical operations (count, count_distinct, avg, sum, min, max, group_by, rank, compare, unmet_demand, percentage)
    if proposal.operation and proposal.operation not in ("search",):
        plan = QueryPlanner.plan(proposal.domain, None, [], proposal.filter_changes, proposal=proposal, actor=actor)
        if not plan.is_valid:
            return {
                "status": "invalid_query",
                "domain": plan.domain,
                "reply_text": "في تعارض بين شروط البحث في الرسالة دي. جرب تعدّل الأرقام أو النطاق وهجيبلك النتائج فوراً.",
                "applied_filters": [],
                "filters": [],
                "cards": [],
                "total": 0,
                "suggested_queries": DEFAULT_STARTER_QUERIES[:3],
            }
        exec_res = QueryExecutor.execute_analytical(actor, plan, limit=20, offset=0)
        cards = exec_res.get("cards", [])
        summary = exec_res.get("summary")
        breakdown = exec_res.get("breakdown")
        applied = [AppliedFilter(key=f.field, label=f"{f.label}: {f.display_value}") for f in plan.filters]
        return {
            "status": "success" if (cards or summary or breakdown) else "empty",
            "domain": plan.domain,
            "reply_text": exec_res.get("headline") or plan.headline or "إليك نتيجة التحليل:",
            "applied_filters": applied,
            "filters": plan.filters,
            "cards": cards,
            "summary": summary,
            "breakdown": breakdown,
            "applied_assumptions": exec_res.get("applied_assumptions", []),
            "total": (exec_res.get("pagination") or {}).get("total", len(cards)),
            "suggested_queries": DEFAULT_STARTER_QUERIES[:3],
        }

    # Check if this is genuinely a CRM query or out-of-context/general chat
    crm_keywords_re = re.compile(
        r"(?:شقة|شقه|شقق|منزل|بيت|بيوت|بدروم|سرداب|ستوديو|استوديو|تاون هاوس|توين هاوس|فيلا|فلل|دوبلكس|بنتهاوس|شاليه|مكتب|اداري|إداري|محل|عيادة|عياده|مبنى|عمارة|مخزن|ارض|أرض|عقار|عقارات|متر|غرف|غرفة|غرفه|مليون|الف|ألف|كاش|تقسيط|لقطة|لقطه|عميل|عملاء|عملا|رسالة|رساله|رسائل|محادثة|محادثات|مهام|مهمة|مهمه|تاسك|واتساب|apartment|house|basement|studio|townhouse|villa|duplex|penthouse|chalet|office|commercial|clinic|building|warehouse|land|property|properties|flat|contact|client|message|unread|task|tasks|price|budget)",
        re.IGNORECASE,
    )
    has_crm_signal = bool(
        proposal.filter_changes
        or smart_price_val is not None
        or has_bargain
        or has_expensive
        or has_largest
        or has_smallest
        or has_newest
        or has_cash
        or has_inst
        or _BRIDE_READY_RE.search(norm)
        or _HAS_MEDIA_YES_RE.search(norm)
        or _HAS_MEDIA_NO_RE.search(norm)
        or crm_keywords_re.search(raw_query)
        or crm_keywords_re.search(norm)
    )

    if not has_crm_signal:
        return {
            "status": "chat",
            "domain": "general",
            "reply_text": "أقدر أساعدك بشكل أفضل لو حددتلي بتدور على عقار (مثل: شقة في المنصورة تحت 2 مليون)، أو عملاء منتظرين رد، أو رسائل غير مقروءة، أو مهامك المفتوحة.",
            "applied_filters": [],
            "filters": [],
            "cards": [],
            "total": 0,
            "suggested_queries": DEFAULT_STARTER_QUERIES[:3],
        }

    # Dispatch by domain using our clean tool executors
    if proposal.domain == "messages":
        args: Dict[str, Any] = {}
        for ch in proposal.filter_changes:
            if ch.field == "read_state" and ch.value == "unread":
                args["unread_only"] = True
            elif ch.field == "unanswered":
                args["unanswered_only"] = True
            elif ch.field == "sender":
                args["sender"] = ch.value
            elif ch.field == "body":
                args["keyword"] = ch.value
            elif ch.field == "direction":
                args["direction"] = ch.value
        return _execute_search_messages(actor, args)

    if proposal.domain == "tasks":
        args = {}
        for ch in proposal.filter_changes:
            if ch.field == "status":
                args["status"] = ch.value
            elif ch.field == "priority":
                args["priority"] = ch.value
            elif ch.field == "overdue":
                args["overdue_only"] = True
            elif ch.field == "title":
                args["title_keyword"] = ch.value
        return _execute_search_tasks(actor, args)

    if proposal.domain == "contacts":
        args = {}
        for ch in proposal.filter_changes:
            if ch.field == "name":
                args["name"] = ch.value
            elif ch.field == "phone":
                args["phone"] = ch.value
            elif ch.field == "city":
                args["city"] = ch.value
            elif ch.field == "property_type":
                args["property_type"] = ch.value
        return _execute_search_contacts(actor, args)

    # Properties domain
    prop_args: Dict[str, Any] = {}
    for ch in proposal.filter_changes:
        if ch.field == "governorate":
            prop_args["governorate"] = ch.value
        elif ch.field == "city":
            prop_args["city_or_area"] = ch.value
        elif ch.field == "address":
            prop_args["search_text"] = ch.value
        elif ch.field == "property_type":
            prop_args["property_type"] = ch.value
        elif ch.field == "transaction":
            prop_args["transaction"] = ch.value
        elif ch.field == "price" and ch.operator == "between" and isinstance(ch.value, list) and len(ch.value) == 2:
            prop_args["min_price"] = ch.value[0]
            prop_args["max_price"] = ch.value[1]
        elif ch.field == "price_min" or (ch.field == "price" and ch.operator in ("gte", "gt")):
            prop_args["min_price"] = ch.value
        elif ch.field == "price_max" or (ch.field == "price" and ch.operator in ("lte", "lt")):
            prop_args["max_price"] = ch.value
        elif ch.field == "price" and ch.operator == "equals":
            try:
                if float(ch.value) >= 1000:
                    prop_args["target_price"] = ch.value
            except (ValueError, TypeError):
                pass
        elif ch.field == "area" and ch.operator == "between" and isinstance(ch.value, list) and len(ch.value) == 2:
            prop_args["min_area"] = ch.value[0]
            prop_args["max_area"] = ch.value[1]
        elif ch.field == "area" and ch.operator in ("gte", "gt"):
            prop_args["min_area"] = ch.value
        elif ch.field == "area" and ch.operator in ("lte", "lt"):
            prop_args["max_area"] = ch.value
        elif ch.field == "area" and ch.operator == "equals":
            prop_args["target_area"] = ch.value
        elif ch.field == "bedrooms":
            if ch.operator == "between" and isinstance(ch.value, list) and len(ch.value) == 2:
                prop_args["bedrooms"] = ch.value[0]
                prop_args["max_bedrooms"] = ch.value[1]
            elif ch.operator in ("lte", "lt"):
                prop_args["max_bedrooms"] = ch.value
            else:
                prop_args["bedrooms"] = ch.value
        elif ch.field == "bathrooms":
            if ch.operator == "between" and isinstance(ch.value, list) and len(ch.value) == 2:
                prop_args["bathrooms"] = ch.value[0]
                prop_args["max_bathrooms"] = ch.value[1]
            elif ch.operator in ("lte", "lt"):
                prop_args["max_bathrooms"] = ch.value
            else:
                prop_args["bathrooms"] = ch.value
        elif ch.field == "floor":
            if ch.operator == "between" and isinstance(ch.value, list) and len(ch.value) == 2:
                prop_args["min_floor"] = ch.value[0]
                prop_args["max_floor"] = ch.value[1]
            elif ch.operator in ("gte", "gt"):
                prop_args["min_floor"] = ch.value
            elif ch.operator in ("lte", "lt"):
                prop_args["max_floor"] = ch.value
            else:
                prop_args["floor"] = ch.value
        elif ch.field == "furnishing":
            prop_args["furnishing"] = ch.value
        elif ch.field == "status":
            prop_args["status"] = ch.value
        elif ch.field == "currency":
            prop_args["currency"] = ch.value
        elif ch.field == "code":
            prop_args["code"] = ch.value
        elif ch.field == "source":
            prop_args["source"] = ch.value
        elif ch.field == "has_media":
            prop_args["has_media"] = ch.value
        elif ch.field == "inventory":
            prop_args["inventory"] = ch.value
        elif ch.field in ("price_per_meter_max", "price_per_meter") and ch.operator in ("lte", "lt"):
            prop_args["max_price_per_meter"] = ch.value
        elif ch.field in ("price_per_meter_min", "price_per_meter") and ch.operator in ("gte", "gt"):
            prop_args["min_price_per_meter"] = ch.value
        elif ch.field in ("down_payment_max", "down_payment") and ch.operator in ("lte", "lt"):
            prop_args["max_down_payment"] = ch.value
        elif ch.field in ("down_payment_min", "down_payment") and ch.operator in ("gte", "gt"):
            prop_args["min_down_payment"] = ch.value
        elif ch.field == "installments_years":
            if ch.operator in ("lte", "lt"):
                prop_args["max_installments_years"] = ch.value
            else:
                prop_args["min_installments_years"] = ch.value
        elif ch.field == "created_at":
            if ch.operator == "between" and isinstance(ch.value, list) and len(ch.value) == 2:
                prop_args["created_after"] = ch.value[0]
                prop_args["created_before"] = ch.value[1]
            elif ch.operator in ("gte", "gt", "after"):
                prop_args["created_after"] = ch.value
            elif ch.operator in ("lte", "lt", "before"):
                prop_args["created_before"] = ch.value
        elif ch.field in ("is_incomplete", "ai_enabled", "has_facebook_urls", "created_by_code"):
            prop_args[ch.field] = ch.value
        elif ch.field == "delivery_year":
            prop_args["delivery_year"] = ch.value
        elif ch.field == "availability":
            prop_args["availability"] = ch.value
        elif ch.field == "finishing":
            prop_args["finishing"] = ch.value
        elif ch.field == "meters":
            prop_args.setdefault("meters", [])
            if isinstance(ch.value, list):
                prop_args["meters"].extend(ch.value)
            else:
                prop_args["meters"].append(ch.value)
        elif ch.field == "build_year" and ch.operator == "between" and isinstance(ch.value, list) and len(ch.value) == 2:
            prop_args["min_build_year"] = ch.value[0]
            prop_args["max_build_year"] = ch.value[1]
        elif ch.field == "build_year" and ch.operator in ("gte", "gt"):
            prop_args["min_build_year"] = ch.value
        elif ch.field == "build_year" and ch.operator in ("lte", "lt"):
            prop_args["max_build_year"] = ch.value
        elif ch.field == "build_year" and ch.operator == "equals":
            prop_args["min_build_year"] = ch.value
            prop_args["max_build_year"] = ch.value
        elif ch.field.startswith("custom:"):
            cf_key = strip_custom_prefix(ch.field)
            prop_args.setdefault("custom_filters", [])
            entry: Dict[str, Any] = {"key": cf_key, "operator": ch.operator}
            if isinstance(ch.value, list):
                entry["values"] = ch.value
            else:
                entry["value"] = ch.value
            prop_args["custom_filters"].append(entry)

    # Detect Egyptian city/locality in raw_query if rule_based_interpret only set governorate
    # Use strict Arabic word boundaries so e.g. 'بدروم' (basement) NEVER matches 'بدر' (Badr City).
    if "city_or_area" not in prop_args:
        for canon_loc, (_gov, _lvl, aliases) in EGYPTIAN_LOCALITIES.items():
            matched_alias = False
            for a in aliases:
                na = norm_ar(a)
                if len(na) < 3:
                    continue
                if re.search(rf"{_AR_WB_L}{re.escape(na)}{_AR_WB_R}", norm):
                    matched_alias = True
                    break
            if matched_alias:
                prop_args["city_or_area"] = canon_loc
                # If governorate was auto-inferred from this city, keep only the more specific city filter
                if prop_args.get("governorate") == _gov and not any(
                    re.search(rf"{_AR_WB_L}{re.escape(norm_ar(ga))}{_AR_WB_R}", norm)
                    for ga in (EGYPTIAN_GOVERNORATES.get(_gov, {}).get("aliases") or [])
                ):
                    prop_args.pop("governorate", None)
                break

    has_price_range = ("min_price" in prop_args and "max_price" in prop_args)
    if not has_price_range and smart_price_kind and smart_price_val is not None:
        # Prefer smart Arabic fractional/target price over partial rule_based_interpret price
        if smart_price_kind == "target_price":
            prop_args.pop("min_price", None)
            prop_args.pop("max_price", None)
            prop_args["target_price"] = smart_price_val
        elif smart_price_kind == "max_price":
            prop_args.pop("target_price", None)
            prop_args["max_price"] = smart_price_val
        elif smart_price_kind == "min_price":
            prop_args.pop("target_price", None)
            prop_args["min_price"] = smart_price_val
        # Guard against rule_based_interpret misreading '2م' (2 million) as 2 sqm area
        for area_k in ("min_area", "max_area", "target_area"):
            if prop_args.get(area_k) is not None and float(prop_args[area_k]) < 15:
                prop_args.pop(area_k, None)
    # Enrich with colloquial Egyptian Arabic hints (rooms/baths slang, floor, furnishing, media, recency, street/features)
    _extract_colloquial_property_hints(raw_query, norm, prop_args)

    if has_cash and "payment_type" not in prop_args:
        prop_args["payment_type"] = "cash"
    elif has_inst and "payment_type" not in prop_args:
        prop_args["payment_type"] = "installments"
    if has_bargain:
        prop_args["sort_by"] = "price_asc"
    elif has_expensive:
        prop_args["sort_by"] = "price_desc"
    elif has_largest:
        prop_args["sort_by"] = "area_desc"
    elif has_smallest:
        prop_args["sort_by"] = "area_asc"
    elif has_newest:
        prop_args["sort_by"] = "newest"

    return _execute_search_properties(actor, prop_args)


# =============================================================================
# MAIN ENTRY POINT: STATELESS CONVERSATIONAL TURN
# =============================================================================

def _resolve_gemini_config() -> Dict[str, Any]:
    from app import services
    configured_model = services.get_setting("ai_model", "") or os.environ.get("GEMINI_MODEL", "")
    cfg = gemini.config(configured_model or None)
    if cfg.get("key") and not cfg.get("model"):
        global _RESOLVED_MODEL
        if not _RESOLVED_MODEL:
            try:
                available = gemini.discover_models(cfg["key"])
                _RESOLVED_MODEL = available[0] if available else "gemini-2.5-flash"
            except Exception:
                _RESOLVED_MODEL = "gemini-2.5-flash"
        cfg["model"] = _RESOLVED_MODEL
    return cfg


def handle_stateless_query(actor: UserAccount, raw_query: str) -> CoreChatResponse:
    """Process a single self-contained user message statelessly and return CoreChatResponse."""
    start_time = time.perf_counter()
    req_id = f"cc_{int(time.time() * 1000)}"
    text = fix_arabic_keyboard_typos((raw_query or "").strip())

    if not text:
        return CoreChatResponse(
            schema_version="3.0",
            request_id=req_id,
            status="chat",
            domain=CoreChatDomain.GENERAL.value,
            reply_text="اكتب اللي بتدور عليه في العقارات أو العملاء أو الرسائل وهجيبهولك فوراً.",
            headline="اكتب اللي بتدور عليه في العقارات أو العملاء أو الرسائل وهجيبهولك فوراً.",
            applied_filters=[],
            cards=[],
            suggested_queries=DEFAULT_STARTER_QUERIES[:3],
            execution_time_ms=round((time.perf_counter() - start_time) * 1000, 2),
        )

    result: Optional[Dict[str, Any]] = None
    cfg = _resolve_gemini_config()

    if cfg.get("key") and cfg.get("model"):
        try:
            ai_res = gemini.generate_with_tools(
                cfg,
                _build_copilot_system_prompt(actor),
                text,
                tools=_build_copilot_tools(actor),
                tool_mode="AUTO",
                temperature=0.2,
            )
            fcalls = ai_res.get("function_calls") or []
            if fcalls:
                fc = fcalls[0]
                tool_name = fc["name"]
                tool_args = fc.get("args") or {}
                if tool_name == "search_properties":
                    result = _execute_search_properties(actor, tool_args)
                elif tool_name == "search_contacts":
                    result = _execute_search_contacts(actor, tool_args)
                elif tool_name == "search_messages":
                    result = _execute_search_messages(actor, tool_args)
                elif tool_name == "search_tasks":
                    result = _execute_search_tasks(actor, tool_args)
                elif tool_name == "search_viewings":
                    result = _execute_search_viewings(actor, tool_args)
                elif tool_name == "run_crm_analytics":
                    result = _execute_analytics_tool(actor, tool_args, text)
                elif tool_name == "show_assistant_identity":
                    result = _build_identity_response()
            elif ai_res.get("text"):
                # Direct natural conversational reply (greeting, general real estate Q, out-of-context)
                result = {
                    "status": "chat",
                    "domain": "general",
                    "reply_text": ai_res["text"].strip(),
                    "applied_filters": [],
                    "filters": [],
                    "cards": [],
                    "total": 0,
                    "suggested_queries": DEFAULT_STARTER_QUERIES[:3],
                }
        except Exception as e:
            logger.warning("Gemini tool-calling failed (%s); falling back to stateless parser.", e)

    if result is None:
        result = _fallback_parse_and_execute(actor, text)

    cards: List[ResultCard] = result.get("cards") or []
    total = int(result.get("total", len(cards)))
    applied_filters: List[AppliedFilter] = result.get("applied_filters") or []
    typed_filters: List[TypedFilter] = result.get("filters") or []
    reply_text = result.get("reply_text") or ""
    suggested_queries = result.get("suggested_queries") or DEFAULT_STARTER_QUERIES[:3]

    return CoreChatResponse(
        schema_version="3.0",
        request_id=req_id,
        status=result.get("status", "success"),
        domain=result.get("domain", CoreChatDomain.GENERAL.value),
        reply_text=reply_text,
        headline=reply_text,
        applied_filters=applied_filters,
        suggested_queries=suggested_queries,
        summary=result.get("summary"),
        breakdown=result.get("breakdown"),
        applied_assumptions=result.get("applied_assumptions") or [],
        filters=typed_filters,
        filter_pills=[f.model_dump() for f in typed_filters],
        pagination={"total": total, "limit": 20, "offset": 0, "has_more": total > 20},
        cards=cards,
        execution_time_ms=round((time.perf_counter() - start_time) * 1000, 2),
    )
