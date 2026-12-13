import { API_URL as BASE_URL } from "./api";

export interface QuoteInput {
  projectType: string;
  experience: string;
  complexity: string;
  urgency: string;
  rights: string;
  client: string;
  extraRounds: number;
  extras: string[];
  invoice: boolean;
}

export interface QuoteRequest extends QuoteInput {
  /**
   * Solo se envía en el envío explícito del formulario. Los recálculos
   * automáticos no incluyen este campo y no generan analítica.
   */
  record?: boolean;
}

export interface QuoteAdjustment {
  id: string;
  label: string;
  factor: number;
  amount: number;
}

export interface QuoteLabels {
  projectType: string;
  experience: string;
  complexity: string;
  urgency: string;
  rights: string;
  client: string;
  extras: string[];
}

export type PriceTier = "baja" | "recomendada" | "alta";

export interface PriceOption {
  subtotal: number;
  iva: number;
  total: number;
  deposit: number;
}

export interface QuoteResult {
  currency: string;
  hours: { project: number; extras: number; total: number };
  hourlyRate: number;
  base: number;
  adjustments: QuoteAdjustment[];
  subtotal: number;
  minimumApplied: boolean;
  minimumFee: number;
  iva: number;
  ivaRate: number;
  invoice: boolean;
  total: number;
  range: { low: number; high: number };
  options: Record<PriceTier, PriceOption>;
  floor: number;
  deposit: number;
  effectiveHourly: number;
  notes: string[];
  labels: QuoteLabels;
}

export async function requestQuote(
  input: QuoteRequest,
  signal?: AbortSignal,
): Promise<QuoteResult> {
  let response: Response;
  try {
    response = await fetch(`${BASE_URL}/api/quote`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
      },
      body: JSON.stringify(input),
      signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      throw error;
    }
    throw new Error(
      "No pudimos conectar con el servidor. Revisa tu conexión e intenta de nuevo.",
    );
  }

  if (!response.ok) {
    let message = "No pudimos calcular la cotización.";
    try {
      const data = (await response.json()) as { error?: string };
      if (data?.error) message = data.error;
    } catch {
      // La respuesta no era JSON; conservamos el mensaje genérico.
    }
    throw new Error(message);
  }

  return (await response.json()) as QuoteResult;
}

export type Currency = "MXN" | "USD";

/** Tipo de cambio referencial usado para mostrar la cotización en dólares. */
export const MXN_PER_USD = 18.5;

const mxn = new Intl.NumberFormat("es-MX", {
  style: "currency",
  currency: "MXN",
  maximumFractionDigits: 0,
});

const usd = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  maximumFractionDigits: 0,
});

/**
 * Los montos del backend siempre vienen en MXN. La conversión es solo de
 * presentación: no altera el cálculo ni el desglose.
 */
export function money(value: number, currency: Currency = "MXN"): string {
  return currency === "USD" ? usd.format(value / MXN_PER_USD) : mxn.format(value);
}

export function factor(value: number): string {
  const text = value.toFixed(2).replace(/0+$/, "").replace(/\.$/, "");
  return `×${text}`;
}
