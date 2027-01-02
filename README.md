# LeadHunter AI

MVP inicial de prospección comercial asistida para Lima Metropolitana.

## Incluye
- FastAPI y documentación Swagger.
- Búsqueda de negocios en Overture Maps (gratis, sin clave) con OpenStreetMap de respaldo, dentro del límite real del distrito.
- Normalización, deduplicación por ID externo y por mismo nombre a menos de 75 m (fusiona los registros repetidos del mismo negocio).
- Puntuación heurística explicada: cada prospecto trae `score_reasons` (de dónde sale cada punto) y `missing_data`.
- Grafo inicial de LangGraph.
- Configuración por variables de entorno y Docker.
- Interfaz web gratuita con Streamlit (`frontend/`).
- Pruebas básicas.

## Ejecutar localmente
Requiere Python 3.12 o 3.13.

```bash
cd backend
python -m venv .venv
# Windows: .venv\\Scripts\\Activate.ps1
# Linux/macOS: source .venv/bin/activate
pip install -e ".[dev]"
uvicorn app.main:app --reload
```

Swagger: http://127.0.0.1:8000/docs

## Primera búsqueda
POST `/api/v1/prospects/search`
```json
{"district":"Los Olivos","category":"all","limit":30}
```

Categorías iniciales: `all`, `restaurant`, `shop`, `healthcare`, `office`, `hotel`.

## De dónde salen los negocios
- **Overture Maps** (fuente principal): datos abiertos y gratuitos, sin clave, que se publican cada mes. Trae
  muchos más teléfonos y redes sociales que OpenStreetMap. DuckDB lee solo la zona del distrito; la primera
  búsqueda de cada distrito tarda cerca de medio minuto y queda guardada `OVERTURE_CACHE_DAYS` días (7) en
  `.cache/overture/`. Solo entran negocios con confianza de `OVERTURE_MIN_CONFIDENCE` (0,7) o más; colegios,
  iglesias y oficinas públicas se descartan.
- **OpenStreetMap** (respaldo): se usa si Overture falla o no tiene datos. `OVERTURE_ENABLED=false` la deja como única fuente.
- Se usa el límite real del distrito, no un rectángulo, para no traer negocios vecinos. La excepción es el
  Cercado de Lima: Nominatim no da su límite y pueden aparecer vecinos.
- Se lee todo el distrito (hasta `DISCOVERY_MAX_RECORDS`, 5000), se eligen los de más puntaje y los empates rotan cada día.

Los datos pueden estar viejos o incompletos: «sin web registrada» significa **por verificar**. Overture se
publica con licencias abiertas (CDLA Permissive 2.0 y Apache 2.0): https://docs.overturemaps.org/attribution/

### Puntaje (máximo 100)
| Regla | Puntos |
|---|---|
| Base | 25 |
| Solo redes sociales o enlaces de contacto (WhatsApp, Google), sin web propia | 30 |
| Sin web registrada | 25 |
| Celular / solo teléfono fijo o correo | 20 / 10 |
| Rubro con demo (comida, belleza, tiendas) / otro rubro | 10 / 5 |
| Tiene dirección | 5 |
| Confianza de la fuente ≥ 0,9 / ≥ 0,8 | 10 / 5 |

## Configuración
Copia `.env.example` a `.env`. Configura `NOMINATIM_USER_AGENT` con un contacto real.
Supabase (leads), IA y Telegram (selección diaria) son opcionales.

## Guardar leads (mini CRM)
Puedes guardar los prospectos de una búsqueda y llevar su estado de venta:
`new` (Nuevo), `contacted`, `no_response` (No hay respuesta), `interested`, `proposal_sent`, `won`, `lost`, `discarded`.

- `POST /api/v1/leads` con `{"prospects": [...]}` (los de la respuesta de búsqueda). Si ya existían, se
  actualizan sus datos y su puntaje, pero se conserva su estado y notas.
- `GET /api/v1/leads?status=contacted&district=Los Olivos` lista los leads.
- `PATCH /api/v1/leads/{external_id}` con `{"lead_status": "contacted", "lead_notes": "..."}`.

**Sin Supabase** los leads se guardan en memoria (se pierden al reiniciar), útil para probar.

**Con Supabase (plan gratis):**
1. Crea un proyecto en https://supabase.com y en el SQL Editor ejecuta, en orden,
   `backend/migrations/0001_initial_schema.sql`, `0002_tenant_security_hardening.sql`, `0003_lead_pipeline.sql`,
   `0004_supabase_auth_access.sql`, `0005_interesados.sql` (personas que piden un servicio en la web de la agencia)
   `0006_daily_selection.sql` (permisos de la selección diaria), `0007_sales_panel.sql` (montos, próximos pasos y
   cobros del panel de ventas de la agencia) y `0008_telegram_answers.sql` (botones de respuesta en Telegram).
2. En `.env` pon `SUPABASE_URL`, `SUPABASE_ANON_KEY` (clave publishable/anon) y, solo en el backend,
   `SUPABASE_SERVICE_ROLE_KEY` (secret). `GET /health/db` confirma que el esquema quedó en `ready`.
3. Crea tu usuario en Supabase (Authentication → Users), luego:
   - `POST /api/v1/auth/login` con tu correo y contraseña → `access_token`.
   - `POST /api/v1/tenants` con `{"name": "Mi Agencia", "slug": "mi-agencia"}` y
     `Authorization: Bearer <access_token>` → devuelve el `id` de tu empresa.
4. En las llamadas a `/leads` envía `Authorization: Bearer <access_token>` y `X-Tenant-Id: <id>`.

Las consultas usan el token del usuario, así que las políticas RLS de Supabase deciden qué puede ver y
editar cada persona (los `viewer` solo leen; nadie ve datos de otra empresa). Ojo: un proyecto gratis
se pausa tras 7 días sin actividad.

## Interesados de la web

La pestaña «Interesados» muestra a quienes llenaron el formulario de la web de la agencia (tabla `interesados`,
migración 0005) y permite cambiar su estado; «Mis leads» sigue siendo para los negocios que encontró Brain.
`GET /api/v1/interesados?estado=new` los lista y `PATCH /api/v1/interesados/{id}` con `{"estado": "contacted"}`
cambia el estado, que es lo único que Brain puede modificar. Necesita Supabase e iniciar sesión.

## Auditoría web gratuita
- `POST /api/v1/prospects/audit` con `{"website": "ejemplo.pe"}` revisa si el sitio responde, si usa HTTPS,
  si se ve en celulares (viewport), cuánto tarda, si tiene botón de WhatsApp, redes sociales, título y
  descripción para Google, formulario de contacto y la plataforma (WordPress, Wix, etc.). Devuelve hallazgos
  y servicios concretos para ofrecer.
- `POST /api/v1/leads/{external_id}/audit` audita el sitio de un lead guardado y guarda el resultado
  (en Supabase va a la tabla `digital_audits`); `GET /api/v1/leads` muestra la última auditoría.
- Opcional: `PAGESPEED_ENABLED=true` agrega el puntaje móvil de Google PageSpeed Insights (gratis; sin clave
  sirve para poco volumen, con `PAGESPEED_API_KEY` gratuita el límite es mayor).
- Por seguridad solo se auditan URLs públicas http(s) en los puertos 80/443; se bloquean `localhost`,
  IPs privadas y redirecciones hacia ellas.

## Solo negocios independientes

Por defecto la búsqueda (`independent_only: true`, casilla «Solo negocios independientes») oculta lo que
ya tiene equipo y web propios:

- rubros corporativos: bancos, cajeros, casas de cambio, grifos, supermercados, tiendas por departamento,
  centros comerciales, cines, operadores de telefonía…;
- negocios a los que la fuente asigna una marca (`brand`), como suele pasar con las cadenas;
- nombres, marcas u operadores de una lista de cadenas y empresas grandes en Perú (BCP, Interbank, Plaza Vea,
  Tottus, Tambo+, Inkafarma, Mifarma, KFC, Bembos, Norky's, Primax, Claro…), en `backend/app/domain/prospects/chains.py`;
- el mismo nombre en 3 o más locales de la misma búsqueda. Con 2 locales no se oculta, pero baja 20 puntos.

Si desmarcas la casilla, las cadenas aparecen con la columna «Tipo» y 40 puntos menos de potencial. ¿Falta una cadena? Añádela a la lista.

## Contactos del negocio y mensaje de venta

En «Mis leads» → «Ficha del lead»:

- **Buscar contactos** (`POST /api/v1/leads/{id}/enrich`): junta los datos públicos del negocio.
  - Su **web**: correos (`mailto:` y texto), teléfonos (`tel:`), WhatsApp (`wa.me`, `api.whatsapp.com`) y redes
    sociales, en la portada y en su página de contacto. Gratis. También guarda la auditoría web.
  - **Google Maps (opcional)** con `GOOGLE_PLACES_API_KEY`: teléfono, web, horario, rating y, si
    `GOOGLE_PLACES_INCLUDE_REVIEWS=true`, hasta 3 reseñas (sin nombres de autores). Una consulta por lead;
    se descarta el resultado si el nombre no coincide o está a más de 500 m. Un contador mensual
    (`.cache/google_places_usage.json`) corta en `GOOGLE_PLACES_MONTHLY_LIMIT` (900) para no pasar el
    gratis (1.000 consultas/mes del SKU Text Search Enterprise en dic. 2026). Los datos de Google se muestran
    al momento pero **no se guardan**: su política solo permite conservar el identificador del lugar (`place_id`).
- **Analizar y crear mensaje** (`POST /api/v1/leads/{id}/sales-brief`): explica de qué trata el negocio, su
  situación digital (sin web, solo redes, web caída, web con problemas…), qué ofrecerle (one page, catálogo con
  pedido por WhatsApp, web empresarial, ficha de Google Maps o automatizaciones simples) y redacta WhatsApp, correo y guion de llamada. Con IA (Groq/Ollama)
  o, sin IA, con una plantilla. Nada se envía solo: el botón de WhatsApp abre el chat con el texto y tú lo envías.

Se guarda en tablas que ya existían (sin migración nueva): contactos en `prospect_sources`
(`source_name = 'lead_enrichment'`) y el análisis en `research_observations` (`'ai_sales_brief'`).
Solo se usan datos que el propio negocio publica, para contacto comercial (Ley 29733).

## IA gratuita (opcional)
Sin configurar nada, la API funciona solo con reglas. Para activar la IA en `.env`:

- **Groq (gratis, en la nube):** crea una clave en https://console.groq.com y pon
  `LLM_PROVIDER=groq` y `LLM_API_KEY=...`. Modelo por defecto: `openai/gpt-oss-120b`.
- **Ollama (gratis, local y privado):** instala Ollama, ejecuta `ollama pull llama3.2` y pon `LLM_PROVIDER=ollama`.
- Cualquier otra API compatible con OpenAI: `LLM_PROVIDER=openai_compatible`, `LLM_BASE_URL`, `LLM_MODEL` y `LLM_API_KEY`.

Con IA activa:
- `POST /api/v1/prospects/search` reescribe el resumen y los servicios recomendados de los
  `LLM_MAX_PROSPECTS` prospectos con más potencial (5 por defecto, para cuidar el límite gratuito).
  Si la IA falla, se conserva el resultado por reglas.
- `POST /api/v1/prospects/outreach-draft` genera un borrador de mensaje (WhatsApp o correo) para un
  prospecto. Siempre queda en `approval_status: "pending"`; nunca se envía solo.

Solo se envían a la IA datos públicos del negocio que vienen de Overture Maps, OpenStreetMap o su propia web.

## Negocios del día por Telegram

`.github/workflows/daily.yml` corre a las 8:07 a. m. de Lima (y a mano en Actions → «Negocios del día» → Run workflow).
Elige un distrito por día y hasta 3 negocios independientes, los guarda en «Mis leads» como «Nuevo» y te los envía,
turnando cuatro situaciones: sin web (por verificar), solo redes, web caída y web con problemas. Si hay menos de 3
buenos, envía menos y lo dice. Los precios y las demos salen de `/catalogo.json` de la web de la agencia.
Nunca escribe a un negocio: tú recibes el borrador y decides.

Mientras un negocio siga en «Nuevo» puede volver a salir. Al cambiar su estado en «Mis leads» (Contactado, Ganado…)
deja de salir; si no quiso, ponlo en «Descartado» y, si quieres, anota el motivo.

- **Prueba en seco** (no envía ni guarda nada, y no descuenta los ya trabajados), desde `backend/`:
  `python -m app.daily --dry-run vista.html`. Con `--district "Comas"` eliges el distrito.
- **Secrets** (Settings → Secrets and variables → Actions): `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`,
  `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `DAILY_TENANT_ID` y `NOMINATIM_USER_AGENT`.
  Para cambiar los distritos crea la *variable* `DAILY_DISTRICTS`. Nominatim suele rechazar a GitHub, así que los
  límites van en `backend/data/district_limits.json` (© colaboradores de OpenStreetMap, ODbL). Para sumar un distrito,
  búscalo una vez en Brain y copia su entrada desde `backend/.cache/geocode.json`.
- Si la tarea falla, llega un aviso por Telegram. Los registros solo muestran cuántos negocios se enviaron.
- El horario de GitHub puede llegar horas tarde. Por eso lo lanza a las 8:07 el Worker de la web de la agencia
  (secreto `GITHUB_TOKEN` en Cloudflare, con permiso Actions solo en este repositorio); el de GitHub queda de respaldo
  y no envía si hoy ya se envió. Además, en repositorios públicos, apaga las tareas programadas tras 60 días sin
  actividad en el repositorio; se vuelven a encender en la pestaña Actions.

## Uso responsable de OpenStreetMap
Si Overpass principal falla (502, 503, 504, 429, timeout o conexión), la búsqueda reintenta en los espejos de
`OVERPASS_FALLBACK_URLS` (por defecto dresel.systems Sudamérica, overpass.private.coffee y maps.mail.ru).
También salta al siguiente si un servidor responde HTML en vez de JSON. Un error 400 (consulta inválida) no se reintenta.
- Solo se aceptan los 43 distritos de Lima Metropolitana (sin tildes ni mayúsculas obligatorias; alias como `SJL`, `SMP`, `Surco`).
  Un distrito desconocido responde 404 sin llamar a ningún servicio externo.
- Cada distrito se geocodifica una sola vez con Nominatim y se guarda en `.cache/geocode.json`.
- Nominatim se llama como máximo una vez cada `NOMINATIM_MIN_INTERVAL_SECONDS` (1,1 s por defecto) y Overpass recibe una consulta a la vez.
- Las búsquedas repetidas se sirven desde caché en memoria durante `SEARCH_CACHE_TTL_SECONDS` (24 h por defecto).
- `NOMINATIM_USER_AGENT` debe llevar un contacto real; si sigue el de ejemplo, la API lo avisa en el log.

## Interfaz web (Streamlit, gratis)
Con el backend encendido, en otra terminal:

```bash
cd frontend
python -m venv .venv
# Windows: .venv\\Scripts\\Activate.ps1
pip install -r requirements.txt
streamlit run streamlit_app.py
```

Se abre en http://localhost:8501. Si el backend no está en `http://localhost:8000`,
define `LEADHUNTER_API_URL` o cámbialo en la barra lateral. Con Docker: `docker compose up`
levanta la API (8000) y la interfaz (8501).

- **Buscar**: distrito, rubro y máximo; tabla ordenada por potencial, mapa y botón para guardar
  los seleccionados o todos. Con IA activada genera borradores de mensaje (no se envían solos).
- **Mis leads**: contadores por estado, cambiar estado y notas en la tabla y auditar la web de un lead.
- **Auditar web**: revisión rápida de cualquier sitio público.

Sin Supabase los leads viven en memoria. Con Supabase, la barra lateral pide iniciar sesión
(usuario creado en Supabase → Authentication → Users) y elegir o crear la empresa.

## Límites de esta entrega
Todavía no incluye notificaciones de Telegram ni la búsqueda automática de cada mañana. Nunca contacta a un negocio por su cuenta. La puntuación es una heurística transparente,
no una probabilidad de contratación. Antes de escalar, añadir monitorización y respetar los términos
y límites de cada proveedor. Los mensajes comerciales se mantendrán como borradores sujetos a aprobación.
