import React from "react";
import { DARK_THEME, FONT_ARABIC, FONT_MONO, ThemeTokens } from "../styles/tokens";
import { DEMO_USER } from "../data/mockData";
import { BrandLogo } from "./BrandLogo";
import { CrmIcon } from "./Icons";
import { CoreBrainSvg } from "./CoreBrainSvg";

export type NavRouteId =
  | "home"
  | "agents"
  | "workspace"
  | "inventories"
  | "whatsapp"
  | "clients"
  | "accounts"
  | "audit"
  | "settings"
  | "about";

const NAV_MAIN: { id: NavRouteId; label: string; badge?: number }[] = [
  { id: "agents", label: "الوكلاء" },
  { id: "workspace", label: "مخزون المقر" },
  { id: "inventories", label: "المخازن" },
  { id: "whatsapp", label: "واتساب", badge: 3 },
  { id: "clients", label: "العملاء" },
];

const NAV_ADMIN: { id: NavRouteId; label: string }[] = [
  { id: "accounts", label: "الحسابات" },
  { id: "audit", label: "سجل المراجعة" },
  { id: "settings", label: "الإعدادات" },
  { id: "about", label: "حول التطبيق" },
];

const ROUTE_TITLES: Record<NavRouteId, string> = {
  home: "الرئيسية",
  agents: "الوكلاء",
  workspace: "مخزون المقر",
  inventories: "المخازن",
  whatsapp: "واتساب",
  clients: "العملاء",
  accounts: "الحسابات",
  audit: "سجل المراجعة",
  settings: "الإعدادات",
  about: "حول التطبيق",
};

export interface CrmShellProps {
  activeRoute: NavRouteId;
  theme?: ThemeTokens;
  collapsedSidebar?: boolean;
  searchValue?: string;
  unreadNotifs?: number;
  coreBrainActive?: boolean;
  coreBrainPulse?: number;
  showViewingBubble?: boolean;
  viewingBubbleText?: string;
  viewingBubbleUrgent?: boolean;
  showCoreChatFab?: boolean;
  children: React.ReactNode;
}

/**
 * Authentic RTL Basit CRM Shell (244px sidebar or 60px Home rail, 52px top header,
 * Quick Search ⌘K, EN/AR toggle, Theme toggle, Notifications Bell, CoreBrain, Viewing Bubble, CoreChat FAB).
 */
export const CrmShell: React.FC<CrmShellProps> = ({
  activeRoute,
  theme = DARK_THEME,
  collapsedSidebar = false,
  searchValue = "",
  unreadNotifs = 2,
  coreBrainActive = false,
  coreBrainPulse = 0,
  showViewingBubble = false,
  viewingBubbleText = "معاينة بعد 2 س 15 د",
  viewingBubbleUrgent = false,
  showCoreChatFab = true,
  children,
}) => {
  const sideW = collapsedSidebar ? 60 : 244;
  const isLight = theme.bgApp === "#ffffff";

  return (
    <div
      dir="rtl"
      lang="ar"
      style={{
        width: 1440,
        height: 860,
        display: "flex",
        background: theme.bgApp,
        color: theme.textSecondary,
        fontFamily: FONT_ARABIC,
        fontSize: 14,
        lineHeight: 1.55,
        position: "relative",
        overflow: "hidden",
      }}
    >
      {/* Sidebar (inline-start = right in RTL) */}
      <aside
        style={{
          width: sideW,
          flexShrink: 0,
          background: theme.side,
          borderInlineEnd: `1px solid ${theme.border}`,
          display: "flex",
          flexDirection: "column",
          height: "100%",
        }}
      >
        {/* Brand Header */}
        <div
          style={{
            height: 52,
            padding: collapsedSidebar ? "0 11px" : "0 14px",
            borderBottom: `1px solid ${theme.border}`,
            display: "flex",
            alignItems: "center",
            gap: 10,
            background: activeRoute === "home" ? theme.bgSelected : "transparent",
          }}
        >
          <BrandLogo height={24} color={theme.textPrimary} />
          {!collapsedSidebar && (
            <div style={{ fontSize: 15, fontWeight: 600, color: theme.textPrimary, whiteSpace: "nowrap" }}>
              بسيط <bdi style={{ color: theme.accent }}>CRM</bdi>
            </div>
          )}
        </div>

        {/* Navigation */}
        <nav style={{ flex: 1, padding: "12px 8px", display: "flex", flexDirection: "column", gap: 2 }}>
          {!collapsedSidebar && (
            <div style={{ fontSize: 11.5, color: theme.textTertiary, padding: "4px 10px 6px", fontWeight: 500 }}>
              القائمة الرئيسية
            </div>
          )}
          {NAV_MAIN.map((item) => {
            const active = activeRoute === item.id;
            return (
              <div
                key={item.id}
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: collapsedSidebar ? "center" : "space-between",
                  padding: collapsedSidebar ? "9px 0" : "7px 10px",
                  borderRadius: 8,
                  background: active ? theme.bgSelected : "transparent",
                  color: active ? theme.textPrimary : theme.textSecondary,
                  fontWeight: active ? 600 : 400,
                  fontSize: 13.5,
                  position: "relative",
                }}
              >
                <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                  <CrmIcon
                    name={item.id}
                    size={16}
                    color={active ? theme.accent : theme.textTertiary}
                  />
                  {!collapsedSidebar && <span>{item.label}</span>}
                </div>
                {!collapsedSidebar && item.badge ? (
                  <span
                    style={{
                      fontSize: 11,
                      fontWeight: 600,
                      padding: "1px 7px",
                      borderRadius: 999,
                      background: theme.accentSoft,
                      color: theme.accent,
                      border: `1px solid ${theme.accentLine}`,
                      fontFamily: FONT_MONO,
                    }}
                  >
                    {item.badge}
                  </span>
                ) : null}
              </div>
            );
          })}

          {!collapsedSidebar && (
            <div
              style={{
                fontSize: 11.5,
                color: theme.textTertiary,
                padding: "14px 10px 6px",
                fontWeight: 500,
              }}
            >
              الإدارة
            </div>
          )}
          {NAV_ADMIN.map((item) => {
            const active = activeRoute === item.id;
            return (
              <div
                key={item.id}
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: collapsedSidebar ? "center" : "flex-start",
                  gap: 10,
                  padding: collapsedSidebar ? "9px 0" : "7px 10px",
                  borderRadius: 8,
                  background: active ? theme.bgSelected : "transparent",
                  color: active ? theme.textPrimary : theme.textSecondary,
                  fontWeight: active ? 600 : 400,
                  fontSize: 13.5,
                }}
              >
                <CrmIcon
                  name={item.id}
                  size={16}
                  color={active ? theme.accent : theme.textTertiary}
                />
                {!collapsedSidebar && <span>{item.label}</span>}
              </div>
            );
          })}
        </nav>

        {/* Sidebar Footer: Account + CoreBrain + Support */}
        <div
          style={{
            padding: "10px 12px 12px",
            borderTop: `1px solid ${theme.border}`,
            display: "flex",
            flexDirection: "column",
            gap: 10,
          }}
        >
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: collapsedSidebar ? "center" : "space-between",
              gap: 8,
            }}
          >
            {!collapsedSidebar && (
              <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0 }}>
                <div
                  style={{
                    width: 28,
                    height: 28,
                    borderRadius: "50%",
                    background: theme.bgElevated,
                    border: `1px solid ${theme.borderStrong}`,
                    display: "grid",
                    placeItems: "center",
                    fontSize: 11,
                    fontWeight: 600,
                    color: theme.textPrimary,
                    flexShrink: 0,
                  }}
                >
                  {DEMO_USER.initials}
                </div>
                <div style={{ display: "flex", flexDirection: "column", minWidth: 0 }}>
                  <span style={{ fontSize: 12.5, fontWeight: 600, color: theme.textPrimary }}>
                    {DEMO_USER.displayName}
                  </span>
                  <bdi style={{ fontSize: 11, color: theme.textTertiary, fontFamily: FONT_MONO }}>
                    {DEMO_USER.code} · {DEMO_USER.roleLabel}
                  </bdi>
                </div>
              </div>
            )}
            <CoreBrainSvg active={coreBrainActive} pulse={coreBrainPulse} size={28} />
          </div>

          {!collapsedSidebar && (
            <div
              style={{
                display: "flex",
                alignItems: "center",
                gap: 8,
                fontSize: 12,
                color: theme.textTertiary,
              }}
            >
              <CrmIcon name="phone" size={14} color={theme.textTertiary} />
              <span>
                الدعم الفني <bdi style={{ fontFamily: FONT_MONO }}>{DEMO_USER.supportPhone}</bdi>
              </span>
            </div>
          )}
        </div>
      </aside>

      {/* Main Column */}
      <div style={{ flex: 1, minWidth: 0, display: "flex", flexDirection: "column", height: "100%" }}>
        {/* 52px Top Bar */}
        <header
          style={{
            height: 52,
            flexShrink: 0,
            padding: "0 24px",
            borderBottom: `1px solid ${theme.border}`,
            background: theme.bgApp,
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 12,
          }}
        >
          {/* Breadcrumb */}
          <div style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 14, fontWeight: 600 }}>
            <span style={{ color: theme.textTertiary, fontWeight: 500 }}>بسيط CRM</span>
            <span style={{ color: theme.borderStrong }}>/</span>
            <span style={{ color: theme.textPrimary }}>{ROUTE_TITLES[activeRoute]}</span>
          </div>

          {/* Right/End Controls: Quick Search, Lang, Theme, Bell, User */}
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            {/* Quick Search */}
            <div
              style={{
                width: 236,
                height: 32,
                borderRadius: 8,
                border: `1px solid ${searchValue ? theme.accent : theme.border}`,
                background: theme.bgInput,
                display: "flex",
                alignItems: "center",
                gap: 8,
                padding: "0 10px",
                color: searchValue ? theme.textPrimary : theme.textTertiary,
                fontSize: 13,
              }}
            >
              <CrmIcon name="search" size={14} color={theme.textTertiary} />
              <span style={{ flex: 1, whiteSpace: "nowrap", overflow: "hidden" }}>
                {searchValue || "بحث سريع... (⌘K)"}
              </span>
            </div>

            {/* Language Switcher */}
            <div
              style={{
                height: 32,
                padding: "0 10px",
                borderRadius: 8,
                border: `1px solid ${theme.border}`,
                background: theme.card,
                color: theme.textSecondary,
                display: "flex",
                alignItems: "center",
                fontSize: 12.5,
                fontWeight: 500,
                fontFamily: FONT_MONO,
              }}
            >
              EN
            </div>

            {/* Theme Toggle */}
            <div
              style={{
                width: 32,
                height: 32,
                borderRadius: 8,
                border: `1px solid ${theme.border}`,
                background: theme.card,
                display: "grid",
                placeItems: "center",
                color: theme.textSecondary,
              }}
            >
              <CrmIcon name={isLight ? "moon" : "sun"} size={15} color={theme.textSecondary} />
            </div>

            {/* Notifications Bell */}
            <div
              style={{
                position: "relative",
                width: 32,
                height: 32,
                borderRadius: 8,
                border: `1px solid ${theme.border}`,
                background: theme.card,
                display: "grid",
                placeItems: "center",
              }}
            >
              <CrmIcon name="bell" size={15} color={theme.textSecondary} />
              {unreadNotifs > 0 && (
                <span
                  style={{
                    position: "absolute",
                    top: -4,
                    left: -4,
                    minWidth: 16,
                    height: 16,
                    borderRadius: 999,
                    background: theme.accent,
                    color: theme.accentOn,
                    fontSize: 10,
                    fontWeight: 600,
                    display: "grid",
                    placeItems: "center",
                    fontFamily: FONT_MONO,
                  }}
                >
                  {unreadNotifs}
                </span>
              )}
            </div>

            {/* Account Pill */}
            <div style={{ display: "flex", alignItems: "center", gap: 8, marginInlineStart: 4 }}>
              <div
                style={{
                  width: 28,
                  height: 28,
                  borderRadius: "50%",
                  background: theme.bgElevated,
                  border: `1px solid ${theme.borderStrong}`,
                  display: "grid",
                  placeItems: "center",
                  fontSize: 11,
                  fontWeight: 600,
                  color: theme.textPrimary,
                }}
              >
                {DEMO_USER.initials}
              </div>
              <span style={{ fontSize: 13, fontWeight: 500, color: theme.textPrimary }}>
                {DEMO_USER.displayName}
              </span>
            </div>
          </div>
        </header>

        {/* Page Content */}
        <main
          style={{
            flex: 1,
            minHeight: 0,
            padding: activeRoute === "whatsapp" ? "14px 20px" : "20px 24px",
            overflow: "hidden",
            position: "relative",
          }}
        >
          {children}
        </main>
      </div>

      {/* Floating Viewing Bubble (bottom-right or docked) */}
      {showViewingBubble && (
        <div
          style={{
            position: "absolute",
            bottom: 20,
            left: showCoreChatFab ? 82 : 20,
            padding: "8px 14px",
            borderRadius: 999,
            background: viewingBubbleUrgent ? "rgba(207, 154, 75, 0.18)" : theme.bgRaised,
            border: `1px solid ${viewingBubbleUrgent ? theme.warn : theme.borderStrong}`,
            display: "flex",
            alignItems: "center",
            gap: 8,
            fontSize: 12.5,
            fontWeight: 500,
            color: viewingBubbleUrgent ? theme.warnText : theme.textPrimary,
            boxShadow: theme.shadowPopover,
          }}
        >
          <CrmIcon
            name="calendar"
            size={14}
            color={viewingBubbleUrgent ? theme.warnText : theme.accent}
          />
          <span>{viewingBubbleText}</span>
        </div>
      )}

      {/* Persistent CoreChat AI Copilot Floating Launcher (bottom-left in RTL) */}
      {showCoreChatFab && (
        <div
          style={{
            position: "absolute",
            bottom: 18,
            left: 20,
            width: 46,
            height: 46,
            borderRadius: "50%",
            background: theme.accent,
            color: theme.accentOn,
            display: "grid",
            placeItems: "center",
            boxShadow: theme.shadowPopover,
          }}
        >
          <CrmIcon name="sparkle" size={20} color={theme.accentOn} />
        </div>
      )}
    </div>
  );
};
