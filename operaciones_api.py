"""Operaciones de lectura y prevalidación. No expone una ruta de escritura."""
import os
from typing import Literal
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
import agente_alquileres as agente
import config_llm as config
import reglas_pago as reglas
from servidor_alquileres import db
from supabase_rest import ErrorSupabase
from multiagente.agentes import HERRAMIENTAS_PERMITIDAS
from multiagente.prompts import VERSION_PROMPTS

router = APIRouter(prefix='/api/operaciones', tags=['Operaciones'])

class Pago(BaseModel):
    cargo_id: str = Field(min_length=1, max_length=80)
    unidad_id: str = Field(min_length=1, max_length=40)
    concepto: Literal['alquiler','agua','luz','garantia','ajuste']
    periodo: str = Field(pattern=r'^\d{4}-\d{2}$')
    monto_pagado: float = Field(gt=0, allow_inf_nan=False)
    medio_pago: Literal['yape','plin','banco','efectivo','otro']
    referencia_pago: str = Field(min_length=1,max_length=80)
    fecha_pago: str = Field(pattern=r'^\d{4}-\d{2}-\d{2}$')
    comprobante_url: None = None

CAMPOS_CARGO = ('cargo_id','unidad_id','concepto','periodo','monto_esperado','saldo_pendiente','estado','fecha_vencimiento')
CAMPOS_PAGO = ('cargo_id','unidad_id','concepto','periodo','monto_pagado','medio_pago','referencia_pago','fecha_pago')

def seleccionar(datos, campos):
    return {k: datos.get(k) for k in campos}

def error_bd():
    return HTTPException(503, 'No fue posible consultar la base de datos.')

@router.get('/cargos')
def cargos(unidad: str = Query(min_length=1,max_length=40,pattern=r'^[A-Za-z0-9-]+$')):
    try:
        filas = db().listar_cargos_pendientes(unidad.upper())
        existe = bool(filas) or db().unidad_existe(unidad.upper())
    except ErrorSupabase:
        raise error_bd()
    return {'existe':existe, 'cargos':[seleccionar(f,CAMPOS_CARGO) for f in filas],
            'total_pendiente_listado':f'{sum(reglas.centimos(f["saldo_pendiente"]) for f in filas)/100:.2f}', 'limite':50}

@router.get('/pagos')
def pagos(referencia: str = Query(min_length=1,max_length=80)):
    ref=referencia.strip().upper()
    if not ref: raise HTTPException(422,'Referencia obligatoria')
    try:
        filas=db().buscar_pagos(referencia_pago=ref)
    except ErrorSupabase:
        raise error_bd()
    return {'pagos':[seleccionar(f,CAMPOS_PAGO) for f in filas], 'limite':20}

@router.post('/validar')
def validar(pago: Pago):
    entrada=pago.model_dump()
    errores=reglas.validar_contrato(entrada)
    if errores: return {'estado':'invalido','errores':errores,'registrado':False}
    normal=reglas.normalizar(entrada)
    try:
        existente=db().pago_por_clave(reglas.clave_idempotencia(normal))
        if existente: return {'estado':'duplicado','registrado':False,'mensaje':'Ya existe un pago con la misma clave.'}
        cargo=db().obtener_cargo(normal['cargo_id'])
    except ErrorSupabase:
        raise error_bd()
    if cargo is None: return {'estado':'invalido','errores':['El cargo no existe.'],'registrado':False}
    v=reglas.verificar_correspondencia(cargo,normal)
    return {'estado':('valido' if v['valido'] else 'invalido'), 'errores':v['errores'],
            'saldo_actual':v['saldo_actual'],'saldo_proyectado':v['saldo_resultante'] if v['valido'] else None,
            'tipo':('completo' if v['completo'] else 'parcial') if v['valido'] else None,'registrado':False}

@router.get('/llm')
def llm():
    return {'modelo':config.MODELO,'respaldo':config.MODELO_RESPALDO,
            'temperatura_solicitada':config.TEMPERATURA,'max_llamadas_modelo':config.MAX_LLAMADAS_MODELO,
            'max_llamadas_herramientas':config.MAX_LLAMADAS_HERRAMIENTAS,'max_pasos_grafo':config.MAX_PASOS_GRAFO,
            'timeout_llamada_s':config.TIEMPO_LLAMADA_MODELO_S,'timeout_multiagente_s':config.TIEMPO_MULTIAGENTE_S,
            'reintentos':config.REINTENTOS_MODELO,'version_prompts':VERSION_PROMPTS,
            'tracing_configurado':os.getenv('LANGSMITH_TRACING','').lower()=='true',
            'herramientas_por_agente':HERRAMIENTAS_PERMITIDAS,'registro_web_habilitado':False}
