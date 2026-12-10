# LeadHunter AI

MVP inicial de prospección comercial asistida para Lima Metropolitana.

## Incluye
- FastAPI y documentación Swagger.
- Descubrimiento inicial con OpenStreetMap, Nominatim y Overpass.
- Normalización, deduplicación por ID externo y puntuación heurística.
- Grafo inicial de LangGraph.
- Configuración por variables de entorno y Docker.
- Pruebas básicas.

## Ejecutar localmente
Requiere Python 3.12.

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

## Configuración
Copia `.env.example` a `.env`. Configura `NOMINATIM_USER_AGENT` con un contacto real.
Supabase, OpenAI y Telegram quedan preparados como integraciones opcionales.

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

Solo se envían a la IA datos públicos del negocio que vienen de OpenStreetMap.

## Uso responsable de OpenStreetMap
- Solo se aceptan los 43 distritos de Lima Metropolitana (sin tildes ni mayúsculas obligatorias; alias como `SJL`, `SMP`, `Surco`).
  Un distrito desconocido responde 404 sin llamar a ningún servicio externo.
- Cada distrito se geocodifica una sola vez con Nominatim y se guarda en `.cache/geocode.json`.
- Nominatim se llama como máximo una vez cada `NOMINATIM_MIN_INTERVAL_SECONDS` (1,1 s por defecto) y Overpass recibe una consulta a la vez.
- Las búsquedas repetidas se sirven desde caché en memoria durante `SEARCH_CACHE_TTL_SECONDS` (24 h por defecto).
- `NOMINATIM_USER_AGENT` debe llevar un contacto real; si sigue el de ejemplo, la API lo avisa en el log.

## Límites de esta entrega
Todavía no incluye frontend React, integración Google Places/Apify/Hunter,
notificaciones Telegram reales ni contacto automático. La puntuación es una heurística transparente,
no una probabilidad de contratación. Los datos de OpenStreetMap pueden estar incompletos.

Antes de escalar, añadir caché, rate limiting, persistencia, monitorización y respetar los términos
y límites de cada proveedor. Los mensajes comerciales se mantendrán como borradores sujetos a aprobación.
