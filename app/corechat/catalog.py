"""CoreChat Dynamic Database Schema Catalog.

Provides a structured, authoritative catalog describing CRM analytical and query capabilities.
Derives actual models from:
- CentralProperty (`properties`)
- CustomerRequirement (`demand`)
- ClientContact & Lead (`contacts`)
- UserAccount (`agents`)
- Message & Conversation (`messages`)
- Task (`tasks`)

Each field defines:
- Field identifier and human-readable description
- Data type and semantic type
- Supported filtering operators
- Supported aggregate functions (e.g. count, count_distinct, avg, sum, min, max)
- Supported grouping operations
- Valid enumeration values
- Required actor permissions
"""
from typing import Any, Dict, List, Optional, Set

from flask import has_app_context

# Authoritative mapping from all 13 Basit CRM CustomFieldDefinition.data_type values
# (app/properties.py FIELD_TYPES) to planner FilterDataType, allowed operators, and aggregations.
CUSTOM_FIELD_TYPE_SPECS: Dict[str, Dict[str, Any]] = {
    "text": {
        "planner_type": "text",
        "operators": ["contains", "equals", "starts_with", "exists", "gte", "lte", "gt", "lt", "between"],
        "aggregations": ["count", "count_distinct", "group_by"],
        "grouping": True,
        "icon": "📝",
    },
    "description": {
        "planner_type": "text",
        "operators": ["contains", "equals", "starts_with", "exists"],
        "aggregations": ["count"],
        "grouping": False,
        "icon": "📄",
    },
    "multiline": {
        "planner_type": "text",
        "operators": ["contains", "equals", "starts_with", "exists"],
        "aggregations": ["count"],
        "grouping": False,
        "icon": "📝",
    },
    "address": {
        "planner_type": "text",
        "operators": ["contains", "equals", "starts_with", "exists"],
        "aggregations": ["count", "group_by"],
        "grouping": True,
        "icon": "📍",
    },
    "link": {
        "planner_type": "text",
        "operators": ["exists", "contains", "equals", "starts_with"],
        "aggregations": ["count"],
        "grouping": False,
        "icon": "🔗",
    },
    "image": {
        "planner_type": "text",
        "operators": ["exists", "contains", "equals"],
        "aggregations": ["count"],
        "grouping": False,
        "icon": "🖼️",
    },
    "video": {
        "planner_type": "text",
        "operators": ["exists", "contains", "equals"],
        "aggregations": ["count"],
        "grouping": False,
        "icon": "🎬",
    },
    "number": {
        "planner_type": "number",
        "operators": ["equals", "gte", "lte", "gt", "lt", "between", "exists"],
        "aggregations": ["count", "sum", "avg", "min", "max"],
        "grouping": False,
        "icon": "🔢",
    },
    "currency": {
        "planner_type": "number",
        "operators": ["equals", "gte", "lte", "gt", "lt", "between", "exists"],
        "aggregations": ["count", "sum", "avg", "min", "max"],
        "grouping": False,
        "icon": "💰",
    },
    "date": {
        "planner_type": "date",
        "operators": ["equals", "before", "after", "gte", "lte", "between", "exists"],
        "aggregations": ["count", "min", "max", "group_by"],
        "grouping": True,
        "icon": "📅",
    },
    "boolean": {
        "planner_type": "boolean",
        "operators": ["equals", "exists"],
        "aggregations": ["count", "group_by"],
        "grouping": True,
        "icon": "✅",
    },
    "select": {
        "planner_type": "text",
        "operators": ["equals", "in", "not_in", "contains", "exists"],
        "aggregations": ["count", "count_distinct", "group_by", "distribution"],
        "grouping": True,
        "icon": "🏷️",
    },
    "multiselect": {
        "planner_type": "multiselect",
        "operators": ["contains", "in", "not_in", "equals", "exists"],
        "aggregations": ["count"],
        "grouping": False,
        "icon": "✨",
    },
}

# Core fields that require special permissions to filter or view
PRIVATE_CORE_FIELDS: Set[str] = {"contact_info"}
OWNER_ONLY_CORE_FIELDS: Set[str] = {"ai_enabled", "has_facebook_urls", "created_by_code", "is_incomplete"}


CRM_SCHEMA_CATALOG: Dict[str, Dict[str, Any]] = {
    "properties": {
        "domain": "properties",
        "entity": "central_properties",
        "description": "Real estate inventory units and listings managed by the CRM",
        "capabilities": ["search", "filter", "sort", "count", "count_distinct", "aggregate", "avg", "sum", "max", "min", "distribution", "group_by", "rank", "percentage"],
        "fields": {
            "governorate": {
                "name": "governorate",
                "description": "Egyptian administrative governorate (e.g. Dakahlia, Cairo, Giza, Alexandria)",
                "type": "string",
                "semantic_type": "geographic_administrative_level",
                "operators": ["equals", "in", "contains"],
                "aggregations": ["count_distinct", "group_by", "distribution"],
                "grouping": True,
            },
            "city": {
                "name": "city",
                "description": "City or locality containing the property (e.g. Mansoura, Talkha, Sheikh Zayed)",
                "type": "string",
                "semantic_type": "geographic_city",
                "operators": ["equals", "in", "contains"],
                "aggregations": ["count_distinct", "group_by", "distribution"],
                "grouping": True,
            },
            "address": {
                "name": "address",
                "description": "Street, neighborhood, or detailed address",
                "type": "string",
                "semantic_type": "geographic_address",
                "operators": ["contains", "equals"],
                "aggregations": [],
                "grouping": False,
            },
            "property_type": {
                "name": "property_type",
                "description": "Type of real estate property (apartment, house, basement, studio, office, villa, duplex, penthouse, chalet, townhouse, twin_house, commercial, clinic, building, land, warehouse)",
                "type": "enum",
                "semantic_type": "real_estate_type",
                "enum_values": [
                    "apartment", "house", "basement", "studio", "office", "villa",
                    "duplex", "penthouse", "chalet", "townhouse", "twin_house",
                    "commercial", "clinic", "building", "land", "warehouse",
                ],
                "operators": ["equals", "in"],
                "aggregations": ["count", "count_distinct", "group_by", "distribution"],
                "grouping": True,
            },
            "transaction": {
                "name": "transaction",
                "description": "Transaction purpose (sale or rent)",
                "type": "enum",
                "semantic_type": "transaction_type",
                "enum_values": ["sale", "rent"],
                "operators": ["equals"],
                "aggregations": ["count", "group_by"],
                "grouping": True,
            },
            "price": {
                "name": "price",
                "description": "Property asking price in Egyptian Pounds (EGP)",
                "type": "number",
                "semantic_type": "monetary_amount",
                "operators": ["equals", "gte", "lte", "gt", "lt", "between"],
                "aggregations": ["count", "sum", "avg", "min", "max", "distribution"],
                "grouping": False,
            },
            "price_per_meter": {
                "name": "price_per_meter",
                "description": "Property price per square meter in EGP (سعر المتر)",
                "type": "number",
                "semantic_type": "monetary_amount",
                "operators": ["equals", "gte", "lte", "gt", "lt", "between"],
                "aggregations": ["count", "avg", "min", "max"],
                "grouping": False,
            },
            "down_payment": {
                "name": "down_payment",
                "description": "Required down payment in EGP (المقدم)",
                "type": "number",
                "semantic_type": "monetary_amount",
                "operators": ["equals", "gte", "lte", "gt", "lt", "between"],
                "aggregations": ["count", "avg", "min", "max"],
                "grouping": False,
            },
            "installments_years": {
                "name": "installments_years",
                "description": "Installments duration in years (سنوات التقسيط)",
                "type": "number",
                "semantic_type": "duration",
                "operators": ["equals", "gte", "lte", "gt", "lt", "between"],
                "aggregations": ["count", "avg", "min", "max", "group_by"],
                "grouping": True,
            },
            "delivery_year": {
                "name": "delivery_year",
                "description": "Year of delivery or immediate (سنة الاستلام أو فوري)",
                "type": "string",
                "semantic_type": "delivery_timeframe",
                "operators": ["equals", "contains"],
                "aggregations": ["count", "group_by"],
                "grouping": True,
            },
            "finishing": {
                "name": "finishing",
                "description": "Finishing level (مستوى التشطيب: على الطوب, محارة, على الأحمر, نصف تشطيب, 3/4 تشطيب, لوكس, سوبر لوكس, الترا سوبر لوكس, مفروش بالكامل)",
                "type": "enum",
                "semantic_type": "finishing_level",
                "enum_values": ["على الطوب", "محارة", "على الأحمر", "نصف تشطيب", "3/4 تشطيب", "لوكس", "سوبر لوكس", "الترا سوبر لوكس", "مفروش بالكامل"],
                "operators": ["equals", "in", "contains"],
                "aggregations": ["count", "group_by"],
                "grouping": True,
            },
            "meters": {
                "name": "meters",
                "description": "Utility meters installed (العدادات: عداد الميه, عداد الغاز, عداد الكهربا)",
                "type": "string",
                "semantic_type": "utility_meters",
                "operators": ["contains", "equals", "in"],
                "aggregations": ["count"],
                "grouping": False,
            },
            "build_year": {
                "name": "build_year",
                "description": "Building construction year (سنة البناء e.g. 2018, 2020)",
                "type": "number",
                "semantic_type": "construction_year",
                "operators": ["equals", "gte", "lte", "gt", "lt", "between"],
                "aggregations": ["count", "min", "max", "group_by"],
                "grouping": True,
            },
            "bedrooms": {
                "name": "bedrooms",
                "description": "Number of bedrooms in the property",
                "type": "number",
                "semantic_type": "room_count",
                "operators": ["equals", "gte", "lte", "gt", "lt", "between"],
                "aggregations": ["count", "avg", "min", "max", "group_by"],
                "grouping": True,
            },
            "bathrooms": {
                "name": "bathrooms",
                "description": "Number of bathrooms",
                "type": "number",
                "semantic_type": "room_count",
                "operators": ["equals", "gte", "lte", "gt", "lt", "between"],
                "aggregations": ["count", "avg", "min", "max"],
                "grouping": False,
            },
            "area": {
                "name": "area",
                "description": "Property floor area in square meters (m²)",
                "type": "number",
                "semantic_type": "area_measurement",
                "operators": ["equals", "gte", "lte", "gt", "lt", "between"],
                "aggregations": ["count", "avg", "min", "max"],
                "grouping": False,
            },
            "area_unit": {
                "name": "area_unit",
                "description": "Area measurement unit (m2 or ft2)",
                "type": "enum",
                "semantic_type": "unit",
                "enum_values": ["m2", "ft2"],
                "operators": ["equals", "in"],
                "aggregations": ["count", "group_by"],
                "grouping": True,
            },
            "currency": {
                "name": "currency",
                "description": "Listing currency (EGP, USD, EUR, SAR, AED)",
                "type": "enum",
                "semantic_type": "currency_code",
                "enum_values": ["EGP", "USD", "EUR", "SAR", "AED"],
                "operators": ["equals", "in"],
                "aggregations": ["count", "group_by"],
                "grouping": True,
            },
            "floor": {
                "name": "floor",
                "description": "Property floor level (الدور: G/أرضي, 1..15, السحري, كامل)",
                "type": "string",
                "semantic_type": "floor_level",
                "operators": ["equals", "in", "contains", "gte", "lte", "between"],
                "aggregations": ["count", "group_by"],
                "grouping": True,
            },
            "furnishing": {
                "name": "furnishing",
                "description": "Furnishing status (الفرش: furnished / مفروش, semi_furnished / نصف مفروش, unfurnished / بدون فرش)",
                "type": "enum",
                "semantic_type": "furnishing_status",
                "enum_values": ["furnished", "semi_furnished", "unfurnished"],
                "operators": ["equals", "in"],
                "aggregations": ["count", "group_by"],
                "grouping": True,
            },
            "availability": {
                "name": "availability",
                "description": "Current inventory availability state",
                "type": "enum",
                "semantic_type": "inventory_state",
                "enum_values": ["available", "reserved", "sold", "rented", "unavailable"],
                "operators": ["equals", "in"],
                "aggregations": ["count", "group_by"],
                "grouping": True,
            },
            "status": {
                "name": "status",
                "description": "Publishing lifecycle status (draft, published, unpublished)",
                "type": "enum",
                "semantic_type": "lifecycle_status",
                "enum_values": ["draft", "published", "unpublished"],
                "operators": ["equals", "in"],
                "aggregations": ["count", "group_by"],
                "grouping": True,
            },
            "code": {
                "name": "code",
                "description": "Canonical property code reference (e.g. A001-AAA-000001)",
                "type": "string",
                "semantic_type": "identifier",
                "operators": ["equals", "contains"],
                "aggregations": ["count"],
                "grouping": False,
            },
            "title": {
                "name": "title",
                "description": "Listing title text",
                "type": "string",
                "semantic_type": "text_content",
                "operators": ["contains", "equals"],
                "aggregations": ["count"],
                "grouping": False,
            },
            "description": {
                "name": "description",
                "description": "Full property description text",
                "type": "string",
                "semantic_type": "text_content",
                "operators": ["contains"],
                "aggregations": ["count"],
                "grouping": False,
            },
            "ad": {
                "name": "ad",
                "description": "Formatted client-ready property ad text",
                "type": "string",
                "semantic_type": "text_content",
                "operators": ["contains"],
                "aggregations": ["count"],
                "grouping": False,
            },
            "source": {
                "name": "source",
                "description": "Listing source (e.g. Direct, Dubizzle, Facebook Ad)",
                "type": "string",
                "semantic_type": "lead_source",
                "operators": ["equals", "contains", "in"],
                "aggregations": ["count", "group_by"],
                "grouping": True,
            },
            "inventory": {
                "name": "inventory",
                "description": "Sub-inventory / portfolio bucket name or 3-letter code (e.g. تقسيم خطاب, الشقق, تجاري وأراضي, AAC)",
                "type": "string",
                "semantic_type": "sub_inventory",
                "operators": ["equals", "in", "contains"],
                "aggregations": ["count", "group_by"],
                "grouping": True,
            },
            "has_media": {
                "name": "has_media",
                "description": "Whether the property has attached photos or videos",
                "type": "boolean",
                "semantic_type": "media_presence",
                "operators": ["equals"],
                "aggregations": ["count", "group_by"],
                "grouping": True,
            },
            "created_at": {
                "name": "created_at",
                "description": "Date the property was added to the CRM (YYYY-MM-DD)",
                "type": "date",
                "semantic_type": "timestamp",
                "operators": ["equals", "before", "after", "gte", "lte", "between"],
                "aggregations": ["count", "min", "max"],
                "grouping": False,
            },
            "updated_at": {
                "name": "updated_at",
                "description": "Date the property was last updated (YYYY-MM-DD)",
                "type": "date",
                "semantic_type": "timestamp",
                "operators": ["equals", "before", "after", "gte", "lte", "between"],
                "aggregations": ["count", "min", "max"],
                "grouping": False,
            },
            "published_at": {
                "name": "published_at",
                "description": "Date the property was published (YYYY-MM-DD)",
                "type": "date",
                "semantic_type": "timestamp",
                "operators": ["equals", "before", "after", "gte", "lte", "between"],
                "aggregations": ["count", "min", "max"],
                "grouping": False,
            },
            "contact_info": {
                "name": "contact_info",
                "description": "Private owner/contact info (visible only to owner or property.view_private)",
                "type": "string",
                "semantic_type": "private_contact",
                "operators": ["contains", "equals", "exists"],
                "aggregations": ["count"],
                "grouping": False,
                "private": True,
            },
            "is_incomplete": {
                "name": "is_incomplete",
                "description": "Whether a draft property is missing required publishing fields (owner only)",
                "type": "boolean",
                "semantic_type": "lifecycle_flag",
                "operators": ["equals"],
                "aggregations": ["count", "group_by"],
                "grouping": True,
                "owner_only": True,
            },
            "ai_enabled": {
                "name": "ai_enabled",
                "description": "Whether AI auto-matching is enabled for this listing (owner only)",
                "type": "boolean",
                "semantic_type": "lifecycle_flag",
                "operators": ["equals"],
                "aggregations": ["count", "group_by"],
                "grouping": True,
                "owner_only": True,
            },
            "has_facebook_urls": {
                "name": "has_facebook_urls",
                "description": "Whether the property has linked Facebook post URLs (owner only)",
                "type": "boolean",
                "semantic_type": "media_presence",
                "operators": ["equals"],
                "aggregations": ["count", "group_by"],
                "grouping": True,
                "owner_only": True,
            },
            "created_by_code": {
                "name": "created_by_code",
                "description": "Account code of the user who created the listing (owner only)",
                "type": "string",
                "semantic_type": "agent_identifier",
                "operators": ["equals", "contains"],
                "aggregations": ["count", "group_by"],
                "grouping": True,
                "owner_only": True,
            },
        },
        "relationships": [
            {"target_domain": "contacts", "relation": "interested_leads", "join_on": "leads.property_id"},
            {"target_domain": "tasks", "relation": "property_tasks", "join_on": "tasks.property_code"},
        ],
    },
    "demand": {
        "domain": "demand",
        "entity": "customer_requirements",
        "description": "Buyer and tenant market requirements, requested budgets, and demand deficits",
        "capabilities": ["search", "filter", "count", "count_distinct", "aggregate", "group_by", "rank", "unmet_demand"],
        "fields": {
            "property_type": {
                "name": "property_type",
                "description": "Requested property type by customer",
                "type": "enum",
                "semantic_type": "real_estate_type",
                "enum_values": [
                    "apartment", "house", "basement", "studio", "office", "villa",
                    "duplex", "penthouse", "chalet", "townhouse", "twin_house",
                    "commercial", "clinic", "building", "land", "warehouse",
                ],
                "operators": ["equals", "in"],
                "aggregations": ["count", "group_by", "rank"],
                "grouping": True,
            },
            "governorate": {
                "name": "governorate",
                "description": "Requested governorate",
                "type": "string",
                "semantic_type": "geographic_administrative_level",
                "operators": ["equals", "contains"],
                "aggregations": ["count_distinct", "group_by", "rank"],
                "grouping": True,
            },
            "city": {
                "name": "city",
                "description": "Requested city or area",
                "type": "string",
                "semantic_type": "geographic_city",
                "operators": ["equals", "contains"],
                "aggregations": ["count_distinct", "group_by", "rank"],
                "grouping": True,
            },
            "address": {
                "name": "address",
                "description": "Requested address or specific location",
                "type": "string",
                "semantic_type": "geographic_address",
                "operators": ["equals", "contains"],
                "aggregations": [],
                "grouping": False,
            },
            "budget_min": {
                "name": "budget_min",
                "description": "Minimum client budget in EGP",
                "type": "number",
                "semantic_type": "monetary_amount",
                "operators": ["gte", "gt", "equals"],
                "aggregations": ["count", "avg", "min", "max"],
                "grouping": False,
            },
            "budget_max": {
                "name": "budget_max",
                "description": "Maximum client budget in EGP",
                "type": "number",
                "semantic_type": "monetary_amount",
                "operators": ["lte", "lt", "gte", "gt", "equals"],
                "aggregations": ["count", "avg", "min", "max", "distribution"],
                "grouping": False,
            },
            "status": {
                "name": "status",
                "description": "Requirement verification status",
                "type": "enum",
                "enum_values": ["confirmed", "unverified", "closed", "fulfilled"],
                "operators": ["equals", "in"],
                "aggregations": ["count", "group_by"],
                "grouping": True,
            },
            "intent": {
                "name": "intent",
                "description": "Client purchase intent (buy or rent)",
                "type": "enum",
                "enum_values": ["buy", "rent"],
                "operators": ["equals"],
                "aggregations": ["count", "group_by"],
                "grouping": True,
            },
        },
        "relationships": [
            {"target_domain": "contacts", "relation": "buyer_contact", "join_on": "customer_requirements.contact_id"},
            {"target_domain": "properties", "relation": "inventory_match", "join_on": "matching_specs"},
        ],
    },
    "contacts": {
        "domain": "contacts",
        "entity": "client_contacts",
        "description": "Client and lead directory, contact details, and assigned agents",
        "capabilities": ["search", "filter", "count", "group_by", "rank"],
        "fields": {
            "name": {
                "name": "name",
                "description": "Client full name",
                "type": "string",
                "semantic_type": "person_name",
                "operators": ["contains", "equals"],
                "aggregations": ["count"],
                "grouping": False,
            },
            "phone": {
                "name": "phone",
                "description": "Client phone number or WhatsApp ID",
                "type": "string",
                "semantic_type": "contact_phone",
                "operators": ["contains", "equals"],
                "aggregations": ["count"],
                "grouping": False,
            },
            "assigned_agent": {
                "name": "assigned_agent",
                "description": "Agent code or name managing the client",
                "type": "string",
                "semantic_type": "agent_identifier",
                "operators": ["equals", "contains"],
                "aggregations": ["count", "group_by", "rank"],
                "grouping": True,
            },
        },
        "relationships": [
            {"target_domain": "demand", "relation": "requirements", "join_on": "customer_requirements.contact_id"},
            {"target_domain": "messages", "relation": "conversations", "join_on": "conversations.contact_id"},
        ],
    },
    "agents": {
        "domain": "agents",
        "entity": "user_accounts",
        "description": "Internal CRM agents, task workloads, and communication response analytics",
        "capabilities": ["count", "group_by", "rank", "compare"],
        "fields": {
            "agent": {
                "name": "agent",
                "description": "Agent name or account code (e.g. A001)",
                "type": "string",
                "semantic_type": "agent_identifier",
                "operators": ["equals", "contains"],
                "aggregations": ["count", "group_by"],
                "grouping": True,
            },
            "pending_tasks": {
                "name": "pending_tasks",
                "description": "Count of open and pending operational tasks assigned to the agent",
                "type": "number",
                "semantic_type": "workload_metric",
                "operators": ["gte", "lte"],
                "aggregations": ["sum", "avg", "max", "rank"],
                "grouping": False,
            },
            "unanswered_conversations": {
                "name": "unanswered_conversations",
                "description": "Client conversations currently awaiting a response from the agent",
                "type": "number",
                "semantic_type": "response_metric",
                "operators": ["gte", "gt"],
                "aggregations": ["sum", "group_by", "rank"],
                "grouping": False,
            },
            "assigned_clients": {
                "name": "assigned_clients",
                "description": "Total active client contacts assigned to the agent",
                "type": "number",
                "semantic_type": "workload_metric",
                "operators": ["gte", "lte"],
                "aggregations": ["sum", "avg", "rank"],
                "grouping": False,
            },
            "response_time": {
                "name": "response_time",
                "description": "Speed of first human response to new customer inquiries",
                "type": "number",
                "semantic_type": "duration_metric",
                "operators": ["lte", "gte"],
                "aggregations": ["avg", "min", "rank"],
                "grouping": False,
            },
        },
        "relationships": [
            {"target_domain": "tasks", "relation": "agent_tasks", "join_on": "tasks.account_id"},
            {"target_domain": "messages", "relation": "agent_conversations", "join_on": "conversations.assigned_account_id"},
        ],
    },
    "messages": {
        "domain": "messages",
        "entity": "messages",
        "description": "WhatsApp communication history, response states, and message streams",
        "capabilities": ["search", "filter", "count", "group_by", "rank"],
        "fields": {
            "unanswered": {
                "name": "unanswered",
                "description": "Whether conversation has an inbound client message awaiting reply",
                "type": "boolean",
                "semantic_type": "conversation_state",
                "operators": ["equals"],
                "aggregations": ["count", "group_by"],
                "grouping": True,
            },
            "read_state": {
                "name": "read_state",
                "description": "Message read status (read or unread)",
                "type": "enum",
                "enum_values": ["read", "unread"],
                "operators": ["equals"],
                "aggregations": ["count", "group_by"],
                "grouping": True,
            },
            "agent": {
                "name": "agent",
                "description": "Agent assigned to conversation or who sent the reply",
                "type": "string",
                "semantic_type": "agent_identifier",
                "operators": ["equals", "contains"],
                "aggregations": ["count", "group_by", "rank"],
                "grouping": True,
            },
            "source": {
                "name": "source",
                "description": "Message origination: manual human agent or automated bot",
                "type": "enum",
                "enum_values": ["manual", "auto"],
                "operators": ["equals"],
                "aggregations": ["count", "group_by"],
                "grouping": True,
            },
            "body": {
                "name": "body",
                "description": "Message text contents",
                "type": "string",
                "semantic_type": "text_content",
                "operators": ["contains"],
                "aggregations": ["count"],
                "grouping": False,
            },
        },
        "relationships": [
            {"target_domain": "contacts", "relation": "chat_client", "join_on": "conversations.contact_id"},
            {"target_domain": "agents", "relation": "chat_agent", "join_on": "conversations.assigned_account_id"},
        ],
    },
    "tasks": {
        "domain": "tasks",
        "entity": "tasks",
        "description": "Agent operational follow-up tasks, reminders, and priorities",
        "capabilities": ["search", "filter", "count", "group_by", "rank"],
        "fields": {
            "status": {
                "name": "status",
                "description": "Task status (open, in_progress, done)",
                "type": "enum",
                "enum_values": ["open", "in_progress", "done"],
                "operators": ["equals", "in"],
                "aggregations": ["count", "group_by"],
                "grouping": True,
            },
            "priority": {
                "name": "priority",
                "description": "Task priority level (low, medium, high, urgent)",
                "type": "enum",
                "enum_values": ["low", "medium", "high", "urgent"],
                "operators": ["equals", "in"],
                "aggregations": ["count", "group_by"],
                "grouping": True,
            },
            "agent": {
                "name": "agent",
                "description": "Assigned agent code or name",
                "type": "string",
                "semantic_type": "agent_identifier",
                "operators": ["equals", "contains"],
                "aggregations": ["count", "group_by", "rank"],
                "grouping": True,
            },
            "overdue": {
                "name": "overdue",
                "description": "Whether due date has passed without completion",
                "type": "boolean",
                "operators": ["equals"],
                "aggregations": ["count", "group_by"],
                "grouping": True,
            },
        },
        "relationships": [
            {"target_domain": "agents", "relation": "assigned_user", "join_on": "tasks.account_id"},
            {"target_domain": "properties", "relation": "related_property", "join_on": "tasks.property_code"},
        ],
    },
}


def get_catalog() -> Dict[str, Dict[str, Any]]:
    """Return the entire CRM schema catalog."""
    return CRM_SCHEMA_CATALOG


def get_domain_metadata(domain: str) -> Optional[Dict[str, Any]]:
    """Return catalog metadata for a given domain."""
    return CRM_SCHEMA_CATALOG.get(domain.lower())


def actor_can_view_private(actor: Any) -> bool:
    """Return True iff `actor` is owner or holds `property.view_private`."""
    if actor is None:
        return False
    if getattr(actor, "role", None) == "owner":
        return True
    try:
        from app.permissions import can
        return bool(can(actor, "property.view_private"))
    except Exception:
        return False


def get_visible_custom_fields(actor: Any = None, scope: str = "AAA") -> List[Any]:
    """Load active CustomFieldDefinition records visible to `actor` (strictly RBAC-filtered).

    Returns [] safely when called outside a Flask application context (e.g. pure unit tests).
    """
    if not has_app_context():
        return []
    try:
        from app.models import CustomFieldDefinition

        q = CustomFieldDefinition.query.filter_by(active=True, scope=scope).order_by(
            CustomFieldDefinition.position.asc(), CustomFieldDefinition.id.asc()
        )
        if not actor_can_view_private(actor):
            q = q.filter(CustomFieldDefinition.private.is_(False))
        return q.all()
    except Exception:
        return []


def get_active_inventories(actor: Any = None) -> List[Any]:
    """Load active, non-deleted sub-inventories visible to `actor` from PostgreSQL safely."""
    if not has_app_context():
        return []
    try:
        from app.models import Inventory
        from app import properties as props_svc

        if actor is not None:
            return (
                props_svc.accessible_inventories_query(actor, active_only=True)
                .order_by(Inventory.id.asc())
                .all()
            )
        return (
            Inventory.query.filter(Inventory.deleted_at.is_(None), Inventory.status == "active")
            .order_by(Inventory.id.asc())
            .all()
        )
    except Exception:
        return []


def strip_custom_prefix(field_name: str) -> str:
    """Normalize 'custom:key' or 'custom__key' to raw key."""
    s = str(field_name or "").strip()
    if s.lower().startswith("custom:"):
        return s.split(":", 1)[1].strip().lower()
    if s.lower().startswith("custom__"):
        return s[len("custom__"):].strip().lower()
    return s.lower()


def is_field_allowed(domain: str, field: str, actor: Any = None) -> bool:
    """Check if a field exists in the domain catalog or visible custom fields."""
    dom_meta = get_domain_metadata(domain)
    if not dom_meta:
        return False
    f_low = str(field or "").strip().lower()
    f_meta = dom_meta.get("fields", {}).get(f_low)
    if f_meta:
        if f_meta.get("owner_only") and getattr(actor, "role", None) != "owner":
            return False
        if f_meta.get("private") and not actor_can_view_private(actor):
            return False
        return True
    if domain.lower() == "properties" and actor is not None:
        raw_key = strip_custom_prefix(f_low)
        return any(cf.key.lower() == raw_key for cf in get_visible_custom_fields(actor))
    return False


def is_operation_allowed(domain: str, operation: str, field: Optional[str] = None, actor: Any = None) -> bool:
    """Validate whether an analytical operation is supported on domain and field."""
    dom_meta = get_domain_metadata(domain)
    if not dom_meta:
        return False

    op = operation.lower()
    if op in ("search", "filter", "list"):
        return True

    # Domain-level capability check: "aggregate" encompasses avg, sum, min, max, distribution
    caps = set(dom_meta.get("capabilities", []))
    if op in ("avg", "sum", "min", "max", "distribution") and "aggregate" in caps:
        pass
    elif op not in caps:
        return False

    if field:
        f_low = field.lower()
        f_meta = dom_meta.get("fields", {}).get(f_low)
        if not f_meta and domain.lower() == "properties" and actor is not None:
            raw_key = strip_custom_prefix(f_low)
            cdef = next((c for c in get_visible_custom_fields(actor) if c.key.lower() == raw_key), None)
            if cdef is not None:
                spec = CUSTOM_FIELD_TYPE_SPECS.get(cdef.data_type, CUSTOM_FIELD_TYPE_SPECS["text"])
                f_meta = {
                    "aggregations": spec["aggregations"],
                    "grouping": spec["grouping"],
                }
        if not f_meta:
            return False
        if op in ("count", "count_distinct", "sum", "avg", "min", "max", "distribution"):
            return op in f_meta.get("aggregations", [])
        if op == "group_by":
            return f_meta.get("grouping", False)

    return True


def format_dynamic_fields_for_copilot(actor: Any = None) -> str:
    """Format live custom field definitions (RBAC-filtered) & sub-inventories for Gemini's system prompt."""
    sections: List[str] = []

    custom_defs = get_visible_custom_fields(actor)
    if custom_defs:
        cf_lines = [
            "الحقول المخصصة المتاحة حالياً للبحث في العقارات (استخدم `custom_filters` بالمفتاح `key` بالضبط):"
        ]
        for f in custom_defs:
            opts = list(f.options or []) if f.data_type in ("select", "multiselect") else []
            opts_str = f" | الخيارات المتاحة: [{', '.join(opts)}]" if opts else ""
            priv_str = " [سري - متاح لك]" if f.private else ""
            cf_lines.append(f"  - key=`{f.key}` | الاسم: {f.label} | النوع: {f.data_type}{opts_str}{priv_str}")
        sections.append("\n".join(cf_lines))

    inventories = get_active_inventories(actor)
    if inventories:
        inv_items = [f"{inv.name} ({inv.code})" for inv in inventories]
        sections.append(
            "المخازن والتصنيفات الفرعية المتاحة (استخدم المعامل `inventory` بالاسم أو الكود):\n  - "
            + " | ".join(inv_items)
        )

    return "\n\n".join(sections)


def format_catalog_for_prompt(actor: Any = None) -> str:
    """Generate a clean, structured schema catalog summary for the Gemini system prompt."""
    is_owner = getattr(actor, "role", None) == "owner"
    can_priv = actor_can_view_private(actor)
    lines = ["CRM Database Schema & Capabilities Catalog:"]
    for dom_id, dom_data in CRM_SCHEMA_CATALOG.items():
        lines.append(f"\nDomain: '{dom_id}' (Entity: {dom_data['entity']})")
        lines.append(f"Description: {dom_data['description']}")
        lines.append(f"Capabilities: {', '.join(dom_data['capabilities'])}")
        lines.append("Fields:")
        for fname, fmeta in dom_data["fields"].items():
            if fmeta.get("owner_only") and not is_owner:
                continue
            if fmeta.get("private") and not can_priv:
                continue
            aggs = fmeta.get("aggregations", [])
            agg_str = f" [Aggregations: {', '.join(aggs)}]" if aggs else ""
            enum_str = f" [Values: {', '.join(fmeta['enum_values'])}]" if "enum_values" in fmeta else ""
            lines.append(f"  - {fname} ({fmeta['type']}): {fmeta['description']}{enum_str}{agg_str}")
        if dom_id == "properties":
            custom_defs = get_visible_custom_fields(actor)
            if custom_defs:
                lines.append("Dynamic Custom Fields (use field name 'custom:<key>'):")
                for cf in custom_defs:
                    spec = CUSTOM_FIELD_TYPE_SPECS.get(cf.data_type, CUSTOM_FIELD_TYPE_SPECS["text"])
                    ops = ", ".join(spec["operators"])
                    opts = f" [Options: {', '.join(cf.options)}]" if cf.options else ""
                    lines.append(f"  - custom:{cf.key} ({cf.data_type}): {cf.label}{opts} [Operators: {ops}]")
    return "\n".join(lines)
