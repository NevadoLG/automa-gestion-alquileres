const form = document.getElementById("query-form");
const messages = document.getElementById("messages");
const input = document.getElementById("unit");
const button = document.getElementById("send");
const status = document.getElementById("status");
const info = document.getElementById("execution-info");

async function checkHealth() {
    try {
        const response = await fetch("/api/health");

        if (!response.ok) {
            throw new Error("Backend no disponible");
        }

        status.textContent = "Backend conectado";
        status.className = "online";
    } catch {
        status.textContent = "Backend desconectado";
        status.className = "offline";
    }
}

function addMessage(text, type) {
    const message = document.createElement("div");
    message.className = "message " + type;
    message.textContent = text;
    messages.appendChild(message);
    messages.scrollTop = messages.scrollHeight;
    return message;
}

form.addEventListener("submit", async (event) => {
    event.preventDefault();

    const unit = input.value.trim().toUpperCase();

    if (!unit) return;

    addMessage("¿Qué debe la unidad " + unit + "?", "user");

    const loading = addMessage(
        "Consultando al sistema multiagente...",
        "agent"
    );

    button.disabled = true;
    info.textContent = "";

    const start = performance.now();

    try {
        const response = await fetch("/api/consulta", {
            method: "POST",
            headers: {
                "Content-Type": "application/json"
            },
            body: JSON.stringify({
                unidad_id: unit
            })
        });

        const data = await response.json();

        if (!response.ok) {
            throw new Error("No se pudo completar la consulta.");
        }

        loading.textContent = data.respuesta;

        const seconds = (
            (performance.now() - start) / 1000
        ).toFixed(2);

        info.textContent =
            "Ruta: " + (data.ruta || "No informada") +
            " | Tiempo: " + seconds + " s";

    } catch (error) {
        loading.textContent =
            "Error: " + error.message;
    } finally {
        button.disabled = false;
        messages.scrollTop = messages.scrollHeight;
    }
});

checkHealth();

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

// ALQUIGEST OPERATIONS V2
(() => {
 const $ = id => document.getElementById(id);
 const formData = form => Object.fromEntries(new FormData(form));
 const txt = (tag, value, cls) => { const e=document.createElement(tag); e.textContent=value; if(cls)e.className=cls; return e; };
 const money = v => v==null?'—':new Intl.NumberFormat('es-PE',{style:'currency',currency:'PEN'}).format(Number(v));
 async function req(path, data) {
   const r=await fetch('/api/operaciones/'+path,data?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)}:{});
   const d=await r.json(); if(!r.ok)throw new Error(typeof d.detail==='string'?d.detail:'Revisa los campos ingresados.');return d;
 }
 function table(rows, fields) {
   const out=$('ops-table');out.replaceChildren();if(!rows.length)return;
   const t=document.createElement('table'), head=document.createElement('thead'), tr=document.createElement('tr');
   fields.forEach(([k,label])=>tr.append(txt('th',label)));head.append(tr);t.append(head);
   const body=document.createElement('tbody');rows.forEach(row=>{const tr=document.createElement('tr');fields.forEach(([k,label,m])=>tr.append(txt('td',m?money(row[k]):String(row[k]??'—'))));body.append(tr);});t.append(body);out.append(t);
 }
 function handler(id, output, action) {
   $(id).addEventListener('submit',async e=>{e.preventDefault(); const b=e.currentTarget.querySelector('button'), d=formData(e.currentTarget);b.disabled=true;$(output).textContent='Consultando...'; if(output==='ops-summary')$('ops-table').replaceChildren();try{await action(d);}catch(err){$(output).textContent=err.message;}finally{b.disabled=false;}});
 }
 handler('ops-cargos','ops-summary',async d=>{const r=await req('cargos?unidad='+encodeURIComponent(d.unidad.trim()));$('ops-summary').textContent=r.existe?`${r.cargos.length} cargos consultados · Saldo del listado: ${money(r.total_pendiente_listado)} · Máximo ${r.limite} registros`:'Unidad sin registros.';table(r.cargos,[['cargo_id','Cargo'],['concepto','Concepto'],['periodo','Periodo'],['saldo_pendiente','Saldo',true],['estado','Estado'],['fecha_vencimiento','Vencimiento']]);});
 handler('ops-pagos','ops-summary',async d=>{const r=await req('pagos?referencia='+encodeURIComponent(d.referencia.trim()));$('ops-summary').textContent=`${r.pagos.length} coincidencias · Máximo ${r.limite} registros`;table(r.pagos,[['cargo_id','Cargo'],['referencia_pago','Referencia'],['monto_pagado','Monto',true],['medio_pago','Medio'],['fecha_pago','Fecha']]);});
 handler('ops-validar','ops-validation',async d=>{d.monto_pagado=Number(d.monto_pagado);const r=await req('validar',d);const el=$('ops-validation');el.replaceChildren(txt('strong',r.estado==='valido'?'Pago compatible con el cargo':r.estado==='duplicado'?'Pago duplicado':'Pago no válido'));if(r.estado==='valido')el.append(txt('p',`Tipo: ${r.tipo} · Saldo actual ${money(r.saldo_actual)} · Saldo proyectado ${money(r.saldo_proyectado)}`));if(r.mensaje)el.append(txt('p',r.mensaje));(r.errores||[]).forEach(x=>el.append(txt('p',x)));el.append(txt('small','No se realizó ningún registro ni modificación de saldo.'));});
 async function config(){const el=$('ops-config'), agents=$('ops-agents');el.textContent='Cargando configuración...';agents.replaceChildren();try{const r=await req('llm');el.replaceChildren();const entries=[['Modelo principal',r.modelo],['Modelo de respaldo',r.respaldo||'No configurado'],['Temperatura solicitada',r.temperatura_solicitada],['Llamadas al modelo',r.max_llamadas_modelo],['Llamadas a herramientas',r.max_llamadas_herramientas],['Pasos del grafo',r.max_pasos_grafo],['Tiempo por llamada',r.timeout_llamada_s+' s'],['Tiempo multiagente',r.timeout_multiagente_s+' s'],['Reintentos',r.reintentos],['Versión de prompts',r.version_prompts],['LangSmith',r.tracing_configurado?'Configurado':'Desactivado'],['Registro desde web','No habilitado']];entries.forEach(([k,v])=>{const card=txt('article','','ops-card');card.append(txt('small',k),txt('strong',String(v)));el.append(card);});Object.entries(r.herramientas_por_agente).forEach(([name,tools])=>{const card=txt('article','','ops-card');card.append(txt('h3',name));tools.forEach(t=>card.append(txt('p',t)));agents.append(card);});}catch(e){el.textContent=e.message;}}
 $('ops-refresh').addEventListener('click',config);
 // Navegación por módulos, manteniendo intactos los controladores existentes.
 const links=[...document.querySelectorAll('.sidebar nav a')];
 function page(){const valid=['inicio','asistente','operaciones','validacion','configuracion','arquitectura','pagos-n8n'];let target=location.hash.slice(1);if(!valid.includes(target))target='inicio';document.querySelectorAll('main > section').forEach(s=>{s.hidden=target==='inicio'?(!s.classList.contains('metrics')):s.id!==target;});links.forEach(a=>a.classList.toggle('active',a.getAttribute('href')==='#'+target));if(target==='configuracion')config();window.scrollTo(0,0);}
 window.addEventListener('hashchange',page);page();
})();
