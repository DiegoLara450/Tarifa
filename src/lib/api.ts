/**
 * URL base del backend.
 *
 * En producción se usa `PUBLIC_API_URL` cuando está definido. Si Netlify
 * compila sin esa variable, caemos al servicio publicado de Render en lugar
 * de `localhost` (que en un teléfono apunta al propio teléfono y hace que
 * Safari muestre "Load failed").
 */
const configured = (import.meta.env.PUBLIC_API_URL || "").trim();

export const API_URL = (
  configured ||
  (import.meta.env.DEV
    ? "http://localhost:8000"
    : "https://tarifapp-api-kqfd.onrender.com")
).replace(/\/+$/, "");
