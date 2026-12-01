// ALQUIGEST UX V3
window.alquiUnidad = value => {const v=String(value||'').trim().toUpperCase();return /^(?:D(?:EP-?)?)?\d{3}$/.test(v)?'DEP-'+v.slice(-3):v;};
window.alquiHoy=()=>{const p=new Intl.DateTimeFormat('en-CA',{timeZone:'America/Lima',year:'numeric',month:'2-digit',day:'2-digit'}).formatToParts(new Date());const d=Object.fromEntries(p.map(x=>[x.type,x.value]));return `${d.year}-${d.month}-${d.day}`;};
window.alquiError=value=>String(value).replaceAll('fecha_pago','La fecha del pago').replaceAll('cargo_id','El código del cargo').replaceAll('unidad_id','La unidad').replaceAll('monto_pagado','El monto pagado').replaceAll('referencia_pago','La referencia del pago').replaceAll('medio_pago','El medio de pago');

// ALQUIGEST CHAT V4
(() => {
 const form=document.getElementById('query-form'), input=document.getElementById('unit'), messages=document.getElementById('messages'), button=document.getElementById('send'), info=document.getElementById('execution-info'), status=document.getElementById('status'), fresh=document.getElementById('chat-new');
 let thread=crypto.randomUUID(), busy=false;
 const welcome='Hola, soy el asistente de AlquiGest AI. Puedo ayudarte a consultar cargos pendientes, revisar cuánto debe una unidad y buscar pagos por referencia.';
 function add(text,type){const el=document.createElement('div');el.className='message '+type;el.textContent=text;messages.append(el);messages.scrollTop=messages.scrollHeight;return el;}
 async function health(){try{const r=await fetch('/api/health');if(!r.ok)throw Error();status.textContent='Backend conectado';status.className='online';}catch{status.textContent='Backend desconectado';status.className='offline';}}
 function locked(value){busy=value;button.disabled=value;fresh.disabled=value;document.querySelectorAll('[data-chat]').forEach(b=>b.disabled=value);}
 fresh.addEventListener('click',()=>{if(busy)return;thread=crypto.randomUUID();messages.replaceChildren();add(welcome,'agent');input.value='';info.textContent='Nueva conversación';input.focus();});
 document.querySelectorAll('[data-chat]').forEach(b=>b.addEventListener('click',()=>{if(busy)return;input.value=b.dataset.chat;form.requestSubmit();}));
 input.addEventListener('keydown',e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();if(!busy)form.requestSubmit();}});
 form.addEventListener('submit',async e=>{e.preventDefault();if(busy)return;const text=input.value.trim();if(!text)return;input.value='';add(text,'user');const pending=add('Consultando al asistente…','agent');locked(true);info.textContent='';const t=performance.now();try{const r=await fetch('/api/chat',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({mensaje:text,conversacion:thread})});const d=await r.json();if(!r.ok)throw Error(typeof d.detail==='string'?d.detail:'No se pudo completar la consulta.');pending.textContent=d.respuesta;const routes={consulta:'Consultas',registro:'Prevalidación / registro',incidencia:'Incidencias',fuera_de_alcance:'Fuera de alcance'};info.textContent=(d.completado===false?'Consulta no completada':routes[d.ruta]||'Asistente')+' · '+((performance.now()-t)/1000).toFixed(2)+' s';}catch(err){pending.textContent='No se pudo completar la consulta. '+err.message;}finally{locked(false);messages.scrollTop=messages.scrollHeight;input.focus();}});
 health();
})();

// ALQUIGEST N8N DEMO
(() => {
 const buttons=[...document.querySelectorAll('[data-flujo]')], result=document.getElementById('n8n-result'), meta=document.getElementById('n8n-meta'), scenario=document.getElementById('n8n-scenario'), explain=document.getElementById('n8n-explain'), raw=document.getElementById('n8n-raw');
 const descriptions={completo:['Pago completo','Una deuda ficticia de S/ 650 recibe un pago de S/ 650.','Comprueba si la deuda quedaría cancelada.'],parcial:['Pago parcial','La deuda ficticia es de S/ 650 y se pagan S/ 100.','Comprueba si el saldo restante sería S/ 550.'],duplicado:['Pago repetido','Se presenta una referencia que ya existe en los datos de práctica.','Comprueba que el sistema no registra el mismo pago dos veces.'],incidencia:['Datos que no coinciden','El pago indica una unidad distinta a la del cargo ficticio.','E2 aplica reglas; E3 puede pedir aclaración, recomendar revisión humana o rechazar mediante IA.']};
 const el=(tag,text,cls)=>{const n=document.createElement(tag);n.textContent=text;if(cls)n.className=cls;return n;};
 const money=v=>v==null?'No informado':new Intl.NumberFormat('es-PE',{style:'currency',currency:'PEN'}).format(Number(v));
 function describe(){const d=descriptions[scenario.value];explain.replaceChildren(el('strong',d[0]),el('p',d[1]),el('small',d[2]));}
 scenario.addEventListener('change',describe);describe();
 function render(data, seconds){const r=data.resultado;result.replaceChildren();raw.textContent=JSON.stringify(r,null,2);let title,desc,kind='neutral';const code=data.http_n8n;
 if(!r||typeof r!=='object'||Array.isArray(r)){title='Respuesta recibida';desc='Consulta el detalle técnico para interpretar el resultado.';}
 else if(r.duplicado===true){title='Pago duplicado detectado';desc='La referencia ya existía en los datos de práctica. No se vuelve a registrar.';kind='warning';}
 else if(r.rechazado===true){title='Pago rechazado';desc='El análisis determinó que el pago no puede continuar.';kind='warning';}
 else if(r.requiere_revision_humana===true){title='Revisión humana requerida';desc='Un responsable debe verificar los datos antes de continuar.';kind='warning';}
 else if(r.requiere_aclaracion===true){title='Se necesita aclarar el pago';desc='Hay datos que deben corregirse o confirmarse antes de continuar.';kind='warning';}
 else if(r.ok===true){title=r.estado==='parcial'||r.pago_parcial===true?'Pago parcial aceptado en práctica':r.estado==='pagado'?'Pago completo aceptado en práctica':'Validación satisfactoria';desc='La lógica del flujo respondió correctamente con los datos ficticios. No se guardó ningún pago.';kind='success';}
 else {title=code>=500?'No se completó la operación':'Pago no validado';desc=r.mensaje||'El flujo no confirmó la validez del pago.';kind='warning';}
 result.append(el('div',title,'ux-result-title '+kind),el('p',desc));
 if(r&&typeof r==='object'){if(r.saldo_pendiente!=null)result.append(el('div','Saldo restante simulado: '+money(r.saldo_pendiente),'ux-result-value'));if(r.motivo)result.append(el('p','Motivo: '+String(r.motivo)));if(Array.isArray(r.datos_a_aclarar)&&r.datos_a_aclarar.length)result.append(el('p','Datos por confirmar: '+r.datos_a_aclarar.map(String).join(', ')));if(typeof r.detalle==='string')result.append(el('p',window.alquiError(r.detalle)));if(r.confianza!=null)result.append(el('small','Confianza declarada por el modelo: '+String(r.confianza)+' (no es una garantía de exactitud).'));}
 result.append(el('small','Datos ficticios · No se modificó la base de datos.'));meta.textContent=`${data.workflow} · ${seconds} s · ${code>=500?'Error del flujo':'Respuesta recibida'}`;
 }
 buttons.forEach(button=>button.addEventListener('click',async()=>{buttons.forEach(b=>b.disabled=true);scenario.disabled=true;const flow=button.dataset.flujo,start=performance.now();meta.textContent='Procesando solicitud…';result.textContent='La automatización está revisando los datos.';raw.textContent='';try{const response=await fetch('/api/n8n/'+flow,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({escenario:scenario.value})});const data=await response.json();if(!response.ok)throw new Error(typeof data.detail==='string'?data.detail.replace(/DEMO/gi,'de práctica'):'No se pudo conectar con la automatización.');render(data,((performance.now()-start)/1000).toFixed(2));}catch(e){meta.textContent='No se completó la ejecución';result.textContent=e.message;}finally{buttons.forEach(b=>b.disabled=false);scenario.disabled=false;}}));
})();

// ALQUIGEST OPERATIONS V2
// Guía y operaciones UX v3
(() => {
 const $ = id => document.getElementById(id);
 const formData = form => Object.fromEntries(new FormData(form));
 const normalize = v => window.alquiUnidad(v); 
 const txt = (tag, value, cls) => { const e=document.createElement(tag); e.textContent=value; if(cls)e.className=cls; return e; };
 const money = v => v==null?'—':new Intl.NumberFormat('es-PE',{style:'currency',currency:'PEN'}).format(Number(v));
 async function req(path, data) {
   const r=await fetch('/api/operaciones/'+path,data?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)}:{});
   const d=await r.json(); if(!r.ok)throw new Error(typeof d.detail==='string'?d.detail:'Revisa los campos ingresados.');return d;
 }
 function table(rows, fields) {
   const out=$('ops-table');out.replaceChildren();if(!rows.length)return;
   const t=document.createElement('table'), head=document.createElement('thead'), tr=document.createElement('tr');
   const cargos=fields.some(([k])=>k==='saldo_pendiente');fields.forEach(([k,label])=>tr.append(txt('th',label)));if(cargos)tr.append(txt('th','Acción'));head.append(tr);t.append(head);
   const body=document.createElement('tbody');rows.forEach(row=>{const tr=document.createElement('tr');fields.forEach(([k,label,m])=>tr.append(txt('td',m?money(row[k]):String(row[k]??'—'))));if(cargos){const td=document.createElement('td'), b=txt('button','Validar pago','ux-small');b.type='button';b.addEventListener('click',()=>{const f=$('ops-validar');for(const k of ['cargo_id','unidad_id','concepto','periodo']){if(row[k]!=null)f.elements[k].value=String(row[k]);}f.elements.monto_pagado.value='';f.elements.monto_pagado.placeholder='Saldo: '+money(row.saldo_pendiente);f.elements.referencia_pago.value='';f.elements.fecha_pago.value=window.alquiHoy();$('ops-validation').textContent='Cargo seleccionado. Indica el medio, la referencia, la fecha y el monto realmente pagado.';location.hash='validacion';});td.append(b);tr.append(td);}body.append(tr);});t.append(body);out.append(t);
 }
 function handler(id, output, action) {
   $(id).addEventListener('submit',async e=>{e.preventDefault(); const b=e.currentTarget.querySelector('button'), d=formData(e.currentTarget);if(id==='ops-cargos'||id==='ops-pagos')e.currentTarget.reset();b.disabled=true;$(output).textContent='Consultando...'; if(output==='ops-summary')$('ops-table').replaceChildren();try{await action(d);}catch(err){$(output).textContent=err.message;}finally{b.disabled=false;}});
 }
 handler('ops-cargos','ops-summary',async d=>{const r=await req('cargos?unidad='+encodeURIComponent(normalize(d.unidad)));$('ops-summary').textContent=r.existe?(r.cargos.length?`${normalize(d.unidad)}: ${r.cargos.length} cargos pendientes · Total del listado: ${money(r.total_pendiente_listado)}. Selecciona Validar pago para usar sus datos.`:`${normalize(d.unidad)}: no se encontraron cargos pendientes.`):`${normalize(d.unidad)}: unidad no encontrada. Revisa el código, por ejemplo DEP-101 o HAB-01.`;table(r.cargos,[['cargo_id','Cargo'],['concepto','Concepto'],['periodo','Periodo'],['saldo_pendiente','Saldo',true],['estado','Estado'],['fecha_vencimiento','Vencimiento']]);});
 handler('ops-pagos','ops-summary',async d=>{const r=await req('pagos?referencia='+encodeURIComponent(d.referencia.trim()));$('ops-summary').textContent=r.pagos.length?`${r.pagos.length} pagos encontrados para la referencia ${d.referencia.trim()}.`:`No se encontraron pagos con la referencia ${d.referencia.trim()}. Comprueba el código de operación del comprobante.`;table(r.pagos,[['cargo_id','Cargo'],['referencia_pago','Referencia'],['monto_pagado','Monto',true],['medio_pago','Medio'],['fecha_pago','Fecha']]);});
 handler('ops-validar','ops-validation',async d=>{d.unidad_id=normalize(d.unidad_id);d.monto_pagado=Number(d.monto_pagado);const r=await req('validar',d);const el=$('ops-validation');el.replaceChildren(txt('strong',r.estado==='valido'?'Pago compatible con el cargo':r.estado==='duplicado'?'Pago duplicado':'Pago no válido'));if(r.estado==='valido')el.append(txt('p',`El pago ${r.tipo==='completo'?'cubriría toda la deuda':'cubriría parte de la deuda'}. Saldo actual: ${money(r.saldo_actual)}. Si se registrara, quedaría ${money(r.saldo_proyectado)} pendiente.`));if(r.mensaje)el.append(txt('p',r.mensaje));(r.errores||[]).forEach(x=>el.append(txt('p',window.alquiError(x))));el.append(txt('small','No se realizó ningún registro ni modificación de saldo.'));});
 async function config(){const el=$('ops-config'), agents=$('ops-agents');el.textContent='Cargando configuración...';agents.replaceChildren();try{const r=await req('llm');el.replaceChildren();const entries=[['Modelo principal',r.modelo],['Modelo de respaldo',r.respaldo||'No configurado'],['Temperatura solicitada',r.temperatura_solicitada],['Llamadas al modelo',r.max_llamadas_modelo],['Llamadas a herramientas',r.max_llamadas_herramientas],['Pasos del grafo',r.max_pasos_grafo],['Tiempo por llamada',r.timeout_llamada_s+' s'],['Tiempo multiagente',r.timeout_multiagente_s+' s'],['Reintentos',r.reintentos],['Versión de prompts',r.version_prompts],['LangSmith',r.tracing_configurado?'Configurado':'Desactivado'],['Registro desde web','No habilitado']];entries.forEach(([k,v])=>{const card=txt('article','','ops-card');card.append(txt('small',k),txt('strong',String(v)));el.append(card);});Object.entries(r.herramientas_por_agente).forEach(([name,tools])=>{const card=txt('article','','ops-card');card.append(txt('h3',name));tools.forEach(t=>card.append(txt('p',t)));agents.append(card);});}catch(e){el.textContent=e.message;}}
 $('ops-refresh').addEventListener('click',config);
 // Navegación por módulos, manteniendo intactos los controladores existentes.
 const links=[...document.querySelectorAll('.sidebar nav a')];
 function page(){const valid=['inicio','asistente','operaciones','validacion','configuracion','arquitectura','pagos-n8n'];let target=location.hash.slice(1);if(!valid.includes(target))target='inicio';document.querySelectorAll('main > section').forEach(s=>{s.hidden=target==='inicio'?(!s.classList.contains('metrics')&&s.id!=='guia-inicio'):s.id!==target;});links.forEach(a=>a.classList.toggle('active',a.getAttribute('href')==='#'+target));if(target==='configuracion')config();window.scrollTo(0,0);}
 window.addEventListener('hashchange',page);page();
})();


(() => {const date=document.querySelector('#ops-validar [name="fecha_pago"]');if(date){const today=window.alquiHoy();date.max=today;if(!date.value)date.value=today;} const form=document.getElementById('ops-validar');if(form)form.addEventListener('focusin',()=>{date.max=window.alquiHoy();});})();

// ALQUIGEST DEEP HITL V5
(() => {
 const $=id=>document.getElementById(id), form=$('deep-form'); if(!form)return;
 let revision=null, busy=false;
 const result=$('deep-result'), state=$('deep-state'), report=$('deep-report'), actions=$('deep-actions'), feedback=$('deep-feedback'), input=$('deep-request'), run=$('deep-run'), yes=$('deep-approve'), no=$('deep-reject');
 function lock(v){busy=v;run.disabled=v||!!revision;yes.disabled=v;no.disabled=v;}
 async function post(url,body){const r=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});const d=await r.json();if(!r.ok)throw Error(typeof d.detail==='string'?d.detail:'No se pudo completar la solicitud.');return d;}
 form.addEventListener('submit',async e=>{e.preventDefault();if(busy||revision)return;const text=input.value.trim();if(!text)return;input.value='';lock(true);result.hidden=false;actions.hidden=true;report.textContent='';feedback.textContent='';state.textContent='Analizando la solicitud…';try{const d=await post('/api/deep/analizar',{mensaje:text});revision=d.revision_id;report.textContent=d.informe;state.textContent='Pendiente de revisión humana';feedback.textContent='Modelo: '+d.modelo;actions.hidden=false;}catch(err){state.textContent='No se completó el análisis';feedback.textContent=err.message;}finally{lock(false);}});
 async function decide(decision){if(busy||!revision)return;lock(true);try{const d=await post('/api/deep/revisar',{revision_id:revision,decision});state.textContent=d.estado==='aprobado'?'Informe aprobado':'Informe rechazado';feedback.textContent=d.mensaje;actions.hidden=true;revision=null;}catch(err){state.textContent='No se pudo confirmar la revisión';feedback.textContent=err.message;actions.hidden=true;revision=null;}finally{lock(false);}}
 yes.addEventListener('click',()=>decide('aprobar'));no.addEventListener('click',()=>decide('rechazar'));
 fetch('/api/observabilidad').then(r=>{if(!r.ok)throw Error();return r.json();}).then(d=>{$('deep-tracing').textContent=(d.tracing_configurado?'Trazado configurado':'Trazado no configurado')+' · Proyecto: '+d.proyecto+' · verifica las ejecuciones en LangSmith.';}).catch(()=>{$('deep-tracing').textContent='No se pudo consultar la configuración.';});
})();
