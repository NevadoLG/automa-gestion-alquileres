"""
Cliente mínimo de la REST API de Supabase (PostgREST).

Solo expone las operaciones que el servidor MCP necesita: lecturas puntuales
y la función transaccional registrar_pago_atomico. No hay SQL libre, ni
UPDATE ni DELETE genéricos.
"""
from __future__ import annotations

import logging
import time

import httpx

log = logging.getLogger("alquileres.supabase")

CAMPOS_CARGO = ("cargo_id,unidad_id,concepto,periodo,monto_esperado,saldo_pendiente,"
                "estado,contrato_id,fecha_emision,fecha_vencimiento")
CAMPOS_PAGO = ("id,cargo_id,unidad_id,concepto,periodo,monto_pagado,medio_pago,"
               "referencia_pago,fecha_pago,comprobante_url,creado_en")
ESTADOS_CON_DEUDA = "(pendiente,parcial,vencido)"


class ErrorSupabase(Exception):
    """Fallo técnico al hablar con Supabase (red, credencial, permisos, 5xx)."""

    def __init__(self, mensaje: str, status: int | None = None):
        super().__init__(mensaje)
        self.status = status


class ClienteSupabase:
    # Igual que el catálogo de E2: 3 intentos con 2 s ante fallos transitorios.
    INTENTOS = 3
    ESPERA_S = 2.0

    def __init__(self, url: str, clave: str, transport: httpx.BaseTransport | None = None):
        import os
        if transport is None and os.getenv("ALQUIGEST_DATA_MODE") == "local":
            from tenant_fixture import transporte_local
            transport = transporte_local()
        headers = {"apikey": clave, "Content-Type": "application/json"}
        if clave.startswith("eyJ"):  # clave JWT antigua (service_role): también va en Authorization
            headers["Authorization"] = f"Bearer {clave}"
        self._http = httpx.Client(base_url=f"{url.rstrip('/')}/rest/v1", headers=headers,
                                  timeout=10.0, transport=transport)

    # ------------------------------------------------------------------ base
    def _pedir(self, metodo: str, ruta: str, **kw):
        ultimo = None
        for intento in range(1, self.INTENTOS + 1):
            try:
                r = self._http.request(metodo, ruta, **kw)
            except httpx.TransportError as e:  # red / timeout: transitorio
                ultimo = ErrorSupabase(f"Sin respuesta de Supabase: {e.__class__.__name__}")
            else:
                if r.status_code < 400:
                    return r.json()
                ultimo = ErrorSupabase(f"Supabase respondió {r.status_code}: {r.text[:200]}",
                                       r.status_code)
                if r.status_code < 500:  # 4xx: no se arregla reintentando
                    break
            log.warning("Intento %d/%d fallido en %s %s: %s", intento, self.INTENTOS,
                        metodo, ruta, ultimo)
            if intento < self.INTENTOS:
                time.sleep(self.ESPERA_S)
        raise ultimo

    # ------------------------------------------------------------- lecturas
    def obtener_cargo(self, cargo_id: str) -> dict | None:
        filas = self._pedir("GET", "/cargos", params={
            "cargo_id": f"eq.{cargo_id}", "select": CAMPOS_CARGO, "limit": "1"})
        return filas[0] if filas else None

    def listar_cargos_pendientes(self, unidad_id: str | None = None, limite: int = 50) -> list[dict]:
        params = {"saldo_pendiente": "gt.0", "estado": f"in.{ESTADOS_CON_DEUDA}",
                  "select": CAMPOS_CARGO, "order": "unidad_id.asc,periodo.asc,concepto.asc",
                  "limit": str(limite)}
        if unidad_id:
            params["unidad_id"] = f"eq.{unidad_id}"
        return self._pedir("GET", "/cargos", params=params)

    def unidad_existe(self, unidad_id: str) -> bool:
        filas = self._pedir("GET", "/cargos", params={
            "unidad_id": f"eq.{unidad_id}", "select": "cargo_id", "limit": "1"})
        return bool(filas)

    def buscar_pagos(self, referencia_pago: str | None = None, cargo_id: str | None = None,
                     limite: int = 20) -> list[dict]:
        params = {"select": CAMPOS_PAGO, "order": "creado_en.desc", "limit": str(limite)}
        if referencia_pago:
            params["referencia_pago"] = f"eq.{referencia_pago}"
        if cargo_id:
            params["cargo_id"] = f"eq.{cargo_id}"
        return self._pedir("GET", "/pagos", params=params)

    def pago_por_clave(self, clave: str) -> dict | None:
        filas = self._pedir("GET", "/pagos", params={
            "clave_idempotencia": f"eq.{clave}", "select": CAMPOS_PAGO, "limit": "1"})
        return filas[0] if filas else None

    # ------------------------------------------------------------- escritura
    def registrar_pago_atomico(self, pago: dict, clave: str) -> dict:
        """Llama a la función SQL que inserta el pago y actualiza el saldo en una transacción.

        Reintentar es seguro: la función es idempotente por clave_idempotencia.
        """
        cuerpo = {
            "p_cargo_id": pago["cargo_id"], "p_unidad_id": pago["unidad_id"],
            "p_concepto": pago["concepto"], "p_periodo": pago["periodo"],
            "p_monto_pagado": pago["monto_pagado"], "p_medio_pago": pago["medio_pago"],
            "p_referencia_pago": pago["referencia_pago"], "p_fecha_pago": pago["fecha_pago"],
            "p_comprobante_url": pago["comprobante_url"], "p_clave": clave,
        }
        return self._pedir("POST", "/rpc/registrar_pago_atomico", json=cuerpo)
