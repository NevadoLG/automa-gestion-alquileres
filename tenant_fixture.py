"""Dataset ficticio e independiente; adaptador de lectura para el segundo tenant."""
from __future__ import annotations
import httpx
import hashlib

CARGOS = (
    dict(cargo_id='SUR-ALQ-101', unidad_id='DEP-101', concepto='alquiler', periodo='2026-11', monto_esperado=820.0, saldo_pendiente=820.0, estado='vencido', contrato_id='SUR-C01', fecha_emision='2026-11-01', fecha_vencimiento='2026-11-05'),
    dict(cargo_id='SUR-AGU-101', unidad_id='DEP-101', concepto='agua', periodo='2026-11', monto_esperado=39.5, saldo_pendiente=39.5, estado='pendiente', contrato_id='SUR-C01', fecha_emision='2026-11-01', fecha_vencimiento='2026-11-30'),
    dict(cargo_id='SUR-ALQ-102', unidad_id='DEP-102', concepto='alquiler', periodo='2026-11', monto_esperado=760.0, saldo_pendiente=260.0, estado='parcial', contrato_id='SUR-C02', fecha_emision='2026-11-01', fecha_vencimiento='2026-11-05'),
)
PAGOS = (dict(id=1,cargo_id='SUR-ALQ-102',unidad_id='DEP-102',concepto='alquiler',periodo='2026-11',monto_pagado=500.0,medio_pago='yape',referencia_pago='SUR-REF-001',fecha_pago='2026-11-04',comprobante_url=None,creado_en='2026-11-04T12:00:00Z',clave_idempotencia=hashlib.sha256(b'SUR-ALQ-102|SUR-REF-001|500.00').hexdigest()),)

def _handle(request: httpx.Request) -> httpx.Response:
    if request.method != 'GET':
        return httpx.Response(403, json={'message':'El espacio de práctica es de solo lectura'})
    path=request.url.path
    rows=CARGOS if path=='/rest/v1/cargos' else PAGOS if path=='/rest/v1/pagos' else None
    if rows is None:
        return httpx.Response(404,json={'message':'Recurso no disponible'})
    p=request.url.params
    rows=list(rows)
    for field in ('cargo_id','unidad_id','referencia_pago','clave_idempotencia'):
        if field in p:
            v=p[field]
            if not v.startswith('eq.'):
                return httpx.Response(400,json={'message':'Filtro no soportado'})
            rows=[r for r in rows if r.get(field)==v[3:]]
    if p.get('saldo_pendiente')=='gt.0': rows=[r for r in rows if r.get('saldo_pendiente',0)>0]
    if p.get('estado')=='in.(pendiente,parcial,vencido)': rows=[r for r in rows if r.get('estado') in ('pendiente','parcial','vencido')]
    if path.endswith('/cargos'): rows.sort(key=lambda r:(r['unidad_id'],r['periodo'],r['concepto']))
    else: rows.sort(key=lambda r:r['creado_en'],reverse=True)
    try: limit=min(50,max(0,int(p.get('limit','50'))))
    except ValueError: return httpx.Response(400,json={'message':'Límite inválido'})
    fields=p.get('select','*').split(',')
    return httpx.Response(200,json=[dict(r) if fields==['*'] else {k:r.get(k) for k in fields} for r in rows[:limit]])

def transporte_local():
    return httpx.MockTransport(_handle)
