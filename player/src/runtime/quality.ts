// Quality level from the device: phones get fewer particles, a lower pixel ratio and no heavy effects.
// The fps watchdog (drei PerformanceMonitor in App) can step down further at run time.
export type Quality = "low" | "medium" | "high";

export function detectQuality(): Quality {
  const forced = new URLSearchParams(location.search).get("quality");
  if (forced === "low" || forced === "medium" || forced === "high") return forced;
  const mobile = /Android|iPhone|iPad|Mobile/i.test(navigator.userAgent) || Math.min(screen.width, screen.height) < 600;
  const cores = navigator.hardwareConcurrency ?? 4;
  const memory = (navigator as any).deviceMemory ?? 4;
  if (mobile) return cores >= 8 && memory >= 6 ? "medium" : "low";
  return cores >= 8 ? "high" : "medium";
}

export const particleScale: Record<Quality, number> = { low: 0.35, medium: 0.7, high: 1 };
export const maxDpr: Record<Quality, number> = { low: 1.25, medium: 1.75, high: 2 };

export function webglAvailable(): boolean {
  try {
    const c = document.createElement("canvas");
    return !!(c.getContext("webgl2") || c.getContext("webgl"));
  } catch {
    return false;
  }
}
