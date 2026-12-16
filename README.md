# Tarifapp

Calculadora de honorarios para estudiantes y egresados de carreras creativas
 (Guadalajara). El frontend está hecho con Astro y el backend con Django.

Responde ocho preguntas —tipo de proyecto, nivel, complejidad, urgencia, rondas
extra, extras, derechos de uso y tipo de cliente— y obtén tres opciones de precio
(baja, recomendada y alta), el anticipo sugerido y el desglose completo. Puedes
alternar entre pesos y dólares, subir tu logotipo para que aparezca en el PDF y
cambiar entre modo claro y oscuro. La cotización impresa sale limpia, sin
referencias a la herramienta: lista para entregar a tu cliente.

**Modelo de uso:** 3 descargas de PDF gratis (después con marca de agua). Pase
diario $25 MXN (24 horas) o Pro $69 MXN/mes: quitan la marca de agua y permiten
agregar tu logotipo al PDF. Tarifapp no cobra comisión por los cobros que
recibes de tus clientes.

También puedes crear una cuenta, guardar tu perfil y tu CV, y generar búsquedas
de empleo comparadas con tu experiencia en LinkedIn, Indeed, OCC y
Computrabajo. El análisis puede usar IA (opcional) o un motor local por reglas.

La app recoge dos tipos de datos con reglas distintas: cotizaciones anónimas
(sin cuenta, nombre ni IP) para entender el mercado, y un conjunto de
investigación totalmente opcional con perfiles y CV para mejorar modelos. Ningún
dato de perfil o CV entra a investigación sin consentimiento explícito.

## Estructura

```text
dinero/
├── src/           # Frontend Astro
│  ├── components/      # Formulario y panel de resultado
│  ├── lib/quote.ts     # Tipos, fetch y formato de moneda
│  ├── lib/account.ts    # Sesión, perfil, CV y recomendaciones
│  ├── pages/index.astro   # Calculadora
│  ├── pages/cuenta.astro  # Cuenta, CV y oportunidades
│  ├── pages/privacidad.astro # Aviso de privacidad
│  └── styles/global.css
├── public/          # favicons, manifest, og.png y robots.txt
├── backend/         # API Django
│  ├── tarifa/        # settings, urls, wsgi
│  ├── quotes/        # precios, analítica anónima y tests
│  ├── accounts/       # auth, perfil, CV, consentimiento y empleos
│  │  └── management/commands/export_research_dataset.py
│  └── requirements.txt
├── netlify.toml
└── render.yaml
```

## Desarrollo local

### Backend (Django)

```sh
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver 8000
```

La API queda en `http://localhost:8000`:

- `GET /api/health`
- `POST /api/quote`
- `GET /api/auth/session`
- `POST /api/auth/register`
- `POST /api/auth/login`
- `POST /api/auth/logout`
- `GET/PUT/PATCH /api/profile`
- `POST/DELETE /api/profile/cv`
- `GET /api/profile/cv/file` (descarga autenticada)
- `GET /api/jobs/recommendations`
- `GET /api/insights/overview` (solo con `INSIGHTS_TOKEN`)

La cuenta usa un token Bearer que el frontend guarda en `localStorage`. El CV se
guarda también en `backend/media/` y su texto se extrae para el análisis; acepta
PDF, DOC, DOCX y TXT de hasta 5 MB. Además, el archivo se guarda como bytes en la
base de datos (`CV.data`), así que sobrevive a reinicios y redeploys de Render y
puede descargarse desde Mi cuenta. El disco local queda solo como respaldo para
desarrollo.

La página `/cuenta` calcula un checklist de perfil completo en el navegador
(nombre y titular, bio, habilidades, herramientas, portafolio, puestos y CV) para
indicar el siguiente paso antes de generar recomendaciones. El aviso de
privacidad está en `/privacidad`.

### Análisis de oportunidades con IA (opcional)

Sin configuración, la app funciona con un motor local por reglas: genera puestos,
palabras clave y enlaces de búsqueda a partir de tu perfil. Para usar un modelo,
define en el backend:

```sh
JOBS_AI_API_KEY=tu-llave
JOBS_AI_MODEL=gpt-4o-mini
# JOBS_AI_BASE_URL=https://api.openai.com/v1
```

El modelo solo propone puestos, palabras clave y consejos; los enlaces a portales
se construyen en el servidor para no inventar vacantes ni URLs.

### Revisión legal del PDF

La revisión legal orientativa aparece en el resultado y en una página del PDF.
Sin llaves externas usa un conjunto curado de fuentes oficiales mexicanas (LFDA,
LIVA, LISR, Código Civil Federal, Código de Comercio, LFPC, IMPI y SAT) y puntos
prácticos generados localmente. No hace falta configurar nada para que funcione.

Para ampliar la búsqueda con fuentes web y un resumen de modelo:

```sh
LEGAL_REVIEW_ENABLED=true
LEGAL_SEARCH_PROVIDER=tavily   # tavily | brave
TAVILY_API_KEY=tu-llave
# o BRAVE_SEARCH_API_KEY=tu-llave
```

Si no defines `LEGAL_LLM_*`, el resumen reutiliza `JOBS_AI_API_KEY` / `OPENAI_API_KEY`.
Solo se envían los datos técnicos del brief (tipo de proyecto, derechos, cliente,
extras y factura), nunca nombre, correo, IP ni archivos. El texto es orientativo,
incluye fuentes citadas y no sustituye la revisión de un abogado.

## Datos, privacidad e investigación

### Cotizaciones anónimas

El cálculo de `POST /api/quote` es stateless: no lee ni escribe en la base para
responder. Solo si el frontend envía `record: true` —lo hace únicamente el botón
«Calcular mi tarifa», no los recálculos automáticos— se guarda una fila en
`QuoteEvent` con el brief, horas y precios. Esa fila no tiene usuario, correo, IP
ni texto libre. Se deduplican envíos idénticos dentro de 10 minutos.

```sh
# Apagar la analítica sin tocar el cálculo:
QUOTE_ANALYTICS_ENABLED=false
```

El panel interno agrega servicios más cotizados, extras, clientes, urgencia,
rangos de precio y tendencia mensual:

```sh
curl -H "Authorization: Bearer $INSIGHTS_TOKEN" \
 "https://tu-servicio.onrender.com/api/insights/overview?days=90"
```

### Consentimiento para investigación y entrenamiento

En `Mi cuenta → Costos y colaboración` cada persona puede:

- capturar sus costos fijos mensuales sin compartirlos;
- autorizar que esos costos entren a promedios anónimos;
- aceptar o retirar el uso de su perfil y texto de CV para investigación y
 mejora de modelos. Está desactivado por defecto.

El consentimiento se guarda con fecha y versión (`RESEARCH_CONSENT_VERSION`).
Retirarlo excluye el perfil de nuevas exportaciones; los conjuntos ya generados
no se pueden revertir. Los reportes ocultan promedios y etiquetas cuando hay
menos de tres respuestas para evitar identificar a una persona.

Para generar un dataset de investigación:

```sh
cd backend
python manage.py export_research_dataset --output research_dataset.jsonl
# Incluir texto de CV redactado (solo perfiles con consentimiento):
python manage.py export_research_dataset --include-cv
```

El comando excluye a quien no dio consentimiento, elimina nombres, correos,
teléfonos y URLs, y omite costos que no se marcaron como compartidos. La
redacción automática no sustituye una revisión humana: revisa el archivo antes de
usarlo. El proyecto no entrena modelos automáticamente; la persona responsable
decide si exporta el dataset y con qué proveedor lo usa.

### Frontend (Astro)

En otra terminal, desde la raíz:

```sh
npm install
cp .env.example .env
npm run dev
```

Abre `http://localhost:4321`. Si el backend corre en otro puerto u host, cambia
`PUBLIC_API_URL` en `.env`.

## Despliegue

### Backend en Render

1. Sube el proyecto a GitHub.
2. En Render elige **New → Blueprint** y selecciona el repositorio. El archivo
  `render.yaml` de la raíz crea el servicio con `rootDir: backend`.
3. El `render.yaml` ya define `CORS_ALLOWED_ORIGINS` y la regex de
  `*.netlify.app`; si usas otro dominio, cámbialos en **Environment**.
4. Define `INSIGHTS_TOKEN` con un secreto largo. Sin él, el panel interno
  responde 503. Opcionalmente ajusta `QUOTE_ANALYTICS_ENABLED` y
  `RESEARCH_CONSENT_VERSION`.
5. La revisión legal funciona sin llaves con fuentes oficiales. Si quieres
   búsqueda web ampliada, define `TAVILY_API_KEY` (o `BRAVE_SEARCH_API_KEY`).
6. Copia la URL del servicio (`https://algo.onrender.com`). El servicio actual
  de Tarifapp es `https://tarifapp-api-kqfd.onrender.com`.

#### Pagos y correo (opcionales)

`GET /api/health` reporta en `features` si los pagos, el correo y la búsqueda
legal están configurados. El frontend usa ese estado para no mostrar botones de
compra rotos.

- **Mercado Pago:** define `MP_ACCESS_TOKEN`. `MP_PUBLIC_KEY` es opcional para
  este checkout por redirección. El webhook se arma solo con
  `RENDER_EXTERNAL_URL`; si usas otro host, define
  `MP_WEBHOOK_URL=https://tu-backend/api/webhooks/mercadopago`. El checkout Pro
  crea una preapproval por usuario y el Pase un pago único; la cuenta consulta
  `POST /api/premium/status` al volver de Mercado Pago como respaldo del webhook.
  Sin `MP_ACCESS_TOKEN`, los botones muestran «Pagos en configuración».
- **Correo:** se envía con la **API HTTPS de Resend** (el backend SMTP
  tradicional está bloqueado por Render en varios planes). Define
  `EMAIL_BACKEND=tarifa.email_backend.ResendEmailBackend`, `RESEND_API_KEY` y
  `DEFAULT_FROM_EMAIL`. Sin dominio verificado Resend solo entrega a la
  dirección dueña de la cuenta si usas `Tarifapp <onboarding@resend.dev>`;
  cuando compres el dominio, verifícalo en Resend y cambia
  `DEFAULT_FROM_EMAIL` a una dirección de ese dominio. Sin correo configurado,
  la API responde con un mensaje claro en vez de fingir que envió el enlace. El
  enlace del correo abre `https://tu-sitio/cuenta#/reset/<uid>/<token>` y vence
  en 24 horas (`PASSWORD_RESET_TIMEOUT=86400`).

#### Base de datos en producción

El backend usa Postgres cuando existe `DATABASE_URL`; si no existe, cae a SQLite
local para desarrollo. Desde el 16 de diciembre de 2026 el servicio de Tarifapp
(`tarifapp-api-kqfd`) usa un proyecto de **Supabase** (Postgres en
`us-east-2`) a través de su connection pooler, con
`DATABASE_SSL_REQUIRE=true`. La base anterior `invistudio-db` de Render se
conserva como respaldo hasta que expire el **27 de diciembre de 2026**, pero la
app ya no la usa.

`GET /api/health` devuelve `"database": "postgresql"` cuando está usando
Postgres. El build de Render ejecuta `python manage.py migrate` en cada deploy.

> **Nota Supabase:** el plan gratuito puede pausar el proyecto tras una semana
> sin uso. Si el tráfico es bajo, reactívalo desde el panel o pasa a un plan
> pagado. La contraseña de la base se cambia en Supabase →
> **Settings → Database**; si la rotas, actualiza `DATABASE_URL` en Render y en
> `backend/.env` (este último no se versiona).

Si algún día hay que mover la base a otro Postgres, este equipo no tiene
`pg_dump`, así que se puede usar el respaldo lógico:

```sh
# 1. Respaldo de la base actual
DATABASE_URL='postgresql://...' BACKUP_LABEL=prod ./scripts/backup_db.sh

# 2. Preparar la base nueva (vacía)
DATABASE_URL='postgresql://...nueva...' backend/.venv/bin/python \
  backend/manage.py migrate

# 3. Restaurar el respaldo
gunzip -c backups/tarifapp-prod-*.json.gz > /tmp/tarifapp.json
DATABASE_URL='postgresql://...nueva...' backend/.venv/bin/python \
  backend/manage.py loaddata /tmp/tarifapp.json
```

Después cambia `DATABASE_URL` en Render y redespliega. Verifica `/api/health`,
el inicio de sesión y una cotización antes de borrar la base anterior. No se
necesita cambiar código.

Para conectar otra base manualmente, define `DATABASE_URL` en **Environment** del
servicio (por ejemplo la cadena interna
`postgresql://usuario:password@host-interno:5432/tarifa`) y redespliega. No es
necesario aprobar el Blueprint pausado: ese Blueprint no reconoce el servicio ya
creado y crearía un servicio duplicado.

El plan gratuito de Render duerme tras un rato sin tráfico: la primera petición
puede tardar en despertar. El servicio de Tarifapp tiene health checks
frecuentes, así que normalmente permanece despierto.

### Frontend en Netlify

1. **Add new site → Import an existing project** y elige el repositorio.
2. Netlify lee `netlify.toml` (build `npm run build`, publish `dist`).
3. En **Site configuration → Environment variables** agrega:
  `PUBLIC_API_URL=https://tu-servicio.onrender.com` y
  `PUBLIC_SITE_URL=https://tu-sitio.netlify.app`.
4. Deploy. Si cambias la URL del backend o del frontend, vuelve a desplegar.

Si Netlify compila sin `PUBLIC_API_URL`, el frontend usa
`https://tarifapp-api-kqfd.onrender.com` como respaldo en producción para no
apuntar a `localhost` (en un teléfono, `localhost` es el propio teléfono y
Safari muestra «Load failed»). Si Render cambia la URL del servicio, actualiza
`src/lib/api.ts` o define `PUBLIC_API_URL` en Netlify y vuelve a desplegar.

### Dominio propio

El sitio ya funciona en `https://tretch.netlify.app`. Para usar un dominio
propio:

1. Compra el dominio. Precios de referencia al 15 de diciembre de 2026:
  `tarifapp.mx` ~USD 35.57 el primer año (renovación ~41.23),
  `tarifapp.com.mx` ~USD 11.33 (renovación ~23.32) y `tarifapp.app` ~USD 8.75
  (renovación ~14.93). `tarifapp.com` ya está registrado por un tercero.
2. En Netlify entra a **Domain management → Add a domain**. Lo más simple es
  usar los nameservers de Netlify y copiarlos en el registrador; si prefieres
  DNS externo, crea el registro que Netlify indique para la raíz y un `CNAME`
  para `www`.
3. En Render → **Environment** cambia `PUBLIC_SITE_URL` al dominio nuevo y
  agrega el dominio a `CORS_ALLOWED_ORIGINS` (con y sin `www`). Guarda y
  redespliega el backend.
4. En Netlify → **Environment variables** cambia `PUBLIC_SITE_URL` al dominio
  nuevo y vuelve a desplegar el frontend.
5. Verifica HTTPS, la redirección de `www` al dominio principal y que Mercado
  Pago regrese a `https://tudominio/cuenta?plan=pro&pago=mp`. El `back_url` se
  arma con `PUBLIC_SITE_URL`, no está fijo en el código.
6. Cuando configures correo, usa `DEFAULT_FROM_EMAIL=Tarifapp
  <noreply@tudominio>` y agrega los registros SPF/DKIM/DMARC del proveedor.

### Soporte y bandeja de contacto

El formulario público está en `/contacto` y guarda cada mensaje en la tabla
`accounts_contactmessage` (nombre, correo, mensaje, página y fecha). También
tiene un campo trampa para bots y límite de 10 envíos por hora por IP.

Para leer y marcar los mensajes:

1. Define `INSIGHTS_TOKEN` en Render con una cadena larga y aleatoria.
2. Abre `/soporte`, pega el token y podrás responder por correo o marcar cada
   mensaje como atendido. La página tiene `noindex` y no está enlazada en el
   sitio.
3. Si configuras correo, agrega `CONTACT_EMAIL=tu-correo@dominio` para recibir
   también un aviso por correo con `Reply-To` del remitente.

Los mensajes se conservan hasta 24 meses. Para aplicar ese plazo ejecuta de
vez en cuando (o programa un cron) contra la base de producción:

```sh
DATABASE_URL='postgresql://...' backend/.venv/bin/python \
  backend/manage.py purge_contact_messages --days 730
```

Usa `--dry-run` para revisar cuántos se borrarían antes de ejecutarlo.

### Respaldos

No hay `pg_dump` instalado en este equipo; el respaldo usa `dumpdata` y detecta
tablas que todavía no existen para poder correr antes de una migración:

```sh
./scripts/backup_db.sh
DATABASE_URL='postgresql://...' BACKUP_LABEL=prod ./scripts/backup_db.sh
```

Los archivos quedan en `backups/` (ignorado por git, permisos `600`). Para
restaurar, descomprime el JSON y ejecuta `manage.py loaddata`; hazlo primero en
una base vacía y revisa el contenido, porque sobrescribe filas con el mismo
`pk`.

### Antes de abrir al público

- Base de datos: ya migrada a Supabase (16 de diciembre de 2026); la instancia
  gratuita anterior `invistudio-db` queda solo como respaldo hasta el 27 de
  diciembre de 2026.
- Correo: Resend ya está configurado en Render. Para enviar a cualquier
  destinatario (no solo a la cuenta dueña) falta verificar el dominio propio en
  Resend y cambiar `DEFAULT_FROM_EMAIL` a una dirección del dominio.
- Confirmar `RATELIMIT_ENABLE=true` y `SECURE_SSL_REDIRECT=true` en Render
  (el código ya los activa por defecto en producción, pero las variables
  existentes pueden desactivarlos).
- Definir `INSIGHTS_TOKEN` para la bandeja de soporte.
- Pedir una revisión final de los textos legales a una persona abogada antes
  de operar a escala; el aviso y los términos cubren el MVP, pero no sustituyen
  una revisión profesional.
- Configurar `MERCADO_PAGO_WEBHOOK_SECRET` con la clave del panel de Mercado
  Pago. Sin ella el webhook no valida HMAC, aunque siempre reconfirma el pago
  contra la API de Mercado Pago antes de activar un plan.
- Hacer una compra real pequeña (Pase de $25) y confirmar la activación, el PDF
  sin marca de agua y el registro en la cuenta.

## Precios

Las tarifas están en MXN y son una referencia para Guadalajara, 2026. No son una
tarifa oficial. Para ajustar el modelo edita
`backend/quotes/pricing.py`: ahí viven las horas por proyecto, las tarifas por
nivel y los factores de complejidad, urgencia, derechos y cliente.

## Tests

```sh
cd backend
python manage.py test
```

La suite cubre precios, cotización anónima, registro/login, perfil, costos,
consentimiento y su retiro, carga, descarga y borrado de CV, exportación de
investigación con redacción de datos, panel interno protegido, recomendaciones
con y sin sesión y revisión legal orientativa (con búsqueda web o fuentes
oficiales locales).
