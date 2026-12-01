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