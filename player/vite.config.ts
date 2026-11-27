import react from "@vitejs/plugin-react";
import fs from "node:fs";
import type { IncomingMessage, ServerResponse } from "node:http";
import path from "node:path";
import { defineConfig, type Plugin } from "vite";

// In development the player loads a gift from library/gifts/<GIFT>/ at /gift/... (the same URLs a published gift
// uses). Choose the gift with GIFT=chennai-mail (default).
const GIFT_DIR = path.resolve(import.meta.dirname, "../library/gifts", process.env.GIFT ?? "chennai-mail");

function devGift(): Plugin {
  return {
    name: "yaadein-dev-gift",
    configureServer(server) { server.middlewares.use("/gift", serveGift); server.middlewares.use("/probe-results", saveProbe); },
    configurePreviewServer(server) { server.middlewares.use("/gift", serveGift); server.middlewares.use("/probe-results", saveProbe); },
  };
}

// The capability probe (probe.html) posts its results here; they're saved to var/probes/ (development only).
const PROBES = path.resolve(import.meta.dirname, "../var/probes");
function saveProbe(req: IncomingMessage, res: ServerResponse) {
  if (req.method !== "POST") { res.statusCode = 405; return res.end(); }
  let body = "";
  req.on("data", (c) => { body += c; if (body.length > 1_000_000) req.destroy(); });
  req.on("end", () => {
    try {
      const report = JSON.parse(body);
      const label = String(report.label || "").replace(/[^a-z0-9-]/gi, "").slice(0, 30);
      const ua = String(report.device?.user_agent ?? "");
      const kind = /iPhone|iPad/.test(ua) ? "ios" : /Android/.test(ua) ? "android" : "desktop";
      fs.mkdirSync(PROBES, { recursive: true });
      const file = path.join(PROBES, `${new Date().toISOString().replace(/[:.]/g, "-")}-${kind}${label ? "-" + label : ""}.json`);
      fs.writeFileSync(file, JSON.stringify(report, null, 2));
      res.setHeader("Content-Type", "application/json");
      res.end(JSON.stringify({ saved: path.basename(file) }));
    } catch { res.statusCode = 400; res.end(); }
  });
}

function serveGift(req: IncomingMessage, res: ServerResponse, next: () => void) {
  const file = path.join(GIFT_DIR, decodeURIComponent((req.url ?? "/").split("?")[0]));
  if (!file.startsWith(GIFT_DIR) || !fs.existsSync(file) || fs.statSync(file).isDirectory()) return next();
  res.setHeader("Content-Type", file.endsWith(".json") ? "application/json" : "application/octet-stream");
  res.setHeader("Cache-Control", "no-store");
  fs.createReadStream(file).pipe(res);
}

export default defineConfig({
  base: "./",   // a published gift lives under /g/<code>/, so every URL in the build is relative
  plugins: [react(), devGift()],
  resolve: { alias: { "@yaadein/runtime": path.resolve(import.meta.dirname, "src/runtime/kit-api.ts") } },
  build: {
    target: "es2022", sourcemap: true,
    rolldownOptions: { input: { main: path.resolve(import.meta.dirname, "index.html"),
                                probe: path.resolve(import.meta.dirname, "probe.html") } },
  },
  server: { port: 5173 },
});
