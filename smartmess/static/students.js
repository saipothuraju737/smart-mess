let editing=null,lastCodes=[];
const clear=()=>{$("msg").textContent="";document.querySelectorAll("#sf [data-for]").forEach(x=>x.textContent="")};
async function load(){const p=new URLSearchParams({q:$("q").value,department:$("dept").value,year:$("year").value,status:$("status").value});
try{const d=await get("/api/students?"+p);const keep=$("dept").value;$("dept").length=1;d.departments.forEach(x=>$("dept").add(new Option(x,x)));$("dept").value=keep;
const tb=$("t").tBodies[0];tb.textContent="";$("empty").hidden=d.students.length>0;
d.students.forEach(s=>{const a=document.createElement("span");a.className="acts";
a.append(btn("Edit",()=>openForm(s)),btn("History",()=>history(s)),btn("New code",()=>newCode(s)),btn(s.active?"Deactivate":"Reactivate",()=>toggle(s)));
row(tb,[s.roll_no,s.name,s.department||"—",s.year||"—",!s.active?"Inactive":s.activated?"Active":"Awaiting activation",a])})}catch{$("msg").textContent="Could not load students."}}
function openForm(s){editing=s;clear();$("ftitle").textContent=s?"Edit student":"Add student";
["name","roll_no","department","year","email","mobile"].forEach(k=>$("sf").elements[k].value=s?.[k]??"");$("form").showModal()}
$("add").onclick=()=>openForm(null);
$("sf").onsubmit=async e=>{e.preventDefault();clear();const body=Object.fromEntries(new FormData($("sf")));
const r=await send(editing?`/api/students/${editing.id}`:"/api/students",editing?"PUT":"POST",body);
if(r.data.ok){$("form").close();if(r.data.code)showCodes([{roll_no:r.data.student.roll_no,name:r.data.student.name,code:r.data.code}]);load()}
else for(const[k,v]of Object.entries(r.data.errors||{error:r.data.error})){const f=document.querySelector(`#sf [data-for="${k}"]`);(f||$("msg")).textContent=v}};
function showCodes(list){lastCodes=list;const tb=$("ct").tBodies[0];tb.textContent="";list.forEach(c=>row(tb,[c.roll_no,c.name,c.code]));$("codes").showModal()}
const safe=v=>/^[=+\-@\t\r]/.test(v)?"'"+v:v;
$("dl").onclick=()=>{const t=["Roll number,Name,Activation code",...lastCodes.map(c=>[c.roll_no,c.name,c.code].map(v=>'"'+safe(String(v)).replace(/"/g,'""')+'"').join(","))].join("\n");
const a=document.createElement("a");a.href=URL.createObjectURL(new Blob([t],{type:"text/csv"}));a.download="activation-codes.csv";a.click()};
async function toggle(s){const r=await send(`/api/students/${s.id}/${s.active?"deactivate":"activate"}`,"POST");r.data.ok?load():$("msg").textContent=r.data.error}
async function newCode(s){const r=await send(`/api/students/${s.id}/code`,"POST");r.data.ok?showCodes([{roll_no:s.roll_no,name:s.name,code:r.data.code}]):$("msg").textContent=r.data.error}
async function history(s){try{const d=await get(`/api/students/${s.id}/attendance`);$("htitle").textContent=`Attendance · ${s.name}`;const tb=$("ht").tBodies[0];tb.textContent="";
$("hempty").hidden=d.records.length>0;$("ht").hidden=!d.records.length;d.records.forEach(r=>row(tb,[r.date,r.meal,r.choice==="veg"?"Veg":"Non-veg",r.source==="qr"?"QR scan":"Mess staff"]));$("hist").showModal()}catch{$("msg").textContent="Could not load history."}}
$("file").onchange=async()=>{const f=$("file").files[0];if(!f)return;clear();const fd=new FormData();fd.append("file",f);$("msg").textContent="Importing…";
const r=await send("/api/students/import","POST",fd);$("file").value="";
if(!r.data.ok){$("msg").textContent=r.data.error;return}
$("msg").textContent=`${r.data.created} added, ${r.data.skipped.length} skipped`+(r.data.skipped.length?": "+r.data.skipped.slice(0,5).map(s=>`row ${s.row} (${s.error})`).join("; "):"");
if(r.data.codes.length)showCodes(r.data.codes);load()};
let tm;["q","dept","year","status"].forEach(i=>$(i).oninput=()=>{clearTimeout(tm);tm=setTimeout(load,250)});
load();
