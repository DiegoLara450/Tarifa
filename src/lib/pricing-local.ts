import type { QuoteInput, QuoteResult, PriceOption, QuoteAdjustment, PriceTier } from "./quote";

const MIN_FEE = 1200;
const IVA_RATE = 0.16;
const EXTRA_ROUND_FACTOR = 0.06;

const EXPERIENCE: Record<string, { label: string; rate: number }> = {
  inicial: { label: "Estudiante inicial", rate: 110 },
  intermedio: { label: "Estudiante avanzado", rate: 160 },
  avanzado: { label: "Recién egresado", rate: 220 },
  egresado: { label: "Con experiencia profesional", rate: 300 },
};

const PROJECTS: Record<string, { label: string; hours: number }> = {
  logotipo: { label: "Logotipo", hours: 14 },
  identidad: { label: "Identidad de marca", hours: 44 },
  social: { label: "Social media", hours: 16 },
  cartel: { label: "Cartel", hours: 8 },
  ilustracion: { label: "Ilustración", hours: 10 },
  editorial: { label: "Editorial", hours: 32 },
  packaging: { label: "Packaging", hours: 22 },
  ui: { label: "UI / web", hours: 48 },
  motion: { label: "Motion", hours: 28 },
  direccion: { label: "Dirección de arte", hours: 18 },
  "plano-arquitectonico": { label: "Plano arquitectónico", hours: 24 },
  "render-3d": { label: "Render 3D", hours: 18 },
  "diseno-interiores": { label: "Diseño de interiores", hours: 36 },
  levantamiento: { label: "Levantamiento / maqueta", hours: 12 },
  "sesion-foto": { label: "Sesión fotográfica", hours: 10 },
  "edicion-foto": { label: "Edición / retoque", hours: 8 },
  "video-corto": { label: "Video corto / reel", hours: 14 },
  "cobertura-evento": { label: "Cobertura de evento", hours: 12 },
  "landing-page": { label: "Landing page", hours: 20 },
  "sitio-web": { label: "Sitio web", hours: 48 },
  "app-web": { label: "App / sistema web", hours: 80 },
  automatizacion: { label: "Automatización / script", hours: 16 },
  "campana-contenido": { label: "Campaña de contenido", hours: 20 },
  "copywriting-pro": { label: "Copywriting / anuncios", hours: 10 },
  "estrategia-marca": { label: "Estrategia de marca", hours: 24 },
  "gestion-redes": { label: "Gestión de redes", hours: 18 },
  "proyecto-general": { label: "Proyecto general", hours: 16 },
  consultoria: { label: "Consultoría / asesoría", hours: 6 },
  "clase-taller": { label: "Clase / taller", hours: 8 },
};

const COMPLEXITY: Record<string, { label: string; factor: number }> = {
  sencilla: { label: "Sencilla", factor: 1.0 },
  media: { label: "Media", factor: 1.15 },
  alta: { label: "Alta", factor: 1.35 },
};
const URGENCY: Record<string, { label: string; factor: number }> = {
  normal: { label: "Normal", factor: 1.0 },
  prioridad: { label: "Prioritaria", factor: 1.2 },
  express: { label: "Express", factor: 1.4 },
};
const RIGHTS: Record<string, { label: string; factor: number }> = {
  portafolio: { label: "Portafolio y uso personal", factor: 1.0 },
  local: { label: "Uso comercial local", factor: 1.15 },
  nacional: { label: "Uso comercial nacional", factor: 1.3 },
  cesion: { label: "Cesión total de derechos", factor: 1.55 },
};
const CLIENTS: Record<string, { label: string; factor: number }> = {
  particular: { label: "Particular", factor: 1.0 },
  emprendimiento: { label: "Emprendimiento local", factor: 1.0 },
  ong: { label: "ONG o proyecto cultural", factor: 0.9 },
  empresa: { label: "Empresa privada", factor: 1.1 },
  gobierno: { label: "Gobierno o institución", factor: 1.15 },
};
const EXTRAS: Record<string, { label: string; hours: number }> = {
  naming: { label: "Naming / concepto", hours: 8 },
  manual: { label: "Manual de marca", hours: 12 },
  mockups: { label: "Mockups / presentación", hours: 4 },
  copy: { label: "Copywriting", hours: 6 },
  animacion: { label: "Animación", hours: 10 },
  produccion: { label: "Archivos para impresión", hours: 4 },
  "render-extra": { label: "Render adicional", hours: 8 },
  recorrido: { label: "Recorrido / walkthrough", hours: 10 },
  "planos-ejecutivos": { label: "Planos ejecutivos", hours: 12 },
  presupuesto: { label: "Estimación de materiales", hours: 6 },
  "maqueta-3d": { label: "Maqueta / modelo 3D", hours: 8 },
  "edicion-avanzada": { label: "Retoque avanzado", hours: 6 },
  colorizacion: { label: "Corrección de color", hours: 4 },
  "entrega-urgente": { label: "Entrega en 24 h", hours: 4 },
  "locacion-extra": { label: "Locación extra", hours: 3 },
  "reels-extra": { label: "Versiones para redes", hours: 4 },
  seo: { label: "SEO básico", hours: 6 },
  analytics: { label: "Analytics / métricas", hours: 4 },
  cms: { label: "Panel administrable (CMS)", hours: 12 },
  mantenimiento: { label: "Mantenimiento inicial", hours: 6 },
  "integracion-pago": { label: "Integración de pago", hours: 8 },
  calendario: { label: "Calendario editorial", hours: 6 },
  "diseno-ads": { label: "Piezas para anuncios", hours: 8 },
  reporte: { label: "Reporte de resultados", hours: 4 },
  influencers: { label: "Gestión con influencers", hours: 8 },
  "email-marketing": { label: "Email marketing", hours: 6 },
  "asesoria-extra": { label: "Asesoría extra", hours: 4 },
  presentacion: { label: "Presentación / entregable", hours: 4 },
  "revisiones-extra": { label: "Rondas adicionales de revisión", hours: 3 },
  "urgencia-entrega": { label: "Entrega acelerada", hours: 6 },
  fotos: { label: "Sesión de fotos", hours: 10 },
};

function round(n: number): number { return Math.round(n); }
function round50(n: number): number { return Math.round(n / 50) * 50; }
function pluralRounds(n: number): string { return n === 1 ? "ronda extra" : "rondas extra"; }

export function calculateQuoteLocal(data: QuoteInput): QuoteResult {
  const project = PROJECTS[data.projectType] || { label: data.projectType, hours: 16 };
  const experience = EXPERIENCE[data.experience] || EXPERIENCE.inicial;
  const complexity = COMPLEXITY[data.complexity] || COMPLEXITY.media;
  const urgency = URGENCY[data.urgency] || URGENCY.normal;
  const rights = RIGHTS[data.rights] || RIGHTS.portafolio;
  const client = CLIENTS[data.client] || CLIENTS.particular;
  const extras = (data.extras || []).filter((e) => EXTRAS[e]);
  const extraRounds = Math.max(0, Math.min(4, Number(data.extraRounds || 0)));
  const invoice = Boolean(data.invoice);

  const projectHours = project.hours;
  const extraHours = extras.reduce((sum, e) => sum + (EXTRAS[e]?.hours || 0), 0);
  const totalHours = projectHours + extraHours;
  const hourlyRate = experience.rate;
  const base = totalHours * hourlyRate;

  const adjustments: QuoteAdjustment[] = [];
  let running = base;
  const apply = (id: string, label: string, factor: number) => {
    if (factor === 1) return;
    const previous = running;
    running = round(running * factor);
    adjustments.push({ id, label, factor, amount: running - previous });
  };

  apply("complexity", `Complejidad ${complexity.label.toLowerCase()}`, complexity.factor);
  if (data.urgency === "prioridad") apply("urgency", "Entrega prioritaria", urgency.factor);
  else if (data.urgency === "express") apply("urgency", "Entrega express", urgency.factor);
  if (extraRounds) {
    const factor = Math.round((1 + EXTRA_ROUND_FACTOR * extraRounds) * 100) / 100;
    apply("revisions", `${extraRounds} ${pluralRounds(extraRounds)}`, factor);
  }
  apply("rights", `Derechos: ${rights.label.toLowerCase()}`, rights.factor);
  apply("client", `Cliente: ${client.label.toLowerCase()}`, client.factor);

  const subtotal = Math.max(running, MIN_FEE);
  const minimumApplied = subtotal > running;

  const iva = invoice ? round(subtotal * IVA_RATE) : 0;
  const total = subtotal + iva;

  const floor = Math.max(MIN_FEE, round50(subtotal * 0.85));
  const low = Math.max(floor, round50(subtotal * 0.92));
  const high = round50(subtotal * 1.18);
  const deposit = round50(total * 0.5);
  const effectiveHourly = totalHours ? round(subtotal / totalHours) : 0;

  const priceOption = (optionSubtotal: number): PriceOption => {
    const optionIva = invoice ? round(optionSubtotal * IVA_RATE) : 0;
    const optionTotal = optionSubtotal + optionIva;
    return {
      subtotal: optionSubtotal,
      iva: optionIva,
      total: optionTotal,
      deposit: round50(optionTotal * 0.5),
    };
  };

  const options = {
    baja: priceOption(low),
    recomendada: priceOption(subtotal),
    alta: priceOption(high),
  };

  const notes = [
    "Incluye 2 rondas de cambios; cada ronda extra suma 6%.",
    "Pide el 50% de anticipo y el resto contra entrega.",
    "Precio de referencia en MXN para Guadalajara. Ajusta según tu portafolio y el brief final.",
  ];
  if (minimumApplied) notes.unshift(`Se aplicó la tarifa mínima de $${MIN_FEE.toLocaleString("es-MX")} MXN.`);
  if (invoice) notes.push("El total incluye IVA; recuerda emitir tu factura.");

  return {
    currency: "MXN",
    hours: { project: projectHours, extras: extraHours, total: totalHours },
    hourlyRate,
    base,
    adjustments,
    subtotal,
    minimumApplied,
    minimumFee: MIN_FEE,
    iva,
    ivaRate: IVA_RATE,
    invoice,
    total,
    range: { low, high },
    options,
    floor,
    deposit,
    effectiveHourly,
    notes,
    labels: {
      projectType: project.label,
      experience: experience.label,
      complexity: complexity.label,
      urgency: urgency.label,
      rights: rights.label,
      client: client.label,
      extras: extras.map((e) => EXTRAS[e].label),
    },
  };
}
