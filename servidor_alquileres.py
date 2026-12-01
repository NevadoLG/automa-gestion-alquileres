"""
Servidor MCP · Gestión de pagos de alquiler
Expone el dominio de alquileres como capacidades que un agente puede usar:
cinco herramientas y un recurso. Aplica las mismas reglas que el workflow E2.

Ejecutar solo:  python servidor_alquileres.py
(normalmente lo lanza el agente o probar_servidor.py por stdio)

IMPORTANTE: con transporte stdio la salida estándar es el canal del protocolo.
Todo registro va a stderr mediante logging; nunca usar print() aquí.
"""
from __future__ import annotations

import json
import logging
import os
import secrets
import sys
import time
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

import reglas_pago as reglas
from supabase_rest import ClienteSupabase, ErrorSupabase

BASE = Path(__file__).resolve().parent
# El cliente MCP lanza este proceso con un entorno reducido: se carga .env desde aquí.
load_dotenv(BASE / ".env")

logging.basicConfig(stream=sys.stderr, level=os.getenv("NIVEL_LOG", "INFO"),
                    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)  # evita registrar cada URL consultada
log = logging.getLogger("alquileres.servidor")

mcp = FastMCP("alquileres")

VIGENCIA_TESTIGO_S = 10 * 60
ARCHIVO_TESTIGOS = Path(os.getenv("ESTADO_DIR", BASE / ".estado")) / "testigos.json"

FALLO_TECNICO = {
    "ok": False,
    "error": "Fallo técnico al comunicarse con la base de datos.",
    "que_hacer": ("No reintentar en bucle. Informar a la persona que el sistema no está "
                  "disponible y escalar a revisión humana con la consulta original."),
    "escalar": True,  # el agente escala por código, no por criterio del modelo
}

_cliente: ClienteSupabase | None = None


def db() -> ClienteSupabase:
    global _cliente
    if _cliente is None:
        url, clave = os.getenv("SUPABASE_URL"), os.getenv("SUPABASE_KEY")
        if not url or not clave:
            raise ErrorSupabase("Faltan SUPABASE_URL o SUPABASE_KEY en el archivo .env")
        _cliente = ClienteSupabase(url, clave)
    return _cliente


def _error(error: str, que_hacer: str, **extra) -> dict:
    return {"ok": False, "error": error, "que_hacer": que_hacer, **extra}


# ---------------------------------------------------------------------------
# Testigos de un solo uso (confirmación en dos pasos, diapositiva 28)
# Se guardan en un archivo local porque el cliente MCP puede abrir un proceso
# nuevo del servidor en cada llamada: un testigo en memoria se perdería.
# ---------------------------------------------------------------------------
def _leer_testigos() -> dict:
    try:
        datos = json.loads(ARCHIVO_TESTIGOS.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}
    ahora = time.time()
    return {k: v for k, v in datos.items() if v["expira"] > ahora}  # purga vencidos


def _guardar_testigos(datos: dict) -> None:
    ARCHIVO_TESTIGOS.parent.mkdir(parents=True, exist_ok=True)
    tmp = ARCHIVO_TESTIGOS.with_suffix(".tmp")
    tmp.write_text(json.dumps(datos, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(ARCHIVO_TESTIGOS)


def _emitir_testigo(pago: dict, clave: str) -> tuple[str, float]:
    testigos = _leer_testigos()
    testigo = "TST-" + secrets.token_hex(4).upper()
    expira = time.time() + VIGENCIA_TESTIGO_S
    testigos[testigo] = {"pago": pago, "clave": clave, "expira": expira}
    _guardar_testigos(testigos)
    return testigo, expira


def _consumir_testigo(testigo: str) -> None:
    testigos = _leer_testigos()
    testigos.pop(testigo, None)
    _guardar_testigos(testigos)


# ---------------------------------------------------------------------------
# Herramientas de lectura
# ---------------------------------------------------------------------------
@mcp.tool()
def consultar_cargo(cargo_id: str) -> dict:
    """Devuelve los datos de UN cargo: unidad, concepto, periodo, monto esperado, saldo y estado.

    Usar cuando el usuario mencione un cargo concreto (por ejemplo «ALQ-202611-DEP-201»)
    o antes de preparar un pago, para conocer el saldo real.
    NO usar para buscar por unidad: para eso está listar_cargos_pendientes.
    NO afirmar ningún saldo sin haberlo consultado aquí.
    Solo lee; no modifica nada.

    cargo_id: identificador del cargo, formato CONCEPTO-AAAAMM-UNIDAD (ej. AGU-202611-DEP-101).
    """
    cid = (cargo_id or "").strip().upper()
    if not cid:
        return _error("No se indicó cargo_id.",
                      "Pedir al usuario el cargo o usar listar_cargos_pendientes con su unidad.")
    try:
        cargo = db().obtener_cargo(cid)
    except ErrorSupabase as e:
        log.error("consultar_cargo(%s): %s", cid, e)
        return FALLO_TECNICO
    if cargo is None:
        return _error(f"El cargo {cid} no existe.",
                      "Verificar el cargo_id con el usuario o usar listar_cargos_pendientes "
                      "para ver los cargos con deuda. No inventar datos del cargo.")
    return {"ok": True, "cargo": cargo}


@mcp.tool()
def listar_cargos_pendientes(unidad_id: str | None = None) -> dict:
    """Lista los cargos con saldo por pagar (estados pendiente, parcial o vencido).

    Usar cuando el usuario pregunte qué debe una unidad (ej. «¿Qué debe el DEP-101?»)
    o qué cargos están pendientes en general. Sin unidad_id lista todas las unidades.
    NO usar para ver el detalle de un cargo ya identificado: usar consultar_cargo.
    NO sumar ni inventar deudas que no aparezcan en la lista: si viene vacía, no hay deuda.
    Solo lee; no modifica nada.

    unidad_id: opcional. Formato DEP-101 … DEP-402, HAB-01 o HAB-02.
    """
    uid = (unidad_id or "").strip().upper() or None
    try:
        cargos = db().listar_cargos_pendientes(uid)
        if uid and not cargos and not db().unidad_existe(uid):
            return _error(f"La unidad {uid} no tiene cargos registrados.",
                          "Confirmar la unidad con el usuario. Las unidades usan el formato "
                          "DEP-101 … DEP-402, HAB-01, HAB-02. No inventar una deuda.")
    except ErrorSupabase as e:
        log.error("listar_cargos_pendientes(%s): %s", uid, e)
        return FALLO_TECNICO
    total = sum(reglas.centimos(c["saldo_pendiente"]) for c in cargos)
    return {"ok": True, "unidad_id": uid, "cantidad": len(cargos),
            "total_pendiente": f"{total / 100:.2f}", "cargos": cargos}


@mcp.tool()
def buscar_pago(referencia_pago: str | None = None, cargo_id: str | None = None) -> dict:
    """Busca pagos ya registrados por referencia de operación, por cargo, o por ambos.

    Usar para responder si un pago existe (ej. «¿Existe un pago con referencia YP-849217?»)
    o para ver los abonos hechos a un cargo.
    NO usar para registrar pagos: para eso está preparar_registro_pago.
    NO concluir que un pago existe si la lista viene vacía: significa que no está registrado.
    Solo lee; no modifica nada.

    referencia_pago: código de la operación (yape, plin, banco…). cargo_id: opcional.
    Debe indicarse al menos uno de los dos.
    """
    ref = (referencia_pago or "").strip().upper() or None
    cid = (cargo_id or "").strip().upper() or None
    if not ref and not cid:
        return _error("No se indicó referencia_pago ni cargo_id.",
                      "Pedir al usuario la referencia de la operación o el cargo.")
    try:
        pagos = db().buscar_pagos(ref, cid)
    except ErrorSupabase as e:
        log.error("buscar_pago(%s, %s): %s", ref, cid, e)
        return FALLO_TECNICO
    return {"ok": True, "referencia_pago": ref, "cargo_id": cid,
            "cantidad": len(pagos), "pagos": pagos}


# ---------------------------------------------------------------------------
# Registro en dos pasos
# ---------------------------------------------------------------------------
@mcp.tool()
def preparar_registro_pago(cargo_id: str, unidad_id: str, concepto: str, periodo: str,
                           monto_pagado: float, medio_pago: str, referencia_pago: str,
                           fecha_pago: str, comprobante_url: str | None = None) -> dict:
    """PASO 1 de 2 para registrar un pago. Valida todo y devuelve un resumen y un testigo.
    NO registra nada todavía.

    Aplica las reglas de E2: contrato de datos, pago duplicado (idempotencia),
    existencia del cargo, correspondencia (unidad, concepto, periodo), que el monto
    no supere el saldo y que el cargo no esté pagado.

    Usar solo cuando el usuario haya dado TODOS los datos del pago.
    NO usar para consultar saldos: para eso está consultar_cargo.
    NO completar datos faltantes por suposición (referencia, fecha, medio): pedirlos.
    Si devuelve ok=true, mostrar el resumen a la persona y esperar su aprobación
    antes de usar confirmar_registro_pago.

    periodo: AAAA-MM. fecha_pago: AAAA-MM-DD. monto_pagado: número con hasta 2 decimales.
    concepto: alquiler|agua|luz|garantia|ajuste. medio_pago: yape|plin|banco|efectivo|otro.
    """
    entrada = {"cargo_id": cargo_id, "unidad_id": unidad_id, "concepto": concepto,
               "periodo": periodo, "monto_pagado": monto_pagado, "medio_pago": medio_pago,
               "referencia_pago": referencia_pago, "fecha_pago": fecha_pago,
               "comprobante_url": comprobante_url}

    errores = reglas.validar_contrato(entrada)
    if errores:
        return _error("El pago no cumple el contrato de entrada.",
                      "Pedir al usuario que corrija o complete estos datos. No inventar "
                      "valores. Las reglas están en el recurso alquileres://reglas-pago.",
                      detalle=errores)

    pago = reglas.normalizar(entrada)
    clave = reglas.clave_idempotencia(pago)
    try:
        existente = db().pago_por_clave(clave)
        if existente:
            return _error("Este pago ya está registrado (misma clave de idempotencia).",
                          "No volver a registrarlo. Informar al usuario los datos del pago "
                          "existente.", duplicado=True, pago_existente=existente)

        cargo = db().obtener_cargo(pago["cargo_id"])
    except ErrorSupabase as e:
        log.error("preparar_registro_pago(%s): %s", pago["cargo_id"], e)
        return FALLO_TECNICO

    if cargo is None:
        return _error(f"El cargo {pago['cargo_id']} no existe.",
                      "Verificar el cargo_id con el usuario o usar listar_cargos_pendientes "
                      "con su unidad. No registrar contra un cargo supuesto.")

    v = reglas.verificar_correspondencia(cargo, pago)
    if not v["valido"]:
        return _error("El pago no corresponde al cargo y no puede registrarse.",
                      "No registrar. Solicitar aclaración al usuario sobre los datos que no "
                      "coinciden; si no se puede resolver, derivar a revisión humana.",
                      detalle=v["errores"], cargo=cargo)

    testigo, expira = _emitir_testigo(pago, clave)
    hora = datetime.fromtimestamp(expira, reglas.ZONA_LIMA).strftime("%H:%M")
    log.info("Testigo %s emitido para %s por %s", testigo, pago["cargo_id"], pago["monto_pagado"])
    return {
        "ok": True,
        "requiere_confirmacion": True,
        "testigo": testigo,
        "vence_a_las": f"{hora} (hora de Lima)",
        "resumen": {
            **pago,
            "tipo_pago": "completo" if v["completo"] else "parcial",
            "saldo_actual": v["saldo_actual"],
            "saldo_resultante": v["saldo_resultante"],
            "estado_resultante": "pagado" if v["completo"] else "parcial",
        },
        "que_hacer": ("Mostrar este resumen a la persona y pedir su aprobación explícita. "
                      "Solo si aprueba, llamar a confirmar_registro_pago con este testigo."),
    }


_MENSAJES_RPC = {
    "CARGO_NO_EXISTE": ("El cargo ya no existe.", "Volver a consultar el cargo y avisar al usuario."),
    "NO_CORRESPONDE": ("El pago no corresponde al cargo.",
                       "No registrar. Solicitar aclaración o derivar a revisión humana."),
    "CARGO_PAGADO": ("El cargo quedó pagado antes de confirmar.",
                     "No registrar. Informar al usuario y consultar el cargo."),
    "MONTO_SUPERA_SALDO": ("El saldo cambió y el monto ahora lo supera.",
                           "Consultar el cargo y preparar el registro de nuevo con el saldo real."),
}


@mcp.tool()
def confirmar_registro_pago(testigo: str) -> dict:
    """PASO 2 de 2. REGISTRA EL PAGO Y ACTUALIZA EL SALDO. ESTA HERRAMIENTA MODIFICA DATOS.

    Usar solo después de preparar_registro_pago y solo si la persona aprobó
    explícitamente el resumen mostrado.
    NO usar sin un testigo devuelto por preparar_registro_pago: no inventar testigos.
    NO usar dos veces para la misma solicitud: el testigo es de un solo uso.

    testigo: valor exacto devuelto por preparar_registro_pago (formato TST-XXXXXXXX).
    """
    t = (testigo or "").strip().upper()
    registro = _leer_testigos().get(t)
    if registro is None:
        return _error("El testigo no existe, ya fue usado o venció (10 minutos).",
                      "Volver a llamar a preparar_registro_pago y pedir de nuevo la aprobación. "
                      "No inventar testigos.")

    try:
        r = db().registrar_pago_atomico(registro["pago"], registro["clave"])
    except ErrorSupabase as e:  # el testigo se conserva: se puede reintentar sin duplicar
        log.error("confirmar_registro_pago(%s): %s", t, e)
        return FALLO_TECNICO

    _consumir_testigo(t)
    if r.get("ok") and r.get("duplicado"):
        return {"ok": True, "duplicado": True, "pago_id": r.get("pago_id"),
                "mensaje": "El pago ya estaba registrado; no se creó otro registro.",
                "que_hacer": "Informar al usuario que el pago ya existía."}
    if r.get("ok"):
        log.info("Pago %s registrado con testigo %s", r.get("pago_id"), t)
        return {"ok": True, "pago_id": r.get("pago_id"), "cargo_id": r.get("cargo_id"),
                "saldo_pendiente": r.get("saldo_pendiente"), "estado": r.get("estado"),
                "mensaje": "Pago registrado y saldo actualizado."}

    error, que_hacer = _MENSAJES_RPC.get(r.get("codigo"),
                                         ("La base de datos rechazó el registro.",
                                          "Escalar a revisión humana."))
    escalar = r.get("codigo") not in _MENSAJES_RPC
    return _error(error, que_hacer, codigo=r.get("codigo"), **({"escalar": True} if escalar else {}))


# ---------------------------------------------------------------------------
# Recurso (solo lectura, sin efectos)
# ---------------------------------------------------------------------------
@mcp.resource("alquileres://reglas-pago")
def reglas_de_pago() -> str:
    """Reglas de validación, idempotencia y tratamiento de pagos completos y parciales."""
    return reglas.texto_reglas()


if __name__ == "__main__":
    mcp.run()
