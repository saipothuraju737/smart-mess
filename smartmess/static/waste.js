const say=t=>$("msg").textContent=t||"";const iso=d=>d.toLocaleDateString("en-CA");const cap=s=>s[0].toUpperCase()+s.slice(1);const F=$("wf").elements;
const pct=x=>x===null||x===undefined?"":` (${Math.round(x*100)}%)`;
async function hint(){try{const d=await get(`/api/waste/context?date=${F.date.value}&meal=${F.meal.value}`);
$("hint").textContent=[d.recommended!==null?`Recommended: ${d.recommended}`:"No saved recommendation",d.attendance?`Attendance recorded: ${d.attendance.total} (${d.attendance.veg} veg, ${d.attendance.nonveg} non-veg)`:"No attendance recorded"].join(" · ");
if(d.existing){const e=d.existing;["cooked","waste_plates","shortage","waste_kg","veg_waste_plates","nonveg_waste_plates"].forEach(k=>F[k].value=e[k]??"");F.notes.value=e.notes||""}}catch{}}
$("wf").onsubmit=async e=>{e.preventDefault();say();document.querySelectorAll("#wf [data-for]").forEach(x=>x.textContent="");const r=await send("/api/waste","PUT",Object.fromEntries(new FormData($("wf"))));
if(r.data.ok){say("Saved.");load();insights()}else for(const[k,v]of Object.entries(r.data.errors||{error:r.data.error})){const el=document.querySelector(`#wf [data-for="${k}"]`);(el||$("msg")).textContent=v}};
["date","meal"].forEach(n=>F[n].onchange=hint);
async function load(){try{const d=await get("/api/waste");const tb=$("t").tBodies[0];tb.textContent="";$("empty").hidden=d.records.length>0;$("t").hidden=!d.records.length;
d.records.forEach(r=>{const v=r.vs_previous;const cmp=v?`${v.change_in_waste_plates===0?"same waste":Math.abs(v.change_in_waste_plates)+" plates "+(v.change_in_waste_plates<0?"less":"more")} waste than ${v.date}`:"First record";
const del=btn("Delete",async()=>{if(!confirm("Delete this record?"))return;const x=await send(`/api/waste/${r.id}`,"DELETE");x.data.ok?(load(),insights()):say(x.data.error)});
row(tb,[r.date,cap(r.meal),r.recommended_total??"—",r.attendance_total??"—",r.cooked,`${r.waste_plates}${pct(r.waste_share)}${r.waste_kg!==null?" · "+r.waste_kg+" kg":""}`,r.shortage||"0",cmp,del])})}catch{say("Could not load records.")}}
async function insights(){try{const d=await get("/api/waste/insights");const s=d.summary,t=$("tiles");t.textContent="";
[["Meals recorded",s.meals],["Plates wasted",s.waste_plates+(s.waste_share!==null?` (${Math.round(s.waste_share*100)}% of cooked)`:"")],["Plates short",s.shortage_plates],["Weight recorded",s.meals_with_kg?`${s.waste_kg_recorded} kg (${s.meals_with_kg} meals)`:"not recorded"]].forEach(([a,b])=>{const c=document.createElement("div");c.className="stat";const x=document.createElement("span");x.textContent=a;const y=document.createElement("strong");y.style.fontSize="1.3rem";y.textContent=b;c.append(x,y);t.append(c)});
const f=$("finds");f.textContent="";d.findings.forEach(x=>{const li=document.createElement("li");li.textContent=x.text+" ";const b=document.createElement("small");b.className="muted";b.textContent=`(${x.basis})`;li.append(b);f.append(li)});
$("iempty").hidden=d.findings.length>0;$("inote").textContent=d.note;
const tr=d.trend;$("trend").hidden=!tr.enough_data;if(tr.enough_data){const x=d.findings.find(y=>y.kind==="trend");$("trend").textContent=x?x.text:"";$("trend").className="banner "+(tr.change_in_waste_plates<=0?"":"preliminary")}}catch{say("Could not load insights.")}}
F.date.value=iso(new Date());F.date.max=iso(new Date());hint();load();insights();
