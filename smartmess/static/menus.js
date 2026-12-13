const MEALS=["breakfast","lunch","dinner"],LEVEL=["","Weekly special","Special","Big special"];
const iso=d=>d.toLocaleDateString("en-CA"),add=(d,n)=>{const x=new Date(d);x.setDate(x.getDate()+n);return x};
const monday=d=>{const x=new Date(d.getFullYear(),d.getMonth(),d.getDate());x.setDate(x.getDate()-((x.getDay()+6)%7));return x};
let start=monday(new Date()),editing=null,menus={},cur=null;
const say=t=>$("msg").textContent=t||"";
function cell(td,date,meal){const m=menus[date+meal];td.textContent="";const b=document.createElement("button");b.className="cellbtn";
if(m){const n=document.createElement("strong");n.textContent=(m.special_level?"★ ":"")+m.name;b.append(n);
const tags=[m.veg&&"Veg",m.nonveg&&"Non-veg",m.dessert&&"Dessert",m.special_level&&LEVEL[m.special_level],m.demand_category!=="normal"&&(m.demand_category==="high"?"Higher demand":"Lower demand")].filter(Boolean).join(" · ");
const t=document.createElement("small");t.textContent=tags;b.append(document.createElement("br"),t)}else{b.textContent="+ Add";b.classList.add("empty")}
b.onclick=()=>openForm(date,meal,m);td.append(b)}
async function load(){say();const end=add(start,6);$("range").textContent=`${start.toLocaleDateString(undefined,{day:"numeric",month:"short"})} – ${end.toLocaleDateString(undefined,{day:"numeric",month:"short",year:"numeric"})}`;
try{const[m,e]=await Promise.all([get(`/api/menus?start=${iso(start)}&end=${iso(end)}`),get(`/api/events?start=${iso(start)}&end=${iso(end)}`)]);
menus={};m.menus.forEach(x=>menus[x.date+x.meal]=x);const tb=$("grid").tBodies[0];tb.textContent="";
for(let i=0;i<7;i++){const d=add(start,i),ds=iso(d),tr=tb.insertRow(),h=tr.insertCell();h.textContent=d.toLocaleDateString(undefined,{weekday:"short",day:"numeric",month:"short"});
e.events.filter(v=>v.start_date<=ds&&v.end_date>=ds).forEach(v=>{const s=document.createElement("small");s.className="evt";s.textContent=v.name+(v.meal?` (${v.meal})`:"");h.append(document.createElement("br"),s)});
MEALS.forEach(meal=>cell(tr.insertCell(),ds,meal))}}catch{say("Could not load the menu.")}specials()}
async function specials(){try{const d=await get(`/api/menus?start=${iso(new Date())}&end=${iso(add(new Date(),30))}&special=1`);const ul=$("specials");ul.textContent="";$("sempty").hidden=d.menus.length>0;
d.menus.forEach(m=>{const li=document.createElement("li");li.textContent=`${m.date} · ${m.meal} · ${m.name}`+(m.special_level?` · ${LEVEL[m.special_level]}`:"");ul.append(li)})}catch{}}
function openForm(date,meal,m){editing=m;cur={date,meal};document.querySelectorAll("#mf [data-for]").forEach(x=>x.textContent="");const f=$("mf").elements;
$("ftitle").textContent=`${meal[0].toUpperCase()+meal.slice(1)} · ${date}`;f.name.value=m?.name||"";f.description.value=m?.description||"";f.veg.checked=m?m.veg:true;f.nonveg.checked=m?m.nonveg:false;f.dessert.checked=!!m?.dessert;
f.special_level.value=m?.special_level??0;f.demand_category.value=m?.demand_category||"normal";$("del").hidden=!m;$("form").showModal()}
$("mf").onsubmit=async e=>{e.preventDefault();const f=$("mf").elements;
const r=await send("/api/menus","PUT",{...cur,name:f.name.value,description:f.description.value,veg:f.veg.checked,nonveg:f.nonveg.checked,dessert:f.dessert.checked,special_level:+f.special_level.value,demand_category:f.demand_category.value});
if(r.data.ok){$("form").close();load()}else for(const[k,v]of Object.entries(r.data.errors||{}))(document.querySelector(`#mf [data-for="${k}"]`)||$("msg")).textContent=v};
$("del").onclick=async()=>{if(!confirm("Delete this meal?"))return;const r=await send(`/api/menus/${editing.id}`,"DELETE");if(r.data.ok){$("form").close();load()}else say(r.data.error)};
$("copy").onclick=async()=>{if(!confirm("Copy last week's meals into this week? Meals already here are kept."))return;const r=await send("/api/menus/copy","POST",{from:iso(add(start,-7)),to:iso(start)});
r.data.ok?(say(`${r.data.created} meals copied, ${r.data.skipped} already existed.`),load()):say(Object.values(r.data.errors||{})[0])};
$("prev").onclick=()=>{start=add(start,-7);load()};$("next").onclick=()=>{start=add(start,7);load()};$("today").onclick=()=>{start=monday(new Date());load()};
$("goto").onchange=()=>{if($("goto").value){start=monday(new Date($("goto").value+"T00:00"));load()}};load();
