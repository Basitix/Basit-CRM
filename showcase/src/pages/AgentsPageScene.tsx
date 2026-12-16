import React from "react";
import { interpolate, useCurrentFrame } from "remotion";
import { Stage25D, CameraKeyframe } from "../camera/Stage25D";
import { CrmShell } from "../components/CrmShell";
import { CrmIcon } from "../components/Icons";
import { AnimatedCursor } from "../interactions/Cursor";
import { SpotlightButton } from "../interactions/SpotlightFrame";
import { KineticHeadline } from "../typography/KineticHeadline";
import { GlassCallout } from "../typography/GlassCallout";
import { DARK_THEME, FONT_ARABIC, FONT_MONO } from "../styles/tokens";
import { AGENT_TIMELINE_POINTS, DEMO_AGENTS } from "../data/mockData";
import { EASE_UI, envelope, uiProgress } from "../utils/easing";

function smoothPath(pts: { x: number; y: number }[]): string {
  if (pts.length === 0) return "";
  if (pts.length === 1) return `M ${pts[0].x} ${pts[0].y}`;
  let d = `M ${pts[0].x.toFixed(1)} ${pts[0].y.toFixed(1)}`;
  for (let i = 0; i < pts.length - 1; i++) {
    const p0 = pts[i];
    const p1 = pts[i + 1];
    const cx = ((p0.x + p1.x) / 2).toFixed(1);
    d += ` C ${cx} ${p0.y.toFixed(1)}, ${cx} ${p1.y.toFixed(1)}, ${p1.x.toFixed(1)} ${p1.y.toFixed(1)}`;
  }
  return d;
}

/**
 * Scene 2: Agents Analytics (#agents → #agents/A002)
 * Duration: 540 frames (9.0s @ 60fps)
 * - 0..105: 2.5D Establishing Shot of Agents SLA Overview
 * - 105..245: Spotlight 1 — Date Range Preset ("هذا الشهر") + clicking top agent row (نادية منصور)
 * - 245..475: Agent Detail (#agents/A002) with live SVG Timeline Chart + Campaign selector overlay
 * - 475..540: Smooth wide release
 */
export const AgentsPageScene: React.FC = () => {
  const frame = useCurrentFrame();
  const T = DARK_THEME;

  const isDetail = frame >= 255;
  const rangeSelected = frame >= 156 ? "month" : "week";
  const campaignActive = frame >= 384;

  const iso1 = envelope(frame, 108, 20, 215, 20);
  const iso2 = envelope(frame, 325, 20, 455, 22);
  const isolate = Math.max(iso1, iso2);

  const detailIn = uiProgress(frame, 255, 26);
  const chartDraw = interpolate(frame, [270, 345], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: EASE_UI,
  });
  const campaignDraw = interpolate(frame, [385, 435], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: EASE_UI,
  });

  const keyframes: CameraKeyframe[] = [
    { frame: 0, zoom: 1.12, focusX: 590, focusY: 255, rotateX: 1.8, rotateY: 1.4, yOffset: 112 },
    { frame: 65, zoom: 1.16, focusX: 590, focusY: 260, rotateX: 0.4, rotateY: 0.3, yOffset: 104 },
    { frame: 108, zoom: 1.24, focusX: 590, focusY: 345, rotateX: 0, rotateY: 0, yOffset: 24 },
    // Zoom 1.56x to Date Range Presets (keeping KPIs & table context visible)
    { frame: 138, zoom: 1.56, focusX: 330, focusY: 175, rotateX: 0, rotateY: 0, yOffset: 12 },
    { frame: 208, zoom: 1.56, focusX: 330, focusY: 175, rotateX: 0, rotateY: 0, yOffset: 12 },
    // Readable view of Agent Detail
    { frame: 255, zoom: 1.22, focusX: 590, focusY: 365, rotateX: 0, rotateY: 0, yOffset: 20 },
    // Zoom 1.46x to Timeline Chart + Campaign selector
    { frame: 345, zoom: 1.46, focusX: 530, focusY: 385, rotateX: 0, rotateY: 0, yOffset: 14 },
    { frame: 465, zoom: 1.46, focusX: 530, focusY: 385, rotateX: 0, rotateY: 0, yOffset: 14 },
    // Release
    { frame: 525, zoom: 1.22, focusX: 590, focusY: 365, rotateX: 0.8, rotateY: -0.6, yOffset: 24 },
  ];

  // SVG Timeline geometry (1060 x 230)
  const chartW = 1040;
  const chartH = 200;
  const padX = 36;
  const padY = 20;
  const maxVal = 28;
  const toPt = (i: number, val: number) => ({
    x: padX + (i / (AGENT_TIMELINE_POINTS.length - 1)) * (chartW - padX * 2),
    y: chartH - padY - (val / maxVal) * (chartH - padY * 2),
  });
  const inPts = AGENT_TIMELINE_POINTS.map((p, i) => toPt(i, p.incoming));
  const repPts = AGENT_TIMELINE_POINTS.map((p, i) => toPt(i, p.replies));
  const campPts = AGENT_TIMELINE_POINTS.map((p, i) => toPt(i, p.campaign));

  const inPath = smoothPath(inPts);
  const repPath = smoothPath(repPts);
  const campPath = campPts
    .map((p, i) => `${i === 0 ? "M" : "L"} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`)
    .join(" ");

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
              exitFrame={90}
              eyebrow="متابعة أداء الفريق"
              headline="قياس لحظي لسرعة رد كل وكيل."
              accentWord="لحظي"
              subtitle="لوحة المالك للرسائل غير المقروءة وزمن الاستجابة وأفضل وكيل."
            />
          </div>

          <GlassCallout
            frame={frame}
            enterFrame={132}
            exitFrame={216}
            tag="فلاتر زمنية دقيقة"
            title="قارن أداء فريقك خلال أي فترة"
            description="تنقّل بين الأسبوع والشهر أو اختر نطاقاً مخصصاً بضغطة واحدة."
            position="bottom-right"
          />

          <GlassCallout
            frame={frame}
            enterFrame={342}
            exitFrame={476}
            tag="تحليل الحملات والمنحنى الزمني"
            title="اربط استفسارات كل حملة بأداء الوكيل"
            description="قارن الوارد والردود وتفاعلات العقارات المسندة لقياس عائد الحملة."
            position="bottom-right"
            accentColor="#F59E0B"
          />
        </>
      }
      focusLayer={
        <>
          {/* Spotlight 1: Date Range Control Bar */}
          <SpotlightButton
            frame={frame}
            clickFrame={155}
            x={24}
            y={74}
            width={412}
            height={36}
            opacity={iso1}
            radius={10}
          >
            <div
              style={{
                width: "100%",
                height: "100%",
                display: "flex",
                alignItems: "center",
                gap: 4,
                padding: 3,
                borderRadius: 10,
                background: T.bgRaised,
                border: `1px solid ${T.borderStrong}`,
                fontFamily: FONT_ARABIC,
                fontSize: 12.5,
              }}
            >
              {[
                { key: "week", label: "هذا الأسبوع" },
                { key: "month", label: "هذا الشهر" },
                { key: "6m", label: "آخر 6 أشهر" },
                { key: "custom", label: "نطاق مخصّص" },
              ].map((btn) => {
                const active = btn.key === rangeSelected;
                return (
                  <div
                    key={btn.key}
                    style={{
                      flex: 1,
                      height: "100%",
                      borderRadius: 7,
                      display: "grid",
                      placeItems: "center",
                      background: active ? T.accent : "transparent",
                      color: active ? T.accentOn : T.textSecondary,
                      fontWeight: active ? 600 : 500,
                      whiteSpace: "nowrap",
                    }}
                  >
                    {btn.label}
                  </div>
                );
              })}
            </div>
          </SpotlightButton>

          {/* Spotlight 2: Campaign Selector Toolbar inside Agent Detail */}
          {isDetail && (
            <SpotlightButton
              frame={frame}
              clickFrame={384}
              x={44}
              y={264}
              width={260}
              height={34}
              opacity={iso2}
              radius={8}
            >
              <div
                style={{
                  width: "100%",
                  height: "100%",
                  borderRadius: 8,
                  background: T.bgRaised,
                  border: `1px solid ${campaignActive ? "#F59E0B" : T.accent}`,
                  padding: "0 12px",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  fontFamily: FONT_ARABIC,
                  fontSize: 12.5,
                  color: T.textPrimary,
                }}
              >
                <span style={{ display: "inline-flex", alignItems: "center", gap: 7 }}>
                  <span style={{ width: 8, height: 8, borderRadius: "50%", background: "#F59E0B" }} />
                  <span>{campaignActive ? "حملة التجمع الخامس (فعّال)" : "الحملة: إخفاء الخط"}</span>
                </span>
                <CrmIcon name="chevronLeft" size={14} color={T.textTertiary} />
              </div>
            </SpotlightButton>
          )}

          {/* Crisp Chart Highlight Card during Campaign Spotlight */}
          {isDetail && iso2 > 0.05 && (
            <div
              dir="rtl"
              lang="ar"
              style={{
                position: "absolute",
                left: 44,
                top: 312,
                width: 1080,
                height: 230,
                borderRadius: 14,
                background: T.card,
                border: `1px solid ${campaignActive ? "rgba(245, 158, 11, 0.45)" : T.borderStrong}`,
                padding: "14px 18px",
                opacity: iso2,
                boxShadow: T.shadowPopover,
                zIndex: 55,
              }}
            >
              <svg width={chartW} height={chartH} style={{ overflow: "visible" }}>
                {[0.25, 0.5, 0.75, 1].map((r) => (
                  <line
                    key={r}
                    x1={padX}
                    x2={chartW - padX}
                    y1={chartH - padY - r * (chartH - padY * 2)}
                    y2={chartH - padY - r * (chartH - padY * 2)}
                    stroke={T.chartGrid}
                    strokeWidth={1}
                  />
                ))}
                <path d={inPath} fill="none" stroke={T.chartIncoming} strokeWidth={2.5} />
                <path d={repPath} fill="none" stroke={T.chartReplies} strokeWidth={2.5} />
                {campaignActive && (
                  <path
                    d={campPath}
                    fill="none"
                    stroke={T.chartCampaign}
                    strokeWidth={3}
                    strokeDasharray={1400}
                    strokeDashoffset={1400 * (1 - campaignDraw)}
                  />
                )}
                {campaignActive &&
                  campPts.map((pt, i) => (
                    <circle
                      key={i}
                      cx={pt.x}
                      cy={pt.y}
                      r={4}
                      fill={T.chartCampaign}
                      opacity={campaignDraw}
                    />
                  ))}
              </svg>
            </div>
          )}

          <AnimatedCursor
            frame={frame}
            enterFrame={115}
            exitFrame={455}
            waypoints={[
              { frame: 118, x: 480, y: 180 },
              { frame: 155, x: 280, y: 92, click: true },
              { frame: 230, x: 640, y: 310 },
              { frame: 252, x: 640, y: 310, click: true },
              { frame: 335, x: 340, y: 280 },
              { frame: 384, x: 174, y: 281, click: true },
              { frame: 445, x: 174, y: 281 },
            ]}
          />
        </>
      }
    >
      <CrmShell activeRoute="agents">
        {!isDetail ? (
          /* Overview (#agents) */
          <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
              <div>
                <div style={{ fontSize: 20, fontWeight: 600, color: T.textPrimary }}>مراقبة الوكلاء</div>
                <div style={{ fontSize: 13, color: T.textTertiary }}>
                  متابعة حية لمعدلات الرد وسرعة الاستجابة على واتساب
                </div>
              </div>
              {/* Date Range Bar (exact coordinates x=24..436, y=74..110) */}
              <div
                style={{
                  width: 412,
                  height: 36,
                  display: "flex",
                  alignItems: "center",
                  gap: 4,
                  padding: 3,
                  borderRadius: 10,
                  background: T.card,
                  border: `1px solid ${T.border}`,
                  fontSize: 12.5,
                  whiteSpace: "nowrap",
                }}
              >
                {[
                  { key: "week", label: "هذا الأسبوع" },
                  { key: "month", label: "هذا الشهر" },
                  { key: "6m", label: "آخر 6 أشهر" },
                  { key: "custom", label: "نطاق مخصّص" },
                ].map((btn) => {
                  const active = btn.key === rangeSelected;
                  return (
                    <div
                      key={btn.key}
                      style={{
                        flex: 1,
                        height: "100%",
                        borderRadius: 7,
                        display: "grid",
                        placeItems: "center",
                        background: active ? T.accent : "transparent",
                        color: active ? T.accentOn : T.textSecondary,
                        fontWeight: active ? 600 : 500,
                      }}
                    >
                      {btn.label}
                    </div>
                  );
                })}
              </div>
            </div>

            {/* 3 KPI Strip */}
            <div style={{ display: "grid", gridTemplateColumns: "repeat(3, 1fr)", gap: 14 }}>
              <div style={{ background: T.card, border: `1px solid ${T.border}`, borderRadius: 14, padding: 16 }}>
                <div style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13, color: T.textTertiary }}>
                  <span>غير مقروءة الآن</span>
                  <span style={{ fontSize: 11, color: T.okText, background: T.okSoft, padding: "1px 7px", borderRadius: 999 }}>
                    مباشر
                  </span>
                </div>
                <bdi style={{ fontSize: 28, fontWeight: 600, color: T.textPrimary, fontFamily: FONT_MONO, display: "block", marginTop: 6 }}>
                  {rangeSelected === "month" ? "11" : "4"}
                </bdi>
              </div>
              <div style={{ background: T.card, border: `1px solid ${T.border}`, borderRadius: 14, padding: 16 }}>
                <div style={{ fontSize: 13, color: T.textTertiary }}>متوسط زمن الرد</div>
                <div style={{ fontSize: 28, fontWeight: 600, color: T.textPrimary, marginTop: 6 }}>
                  {rangeSelected === "month" ? "3 د 15 ث" : "2 د 50 ث"}
                </div>
              </div>
              <div style={{ background: T.card, border: `1px solid ${T.border}`, borderRadius: 14, padding: 16 }}>
                <div style={{ fontSize: 13, color: T.textTertiary }}>أفضل وكيل أداءً</div>
                <div style={{ fontSize: 22, fontWeight: 600, color: T.accent, marginTop: 8 }}>
                  نادية منصور · <bdi style={{ fontFamily: FONT_MONO }}>95.3%</bdi>
                </div>
              </div>
            </div>

            {/* Agents SLA DataTable */}
            <div style={{ background: T.card, border: `1px solid ${T.border}`, borderRadius: 14, overflow: "hidden" }}>
              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "2.2fr 1fr 1.1fr 0.9fr 1.8fr",
                  padding: "12px 18px",
                  borderBottom: `1px solid ${T.border}`,
                  fontSize: 12.5,
                  color: T.textTertiary,
                  fontWeight: 500,
                }}
              >
                <span>الوكيل</span>
                <span>رسائل واردة</span>
                <span>متوسط الرد</span>
                <span>غير مقروء</span>
                <span>معدل الاستجابة</span>
              </div>
              {DEMO_AGENTS.map((a, idx) => {
                const barColor = a.responseRate >= 85 ? T.ok : a.responseRate >= 65 ? T.warn : T.danger;
                const rowHover = idx === 0 && frame >= 225 && frame < 255;
                return (
                  <div
                    key={a.code}
                    style={{
                      display: "grid",
                      gridTemplateColumns: "2.2fr 1fr 1.1fr 0.9fr 1.8fr",
                      alignItems: "center",
                      padding: "14px 18px",
                      borderBottom: idx < DEMO_AGENTS.length - 1 ? `1px solid ${T.border}` : "none",
                      background: rowHover ? T.bgSelected : "transparent",
                    }}
                  >
                    <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                      <div style={{ position: "relative" }}>
                        <div
                          style={{
                            width: 34,
                            height: 34,
                            borderRadius: "50%",
                            background: T.bgElevated,
                            border: `1px solid ${T.borderStrong}`,
                            display: "grid",
                            placeItems: "center",
                            fontSize: 12,
                            fontWeight: 600,
                            color: T.textPrimary,
                          }}
                        >
                          {a.initials}
                        </div>
                        <span
                          style={{
                            position: "absolute",
                            bottom: 0,
                            left: 0,
                            width: 9,
                            height: 9,
                            borderRadius: "50%",
                            background: a.connected ? T.ok : T.danger,
                            border: `2px solid ${T.card}`,
                          }}
                        />
                      </div>
                      <div>
                        <div style={{ fontSize: 14, fontWeight: 600, color: T.textPrimary }}>{a.name}</div>
                        <div style={{ fontSize: 11.5, color: T.textTertiary }}>
                          <bdi style={{ fontFamily: FONT_MONO }}>{a.code}</bdi> · {a.connected ? "واتساب متصل" : "غير متصل"}
                        </div>
                      </div>
                    </div>
                    <div style={{ fontFamily: FONT_MONO, color: T.textPrimary, fontSize: 14, textAlign: "start" }}>
                      <bdi>{rangeSelected === "month" ? a.incoming : Math.round(a.incoming * 0.35)}</bdi>
                    </div>
                    <div style={{ color: T.textSecondary, fontSize: 13.5, textAlign: "start" }}>{a.medianLatency}</div>
                    <span
                      style={{
                        display: "inline-flex",
                        width: "fit-content",
                        padding: "2px 9px",
                        borderRadius: 6,
                        background: a.unread > 3 ? T.dangerSoft : T.accentSoft,
                        color: a.unread > 3 ? T.dangerText : T.accent,
                        fontFamily: FONT_MONO,
                        fontSize: 12.5,
                        fontWeight: 600,
                      }}
                    >
                      {a.unread}
                    </span>
                    <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                      <div style={{ flex: 1, height: 6, borderRadius: 99, background: T.border, overflow: "hidden" }}>
                        <div style={{ width: `${a.responseRate}%`, height: "100%", background: barColor, borderRadius: 99 }} />
                      </div>
                      <bdi style={{ fontFamily: FONT_MONO, fontSize: 13, fontWeight: 600, color: T.textPrimary, minWidth: 44 }}>
                        {a.responseRate}%
                      </bdi>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        ) : (
          /* Agent Detail (#agents/A002) */
          <div
            style={{
              display: "flex",
              flexDirection: "column",
              gap: 16,
              opacity: detailIn,
              transform: `translate3d(0, ${((1 - detailIn) * 14).toFixed(1)}px, 0)`,
            }}
          >
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
              <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
                <span style={{ fontSize: 13, color: T.accent }}>الوكلاء ←</span>
                <div
                  style={{
                    width: 38,
                    height: 38,
                    borderRadius: "50%",
                    background: T.bgElevated,
                    border: `1px solid ${T.borderStrong}`,
                    display: "grid",
                    placeItems: "center",
                    fontSize: 13,
                    fontWeight: 600,
                    color: T.textPrimary,
                  }}
                >
                  نم
                </div>
                <div>
                  <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                    <span style={{ fontSize: 18, fontWeight: 600, color: T.textPrimary }}>نادية منصور</span>
                    <span style={{ fontSize: 11.5, color: T.okText, background: T.okSoft, border: `1px solid ${T.okLine}`, padding: "2px 8px", borderRadius: 999 }}>
                      متصل بواتساب
                    </span>
                  </div>
                  <div style={{ fontSize: 12, color: T.textTertiary, fontFamily: FONT_MONO }}>A002 · هذا الشهر</div>
                </div>
              </div>
            </div>

            {/* 4 Detail KPIs */}
            <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: 12 }}>
              {[
                { l: "متوسط سرعة الرد", v: "2 د 45 ث" },
                { l: "عملاء يومياً", v: "12.4" },
                { l: "غير مقروء (مباشر)", v: "1" },
                { l: "معدل الاستجابة", v: "95.3%" },
              ].map((m) => (
                <div key={m.l} style={{ background: T.card, border: `1px solid ${T.border}`, borderRadius: 12, padding: "12px 14px" }}>
                  <div style={{ fontSize: 12, color: T.textTertiary }}>{m.l}</div>
                  <div style={{ fontSize: 22, fontWeight: 600, color: T.textPrimary, marginTop: 4 }}>{m.v}</div>
                </div>
              ))}
            </div>

            {/* Timeline Chart Card */}
            <div style={{ background: T.card, border: `1px solid ${T.border}`, borderRadius: 14, padding: "16px 18px" }}>
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 14 }}>
                <div style={{ display: "flex", alignItems: "center", gap: 16 }}>
                  <span style={{ fontSize: 15, fontWeight: 600, color: T.textPrimary }}>النشاط الزمني والاستجابة</span>
                  <div style={{ display: "flex", gap: 14, fontSize: 12, color: T.textSecondary }}>
                    <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                      <span style={{ width: 9, height: 3, background: T.chartIncoming, borderRadius: 2 }} /> وارد العملاء
                    </span>
                    <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                      <span style={{ width: 9, height: 3, background: T.chartReplies, borderRadius: 2 }} /> ردود الوكيل
                    </span>
                    <span style={{ display: "inline-flex", alignItems: "center", gap: 6, opacity: campaignActive ? 1 : 0.45 }}>
                      <span style={{ width: 9, height: 3, background: T.chartCampaign, borderRadius: 2 }} /> تفاعل العقارات المسندة
                    </span>
                  </div>
                </div>
                <div
                  style={{
                    width: 260,
                    height: 34,
                    borderRadius: 8,
                    background: T.bgApp,
                    border: `1px solid ${T.border}`,
                    padding: "0 12px",
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    fontSize: 12.5,
                    color: T.textPrimary,
                  }}
                >
                  <span>{campaignActive ? "حملة التجمع الخامس" : "الحملة: إخفاء الخط"}</span>
                  <CrmIcon name="chevronLeft" size={14} color={T.textTertiary} />
                </div>
              </div>

              <svg width={chartW} height={chartH} style={{ overflow: "visible" }}>
                {[0.25, 0.5, 0.75, 1].map((r) => (
                  <line
                    key={r}
                    x1={padX}
                    x2={chartW - padX}
                    y1={chartH - padY - r * (chartH - padY * 2)}
                    y2={chartH - padY - r * (chartH - padY * 2)}
                    stroke={T.chartGrid}
                    strokeWidth={1}
                  />
                ))}
                <path
                  d={inPath}
                  fill="none"
                  stroke={T.chartIncoming}
                  strokeWidth={2.5}
                  strokeDasharray={1400}
                  strokeDashoffset={1400 * (1 - chartDraw)}
                />
                <path
                  d={repPath}
                  fill="none"
                  stroke={T.chartReplies}
                  strokeWidth={2.5}
                  strokeDasharray={1400}
                  strokeDashoffset={1400 * (1 - chartDraw)}
                />
                {campaignActive && (
                  <path
                    d={campPath}
                    fill="none"
                    stroke={T.chartCampaign}
                    strokeWidth={2.8}
                    strokeDasharray={1400}
                    strokeDashoffset={1400 * (1 - campaignDraw)}
                  />
                )}
                {AGENT_TIMELINE_POINTS.map((p, i) => (
                  <text
                    key={p.label}
                    x={inPts[i].x}
                    y={chartH - 2}
                    textAnchor="middle"
                    fill={T.textTertiary}
                    fontSize={11}
                    fontFamily={FONT_ARABIC}
                  >
                    {p.label}
                  </text>
                ))}
              </svg>
            </div>

            {/* Agent Assigned Properties Mini Table */}
            <div style={{ background: T.card, border: `1px solid ${T.border}`, borderRadius: 14, padding: "12px 18px" }}>
              <div style={{ fontSize: 14, fontWeight: 600, color: T.textPrimary, marginBottom: 8 }}>
                أكثر العقارات تفاعلاً للوكيل
              </div>
              <div style={{ display: "grid", gridTemplateColumns: "1.2fr 2.4fr 0.8fr 0.8fr 1fr", fontSize: 13, color: T.textSecondary, padding: "6px 0" }}>
                <bdi style={{ fontFamily: FONT_MONO, color: T.accent }}>AAA-000001</bdi>
                <span style={{ color: T.textPrimary }}>شقة 3 غرف مشمسة — التجمع الخامس</span>
                <bdi style={{ fontFamily: FONT_MONO }}>28</bdi>
                <bdi style={{ fontFamily: FONT_MONO, color: T.okText }}>27</bdi>
                <span style={{ color: T.okText, fontFamily: FONT_MONO }}>96.4%</span>
              </div>
            </div>
          </div>
        )}
      </CrmShell>
    </Stage25D>
  );
};
