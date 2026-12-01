"""Integracion local de AlquiGest con copias DEMO de E2 y E3.
Ejecutar desde la raiz del proyecto con e2.json y e3.json exportados de n8n.
No accede a la red, no modifica los workflows originales ni las credenciales.
"""
from pathlib import Path
import json
import uuid

ROOT = Path.cwd()
MARK = '# --- ALQUIGEST N8N DEMO ---'
API = '''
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
'''
HTML = '''
        <!-- ALQUIGEST N8N DEMO -->
        <section class="panel glass-panel n8n-panel" id="pagos-n8n">
            <div class="section-header"><div><p class="eyebrow">AUTOMATIZACIÓN · N8N</p>
                <h2>Centro de pagos e incidencias</h2>
                <p>Ejecuta los workflows E2 y E3 desde AlquiGest AI.</p></div>
                <div class="chip">DEMO · SIN ESCRITURAS</div></div>
            <div class="n8n-modules">
                <article><small>01 / RPA</small><h3>E2 · Validar pago</h3>
                    <p>Contrato, normalización, idempotencia y validación del cargo.</p>
                    <button type="button" data-flujo="e2">Ejecutar E2 →</button></article>
                <article><small>02 / AGENTES IA</small><h3>E3 · Gestionar incidencia</h3>
                    <p>Reglas de pago y, ante inconsistencias, análisis con Gemini.</p>
                    <button type="button" data-flujo="e3">Ejecutar E3 →</button></article>
            </div>
            <label for="n8n-scenario">Escenario de demostración</label>
            <select id="n8n-scenario">
                <option value="incidencia">Incidencia: unidad no coincide</option>
                <option value="completo">Pago completo simulado · S/ 650</option>
                <option value="parcial">Pago parcial simulado · S/ 100</option>
                <option value="duplicado">Pago duplicado simulado</option>
            </select>
            <p class="n8n-note">Las copias DEMO utilizan datos ficticios. No modifican Supabase. El asistente de consultas mantiene su conexión original.</p>
            <div id="n8n-meta" aria-live="polite">Selecciona un escenario y ejecuta un workflow.</div>
            <pre id="n8n-result" aria-live="polite">Sin ejecuciones en esta sesión.</pre>
        </section>
'''
CSS = '''
/* ALQUIGEST N8N DEMO */
.n8n-modules { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:16px; margin:22px 0; }
.n8n-modules article { padding:20px; border:1px solid #36557b; border-radius:16px; background:linear-gradient(135deg,#10243b,#101a2b); }
.n8n-modules small { color:#67e8f9; letter-spacing:1.5px; font-weight:700; }
.n8n-modules h3 { margin:10px 0; }
.n8n-modules button { width:100%; margin-top:14px; }
.n8n-panel label { display:block; color:#c7d6ee; margin-bottom:8px; }
.n8n-panel select { width:100%; padding:14px; background:#111e31; color:#e8f1ff; border:1px solid #36557b; border-radius:12px; font:inherit; }
.n8n-note { color:#96a7c2; font-size:13px; line-height:1.6; }
#n8n-meta { margin:16px 0 8px; color:#67e8f9; font-size:14px; }
#n8n-result { white-space:pre-wrap; overflow-wrap:anywhere; background:#080f1d; border:1px solid #36557b; border-radius:14px; padding:16px; min-height:90px; max-height:420px; overflow:auto; color:#dbeafe; }
@media(max-width:750px){.n8n-modules{grid-template-columns:1fr;}}
'''
JS = '''
// ALQUIGEST N8N DEMO
(() => {
    const buttons = document.querySelectorAll("[data-flujo]");
    const result = document.getElementById("n8n-result");
    const meta = document.getElementById("n8n-meta");
    const scenario = document.getElementById("n8n-scenario");
    buttons.forEach(button => button.addEventListener("click", async () => {
        buttons.forEach(b => b.disabled = true); scenario.disabled = true;
        const flow = button.dataset.flujo, start = performance.now();
        meta.textContent = "Ejecutando " + flow.toUpperCase() + " en n8n...";
        result.textContent = "Procesando escenario de demostración.";
        try {
            const r = await fetch("/api/n8n/" + flow, {
                method:"POST", headers:{"Content-Type":"application/json"},
                body:JSON.stringify({escenario:scenario.value})
            });
            const data = await r.json();
            if (!r.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Error de integración");
            const seconds = ((performance.now()-start)/1000).toFixed(2);
            meta.textContent = data.workflow + " · HTTP " + data.http_n8n + " · " + seconds + " s · DEMO";
            result.textContent = JSON.stringify(data.resultado, null, 2);
        } catch(e) { meta.textContent = "No se completó la ejecución"; result.textContent = e.message; }
        finally { buttons.forEach(b => b.disabled = false); scenario.disabled = false; }
    }));
})();
'''
GATE = '''const e = $json.body?.escenario;
if (!['completo','parcial','incidencia','duplicado'].includes(e)) throw new Error('Escenario DEMO no permitido');
const fecha = new Intl.DateTimeFormat('en-CA',{timeZone:'America/Lima',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());
return {json:{body:{cargo_id:'DEMO-ALQ-001',unidad_id:e==='incidencia'?'DEMO-999':'DEMO-101',concepto:'alquiler',periodo:'2026-11',monto_pagado:e==='parcial'?100:650,medio_pago:'yape',referencia_pago:'DEMO-'+e.toUpperCase(),fecha_pago:fecha}}};'''
FIXTURES = {
 'Buscar clave de pago': "const p=$('Crypto').item.json.datos; return {json:p.referencia_pago==='DEMO-DUPLICADO'?{id:900001,cargo_id:p.cargo_id,clave_idempotencia:$('Crypto').item.json.clave_idempotencia,simulado:true}:{}};",
 'Consultar cargo': "return {json:{cargo_id:'DEMO-ALQ-001',unidad_id:'DEMO-101',concepto:'alquiler',periodo:'2026-11',saldo_pendiente:650,estado:'pendiente',simulado:true}};",
 'Registrar pago': "return {json:{...$('Verificar correspondencia').item.json.pago,id:900002,simulado:true}};",
 'Registrar pago parcial': "return {json:{...$('Verificar correspondencia').item.json.pago,id:900003,simulado:true}};",
 'Actualizar saldo del cargo': "const v=$('Verificar correspondencia').item.json; return {json:{...v.cargo,saldo_pendiente:0,estado:'pagado',simulado:true}};",
 'Actualizar saldo pendiente': "const v=$('Verificar correspondencia').item.json; return {json:{...v.cargo,saldo_pendiente:v.nuevo_saldo_pendiente,estado:'parcial',simulado:true}};",
 'Cola de fallidos': "return {json:{...$json,simulado:true}};",
 'Cola de fallidos1': "return {json:{...$json,simulado:true}};",
}
RESPONSES = {
 'Confirmar pago': '{ok:true,simulado:true,mensaje:"Pago completo validado (simulacion; no registrado)",cargo_id:$json.cargo_id,estado:$json.estado,saldo_pendiente:$json.saldo_pendiente}',
 'Informar saldo pendiente': '{ok:true,simulado:true,mensaje:"Pago parcial validado (simulacion; no registrado)",cargo_id:$json.cargo_id,estado:$json.estado,saldo_pendiente:$json.saldo_pendiente}',
 'Responder pago existente': '{ok:true,simulado:true,duplicado:true,mensaje:"Duplicado detectado en datos ficticios",cargo_id:$json.cargo_id,pago_id:$json.id}',
}
ALLOWED = {'n8n-nodes-base.code','n8n-nodes-base.if','n8n-nodes-base.crypto','n8n-nodes-base.httpRequest','n8n-nodes-base.respondToWebhook','n8n-nodes-base.switch','n8n-nodes-base.webhook','@n8n/n8n-nodes-langchain.agent','@n8n/n8n-nodes-langchain.outputParserStructured','@n8n/n8n-nodes-langchain.agentTool','@n8n/n8n-nodes-langchain.lmChatGoogleGemini'}

def generate(path, flow):
    raw=json.loads(path.read_text(encoding='utf-8-sig'))
    if isinstance(raw,list):
        if len(raw)!=1: raise ValueError(f'{path.name}: exporta un workflow por archivo')
        raw=raw[0]
    if not raw.get('name','').strip().upper().startswith(flow.upper()):
        raise ValueError(f'{path.name}: no parece corresponder a {flow.upper()}')
    nodes, connections=raw['nodes'],raw['connections']
    webhooks=[n for n in nodes if n['type']=='n8n-nodes-base.webhook']
    if len(webhooks)!=1: raise ValueError('Se esperaba un unico webhook')
    w=webhooks[0]; name=w['name']; gate='Entrada sintetica DEMO'
    if gate in [n['name'] for n in nodes]: raise ValueError('Usa el export original, no la copia DEMO')
    http_names={n['name'] for n in nodes if n['type']=='n8n-nodes-base.httpRequest'}
    if http_names!=set(FIXTURES): raise ValueError(f'Nodos HTTP distintos de los esperados en {flow}: {sorted(http_names)}')
    if any(n['type'] not in ALLOWED for n in nodes): raise ValueError('Hay tipos de nodos no previstos; no se genera la copia')
    if any(n.get('disabled') for n in nodes): raise ValueError('El workflow tiene nodos desactivados; revisa el export original')
    for n in nodes:
        n['id']=str(uuid.uuid4()); n.pop('webhookId',None)
        if n['name'] in FIXTURES:
            if n['type']!='n8n-nodes-base.httpRequest': raise ValueError('Tipo de nodo inesperado')
            keep={k:n[k] for k in ('id','name','position')}
            code=FIXTURES[n['name']]
            n.clear();n.update(keep,type='n8n-nodes-base.code',typeVersion=2,parameters={'mode':'runOnceForEachItem','jsCode':code},notes='DEMO: datos sinteticos; no realiza peticiones a Supabase.',notesInFlow=True)
            if n['name'] in connections: connections[n['name']]['main']=connections[n['name']]['main'][:1]
        elif n['name'] in RESPONSES:
            n['parameters']['responseBody']='={{ '+RESPONSES[n['name']]+' }}'
            n['parameters'].setdefault('options',{})['responseCode']=200
    w['parameters']={'httpMethod':'POST','path':'alquigest-demo-'+flow,'responseMode':'responseNode','options':{}}
    w.pop('credentials',None);w['webhookId']=str(uuid.uuid4())
    # Preserve the original webhook's name because some expressions refer to it.
    # The gate replaces its payload before validation; downstream only receives fixtures.
    pos=w['position'];nodes.append({'id':str(uuid.uuid4()),'name':gate,'type':'n8n-nodes-base.code','typeVersion':2,'position':[pos[0]+160,pos[1]-180],'parameters':{'mode':'runOnceForEachItem','jsCode':GATE}})
    connections[gate]=connections[name]
    connections[name]={'main':[[{'node':gate,'type':'main','index':0}]]}
    # Prevent fallback error handling from retaining arbitrary webhook input.
    for n in nodes:
        if n['name']=='Preparar cola (sistema)' and n['type']=='n8n-nodes-base.code':
            n['parameters']['jsCode']="return {json:{tipo_error:'De sistema',codigo_error:'ERROR_DEMO',mensaje_error:'No fue posible completar la simulacion',carga_original:{}}};"
    assert not any(n['type']=='n8n-nodes-base.httpRequest' for n in nodes)
    return {'name':flow.upper()+' - AlquiGest DEMO (sin escrituras)','nodes':nodes,'connections':connections,'pinData':{},'active':False,'settings':{'executionOrder':'v1'}}

def append_ignore(path):
    text=path.read_text(encoding='utf-8-sig') if path.exists() else ''
    block='\n# Exportaciones locales de n8n\ne2.json\ne3.json\nn8n_demo/\n'
    return text if '# Exportaciones locales de n8n' in text else text+block

def main():
    paths=[ROOT/'api.py',ROOT/'web/index.html',ROOT/'web/styles.css',ROOT/'web/app.js',ROOT/'e2.json',ROOT/'e3.json']
    for p in paths:
        if not p.is_file(): raise SystemExit('Falta '+str(p))
    api,html,css,js=[p.read_text(encoding='utf-8-sig') for p in paths[:4]]
    if '<nav>' not in html or '</nav>' not in html or '<footer>' not in html: raise SystemExit('No se reconocio el HTML previo; no se hicieron cambios.')
    copies={f:generate(ROOT/(f+'.json'),f) for f in ('e2','e3')}
    if MARK not in api: api+='\n'+API
    if 'ALQUIGEST N8N DEMO' not in html:
        html=html.replace('</nav>','    <a href="#pagos-n8n">Pagos e incidencias · n8n</a>\n        </nav>',1).replace('<footer>',HTML+'\n        <footer>',1)
    if 'ALQUIGEST N8N DEMO' not in css: css+='\n'+CSS
    if 'ALQUIGEST N8N DEMO' not in js: js+='\n'+JS
    compile(api,'api.py','exec')
    (ROOT/'n8n_demo').mkdir(exist_ok=True)
    for f,d in copies.items(): (ROOT/'n8n_demo'/f'{f}-demo.json').write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf-8')
    for p,s in zip(paths[:4],[api,html,css,js]): p.write_text(s,encoding='utf-8')
    for p in (ROOT/'.gitignore',ROOT/'.dockerignore'): p.write_text(append_ignore(p),encoding='utf-8')
    print('Integracion preparada. Importa n8n_demo/e2-demo.json y n8n_demo/e3-demo.json como workflows nuevos.')
    print('Las copias no tienen nodos HTTP hacia Supabase. Los originales no fueron modificados.')

if __name__=='__main__': main()
