"""Motor de cotización de Tarifapp.

Todos los montos están en pesos mexicanos (MXN) y las tarifas son una
referencia para Guadalajara, 2026. El cálculo es puro: recibe un diccionario
y devuelve el desglose completo.
"""

from __future__ import annotations

from typing import Any

CURRENCY = "MXN"
MIN_FEE = 1200
IVA_RATE = 0.16
INCLUDED_REVISIONS = 2
MAX_EXTRA_ROUNDS = 4
EXTRA_ROUND_FACTOR = 0.06

EXPERIENCE: dict[str, dict[str, Any]] = {
    "inicial": {"label": "Estudiante inicial", "rate": 110},
    "intermedio": {"label": "Estudiante avanzado", "rate": 160},
    "avanzado": {"label": "Recién egresado", "rate": 220},
    "egresado": {"label": "Con experiencia profesional", "rate": 300},
}

PROJECTS: dict[str, dict[str, Any]] = {
    # Diseño gráfico
    "logotipo": {"label": "Logotipo", "hours": 14},
    "identidad": {"label": "Identidad de marca", "hours": 44},
    "social": {"label": "Social media", "hours": 16},
    "cartel": {"label": "Cartel", "hours": 8},
    "ilustracion": {"label": "Ilustración", "hours": 10},
    "editorial": {"label": "Editorial", "hours": 32},
    "packaging": {"label": "Packaging", "hours": 22},
    "ui": {"label": "UI / web", "hours": 48},
    "motion": {"label": "Motion", "hours": 28},
    "direccion": {"label": "Dirección de arte", "hours": 18},
    # Arquitectura / interiorismo
    "plano-arquitectonico": {"label": "Plano arquitectónico", "hours": 24},
    "render-3d": {"label": "Render 3D", "hours": 18},
    "diseno-interiores": {"label": "Diseño de interiores", "hours": 36},
    "levantamiento": {"label": "Levantamiento / maqueta", "hours": 12},
    # Fotografía / video
    "sesion-foto": {"label": "Sesión fotográfica", "hours": 10},
    "edicion-foto": {"label": "Edición / retoque", "hours": 8},
    "video-corto": {"label": "Video corto / reel", "hours": 14},
    "cobertura-evento": {"label": "Cobertura de evento", "hours": 12},
    # Programación / web
    "landing-page": {"label": "Landing page", "hours": 20},
    "sitio-web": {"label": "Sitio web", "hours": 48},
    "app-web": {"label": "App / sistema web", "hours": 80},
    "automatizacion": {"label": "Automatización / script", "hours": 16},
    # Mercadotecnia / contenido
    "campana-contenido": {"label": "Campaña de contenido", "hours": 20},
    "copywriting-pro": {"label": "Copywriting / anuncios", "hours": 10},
    "estrategia-marca": {"label": "Estrategia de marca", "hours": 24},
    "gestion-redes": {"label": "Gestión de redes", "hours": 18},
    # Producción audiovisual
    "video-corporativo": {"label": "Video corporativo / institucional", "hours": 24},
    "comercial-spot": {"label": "Comercial / spot", "hours": 20},
    "cortometraje": {"label": "Cortometraje", "hours": 60},
    "video-musical": {"label": "Video musical", "hours": 28},
    "edicion-video": {"label": "Edición de video profesional", "hours": 16},
    "video-drone": {"label": "Video con drone", "hours": 10},
    "livestream": {"label": "Transmisión en vivo (streaming)", "hours": 12},
    # Música y audio
    "produccion-musical": {"label": "Producción musical (pista completa)", "hours": 40},
    "mezcla-mastering": {"label": "Mezcla y mastering", "hours": 14},
    "diseno-sonoro": {"label": "Diseño sonoro", "hours": 18},
    "edicion-podcast": {"label": "Edición de podcast (episodio)", "hours": 8},
    "jingle-musical": {"label": "Jingle / intro musical", "hours": 12},
    "grabacion-estudio": {"label": "Grabación en estudio (sesión)", "hours": 6},
    # Animación y 3D
    "animacion-2d": {"label": "Animación 2D", "hours": 30},
    "animacion-3d": {"label": "Animación 3D", "hours": 48},
    "modelado-3d": {"label": "Modelado 3D", "hours": 20},
    "rigging-3d": {"label": "Rigging / set-up de personaje", "hours": 16},
    "motion-graphics": {"label": "Motion graphics", "hours": 18},
    "render-animacion": {"label": "Render y postproducción 3D", "hours": 14},
    "stop-motion": {"label": "Stop motion", "hours": 36},
    # Diseño industrial
    "diseno-producto": {"label": "Diseño de producto", "hours": 40},
    "modelado-producto": {"label": "Modelado 3D de producto", "hours": 18},
    "prototipo-producto": {"label": "Prototipo físico / maqueta funcional", "hours": 30},
    "planos-fabricacion": {"label": "Planos para fabricación", "hours": 16},
    "analisis-ergonomico": {"label": "Análisis ergonómico", "hours": 14},
    "investigacion-usuarios": {"label": "Investigación con usuarios", "hours": 12},
    # Escritura y edición
    "relato-cuento": {"label": "Relato / cuento por encargo", "hours": 16},
    "articulo-editorial": {"label": "Artículo / nota editorial", "hours": 10},
    "correccion-estilo": {"label": "Corrección de estilo", "hours": 12},
    "edicion-manuscrito": {"label": "Edición de manuscrito / libro", "hours": 60},
    "guion-literario": {"label": "Guion literario (cine o teatro)", "hours": 40},
    # Artes visuales
    "pintura-obra": {"label": "Pintura / obra original", "hours": 24},
    "mural": {"label": "Mural / intervención en espacio", "hours": 32},
    "escultura": {"label": "Escultura / pieza física", "hours": 36},
    "grabado-serie": {"label": "Grabado / serigrafía (serie)", "hours": 16},
    "instalacion-artistica": {"label": "Instalación artística", "hours": 40},
    "retrato-encargo": {"label": "Retrato por encargo", "hours": 12},
    # Artes escénicas
    "actuacion-escena": {"label": "Actuación en escena", "hours": 20},
    "coreografia": {"label": "Coreografía / montaje dancístico", "hours": 30},
    "direccion-escenica": {"label": "Dirección escénica", "hours": 36},
    "clase-teatro": {"label": "Clase de teatro (por ciclo)", "hours": 12},
    "clase-danza": {"label": "Clase de danza (por ciclo)", "hours": 12},
    "performance": {"label": "Performance / intervención", "hours": 14},
    # Otra
    "proyecto-general": {"label": "Proyecto general", "hours": 16},
    "consultoria": {"label": "Consultoría / asesoría", "hours": 6},
    "clase-taller": {"label": "Clase / taller", "hours": 8},
}

COMPLEXITY: dict[str, dict[str, Any]] = {
    "sencilla": {"label": "Sencilla", "factor": 1.0},
    "media": {"label": "Media", "factor": 1.15},
    "alta": {"label": "Alta", "factor": 1.35},
}

URGENCY: dict[str, dict[str, Any]] = {
    "normal": {"label": "Normal", "factor": 1.0},
    "prioridad": {"label": "Prioritaria", "factor": 1.2},
    "express": {"label": "Express", "factor": 1.4},
}

RIGHTS: dict[str, dict[str, Any]] = {
    "portafolio": {"label": "Portafolio y uso personal", "factor": 1.0},
    "local": {"label": "Uso comercial local", "factor": 1.15},
    "nacional": {"label": "Uso comercial nacional", "factor": 1.3},
    "cesion": {"label": "Cesión total de derechos", "factor": 1.55},
}

CLIENTS: dict[str, dict[str, Any]] = {
    "particular": {"label": "Particular", "factor": 1.0},
    "emprendimiento": {"label": "Emprendimiento local", "factor": 1.0},
    "ong": {"label": "ONG o proyecto cultural", "factor": 0.9},
    "empresa": {"label": "Empresa privada", "factor": 1.1},
    "gobierno": {"label": "Gobierno o institución", "factor": 1.15},
}

EXTRAS: dict[str, dict[str, Any]] = {
    # Diseño gráfico
    "naming": {"label": "Naming / concepto", "hours": 8},
    "manual": {"label": "Manual de marca", "hours": 12},
    "mockups": {"label": "Mockups / presentación", "hours": 4},
    "copy": {"label": "Copywriting", "hours": 6},
    "animacion": {"label": "Animación", "hours": 10},
    "produccion": {"label": "Archivos para impresión", "hours": 4},
    # Arquitectura / interiorismo
    "render-extra": {"label": "Render adicional", "hours": 8},
    "recorrido": {"label": "Recorrido / walkthrough", "hours": 10},
    "planos-ejecutivos": {"label": "Planos ejecutivos", "hours": 12},
    "presupuesto": {"label": "Estimación de materiales", "hours": 6},
    "maqueta-3d": {"label": "Maqueta / modelo 3D", "hours": 8},
    # Fotografía / video
    "edicion-avanzada": {"label": "Retoque avanzado", "hours": 6},
    "colorizacion": {"label": "Corrección de color", "hours": 4},
    "entrega-urgente": {"label": "Entrega en 24 h", "hours": 4},
    "locacion-extra": {"label": "Locación extra", "hours": 3},
    "reels-extra": {"label": "Versiones para redes", "hours": 4},
    # Programación / web
    "seo": {"label": "SEO básico", "hours": 6},
    "analytics": {"label": "Analytics / métricas", "hours": 4},
    "cms": {"label": "Panel administrable (CMS)", "hours": 12},
    "mantenimiento": {"label": "Mantenimiento inicial", "hours": 6},
    "integracion-pago": {"label": "Integración de pago", "hours": 8},
    # Mercadotecnia / contenido
    "calendario": {"label": "Calendario editorial", "hours": 6},
    "diseno-ads": {"label": "Piezas para anuncios", "hours": 8},
    "reporte": {"label": "Reporte de resultados", "hours": 4},
    "influencers": {"label": "Gestión con influencers", "hours": 8},
    "email-marketing": {"label": "Email marketing", "hours": 6},
    # Producción audiovisual
    "guion-audiovisual": {"label": "Guion / storyboard", "hours": 8},
    "direccion-produccion": {"label": "Dirección de producción", "hours": 8},
    "color-video": {"label": "Corrección de color (video)", "hours": 6},
    "subtitulos": {"label": "Subtítulos / closed captions", "hours": 3},
    "versiones-cortas": {"label": "Versiones cortas para redes", "hours": 4},
    "titulos-animados": {"label": "Títulos animados / motion graphics", "hours": 8},
    # Música y audio
    "composicion-musical": {"label": "Composición / melodía", "hours": 12},
    "arreglos-musicales": {"label": "Arreglos musicales", "hours": 10},
    "edicion-voces": {"label": "Edición y afinación de voces", "hours": 6},
    "foley-efectos": {"label": "Efectos / foley", "hours": 6},
    "mastering-extra": {"label": "Mastering adicional", "hours": 4},
    "version-instrumental": {"label": "Versión instrumental", "hours": 4},
    # Animación y 3D
    "storyboard-animacion": {"label": "Storyboard", "hours": 8},
    "diseno-personaje": {"label": "Diseño de personaje", "hours": 12},
    "entornos-3d": {"label": "Escenarios / entornos 3D", "hours": 14},
    "texturizado-3d": {"label": "Texturizado e iluminación", "hours": 10},
    "simulaciones-3d": {"label": "Simulaciones (humo, agua, telas)", "hours": 12},
    # Diseño industrial
    "renders-producto": {"label": "Renders fotorrealistas de producto", "hours": 10},
    "iteracion-prototipo": {"label": "Iteración de prototipo", "hours": 12},
    "ficha-tecnica": {"label": "Ficha técnica del producto", "hours": 5},
    "materialidad-producto": {"label": "Estudio de materiales", "hours": 6},
    "busqueda-proveedores": {"label": "Búsqueda de proveedores / cotización", "hours": 4},
    # Escritura y edición
    "investigacion-editorial": {"label": "Investigación documental", "hours": 6},
    "lectura-critica": {"label": "Lectura editorial / informe de lectura", "hours": 8},
    "adaptacion-texto": {"label": "Adaptación / versión corta", "hours": 6},
    "sinopsis-texto": {"label": "Sinopsis / propuesta editorial", "hours": 4},
    # Artes visuales
    "boceto-previo": {"label": "Bocetos / propuestas previas", "hours": 4},
    "serie-piezas": {"label": "Serie adicional de piezas", "hours": 12},
    "enmarcado-entrega": {"label": "Enmarcado y entrega", "hours": 3},
    "documentacion-obra": {"label": "Registro fotográfico de la obra", "hours": 4},
    # Artes escénicas
    "ensayo-extra": {"label": "Ensayos adicionales", "hours": 6},
    "vestuario-escenico": {"label": "Vestuario / utilería", "hours": 8},
    "montaje-tecnico": {"label": "Montaje técnico / iluminación", "hours": 8},
    "funciones-extra": {"label": "Funciones adicionales", "hours": 10},
    # Otra
    "asesoria-extra": {"label": "Asesoría extra", "hours": 4},
    "presentacion": {"label": "Presentación / entregable", "hours": 4},
    "revisiones-extra": {"label": "Rondas adicionales de revisión", "hours": 3},
    "urgencia-entrega": {"label": "Entrega acelerada", "hours": 6},
    # Compatibilidad
    "fotos": {"label": "Sesión de fotos", "hours": 10},
}


class QuoteValidationError(Exception):
    """Error de validación con detalle por campo."""

    def __init__(self, fields: dict[str, str]) -> None:
        super().__init__("Datos de cotización inválidos")
        self.fields = fields


def _round(value: float) -> int:
    """Redondeo comercial (mitad hacia arriba), no el bancario de Python."""
    return int(value + 0.5)


def _round_50(value: float) -> int:
    return int((value + 25) // 50 * 50)


def _choice(
    data: dict[str, Any],
    key: str,
    options: dict[str, Any],
    fields: dict[str, str],
) -> str | None:
    value = data.get(key)
    if not isinstance(value, str) or value not in options:
        fields[key] = "Selecciona una opción válida."
        return None
    return value


def _plural_rounds(rounds: int) -> str:
    return "ronda extra" if rounds == 1 else "rondas extra"


def calculate_quote(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise QuoteValidationError({"_": "El cuerpo debe ser un objeto JSON."})

    fields: dict[str, str] = {}

    project_key = _choice(data, "projectType", PROJECTS, fields)
    experience_key = _choice(data, "experience", EXPERIENCE, fields)
    complexity_key = _choice(data, "complexity", COMPLEXITY, fields)
    urgency_key = _choice(data, "urgency", URGENCY, fields)
    rights_key = _choice(data, "rights", RIGHTS, fields)
    client_key = _choice(data, "client", CLIENTS, fields)

    extras_raw = data.get("extras", [])
    extras: list[str] = []
    if extras_raw is None:
        extras_raw = []
    if not isinstance(extras_raw, list):
        fields["extras"] = "Debe ser una lista de extras."
    else:
        for item in extras_raw:
            if not isinstance(item, str) or item not in EXTRAS:
                fields["extras"] = "Hay un extra que no existe."
                break
        else:
            if len(set(extras_raw)) != len(extras_raw):
                fields["extras"] = "No repitas el mismo extra."
            extras = extras_raw

    extra_rounds = data.get("extraRounds", 0)
    if (
        isinstance(extra_rounds, bool)
        or not isinstance(extra_rounds, int)
        or not 0 <= extra_rounds <= MAX_EXTRA_ROUNDS
    ):
        fields["extraRounds"] = (
            f"Debe ser un entero entre 0 y {MAX_EXTRA_ROUNDS}."
        )

    invoice = data.get("invoice", False)
    if not isinstance(invoice, bool):
        fields["invoice"] = "Debe ser verdadero o falso."

    if fields:
        raise QuoteValidationError(fields)

    # A partir de aquí los tipos ya están validados.
    project = PROJECTS[project_key]  # type: ignore[index]
    experience = EXPERIENCE[experience_key]  # type: ignore[index]
    complexity = COMPLEXITY[complexity_key]  # type: ignore[index]
    urgency = URGENCY[urgency_key]  # type: ignore[index]
    rights = RIGHTS[rights_key]  # type: ignore[index]
    client = CLIENTS[client_key]  # type: ignore[index]

    project_hours: int = project["hours"]
    extra_hours = sum(EXTRAS[item]["hours"] for item in extras)
    total_hours = project_hours + extra_hours
    hourly_rate: int = experience["rate"]
    base = total_hours * hourly_rate

    adjustments: list[dict[str, Any]] = []
    running = base

    def apply(adjustment_id: str, label: str, factor: float) -> None:
        nonlocal running
        if factor == 1:
            return
        previous = running
        running = _round(running * factor)
        adjustments.append(
            {
                "id": adjustment_id,
                "label": label,
                "factor": factor,
                "amount": running - previous,
            }
        )

    apply("complexity", f"Complejidad {complexity['label'].lower()}", complexity["factor"])

    if urgency_key == "prioridad":
        apply("urgency", "Entrega prioritaria", urgency["factor"])
    elif urgency_key == "express":
        apply("urgency", "Entrega express", urgency["factor"])

    if extra_rounds:
        factor = round(1 + EXTRA_ROUND_FACTOR * extra_rounds, 2)
        label = f"{extra_rounds} {_plural_rounds(extra_rounds)}"
        apply("revisions", label, factor)

    apply("rights", f"Derechos: {rights['label'].lower()}", rights["factor"])
    apply("client", f"Cliente: {client['label'].lower()}", client["factor"])

    subtotal = max(running, MIN_FEE)
    minimum_applied = subtotal > running

    iva = _round(subtotal * IVA_RATE) if invoice else 0
    total = subtotal + iva

    floor = max(MIN_FEE, _round_50(subtotal * 0.85))
    low = max(floor, _round_50(subtotal * 0.92))
    high = _round_50(subtotal * 1.18)
    deposit = _round_50(total * 0.5)
    effective_hourly = _round(subtotal / total_hours) if total_hours else 0

    def price_option(option_subtotal: int) -> dict[str, int]:
        option_iva = _round(option_subtotal * IVA_RATE) if invoice else 0
        option_total = option_subtotal + option_iva
        return {
            "subtotal": option_subtotal,
            "iva": option_iva,
            "total": option_total,
            "deposit": _round_50(option_total * 0.5),
        }

    options = {
        "baja": price_option(low),
        "recomendada": price_option(subtotal),
        "alta": price_option(high),
    }

    notes = [
        f"Incluye {INCLUDED_REVISIONS} rondas de cambios; cada ronda extra suma 6%.",
        "Pide el 50% de anticipo y el resto contra entrega.",
        "Precio de referencia en MXN para Guadalajara. Ajusta según tu portafolio y el brief final.",
    ]
    if minimum_applied:
        notes.insert(0, f"Se aplicó la tarifa mínima de ${MIN_FEE:,} MXN.")
    if invoice:
        notes.append("El total incluye IVA; recuerda emitir tu factura.")

    return {
        "currency": CURRENCY,
        "hours": {
            "project": project_hours,
            "extras": extra_hours,
            "total": total_hours,
        },
        "hourlyRate": hourly_rate,
        "base": base,
        "adjustments": adjustments,
        "subtotal": subtotal,
        "minimumApplied": minimum_applied,
        "minimumFee": MIN_FEE,
        "iva": iva,
        "ivaRate": IVA_RATE,
        "invoice": invoice,
        "total": total,
        "range": {"low": low, "high": high},
        "options": options,
        "floor": floor,
        "deposit": deposit,
        "effectiveHourly": effective_hourly,
        "notes": notes,
        "labels": {
            "projectType": project["label"],
            "experience": experience["label"],
            "complexity": complexity["label"],
            "urgency": urgency["label"],
            "rights": rights["label"],
            "client": client["label"],
            "extras": [EXTRAS[item]["label"] for item in extras],
        },
    }
