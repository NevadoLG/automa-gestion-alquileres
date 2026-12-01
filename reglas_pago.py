"""
Reglas de negocio del pago · mismas reglas que el workflow E2 de n8n.

Este módulo no hace red ni E/S: solo valida, normaliza y calcula.
Por eso se puede probar sin Supabase y sin modelo.

Equivalencias con E2:
  validar_contrato()          -> nodo «Validar contrato»
  normalizar()                -> nodo «Normalizar y calcular clave»
  clave_idempotencia()        -> nodo «Crypto» (SHA-256 hex)
  verificar_correspondencia() -> nodo «Verificar correspondencia»
"""
from __future__ import annotations

import hashlib
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

CONCEPTOS = ("alquiler", "agua", "luz", "garantia", "ajuste")
MEDIOS_PAGO = ("yape", "plin", "banco", "efectivo", "otro")

# Perú no aplica horario de verano: UTC-5 fijo. Evita depender de la base de
# zonas horarias del sistema (en Windows zoneinfo requiere un paquete extra).
ZONA_LIMA = timezone(timedelta(hours=-5), "America/Lima")

_PERIODO = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
_FECHA = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_URL = re.compile(r"^https?://\S+$", re.IGNORECASE)


def hoy_lima() -> date:
    return datetime.now(ZONA_LIMA).date()


def _texto(valor) -> bool:
    return isinstance(valor, str) and valor.strip() != ""


def _monto_valido(valor) -> bool:
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return False
    try:
        d = Decimal(str(valor))
    except InvalidOperation:
        return False
    return d.is_finite() and d > 0 and d.as_tuple().exponent >= -2


def validar_contrato(datos: dict) -> list[str]:
    """Devuelve la lista de errores del contrato de entrada (vacía si es válido).

    Mismos campos, reglas y mensajes que el nodo «Validar contrato» de E2.
    """
    errores: list[str] = []

    if not _texto(datos.get("cargo_id")):
        errores.append("cargo_id es obligatorio y debe ser texto no vacío")
    if not _texto(datos.get("unidad_id")):
        errores.append("unidad_id es obligatorio y debe ser texto no vacío")

    concepto = datos.get("concepto")
    if not isinstance(concepto, str) or concepto.strip().lower() not in CONCEPTOS:
        errores.append("concepto debe ser: alquiler, agua, luz, garantia o ajuste")

    periodo = datos.get("periodo")
    if not isinstance(periodo, str) or not _PERIODO.match(periodo):
        errores.append("periodo debe tener formato AAAA-MM")

    if not _monto_valido(datos.get("monto_pagado")):
        errores.append("monto_pagado debe ser un número mayor que 0 y tener máximo 2 decimales")

    medio = datos.get("medio_pago")
    if not isinstance(medio, str) or medio.strip().lower() not in MEDIOS_PAGO:
        errores.append("medio_pago debe ser: yape, plin, banco, efectivo u otro")

    ref = datos.get("referencia_pago")
    if not isinstance(ref, str) or not (1 <= len(ref.strip()) <= 80):
        errores.append("referencia_pago es obligatoria y debe tener entre 1 y 80 caracteres")

    fecha = datos.get("fecha_pago")
    if not isinstance(fecha, str) or not _FECHA.match(fecha):
        errores.append("fecha_pago debe tener formato AAAA-MM-DD")
    else:
        try:
            if date.fromisoformat(fecha) > hoy_lima():
                errores.append("fecha_pago no puede ser una fecha futura")
        except ValueError:
            errores.append("fecha_pago no es una fecha válida")

    url = datos.get("comprobante_url")
    if url not in (None, "") and (not isinstance(url, str) or not _URL.match(url.strip())):
        errores.append("comprobante_url debe ser una URL válida cuando se informa")

    return errores


def normalizar(datos: dict) -> dict:
    """Normalización temprana, igual que E2. Supone un contrato ya válido."""
    return {
        "cargo_id": datos["cargo_id"].strip().upper(),
        "unidad_id": datos["unidad_id"].strip().upper(),
        "concepto": datos["concepto"].strip().lower(),
        "periodo": datos["periodo"].strip(),
        "monto_pagado": f"{Decimal(str(datos['monto_pagado'])).quantize(Decimal('0.01'))}",
        "medio_pago": datos["medio_pago"].strip().lower(),
        "referencia_pago": datos["referencia_pago"].strip().upper(),
        "fecha_pago": datos["fecha_pago"].strip(),
        "comprobante_url": (datos.get("comprobante_url") or "").strip(),
    }


def clave_idempotencia(pago: dict) -> str:
    """SHA-256 hex de «cargo_id|referencia_pago|monto_pagado» (contenido de negocio).

    Produce exactamente la misma clave que E2, de modo que un pago registrado
    por n8n se reconoce como duplicado en S05 y viceversa.
    """
    base = f"{pago['cargo_id']}|{pago['referencia_pago']}|{pago['monto_pagado']}"
    return hashlib.sha256(base.encode("utf-8")).hexdigest()


def centimos(valor) -> int:
    """Convierte un monto (número o texto como "80.00") a céntimos enteros."""
    return int((Decimal(str(valor)) * 100).to_integral_value())


def verificar_correspondencia(cargo: dict, pago: dict) -> dict:
    """Compara el pago normalizado con el cargo real (nodo «Verificar correspondencia»)."""
    errores: list[str] = []
    for campo in ("cargo_id", "unidad_id", "concepto", "periodo"):
        if str(cargo.get(campo)) != pago[campo]:
            errores.append(f"{campo} no coincide")

    monto, saldo = centimos(pago["monto_pagado"]), centimos(cargo["saldo_pendiente"])
    if monto > saldo:
        errores.append("monto_pagado supera el saldo pendiente")
    if cargo.get("estado") == "pagado":
        errores.append("el cargo ya se encuentra pagado")

    return {
        "valido": not errores,
        "errores": errores,
        "completo": monto == saldo,
        "saldo_actual": f"{Decimal(saldo) / 100:.2f}",
        "saldo_resultante": f"{Decimal(saldo - monto) / 100:.2f}",
    }


def texto_reglas() -> str:
    """Contenido del recurso MCP alquileres://reglas-pago (solo lectura, sin secretos)."""
    return f"""REGLAS DE PAGO · Sistema de gestión de alquileres (mismas reglas que E2)

Campos del pago:
- cargo_id, unidad_id: texto obligatorio. Formato real: cargo «ALQ-202611-DEP-201», unidad «DEP-201» o «HAB-02».
- concepto: {", ".join(CONCEPTOS)}.
- periodo: AAAA-MM.
- monto_pagado: número > 0 con máximo 2 decimales.
- medio_pago: {", ".join(MEDIOS_PAGO)}.
- referencia_pago: 1 a 80 caracteres; debe ser la misma si el pago se reenvía.
- fecha_pago: AAAA-MM-DD; no puede ser posterior a hoy en Lima ({hoy_lima().isoformat()}).
- comprobante_url: opcional; si se informa, URL http(s).

Idempotencia: clave SHA-256 de «cargo_id|referencia_pago|monto_pagado» normalizados.
Un pago con la misma clave no se registra dos veces.

Correspondencia: unidad, concepto y periodo deben coincidir con el cargo.
El monto no puede superar el saldo pendiente. Un cargo en estado «pagado» no admite pagos.
Un cargo «vencido» sí admite pagos.

Resultado: si el monto es igual al saldo, el cargo queda «pagado» con saldo 0;
si es menor, queda «parcial» con el saldo restante.

Registro: siempre en dos pasos. preparar_registro_pago devuelve un resumen y un
testigo; solo después de que la persona apruebe se usa confirmar_registro_pago.
"""
