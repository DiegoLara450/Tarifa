/**
 * Planes y límites de uso (lado cliente).
 *
 * Modelo:
 * - Gratis: 3 exportaciones de PDF sin marca de agua. Después, el PDF incluye
 *   marca de agua. El agente de IA tiene 3 mensajes gratis.
 * - Pase diario $25 MXN (24 horas): sin marca de agua, logo en PDF, IA sin límite.
 * - Pro $69 MXN/mes: mismos beneficios, cobro mensual.
 *
 * El estado se guarda en localStorage. Si el usuario inicia sesión y su cuenta
 * tiene plan activo, ese estado manda sobre el local.
 */

export type PlanId = "free" | "pass" | "pro";

export const FREE_PDF_EXPORTS = 3;
export const FREE_AGENT_MESSAGES = 3;
export const PASS_PRICE_MXN = 25;
export const PRO_PRICE_MXN = 69;

const EXPORTS_KEY = "tarifapp-free-exports";
const AGENT_KEY = "tarifapp-free-agent-msgs";
const PLAN_KEY = "tarifapp-plan";
const PLAN_UNTIL_KEY = "tarifapp-plan-until";

function readInt(key: string): number {
  try {
    const raw = localStorage.getItem(key);
    const n = Number(raw);
    return Number.isFinite(n) && n > 0 ? Math.floor(n) : 0;
  } catch {
    return 0;
  }
}

function writeInt(key: string, value: number): void {
  try {
    localStorage.setItem(key, String(Math.max(0, Math.floor(value))));
  } catch {
    // Sin almacenamiento disponible.
  }
}

export function getLocalPlan(): PlanId {
  try {
    const value = localStorage.getItem(PLAN_KEY);
    if (value === "pass" || value === "pro") {
      const until = localStorage.getItem(PLAN_UNTIL_KEY);
      const untilMs = until ? Date.parse(until) : NaN;
      if (!Number.isNaN(untilMs) && untilMs <= Date.now()) {
        localStorage.removeItem(PLAN_KEY);
        localStorage.removeItem(PLAN_UNTIL_KEY);
        return "free";
      }
      return value;
    }
  } catch {
    // ignore
  }
  return "free";
}

export function setLocalPlan(plan: PlanId, until?: string | null): void {
  try {
    if (plan === "free") {
      localStorage.removeItem(PLAN_KEY);
      localStorage.removeItem(PLAN_UNTIL_KEY);
    } else {
      localStorage.setItem(PLAN_KEY, plan);
      if (until) localStorage.setItem(PLAN_UNTIL_KEY, until);
      else localStorage.removeItem(PLAN_UNTIL_KEY);
    }
  } catch {
    // ignore
  }
}

export function getFreeExportsUsed(): number {
  return readInt(EXPORTS_KEY);
}

export function getFreeExportsRemaining(): number {
  return Math.max(0, FREE_PDF_EXPORTS - getFreeExportsUsed());
}

export function recordFreeExport(): number {
  const next = getFreeExportsUsed() + 1;
  writeInt(EXPORTS_KEY, next);
  return next;
}

export function getFreeAgentUsed(): number {
  return readInt(AGENT_KEY);
}

export function getFreeAgentRemaining(): number {
  return Math.max(0, FREE_AGENT_MESSAGES - getFreeAgentUsed());
}

export function recordFreeAgentMessage(): number {
  const next = getFreeAgentUsed() + 1;
  writeInt(AGENT_KEY, next);
  return next;
}

export function isPaidPlan(plan: PlanId): boolean {
  return plan === "pass" || plan === "pro";
}

export function canUseLogo(plan: PlanId): boolean {
  return isPaidPlan(plan);
}

export function canUseAgentUnlimited(plan: PlanId): boolean {
  return isPaidPlan(plan);
}

export function canExportCleanPdf(plan: PlanId): boolean {
  if (isPaidPlan(plan)) return true;
  return getFreeExportsUsed() < FREE_PDF_EXPORTS;
}

export function planLabel(plan: PlanId): string {
  if (plan === "pro") return "Pro mensual";
  if (plan === "pass") return "Pase diario";
  return "Gratis";
}
