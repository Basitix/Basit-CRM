import React from "react";
import { useCurrentFrame } from "remotion";
import { Stage25D, CameraKeyframe } from "../camera/Stage25D";
import { CrmShell } from "../components/CrmShell";
import { CrmIcon } from "../components/Icons";
import { CrmToast } from "../components/Toast";
import { AnimatedCursor } from "../interactions/Cursor";
import { SpotlightButton } from "../interactions/SpotlightFrame";
import { KineticHeadline } from "../typography/KineticHeadline";
import { GlassCallout } from "../typography/GlassCallout";
import { DARK_THEME, FONT_ARABIC, FONT_MONO } from "../styles/tokens";
import { DEMO_AGENTS, DEMO_AUDIT_ROWS } from "../data/mockData";
import { envelope, uiProgress } from "../utils/easing";

const PERM_GROUPS = [
  { label: "إدارة العقارات وإضافتها لمخزون المقر", enabled: true },
  { label: "إسناد العقارات والحملات للوكلاء", enabled: true },
  { label: "الموافقة على ردود الذكاء الاصطناعي وتحديد الوضع", enabled: true },
  { label: "الاطلاع على الحقول الخاصة للعقار (المالك)", enabled: false },
];

/**
 * Scene 7: Administration — Accounts & 15-Permission Matrix + Audit Log (#accounts → #audit)
 * Duration: 480 frames (8.0s @ 60fps)
 * - 0..85: 2.5D Establishing Shot of Accounts Table
 * - 85..270: Spotlight 1 — "حساب جديد" / Granular Permissions Drawer
 * - 270..435: Spotlight 2 — Audit Log (#audit) Area Filter & Chronological Security Trail
 * - 435..480: Release
 */
export const AdminPageScene: React.FC = () => {
  const frame = useCurrentFrame();
  const T = DARK_THEME;

  const isAudit = frame >= 285;
  const iso1 = envelope(frame, 90, 20, 252, 20);
  const iso2 = envelope(frame, 310, 20, 425, 20);
  const isolate = Math.max(iso1, iso2);

  const permDrawerP = envelope(frame, 168, 20, 248, 18);
  const privatePermToggled = frame >= 218;
  const auditFiltered = frame >= 346;

  const keyframes: CameraKeyframe[] = [
    { frame: 0, zoom: 1.12, focusX: 590, focusY: 240, rotateX: 1.8, rotateY: -1.4, yOffset: 112 },
    { frame: 55, zoom: 1.16, focusX: 590, focusY: 245, rotateX: 0.4, rotateY: -0.3, yOffset: 104 },
    { frame: 96, zoom: 1.24, focusX: 590, focusY: 310, rotateX: 0, rotateY: 0, yOffset: 24 },
    // Zoom 1.52x to "حساب جديد" button then frame BOTH Permissions Drawer & Accounts Table beside it
    { frame: 145, zoom: 1.52, focusX: 260, focusY: 165, rotateX: 0, rotateY: 0, yOffset: 10 },
    { frame: 185, zoom: 1.30, focusX: 430, focusY: 345, rotateX: 0, rotateY: 0, yOffset: 14 },
    { frame: 255, zoom: 1.30, focusX: 430, focusY: 345, rotateX: 0, rotateY: 0, yOffset: 14 },
    // Switch to Audit Log & zoom 1.48x keeping both filter bar & audit rows legible
    { frame: 290, zoom: 1.22, focusX: 590, focusY: 330, rotateX: 0, rotateY: 0, yOffset: 22 },
    { frame: 332, zoom: 1.48, focusX: 700, focusY: 265, rotateX: 0, rotateY: 0, yOffset: 12 },
    { frame: 435, zoom: 1.48, focusX: 700, focusY: 265, rotateX: 0, rotateY: 0, yOffset: 12 },
    // Release
    { frame: 478, zoom: 1.22, focusX: 590, focusY: 330, rotateX: 0.8, rotateY: 0.6, yOffset: 24 },
  ];

  const auditRows = auditFiltered
    ? DEMO_AUDIT_ROWS.filter((r) => r.record.startsWith("AAA") || r.record.startsWith("BATCH"))
    : DEMO_AUDIT_ROWS;

  return (
    <Stage25D
      frame={frame}
      keyframes={keyframes}
      isolate={isolate}
      hudLayer={
        <>
          <div style={{ position: "absolute", top: 0, left: 0, right: 0 }}>
            <KineticHeadline
              frame={frame}
              startFrame={6}
              exitFrame={80}
              eyebrow="الإدارة والأمان"
              headline="صلاحيات دقيقة وسجل مراجعة كامل."
              accentWord="كامل."
              subtitle="حدّد صلاحيات كل وكيل وتابع كل تغيير بالتوقيت."
            />
          </div>

          <GlassCallout
            frame={frame}
            enterFrame={148}
            exitFrame={258}
            tag="إدارة الحسابات والصلاحيات"
            title="تحكّم في 15 صلاحية دقيقة لكل وكيل"
            description="فعّل أو أوقف الوصول للعقارات والبيانات الخاصة بضغطة واحدة."
            position="bottom-right"
          />

          <GlassCallout
            frame={frame}
            enterFrame={328}
            exitFrame={440}
            tag="سجل المراجعة الأمني"
            title="كل عملية مسجّلة بالفاعل والوقت"
            description="صفِّ السجل حسب القسم أو الوكيل لضمان الشفافية الكاملة."
            position="bottom-left"
            accentColor="#6ec2a1"
          />
        </>
      }
      focusLayer={
        <>
          {!isAudit && (
            <SpotlightButton
              frame={frame}
              clickFrame={165}
              x={24}
              y={74}
              width={126}
              height={34}
              opacity={frame < 182 ? iso1 : 0}
            >
              <div
                style={{
                  width: "100%",
                  height: "100%",
                  borderRadius: 8,
                  background: T.accent,
                  color: T.accentOn,
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  gap: 6,
                  fontFamily: FONT_ARABIC,
                  fontSize: 12.5,
                  fontWeight: 600,
                }}
              >
                <CrmIcon name="plus" size={14} color={T.accentOn} />
                <span>حساب جديد</span>
              </div>
            </SpotlightButton>
          )}

          {/* Account Permissions Drawer */}
          {permDrawerP > 0.02 && (
            <div
              dir="rtl"
              lang="ar"
              style={{
                position: "absolute",
                left: 0,
                top: 0,
                bottom: 0,
                width: 470,
                background: T.bgRaised,
                borderInlineStart: `1px solid ${T.borderStrong}`,
                boxShadow: "16px 0 48px rgba(0,0,0,0.6)",
                padding: "22px 24px",
                fontFamily: FONT_ARABIC,
                display: "flex",
                flexDirection: "column",
                gap: 14,
                opacity: permDrawerP,
                transform: `translate3d(${((1 - permDrawerP) * -44).toFixed(1)}px, 0, 0)`,
                zIndex: 66,
              }}
            >
              <div style={{ display: "flex", alignItems: "center", gap: 8, borderBottom: `1px solid ${T.border}`, paddingBottom: 12 }}>
                <CrmIcon name="shield" size={18} color={T.accent} />
                <span style={{ fontSize: 16, fontWeight: 600, color: T.textPrimary }}>صلاحيات حساب الوكيل</span>
              </div>
              <div style={{ padding: "9px 12px", borderRadius: 10, background: T.bgApp, border: `1px solid ${T.border}`, fontSize: 13, color: T.textPrimary }}>
                الاسم: <b>نادية منصور</b> · <bdi style={{ fontFamily: FONT_MONO, color: T.accent }}>A002</bdi>
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                {PERM_GROUPS.map((g, idx) => {
                  const active = idx === 3 ? privatePermToggled : g.enabled;
                  return (
                    <div
                      key={g.label}
                      style={{
                        padding: "10px 12px",
                        borderRadius: 10,
                        background: active ? T.bgSelected : T.bgApp,
                        border: `1px solid ${active ? T.accentLine : T.border}`,
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        gap: 10,
                      }}
                    >
                      <span style={{ fontSize: 12.5, color: T.textPrimary }}>{g.label}</span>
                      <div
                        style={{
                          width: 34,
                          height: 19,
                          borderRadius: 99,
                          background: active ? T.accent : T.borderStrong,
                          padding: 2,
                          display: "flex",
                          justifyContent: active ? "flex-start" : "flex-end",
                        }}
                      >
                        <div style={{ width: 15, height: 15, borderRadius: "50%", background: "#ffffff" }} />
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {/* Spotlight 2: Audit Log Area Filter Chip */}
          {isAudit && (
            <SpotlightButton
              frame={frame}
              clickFrame={345}
              x={812}
              y={132}
              width={360}
              height={36}
              opacity={iso2}
              radius={10}
            >
              <div
                style={{
                  width: "100%",
                  height: "100%",
                  display: "flex",
                  gap: 6,
                  padding: 3,
                  borderRadius: 10,
                  background: T.bgRaised,
                  border: `1px solid ${T.borderStrong}`,
                  fontFamily: FONT_ARABIC,
                  fontSize: 12,
                }}
              >
                {[
                  { k: "all", l: "كل الأنشطة" },
                  { k: "props", l: "العقارات" },
                  { k: "wa", l: "واتساب" },
                  { k: "acc", l: "الحسابات" },
                ].map((c) => {
                  const active = (auditFiltered && c.k === "props") || (!auditFiltered && c.k === "all");
                  return (
                    <div
                      key={c.k}
                      style={{
                        flex: 1,
                        borderRadius: 7,
                        display: "grid",
                        placeItems: "center",
                        background: active ? T.accent : "transparent",
                        color: active ? T.accentOn : T.textSecondary,
                        fontWeight: active ? 600 : 500,
                      }}
                    >
                      {c.l}
                    </div>
                  );
                })}
              </div>
            </SpotlightButton>
          )}

          <CrmToast frame={frame} enterFrame={226} exitFrame={278} message="تم تحديث صلاحيات الحساب A002 بنجاح" />

          <AnimatedCursor
            frame={frame}
            enterFrame={120}
            exitFrame={415}
            waypoints={[
              { frame: 124, x: 260, y: 180 },
              { frame: 165, x: 87, y: 91, click: true },
              { frame: 218, x: 44, y: 298, click: true },
              { frame: 318, x: 960, y: 210 },
              { frame: 345, x: 1020, y: 150, click: true },
              { frame: 410, x: 1020, y: 150 },
            ]}
          />
        </>
      }
    >
      <CrmShell activeRoute={isAudit ? "audit" : "accounts"}>
        {!isAudit ? (
          <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
              <div>
                <div style={{ fontSize: 20, fontWeight: 600, color: T.textPrimary }}>الحسابات</div>
                <div style={{ fontSize: 12.5, color: T.textTertiary }}>إدارة فريق المبيعات، الأدوار، ومصفوفة الصلاحيات</div>
              </div>
              <div style={{ width: 126, height: 34, borderRadius: 8, background: T.accent, color: T.accentOn, display: "flex", alignItems: "center", justifyContent: "center", gap: 6, fontSize: 12.5, fontWeight: 600 }}>
                <CrmIcon name="plus" size={14} color={T.accentOn} />
                <span>حساب جديد</span>
              </div>
            </div>

            <div style={{ background: T.card, border: `1px solid ${T.border}`, borderRadius: 14, overflow: "hidden" }}>
              <div style={{ display: "grid", gridTemplateColumns: "0.8fr 1.8fr 1.2fr 1fr 1.4fr", padding: "11px 16px", borderBottom: `1px solid ${T.border}`, fontSize: 12, color: T.textTertiary }}>
                <span>الكود</span>
                <span>الاسم</span>
                <span>الدور</span>
                <span>الحالة</span>
                <span>آخر دخول</span>
              </div>
              {DEMO_AGENTS.map((a) => (
                <div key={a.code} style={{ display: "grid", gridTemplateColumns: "0.8fr 1.8fr 1.2fr 1fr 1.4fr", alignItems: "center", padding: "14px 16px", borderBottom: `1px solid ${T.border}` }}>
                  <bdi style={{ fontFamily: FONT_MONO, color: T.accent, fontSize: 12.5 }}>{a.code}</bdi>
                  <span style={{ fontSize: 13.5, fontWeight: 600, color: T.textPrimary }}>{a.name}</span>
                  <span style={{ fontSize: 12.5, color: T.textSecondary }}>{a.role}</span>
                  <span style={{ fontSize: 11.5, padding: "2px 8px", borderRadius: 6, width: "fit-content", background: T.okSoft, color: T.okText }}>نشط</span>
                  <span style={{ fontSize: 12.5, color: T.textTertiary }}>اليوم · 09:30 ص</span>
                </div>
              ))}
            </div>
          </div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 14, opacity: uiProgress(frame, 285, 18) }}>
            <div>
              <div style={{ fontSize: 20, fontWeight: 600, color: T.textPrimary }}>سجل المراجعة</div>
              <div style={{ fontSize: 12.5, color: T.textTertiary }}>توثيق زمني كامل لتعديلات العقارات والحسابات والردود الذكية</div>
            </div>

            <div style={{ display: "flex", gap: 8 }}>
              <div style={{ width: 360, height: 36, display: "flex", gap: 6, padding: 3, borderRadius: 10, background: T.card, border: `1px solid ${T.border}`, fontSize: 12 }}>
                {["كل الأنشطة", "العقارات", "واتساب", "الحسابات"].map((l, idx) => {
                  const active = (auditFiltered && idx === 1) || (!auditFiltered && idx === 0);
                  return (
                    <div key={l} style={{ flex: 1, borderRadius: 7, display: "grid", placeItems: "center", background: active ? T.accent : "transparent", color: active ? T.accentOn : T.textSecondary, fontWeight: active ? 600 : 500 }}>
                      {l}
                    </div>
                  );
                })}
              </div>
            </div>

            <div style={{ background: T.card, border: `1px solid ${T.border}`, borderRadius: 14, overflow: "hidden" }}>
              <div style={{ display: "grid", gridTemplateColumns: "0.9fr 0.8fr 1.6fr 1fr 2.4fr", padding: "11px 16px", borderBottom: `1px solid ${T.border}`, fontSize: 12, color: T.textTertiary }}>
                <span>الوقت</span>
                <span>بواسطة</span>
                <span>الإجراء</span>
                <span>السجل</span>
                <span>التفاصيل</span>
              </div>
              {auditRows.map((r, i) => (
                <div key={i} style={{ display: "grid", gridTemplateColumns: "0.9fr 0.8fr 1.6fr 1fr 2.4fr", alignItems: "center", padding: "13px 16px", borderBottom: `1px solid ${T.border}`, fontSize: 13 }}>
                  <span style={{ color: T.textTertiary, fontSize: 12 }}>{r.time}</span>
                  <bdi style={{ fontFamily: FONT_MONO, color: T.textSecondary, fontSize: 12 }}>{r.by}</bdi>
                  <span style={{ color: T.textPrimary, fontWeight: 600 }}>{r.action}</span>
                  <bdi style={{ fontFamily: FONT_MONO, fontSize: 11.5, color: T.accent, background: T.accentSoft, padding: "2px 7px", borderRadius: 6, width: "fit-content" }}>{r.record}</bdi>
                  <span style={{ color: T.textSecondary, fontSize: 12.5 }}>{r.details}</span>
                </div>
              ))}
            </div>
          </div>
        )}
      </CrmShell>
    </Stage25D>
  );
};
