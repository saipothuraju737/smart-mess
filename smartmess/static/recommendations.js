let last=null;const say=t=>$("msg").textContent=t||"";const iso=d=>d.toLocaleDateString("en-CA");const cap=s=>s[0].toUpperCase()+s.slice(1);
const f=x=>x===null||x===undefined?"—":x;
async function settings(){try{const s=await get("/api/settings");$("sf").elements.safety_margin.value=s.safety_margin;$("sf").elements.capacity.value=s.capacity;
$("cap").textContent=`Active students: ${s.active_students}. Recommendations use the lower of active students and capacity (${s.effective}).`}catch{say("Could not load settings.")}}
$("sf").onsubmit=async e=>{e.preventDefault();$("serr").textContent="";const r=await send("/api/settings","PUT",Object.fromEntries(new FormData($("sf"))));
if(r.data.safety_margin!==undefined){say("Settings saved.");settings()}else $("serr").textContent=Object.values(r.data.errors||{error:r.data.error}).join(" ")};
async function calc(save){say();const b={...Object.fromEntries(new FormData($("rf"))),save};
for(const el of document.querySelectorAll("[form=rf]"))if(el.value!=="")b[el.name]=el.value;
const r=await send("/api/recommendations","POST",b);if(!r.data.ok){say(r.data.error);return}const d=r.data,p=d.prediction,c=d.recommendation;last=b;$("out").hidden=false;
$("banner").textContent=p.status==="insufficient"&&!c?"Not enough history yet. Enter your own numbers under 'set your own limits'.":p.status==="insufficient"?"Based on your own numbers (no prediction history yet).":p.status==="preliminary"?"Preliminary — a rough guide only.":"Based on your recorded history.";
$("banner").className="banner "+p.status;const tb=$("rt").tBodies[0];tb.textContent="";
if(c){row(tb,["Veg",c.demand.veg,`+${c.margin}%`,c.veg]);row(tb,["Non-veg",c.demand.nonveg,`+${c.margin}%`,c.nonveg]);row(tb,["Total",c.demand.total,"",c.total]).style.fontWeight="700"}
$("save").disabled=!c;$("method").textContent=(p.method?"Method: "+p.method+". ":"")+(p.menu?"Menu: "+p.menu+".":"");
const ul=$("notes");ul.textContent="";p.notes.forEach(n=>{const li=document.createElement("li");li.textContent=n;ul.append(li)});
if(d.saved){say("Saved.");history()}}
$("rf").onsubmit=e=>{e.preventDefault();calc(false)};$("save").onclick=()=>calc(true);
async function history(){try{const d=await get("/api/recommendations");const tb=$("ht").tBodies[0];tb.textContent="";$("empty").hidden=d.recommendations.length>0;$("ht").hidden=!d.recommendations.length;
const s=d.summary;$("sum").textContent=s.compared?`Compared ${s.compared} meals: recommendation covered attendance ${s.covered} times and fell short ${s.short} times. Average difference between expected and actual: ${s.mean_abs_error} students.`:"No saved meal has recorded attendance to compare yet.";
d.recommendations.forEach(r=>row(tb,[r.date,cap(r.meal),`${r.predicted.total} (${r.predicted.veg} veg, ${r.predicted.nonveg} non-veg)`,`${r.recommended.total} (${r.recommended.veg} veg, ${r.recommended.nonveg} non-veg)`,
r.actual?`${r.actual.total} (${r.actual.veg} veg, ${r.actual.nonveg} non-veg)`:"—",r.actual?(r.outcome==="covered"?`Covered, ${r.extra_servings} spare`:`Short by ${r.short_by}`):cap(r.outcome),
r.cooked?`${r.cooked.plates} cooked, ${r.cooked.waste_plates} wasted`:"Not recorded"]))}catch{say("Could not load saved recommendations.")}}
const t=new Date();t.setDate(t.getDate()+1);$("rf").elements.date.value=iso(t);settings();history();
