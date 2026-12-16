// Vercel build step: write frontend/config.js from the LEXAURA_API_BASE
// environment variable, so the static frontend knows where the backend is.
//
//   LEXAURA_API_BASE=https://api.example.com node scripts/write_frontend_config.mjs
//
// With the variable unset the page calls its own origin, and when nothing
// answers there it replays the recorded demo. No URL is hardcoded here.
import { writeFileSync } from "node:fs";

const raw = (process.env.LEXAURA_API_BASE || "").trim().replace(/\/+$/, "");
if (raw && !/^https:\/\/[a-z0-9.-]+(:\d+)?$/i.test(raw)) {
  console.error(`LEXAURA_API_BASE must be an https origin with no path, got: ${raw}`);
  process.exit(1);
}
const body =
  "/* Written by scripts/write_frontend_config.mjs at build time. */\n" +
  `window.LEXAURA_API_BASE = window.LEXAURA_API_BASE || ${JSON.stringify(raw)};\n`;
writeFileSync(new URL("../frontend/config.js", import.meta.url), body);
console.log(raw ? `API base set to ${raw}` : "API base left empty (same origin, recorded demo fallback)");
