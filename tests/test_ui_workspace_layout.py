from pathlib import Path
import re


ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "app" / "static"


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def test_whatsapp_panels_equal_size_css():
    brand_css = _read("app/static/css/brand.css")
    assert ".content.wide .chat" in brand_css
    assert "align-items: stretch" in brand_css
    assert re.search(
        r"\.content\.wide \.convs,\s*\.content\.wide \.thread\s*\{[^}]*height:\s*100%[^}]*min-height:\s*0[^}]*max-height:\s*none",
        brand_css,
        re.S,
    )
    assert "@media (max-width: 800px)" in brand_css


def test_search_icon_specificity_and_sticky_header_css():
    app_css = _read("app/static/css/app.css")
    mobile_css = _read("app/static/css/mobile.css")

    assert ":not(.m-search-input)" in app_css
    assert ".m-search-wrap input.m-search-input" in mobile_css
    assert "padding-inline-start: 40px !important;" in mobile_css

    assert "border-collapse: separate;" in mobile_css
    assert "border-spacing: 0;" in mobile_css
    assert "background-color: var(--card-solid);" in mobile_css
    assert "z-index: 6;" in mobile_css
    assert ".dt-footer-bar" in mobile_css
    assert ".dt-filter-trigger" in mobile_css
    assert ".dt-chips-bar" in mobile_css
    assert "max-height: calc(100dvh - 210px);" in mobile_css


def test_property_form_consistency_and_sections():
    app_css = _read("app/static/css/app.css")
    api_js = _read("app/static/js/api.js")
    filters_js = _read("app/static/js/filters.js")
    workspace_js = _read("app/static/js/workspace.js")

    # Labels always live above inputs across every form (no floating labels inside boxes).
    assert "field-float" not in api_js
    assert "FLOATING_INPUT_TYPES" not in api_js
    assert 'translateText("Previous"' in api_js
    assert 'translateText("Next"' in api_js

    # Grouped sections and balanced grid rules.
    assert ".pf-section" in app_css
    assert ".pf-section-title" in app_css
    assert "align-items: start;" in app_css
    assert "renderPropertyFormSections" in workspace_js
    assert "renderSectionCells" in workspace_js
    assert "locationFields" in filters_js
    assert "mm:filters-updated" in filters_js
    # No mixed bilingual "Cairo — القاهرة" concatenated display labels.
    assert "return item.local || item.en;" in filters_js
    assert "${item.en} — ${item.local}" not in filters_js


def test_datatable_popup_filters_footer_and_draggable_columns():
    dt_js = _read("app/static/js/components/DataTable.js")
    state_js = _read("app/static/js/components/DataTableState.js")

    # Progressive disclosure inline bar + More Filters inline dropdown on desktop & mobile.
    assert "toggleFilterDropdown" in dt_js
    assert "dt-filter-slidedown" in dt_js
    assert "dt-filter-bar" in dt_js
    assert "parkFiltersHost" in dt_js
    assert "syncChips" in dt_js
    assert 'addEventListener("mm:filters-updated"' in dt_js
    assert "footerActionsEl = null" in dt_js
    assert "dt-footer-bar" in dt_js
    assert "dt-footer-end" in dt_js

    # Column menu quick actions + draggable th headers (for reorderable columns) + persisted column order.
    assert "th.draggable = isReorderable;" in dt_js
    assert "th.dataset.colKey = col.key;" in dt_js
    assert "td.dataset.colKey = col.key;" in dt_js
    assert "state.reorderCols?.(fromKey, targetKey, pos)" in dt_js
    assert "Show all" in dt_js
    assert "Reset default" in dt_js
    assert "reorderCols(fromKey, toKey" in state_js
    assert "getDefaultCols: () => [...baseDefaults]" in state_js


def test_workspace_all_columns_units_currency_and_export_footer():
    workspace_js = _read("app/static/js/workspace.js")
    ar_dict_js = _read("app/static/js/ar_dict.js")

    assert 'const formatAreaUnit = (u) => (u === "m2" || !u ? "m²" : u === "ft2" ? "ft²" : u);' in workspace_js
    assert "tableMoney" in workspace_js
    assert "buildCustomFieldColumns" in workspace_js
    assert 'price: "Price (EGP)", price_per_meter: "Price/m² (EGP)", down_payment: "Down payment (EGP)"' in workspace_js
    assert "footerActionsEl: exportBtn" in workspace_js
    assert 'filtersBox.className = "card"' not in workspace_js
    assert 'foot.className = "card hq-export-footer"' not in workspace_js
    assert "columnToggle: true" in workspace_js
    assert "storageKey: `mm.cols.inventory.${inv.code}`" in workspace_js

    for key in (
        "Price (EGP)",
        "Price/m² (EGP)",
        "Down payment (EGP)",
        "m²",
        "ft²",
        "Apply filters",
        "Clear filters",
        "Show all",
        "Reset default",
        "Drag to reorder columns",
    ):
        assert f'"{key}":' in ar_dict_js


def test_sw_and_index_asset_versions_in_sync(app):
    html = app.test_client().get("/").get_data(as_text=True)
    sw = _read("app/static/sw.js")

    ver_match = re.search(r'CACHE_VERSION\s*=\s*"v(\d+)"', sw)
    assert ver_match is not None and int(ver_match.group(1)) >= 80
    html_assets = re.findall(r'(?:href|src)="(/static/[^"]+)"', html)
    assert len(html_assets) >= 6
    for asset in html_assets:
        if asset.endswith(".woff2") or asset.endswith("icon-192.png"):
            assert asset in sw
        else:
            assert asset in sw, f"index.html asset {asset} missing or out-of-sync in sw.js"
    for sub in (
        "/static/js/workspace.js",
        "/static/js/work.js",
        "/static/js/whatsapp.js",
        "/static/js/developer.js",
        "/static/js/corechat.js",
        "/static/js/settings.js",
        "/static/js/ui.js",
        "/static/js/devmedia.js",
        "/static/js/components/logo.js",
        "/static/js/components/index.js",
        "/static/js/components/icons.js",
        "/static/js/components/ClientList.js",
        "/static/js/components/ChatView.js",
        "/static/js/components/MessageBubble.js",
        "/static/js/components/MediaUploadFlow.js",
    ):
        assert sub in sw

    # Shared modules must never be cached under stale ?v= variants that split ESM singletons.
    for shared in ("settings.js", "ui.js", "devmedia.js", "components/logo.js", "components/index.js", "components/icons.js"):
        assert f"/static/js/{shared}?v=" not in sw


def test_shared_js_modules_and_whatsapp_viewport_regression():
    ui_js = _read("app/static/js/ui.js")
    app_css = _read("app/static/css/app.css")
    brand_css = _read("app/static/css/brand.css")

    assert "window.__mmLongTextToggleInstalled" in ui_js
    assert "window.__mmSelectAutoUpgradeInstalled" in ui_js
    assert "window.__mmFloatingDrawerCloseInstalled" in ui_js
    assert "stopImmediatePropagation" in ui_js

    assert "@media (min-width: 801px)" in brand_css
    assert "#wa-body:has(.chat):not([hidden])" in brand_css
    assert ".content.wide .thread .msgs" in brand_css
    assert ".thread > .head" in app_css
    assert "min-height: 0;" in app_css
    assert ".check:not(.mm-switch-field)" in app_css

    # Verify no shared JS module is imported with conflicting ?v= specifiers across static JS.
    specifiers_by_target = {}
    js_root = ROOT / "app/static/js"
    for js_file in js_root.rglob("*.js"):
        src = re.sub(r"/\*[\s\S]*?\*/", "", js_file.read_text(encoding="utf-8"))
        for match in re.finditer(r'(?:import|export)\s+(?:[^"\']*?\bfrom\s+)?["\']([^"\']+)["\']', src):
            raw_spec = match.group(1)
            if not raw_spec.startswith("."):
                continue
            target = (js_file.parent / raw_spec.split("?")[0]).resolve()
            variant = "?" + raw_spec.split("?", 1)[1] if "?" in raw_spec else "(bare)"
            specifiers_by_target.setdefault(target, set()).add(variant)
    conflicts = {str(k.relative_to(js_root)): sorted(v) for k, v in specifiers_by_target.items() if len(v) > 1}
    assert not conflicts, f"Split ES module specifiers detected: {conflicts}"


def test_linear_design_language_tokens_and_rules():
    html = _read("app/templates/index.html")
    fonts_css = _read("app/static/css/fonts.css")
    app_css = _read("app/static/css/app.css")
    brand_css = _read("app/static/css/brand.css")
    media_css = _read("app/static/css/media.css")
    mobile_css = _read("app/static/css/mobile.css")
    app_js = _read("app/static/js/app.js")
    accounts_js = _read("app/static/js/accounts.js")
    api_js = _read("app/static/js/api.js")
    ui_js = _read("app/static/js/ui.js")
    dt_js = _read("app/static/js/components/DataTable.js")
    icons_js = _read("app/static/js/components/icons.js")

    assert "/static/css/fonts.css" in html
    for font in ("Lexend", "Readex Pro", "IBM Plex Mono"):
        assert font in fonts_css
        assert font in app_css
    assert "Inter" not in html
    assert "JetBrains Mono" not in app_css and "JetBrains Mono" not in media_css

    for token_hex in (
        "#0a0a0a",
        "#141416",
        "#1b1b1f",
        "#26262a",
        "#ffffff",
        "#f5f5f3",
        "#e7e7e4",
        "#4B4EFC",
        "#7b7eff",
    ):
        assert token_hex.lower() in app_css.lower()
    for navy_hex in ("#070B12", "#0B121F", "#0E1829", "#132036"):
        assert navy_hex not in app_css

    combined_css = "\n".join((app_css, brand_css, media_css, mobile_css))
    assert "text-transform: uppercase" not in combined_css
    assert "transform: scale(0.98)" not in mobile_css
    assert 'stroke-width", "1.75"' in icons_js
    assert 'stroke-width="2"' not in ui_js
    assert "field-float" not in app_js
    assert "field-float" not in accounts_js
    assert "field-float" not in api_js

    # Single table container, thin overlay scrollbar, Latin digits, rank hierarchy, & localized locations
    assert 'dt-root ${embedded ? "dt-embedded" : ""} ${className}' in dt_js
    assert ".dt-table-wrap::-webkit-scrollbar" in mobile_css
    assert 'toLocaleString("en-US")' in api_js
    assert 'toLocaleString("ar-EG")' not in api_js


def test_round10_ux_branding_filters_and_accordions():
    app_css = _read("app/static/css/app.css")
    mobile_css = _read("app/static/css/mobile.css")
    app_js = _read("app/static/js/app.js")
    settings_js = _read("app/static/js/settings.js")
    developer_js = _read("app/static/js/developer.js")
    wa_js = _read("app/static/js/whatsapp.js")
    client_list_js = _read("app/static/js/components/ClientList.js")
    chat_view_js = _read("app/static/js/components/ChatView.js")
    workspace_js = _read("app/static/js/workspace.js")
    filters_js = _read("app/static/js/filters.js")
    dt_js = _read("app/static/js/components/DataTable.js")
    corechat_js = _read("app/static/js/corechat.js")
    ui_js = _read("app/static/js/ui.js")

    # 1. WhatsApp compact single-row composer (excluded from long description auto-sizer).
    assert ":not(.compose):not(#tcomponents)" in ui_js
    assert 'rows="1"' in wa_js
    assert ".composer textarea.compose" in app_css
    assert "minHeight: 40" in chat_view_js

    # 2. Inline slide-down filters (WhatsApp desktop/mobile) and DataTable More Filters inline dropdown.
    assert "wa-filter-slidedown" in wa_js
    assert "m-filter-slidedown" in client_list_js
    assert "dt-filter-slidedown" in dt_js
    assert "openDesktopFilterDrawer" not in dt_js
    assert "openFilterSortSheet" not in dt_js

    # 3. No redundant agent/number pills on WhatsApp chat header or rows; cross-agent warning only.
    assert "Earlier conversation" not in chat_view_js
    assert 'conv.cross_agent_warning?.active' in chat_view_js
    assert "Client agent:" not in wa_js

    # 4. Customer PFP stays directly before name in RTL/LTR (no reversed .who on thread header).
    assert "body.rtl .who {" not in app_css
    assert ".thread .head .who {" in app_css

    # 5. SVG logo mark & full CoreVia SVG + AI SVG logo.
    assert _read("app/static/img/logo-mark.svg")
    assert _read("app/static/img/logo-full.svg")
    assert "brandMarkSvg" in app_js and "brandFullSvg" in app_js
    assert "brandMarkSvg" in corechat_js

    # 6. Accent checkboxes + full-cell checkbox clicking.
    assert 'input[type="checkbox"]:not(.mm-switch-native):checked' in app_css
    assert "td.dt-col-check" in dt_js

    # 7. Title and city are unsortable in HQ & Inventory tables.
    assert 'const SORTABLE_COLS = new Set(["code", "price", "area", "updated_at"])' in workspace_js
    assert 'const INV_SORTABLE_COLS = new Set(["code", "price"])' in workspace_js

    # 8. Language & Sign out moved out of top bar into Settings (and Developer Settings).
    assert 'id="language-select"' not in app_js
    assert '{ id: "settings", labelKey: "settings", render: renderSettings }' in app_js
    assert "desktop-signout-btn" in settings_js
    assert "dev-signout-btn" in developer_js

    # 9. Property type structured select options + filter.
    assert "PROPERTY_TYPE_CHOICES" in workspace_js
    assert 'key: "property_type"' in filters_js

    # 10. Right-click table context actions: Hide column, Make private, Delete property.
    assert "Hide column" in workspace_js
    assert "Make private" in workspace_js
    assert "Delete property" in workspace_js

    # 11. Inline Q&A accordions for HQ picker & mobile property cards (selectable body + purple flash + iconMarkup imported).
    assert "iconMarkup" in workspace_js and "import {" in workspace_js
    assert re.search(r"import\s+\{[^}]*\biconMarkup\b[^}]*\}\s+from", workspace_js)
    assert "hq-pick-details" in workspace_js and "is-flash" in workspace_js
    assert "mmPurpleFlash" in app_css and ".dt-mobile-card-wrap.is-flash" in mobile_css
    assert "dt-card-accordion" in dt_js and "More details" in dt_js
    assert "mobileAccordion: true" in workspace_js
    assert ".dt-card-qa-row" in mobile_css

    assert "id-prefix" in workspace_js and ".id-prefix" in app_css
    assert "cell-price" in workspace_js and ".cell-price" in app_css
    assert "localizeLocationName" in filters_js and "localizeLocationName" in workspace_js


def test_mobile_inventories_card_thumbnails_and_pwa_update_hooks():
    dt_js = _read("app/static/js/components/DataTable.js")
    pwa_js = _read("app/static/js/pwa.js")
    workspace_js = _read("app/static/js/workspace.js")

    # Mobile ListRow (<button class="dt-mobile-card">) must never contain a nested <button> thumbnail.
    thumb_block = dt_js[dt_js.index("if (primaryThumb && primaryThumb.src)"):dt_js.index("leadingNode = thumbBtn;")]
    assert 'createElement("span")' in thumb_block
    assert 'createElement("button")' not in thumb_block
    assert 'setAttribute("role", "button")' in thumb_block
    assert 'thumbBtn.addEventListener("keydown"' in thumb_block

    # PWA SW registration bypasses HTTP cache and checks for updates on resume.
    assert 'updateViaCache: "none"' in pwa_js
    assert 'visibilitychange' in pwa_js
    assert 'pageshow' in pwa_js

    # renderInventories must not reference undeclared openFullProp or omit owner.
    inv_section = workspace_js[workspace_js.index("export async function renderInventories"):]
    assert "openFullProp(" not in inv_section
    assert "openFullProperty(" in inv_section
    assert 'const owner = user.role === "owner"' in inv_section


def test_toast_centered_on_desktop_and_mobile():
    app_css = _read("app/static/css/app.css")
    mobile_css = _read("app/static/css/mobile.css")

    toast_desktop_start = app_css.index("#toast {")
    toast_desktop = app_css[toast_desktop_start:app_css.index(".toast-action-btn", toast_desktop_start)]
    assert "top: 50%;" in toast_desktop
    assert "left: 50%;" in toast_desktop
    assert "translate3d(-50%, -50%, 0)" in toast_desktop
    assert "bottom: 20px" not in toast_desktop
    assert "inset-inline-end: 24px" not in toast_desktop

    toast_mobile_start = mobile_css.index("#toast {", mobile_css.index("/* Toast"))
    toast_mobile = mobile_css[toast_mobile_start:mobile_css.index("}", toast_mobile_start) + 1]
    assert "top: 50%;" in toast_mobile
    assert "left: 50%;" in toast_mobile
    assert "inset-inline-end:" not in toast_mobile
    assert "bottom:" not in toast_mobile
