/* ============================================================================
   Basit CRM (بسيط CRM) — Standalone Offline Demo, Motion & Elements Engine
   Zero external dependencies · Works via file:// · Supports Dark/Light & EN/AR
   ============================================================================ */
(function (global) {
  "use strict";

  /* --------------------------------------------------------------------------
     1. BRAND LOCKUP & 24x24 ICON LIBRARY (Extracted from logo.js & icons.js)
     -------------------------------------------------------------------------- */
  const BASITIX_AR_PATH =
    "M121.27 89.66Q117.39 89.66 114.22 88.8Q111.04 87.94 108.24 85.68Q101.67 89.66 89.73 89.66H42.25V75.56H51.83L54.95 70.18V10H66.36V41L65.07 53.6L65.72 53.92Q71.75 47.14 78.26 44.34Q84.77 41.54 92.63 41.54Q104.69 41.54 110.88 48.11Q117.07 54.68 117.07 66.41Q117.07 68.89 116.8 71.09Q116.53 73.3 115.99 75.13Q117.28 75.35 118.58 75.45Q119.87 75.56 121.27 75.56H124.17V86.76ZM89.73 75.56Q99.31 75.56 103.29 73.57Q107.27 71.58 107.27 66.09Q107.27 60.81 104.15 58.23Q101.03 55.64 94.25 55.64H91.02Q86.28 55.64 82.73 56.13Q79.18 56.61 76.21 57.96Q73.25 59.31 70.78 61.73Q68.3 64.15 65.83 67.92L61.2 74.91L61.52 75.56ZM121.27 78.47 124.17 75.56H127.51Q136.34 75.56 136.34 67.49V51.66H146.89V67.49Q146.89 75.56 154.96 75.56H159.05V86.76L156.15 89.66Q147.86 89.66 143.44 86.43Q139.03 83.2 137.52 76.31H136.98Q135.59 83.42 131.98 86.54Q128.37 89.66 121.27 89.66ZM148.72 112.27Q146.14 112.27 144.47 110.71Q142.8 109.15 142.8 105.7Q142.8 102.15 144.47 100.59Q146.14 99.03 148.72 99.03H150.55Q153.13 99.03 154.8 100.59Q156.47 102.15 156.47 105.7Q156.47 109.15 154.8 110.71Q153.13 112.27 150.55 112.27ZM132.68 112.27Q130.1 112.27 128.43 110.71Q126.76 109.15 126.76 105.7Q126.76 102.15 128.43 100.59Q130.1 99.03 132.68 99.03H134.51Q137.09 99.03 138.76 100.59Q140.43 102.15 140.43 105.7Q140.43 109.15 138.76 110.71Q137.09 112.27 134.51 112.27ZM156.15 78.47 159.05 75.56H160.24Q165.08 75.56 167.56 74.22Q170.03 72.87 171.86 69.1L176.17 60.27L185.54 64.8L181.02 73.73Q184.03 75.24 187.04 76.1Q190.06 76.96 193.07 76.96Q197.81 76.96 199.96 74.86Q202.12 72.76 202.12 67.49V60.27H212.67V67.49Q212.67 72.33 214.12 74.48Q215.57 76.64 219.02 76.64H220.52Q223.65 76.64 225.26 74.48Q226.88 72.33 226.88 67.49V55.97H237.43V67.49Q237.43 75.56 245.5 75.56H249.59V86.76L246.68 89.66Q238.82 89.66 234.57 86.7Q230.32 83.74 229.14 77.28H228.49Q227.84 84.39 224.78 87.67Q221.71 90.96 216.54 90.96Q205.45 90.96 203.41 77.28H202.76Q201.9 84.17 198.89 87.56Q195.87 90.96 191.03 90.96Q187.9 90.96 184.68 89.77Q181.45 88.59 176.82 85.79L174.23 84.28Q171.11 87.62 166.91 88.64Q162.71 89.66 156.15 89.66ZM246.68 78.47 249.59 75.56H252.28Q259.82 75.56 262.67 74Q265.52 72.44 265.52 68.35Q265.52 66.63 265.25 63.99Q264.98 61.35 264.23 56.94L262.51 47.25L273.06 45.53L274.57 55.21Q275.1 58.87 275.43 62.37Q275.75 65.87 275.75 68.35Q275.75 79.33 270.15 84.5Q264.55 89.66 252.28 89.66H246.68ZM264.77 112.27Q262.19 112.27 260.52 110.71Q258.85 109.15 258.85 105.7Q258.85 102.15 260.52 100.59Q262.19 99.03 264.77 99.03H266.6Q269.18 99.03 270.85 100.59Q272.52 102.15 272.52 105.7Q272.52 109.15 270.85 110.71Q269.18 112.27 266.6 112.27Z";

  const BASITIX_CRM_GROUP =
    '<g fill="none" stroke="currentColor" stroke-width="11.5" stroke-linecap="round" stroke-linejoin="round" transform="translate(0 15)">' +
    '<path d="M 104.5 127.4 A 32 32 0 1 0 104.5 168.6"/>' +
    '<path d="M 132 180 L 132 116 L 154 116 A 18 18 0 0 1 154 152 L 132 152"/>' +
    '<path d="M 154 152 Q 168 152 174 180"/>' +
    '<path d="M 202 180 L 202 133 A 17 17 0 0 1 236 133 L 236 180"/>' +
    '<path d="M 236 133 A 17 17 0 0 1 270 133 L 270 180"/>' +
    "</g>";

  const LOCKUP_INNER =
    '<path fill="currentColor" stroke="none" d="' + BASITIX_AR_PATH + '"/>' + BASITIX_CRM_GROUP;

  function brandMarkSvg(opts) {
    const o = opts || {};
    const cls = [o.className || "brand-svg-mark", o.mono ? "is-mono" : ""].filter(Boolean).join(" ");
    const h = Number(o.size) || 28;
    const w = Math.round(h * 1.35) || 36;
    const aria = o.label ? 'role="img" aria-label="' + esc(o.label) + '"' : 'aria-hidden="true"';
    return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="30 4 260 202" width="' + w + '" height="' + h + '" fill="none" class="' + cls + '" ' + aria + ">" + LOCKUP_INNER + "</svg>";
  }

  function brandFullSvg(opts) {
    const o = opts || {};
    const cls = o.className || "brand-svg-full";
    const aria = o.label ? 'role="img" aria-label="' + esc(o.label) + '"' : 'aria-hidden="true"';
    return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="20 0 280 212" fill="none" class="' + cls + '" ' + aria + ">" + LOCKUP_INNER + "</svg>";
  }

  const ICON_PATHS = {
    menu: "M4 7h16M4 12h16M4 17h16",
    back: "M15 18l-6-6 6-6",
    close: "M18 6L6 18M6 6l12 12",
    more: "M12 6h.01M12 12h.01M12 18h.01",
    search: "M21 21l-4.35-4.35M10.5 18a7.5 7.5 0 100-15 7.5 7.5 0 000 15z",
    calendar: "M3 6a2 2 0 012-2h14a2 2 0 012 2v14a2 2 0 01-2 2H5a2 2 0 01-2-2V6zM16 2v4M8 2v4M3 10h18",
    filter: "M3 5h18l-7 8v5l-4 2v-7L3 5z",
    send: "M22 2L11 13M22 2l-7 20-4-9-9-4 20-7z",
    chevronLeft: "M15 18l-6-6 6-6",
    chevronRight: "M9 6l6 6-6 6",
    chevronDown: "M6 9l6 6 6-6",
    plus: "M12 5v14M5 12h14",
    check: "M5 13l4 4L19 7",
    refresh: "M20 11a8 8 0 102 5.3M20 4v7h-7",
    wifiOff: "M1 1l22 22M16.72 11.06A10.94 10.94 0 0119 12.55M5 12.55a10.94 10.94 0 015.17-2.39M10.71 5.05A16 16 0 0122.58 9M1.42 9a15.91 15.91 0 014.7-2.88M8.53 16.11a6 6 0 016.95 0M12 20h.01",
    trash: "M3 6h18M8 6V4h8v2m1 0v14a2 2 0 01-2 2H9a2 2 0 01-2-2V6",
    copy: "M9 9h11v11H9zM5 15H4a2 2 0 01-2-2V4a2 2 0 012-2h9a2 2 0 012 2v1",
    share: "M14 5l7 7-7 7M21 12H9a6 6 0 00-6 6v1",
    whatsapp: "M21 11.5a8.38 8.38 0 01-.9 3.8 8.5 8.5 0 01-7.6 4.7 8.38 8.38 0 01-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 01-.9-3.8 8.5 8.5 0 014.7-7.6 8.38 8.38 0 013.8-.9h.5a8.48 8.48 0 018 8v.5z",
    home: "M3 10.5L12 3l9 7.5V20a1 1 0 01-1 1h-5v-6h-6v6H4a1 1 0 01-1-1v-9.5z",
    about: "M12 16v-4M12 8h.01M12 2a10 10 0 100 20 10 10 0 000-20z",
    dashboard: "M4 13h6v7H4zM14 4h6v16h-6zM4 4h6v5H4z",
    agents: "M16 21v-2a4 4 0 00-4-4H6a4 4 0 00-4 4v2M9 11a4 4 0 100-8 4 4 0 000 8zM22 21v-2a4 4 0 00-3-3.87M16 3.13a4 4 0 010 7.75",
    info: "M12 16v-4M12 8h.01M12 2a10 10 0 100 20 10 10 0 000-20z",
    workspace: "M5 4h14a1 1 0 011 1v16l-8-4-8 4V5a1 1 0 011-1z",
    inventories: "M4 6h16v14H4zM9 6V4h6v2M9 12h6",
    tasks: "M9 6h11M9 12h11M9 18h11M4 6l1 1 2-2M4 12l1 1 2-2M4 18l1 1 2-2",
    announcements: "M18 8a6 6 0 00-12 0c0 7-3 8-3 8h18s-3-1-3-8M13.73 21a2 2 0 01-3.46 0",
    bell: "M18 8A6 6 0 006 8c0 7-3 9-3 9h18s-3-2-3-9M13.73 21a2 2 0 01-3.46 0",
    accounts: "M16 21v-2a4 4 0 00-4-4H6a4 4 0 00-4 4v2M9 11a4 4 0 100-8 4 4 0 000 8zM22 21v-2a4 4 0 00-3-3.87M16 3.13a4 4 0 010 7.75",
    audit: "M9 5H7a2 2 0 00-2 2v12a2 2 0 002 2h10a2 2 0 002-2V7a2 2 0 00-2-2h-2M9 5a2 2 0 002 2h2a2 2 0 002-2M9 5a2 2 0 012-2h2a2 2 0 012 2M9 12h6M9 16h4",
    settings: "M12 15a3 3 0 100-6 3 3 0 000 6zM19.4 15a1.65 1.65 0 00.33 1.82l.06.06a2 2 0 01-2.83 2.83l-.06-.06a1.65 1.65 0 00-1.82-.33 1.65 1.65 0 00-1 1.51V21a2 2 0 01-4 0v-.09A1.65 1.65 0 009 19.4a1.65 1.65 0 00-1.82.33l-.06.06a2 2 0 01-2.83-2.83l.06-.06A1.65 1.65 0 004.68 15a1.65 1.65 0 00-1.51-1H3a2 2 0 010-4h.09A1.65 1.65 0 004.6 9a1.65 1.65 0 00-.33-1.82l-.06-.06a2 2 0 012.83-2.83l.06.06A1.65 1.65 0 009 4.68a1.65 1.65 0 001-1.51V3a2 2 0 014 0v.09a1.65 1.65 0 001 1.51 1.65 1.65 0 001.82-.33l.06-.06a2 2 0 012.83 2.83l-.06.06a1.65 1.65 0 00-.33 1.82V9c.26.604.852.997 1.51 1H21a2 2 0 010 4h-.09a1.65 1.65 0 00-1.51 1z",
    updates: "M4 4v5h5M20 20v-5h-5M5.64 17.36A9 9 0 0020.49 15M3.51 9A9 9 0 0118.36 6.64",
    phone: "M22 16.92v3a2 2 0 01-2.18 2 19.79 19.79 0 01-8.63-3.07 19.5 19.5 0 01-6-6 19.79 19.79 0 01-3.07-8.67A2 2 0 014.11 2h3a2 2 0 012 1.72 12.84 12.84 0 00.7 2.81 2 2 0 01-.45 2.11L8.09 9.91a16 16 0 006 6l1.27-1.27a2 2 0 012.11-.45 12.84 12.84 0 002.81.7A2 2 0 0122 16.92z",
    logout: "M9 21H5a2 2 0 01-2-2V5a2 2 0 012-2h4M16 17l5-5-5-5M21 12H9",
    user: "M20 21v-2a4 4 0 00-4-4H8a4 4 0 00-4 4v2M12 11a4 4 0 100-8 4 4 0 000 8z",
    globe: "M12 2a10 10 0 100 20 10 10 0 000-20zM2 12h20M12 2a15.3 15.3 0 014 10 15.3 15.3 0 01-4 10 15.3 15.3 0 01-4-10 15.3 15.3 0 014-10z",
    sliders: "M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6",
    activity: "M22 12h-4l-3 9L9 3l-3 9H2",
    waitlist: "M9 5H7a2 2 0 00-2 2v12a2 2 0 002 2h10a2 2 0 002-2V7a2 2 0 00-2-2h-2M9 5h6v3H9V5zM9 12h6M9 16h4",
    arrowDown: "M12 5v14M19 12l-7 7-7-7",
    arrowUp: "M12 19V5M5 12l7-7 7 7",
    arrowsUpDown: "M7 15l5 5 5-5M7 9l5-5 5 5",
    columns: "M12 3v18M4 5h16a1 1 0 011 1v12a1 1 0 01-1 1H4a1 1 0 01-1-1V6a1 1 0 011-1z",
    edit: "M11 4H4a2 2 0 00-2 2v14a2 2 0 002 2h14a2 2 0 002-2v-7M18.5 2.5a2.121 2.121 0 013 3L12 15l-4 1 1-4 9.5-9.5z",
    retry: "M1 4v6h6M3.51 15a9 9 0 102.13-9.36L1 10",
    alert: "M10.29 3.86L1.82 18a2 2 0 001.71 3h16.94a2 2 0 001.71-3L13.71 3.86a2 2 0 00-3.42 0zM12 9v4M12 17h.01",
    image: "M4 5h16a1 1 0 011 1v12a1 1 0 01-1 1H4a1 1 0 01-1-1V6a1 1 0 011-1zM4 16l4.5-4.5 3.5 3.5 2.5-2.5L20 18",
    paperclip: "M21.44 11.05l-9.19 9.19a6 6 0 01-8.49-8.49l9.19-9.19a4 4 0 015.66 5.66l-9.2 9.19a2 2 0 01-2.83-2.83l8.49-8.48",
    video: "M23 7l-7 5 7 5V7zM14 5H3a2 2 0 00-2 2v10a2 2 0 002 2h11a2 2 0 002-2V7a2 2 0 00-2-2z",
    play: "M8 5l11 7-11 7z",
    download: "M21 15v4a2 2 0 01-2 2H5a2 2 0 01-2-2v-4M7 10l5 5 5-5M12 15V3",
    clock: "M12 6v6l4 2M12 2a10 10 0 100 20 10 10 0 000-20z",
    clients: "M17 21v-2a4 4 0 00-4-4H5a4 4 0 00-4 4v2M9 11a4 4 0 100-8 4 4 0 000 8zM23 21v-2a4 4 0 00-3-3.87M16 3.13a4 4 0 010 7.75",
    building: "M6 22V4a2 2 0 012-2h8a2 2 0 012 2v18M6 12H4a2 2 0 00-2 2v6a2 2 0 002 2h2M18 9h2a2 2 0 012 2v9a2 2 0 01-2 2h-2M10 6h4M10 10h4M10 14h4M10 18h4",
    inbox: "M22 12h-6l-2 3h-4l-2-3H2M5.45 5.11L2 12v6a2 2 0 002 2h16a2 2 0 002-2v-6l-3.45-6.89A2 2 0 0016.76 4H7.24a2 2 0 00-1.79 1.11z",
    sun: "M12 4V2M12 22v-2M4.93 4.93L3.51 3.51M20.49 20.49l-1.42-1.42M4 12H2M22 12h-2M4.93 19.07l-1.42 1.42M20.49 3.51l-1.42 1.42M12 17a5 5 0 100-10 5 5 0 000 10z",
    moon: "M21 12.79A9 9 0 1111.21 3 7 7 0 0021 12.79z",
    sparkles: "M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9L12 3z",
  };

  function iconSvg(name, className, flipRtl) {
    const cls = (className || "m-icon") + (flipRtl ? " m-icon-flip-rtl" : "");
    const d = ICON_PATHS[name] || ICON_PATHS.more;
    return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" class="' + cls + '"><path d="' + d + '"/></svg>';
  }

  function esc(str) {
    return String(str == null ? "" : str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  /* --------------------------------------------------------------------------
     2. COREBRAIN NEURAL-NODE SVG ENGINE (Extracted from corebrain.js)
     -------------------------------------------------------------------------- */
  const CB_BLUEPRINT = {
    regions: {
      frontal: {
        nodes: [[142, 30, 0], [178, 38, 0], [206, 64, 0], [210, 96, 0], [186, 118, 0], [150, 108, 0], [146, 72, 0], [176, 76, 1]],
        facets: [[0, 1, 7], [1, 2, 7], [2, 3, 7], [3, 4, 7], [4, 5, 7], [5, 6, 7], [6, 0, 7]],
        edges: [[0, 1, 0], [1, 2, 0], [2, 3, 0], [3, 4, 0], [4, 5, 0], [5, 6, 0], [6, 0, 0], [0, 7, 1], [1, 7, 0], [2, 7, 1], [3, 7, 0], [4, 7, 1], [5, 7, 0], [6, 7, 1]],
      },
      parietal: {
        nodes: [[84, 34, 0], [114, 24, 0], [140, 30, 0], [142, 70, 0], [112, 82, 0], [82, 72, 0], [112, 54, 1]],
        facets: [[0, 1, 6], [1, 2, 6], [2, 3, 6], [3, 4, 6], [4, 5, 6], [5, 0, 6]],
        edges: [[0, 1, 0], [1, 2, 0], [2, 3, 0], [3, 4, 0], [4, 5, 0], [5, 0, 0], [0, 6, 1], [1, 6, 0], [2, 6, 1], [3, 6, 0], [4, 6, 1], [5, 6, 0]],
      },
      occipital: {
        nodes: [[52, 54, 0], [80, 36, 0], [78, 74, 0], [72, 112, 0], [40, 108, 0], [32, 80, 0], [58, 82, 1]],
        facets: [[0, 1, 6], [1, 2, 6], [2, 3, 6], [3, 4, 6], [4, 5, 6], [5, 0, 6]],
        edges: [[0, 1, 0], [1, 2, 0], [2, 3, 0], [3, 4, 0], [4, 5, 0], [5, 0, 0], [0, 6, 1], [1, 6, 0], [2, 6, 1], [3, 6, 0], [4, 6, 1], [5, 6, 0]],
      },
      temporal: {
        nodes: [[82, 78, 0], [114, 86, 0], [146, 112, 0], [136, 134, 0], [98, 132, 0], [76, 114, 0], [112, 110, 1]],
        facets: [[0, 1, 6], [1, 2, 6], [2, 3, 6], [3, 4, 6], [4, 5, 6], [5, 0, 6]],
        edges: [[0, 1, 0], [1, 2, 0], [2, 3, 0], [3, 4, 0], [4, 5, 0], [5, 0, 0], [0, 6, 1], [1, 6, 0], [2, 6, 1], [3, 6, 0], [4, 6, 1], [5, 6, 0]],
      },
      cerebellum: {
        nodes: [[46, 116, 0], [76, 118, 0], [90, 138, 0], [74, 156, 0], [46, 148, 0], [66, 136, 1]],
        facets: [[0, 1, 5], [1, 2, 5], [2, 3, 5], [3, 4, 5], [4, 0, 5]],
        edges: [[0, 1, 0], [1, 2, 0], [2, 3, 0], [3, 4, 0], [4, 0, 0], [0, 5, 1], [1, 5, 0], [2, 5, 1], [3, 5, 0], [4, 5, 1]],
      },
      stem: {
        nodes: [[98, 138, 0], [122, 138, 0], [116, 164, 1], [108, 186, 0], [92, 184, 0], [96, 160, 0]],
        facets: [[0, 1, 2, 5], [5, 2, 3, 4]],
        edges: [[0, 1, 0], [1, 2, 0], [2, 3, 0], [3, 4, 0], [4, 5, 0], [5, 0, 0], [5, 2, 0], [0, 2, 1], [5, 3, 1]],
      },
    },
    bridges: [
      ["frontal", [146, 72], "parietal", [142, 70]],
      ["frontal", [150, 108], "temporal", [146, 112]],
      ["parietal", [82, 72], "occipital", [78, 74]],
      ["parietal", [112, 82], "temporal", [114, 86]],
      ["temporal", [76, 114], "occipital", [72, 112]],
      ["occipital", [58, 82], "cerebellum", [66, 136]],
      ["temporal", [98, 132], "cerebellum", [90, 138]],
      ["temporal", [112, 110], "stem", [110, 138]],
      ["cerebellum", [74, 156], "stem", [96, 160]],
    ],
  };

  function buildCoreBrainSvg() {
    const NS = "http://www.w3.org/2000/svg";
    const mk = (tag, attrs) => {
      const el = document.createElementNS(NS, tag);
      for (const k in attrs) el.setAttribute(k, String(attrs[k]));
      return el;
    };
    const svg = mk("svg", { viewBox: "0 0 240 200", class: "cb-svg", role: "img", "aria-label": "CoreBrain" });
    const bridgesLayer = mk("g", { class: "cb-bridges-layer" });
    CB_BLUEPRINT.bridges.forEach(([from, p1, to, p2]) => {
      const g = mk("g", { class: "cb-bridge", "data-bridge": from + "-" + to });
      const d = "M " + p1[0] + " " + p1[1] + " L " + p2[0] + " " + p2[1];
      g.appendChild(mk("path", { class: "cb-bridge-line", d }));
      g.appendChild(mk("path", { class: "cb-bridge-pulse", d }));
      bridgesLayer.appendChild(g);
    });
    svg.appendChild(bridgesLayer);
    Object.keys(CB_BLUEPRINT.regions).forEach((key) => {
      const reg = CB_BLUEPRINT.regions[key];
      const g = mk("g", { class: "cb-region", "data-region": key });
      reg.facets.forEach((idxs) => {
        const pts = idxs.map((i) => reg.nodes[i][0] + "," + reg.nodes[i][1]).join(" ");
        g.appendChild(mk("polygon", { class: "cb-facet", points: pts }));
      });
      reg.edges.forEach(([i, j, sec]) => {
        const a = reg.nodes[i];
        const b = reg.nodes[j];
        g.appendChild(mk("line", { class: sec ? "cb-edge cb-edge-secondary" : "cb-edge", x1: a[0], y1: a[1], x2: b[0], y2: b[1] }));
      });
      reg.nodes.forEach(([x, y, hub]) => {
        g.appendChild(mk("circle", { class: hub ? "cb-node cb-node-hub" : "cb-node cb-node-sat", cx: x, cy: y, r: hub ? 3.2 : 2.1 }));
      });
      svg.appendChild(g);
    });
    return svg;
  }

  function pulseCoreBrain(targetSvg, region, stateClass) {
    if (!targetSvg) return;
    const cls = stateClass || "is-active";
    targetSvg.querySelectorAll(".cb-region").forEach((r) => {
      r.classList.remove("is-active", "is-done", "is-error", "is-reconnecting", "is-offline");
    });
    const regions = region === "all"
      ? Array.from(targetSvg.querySelectorAll(".cb-region"))
      : Array.from(targetSvg.querySelectorAll('.cb-region[data-region="' + region + '"]'));
    regions.forEach((r) => r.classList.add(cls));
    targetSvg.querySelectorAll(".cb-bridge").forEach((b, i) => {
      const match = region === "all" || (b.dataset.bridge || "").includes(region);
      if (match) {
        b.classList.remove("pulse-forward", "pulse-reverse");
        void b.offsetWidth;
        b.classList.add(i % 2 === 0 ? "pulse-forward" : "pulse-reverse");
      }
    });
  }

  function mountAllCoreBrains() {
    document.querySelectorAll("[data-corebrain-mount]").forEach((host) => {
      if (host.querySelector(".cb-svg")) return;
      const svg = buildCoreBrainSvg();
      host.appendChild(svg);
      const initial = host.dataset.cbInitial;
      if (initial) pulseCoreBrain(svg, initial, host.dataset.cbState || "is-active");
    });
  }

  /* --------------------------------------------------------------------------
     3. MONOTONE-CUBIC SVG TIMELINE CHART (Ported from AgentTimelineChart.js)
     -------------------------------------------------------------------------- */
  function monotoneCubicPath(points, yBase) {
    if (!points.length) return "";
    const fmt = (n) => Number(n.toFixed(2));
    if (points.length === 1) return "M" + fmt(points[0].x) + "," + fmt(points[0].y);
    const n = points.length;
    const dx = [], dy = [], slopes = [];
    for (let i = 0; i < n - 1; i++) {
      dx[i] = Math.max(1e-6, points[i + 1].x - points[i].x);
      dy[i] = points[i + 1].y - points[i].y;
      slopes[i] = dy[i] / dx[i];
    }
    const m = new Array(n);
    m[0] = slopes[0];
    m[n - 1] = slopes[n - 2];
    for (let i = 1; i < n - 1; i++) {
      m[i] = slopes[i - 1] * slopes[i] <= 0 ? 0 : (slopes[i - 1] + slopes[i]) / 2;
    }
    for (let i = 0; i < n - 1; i++) {
      if (Math.abs(slopes[i]) < 1e-9) { m[i] = 0; m[i + 1] = 0; }
      else {
        const a = m[i] / slopes[i], b = m[i + 1] / slopes[i], sq = a * a + b * b;
        if (sq > 9) { const t = 3 / Math.sqrt(sq); m[i] = t * a * slopes[i]; m[i + 1] = t * b * slopes[i]; }
      }
    }
    let d = "M" + fmt(points[0].x) + "," + fmt(points[0].y);
    for (let i = 0; i < n - 1; i++) {
      const h = dx[i] / 3;
      const x1 = points[i].x + h;
      let y1 = points[i].y + h * m[i];
      const x2 = points[i + 1].x - h;
      let y2 = points[i + 1].y - h * m[i + 1];
      if (yBase != null) { y1 = Math.min(yBase, y1); y2 = Math.min(yBase, y2); }
      d += " C" + fmt(x1) + "," + fmt(y1) + " " + fmt(x2) + "," + fmt(y2) + " " + fmt(points[i + 1].x) + "," + fmt(points[i + 1].y);
    }
    return d;
  }

  const CHART_DATASETS = {
    today: {
      labels: ["09:00", "10:00", "11:00", "12:00", "13:00", "14:00", "15:00", "16:00", "17:00", "18:00", "19:00", "20:00"],
      incoming: [8, 14, 22, 19, 31, 28, 36, 42, 34, 29, 24, 18],
      replies: [7, 13, 21, 18, 29, 27, 34, 39, 33, 28, 23, 17],
      campaign: [0, 4, 8, 5, 11, 9, 14, 16, 12, 8, 6, 3],
    },
    week: {
      labels: ["Sat", "Sun", "Mon", "Tue", "Wed", "Thu", "Fri"],
      incoming: [148, 210, 264, 238, 312, 296, 184],
      replies: [139, 198, 251, 226, 298, 284, 176],
      campaign: [34, 52, 74, 61, 88, 79, 42],
    },
    month: {
      labels: ["Nov 4", "Nov 7", "Nov 10", "Nov 13", "Nov 16", "Nov 19", "Nov 22", "Nov 25", "Nov 28", "Dec 1", "Dec 3"],
      incoming: [182, 246, 228, 294, 342, 315, 388, 362, 418, 445, 398],
      replies: [168, 231, 219, 281, 329, 304, 372, 349, 404, 431, 386],
      campaign: [42, 68, 54, 82, 112, 94, 128, 108, 142, 156, 124],
    },
    quarter: {
      labels: ["Sep W1", "Sep W3", "Oct W1", "Oct W3", "Nov W1", "Nov W3", "Dec W1"],
      incoming: [720, 860, 940, 1120, 1290, 1460, 1580],
      replies: [665, 812, 895, 1072, 1244, 1408, 1528],
      campaign: [180, 240, 290, 360, 410, 485, 530],
    },
  };

  function renderTimelineChart(container, rangeKey) {
    if (!container) return;
    const ds = CHART_DATASETS[rangeKey] || CHART_DATASETS.month;
    const W = 720, H = 224, padL = 42, padR = 16, padT = 16, padB = 30;
    const plotW = W - padL - padR;
    const plotH = H - padT - padB;
    const yBase = padT + plotH;
    const maxV = Math.max(10, ...ds.incoming, ...ds.replies) * 1.12;
    const n = ds.labels.length;
    const xAt = (i) => padL + (n === 1 ? plotW / 2 : (i / (n - 1)) * plotW);
    const yAt = (v) => padT + plotH - (v / maxV) * plotH;

    const ptsIn = ds.incoming.map((v, i) => ({ x: xAt(i), y: yAt(v), v }));
    const ptsRep = ds.replies.map((v, i) => ({ x: xAt(i), y: yAt(v), v }));
    const ptsCamp = ds.campaign.map((v, i) => ({ x: xAt(i), y: yAt(v), v }));

    const dIn = monotoneCubicPath(ptsIn, yBase);
    const dRep = monotoneCubicPath(ptsRep, yBase);
    const dCamp = monotoneCubicPath(ptsCamp, yBase);
    const areaRep = dRep + " L" + ptsRep[n - 1].x.toFixed(2) + "," + yBase + " L" + ptsRep[0].x.toFixed(2) + "," + yBase + " Z";

    const sum = (arr) => arr.reduce((a, b) => a + b, 0).toLocaleString("en-US");
    const ticks = [0, 0.25, 0.5, 0.75, 1].map((f) => ({ y: yBase - f * plotH, lbl: Math.round(f * maxV) }));
    const uid = "agGrad-" + Math.random().toString(36).slice(2, 7);

    container.innerHTML =
      '<div class="ag-chart-wrap">' +
        '<div class="ag-chart-legend">' +
          '<span class="ag-legend-item"><i class="ag-legend-dot is-incoming"></i><span data-i18n="incoming_msgs">Incoming</span> <b class="ag-legend-total">' + sum(ds.incoming) + '</b></span>' +
          '<span class="ag-legend-item"><i class="ag-legend-dot is-replies"></i><span data-i18n="replies_sent">Replies</span> <b class="ag-legend-total">' + sum(ds.replies) + '</b></span>' +
          '<span class="ag-legend-item"><i class="ag-legend-dot is-campaign"></i><span data-i18n="campaign_leads">Campaign</span> <b class="ag-legend-total">' + sum(ds.campaign) + '</b></span>' +
        '</div>' +
        '<div class="ag-chart-canvas is-range-fade" dir="ltr">' +
          '<svg class="ag-chart-svg" viewBox="0 0 ' + W + ' ' + H + '" preserveAspectRatio="xMidYMid meet">' +
            '<defs>' +
              '<linearGradient id="' + uid + '" x1="0" y1="0" x2="0" y2="1">' +
                '<stop offset="0%" stop-color="var(--agent-chart-replies)" stop-opacity="0.22"/>' +
                '<stop offset="100%" stop-color="var(--agent-chart-replies)" stop-opacity="0.01"/>' +
              '</linearGradient>' +
            '</defs>' +
            ticks.map((tk, i) =>
              '<line class="' + (i === 0 ? "ag-grid-base" : "ag-grid-line") + '" x1="' + padL + '" y1="' + tk.y.toFixed(1) + '" x2="' + (W - padR) + '" y2="' + tk.y.toFixed(1) + '"/>' +
              '<text class="ag-axis-lbl" x="' + (padL - 8) + '" y="' + (tk.y + 3.5).toFixed(1) + '" text-anchor="end">' + tk.lbl + '</text>'
            ).join("") +
            ds.labels.map((lb, i) => {
              if (n > 8 && i % 2 === 1 && i !== n - 1) return "";
              return '<text class="ag-axis-lbl" x="' + xAt(i).toFixed(1) + '" y="' + (H - 8) + '" text-anchor="middle">' + esc(lb) + '</text>';
            }).join("") +
            '<path d="' + areaRep + '" fill="url(#' + uid + ')"/>' +
            '<path class="ag-line is-draw-anim is-drawing" d="' + dCamp + '" fill="none" stroke="var(--agent-chart-campaign)" stroke-width="1.6" stroke-dasharray="4 3" stroke-linecap="round"/>' +
            '<path class="ag-line is-draw-anim is-drawing" d="' + dIn + '" fill="none" stroke="var(--agent-chart-incoming)" stroke-width="2" stroke-linecap="round"/>' +
            '<path class="ag-line is-draw-anim is-drawing" d="' + dRep + '" fill="none" stroke="var(--agent-chart-replies)" stroke-width="2.4" stroke-linecap="round"/>' +
            '<line class="ag-cursor-line" hidden x1="0" y1="' + padT + '" x2="0" y2="' + yBase + '"/>' +
            '<circle class="ag-cursor-dot ag-dot-in" hidden r="4.5" fill="var(--agent-chart-incoming)"/>' +
            '<circle class="ag-cursor-dot ag-dot-rep" hidden r="5" fill="var(--agent-chart-replies)"/>' +
            '<circle class="ag-cursor-dot ag-dot-camp" hidden r="4" fill="var(--agent-chart-campaign)"/>' +
            '<rect class="ag-hit-layer" x="' + padL + '" y="' + padT + '" width="' + plotW + '" height="' + plotH + '" fill="transparent" style="cursor:crosshair"/>' +
          '</svg>' +
          '<div class="ag-chart-tooltip" hidden></div>' +
        '</div>' +
      '</div>';

    const canvas = container.querySelector(".ag-chart-canvas");
    const svg = container.querySelector(".ag-chart-svg");
    const hit = container.querySelector(".ag-hit-layer");
    const cLine = container.querySelector(".ag-cursor-line");
    const dInEl = container.querySelector(".ag-dot-in");
    const dRepEl = container.querySelector(".ag-dot-rep");
    const dCampEl = container.querySelector(".ag-dot-camp");
    const tip = container.querySelector(".ag-chart-tooltip");

    if (hit && svg && tip) {
      const showAt = (clientX) => {
        const rect = svg.getBoundingClientRect();
        const svgX = ((clientX - rect.left) / rect.width) * W;
        const frac = Math.max(0, Math.min(1, (svgX - padL) / plotW));
        const idx = Math.round(frac * (n - 1));
        const px = ptsIn[idx].x;
        cLine.setAttribute("x1", px); cLine.setAttribute("x2", px); cLine.hidden = false;
        dInEl.setAttribute("cx", px); dInEl.setAttribute("cy", ptsIn[idx].y); dInEl.hidden = false;
        dRepEl.setAttribute("cx", px); dRepEl.setAttribute("cy", ptsRep[idx].y); dRepEl.hidden = false;
        dCampEl.setAttribute("cx", px); dCampEl.setAttribute("cy", ptsCamp[idx].y); dCampEl.hidden = false;
        const pct = ((px / W) * 100).toFixed(1) + "%";
        tip.style.setProperty("--tip-x", pct);
        tip.classList.toggle("is-flip", idx > n * 0.6);
        tip.innerHTML =
          '<div class="ag-tip-time">' + esc(ds.labels[idx]) + '</div>' +
          '<div class="ag-tip-row"><i class="ag-legend-dot is-incoming"></i><span>Incoming</span><b>' + ds.incoming[idx] + '</b></div>' +
          '<div class="ag-tip-row"><i class="ag-legend-dot is-replies"></i><span>Replies</span><b>' + ds.replies[idx] + '</b></div>' +
          '<div class="ag-tip-row"><i class="ag-legend-dot is-campaign"></i><span>Campaign</span><b>' + ds.campaign[idx] + '</b></div>';
        tip.hidden = false;
      };
      hit.addEventListener("pointermove", (e) => showAt(e.clientX));
      hit.addEventListener("pointerleave", () => {
        cLine.hidden = dInEl.hidden = dRepEl.hidden = dCampEl.hidden = tip.hidden = true;
      });
    }
    applyTranslations(container);
  }

  /* --------------------------------------------------------------------------
     4. BILINGUAL DICTIONARY (EN <-> AR RTL)
     -------------------------------------------------------------------------- */
  const I18N = {
    en: {
      app_name: "Basit CRM",
      main: "Main",
      administration: "Administration",
      home: "Home",
      agents: "Agents",
      hq_inventory: "HQ Inventory",
      inventories: "Inventories",
      whatsapp: "WhatsApp",
      clients: "Clients",
      accounts: "Accounts",
      audit_log: "Audit log",
      settings: "Settings",
      about: "About",
      login: "Sign in",
      support: "Support",
      demo: "Demo",
      quick_search: "Quick search… (⌘K)",
      notifications: "Notifications",
      mark_all_read: "Mark all read",
      unread_messages: "Unread Messages",
      unread_agent_msgs: "Unread messages from Agents",
      hq_updates: "Updates from the HQ inventory",
      hq_updates_sub: "4 listings published today · 2 price updates",
      properties_available: "Properties available",
      quick_shortcuts: "Quick Shortcuts",
      open_page: "Open page",
      shortcut_workspace: "Shared inventory table, pricing, and publishing",
      shortcut_inventories: "Custom property collections and linked agent lists",
      shortcut_whatsapp: "Client threads, suggested replies, and property links",
      shortcut_clients: "Client ownership, viewings, inquiries, notes, and conflicts",
      shortcut_agents: "Agent response latency, message volume, and property inquiry performance",
      unread_label: "Unread",
      live_label: "Live",
      median_latency: "Median latency",
      best_agent: "Best agent",
      response_rate: "Response rate",
      incoming_msgs: "Incoming",
      replies_sent: "Replies",
      campaign_leads: "Campaign",
      today: "Today",
      last_7d: "7 days",
      last_30d: "30 days",
      quarter: "Quarter",
      add_property: "Add property",
      export_excel: "Export Excel",
      all_statuses: "All statuses",
      published: "Published",
      draft: "Draft",
      unpublished: "Unpublished",
      incomplete: "Incomplete",
      available: "Available",
      reserved: "Reserved",
      sold: "Sold",
      rented: "Rented",
      search_properties: "Search by code, compound, district, or price…",
      ai_suggestion_title: "AI Suggested Reply",
      approve_send: "Approve & Send",
      dismiss: "Dismiss",
      matched_properties: "Matched Properties",
      type_message: "Type a message…",
      send: "Send",
      conflicts_title: "Active Client Conflicts",
      resolve: "Resolve",
      upcoming_viewings: "Upcoming Viewings",
      schedule_viewing: "Schedule viewing",
      appearance: "Appearance",
      theme_hint: "Choose dark, light, or match your device appearance.",
      theme_system: "System",
      theme_light: "Light",
      theme_dark: "Dark",
      language: "Language",
      language_hint: "Choose your preferred language for this account.",
      whatsapp_line_setup: "WhatsApp line setup",
      whatsapp_line_notice: "The owner and each agent can connect their own WhatsApp number to Meta's WhatsApp Business Platform.",
      connected: "Connected",
      sign_in_btn: "Sign in",
      username: "Username",
      password: "Password",
      about_title: "About Basit CRM",
      about_pos: "Simple, fast business software built for local teams—no bloated menus, no learning curve",
      our_mission: "Our mission",
      about_story: "Basit CRM helps local real-estate teams manage properties, client follow-ups, and conversations in one straightforward workspace. We focus on the daily essentials so teams can get started quickly and spend less time navigating software.",
      studio_hide: "Hide bar (H)",
      elements_title: "Basit CRM — Elements & Component Kit",
      elements_sub: "Isolated real CRM components, icons, tokens, and widgets ready for motion graphics, thumbnails, and demos.",
    },
    ar: {
      app_name: "بسيط CRM",
      main: "القائمة الرئيسية",
      administration: "الإدارة",
      home: "الرئيسية",
      agents: "الوكلاء",
      hq_inventory: "مخزون المقر",
      inventories: "المخازن",
      whatsapp: "واتساب",
      clients: "العملاء",
      accounts: "الحسابات",
      audit_log: "سجل المراجعة",
      settings: "الإعدادات",
      about: "حول التطبيق",
      login: "تسجيل الدخول",
      support: "الدعم الفني",
      demo: "تجريبي",
      quick_search: "بحث سريع... (⌘K)",
      notifications: "الإشعارات",
      mark_all_read: "تحديد الكل كمقروء",
      unread_messages: "رسائل غير مقروءة",
      unread_agent_msgs: "رسائل غير مقروءة من الوكلاء",
      hq_updates: "تحديثات مخزون المقر",
      hq_updates_sub: "4 وحدات نُشرت اليوم · تحديثان للأسعار",
      properties_available: "العقارات المتاحة",
      quick_shortcuts: "اختصارات سريعة",
      open_page: "فتح الصفحة",
      shortcut_workspace: "جدول المخزون المشترك والأسعار والنشر",
      shortcut_inventories: "مجموعات العقارات المخصصة وقوائم الوكلاء",
      shortcut_whatsapp: "محادثات العملاء والردود المقترحة وروابط العقارات",
      shortcut_clients: "ملكية العملاء والمعاينات والاستفسارات والتعارضات",
      shortcut_agents: "سرعة استجابة الوكلاء وحجم الرسائل وأداء الاستفسارات",
      unread_label: "غير مقروء",
      live_label: "مباشر",
      median_latency: "متوسط سرعة الرد",
      best_agent: "أفضل وكيل",
      response_rate: "معدل الاستجابة",
      incoming_msgs: "الواردة",
      replies_sent: "الردود",
      campaign_leads: "الحملات",
      today: "اليوم",
      last_7d: "7 أيام",
      last_30d: "30 يوم",
      quarter: "ربع سنة",
      add_property: "إضافة عقار",
      export_excel: "تصدير إكسل",
      all_statuses: "كل الحالات",
      published: "منشور",
      draft: "مسودة",
      unpublished: "غير منشور",
      incomplete: "غير مكتمل",
      available: "متاح",
      reserved: "محجوز",
      sold: "مباع",
      rented: "مؤجر",
      search_properties: "ابحث بالكود أو الكمبوند أو المنطقة أو السعر…",
      ai_suggestion_title: "رد مقترح بالذكاء الاصطناعي",
      approve_send: "اعتماد وإرسال",
      dismiss: "تجاهل",
      matched_properties: "عقارات مطابقة",
      type_message: "اكتب رسالة…",
      send: "إرسال",
      conflicts_title: "تعارضات العملاء النشطة",
      resolve: "حل التعارض",
      upcoming_viewings: "المعاينات القادمة",
      schedule_viewing: "حجز معاينة",
      appearance: "المظهر",
      theme_hint: "اختر الداكن أو الفاتح أو مطابقة مظهر جهازك.",
      theme_system: "النظام",
      theme_light: "فاتح",
      theme_dark: "داكن",
      language: "اللغة",
      language_hint: "اختر اللغة المفضلة لواجهة هذا الحساب.",
      whatsapp_line_setup: "إعداد خط واتساب",
      whatsapp_line_notice: "يمكن للمالك ولكل وكيل ربط رقم واتساب الخاص به بمنصة واتساب للأعمال من Meta.",
      connected: "متصل",
      sign_in_btn: "تسجيل الدخول",
      username: "اسم المستخدم",
      password: "كلمة المرور",
      about_title: "حول بسيط CRM",
      about_pos: "برنامج أعمال بسيط وسريع للفرق المحلية — بدون قوائم معقدة أو منحنى تعلّم طويل",
      our_mission: "مهمتنا",
      about_story: "يساعد بسيط CRM فرق العقارات المحلية على إدارة العقارات ومتابعة العملاء والمحادثات في مساحة عمل واحدة واضحة وسريعة.",
      studio_hide: "إخفاء الشريط (H)",
      elements_title: "بسيط CRM — مكتبة العناصر والمكوّنات",
      elements_sub: "جميع مكوّنات وعناصر وأيقونات النظام معزولة وجاهزة للموشن جرافيك والصور المصغرة والعروض التوضيحية.",
    },
  };

  const state = {
    theme: document.documentElement.dataset.theme || "dark",
    lang: document.documentElement.lang === "ar" ? "ar" : "en",
    route: "home",
    viewport: "desktop",
    activeConv: "conv-1",
    studioHidden: false,
    tourTimer: null,
  };

  function tr(key) {
    return (I18N[state.lang] && I18N[state.lang][key]) || (I18N.en && I18N.en[key]) || key;
  }

  function applyTranslations(scope) {
    const root = scope || document;
    root.querySelectorAll("[data-i18n]").forEach((el) => {
      const k = el.getAttribute("data-i18n");
      if (k && (I18N[state.lang][k] || I18N.en[k])) {
        el.textContent = tr(k);
      }
    });
    root.querySelectorAll("[data-i18n-placeholder]").forEach((el) => {
      const k = el.getAttribute("data-i18n-placeholder");
      if (k) el.setAttribute("placeholder", tr(k));
    });
  }

  /* --------------------------------------------------------------------------
     5. THEME, LANGUAGE & TOAST HELPERS
     -------------------------------------------------------------------------- */
  function setTheme(next) {
    const t = next === "light" ? "light" : "dark";
    state.theme = t;
    document.documentElement.dataset.theme = t;
    const themeBtn = document.getElementById("top-theme-btn");
    if (themeBtn) themeBtn.innerHTML = iconSvg(t === "dark" ? "sun" : "moon", "");
    document.querySelectorAll("[data-theme-seg]").forEach((seg) => {
      seg.querySelectorAll(".m-segmented-item").forEach((b) => {
        b.classList.toggle("is-active", b.dataset.val === t);
      });
    });
    document.querySelectorAll("[data-studio-theme]").forEach((b) => {
      b.textContent = t === "dark" ? "Dark" : "Light";
    });
  }

  function setLang(next) {
    const l = next === "ar" ? "ar" : "en";
    state.lang = l;
    document.documentElement.lang = l;
    document.documentElement.dir = l === "ar" ? "rtl" : "ltr";
    document.body.classList.toggle("rtl", l === "ar");
    const langBtn = document.getElementById("top-lang-btn");
    if (langBtn) langBtn.textContent = l === "ar" ? "EN" : "عربي";
    const cc = document.getElementById("corechat-root");
    if (cc) cc.classList.toggle("is-rtl", l === "ar");
    document.querySelectorAll("[data-brand-label]").forEach((el) => {
      el.innerHTML = l === "ar"
        ? 'بسيط <bdi class="brand-accent">CRM</bdi>'
        : 'Basit <span class="brand-accent">CRM</span>';
    });
    document.querySelectorAll("[data-lang-seg]").forEach((seg) => {
      seg.querySelectorAll(".m-segmented-item").forEach((b) => {
        b.classList.toggle("is-active", b.dataset.val === l);
      });
    });
    document.querySelectorAll("[data-studio-lang]").forEach((b) => {
      b.textContent = l === "ar" ? "AR · RTL" : "EN · LTR";
    });
    applyTranslations(document);
    updateBreadcrumb(state.route);
  }

  let toastTimer = null;
  function showToast(msg, actionLabel) {
    let el = document.getElementById("toast");
    if (!el) {
      el = document.createElement("div");
      el.id = "toast";
      el.setAttribute("role", "status");
      document.body.appendChild(el);
    }
    el.innerHTML = "<span>" + esc(msg) + "</span>" +
      (actionLabel ? '<button type="button" class="toast-action-btn">' + esc(actionLabel) + "</button>" : "");
    el.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("show"), 3200);
  }

  /* --------------------------------------------------------------------------
     6. CRM DEMO PAGE CONTROLLER (basit-crm-page.html)
     -------------------------------------------------------------------------- */
  const ROUTE_KEYS = {
    home: "home",
    agents: "agents",
    workspace: "hq_inventory",
    inventories: "inventories",
    whatsapp: "whatsapp",
    clients: "clients",
    accounts: "accounts",
    audit: "audit_log",
    settings: "settings",
    about: "about",
    login: "login",
  };

  function updateBreadcrumb(routeId) {
    const titleEl = document.getElementById("title");
    if (!titleEl) return;
    const label = tr(ROUTE_KEYS[routeId] || "home");
    titleEl.innerHTML =
      '<a class="crumb" href="#home" data-route-link="home">' + esc(tr("app_name")) + '</a>' +
      '<span class="sep">/</span>' + esc(label);
    const mh = document.getElementById("m-page-title");
    if (mh) mh.textContent = label;
  }

  function navigateTo(routeId) {
    const target = ROUTE_KEYS[routeId] ? routeId : "home";
    state.route = target;

    const shell = document.getElementById("crm-shell");
    const loginView = document.getElementById("crm-login-screen");
    const isLogin = target === "login";

    if (shell) shell.hidden = isLogin;
    if (loginView) loginView.hidden = !isLogin;

    if (!isLogin) {
      if (shell) shell.classList.toggle("sidebar-fixed", target !== "home");
      const viewHost = document.getElementById("view");
      if (viewHost) {
        viewHost.classList.toggle("wide", target === "whatsapp");
        viewHost.querySelectorAll(".crm-screen").forEach((sec) => {
          const active = sec.dataset.screen === target;
          sec.hidden = !active;
          if (active) {
            sec.classList.remove("view-enter");
            void sec.offsetWidth;
            sec.classList.add("view-enter");
          }
        });
      }
      document.querySelectorAll("[data-nav]").forEach((a) => {
        if (a.dataset.nav === target) a.setAttribute("aria-current", "page");
        else a.removeAttribute("aria-current");
      });
      updateBreadcrumb(target);

      // Pulse CoreBrain lobe matching the page
      const lobeMap = {
        home: "frontal",
        agents: "temporal",
        workspace: "parietal",
        inventories: "parietal",
        whatsapp: "cerebellum",
        clients: "temporal",
        accounts: "stem",
        audit: "stem",
        settings: "frontal",
        about: "occipital",
      };
      const sideBrain = document.querySelector("#corebrain-mount .cb-svg");
      if (sideBrain) {
        pulseCoreBrain(sideBrain, lobeMap[target] || "frontal", "is-active");
        setTimeout(() => pulseCoreBrain(sideBrain, lobeMap[target] || "frontal", "is-done"), 850);
      }

      if (target === "agents") {
        const chartHost = document.getElementById("ag-timeline-chart-host");
        if (chartHost) renderTimelineChart(chartHost, chartHost.dataset.range || "month");
      }
    }

    document.querySelectorAll("[data-studio-route]").forEach((b) => {
      b.classList.toggle("is-active", b.dataset.studioRoute === target);
    });
  }

  /* Demo Property Drawer */
  const DEMO_PROPERTIES = {
    "PROP-1042": {
      code: "PROP-1042",
      title: "Standalone Villa · Mivida New Cairo",
      titleAr: "فيلا مستقلة · ميفيدا التجمع الخامس",
      district: "5th Settlement, New Cairo",
      type: "Standalone Villa",
      area: "365 m² · 420 m² Land",
      rooms: "4 Beds · 5 Baths",
      price: "EGP 28,500,000",
      payment: "Cash / 15% DP · 6 Years",
      status: "published",
      availability: "Available",
      agent: "Salma Hassan (AG-02)",
      notes: "Corner plot facing central park, semi-finished, immediate delivery. Private pool permit approved.",
    },
    "PROP-1038": {
      code: "PROP-1038",
      title: "Garden Duplex · Villette Sodic",
      titleAr: "دوبلكس بحديقة · فيليت سوديك",
      district: "New Cairo",
      type: "Duplex",
      area: "245 m² + 90 m² Garden",
      rooms: "3 Beds · 4 Baths",
      price: "EGP 14,800,000",
      payment: "EGP 3.2M DP · 5 Years",
      status: "published",
      availability: "Available",
      agent: "Omar Tarek (AG-01)",
      notes: "Ultra-super-lux finishing, kitchen cabinets & central A/C included, direct clubhouse view.",
    },
    "PROP-1031": {
      code: "PROP-1031",
      title: "3BR Apartment · Mountain View iCity",
      titleAr: "شقة 3 غرف · ماونتن فيو آي سيتي",
      district: "5th Settlement, New Cairo",
      type: "Apartment",
      area: "175 m²",
      rooms: "3 Beds · 3 Baths",
      price: "EGP 9,450,000",
      payment: "EGP 1.9M DP · 7 Years",
      status: "draft",
      availability: "Reserved",
      agent: "Nour El-Din (AG-03)",
      notes: "Lagoon phase, 2nd floor with elevator, underground parking slot included.",
    },
    "PROP-1027": {
      code: "PROP-1027",
      title: "Seafront Chalet · Marassi Marina",
      titleAr: "شاليه بحري · مراسي مارينا",
      district: "Sidi Abdel Rahman, North Coast",
      type: "Chalet",
      area: "142 m²",
      rooms: "2 Beds · 2 Baths",
      price: "EGP 19,200,000",
      payment: "Cash Only",
      status: "unpublished",
      availability: "Available",
      agent: "Youssef Adel (AG-04)",
      notes: "Fully furnished turn-key, direct marina promenade access, strong summer rental yield.",
    },
    "PROP-1019": {
      code: "PROP-1019",
      title: "Twin House · Allegria Sheikh Zayed",
      titleAr: "توين هاوس · أليجريا الشيخ زايد",
      district: "Sheikh Zayed, Giza",
      type: "Twin House",
      area: "310 m²",
      rooms: "4 Beds · 4 Baths",
      price: "EGP 22,900,000",
      payment: "Negotiable",
      status: "incomplete",
      availability: "Available",
      agent: "Salma Hassan (AG-02)",
      notes: "Missing interior photos and signed owner mandate before publishing to agent inventories.",
    },
    "PROP-1014": {
      code: "PROP-1014",
      title: "Penthouse · Palm Hills Katameya",
      titleAr: "بنتهاوس · بالم هيلز قطامية",
      district: "New Cairo",
      type: "Penthouse",
      area: "220 m² + 75 m² Roof",
      rooms: "3 Beds · 3 Baths",
      price: "EGP 12,600,000",
      payment: "Cash / 20% DP",
      status: "published",
      availability: "Sold",
      agent: "Omar Tarek (AG-01)",
      notes: "Panoramic sunset roof terrace, smart home lighting, ready to move.",
    },
  };

  function openDrawer(title, bodyHtml, footerHtml) {
    closeDrawer();
    const scrim = document.createElement("div");
    scrim.className = "scrim";
    scrim.id = "demo-drawer-scrim";
    scrim.addEventListener("click", closeDrawer);

    const drawer = document.createElement("aside");
    drawer.className = "drawer";
    drawer.id = "demo-drawer";
    drawer.innerHTML =
      '<header><h3>' + esc(title) + '</h3><button type="button" class="btn ghost small" data-close-drawer aria-label="Close">' + iconSvg("close", "m-icon") + '</button></header>' +
      '<div class="body">' + bodyHtml + '</div>' +
      (footerHtml ? '<footer>' + footerHtml + '</footer>' : "");

    drawer.querySelectorAll("[data-close-drawer]").forEach((b) => b.addEventListener("click", closeDrawer));
    document.body.append(scrim, drawer);
  }

  function closeDrawer() {
    document.getElementById("demo-drawer-scrim")?.remove();
    document.getElementById("demo-drawer")?.remove();
  }

  function openPropertyDrawer(code) {
    const p = DEMO_PROPERTIES[code] || DEMO_PROPERTIES["PROP-1042"];
    const title = state.lang === "ar" ? p.titleAr : p.title;
    openDrawer(
      p.code + " · " + title,
      '<div style="display:grid;gap:14px;">' +
        '<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">' +
          '<span class="badge status-' + esc(p.status) + ' with-dot">' + esc(p.status) + '</span>' +
          '<span class="badge available">' + esc(p.availability) + '</span>' +
          '<span class="code muted">' + esc(p.code) + '</span>' +
        '</div>' +
        '<div class="card" style="padding:14px;display:grid;grid-template-columns:1fr 1fr;gap:12px;">' +
          '<div><span class="muted small">Price</span><div style="font-family:var(--mono);font-size:17px;font-weight:600;margin-top:2px;">' + esc(p.price) + '</div></div>' +
          '<div><span class="muted small">Payment Plan</span><div style="font-size:13px;font-weight:500;margin-top:4px;">' + esc(p.payment) + '</div></div>' +
          '<div><span class="muted small">District</span><div style="font-size:13px;margin-top:2px;">' + esc(p.district) + '</div></div>' +
          '<div><span class="muted small">Area & Layout</span><div style="font-size:13px;margin-top:2px;">' + esc(p.area) + ' · ' + esc(p.rooms) + '</div></div>' +
        '</div>' +
        '<div class="field"><label>Assigned Owner / Agent</label><input type="text" value="' + esc(p.agent) + '" readonly></div>' +
        '<div class="field"><label>Property Notes</label><textarea rows="3">' + esc(p.notes) + '</textarea></div>' +
      '</div>',
      '<button type="button" class="btn" data-close-drawer>Close</button>' +
      '<button type="button" class="btn primary" id="demo-forward-wa-btn">Forward to WhatsApp</button>'
    );
    document.getElementById("demo-forward-wa-btn")?.addEventListener("click", () => {
      closeDrawer();
      navigateTo("whatsapp");
      showToast("Prepared " + p.code + " for WhatsApp forwarding.");
    });
  }

  /* Interactive WhatsApp Threads */
  const WA_THREADS = {
    "conv-1": {
      name: "Karim Mansour",
      phone: "+20 100 482 9130",
      initials: "KM",
      agent: "Salma Hassan · AG-02",
      status: "24h window open",
      aiDraft: "أهلاً أستاذ كريم! عندنا فيلا مستقلة في ميفيدا التجمع الخامس (PROP-1042) مساحة 365 م² بسعر 28.5 مليون جنيه جاهزة للاستلام الفوري، وكمان دوبلكس في فيليت سوديك (PROP-1038) بـ 14.8 مليون. تحب نحدد معاينة يوم الخميس الساعة 2 ظهراً؟",
      matches: [
        { code: "PROP-1042", title: "Mivida Villa 365m²", city: "New Cairo", price: "28.5M EGP" },
        { code: "PROP-1038", title: "Villette Duplex 245m²", city: "New Cairo", price: "14.8M EGP" },
      ],
      messages: [
        { dir: "in", text: "مساء الخير، كنت بدور على فيلا أو دوبلكس استلام فوري في التجمع الخامس بميزانية من 15 لـ 30 مليون.", time: "14:12" },
        { dir: "out", ai: true, src: "AI", text: "أهلاً بحضرتك يا أستاذ كريم! متاح عندنا خيارات ممتازة استلام فوري في ميفيدا وسوديك فيليت. هل تفضل تشطيب كامل أم نصف تشطيب؟", time: "14:13" },
        { dir: "in", text: "مش فارق كتير المهم يكون اللوكيشن مميز وقريب من الكلوب هاوس، وابعتلي التفاصيل والأسعار.", time: "14:16" },
        { dir: "out", prop: { code: "PROP-1038", title: "Garden Duplex · Villette Sodic", meta: "245 m² + 90 m² Garden · EGP 14,800,000" }, text: "دي تفاصيل دوبلكس فيليت سوديك استلام فوري وإطلالة مباشرة على الكلوب هاوس.", time: "14:18" },
      ],
    },
    "conv-2": {
      name: "Mona El-Sayed",
      phone: "+20 122 910 3471",
      initials: "ME",
      agent: "Omar Tarek · AG-01",
      status: "24h window open",
      aiDraft: "Hi Ms. Mona! The Mountain View iCity 3BR apartment (PROP-1031) is available with 1.9M EGP down payment over 7 years. Shall I send the floor plan PDF and reserve a viewing slot for tomorrow?",
      matches: [
        { code: "PROP-1031", title: "MV iCity 3BR 175m²", city: "5th Settlement", price: "9.45M EGP" },
      ],
      messages: [
        { dir: "in", text: "Hello, I saw your ad for the 3-bedroom apartment in Mountain View iCity. Is it still available?", time: "13:40" },
        { dir: "out", assisted: true, src: "AI Assisted", text: "Yes Ms. Mona! Unit PROP-1031 (175 m², Lagoon Phase, 2nd floor) is currently available. Would you like the installment breakdown?", time: "13:42" },
        { dir: "in", text: "Yes please! And can we visit tomorrow at 4 PM?", time: "13:45" },
      ],
    },
    "conv-3": {
      name: "Tarek Abdelrahman",
      phone: "+20 111 774 2055",
      initials: "TA",
      agent: "Youssef Adel · AG-04",
      status: "Viewing scheduled",
      aiDraft: "تأكيد معاد المعاينة لشاليه مراسي مارينا (PROP-1027) غداً الساعة 12 ظهراً. سيتواصل معك أ/ يوسف قبل الموعد بساعة.",
      matches: [
        { code: "PROP-1027", title: "Marassi Marina Chalet", city: "North Coast", price: "19.2M EGP" },
      ],
      messages: [
        { dir: "in", text: "ممتاز، نتقابل بكرة الساعة 12 في بوابة مراسي مارينا.", time: "11:20" },
        { dir: "out", text: "تم تأكيد الموعد يا فندم، في انتظار حضرتك غداً.", time: "11:22" },
      ],
    },
  };

  function renderWhatsAppThread(convId) {
    const th = WA_THREADS[convId] || WA_THREADS["conv-1"];
    state.activeConv = convId;
    document.querySelectorAll(".convs .conv").forEach((b) => {
      b.classList.toggle("active", b.dataset.convId === convId);
    });
    const headName = document.getElementById("wa-thread-name");
    const headMeta = document.getElementById("wa-thread-meta");
    const headAv = document.getElementById("wa-thread-av");
    const msgsEl = document.getElementById("wa-msgs-stream");
    const aiBox = document.getElementById("wa-ai-suggestion");
    const aiText = document.getElementById("wa-ai-textarea");
    const aiMatches = document.getElementById("wa-ai-matches");

    if (headName) headName.textContent = th.name;
    if (headMeta) headMeta.textContent = th.phone + " · " + th.agent;
    if (headAv) headAv.textContent = th.initials;
    if (aiBox) aiBox.hidden = false;
    if (aiText) aiText.value = th.aiDraft;
    if (aiMatches) {
      aiMatches.innerHTML = th.matches.map((m) =>
        '<div class="ai-match-card" data-open-prop="' + esc(m.code) + '" style="cursor:pointer;">' +
          '<div class="ai-match-header"><span class="ai-match-title">' + esc(m.title) + '</span><span class="ai-match-price">' + esc(m.price) + '</span></div>' +
          '<div class="ai-match-meta"><span class="code muted">' + esc(m.code) + '</span> · <span class="ai-match-city">' + esc(m.city) + '</span></div>' +
        '</div>'
      ).join("");
      aiMatches.querySelectorAll("[data-open-prop]").forEach((el) => {
        el.addEventListener("click", () => openPropertyDrawer(el.dataset.openProp));
      });
    }
    if (msgsEl) {
      msgsEl.innerHTML = th.messages.map((m) => {
        const cls = ["mm-bubble", "mm-textual", "is-group-first", m.dir === "out" ? "mm-out" : "mm-in"];
        if (m.ai) cls.push("mm-ai");
        if (m.assisted) cls.push("mm-assisted");
        let extra = "";
        if (m.prop) {
          extra = '<div class="mm-property-detail" style="margin-bottom:6px;cursor:pointer;" data-open-prop="' + esc(m.prop.code) + '">' +
            '<div style="width:40px;height:40px;border-radius:6px;background:var(--accent-soft);border:1px solid var(--accent-line);display:grid;place-items:center;color:var(--accent-text);flex:none;">' + iconSvg("building", "m-icon") + '</div>' +
            '<div class="mm-property-detail-copy"><strong style="font-size:12px;">' + esc(m.prop.title) + '</strong><span class="muted">' + esc(m.prop.meta) + '</span></div>' +
          '</div>';
        }
        return '<div class="' + cls.join(" ") + '">' +
          extra +
          '<div class="mm-text" dir="auto">' + esc(m.text) +
            '<span class="mm-meta" style="margin-inline-start:8px;opacity:.75;">' +
              (m.src ? '<span class="mm-src">' + esc(m.src) + '</span> ' : "") +
              esc(m.time) + (m.dir === "out" ? ' <span style="color:var(--accent-text);">✓✓</span>' : "") +
            '</span>' +
          '</div>' +
        '</div>';
      }).join("");
      msgsEl.querySelectorAll("[data-open-prop]").forEach((el) => {
        el.addEventListener("click", () => openPropertyDrawer(el.dataset.openProp));
      });
      msgsEl.scrollTop = msgsEl.scrollHeight;
    }
  }

  function wireCrmPage() {
    // Route links
    document.addEventListener("click", (e) => {
      const link = e.target.closest("[data-route-link], [data-nav], [data-shortcut]");
      if (link) {
        const dest = link.dataset.routeLink || link.dataset.nav || link.dataset.shortcut;
        if (dest && ROUTE_KEYS[dest]) {
          e.preventDefault();
          navigateTo(dest);
        }
      }
      const propRow = e.target.closest("[data-prop-code]");
      if (propRow && !e.target.closest("input[type='checkbox']")) {
        openPropertyDrawer(propRow.dataset.propCode);
      }
    });

    // Topbar theme & language buttons
    document.getElementById("top-theme-btn")?.addEventListener("click", () => {
      setTheme(state.theme === "dark" ? "light" : "dark");
    });
    document.getElementById("top-lang-btn")?.addEventListener("click", () => {
      setLang(state.lang === "ar" ? "en" : "ar");
    });

    // Global Quick Search
    const searchForm = document.getElementById("top-search-form");
    const searchInput = document.getElementById("top-global-search");
    if (searchForm && searchInput) {
      searchForm.addEventListener("submit", (e) => {
        e.preventDefault();
        navigateTo("workspace");
        const hqQ = document.getElementById("hq-search-input");
        if (hqQ) {
          hqQ.value = searchInput.value;
          hqQ.dispatchEvent(new Event("input"));
        }
      });
    }

    // Notifications dropdown
    const bellBtn = document.getElementById("notif-bell-btn");
    const notifDrop = document.getElementById("notif-dropdown");
    const notifBadge = document.getElementById("notif-badge");
    if (bellBtn && notifDrop) {
      bellBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        const isHidden = notifDrop.classList.toggle("hidden");
        bellBtn.setAttribute("aria-expanded", String(!isHidden));
      });
      document.addEventListener("click", (e) => {
        if (!e.target.closest("#notif-wrap")) {
          notifDrop.classList.add("hidden");
          bellBtn.setAttribute("aria-expanded", "false");
        }
      });
      document.getElementById("notif-read-all")?.addEventListener("click", () => {
        notifDrop.querySelectorAll(".notif-item.unread").forEach((n) => n.classList.remove("unread"));
        if (notifBadge) notifBadge.classList.add("hidden");
        showToast("All notifications marked as read.");
      });
    }

    // Agents range pills
    document.querySelectorAll("[data-ag-range]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const range = btn.dataset.agRange;
        btn.parentElement.querySelectorAll("[data-ag-range]").forEach((b) => b.classList.toggle("is-active", b === btn));
        const host = document.getElementById("ag-timeline-chart-host");
        if (host) {
          host.dataset.range = range;
          renderTimelineChart(host, range);
        }
      });
    });

    // HQ Inventory filter + search + checkboxes
    const hqSearch = document.getElementById("hq-search-input");
    const hqStatusBtns = document.querySelectorAll("[data-hq-status]");
    let hqStatus = "all";
    const filterHqRows = () => {
      const q = (hqSearch?.value || "").trim().toLowerCase();
      let visible = 0;
      document.querySelectorAll("#hq-table-body tr").forEach((tr) => {
        const st = tr.dataset.status || "";
        const txt = tr.textContent.toLowerCase();
        const ok = (hqStatus === "all" || st === hqStatus) && (!q || txt.includes(q));
        tr.hidden = !ok;
        if (ok) visible++;
      });
      const countEl = document.getElementById("hq-visible-count");
      if (countEl) countEl.textContent = visible + " listings";
    };
    hqSearch?.addEventListener("input", filterHqRows);
    hqStatusBtns.forEach((b) => {
      b.addEventListener("click", () => {
        hqStatus = b.dataset.hqStatus;
        hqStatusBtns.forEach((x) => x.classList.toggle("primary", x === b));
        filterHqRows();
      });
    });
    document.querySelectorAll("#hq-table-body input[type='checkbox']").forEach((cb) => {
      cb.addEventListener("change", () => {
        cb.closest("tr")?.classList.toggle("is-selected", cb.checked);
      });
    });

    // WhatsApp conversation selector & message composer & AI approve
    document.querySelectorAll(".convs .conv").forEach((btn) => {
      btn.addEventListener("click", () => {
        btn.querySelector(".count")?.remove();
        renderWhatsAppThread(btn.dataset.convId);
      });
    });
    renderWhatsAppThread("conv-1");

    const waSend = (text, opts) => {
      const clean = (text || "").trim();
      if (!clean) return;
      const th = WA_THREADS[state.activeConv];
      if (!th) return;
      const now = new Date();
      const tStr = now.getHours().toString().padStart(2, "0") + ":" + now.getMinutes().toString().padStart(2, "0");
      th.messages.push({ dir: "out", text: clean, time: tStr, ai: !!(opts && opts.ai), assisted: !!(opts && opts.assisted), src: opts && opts.src });
      renderWhatsAppThread(state.activeConv);
    };

    document.getElementById("wa-composer-form")?.addEventListener("submit", (e) => {
      e.preventDefault();
      const inp = document.getElementById("wa-compose-input");
      if (inp && inp.value.trim()) {
        waSend(inp.value);
        inp.value = "";
      }
    });
    document.getElementById("wa-ai-approve")?.addEventListener("click", () => {
      const ta = document.getElementById("wa-ai-textarea");
      if (ta) waSend(ta.value, { assisted: true, src: "AI Approved" });
      const box = document.getElementById("wa-ai-suggestion");
      if (box) box.hidden = true;
      showToast("AI suggestion approved and sent.");
    });
    document.getElementById("wa-ai-dismiss")?.addEventListener("click", () => {
      const box = document.getElementById("wa-ai-suggestion");
      if (box) box.hidden = true;
      showToast("AI suggestion dismissed.");
    });

    // CoreChat Copilot Widget
    const ccLauncher = document.getElementById("corechat-launcher");
    const ccPanel = document.getElementById("corechat-panel");
    const ccClose = document.getElementById("corechat-close-btn");
    const ccForm = document.getElementById("corechat-input-form");
    const ccInput = document.getElementById("corechat-input");
    const ccFeed = document.getElementById("corechat-feed");

    const toggleCoreChat = (force) => {
      if (!ccPanel || !ccLauncher) return;
      const open = force !== undefined ? force : ccPanel.hidden;
      ccPanel.hidden = !open;
      ccPanel.classList.toggle("is-open", open);
      ccLauncher.classList.toggle("is-active", open);
    };
    ccLauncher?.addEventListener("click", () => toggleCoreChat());
    ccClose?.addEventListener("click", () => toggleCoreChat(false));

    const sendCoreChat = (q) => {
      const txt = (q || "").trim();
      if (!txt || !ccFeed) return;
      const uRow = document.createElement("div");
      uRow.className = "corechat-msg is-user";
      uRow.innerHTML = '<div class="corechat-user-bubble">' + esc(txt) + '</div>';
      ccFeed.appendChild(uRow);
      setTimeout(() => {
        const bRow = document.createElement("div");
        bRow.className = "corechat-msg is-bot";
        bRow.innerHTML =
          '<div class="corechat-bot-col">' +
            '<div class="corechat-bot-bubble">Found <strong>2 matching listings</strong> in New Cairo ready for immediate delivery:</div>' +
            '<div class="corechat-cards-list">' +
              '<div class="corechat-card card-property" data-open-cc-prop="PROP-1042" style="cursor:pointer;">' +
                '<div class="corechat-card-head"><div class="corechat-card-title-group"><div class="corechat-card-title">Mivida Standalone Villa</div><div class="corechat-card-location">5th Settlement · 365 m²</div></div><span class="corechat-card-price">28.5M EGP</span></div>' +
                '<div class="corechat-card-actions"><button type="button" class="corechat-card-action btn-primary" data-open-cc-prop="PROP-1042">Inspect unit</button></div>' +
              '</div>' +
            '</div>' +
          '</div>';
        bRow.querySelectorAll("[data-open-cc-prop]").forEach((btn) => {
          btn.addEventListener("click", () => openPropertyDrawer(btn.dataset.openCcProp));
        });
        ccFeed.appendChild(bRow);
        const body = document.getElementById("corechat-body");
        if (body) body.scrollTop = body.scrollHeight;
      }, 280);
    };

    ccForm?.addEventListener("submit", (e) => {
      e.preventDefault();
      if (ccInput && ccInput.value.trim()) {
        sendCoreChat(ccInput.value);
        ccInput.value = "";
      }
    });
    document.querySelectorAll("[data-cc-chip]").forEach((chip) => {
      chip.addEventListener("click", () => sendCoreChat(chip.dataset.ccChip));
    });

    // Viewing Reminder Floating Bubble
    const vBubble = document.getElementById("viewing-bubble");
    const vToggle = document.getElementById("viewing-bubble-toggle");
    const vPanel = document.getElementById("viewing-bubble-panel");
    if (vBubble && vToggle && vPanel) {
      vToggle.addEventListener("click", () => {
        vPanel.hidden = !vPanel.hidden;
      });
    }

    // Settings Segmented Controls
    document.querySelectorAll("[data-theme-seg] .m-segmented-item").forEach((b) => {
      b.addEventListener("click", () => {
        setTheme(b.dataset.val === "light" ? "light" : "dark");
        showToast("Appearance updated.");
      });
    });
    document.querySelectorAll("[data-lang-seg] .m-segmented-item").forEach((b) => {
      b.addEventListener("click", () => {
        setLang(b.dataset.val);
        showToast("Language updated.");
      });
    });

    // Login form submit -> enters Home
    document.getElementById("demo-login-form")?.addEventListener("submit", (e) => {
      e.preventDefault();
      navigateTo("home");
      showToast("Signed in as Seif Mohamed (OWN-01).");
    });

    // Studio Bar controls
    document.querySelectorAll("[data-studio-route]").forEach((b) => {
      b.addEventListener("click", () => navigateTo(b.dataset.studioRoute));
    });
    document.querySelectorAll("[data-studio-theme]").forEach((b) => {
      b.addEventListener("click", () => setTheme(state.theme === "dark" ? "light" : "dark"));
    });
    document.querySelectorAll("[data-studio-lang]").forEach((b) => {
      b.addEventListener("click", () => setLang(state.lang === "ar" ? "en" : "ar"));
    });
    document.querySelectorAll("[data-studio-viewport]").forEach((b) => {
      b.addEventListener("click", () => {
        const order = ["desktop", "tablet", "mobile"];
        const next = order[(order.indexOf(state.viewport) + 1) % order.length];
        state.viewport = next;
        document.body.dataset.demoViewport = next;
        b.textContent = next[0].toUpperCase() + next.slice(1);
      });
    });
    document.querySelectorAll("[data-studio-action]").forEach((b) => {
      b.addEventListener("click", () => {
        const act = b.dataset.studioAction;
        if (act === "corechat") toggleCoreChat();
        else if (act === "drawer") openPropertyDrawer("PROP-1042");
        else if (act === "toast") showToast("Property PROP-1042 published to 6 agent inventories.", "View");
        else if (act === "brain") {
          const svg = document.querySelector("#corebrain-mount .cb-svg");
          pulseCoreBrain(svg, "all", "is-active");
          setTimeout(() => pulseCoreBrain(svg, "all", "is-done"), 1100);
        } else if (act === "hide") toggleStudioBar();
        else if (act === "tour") toggleMotionTour(b);
      });
    });

    const toggleStudioBar = () => {
      state.studioHidden = !state.studioHidden;
      const bar = document.getElementById("demo-studio-bar");
      if (bar) bar.hidden = state.studioHidden;
      if (state.studioHidden) showToast("Studio bar hidden — press H to restore.");
    };

    const toggleMotionTour = (btn) => {
      if (state.tourTimer) {
        clearInterval(state.tourTimer);
        state.tourTimer = null;
        if (btn) btn.classList.remove("is-active");
        showToast("Motion tour paused.");
        return;
      }
      const seq = ["home", "agents", "workspace", "whatsapp", "clients", "inventories", "settings"];
      let idx = Math.max(0, seq.indexOf(state.route));
      if (btn) btn.classList.add("is-active");
      showToast("Auto Motion Tour started (press Space or click Tour to stop).");
      state.tourTimer = setInterval(() => {
        idx = (idx + 1) % seq.length;
        navigateTo(seq[idx]);
      }, 2800);
    };

    // Keyboard shortcuts for clean recording / motion capture
    document.addEventListener("keydown", (e) => {
      if (e.target && /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName)) return;
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        searchInput?.focus();
        return;
      }
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      const k = e.key.toLowerCase();
      const map = { "1": "home", "2": "agents", "3": "workspace", "4": "inventories", "5": "whatsapp", "6": "clients", "7": "accounts", "8": "audit", "9": "settings", "0": "login" };
      if (map[k]) navigateTo(map[k]);
      else if (k === "t") setTheme(state.theme === "dark" ? "light" : "dark");
      else if (k === "l") setLang(state.lang === "ar" ? "en" : "ar");
      else if (k === "h") toggleStudioBar();
      else if (k === "escape") { closeDrawer(); toggleCoreChat(false); }
    });

    // Sync with browser hash navigation too
    window.addEventListener("hashchange", () => {
      const h = (location.hash || "").replace(/^#/, "");
      if (ROUTE_KEYS[h] && h !== state.route) navigateTo(h);
    });

    // Initial render
    const initialHash = (location.hash || "").replace(/^#/, "");
    navigateTo(ROUTE_KEYS[initialHash] ? initialHash : "home");
  }

  /* --------------------------------------------------------------------------
     7. ELEMENTS GALLERY CONTROLLER (basit-crm-elements.html)
     -------------------------------------------------------------------------- */
  function wireElementsGallery() {
    // Render icon grid dynamically from ICON_PATHS so all 46+ real icons are present
    const iconGrid = document.getElementById("el-icons-grid");
    if (iconGrid) {
      iconGrid.innerHTML = Object.keys(ICON_PATHS).map((name) =>
        '<button type="button" class="el-icon-tile" data-copy-icon="' + esc(name) + '" title="Click to copy SVG">' +
          iconSvg(name, "m-icon") +
          '<span class="code">' + esc(name) + '</span>' +
        '</button>'
      ).join("");
      iconGrid.querySelectorAll("[data-copy-icon]").forEach((btn) => {
        btn.addEventListener("click", () => {
          copyToClipboard(iconSvg(btn.dataset.copyIcon, "m-icon"));
          showToast('Copied "' + btn.dataset.copyIcon + '" SVG.');
        });
      });
    }

    // Render live timeline chart inside Elements Gallery
    const elChart = document.getElementById("el-timeline-chart-host");
    if (elChart) renderTimelineChart(elChart, "month");

    // Interactive CoreBrain state buttons in Elements Gallery
    document.querySelectorAll("[data-cb-trigger]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const svg = document.querySelector("#el-corebrain-stage .cb-svg");
        const region = btn.dataset.cbTrigger;
        const st = btn.dataset.cbState || "is-active";
        pulseCoreBrain(svg, region, st);
      });
    });

    // Interactive switches inside Elements Gallery
    document.querySelectorAll(".m-switch-row").forEach((row) => {
      row.addEventListener("click", () => {
        const checked = row.getAttribute("aria-checked") === "true";
        row.setAttribute("aria-checked", String(!checked));
        row.classList.toggle("is-checked", !checked);
      });
    });

    // Interactive segmented controls
    document.querySelectorAll(".m-segmented").forEach((seg) => {
      seg.querySelectorAll(".m-segmented-item").forEach((item) => {
        item.addEventListener("click", () => {
          seg.querySelectorAll(".m-segmented-item").forEach((x) => x.classList.toggle("is-active", x === item));
        });
      });
    });

    // Category filter & search
    const searchEl = document.getElementById("el-search");
    let activeCat = "all";
    const filterCards = () => {
      const q = (searchEl?.value || "").trim().toLowerCase();
      document.querySelectorAll(".el-section").forEach((sec) => {
        const cat = sec.dataset.cat || "";
        const catOk = activeCat === "all" || cat === activeCat;
        let visInSec = 0;
        sec.querySelectorAll(".el-board").forEach((board) => {
          const text = (board.dataset.tags || "") + " " + board.textContent.toLowerCase();
          const ok = catOk && (!q || text.includes(q));
          board.hidden = !ok;
          if (ok) visInSec++;
        });
        sec.hidden = visInSec === 0;
      });
    };
    searchEl?.addEventListener("input", filterCards);
    document.querySelectorAll("[data-el-cat]").forEach((btn) => {
      btn.addEventListener("click", () => {
        activeCat = btn.dataset.elCat;
        document.querySelectorAll("[data-el-cat]").forEach((b) => b.classList.toggle("primary", b === btn));
        filterCards();
      });
    });

    // Canvas backdrop switcher (app | black | white | checker | chroma)
    document.querySelectorAll("[data-el-bg]").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.body.dataset.canvasBg = btn.dataset.elBg;
        document.querySelectorAll("[data-el-bg]").forEach((b) => b.classList.toggle("is-active", b === btn));
      });
    });

    // Scale zoom switcher
    document.querySelectorAll("[data-el-zoom]").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.documentElement.style.setProperty("--el-zoom", btn.dataset.elZoom);
        document.querySelectorAll("[data-el-zoom]").forEach((b) => b.classList.toggle("is-active", b === btn));
      });
    });

    // Theme & Language toggles on Elements page
    document.getElementById("el-theme-btn")?.addEventListener("click", () => {
      setTheme(state.theme === "dark" ? "light" : "dark");
    });
    document.getElementById("el-lang-btn")?.addEventListener("click", () => {
      setLang(state.lang === "ar" ? "en" : "ar");
    });

    // Copy HTML & Solo Stage capture modal for every artboard
    const stageModal = document.getElementById("el-solo-modal");
    const stageBody = document.getElementById("el-solo-canvas");
    const stageTitle = document.getElementById("el-solo-title");

    document.querySelectorAll(".el-board").forEach((board) => {
      const stage = board.querySelector(".el-stage");
      const title = board.querySelector(".el-board-title")?.textContent || "Element";
      board.querySelector("[data-copy-html]")?.addEventListener("click", () => {
        if (stage) {
          copyToClipboard(stage.innerHTML.trim());
          showToast('Copied HTML for "' + title + '".');
        }
      });
      board.querySelector("[data-solo-view]")?.addEventListener("click", () => {
        if (!stageModal || !stageBody || !stage) return;
        stageTitle.textContent = title;
        stageBody.innerHTML = stage.innerHTML;
        stageModal.hidden = false;
      });
    });

    document.getElementById("el-solo-close")?.addEventListener("click", () => {
      if (stageModal) stageModal.hidden = true;
    });
    stageModal?.addEventListener("click", (e) => {
      if (e.target === stageModal) stageModal.hidden = true;
    });
    document.querySelectorAll("[data-solo-bg]").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (stageBody) stageBody.dataset.soloBg = btn.dataset.soloBg;
        document.querySelectorAll("[data-solo-bg]").forEach((b) => b.classList.toggle("is-active", b === btn));
      });
    });

    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && stageModal && !stageModal.hidden) stageModal.hidden = true;
    });
  }

  function copyToClipboard(str) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(str).catch(() => {});
      return;
    }
    const ta = document.createElement("textarea");
    ta.value = str;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    try { document.execCommand("copy"); } catch (_) {}
    ta.remove();
  }

  /* --------------------------------------------------------------------------
     8. BOOTSTRAP
     -------------------------------------------------------------------------- */
  function init() {
    mountAllCoreBrains();
    const mode = document.body.dataset.demoMode;
    if (mode === "crm-page") wireCrmPage();
    if (mode === "elements-gallery") wireElementsGallery();
    setTheme(state.theme);
    setLang(state.lang);
  }

  global.BasitDemo = {
    setTheme,
    setLang,
    navigateTo,
    showToast,
    openPropertyDrawer,
    closeDrawer,
    pulseCoreBrain,
    renderTimelineChart,
    brandMarkSvg,
    brandFullSvg,
    iconSvg,
    ICON_PATHS,
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})(window);
