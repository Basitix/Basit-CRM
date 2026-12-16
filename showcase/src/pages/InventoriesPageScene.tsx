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
import { DEMO_INVENTORIES, DEMO_PROPERTIES } from "../data/mockData";
import { envelope, uiProgress } from "../utils/easing";

/**
 * Scene 4: Custom Inventories (#inventories → #inventories/AAB)
 * Duration: 420 frames (7.0s @ 60fps)
 * - 0..105: 2.5D Establishing Shot of Color-Coded Inventory Collections
 * - 105..140: Opens "شقق القاهرة الجديدة" collection
 * - 140..360: Spotlight — "إضافة من مخزون المقر" (Add from HQ Inventory) Drawer → Adds unit with instant count update
 * - 360..420: Release
 */
export const InventoriesPageScene: React.FC = () => {
  const frame = useCurrentFrame();
  const T = DARK_THEME;

  const insideCollection = frame >= 122;
  const iso1 = envelope(frame, 146, 20, 345, 20);
  const drawerP = envelope(frame, 188, 20, 330, 20);
  const addedUnit = frame >= 265;

  const keyframes: CameraKeyframe[] = [
    { frame: 0, zoom: 1.12, focusX: 600, focusY: 220, rotateX: 1.8, rotateY: 1.4, yOffset: 112 },
    { frame: 65, zoom: 1.16, focusX: 600, focusY: 225, rotateX: 0.4, rotateY: 0.3, yOffset: 104 },
    { frame: 120, zoom: 1.24, focusX: 600, focusY: 320, rotateX: 0, rotateY: 0, yOffset: 22 },
    // Zoom 1.48x to "إضافة من مخزون المقر" button while keeping header & collection table clearly readable
    { frame: 170, zoom: 1.48, focusX: 340, focusY: 220, rotateX: 0, rotateY: 0, yOffset: 12 },
    // Frame BOTH the HQ Picker Drawer AND the populated collection table right next to it
    { frame: 208, zoom: 1.28, focusX: 470, focusY: 345, rotateX: 0, rotateY: 0, yOffset: 14 },
    { frame: 345, zoom: 1.28, focusX: 470, focusY: 345, rotateX: 0, rotateY: 0, yOffset: 14 },
    // Release
    { frame: 408, zoom: 1.22, focusX: 600, focusY: 320, rotateX: 0.8, rotateY: -0.6, yOffset: 24 },
  ];

  return (
    <Stage25D
      frame={frame}
      keyframes={keyframes}
      isolate={iso1}
      hudLayer={
        <>
          <div style={{ position: "absolute", top: 0, left: 0, right: 0 }}>
            <KineticHeadline
              frame={frame}
              startFrame={6}
              exitFrame={95}
              eyebrow="المخازن والقوائم المخصصة"
              headline="نظّم عقاراتك حسب المنطقة أو العميل."
              accentWord="نظّم"
              subtitle="أنشئ قوائم ملونة واسحب إليها الوحدات مباشرة من مخزون المقر."
            />
          </div>

          <GlassCallout
            frame={frame}
            enterFrame={170}
            exitFrame={352}
            tag="إضافة من مخزون المقر"
            title="ابنِ قوائم بيع مخصصة في لحظات"
            description="اسحب الوحدات الجاهزة من المخزون الرئيسي بضغطة واحدة."
            position="bottom-right"
          />
        </>
      }
      focusLayer={
        <>
          {insideCollection && (
            <SpotlightButton
              frame={frame}
              clickFrame={185}
              x={24}
              y={74}
              width={186}
              height={34}
              opacity={frame < 204 ? iso1 : 0}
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
                <span>إضافة من مخزون المقر</span>
              </div>
            </SpotlightButton>
          )}

          {/* HQ Picker Slide-over Drawer */}
          {drawerP > 0.02 && (
            <div
              dir="rtl"
              lang="ar"
              style={{
                position: "absolute",
                left: 0,
                top: 0,
                bottom: 0,
                width: 490,
                background: T.bgRaised,
                borderInlineStart: `1px solid ${T.borderStrong}`,
                boxShadow: "16px 0 48px rgba(0,0,0,0.6)",
                padding: "22px 24px",
                fontFamily: FONT_ARABIC,
                display: "flex",
                flexDirection: "column",
                gap: 14,
                opacity: drawerP,
                transform: `translate3d(${((1 - drawerP) * -46).toFixed(1)}px, 0, 0)`,
                zIndex: 66,
              }}
            >
              <div style={{ fontSize: 16, fontWeight: 600, color: T.textPrimary, borderBottom: `1px solid ${T.border}`, paddingBottom: 12 }}>
                إضافة من مخزون المقر → شقق القاهرة الجديدة
              </div>
              <div style={{ padding: "8px 12px", borderRadius: 8, background: T.bgApp, border: `1px solid ${T.border}`, fontSize: 12.5, color: T.textTertiary, display: "flex", alignItems: "center", gap: 8 }}>
                <CrmIcon name="search" size={14} color={T.textTertiary} />
                <span>ابحث بالكود أو المنطقة...</span>
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                {DEMO_PROPERTIES.slice(0, 3).map((p, idx) => {
                  const isTarget = idx === 1;
                  const done = isTarget && addedUnit;
                  return (
                    <div
                      key={p.code}
                      style={{
                        padding: "12px 14px",
                        borderRadius: 12,
                        background: done ? T.okSoft : T.bgApp,
                        border: `1px solid ${done ? T.okLine : isTarget ? T.accentLine : T.border}`,
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        gap: 12,
                      }}
                    >
                      <div>
                        <div style={{ fontSize: 13.5, fontWeight: 600, color: T.textPrimary }}>{p.title}</div>
                        <div style={{ fontSize: 12, color: T.textTertiary, marginTop: 2 }}>
                          <bdi style={{ fontFamily: FONT_MONO }}>{p.code}</bdi> · {p.priceLabel}
                        </div>
                      </div>
                      <div
                        style={{
                          padding: "5px 14px",
                          borderRadius: 8,
                          background: done ? T.ok : isTarget ? T.accent : T.card,
                          border: isTarget ? "none" : `1px solid ${T.border}`,
                          color: done || isTarget ? T.accentOn : T.textSecondary,
                          fontSize: 12.5,
                          fontWeight: 600,
                          transform: isTarget && frame >= 261 && frame <= 270 ? "scale(0.96)" : "scale(1)",
                        }}
                      >
                        {done ? "تمت الإضافة ✓" : "إضافة"}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          <CrmToast frame={frame} enterFrame={268} exitFrame={350} message="تم إضافة AAA-000002 إلى مخزن شقق القاهرة الجديدة" />

          <AnimatedCursor
            frame={frame}
            enterFrame={150}
            exitFrame={340}
            waypoints={[
              { frame: 152, x: 340, y: 170 },
              { frame: 185, x: 117, y: 91, click: true },
              { frame: 263, x: 66, y: 230, click: true },
              { frame: 330, x: 66, y: 230 },
            ]}
          />
        </>
      }
    >
      <CrmShell activeRoute="inventories">
        {!insideCollection ? (
          <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
              <div>
                <div style={{ fontSize: 20, fontWeight: 600, color: T.textPrimary }}>المخازن</div>
                <div style={{ fontSize: 13, color: T.textTertiary }}>قوائم عقارية مخصصة ومرتبطة بفرق المبيعات</div>
              </div>
              <div style={{ height: 34, padding: "0 14px", borderRadius: 8, background: T.accent, color: T.accentOn, display: "flex", alignItems: "center", gap: 6, fontSize: 12.5, fontWeight: 600 }}>
                <CrmIcon name="plus" size={14} color={T.accentOn} />
                <span>مخزون جديد</span>
              </div>
            </div>

            <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: 16 }}>
              {DEMO_INVENTORIES.map((inv) => (
                <div
                  key={inv.code}
                  style={{
                    background: T.card,
                    border: `1px solid ${T.border}`,
                    borderRadius: 14,
                    padding: 18,
                    minHeight: 156,
                    display: "flex",
                    flexDirection: "column",
                    gap: 10,
                  }}
                >
                  <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                    <span style={{ width: 9, height: 9, borderRadius: "50%", background: inv.color }} />
                    <span style={{ fontSize: 15, fontWeight: 600, color: T.textPrimary }}>{inv.name}</span>
                  </div>
                  <div style={{ fontSize: 12.5, color: T.textTertiary }}>{inv.meta}</div>
                  <div style={{ marginTop: "auto", display: "flex", alignItems: "baseline", justifyContent: "space-between" }}>
                    <div style={{ display: "flex", alignItems: "baseline", gap: 6 }}>
                      <bdi style={{ fontFamily: FONT_MONO, fontSize: 24, fontWeight: 600, color: T.textPrimary }}>{inv.entries}</bdi>
                      <span style={{ fontSize: 12, color: T.textTertiary }}>عقار</span>
                    </div>
                    <bdi style={{ fontFamily: FONT_MONO, fontSize: 11.5, color: T.textTertiary }}>{inv.code}</bdi>
                  </div>
                </div>
              ))}
            </div>
          </div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 16, opacity: uiProgress(frame, 122, 18) }}>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
              <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
                <span style={{ fontSize: 13, color: T.accent }}>← كل المخازن</span>
                <div style={{ display: "inline-flex", alignItems: "center", gap: 8, padding: "5px 12px", borderRadius: 8, background: T.card, border: `1px solid ${T.border}` }}>
                  <span style={{ width: 8, height: 8, borderRadius: "50%", background: "#7b7eff" }} />
                  <span style={{ fontSize: 14, fontWeight: 600, color: T.textPrimary }}>شقق القاهرة الجديدة</span>
                  <bdi style={{ fontFamily: FONT_MONO, fontSize: 12, color: T.textTertiary }}>{addedUnit ? 19 : 18}</bdi>
                </div>
              </div>
              <div style={{ width: 186, height: 34, borderRadius: 8, background: T.accent, color: T.accentOn, display: "flex", alignItems: "center", justifyContent: "center", gap: 6, fontSize: 12.5, fontWeight: 600 }}>
                <CrmIcon name="plus" size={14} color={T.accentOn} />
                <span>إضافة من مخزون المقر</span>
              </div>
            </div>

            {/* Collection Summary KPI Strip so the background stays rich and informative */}
            <div style={{ display: "grid", gridTemplateColumns: "repeat(3, 1fr)", gap: 12 }}>
              {[
                { k: "إجمالي الوحدات بالمخزن", v: addedUnit ? "19 عقار" : "18 عقار" },
                { k: "متوسط سعر الوحدة", v: "5,650,000 ج.م" },
                { k: "الوكلاء المشاركون", v: "3 وكلاء نشطين" },
              ].map((s) => (
                <div key={s.k} style={{ background: T.card, border: `1px solid ${T.border}`, borderRadius: 12, padding: "12px 16px" }}>
                  <div style={{ fontSize: 12, color: T.textTertiary }}>{s.k}</div>
                  <div style={{ fontSize: 18, fontWeight: 600, color: T.textPrimary, marginTop: 4 }}>{s.v}</div>
                </div>
              ))}
            </div>

            <div style={{ background: T.card, border: `1px solid ${T.border}`, borderRadius: 14, overflow: "hidden" }}>
              <div style={{ display: "grid", gridTemplateColumns: "1fr 2.4fr 1.2fr 1fr", padding: "11px 18px", borderBottom: `1px solid ${T.border}`, fontSize: 12.5, color: T.textTertiary, fontWeight: 500 }}>
                <span>الكود</span>
                <span>العقار والموقع</span>
                <span>السعر</span>
                <span>الحالة</span>
              </div>
              {[DEMO_PROPERTIES[0], ...(addedUnit ? [DEMO_PROPERTIES[1]] : []), DEMO_PROPERTIES[4], DEMO_PROPERTIES[2], DEMO_PROPERTIES[3]].map((p) => (
                <div
                  key={p.code}
                  style={{
                    display: "grid",
                    gridTemplateColumns: "1fr 2.4fr 1.2fr 1fr",
                    padding: "14px 18px",
                    borderBottom: `1px solid ${T.border}`,
                    alignItems: "center",
                  }}
                >
                  <bdi style={{ fontFamily: FONT_MONO, color: T.accent, fontSize: 13 }}>{p.code}</bdi>
                  <div>
                    <div style={{ color: T.textPrimary, fontWeight: 600, fontSize: 14 }}>{p.title}</div>
                    <div style={{ color: T.textTertiary, fontSize: 12 }}>{p.address}</div>
                  </div>
                  <span style={{ color: T.textPrimary, fontSize: 13.5, fontWeight: 500 }}>{p.priceLabel}</span>
                  <span style={{ fontSize: 12, color: T.okText, background: T.okSoft, padding: "3px 9px", borderRadius: 6, width: "fit-content" }}>
                    متاح للنشر
                  </span>
                </div>
              ))}
            </div>
          </div>
        )}
      </CrmShell>
    </Stage25D>
  );
};
