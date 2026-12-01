// ALQUIGEST MULTITENANT V6
(() => {
 const binding=document.querySelector('meta[name=alquigest-workspace]')?.content;
 const nativeFetch=window.fetch.bind(window);
 window.fetch=(url,opts={})=>{const target=new URL(typeof url==='string'?url:url.url,location.origin);if(target.origin===location.origin&&target.pathname.startsWith('/api/')){const headers=new Headers(opts.headers||((url instanceof Request)?url.headers:undefined));if(binding)headers.set('X-AlquiGest-Workspace',binding);return nativeFetch(url,{...opts,headers}).then(r=>{if(r.status===401||r.status===409){if(r.status===401)location.replace('/login');else {r.clone().json().then(d=>{if(d.detail==='El espacio cambió. Recarga la página.')location.replace('/app');}).catch(()=>{});}}return r;});}return nativeFetch(url,opts);};
 const sidebar=document.querySelector('.sidebar');if(!sidebar)return;
 const section=document.createElement('section');section.className='tenant-workspace';
 const title=document.createElement('span');title.className='tenant-label';title.textContent='ESPACIO DE TRABAJO';
 const name=document.createElement('strong');name.textContent='Verificando acceso…';
 const source=document.createElement('small');
 const form=document.createElement('form');form.method='POST';form.action='/logout';
 const button=document.createElement('button');button.type='submit';button.textContent='Cambiar organización / salir';form.append(button);
 section.append(title,name,source,form);const nav=sidebar.querySelector('nav');if(nav)nav.before(section);else sidebar.prepend(section);
 fetch('/api/tenant',{cache:'no-store'}).then(r=>{if(r.status===401){location.replace('/login');throw Error();}if(!r.ok)throw Error();return r.json();}).then(d=>{name.textContent=d.nombre;source.textContent=d.datos;}).catch(()=>{name.textContent='Acceso no disponible';});
 // Prevent an old authenticated dashboard being restored after logging out in this tab.
 window.addEventListener('pageshow',e=>{if(e.persisted)location.reload();});
})();
