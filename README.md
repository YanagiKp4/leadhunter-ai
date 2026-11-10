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
Requiere Python 3.11+.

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

## Límites de esta entrega
Todavía no incluye frontend React, agentes IA conectados a modelos, integración Google Places/Apify/Hunter,
notificaciones Telegram reales ni contacto automático. La puntuación es una heurística transparente,
no una probabilidad de contratación. Los datos de OpenStreetMap pueden estar incompletos.

Antes de escalar, añadir caché, rate limiting, persistencia, monitorización y respetar los términos
y límites de cada proveedor. Los mensajes comerciales se mantendrán como borradores sujetos a aprobación.
