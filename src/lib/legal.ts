import type { QuoteInput } from "./quote";

export interface LegalSource {
  title: string;
  url: string;
}

export interface LegalReview {
  available: boolean;
  summary: string;
  points: string[];
  sources: LegalSource[];
  disclaimer: string;
  generatedAt?: string;
  provider?: string;
  cached?: boolean;
}

const BASE_URL = (
  import.meta.env.PUBLIC_API_URL || "http://localhost:8000"
).replace(/\/+$/, "");

/**
 * Pide una revisión legal orientativa con fuentes públicas.
 *
 * Solo envía los datos técnicos del brief. Si el backend no tiene
 * configurado un proveedor de búsqueda, devuelve null y la sección se
 * oculta sin afectar la cotización.
 */
export async function requestLegalReview(
  input: QuoteInput,
  signal?: AbortSignal,
): Promise<LegalReview | null> {
  try {
    const response = await fetch(`${BASE_URL}/api/quotes/legal`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
      },
      body: JSON.stringify({ quoteInput: input }),
      signal,
    });

    if (!response.ok) return null;

    const data = (await response.json()) as Partial<LegalReview> | null;
    if (!data || data.available !== true) return null;

    const points = Array.isArray(data.points)
      ? data.points.filter(
          (point): point is string =>
            typeof point === "string" && point.trim().length > 0,
        )
      : [];
    if (points.length === 0) return null;

    const sources = Array.isArray(data.sources)
      ? data.sources.filter(
          (source): source is LegalSource =>
            !!source &&
            typeof source.url === "string" &&
            /^https?:\/\//i.test(source.url),
        )
      : [];

    return {
      available: true,
      summary: typeof data.summary === "string" ? data.summary : "",
      points,
      sources,
      disclaimer:
        typeof data.disclaimer === "string" && data.disclaimer.trim()
          ? data.disclaimer
          : "Contexto legal orientativo. No es asesoría jurídica.",
      generatedAt: data.generatedAt,
      provider: data.provider,
      cached: data.cached === true,
    };
  } catch {
    return null;
  }
}
