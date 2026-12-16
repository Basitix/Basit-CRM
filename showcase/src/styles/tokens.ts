/**
 * Exact Basit CRM design tokens extracted from app/static/css/app.css & brand.css
 */

export const FONT_ARABIC = '"Readex Pro", "Lexend", system-ui, sans-serif';
export const FONT_LATIN = '"Lexend", "Readex Pro", system-ui, sans-serif';
export const FONT_MONO = '"IBM Plex Mono", ui-monospace, monospace';

export interface ThemeTokens {
  bgApp: string;
  side: string;
  card: string;
  bgElevated: string;
  bgRaised: string;
  bgInput: string;
  bgWell: string;
  bgHover: string;
  bgSelected: string;
  border: string;
  borderStrong: string;
  textPrimary: string;
  textSecondary: string;
  textTertiary: string;
  textDisabled: string;
  accent: string;
  accentHover: string;
  accentOn: string;
  accentSoft: string;
  accentLine: string;
  ok: string;
  okText: string;
  okSoft: string;
  okLine: string;
  warn: string;
  warnText: string;
  warnSoft: string;
  warnLine: string;
  danger: string;
  dangerText: string;
  dangerSoft: string;
  dangerLine: string;
  info: string;
  infoText: string;
  infoSoft: string;
  infoLine: string;
  sentBubble: string;
  sentBubbleBorder: string;
  inBubble: string;
  inBubbleBorder: string;
  chatSurface: string;
  chatDot: string;
  statusPublishedStrip: string;
  statusDraftStrip: string;
  statusIncompleteStrip: string;
  chartIncoming: string;
  chartReplies: string;
  chartCampaign: string;
  chartGrid: string;
  shadowPopover: string;
}

export const DARK_THEME: ThemeTokens = {
  bgApp: "#0a0a0a",
  side: "#141416",
  card: "#141416",
  bgElevated: "#1b1b1f",
  bgRaised: "#1b1b1f",
  bgInput: "#141416",
  bgWell: "#141416",
  bgHover: "rgba(250, 250, 250, 0.04)",
  bgSelected: "rgba(123, 126, 255, 0.08)",
  border: "#26262a",
  borderStrong: "#35353b",
  textPrimary: "#fafafa",
  textSecondary: "#d4d4d8",
  textTertiary: "#9a9aa2",
  textDisabled: "#686870",
  accent: "#7b7eff",
  accentHover: "#8f92ff",
  accentOn: "#0a0a0a",
  accentSoft: "rgba(123, 126, 255, 0.12)",
  accentLine: "rgba(123, 126, 255, 0.32)",
  ok: "#4ca986",
  okText: "#6ec2a1",
  okSoft: "rgba(76, 169, 134, 0.12)",
  okLine: "rgba(76, 169, 134, 0.26)",
  warn: "#cf9a4b",
  warnText: "#dfb16b",
  warnSoft: "rgba(207, 154, 75, 0.12)",
  warnLine: "rgba(207, 154, 75, 0.26)",
  danger: "#d46a6a",
  dangerText: "#e38b8b",
  dangerSoft: "rgba(212, 106, 106, 0.12)",
  dangerLine: "rgba(212, 106, 106, 0.26)",
  info: "#6c92c9",
  infoText: "#8fb0de",
  infoSoft: "rgba(108, 146, 201, 0.12)",
  infoLine: "rgba(108, 146, 201, 0.26)",
  sentBubble: "rgba(123, 126, 255, 0.14)",
  sentBubbleBorder: "rgba(123, 126, 255, 0.28)",
  inBubble: "#141416",
  inBubbleBorder: "#26262a",
  chatSurface: "#0a0a0a",
  chatDot: "rgba(250, 250, 250, 0.04)",
  statusPublishedStrip: "#10B981",
  statusDraftStrip: "#F59E0B",
  statusIncompleteStrip: "#EF4444",
  chartIncoming: "#A855F7",
  chartReplies: "#10B981",
  chartCampaign: "#F59E0B",
  chartGrid: "rgba(255, 255, 255, 0.08)",
  shadowPopover: "0 14px 38px rgba(0, 0, 0, 0.48)",
};

export const LIGHT_THEME: ThemeTokens = {
  bgApp: "#ffffff",
  side: "#f5f5f3",
  card: "#f5f5f3",
  bgElevated: "#ffffff",
  bgRaised: "#ffffff",
  bgInput: "#ffffff",
  bgWell: "#f5f5f3",
  bgHover: "rgba(10, 10, 10, 0.04)",
  bgSelected: "rgba(75, 78, 252, 0.08)",
  border: "#e7e7e4",
  borderStrong: "#d4d4cf",
  textPrimary: "#0a0a0a",
  textSecondary: "#383838",
  textTertiary: "#6b6b6b",
  textDisabled: "#9e9e9e",
  accent: "#4B4EFC",
  accentHover: "#3a3de0",
  accentOn: "#ffffff",
  accentSoft: "rgba(75, 78, 252, 0.09)",
  accentLine: "rgba(75, 78, 252, 0.26)",
  ok: "#1f7a5a",
  okText: "#166047",
  okSoft: "rgba(31, 122, 90, 0.10)",
  okLine: "rgba(31, 122, 90, 0.24)",
  warn: "#a86d1f",
  warnText: "#8a5714",
  warnSoft: "rgba(168, 109, 31, 0.10)",
  warnLine: "rgba(168, 109, 31, 0.24)",
  danger: "#b94040",
  dangerText: "#992e2e",
  dangerSoft: "rgba(185, 64, 64, 0.10)",
  dangerLine: "rgba(185, 64, 64, 0.24)",
  info: "#3b67a8",
  infoText: "#2c528c",
  infoSoft: "rgba(59, 103, 168, 0.10)",
  infoLine: "rgba(59, 103, 168, 0.24)",
  sentBubble: "rgba(75, 78, 252, 0.09)",
  sentBubbleBorder: "rgba(75, 78, 252, 0.22)",
  inBubble: "#f5f5f3",
  inBubbleBorder: "#e7e7e4",
  chatSurface: "#ffffff",
  chatDot: "rgba(10, 10, 10, 0.04)",
  statusPublishedStrip: "#059669",
  statusDraftStrip: "#D97706",
  statusIncompleteStrip: "#DC2626",
  chartIncoming: "#7C3AED",
  chartReplies: "#059669",
  chartCampaign: "#D97706",
  chartGrid: "rgba(15, 23, 42, 0.08)",
  shadowPopover: "0 12px 32px rgba(10, 10, 10, 0.12)",
};

export const RADII = {
  xs: 6,
  sm: 8,
  md: 14,
  lg: 20,
  pill: 999,
};
