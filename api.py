from uuid import uuid4
from pathlib import Path
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from langchain_mcp_adapters.client import MultiServerMCPClient

from agente_alquileres import (
    SERVIDORES,
    cargar_herramientas,
    crear_modelo
)

from multiagente.supervisor import (
    crear_sistema,
    atender_multiagente
)

app = FastAPI(
    title="AlquiGest AI",
    description="Sistema inteligente de gestion de alquileres",
    version="1.0.0"
)


class Consulta(BaseModel):
    unidad_id: str = Field(
        min_length=1,
        max_length=40,
        pattern=r"^[A-Z0-9-]+$"
    )


WEB_DIR = Path(__file__).resolve().parent / "web"

app.mount(
    "/static",
    StaticFiles(directory=WEB_DIR),
    name="static"
)

@app.get("/")
async def inicio():
    return FileResponse(WEB_DIR / "landing.html")

@app.get("/app")
async def panel_aplicacion():
    return FileResponse(WEB_DIR / "index.html")


@app.get("/api/health")
async def health():
    return {"status": "ok"}


@app.post("/api/consulta")
async def consultar(datos: Consulta):
    try:
        cliente = MultiServerMCPClient(SERVIDORES)

        herramientas = await cargar_herramientas(
            cliente, mostrar=False
        )

        modelo, respaldo, nombre = crear_modelo()

        sistema = crear_sistema(
            modelo, herramientas, respaldo
        )

        resultado = await atender_multiagente(
            sistema,
            f"Que debe la unidad {datos.unidad_id}?",
            str(uuid4()),
            aprobar=lambda accion, resumen: False
        )

        if resultado.get("cortado"):
            raise HTTPException(
                status_code=502,
                detail="No se pudo completar la consulta"
            )

        return {
            "respuesta": resultado["respuesta"],
            "ruta": resultado.get("destino"),
            "modelo_configurado": nombre
        }

    except HTTPException:
        raise
    except Exception:
        raise HTTPException(
            status_code=500,
            detail="Error interno del sistema"
        )

# --- ALQUIGEST N8N DEMO ---
import json as _n8n_json
import os as _n8n_os
from pathlib import Path as _N8nPath
from typing import Literal as _N8nLiteral
from urllib.request import Request as _N8nRequest, urlopen as _n8n_open
from urllib.error import HTTPError as _N8nHTTPError, URLError as _N8nURLError
from fastapi import HTTPException as _N8nException
from pydantic import BaseModel as _N8nBase

class DemoPago(_N8nBase):
    escenario: _N8nLiteral["completo", "parcial", "incidencia", "duplicado"]

@app.post("/api/n8n/{flujo}")
def ejecutar_n8n_demo(flujo: _N8nLiteral["e2", "e3"], datos: DemoPago):
    base = _n8n_os.getenv("N8N_BASE_URL", "http://host.docker.internal:5678"
        if _N8nPath("/.dockerenv").exists() else "http://127.0.0.1:5678")
    url = base.rstrip("/") + "/webhook/alquigest-demo-" + flujo
    req = _N8nRequest(url, data=_n8n_json.dumps({"escenario": datos.escenario}).encode("utf-8"),
                       headers={"Content-Type": "application/json"}, method="POST")
    try:
        with _n8n_open(req, timeout=90) as r:
            status, raw = r.status, r.read()
    except _N8nHTTPError as e:
        status, raw = e.code, e.read()
        if status == 404:
            raise _N8nException(502, "El workflow DEMO no esta publicado en n8n.")
    except (_N8nURLError, TimeoutError, OSError):
        raise _N8nException(502, "No se pudo contactar con n8n local.")
    try:
        result = _n8n_json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeError):
        raise _N8nException(502, "n8n no devolvio una respuesta JSON valida.")
    return {"modo": "DEMO: sin escrituras", "workflow": flujo.upper(),
            "http_n8n": status, "resultado": result}

# ALQUIGEST OPERATIONS V2
from operaciones_api import router as operaciones_router
app.include_router(operaciones_router)

# ALQUIGEST CHAT V4
from chat_api import router as chat_router
app.include_router(chat_router)

# ALQUIGEST DEEP HITL V5
from deep_api import router as deep_router
app.include_router(deep_router)
