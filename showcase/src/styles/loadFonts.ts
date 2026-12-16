import { continueRender, delayRender, staticFile } from "remotion";

const ARABIC_RANGE =
  "U+0600-06FF, U+0750-077F, U+0870-08FF, U+200C-200E, U+FB50-FDFF, U+FE70-FEFC";
const LATIN_RANGE =
  "U+0000-00FF, U+0131, U+0152-0153, U+02BB-02BC, U+2000-206F, U+20AC, U+2122, U+2191, U+2193";

let loaded = false;

export function ensureFontsLoaded(): void {
  if (loaded || typeof document === "undefined" || typeof FontFace === "undefined") {
    return;
  }
  loaded = true;
  const handle = delayRender("Loading self-hosted Basit CRM fonts");

  const specs: Array<{ family: string; file: string; weight: string; unicodeRange?: string }> = [
    { family: "IBM Plex Mono", file: "fonts/ibm-plex-mono-latin-400.woff2", weight: "400" },
    { family: "Lexend", file: "fonts/lexend-latin-400.woff2", weight: "400" },
    { family: "Lexend", file: "fonts/lexend-latin-500.woff2", weight: "500" },
    { family: "Lexend", file: "fonts/lexend-latin-600.woff2", weight: "600" },
    { family: "Readex Pro", file: "fonts/readex-pro-arabic-400.woff2", weight: "400", unicodeRange: ARABIC_RANGE },
    { family: "Readex Pro", file: "fonts/readex-pro-latin-400.woff2", weight: "400", unicodeRange: LATIN_RANGE },
    { family: "Readex Pro", file: "fonts/readex-pro-arabic-500.woff2", weight: "500", unicodeRange: ARABIC_RANGE },
    { family: "Readex Pro", file: "fonts/readex-pro-latin-500.woff2", weight: "500", unicodeRange: LATIN_RANGE },
    { family: "Readex Pro", file: "fonts/readex-pro-arabic-600.woff2", weight: "600", unicodeRange: ARABIC_RANGE },
    { family: "Readex Pro", file: "fonts/readex-pro-latin-600.woff2", weight: "600", unicodeRange: LATIN_RANGE },
  ];

  Promise.all(
    specs.map(async (s) => {
      const face = new FontFace(
        s.family,
        `url('${staticFile(s.file)}') format('woff2')`,
        {
          weight: s.weight,
          style: "normal",
          ...(s.unicodeRange ? { unicodeRange: s.unicodeRange } : {}),
        }
      );
      const ready = await face.load();
      document.fonts.add(ready);
    })
  )
    .then(() => document.fonts.ready)
    .catch((err) => {
      console.warn("Font preload warning:", err);
    })
    .finally(() => {
      continueRender(handle);
    });
}
