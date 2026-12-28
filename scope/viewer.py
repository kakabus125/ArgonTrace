# SPDX-FileCopyrightText: 2026 kakabus125
# SPDX-License-Identifier: AGPL-3.0-only
# See NOTICE in the project root for additional terms under AGPLv3 section 7.

"""A standalone report renderer. No remote scripts or tracking."""

import json


def report_page(report, lang):
    payload = (
        json.dumps(report, ensure_ascii=False, separators=(",", ":"))
        .replace("<", r"\u003c")
        .replace(">", r"\u003e")
        .replace("&", r"\u0026")
    )
    return PAGE.replace("@LANG@", "en" if lang == "en" else "ru").replace("@PAYLOAD@", payload)


PAGE = r"""<!doctype html>
<html lang="@LANG@"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'">
<title>ArgonTrace Community · 0.4.2</title>
<style>
*{box-sizing:border-box}body{margin:0 auto;padding:24px clamp(14px,4vw,70px);max-width:1800px;background:#0d141e;color:#e3edf6;font:14px/1.5 system-ui,sans-serif}
header,nav,footer{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
h1{font-size:21px;letter-spacing:-.5px;margin:0 auto 0 0}b,a{color:#74e4c4}small,#scope,footer{color:#a7b9cc}
button,input{font:inherit;color:inherit;padding:7px 13px;border:1px solid #37465b;background:#162332;border-radius:6px}button:hover,tr:hover{background:#20374c;cursor:pointer}
#main{display:grid;grid-template-columns: minmax(0,1fr) minmax(240px,27%);border:1px solid #304155;border-radius:9px;overflow:hidden;margin:16px 0}
#stage{min-width:0;background:radial-gradient(#253245 .9px,transparent 1px) 0 0/19px 19px;position:relative}
nav{position:absolute;top:10px;left:10px;gap:5px}
canvas{display:block;width:100%;height:440px;touch-action:none;cursor:grab}
aside{padding:18px;border-left:1px solid #304155;background:#121d2a;overflow:auto;max-height:440px;overflow-wrap:anywhere}
pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:12px;color:#c2d4e4}
#scroll{border-block:1px solid #304155;overflow:auto;max-height:540px}
table{width:100%;border-collapse:collapse;text-align:left;font:13px/1.6 ui-monospace,monospace;white-space:nowrap}td,th{padding:9px 13px;border-bottom:1px solid #223044}th{position:sticky;top:0;background:#192739;font:600 13px system-ui}
#q{width:min(380px,100%);margin:14px 0}#note{color:#f5bf7c}footer{margin-top:14px}.sel{background:#234737}
@media(max-width:750px){#main{grid-template-columns:1fr}aside{max-height:230px;border:0;border-top:1px solid #304155}canvas{height:340px}}
</style>
<header><h1><b>ArgonTrace</b> <span id="title"></span></h1><small>Community · 0.4.2</small><button id="save">↓ JSON</button></header>
<p id="scope"></p><div id="note"></div>
<div id="main"><div id="stage"><canvas id="map"></canvas><nav><button id="minus">−</button><button id="plus">+</button><button id="fit"></button></nav></div><aside id="info"></aside></div>
<input id="q" type="search"><span id="total"></span>
<div id="scroll"><table><thead></thead><tbody></tbody></table></div><footer id="footer"></footer>
<script type="application/json" id="data">@PAYLOAD@</script>
<script>
'use strict';
const $=i=>document.getElementById(i),d=JSON.parse($('data').textContent),ru=document.documentElement.lang==='ru',tr=(a,b)=>ru?a:b;
const graph=d.mode==='trace',rows=d.edges||d.results||d.moves||(d.receipt&&d.receipt.moves)||d.coverage||[],nodes=d.nodes||[];
const txt=(p,t)=>{p.textContent=t},short=s=>(s=String(s||''),s.length>23?s.slice(0,10)+'…'+s.slice(-8):s);
const el=(tag,to,s)=>{let o=document.createElement(tag);to.appendChild(o);if(s!==undefined)txt(o,s);return o};
txt($('title'),' / '+(graph?'Trace Funds':d.mode)+'  '+[...new Set([(d.network||'').toUpperCase(),d.coin].filter(Boolean))].join(' · '));
txt($('note'),(d.partial?tr('Неполные данные. ','Partial coverage. '):'')+(d.warnings||[]).join(' · '));
const time=d.options||d.window||{},span=time.start?time.start+' → '+time.end:'';
txt($('scope'),(graph?tr('Адреса ','Addresses ')+nodes.length+tr(' · Переводы ',' · Transfers ')+rows.length+tr(' · Развилки ',' · Splits ')+d.splits+'  ·  ':'')+span);
txt($('fit'),tr('Весь граф','Fit graph'));$('q').placeholder=tr('Адрес, метка, TXID или сумма','Address, label, TXID or value');
$('save').onclick=()=>{let a=document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify(d,null,2)],{type:'application/json'}));a.download='ArgonTrace-'+d.mode+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),2000)};
const info=$('info'),map=$('map'),ctx=map.getContext('2d'),byId=new Map(),layers=new Map(),groups=new Map();
let selected=null,focus=null,dx=0,dy=0,z=1,pointer=null,w=1,h=1;
function details(item,label){
 info.replaceChildren();el('b',info,label);
 if(item.explorer&&item.explorer.startsWith('https://')){el('br',info);let a=el('a',info,tr('Открыть в обозревателе ↗','Open explorer ↗'));a.href=item.explorer;a.rel='noreferrer noopener';a.target='_blank'}
 el('pre',info,JSON.stringify(item,null,2));info.scrollTop=0
}
function pick(row){selected=row;focus=null;details(row,tr('Перевод','Transfer'));draw();filter()}
function nodeInfo(n){selected=null;focus=n.address;details(n,tr('Адрес','Address'));draw();filter()}
function summary(){let {edges,results,moves,nodes,...r}=d;details(r,tr('Параметры и источники','Parameters and sources'))}
const cols=d.mode==='diagnostics'?['network','status','tip','requests','elapsed']:['time','network','coin','value',...(graph?['model','depth']:d.mode==='search'?['score']:[]),'sender','recipient','txid','event','memo'];
const titles={time:'UTC',network:'Сеть',coin:'Актив',value:'Сумма',model:'По модели',depth:'Шаг',sender:'Отправитель',recipient:'Получатель',txid:'TXID',event:'Операция',score:'Балл',memo:'Комментарий',status:'Статус',tip:'Высота',requests:'Запросы',elapsed:'Секунды'};
const head=el('tr',document.querySelector('thead'));for(const key of cols)el('th',head,ru?titles[key]:key);
function filter(){
 let q=$('q').value.trim().toLowerCase(),body=document.querySelector('tbody'),count=0;
 body.replaceChildren();
 for(const x of rows){
 let labels=[x.sender,x.recipient].map(a=>byId.get(a)?.label||'');
 if(q&&!(cols.map(c=>x[c]).concat(labels).join(' ').toLowerCase().includes(q)))continue;
 let t=el('tr',body);count++;if(x===selected||(focus&&[x.sender,x.recipient].includes(focus)))t.className='sel';
 t.onclick=()=>pick(x);
 for(const k of cols){let v=String(x[k]??'');let td=el('td',t,['time','value','model'].includes(k)?v:short(v));td.title=v}
 }
 txt($('total'),'  '+count+' / '+rows.length)
}
$('q').oninput=filter;
function layout(){
 for(let n of nodes){let col=layers.get(n.depth)||[];layers.set(n.depth,col);let pos={...n,x:n.depth*244,y:0};col.push(pos);byId.set(n.address,pos)}
 for(let col of layers.values())col.forEach((v,i)=>v.y=(i-(col.length-1)/2)*96)
 for(let row of rows){let key=JSON.stringify([row.sender,row.recipient]);if(!groups.has(key))groups.set(key,{a:byId.get(row.sender),b:byId.get(row.recipient),rows:[]});groups.get(key).rows.push(row)}
}
function draw(){
 if(!graph)return;
 const C=ctx,ratio=devicePixelRatio||1;C.setTransform(ratio,0,0,ratio,0,0);C.clearRect(0,0,w,h);
 C.translate(dx,dy);C.scale(z,z);C.textAlign='center';C.textBaseline='middle';C.font='12px system-ui';
 for(const g of groups.values()){
  let {a,b,rows}=g,act=rows.includes(selected)||focus===a.address||focus===b.address;
  const x=b.x-a.x,y=b.y-a.y,len=Math.hypot(x,y)||1,ux=x/len,uy=y/len;
  let mx=(a.x+b.x)/2,my=(a.y+b.y)/2;
  let cx=mx+uy*48,cy=my-ux*48;
  if(a===b){cx=a.x+63;cy=a.y-73}
  let alpha=Math.atan2(b.y-cy,b.x-cx),tx=b.x-22*Math.cos(alpha),ty=b.y-22*Math.sin(alpha);
  g.path=new Path2D();g.path.moveTo(a.x,a.y);if(a===b){
   // A transfer back to the same script needs two independent tangents.
   g.path.bezierCurveTo(a.x-63,a.y-73,cx,cy,tx,ty);
   g.x=a.x+(tx-a.x)/8;g.y=a.y-54.75+(ty-a.y)/8;
  }else{
   g.path.quadraticCurveTo(cx,cy,tx,ty);
   g.x=(a.x+2*cx+tx)/4;g.y=(a.y+2*cy+ty)/4;
  }
  C.lineWidth=act?3:1.55;C.strokeStyle=C.fillStyle=act?'#f4cb82':'#638fa9';C.stroke(g.path);
  C.save();C.translate(tx,ty);C.rotate(alpha);C.beginPath();C.moveTo(1,0);C.lineTo(-10,-5);C.lineTo(-10,5);C.closePath();C.fill();C.restore();
  if(z>.33){let msg=rows.length===1?rows[0].value:'× '+rows.length;let width=C.measureText(msg).width+14;C.fillStyle='#0d141e';C.fillRect(g.x-width/2,g.y-10,width,20);C.fillStyle=act?'#ffcd85':'#b8cbdb';C.fillText(msg,g.x,g.y)}
 }
 for(const v of byId.values()){
  C.beginPath();C.arc(v.x,v.y,18,0,Math.PI*2);C.fillStyle=v.address===d.root?'#77e7c2':v.exchange?'#ffbf74':'#73b5ec';C.fill();
  if(v.address===focus||selected&&[selected.sender,selected.recipient].includes(v.address)){C.strokeStyle='#fff';C.lineWidth=3;C.stroke()}
  C.fillStyle='#081727';C.fillText(v.depth,v.x,v.y);
  if(z>.29){C.fillStyle='#e3edf6';C.fillText(short(v.label||v.address),v.x,v.y+33)}
 }
}
function fit(){
 let ratio=devicePixelRatio||1;w=map.clientWidth;h=map.clientHeight;map.width=w*ratio;map.height=h*ratio;
 let right=Math.max(0,...Array.from(byId.values(),v=>v.x)),bottom=Math.max(0,...Array.from(byId.values(),v=>v.y));
 z=Math.min(1.45,w/(right+210),(h-50)/(2*bottom+105));dx=(w-right*z)/2;dy=h/2+8;draw()
}
function zoom(n,x=w/2,y=h/2){let newZ=Math.min(5,Math.max(.0005,z*n));dx=x-(x-dx)*newZ/z;dy=y-(y-dy)*newZ/z;z=newZ;draw()}
if(graph){
 layout();fit();addEventListener('resize',fit);$('fit').onclick=()=>{focus=selected=null;fit();summary();filter()};
 $('minus').onclick=()=>zoom(.8);$('plus').onclick=()=>zoom(1.25);
 map.onwheel=e=>{e.preventDefault();zoom(e.deltaY<0?1.13:.88,e.offsetX,e.offsetY)};
 map.onpointerdown=e=>{map.setPointerCapture(e.pointerId);pointer={x:e.offsetX,y:e.offsetY,drag:false,node:Array.from(byId.values()).find(v=>Math.hypot(v.x*z+dx-e.offsetX,v.y*z+dy-e.offsetY)<Math.max(9,22*z))}};
 map.onpointermove=e=>{if(!pointer)return;let x=e.offsetX-pointer.x,y=e.offsetY-pointer.y;
 if(Math.abs(x)+Math.abs(y)>2)pointer.drag=true;
 if(pointer.node){pointer.node.x+=x/z;pointer.node.y+=y/z}else{dx+=x;dy+=y}pointer.x=e.offsetX;pointer.y=e.offsetY;draw()};
 map.onpointerup=e=>{
 let p=pointer;pointer=null;if(!p||p.drag)return;
 if(p.node){nodeInfo(p.node);return}
 let x=(e.offsetX-dx)/z,y=(e.offsetY-dy)/z;ctx.save();ctx.resetTransform();ctx.lineWidth=14/z;
 let g=Array.from(groups.values()).find(g=>ctx.isPointInStroke(g.path,x,y)||Math.hypot(g.x-x,g.y-y)<14/z);ctx.restore();
 if(g){let i=(g.rows.indexOf(selected)+1)%g.rows.length;pick(g.rows[i])}
 else{focus=selected=null;summary();filter();draw()}
 };
 map.onpointercancel=()=>pointer=null;
 txt($('footer'),tr('Сумма взята из операции. Доля по модели зависит от правил распределения и полноты истории.','Observed value comes from the transfer. Modeled share depends on allocation rules and history coverage.')+' · '+d.method);
}else{$('stage').style.display='none';$('main').style.gridTemplateColumns='1fr';info.style.maxHeight='245px'}
summary();filter();
</script></html>"""
