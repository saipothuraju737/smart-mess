const TYPES={exam_internal:"Internal examination",exam_semester:"Semester examination",festival:"Festival",holiday:"Public holiday",college_event:"College event",special_food:"Special food day",other:"Other"};
const IMPACT={reduced:"Reduced",increased:"Increased",none:"No change",unknown:"Not sure"};
const iso=d=>d.toLocaleDateString("en-CA"),shift=n=>{const x=new Date();x.setDate(x.getDate()+n);return iso(x)};
let editing=null;const say=t=>$("msg").textContent=t||"";
Object.entries(TYPES).forEach(([k,v])=>{$("type").add(new Option(v,k));$("ftype").add(new Option(v,k))});
async function load(){say();const past=$("when").value==="past";const q=new URLSearchParams({type:$("type").value,start:past?shift(-60):shift(0),end:past?shift(-1):shift(365)});
try{const d=await get("/api/events?"+q);const tb=$("t").tBodies[0];tb.textContent="";$("empty").hidden=d.events.length>0;
d.events.forEach(e=>{const a=document.createElement("span");a.className="acts";a.append(btn("Edit",()=>openForm(e)),btn("Delete",()=>remove(e)));
row(tb,[e.name+(e.note?" — "+e.note:""),TYPES[e.type],e.start_date===e.end_date?e.start_date:`${e.start_date} → ${e.end_date}`,e.meal||"All meals",IMPACT[e.impact],a])})}catch{say("Could not load events.")}}
function openForm(e){editing=e;document.querySelectorAll("#ef [data-for]").forEach(x=>x.textContent="");const f=$("ef").elements;$("ftitle").textContent=e?"Edit event":"Add event";
f.name.value=e?.name||"";f.type.value=e?.type||"exam_internal";f.start_date.value=e?.start_date||iso(new Date());f.end_date.value=e?.end_date||iso(new Date());
f.meal.value=e?.meal||"";f.impact.value=e?.impact||"unknown";f.note.value=e?.note||"";$("form").showModal()}
$("add").onclick=()=>openForm(null);
$("ef").onsubmit=async ev=>{ev.preventDefault();const body=Object.fromEntries(new FormData($("ef")));
const r=await send(editing?`/api/events/${editing.id}`:"/api/events",editing?"PUT":"POST",body);
if(r.data.ok){$("form").close();load()}else for(const[k,v]of Object.entries(r.data.errors||{}))(document.querySelector(`#ef [data-for="${k}"]`)||$("msg")).textContent=v};
async function remove(e){if(!confirm(`Delete "${e.name}"?`))return;const r=await send(`/api/events/${e.id}`,"DELETE");r.data.ok?load():say(r.data.error)}
["type","when"].forEach(i=>$(i).onchange=load);load();
