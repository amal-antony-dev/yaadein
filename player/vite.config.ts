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
    configureServer(server) { server.middlewares.use("/gift", serveGift); },
    configurePreviewServer(server) { server.middlewares.use("/gift", serveGift); },
  };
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
  build: { target: "es2022", sourcemap: true },
  server: { port: 5173 },
});
