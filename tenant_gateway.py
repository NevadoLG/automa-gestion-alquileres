"""Entrada única local: autentica la organización y enruta a un runtime aislado."""
import hashlib
import hmac
import json
import os
import secrets
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
import httpx
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, Response, FileResponse, JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

app=FastAPI(title='AlquiGest AI · acceso por organización',docs_url=None,redoc_url=None,openapi_url=None)
app.add_middleware(TrustedHostMiddleware,allowed_hosts=['localhost','127.0.0.1'])
ROOT=Path(__file__).resolve().parent
ACCOUNTS=json.loads(Path(os.getenv('ALQUIGEST_AUTH_FILE','/run/alquigest/tenants.json')).read_text(encoding='utf-8'))
TARGETS={'principal':'http://alquigest:8000','practica':'http://alquigest-b:8000'}
NAMES={'principal':'Organización principal','practica':'Organización de práctica'}
DATA={'principal':'Supabase · datos autorizados','practica':'Datos ficticios locales · solo lectura'}
SESSIONS={}
ATTEMPTS=[]
COOKIE='alquigest_session'
TTL=8*3600

@app.middleware('http')
async def protect(request,call_next):
    if request.method not in ('GET','HEAD','OPTIONS'):
        origin=request.headers.get('origin')
        referer=request.headers.get('referer')
        if origin and origin not in ('http://localhost:8000','http://127.0.0.1:8000'):
            return JSONResponse({'detail':'Origen no autorizado'},403)
        if not origin and referer:
            u=urlsplit(referer)
            if f'{u.scheme}://{u.netloc}' not in ('http://localhost:8000','http://127.0.0.1:8000'):
                return JSONResponse({'detail':'Origen no autorizado'},403)
        if request.headers.get('sec-fetch-site')=='cross-site':
            return JSONResponse({'detail':'Origen no autorizado'},403)
    r=await call_next(request)
    r.headers['Cache-Control']='no-store'
    r.headers['X-Content-Type-Options']='nosniff'
    r.headers['X-Frame-Options']='DENY'
    r.headers['Referrer-Policy']='same-origin'
    return r

def session(request):
    token=request.cookies.get(COOKIE,'')
    s=SESSIONS.get(token)
    if s and s[1]>time.monotonic(): return s[0]
    SESSIONS.pop(token,None)
    return None

def login_html(message=''):
    # message is a server constant, never user input.
    return HTMLResponse('''<!doctype html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Acceso | AlquiGest AI</title><link rel="stylesheet" href="/static/tenant.css"></head><body class="tenant-login"><main class="tenant-login-card"><a href="/" class="tenant-back">← Volver al inicio</a><p class="tenant-kicker">ALQUIGEST AI / WORKSPACES</p><h1>Accede a tu organización</h1><p>Los cargos, conversaciones y revisiones se mantienen separados por espacio de trabajo.</p><form method="post" action="/login"><label for="tenant">Organización</label><select id="tenant" name="tenant" required><option value="principal">Organización principal</option><option value="practica">Organización de práctica</option></select><label for="password">Contraseña del espacio</label><input type="password" id="password" name="password" required maxlength="128" autocomplete="current-password"><button type="submit">Ingresar al espacio →</button></form><p role="alert" class="tenant-error">'''+message+'''</p><small>Acceso local académico · sin pagos reales desde la web.</small></main></body></html>''',status_code=401 if message else 200)

@app.get('/')
def landing(): return FileResponse(ROOT/'web/landing.html')

@app.get('/login')
def login(request:Request):
    if session(request): return RedirectResponse('/app',303)
    return login_html()

@app.post('/login')
async def authenticate(request:Request):
    body=await request.body()
    if len(body)>2048: raise HTTPException(413,'Solicitud demasiado grande')
    try: form=parse_qs(body.decode('utf-8'),max_num_fields=5)
    except (ValueError,UnicodeError): return login_html('Solicitud inválida.')
    tenant=form.get('tenant',[''])[0]; password=form.get('password',[''])[0]
    now=time.monotonic(); ATTEMPTS[:]=[t for t in ATTEMPTS if now-t<60]
    if len(ATTEMPTS)>=10: return login_html('Demasiados intentos. Espera un minuto.')
    ATTEMPTS.append(now)
    a=ACCOUNTS.get(tenant)
    if tenant not in TARGETS or not a or len(password)>128:
        return login_html('Organización o contraseña incorrecta.')
    digest=hashlib.pbkdf2_hmac('sha256',password.encode(),bytes.fromhex(a['salt']),600000).hex()
    if not hmac.compare_digest(digest,a['hash']): return login_html('Organización o contraseña incorrecta.')
    ATTEMPTS.clear()
    for k,v in list(SESSIONS.items()):
        if v[1]<=now: SESSIONS.pop(k,None)
    if len(SESSIONS)>=100: raise HTTPException(503,'Demasiadas sesiones activas')
    SESSIONS.pop(request.cookies.get(COOKIE,''),None)
    token=secrets.token_urlsafe(32); SESSIONS[token]=(tenant,now+TTL,secrets.token_urlsafe(24))
    r=RedirectResponse('/app',303)
    r.set_cookie(COOKIE,token,httponly=True,samesite='strict',secure=False,max_age=TTL,path='/')
    return r

@app.post('/logout')
def logout(request:Request):
    SESSIONS.pop(request.cookies.get(COOKIE,''),None)
    r=RedirectResponse('/login',303); r.delete_cookie(COOKIE,path='/'); return r

def bound_tenant(request):
    tenant=session(request)
    if not tenant: raise HTTPException(401,'Inicia sesión')
    current=SESSIONS[request.cookies[COOKIE]][2]
    if not hmac.compare_digest(request.headers.get('x-alquigest-workspace',''),current):
        raise HTTPException(409,'El espacio cambió. Recarga la página.')
    return tenant

@app.get('/api/tenant')
def tenant_info(request:Request):
    tenant=bound_tenant(request)
    return {'id':tenant,'nombre':NAMES[tenant],'datos':DATA[tenant]}

@app.get('/static/{name}')
def static(name:str,request:Request):
    allowed={'landing.css','tenant.css','styles.css','app.js','tenant.js'}
    if name not in allowed: raise HTTPException(404)
    if name not in {'landing.css','tenant.css'} and not session(request): raise HTTPException(401,'Inicia sesión')
    return FileResponse(ROOT/'web'/name)

@app.get('/app')
def panel(request:Request):
    if not session(request): return RedirectResponse('/login',303)
    binding=SESSIONS[request.cookies[COOKIE]][2]
    html=(ROOT/'web/index.html').read_text(encoding='utf-8')
    html=html.replace('</head>',f'<meta name="alquigest-workspace" content="{binding}"></head>',1)
    return HTMLResponse(html)

# Allow only the application's known API surface, not arbitrary proxy destinations.
ROUTES={'health':{'GET'},'consulta':{'POST'},'chat':{'POST'},'n8n/e2':{'POST'},'n8n/e3':{'POST'},'operaciones/cargos':{'GET'},'operaciones/pagos':{'GET'},'operaciones/validar':{'POST'},'operaciones/llm':{'GET'},'observabilidad':{'GET'},'deep/analizar':{'POST'},'deep/revisar':{'POST'}}

@app.api_route('/api/{path:path}',methods=['GET','POST'])
async def proxy(path:str,request:Request):
    tenant=bound_tenant(request)
    if request.method not in ROUTES.get(path,set()): raise HTTPException(404,'Ruta no disponible')
    payload=await request.body()
    if len(payload)>32768: raise HTTPException(413,'Solicitud demasiado grande')
    headers={}
    if request.method=='POST':
        if request.headers.get('content-type','').split(';')[0].strip().lower()!='application/json':
            raise HTTPException(415,'Se requiere JSON')
        headers['Content-Type']='application/json'
    try:
        async with httpx.AsyncClient(timeout=220,follow_redirects=False,trust_env=False) as client:
            r=await client.request(request.method,TARGETS[tenant]+'/api/'+path,params=request.query_params.multi_items(),content=payload,headers=headers)
    except httpx.HTTPError:
        raise HTTPException(503,'El espacio de trabajo no está disponible')
    return Response(r.content,status_code=r.status_code,media_type=r.headers.get('content-type','application/json').split(';')[0])
