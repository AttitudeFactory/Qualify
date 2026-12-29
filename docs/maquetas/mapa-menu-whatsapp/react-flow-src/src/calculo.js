/* Copiado sin cambios de preview.html con gen/extraer.mjs: menús, orden, trazado y medidas. */
const $=s=>document.querySelector(s),ic=n=>`<svg class="ic" aria-hidden="true"><use href="#i-${n}"/></svg>`,esc=s=>String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const K={text:['Texto','message-square-text','responde'],buttons:['Botones','mouse-pointer-click','responde'],list:['Lista de opciones','list','responde'],products:['Productos del catálogo','shopping-bag','vende'],order_summary:['Resumen del pedido','receipt','vende'],collect:['Pregunta','message-circle-question-mark','pide'],flow:['Formulario de pedido','clipboard-list','pide'],handoff:['Pasar a una persona','user-round','persona'],api:['Consultar otro sistema','arrow-left-right','pide'],webhook:['Recibir aviso de otro sistema','bell-ring','pide']};
const o=(label,to)=>({label,to});
const M12=()=>({entries:[{t:'Cuando te escriben',to:'saludo'},{t:'«¿Qué horario tienen?»',to:'horario'}],nodes:[
{id:'saludo',kind:'buttons',title:'Saludo',body:'¡Hola! Te damos la bienvenida a La Espiga. ¿Qué necesitas hoy?',outs:[o('Ver la carta','carta'),o('Hacer un pedido','form'),o('Más opciones','mas')]},
{id:'carta',kind:'list',title:'Nuestra carta',body:'Estos son nuestros productos. Elige uno para ver precios.',outs:[o('Panes','panes'),o('Tortas','tortas'),o('Desayunos','desayunos'),o('Por encargo','fecha'),o('Volver al inicio','saludo')]},
{id:'mas',kind:'list',title:'Más opciones',body:'¿En qué más te ayudamos?',outs:[o('Horario','horario'),o('Dónde estamos','direccion'),o('Una persona','persona')]},
{id:'panes',kind:'products',title:'Panes',body:'Horneados cada mañana.',outs:[o('Al elegir un producto','resumen')]},
{id:'tortas',kind:'products',title:'Tortas',body:'Enteras o por porción.',outs:[o('Al elegir un producto','resumen')]},
{id:'desayunos',kind:'products',title:'Desayunos',body:'Hasta las 11 de la mañana.',outs:[o('Al elegir un producto','resumen')]},
{id:'fecha',kind:'collect',title:'Fecha del encargo',body:'¿Para qué día lo necesitas?',outs:[o('Cuando responde','persona')]},
{id:'resumen',kind:'order_summary',title:'Resumen del pedido',body:'Este es tu pedido. Total: {total}',outs:[o('Confirmar','persona'),o('Agregar más','carta'),o('Cancelar','saludo')]},
{id:'form',kind:'flow',title:'Hacer pedido',body:'Llena el formulario y te confirmamos el total.',outs:[]},
{id:'horario',kind:'text',title:'Horario',body:'Abrimos de lunes a sábado, de 6 de la mañana a 8 de la noche.',outs:[o('Después','saludo')]},
{id:'direccion',kind:'text',title:'Dónde estamos',body:'Estamos en […]. Hay parqueadero al frente.',pend:1,outs:[o('Después','saludo')]},
{id:'persona',kind:'handoff',title:'Una persona',body:'Ya te atendemos. Danos un momento.',outs:[]}]});
function M60(){const n=[],add=(id,kind,title,body,outs=[],x={})=>{n.push({id,kind,title,body,outs,...x});return id};
const P=['Panes','Tortas','Galletas','Desayunos','Bebidas','Postres','Quesos','Mermeladas'],I=['Horario','Dónde estamos','Domicilios','Formas de pago','Empleo','Alergias'],B=['Eventos','Empresas','Cursos','Regalos'],S=['Precios','Fechas','Condiciones'];
add('saludo','buttons','Saludo','¡Hola! Te damos la bienvenida a La Espiga.',[o('Ver la carta','carta'),o('Información','info'),o('Servicios','serv')]);
add('carta','list','Nuestra carta','Elige una categoría.',P.map((p,i)=>o(p,'p'+i)));
add('info','list','Información','¿Qué quieres saber?',[...I.map((t,i)=>o(t,'i'+i)),o('Reclamos','r0'),o('Sugerencias','r1')]);
add('serv','list','Servicios','También te ayudamos con esto.',[...B.map((t,i)=>o(t,'b'+i)),o('Hacer un pedido','f0'),o('Pedido para hoy','f1'),o('Pedido grande','f2'),o('Una persona','persona')]);
P.forEach((p,i)=>add('p'+i,'products',p,'Elige un producto para agregarlo.',[o('Al elegir un producto','resumen')]));
I.forEach((t,i)=>add('i'+i,'text',t,'Esto es lo que debes saber sobre '+t.toLowerCase()+'.',[o('Después','saludo')],i==1?{pend:1,body:'Estamos en […].'}:{}));
['Reclamos','Sugerencias'].forEach((t,i)=>{add('r'+i,'collect',t,i?'Cuéntanos tu idea.':'',[o('Cuando responde','q'+i)],i?{}:{err:1});add('q'+i,'collect','Teléfono para '+t.toLowerCase(),'¿A qué número te llamamos?',[o('Cuando responde','persona')])});
B.forEach((t,i)=>{add('b'+i,'buttons',t,'¿Qué quieres saber de '+t.toLowerCase()+'?',S.map((s,j)=>o(s,`s${i}${j}`)));S.forEach((s,j)=>{add(`s${i}${j}`,'text',`${s} de ${t.toLowerCase()}`,'Aquí tienes los detalles.',[o('Después',`t${i}${j}`)]);add(`t${i}${j}`,'collect',`Datos para ${t.toLowerCase()}`,'¿A nombre de quién?',[o('Cuando responde','persona')])})});
['Pedido normal','Pedido para hoy','Pedido grande'].forEach((t,i)=>add('f'+i,'flow',t,'Llena el formulario.'));
add('resumen','order_summary','Resumen del pedido','Total: {total}',[o('Confirmar','persona'),o('Agregar más','carta'),o('Cancelar','saludo')]);
add('persona','handoff','Una persona','Ya te atendemos.');
while(n.length<59){const i=n.length;add('x'+i,'text','Aviso '+(i-50),'Mensaje de temporada.',[o('Después','saludo')]);}
add('suelto','text','Promoción de Navidad','20 % en tortas hasta el 24.',[],{loose:1});
let k=0;n.filter(x=>x.id[0]=='x').forEach(x=>{n.find(y=>y.id=='info').outs.push(o(x.title,x.id));k++});
if(n.length!==60)console.error('menú de 60 con',n.length);
return{entries:[{t:'Cuando te escriben',to:'saludo'},{t:'«¿Qué horario tienen?»',to:'i0'}],nodes:n}}
function M25(){const n=[],add=(id,kind,title,body,outs=[],x={})=>n.push({id,kind,title,body,outs,...x}),P=['Panes','Tortas','Galletas','Desayunos','Bebidas'],I=['Horario','Dónde estamos','Domicilios','Formas de pago'],B=['Eventos','Empresas'];
add('saludo','buttons','Saludo','¡Hola! Te damos la bienvenida a La Espiga.',[o('Ver la carta','carta'),o('Información','info'),o('Servicios','serv')]);
add('carta','list','Nuestra carta','Elige una categoría.',[...P.map((p,i)=>o(p,'p'+i)),o('Por encargo','fecha')]);
add('info','list','Información','¿Qué quieres saber?',[...I.map((t,i)=>o(t,'i'+i)),o('Una persona','persona')]);
add('serv','list','Servicios','También te ayudamos con esto.',[...B.map((t,i)=>o(t,'b'+i)),o('Hacer un pedido','f0'),o('Reclamos','r0')]);
P.forEach((p,i)=>add('p'+i,'products',p,'Elige un producto para agregarlo.',[o('Al elegir un producto','resumen')]));
I.forEach((t,i)=>add('i'+i,'text',t,i==1?'Estamos en […].':'Esto es lo que debes saber.',[o('Después','saludo')],i==1?{pend:1}:{}));
B.forEach((t,i)=>{add('b'+i,'buttons',t,'¿Qué necesitas?',[o('Precios','s'+i),o('Reservar','t'+i)]);add('s'+i,'text','Precios de '+t.toLowerCase(),'Aquí tienes los detalles.',[o('Después','t'+i)]);add('t'+i,'collect','Datos para '+t.toLowerCase(),'¿A nombre de quién?',[o('Cuando responde','persona')])});
add('fecha','collect','Fecha del encargo','¿Para qué día lo necesitas?',[o('Cuando responde','persona')]);add('r0','collect','Reclamos','Cuéntanos qué pasó.',[o('Cuando responde','persona')]);
add('f0','flow','Hacer pedido','Llena el formulario.');add('resumen','order_summary','Resumen del pedido','Total: {total}',[o('Confirmar','persona'),o('Agregar más','carta'),o('Cancelar','saludo')]);add('persona','handoff','Una persona','Ya te atendemos.');
if(n.length!==24)console.error('menú de 25 con',n.length+1);add('suelto','text','Promoción de Navidad','20 % en tortas hasta el 24.',[],{loose:1});
return{entries:[{t:'Cuando te escriben',to:'saludo'},{t:'«¿Qué horario tienen?»',to:'i0'}],nodes:n}}
const MS=()=>({entries:[{t:'Cuando te escriben',to:'saludo'},{t:'«Quiero ir a un taller»',to:'taller'}],nodes:[
{id:'saludo',kind:'buttons',title:'Saludo',body:'¡Hola! Te damos la bienvenida a La Espiga. ¿Qué necesitas hoy?',outs:[o('Ver la carta','carta'),o('Reservar un taller','taller'),o('Una persona','persona')]},
{id:'carta',kind:'list',title:'Nuestra carta',body:'Elige una categoría.',outs:[o('Panes','panes'),o('Tortas','tortas'),o('Volver al inicio','saludo')]},
{id:'taller',kind:'collect',title:'Fecha del taller',body:'¿Qué día quieres venir al taller de pan?',outs:[o('Cuando responde','cupo')]},
{id:'panes',kind:'products',title:'Panes',body:'Horneados cada mañana.',outs:[o('Al elegir un producto','resumen')]},
{id:'tortas',kind:'products',title:'Tortas',body:'Enteras o por porción.',outs:[o('Al elegir un producto','resumen')]},
{id:'cupo',kind:'api',title:'Revisar cupo',body:'Consulta si hay cupo',sys:'En: agenda de talleres',conn:'ok',outs:[o('Si responde','hay'),o('Si falla o tarda','fallo')]},
{id:'hay',kind:'buttons',title:'Cupos del día',body:'Para ese día quedan {cupos} cupos. ¿Qué quieres hacer?',outs:[o('Reservar','nombre'),o('Elegir otro día','taller')]},
{id:'fallo',kind:'text',title:'No pudimos revisar',body:'No pudimos revisar los cupos. Te ayuda una persona del equipo.',outs:[o('Después','persona')]},
{id:'resumen',kind:'order_summary',title:'Resumen del pedido',body:'Este es tu pedido. Total: {total}',outs:[o('Confirmar','persona'),o('Agregar más','carta'),o('Cancelar','saludo')]},
{id:'nombre',kind:'collect',title:'Nombre para la reserva',body:'¿A nombre de quién?',outs:[o('Cuando responde','pagar')]},
{id:'pagar',kind:'text',title:'Cómo pagar',body:'Paga tu cupo en este enlace: {enlace}. Te avisamos al recibirlo.',end:1,outs:[]},
{id:'pago',kind:'webhook',title:'Pago confirmado',body:'Avisa cuando se recibe un pago',sys:'Desde: sistema de pagos',conn:'ok',outs:[o('Cuando llega el aviso','lista')]},
{id:'lista',kind:'buttons',title:'Reserva lista',body:'Recibimos tu pago. Te esperamos el {fecha}.',outs:[o('Cambiar la fecha','persona'),o('Ver la carta','carta')]},
{id:'persona',kind:'handoff',title:'Una persona',body:'Ya te atendemos. Danos un momento.',outs:[]}]});
// un solo renglón de aviso por tarjeta: gana el primero de esta lista
const TAGS={err:['t-error','circle-alert','Revisar'],fail:['t-error','unplug','El sistema falla'],pend:['t-warn','circle-dashed','Falta completar'],off:['t-warn','settings','Sistema sin configurar'],test:['t-info','refresh-cw','Probando el sistema'],wait:['','hourglass','Esperando el primer aviso'],ok:['t-ok','circle-check','Sistema conectado']};
const NW=240,HG=96,VG=56;
function prep(m){m.nodes.forEach(n=>{if(n.kind=='api'&&n.outs.some(u=>!u.to))n.pend=1});const by=Object.fromEntries(m.nodes.map(n=>[n.id,n]));m.by=by;const st={},back=new Set();
(function dfs(id){st[id]=1;by[id].outs.forEach((u,i)=>{if(u.to=='saludo'||st[u.to]===1)back.add(id+':'+i);else if(u.to&&!st[u.to])dfs(u.to)});st[id]=2;m.dfs=dfs})('saludo');m.main=new Set(Object.keys(st));m.nodes.filter(n=>n.kind=='webhook').forEach(n=>m.dfs(n.id));
/* pasos sin llegada que forman un ciclo: también hay que buscar sus regresos */
{const con=new Set(m.nodes.flatMap(n=>n.outs.map(u=>u.to)));m.nodes.filter(n=>!st[n.id]&&!con.has(n.id)).forEach(n=>m.dfs(n.id));m.nodes.forEach(n=>st[n.id]||m.dfs(n.id))}
/* a qué pasos llega un cliente; el aviso va en la línea del tipo y no cambia el alto de la tarjeta */
m.llega=new Set();{const sigue=id=>{if(!m.llega.has(id)){m.llega.add(id);by[id].outs.forEach(u=>u.to&&sigue(u.to))}};m.entries.forEach(e=>sigue(e.to));m.nodes.forEach(n=>n.kind=='webhook'&&sigue(n.id))}/* todo lo que no se alcanza desde una entrada va a «Pasos sueltos» la próxima vez que se ordene */
m.nodes.forEach(n=>{n.sin=!m.llega.has(n.id);n.loose=n.sin});
m.nodes.forEach(n=>{n.d=0;n.back=n.outs.filter((u,i)=>back.has(n.id+':'+i));n.fwd=n.outs.map((u,i)=>({...u,i})).filter(u=>u.to&&!back.has(n.id+':'+u.i));n.rows=['text'].includes(n.kind)&&!n.fwd.length?[]:n.outs.slice(0,3);n.hidden=n.outs.length-n.rows.length*(n.rows.length?1:1);if(!n.rows.length)n.hidden=0;n.tag=Object.keys(TAGS).find(t=>n[t]||n.conn==t)||0;
n.tags=(n.back.length?1:0)+(['handoff','flow'].includes(n.kind)||n.end?1:0)+(n.tag?1:0);n.h=98+2+30*(n.rows.length+(n.hidden?1:0)+n.tags)});
for(let k=0;k<m.nodes.length;k++){let ch=0;m.nodes.forEach(n=>n.fwd.forEach(u=>{const t=by[u.to];if(t.d<n.d+1){t.d=n.d+1;ch=1}}));if(!ch)break}
m.edges=[];m.nodes.forEach(n=>n.fwd.forEach(u=>m.edges.push({id:n.id+':'+u.i,a:n.id,b:u.to,row:Math.min(u.i,n.rows.length),label:u.label,hid:u.i>=n.rows.length})));return m}
const ACT=[['cliente','Tu cliente','Escribe o llena datos'],['qualify','Qualify','Responde solo'],['equipo','Tu equipo','Atiende el chat']],ETA=[['escriben','Te escriben','Llegan al saludo'],['eligen','Eligen','Miran y preguntan'],['piden','Piden','Dejan su pedido o sus datos'],['atiendes','Los atiendes','Sigue una persona']];
const ACT4=[ACT[0],ACT[1],['otros','Otros sistemas','Avisan a Qualify'],ACT[2]],actors=m=>m.uno?[['uno','','']]:m.nodes.some(n=>n.kind=='webhook')?ACT4:ACT;
const act=n=>n.kind=='webhook'?'otros':n.kind=='handoff'?'equipo':['collect','flow'].includes(n.kind)?'cliente':'qualify',eta=n=>n.id=='saludo'?'escriben':n.kind=='handoff'?'atiendes':['collect','flow','order_summary'].includes(n.kind)?'piden':'eligen';
function layout(m,mode){const pos={},lanes=[],ent={},maxd=Math.max(...m.nodes.map(n=>n.d)),main=m.nodes.filter(n=>!n.loose),pred={};m.edges.forEach(e=>(pred[e.b]=pred[e.b]||[]).push(e));
const sortBy=ns=>{const w=n=>{const p=(pred[n.id]||[]).filter(e=>pos[e.a]);return p.length?p.reduce((s,e)=>s+pos[e.a].y+e.row*30+e.id.split(':')[1]*.5,0)/p.length:1e9};return ns.map(n=>[w(n),n]).sort((a,b)=>a[0]-b[0]).map(x=>x[1])};
const X0=260,colx=d=>X0+d*(NW+HG);let W=0,H=0;
const stack=(ns,x,y)=>{sortBy(ns).forEach(n=>{pos[n.id]={x,y,w:NW,h:n.h};y+=n.h+VG});return y};
if(mode=='A'){for(let d=0;d<=maxd;d++)H=Math.max(H,stack(main.filter(n=>n.d==d),colx(d),60));W=colx(maxd)+NW;}
else if(mode=='B'){let y=0;const off=170;ACT.forEach(([k,t,s])=>{const ns=main.filter(n=>act(n)==k);let y1=y+52+ (k=='cliente'?160:60);for(let d=0;d<=maxd;d++)y1=Math.max(y1,stack(ns.filter(n=>n.d==d),colx(d)+off,y+52));lanes.push({x:0,y,w:0,h:y1-y-VG+28,t,s,n:ns.length,row:1});y=y1-VG+28+16});W=colx(maxd)+off+NW;lanes.forEach(l=>l.w=W+28);H=y}
else{let x=0;ETA.forEach(([k,t,s])=>{const ns=main.filter(n=>eta(n)==k),ds=[...new Set(ns.map(n=>n.d))].sort((a,b)=>a-b),x0=x+(k=='escriben'?28+200+HG:44);ds.forEach((d,i)=>{H=Math.max(H,stack(ns.filter(n=>n.d==d),x0+i*(NW+HG),104))});const w=x0-x+Math.max(1,ds.length)*(NW+HG)-HG+44;lanes.push({x,y:0,w,h:0,t,s,n:ns.length});x+=w+16});W=x;lanes.forEach(l=>l.h=H-VG+28)}
const lo=m.nodes.filter(n=>n.loose),ly=Math.max(H,...lanes.map(l=>l.y+l.h))+60;lo.forEach((n,i)=>pos[n.id]={x:mode=='A'?X0:28+i*300,y:ly,w:NW,h:n.h});
let ex=mode=='A'?0:mode=='B'?170:28,ey=[];m.entries.forEach((e,i)=>{const y=mode=='B'?52+i*76:mode=='C'?104+i*76:60+i*76;ent[i]={x:ex,y,w:200,h:52}});
const bot=Math.max(ly-60,...Object.values(pos).map(p=>p.y+p.h));
return{pos,lanes,ent,W:Math.max(W,...lanes.map(l=>l.x+l.w)),H:bot}}
const curve=(x1,y1,x2,y2)=>{const c=Math.max(40,Math.abs(x2-x1)*.45);return[x1,y1,x1+c,y1,x2-c,y2,x2,y2]},pd=c=>`M${c[0]} ${c[1]}C${c.slice(2).join(' ')}`;
function wires(m,L){const r=m.edges.map(e=>{const a=L.pos[e.a],b=L.pos[e.b],n=m.by[e.a];return{...e,c:curve(a.x+a.w+5,a.y+100+e.row*30+15,b.x-7,b.y+26)}});
m.entries.forEach((e,i)=>{const a=L.ent[i],b=L.pos[e.to];r.push({id:'e'+i,a:'e'+i,b:e.to,c:curve(a.x+a.w,a.y+26,b.x-7,b.y+26)})});return r}
const pts=c=>{const r=[];for(let i=0;i<=28;i++){const t=i/28,u=1-t;r.push([0,1].map(k=>u*u*u*c[k]+3*u*u*t*c[2+k]+3*u*t*t*c[4+k]+t*t*t*c[6+k]))}return r};
const hit=(p,b)=>p[0]>b.x&&p[0]<b.x+b.w&&p[1]>b.y&&p[1]<b.y+b.h;
function measure(m,L){const w=L.paths?[...m.entries.map((e,i)=>({id:'e'+i,a:'e'+i,b:e.to})),...m.edges].map(e=>({...e,p:L.paths[e.id]})).filter(e=>e.p):wires(m,L).map(e=>({...e,p:pts(e.c)}));let x=0,all=0,over=0,enc=0;
const s=(a,b,c)=>(b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0]),near=(p,q,r,t,k)=>{const j=1-k;return Math.abs(p[k]-q[k])<.5&&Math.abs(r[k]-t[k])<.5&&Math.abs(p[k]-r[k])<4&&Math.min(Math.max(p[j],q[j]),Math.max(r[j],t[j]))-Math.max(Math.min(p[j],q[j]),Math.min(r[j],t[j]))>4};
for(let i=0;i<w.length;i++)for(let j=i+1;j<w.length;j++){const A=w[i],B=w[j],com=A.a==B.a||A.b==B.b;let n=0,en=0;for(let a=0;a+1<A.p.length;a++)for(let b=0;b+1<B.p.length;b++){const p=A.p[a],q=A.p[a+1],r=B.p[b],t=B.p[b+1];if(s(p,q,r)*s(p,q,t)<0&&s(r,t,p)*s(r,t,q)<0)n++;if(!com&&(near(p,q,r,t,0)||near(p,q,r,t,1)))en=1}all+=n;if(n&&!com)x++;enc+=en}
w.forEach(e=>{if(Object.entries({...L.pos,...Object.fromEntries(Object.entries(L.ent).map(([k,v])=>['e'+k,v]))}).some(([id,b])=>id!=e.a&&id!=e.b&&e.p.some((p,i)=>{const q=e.p[i+1]||p;for(let k=0;k<=40;k++)if(hit([p[0]+(q[0]-p[0])*k/40,p[1]+(q[1]-p[1])*k/40],b))return 1})))over++});
const ps=[...Object.values(L.pos),...Object.values(L.ent)];let ov=0;ps.forEach((a,i)=>ps.slice(i+1).forEach(b=>{if(a.x<b.x+b.w&&b.x<a.x+a.w&&a.y<b.y+b.h&&b.y<a.y+a.h)ov++}));
return{x,all,over,enc,ov,W:Math.round(L.W),H:Math.round(L.H)}}
// línea con codos redondeados
const rp=p=>{let d=`M${p[0]}`;for(let i=1;i<p.length-1;i++){const[a,b,c]=[p[i-1],p[i],p[i+1]],f=(u,v,r)=>{const D=Math.hypot(v[0]-u[0],v[1]-u[1])||1;return[u[0]+(v[0]-u[0])*r/D,u[1]+(v[1]-u[1])*r/D]},q=Math.min(8,Math.hypot(a[0]-b[0],a[1]-b[1])/2,Math.hypot(c[0]-b[0],c[1]-b[1])/2);d+=`L${f(b,a,q)}Q${b} ${f(b,c,q)}`}return d+`L${p[p.length-1]}`};
// ── Orden por carriles: determinista, solo listas y sumas (se puede pasar a Python sin librerías) ──
const lk=m=>actors(m).map(x=>x[0]),EH=52,PT=42,PB=22,GAP=14;
const sep=(a,b)=>a.card&&b.card?46:a.card||b.card?24:14;
function layers(m,cap){const col={},n={},ns=m.nodes.filter(x=>!x.loose).map((x,i)=>[x.d,i,x]).sort((a,b)=>a[0]-b[0]||a[1]-b[1]).map(x=>x[2]);
ns.forEach(x=>{if(x.kind=='webhook'){col[x.id]=0;return}let c=1;m.edges.forEach(e=>{if(e.b==x.id&&col[e.a])c=Math.max(c,col[e.a]+1)});const l=m.uno?'uno':act(x);while((n[c+l]||0)>=cap)c++;n[c+l]=(n[c+l]||0)+1;col[x.id]=c});return col}
function graph(m,cap,laneOf){const col=layers(m,cap),it={},E=[],LK=lk(m);
m.entries.forEach((e,i)=>{it['e'+i]={id:'e'+i,c:0,l:0,h:EH,card:1}});m.nodes.forEach(x=>{if(!x.loose)it[x.id]={id:x.id,c:col[x.id],l:m.uno?0:LK.indexOf(act(x)),h:x.h,card:1}});
const raw=[...m.entries.map((e,i)=>({id:'e'+i,a:'e'+i,b:e.to,off:26,port:'e'+i})),...m.edges.map(e=>({...e,off:115+e.row*30,port:e.a+'/'+e.row}))].filter(e=>it[e.a]&&it[e.b]);
const np={};raw.forEach(e=>{np[e.port]=(np[e.port]||0)+1});
raw.forEach(e=>{const net=np[e.port]>1?'S'+e.port:'T'+e.b,ch=[e.a];for(let c=it[e.a].c+1;c<it[e.b].c;c++){const k=net+'@'+c;if(!it[k])it[k]={id:k,c,net,l:laneOf[net]??(net[0]=='S'?it[e.a].l:it[e.b].l),h:0};ch.push(k)}ch.push(e.b);E.push({...e,net,ch})});
const C=Math.max(...Object.values(it).map(x=>x.c))+1,G=[...Array(C-1)].map(()=>[]);
E.forEach(e=>e.ch.slice(1).forEach((r,i)=>G[it[e.ch[i]].c].push({e,L:e.ch[i],R:r,lo:i?0:e.off,ro:r==e.b?26:0,net:e.net})));
return{it,E,G,C,nl:LK.length,nets:[...new Set(Object.values(it).filter(x=>x.net).map(x=>x.net))]}}
function order(g,fast){const {it,G,C}=g,pos={};
const setp=(c,o)=>o[c].forEach((a,l)=>a.forEach((id,i)=>pos[id]=l*1000+i));
const inv=S=>{let n=0;for(let i=0;i<S.length;i++)for(let j=i+1;j<S.length;j++){const a=S[i],b=S[j];if(a.R==b.R||(a.L==b.L&&a.lo==b.lo))continue;if((pos[a.L]+a.lo/1e4-pos[b.L]-b.lo/1e4)*(pos[a.R]-pos[b.R])<0)n+=a.e.a==b.e.a?.5:1}return n};
const tot=()=>G.reduce((s,x)=>s+inv(x),0),inc={},out={};Object.keys(it).forEach(k=>{inc[k]=[];out[k]=[]});G.forEach(S=>S.forEach(s=>{out[s.L].push(s);inc[s.R].push(s)}));
// cuántos cruces hay entre las líneas de dos vecinos si u va antes que v
const pr=(u,v)=>{let n=0;for(const a of inc[u])for(const b of inc[v])if(pos[a.L]+a.lo/1e4>pos[b.L]+b.lo/1e4)n+=a.e.a==b.e.a?.5:1;for(const a of out[u])for(const b of out[v])if(a.R!=b.R&&pos[a.R]>pos[b.R])n+=1;return n};let best=null,bv=1e9;
for(const rev of[0,1]){const o=[...Array(C)].map(()=>[...Array(g.nl)].map(()=>[]));Object.values(it).forEach(x=>o[x.c][x.l].push(x.id));if(rev)o.forEach(c=>c.forEach(a=>a.reverse()));o.forEach((_,c)=>setp(c,o));
const keep=()=>{const v=tot();if(v<bv){bv=v;best=o.map(c=>c.map(a=>[...a]))}};keep();
for(let k=0;k<(fast?4:8);k++){const fw=k%2==0;for(let q=0;q<C;q++){const c=fw?q:C-1-q,S=fw?G[c-1]:G[c];if(S){o[c]=o[c].map(a=>a.map((id,i)=>{const v=S.filter(s=>(fw?s.R:s.L)==id).map(s=>fw?pos[s.L]+s.lo/1e4:pos[s.R]);return[v.length?v.reduce((x,y)=>x+y,0)/v.length:pos[id],i,id]}).sort((x,y)=>x[0]-y[0]||x[1]-y[1]).map(x=>x[2]));setp(c,o)}}
let mv=1,r=0;while(mv&&r++<6){mv=0;for(let c=0;c<C;c++)for(const a of o[c])for(let i=0;i+1<a.length;i++){if(pr(a[i+1],a[i])<pr(a[i],a[i+1])){[a[i],a[i+1]]=[a[i+1],a[i]];setp(c,o);mv=1}}}keep()}}
return{o:best,v:bv}}
function place(m,g,o){const LK=lk(m),AC=actors(m),w0=m.nodes.some(n=>n.kind=='webhook')?NW:200,{it,G,C}=g,y={},lanes=[],st=a=>a.reduce((s,id,i)=>s+it[id].h+(i?sep(it[a[i-1]],it[id]):0),0);let Y=0;
LK.forEach((k,l)=>{const h=Math.max(60,...o.map(c=>st(c[l])));lanes.push({y:Y,h:h+PT+PB,top:Y+PT,bot:Y+PT+h});Y+=h+PT+PB+GAP});
o.forEach(c=>c.forEach((a,l)=>{let q=lanes[l].top;a.forEach((id,i)=>{if(i)q+=sep(it[a[i-1]],it[id]);y[id]=q;q+=it[id].h})}));
for(let k=0;k<7;k++)for(let q=0;q<C;q++){const fw=k%2==0,c=fw?q:C-1-q,S=fw?G[c-1]:G[c];if(!S)continue;o[c].forEach((a,l)=>{const w=a.map(id=>{const v=S.filter(s=>(fw?s.R:s.L)==id).map(s=>fw?y[s.L]+s.lo-s.ro:y[s.R]+s.ro-s.lo).sort((x,z)=>x-z);return v.length?v[v.length>>1]:y[id]});
for(let i=0;i<a.length;i++)w[i]=Math.max(w[i],i?w[i-1]+it[a[i-1]].h+sep(it[a[i-1]],it[a[i]]):lanes[l].top);for(let i=a.length-1;i>=0;i--)w[i]=Math.min(w[i],i<a.length-1?w[i+1]-sep(it[a[i]],it[a[i+1]])-it[a[i]].h:lanes[l].bot-it[a[i]].h);a.forEach((id,i)=>y[id]=Math.round(w[i]))})}
// pasillos: cada grupo de líneas recibe un carril vertical propio entre dos columnas
const x=[28],trk=[];let cost=0;G.forEach((S,c)=>{const N={};S.forEach(s=>{const a=y[s.L]+s.lo,b=y[s.R]+s.ro;(N[s.net]=N[s.net]||[]).push({a,b,lo:Math.min(a,b),hi:Math.max(a,b),e:s.e})});const K=Object.keys(N).filter(k=>N[k].some(s=>s.a!=s.b)),A=Object.keys(N);
const cx=(P,Q)=>{let n=0;N[P].forEach(p=>N[Q].forEach(q=>{const com=p.e.a==q.e.a||p.e.b==q.e.b;if(p.b>q.lo&&p.b<q.hi)n+=com?.6:1;if(q.a>p.lo&&q.a<p.hi)n+=com?.6:1;if(Math.abs(p.b-q.a)<7&&!(p.e.b==q.e.b))n+=40}));return n};
const M={};A.forEach(p=>A.forEach(q=>{if(p!=q)M[p+'|'+q]=cx(p,q)}));let ord=[];
A.sort((p,q)=>Math.min(...N[p].map(s=>s.lo))-Math.min(...N[q].map(s=>s.lo))||(p<q?-1:1)).forEach(p=>{let bi=0,bv=1e9;for(let i=0;i<=ord.length;i++){let v=0;ord.forEach((q,j)=>v+=j<i?M[q+'|'+p]:M[p+'|'+q]);if(v<bv){bv=v;bi=i}}ord.splice(bi,0,p)});
let mv=1,r=0;while(mv&&r++<8){mv=0;for(const p of[...ord]){const i0=ord.indexOf(p);ord.splice(i0,1);let bi=i0,bv=1e9,v0;for(let i=0;i<=ord.length;i++){let v=0;ord.forEach((q,j)=>v+=j<i?M[q+'|'+p]:M[p+'|'+q]);if(i==i0)v0=v;if(v<bv){bv=v;bi=i}}if(bv<v0-1e-9)mv=1;else bi=i0;ord.splice(bi,0,p)}}
const T={},rg=p=>[Math.min(...N[p].map(s=>s.lo))-10,Math.max(...N[p].map(s=>s.hi))+10];let mx=0;ord.forEach((p,i)=>{let t=0;for(let j=0;j<i;j++){const q=ord[j],a=rg(p),b=rg(q);cost+=M[q+'|'+p];if(a[0]<b[1]&&b[0]<a[1])t=Math.max(t,T[q]+1)}T[p]=t;mx=Math.max(mx,t)});
const w=c?NW:w0;trk.push(p=>x[c]+w+24+T[p]*11);x.push(x[c]+w+24+mx*11+32)});
const pos={},ent={};Object.values(it).forEach(i=>{if(!i.card)return;if(!m.by[i.id])ent[i.id.slice(1)]={x:x[0],y:y[i.id],w:200,h:EH};else pos[i.id]={x:x[i.c],y:y[i.id],w:NW,h:i.h}});
const W=x[C-1]+NW+28;const paths={};g.E.forEach(e=>{const p=[];e.ch.slice(1).forEach((r,i)=>{const L=it[e.ch[i]],c=L.c,ya=y[L.id]+(i?0:e.off),yb=y[r]+(r==e.b?26:0),tx=trk[c](e.net);if(!i)p.push([x[c]+(m.by[L.id]?NW+5:200),ya]);if(ya!=yb)p.push([tx,ya],[tx,yb]);if(r==e.b)p.push([x[c+1]-7,yb])});paths[e.id]=p});
return{pos,ent,paths,W,H:Y-GAP,lanes:lanes.map((l,i)=>({...l,x:0,w:W,t:AC[i][1],s:AC[i][2],row:1})),cost}}
// los pasos sin llegada se ordenan aparte, con sus propias líneas, y van en un carril debajo de los demás
function sueltos(m){const ns=m.nodes.filter(n=>n.loose).map(n=>({...n,loose:false}));if(!ns.length)return null;const by=Object.fromEntries(ns.map(n=>[n.id,n]));return solve({uno:1,entries:[],nodes:ns,by,edges:m.edges.filter(e=>by[e.a]&&by[e.b])},Math.ceil(Math.sqrt(ns.length)/1.5))}
function juntar(L,s){if(!s)return L;const dx=28-Math.min(...Object.values(s.pos).map(p=>p.x)),dy=L.H+GAP,W=Math.max(L.W,s.W+dx),pos={...L.pos},paths={...L.paths};
for(const k in s.pos)pos[k]={...s.pos[k],x:s.pos[k].x+dx,y:s.pos[k].y+dy};for(const k in s.paths)paths[k]=s.paths[k].map(p=>[p[0]+dx,p[1]+dy]);
return{...L,pos,paths,W,H:dy+s.H,lanes:[...L.lanes,{y:dy,h:s.H,x:0,t:'Pasos sueltos',s:'Nadie llega aquí',row:1,loose:1}].map(l=>({...l,w:W}))}}
// último ajuste: cambia vecinos solo si el trazado real queda con menos cruces
function polish(m,b){let mv=1,k=0;while(mv&&k++<3){mv=0;for(const c of b.r.o)for(const s of c)for(let i=0;i<s.length;i++)for(let j=i+1;j<s.length&&(j==i+1||s.length<7);j++){[s[i],s[j]]=[s[j],s[i]];const L=place(m,b.g,b.r.o);if(L.cost<b.L.cost-1e-9){b.L=L;mv=1}else[s[i],s[j]]=[s[j],s[i]]}}return b}
// las líneas largas pueden pasar por cualquier carril: con pocas se prueban todas las combinaciones; con muchas, una por una
function solve(m,cap){const lane={},mk=l=>{const g=graph(m,cap,l),r=order(g);return{g,r,L:place(m,g,r.o)}};let b=mk(lane);const N=b.g.nets;
if(N.length<4){b=polish(m,b);for(let k=0;k<b.g.nl**N.length;k++){const l={};let q=k;N.forEach(n=>{l[n]=q%b.g.nl;q=Math.floor(q/b.g.nl)});const t=polish(m,mk(l));if(t.L.cost<b.L.cost-1e-9)b=t}return b.L}
for(const net of N)for(let l=0;l<b.g.nl;l++){const t=mk({...lane,[net]:l});if(t.L.cost<b.L.cost-1e-9){b=t;lane[net]=l}}
return polish(m,b).L}
// el tope de pasos por columna parte de la raíz del total; se prueban tres y gana el de menos cruces
function best(m){const n=Math.floor(Math.sqrt(m.nodes.length));const s=sueltos(m);let w=null,wk;for(const c of[n,n+1,n+2]){const L=juntar(solve(m,c),s),r=measure(m,L),k=[r.x,r.all,r.W*r.H];if(!w||k[0]<wk[0]||(k[0]==wk[0]&&(k[1]<wk[1]||(k[1]==wk[1]&&k[2]<wk[2])))){w=L;wk=k}L.dbg=[c,...k]}return w}
const SIN=['triangle-alert','Nadie llega aquí'];
/* de lejos: bajo 0.78 cada paso es una tarjeta simple; bajo 0.3 su nombre ya no cabe a 12 px y los pasos van en grupos */
const lejos=z=>z<.3?'grupos':z<.78?'simple':'',alerta=n=>n.sin?['t-warn',...SIN]:['err','fail','pend','off'].includes(n.tag)?TAGS[n.tag]:null;
/* un grupo es lo que comparte carril y tramo de columnas. Hay tantos tramos como nombres quepan a lo ancho */
function grupos(m,L,z,min,carril,ruta){const T=Math.max(1,Math.min(6,Math.floor(L.W*z/155))),an=L.W/T,g=L.lanes.map(()=>({}));
ruta.forEach(id=>{const p=L.pos[id],t=Math.min(T-1,Math.max(0,Math.floor((p.x+p.w/2)/an))),c=g[carril(m.by[id])];(c[t]=c[t]||[]).push(id)});
// los carriles bajos crecen hasta el mínimo; si eso empuja a los de abajo fuera del mapa, los altos ceden
let y=-1e9,fin=L.H*z;const f=L.lanes.map((l,i)=>{const top=Math.max(l.y*z,y),h=Math.max(min,l.h*z);if(Object.keys(g[i]).length)y=top+h+2;return{top,h}});
for(let i=f.length-1;i>=0;i--)if(Object.keys(g[i]).length){const q=f[i];if(q.top+q.h>fin){q.h=Math.max(min,fin-q.top);q.top=fin-q.h}fin=q.top-2}
return L.lanes.flatMap((l,i)=>{const{top,h}=f[i],ancho=t=>{let k=1;while(k<2&&t+k<T&&!g[i][t+k])k++;return k}; // en un carril bajo el nombre va en una línea: ocupa también el tramo vacío de al lado
return Object.entries(g[i]).map(([t,ids])=>{const n=ids.length,a=ids.filter(k=>alerta(m.by[k])).length,p=m.by[ids[0]].title,nom=n>1?`Desde «${p}»`:p,cu=`${n} ${n==1?'paso':'pasos'}`;
return{id:i+'-'+t,ids,x:t*an+3/z,y:top/z,w:an*z*(h<62?ancho(+t):1)-6,h,nom,cu,avisos:a,lee:`${nom}, ${cu}. Carril: ${l.t}.${a?` ${a} con aviso.`:''} Acercar`}})})}
function fines(n,m){const name=id=>m?.by?.[id]?.title??id;let t='';
if(n.back?.length)t+=`<div class="n-tag">${ic('corner-up-left')}<span>Vuelve a ${esc([...new Set(n.back.map(u=>name(u.to)))].join(' y a '))}</span></div>`;
if(n.kind=='handoff')t+=`<div class="n-tag">${ic('flag')}<span>Sigue una persona</span></div>`;if(n.kind=='flow')t+=`<div class="n-tag">${ic('flag')}<span>Al enviarlo, te llega al chat</span></div>`;
if(n.end)t+=`<div class="n-tag">${ic('flag')}<span>Aquí termina</span></div>`;
const tg=TAGS[n.tag];if(tg)t+=`<div class="n-tag ${tg[0]}">${ic(tg[1])}<span>${tg[2]}</span></div>`;return t}
function card(n,m,c={}){const[kl,ki,f]=K[n.kind],name=id=>m?.by?.[id]?.title??id;let t=fines(n,m);

const sub=c.sub?`<div class="n-kind${c.subc?' '+c.subc:''}">${c.subi?ic(c.subi):''}<span>${c.sub}</span></div>`:n.sin?`<div class="n-kind avisa">${ic(SIN[0])}<span>${SIN[1]}</span></div>`:`<div class="n-kind"><span>${kl}</span></div>`;
return`<div class="node ${c.cls||''}" ${c.st?`style="${c.st}"`:''} ${c.inert?'':`tabindex="-1" role="button" data-id="${n.id}" aria-label="${esc(leer(n,m))}"`}>${c.noin||n.kind=='webhook'?'':`<i class="port l ${c.pl||''}"></i>`}<div class="n-head"><span class="n-tile fam-${f}">${ic(ki)}</span><div class="n-tit"><div class="n-name">${esc(n.title)}</div>${sub}</div></div><div class="n-body">${esc(n.body)}${n.sys?`<br><span class="text-muted">${esc(n.sys)}</span>`:''}</div>${n.rows.map((u,i)=>{const bk=u.to&&n.back?.some(b=>b.to==u.to);return`<div class="n-out"><span>${esc(u.label)}${!u.to?'<span class="text-muted"> · falta el paso</span>':''}</span>${u.to&&c.dest?`<span class="va">va a ${esc(name(u.to))}</span>`:''}${bk||c.dest==2?'':`<i class="port r ${c.pr===i?'on':''}"></i>`}</div>`}).join('')}${n.hidden?`<div class="n-out n-mas"><span>y ${n.hidden} más</span>${ic('chevron-down')}${c.dest==2||!n.fwd?.some(u=>u.i>=3)?'':'<i class="port r"></i>'}</div>`:''}${t}${simple(n)}${c.inert?`<span class="n-edit" aria-hidden="true">${ic('pencil')}Editar</span>`:''}</div>`}
function simple(n){const a=alerta(n);return`<div class="n-lejos" aria-hidden="true"><div class="nom" style="-webkit-line-clamp:${n.h>190?4:n.h>130?3:2}"><div>${ic(K[n.kind][1])}${esc(n.title)}</div></div>${a?`<span class="ojo ${a[0]}">${ic(a[1])}</span>`:''}</div>`}
/* lo que escucha quien usa un lector de pantalla: tipo, carril, mensaje, opciones con su destino y avisos */
const punto=t=>/[.!?…]$/.test(t)?t:t+'.';
function leer(n,m){const c=ACT4.find(a=>a[0]==act(n))[1],op=n.outs.map(u=>u.label+(u.to?', '+(n.back?.some(b=>b.to==u.to)?'vuelve a ':'va a ')+(m?.by?.[u.to]?.title??u.to):', falta elegir el paso')).join('; '),av=[TAGS[n.tag]?.[2],n.sin&&SIN[1]].filter(Boolean).join('. ');
return`${n.title}. ${K[n.kind][0]}. Carril: ${c}.${av?` Aviso: ${av}.`:''} Dice: ${punto(n.body)}${op?` ${n.outs.length==1?'Opción':'Opciones'}: ${op}.`:n.kind=='handoff'?' Sigue una persona.':' Aquí termina.'}`}
/* orden del recorrido: primero lo que sigue al saludo, luego las otras entradas y al final los pasos sin llegada */
function recorrido(m){const v=[],ya=new Set(),sigue=id=>{if(ya.has(id))return;ya.add(id);v.push(id);m.by[id].outs.forEach(u=>u.to&&sigue(u.to))};sigue('saludo');m.entries.forEach(e=>sigue(e.to));m.nodes.forEach(n=>n.kind=='webhook'&&sigue(n.id));m.nodes.forEach(n=>sigue(n.id));return v}
const menus={12:prep(M12()),25:prep(M25()),60:prep(M60()),sis:prep(MS())},LC={},lay=s=>LC[s]=LC[s]||best(menus[s]),ZL=1;
export{K,TAGS,prep,alerta,grupos,lejos,actors,act,lk,rp,hit,measure,best,menus,lay,ZL,SIN,leer,recorrido,ACT4,M12,M25,M60,MS};
