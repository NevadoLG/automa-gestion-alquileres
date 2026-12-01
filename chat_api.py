"""Chat conversacional local: LangGraph, memoria temporal y aprobación denegada."""
import asyncio
import time
from dataclasses import dataclass, field
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from langchain_mcp_adapters.client import MultiServerMCPClient
from agente_alquileres import SERVIDORES, cargar_herramientas, crear_modelo
from multiagente.supervisor import crear_sistema, atender_multiagente

router = APIRouter(prefix="/api", tags=["Asistente conversacional"])

class MensajeChat(BaseModel):
    mensaje: str = Field(min_length=1, max_length=1500)
    conversacion: UUID

@dataclass
class Sesion:
    grafo: object
    modelo: str
    ultima: float = field(default_factory=time.monotonic)
    turnos: int = 0
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

sesiones: dict[str, Sesion] = {}
# Aplicación local de un solo proceso; memoria no persistente.
limite_sesiones = 12
limite_turnos = 15
caducidad_s = 1800
creacion = asyncio.Lock()

async def sesion_para(clave):
    async with creacion:
        ahora = time.monotonic()
        for k, s in list(sesiones.items()):
            if not s.lock.locked() and ahora - s.ultima > caducidad_s:
                sesiones.pop(k, None)
        s = sesiones.get(clave)
        if s is None:
            if len(sesiones) >= limite_sesiones:
                libres = [(k, v) for k, v in sesiones.items() if not v.lock.locked()]
                if not libres:
                    raise HTTPException(429, "El asistente está ocupado. Intenta de nuevo.")
                sesiones.pop(min(libres, key=lambda kv: kv[1].ultima)[0])
            herramientas = await cargar_herramientas(MultiServerMCPClient(SERVIDORES), mostrar=False)
            modelo, respaldo, nombre = crear_modelo()
            s = Sesion(crear_sistema(modelo, herramientas, respaldo), nombre)
            sesiones[clave] = s
        s.ultima = time.monotonic()
        return s

@router.post("/chat")
async def chat(datos: MensajeChat):
    texto = datos.mensaje.strip()
    if not texto:
        raise HTTPException(422, "Escribe una consulta.")
    clave = str(datos.conversacion)
    try:
        s = await sesion_para(clave)
        async with s.lock:
            if s.turnos >= limite_turnos:
                raise HTTPException(409, "Inicia una nueva conversación para continuar.")
            s.turnos += 1
            try:
                resultado = await atender_multiagente(s.grafo, texto, clave,
                    aprobar=lambda accion, resumen: False)
            finally:
                s.ultima = time.monotonic()
            if resultado.get("cortado"):
                return {"respuesta": "No pude completar la consulta. Comprueba la conexión y vuelve a intentarlo.",
                        "ruta": None, "modelo_configurado": s.modelo, "completado": False}
            respuesta = resultado.get("respuesta") or "No obtuve una respuesta. Intenta reformular la consulta."
            return {"respuesta": respuesta, "ruta": resultado.get("destino"),
                    "modelo_configurado": s.modelo, "completado": True}
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(503, "No se pudo conectar con el asistente. Intenta nuevamente.")
