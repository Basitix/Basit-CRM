"""Permission catalog. Owners implicitly hold every permission.

There is deliberately no separate 'publish property' permission. New HQ properties are published as soon as they are
complete; the owner, and an account holding 'property.add_hq' for the properties it added itself, choose who can see them.

Everyday permissions are switched on automatically for every new account (the developer chooses which
ones, see default_keys). Only the OPTIONAL ones are shown to the owner when creating or editing accounts.
"""
CATALOG = [
    {"key": "inventory.manage_entries", "label": "Manage properties in inventories (add from HQ & remove)", "group": "Inventories"},
    {"key": "property.view_published", "label": "View properties published to them", "group": "Properties"},
    {"key": "property.edit_permitted", "label": "Edit central details the owner allows", "group": "Properties"},
    {"key": "task.create", "label": "Create tasks", "group": "Tasks"},
    {"key": "task.manage_own", "label": "Update and complete own tasks", "group": "Tasks"},
    {"key": "whatsapp.view_assigned", "label": "View assigned WhatsApp conversations", "group": "WhatsApp"},
    {"key": "whatsapp.send", "label": "Send WhatsApp messages", "group": "WhatsApp"},
    {"key": "ai.review_suggestions", "label": "Approve or dismiss AI-suggested replies", "group": "AI"},
    {"key": "ai.set_mode", "label": "Choose Automatic or Approval-only AI replies for own conversations", "group": "AI"},
    {"key": "property.add_hq", "label": "Add properties to the HQ Inventory and choose who sees them", "group": "Special"},
    {"key": "property.delete_hq", "label": "Delete properties from the HQ Inventory", "group": "Special"},
    {"key": "property.view_private", "label": "View private property fields", "group": "Special"},
    {"key": "properties.assign", "label": "Assign agents specific properties", "group": "Special"},
    {"key": "agents.view", "label": "View Agents monitoring and response-rate analytics", "group": "Special"},
    {"key": "clients.manage_all", "label": "Manage all clients, viewings, conflicts, and ownership transfers", "group": "Special"},
    {"key": "surveys.manage", "label": "Manage buyer surveys and 10-day live property suggestions", "group": "Special"},
    {"key": "viewings.notes_notify", "label": "Manage viewings and alerts for new notes", "group": "Special"},
]
KEYS = [p["key"] for p in CATALOG]
OPTIONAL_KEYS = (
    "ai.review_suggestions",
    "ai.set_mode",
    "inventory.manage_entries",
    "property.add_hq",
    "property.delete_hq",
    "property.view_private",
    "properties.assign",
    "agents.view",
    "clients.manage_all",
    "surveys.manage",
    "viewings.notes_notify",
)
DEVELOPER_IMPLICIT_KEYS = ("agents.view", "clients.manage_all", "surveys.manage", "viewings.notes_notify")
# What a brand-new account gets when the developer has not chosen otherwise.
# Everyday permissions are enabled for every new account, while the optional
# AI and special-property permissions are shown to the owner when assigning access.
DEFAULT_ENABLED = [k for k in KEYS if k not in OPTIONAL_KEYS]


def default_keys():
    """Permissions given to newly created accounts. Changing this never touches existing accounts."""
    from . import services
    v = services.get_setting("perm_defaults", None)
    return [k for k in KEYS if k in v] if isinstance(v, list) else list(DEFAULT_ENABLED)


def optional_keys():
    defaults = set(default_keys())
    return [key for key in KEYS if key in OPTIONAL_KEYS or
            (key in DEFAULT_ENABLED and key not in defaults)]


def optional_catalog():
    opt = set(optional_keys())
    return [p for p in CATALOG if p["key"] in opt]


def can(user, perm):
    return user is not None and (
        user.role == "owner"
        or (user.role == "developer" and perm in DEVELOPER_IMPLICIT_KEYS)
        or perm in (user.permissions or [])
    )


def effective(user):
    if user.role == "owner":
        return list(KEYS)
    if user.role == "developer":
        granted = set(DEVELOPER_IMPLICIT_KEYS) | set(user.permissions or [])
        return [k for k in KEYS if k in granted]
    return [k for k in KEYS if k in (user.permissions or [])]
