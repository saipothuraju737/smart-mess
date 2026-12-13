(async()=>{try{const m=await get("/api/student/me");$("who").textContent=m.name;$("meta").textContent=`${m.roll_no} · ${m.department||"No department"} · ${m.college}`;
const a=await get("/api/student/attendance");if(!a.records.length)$("empty").hidden=false;else{$("t").hidden=false;a.records.forEach(r=>row($("t").tBodies[0],[r.date,r.meal,r.choice==="veg"?"Veg":"Non-veg",r.source==="qr"?"QR scan":"Mess staff"]))}}catch{$("err").textContent="Could not load your attendance."}})();

$("wf").onsubmit=async e=>{e.preventDefault();$("pwmsg").textContent="";document.querySelectorAll("#wf [data-for]").forEach(x=>x.textContent="");
const r=await send("/api/auth/password","POST",Object.fromEntries(new FormData($("wf"))));
if(r.data.ok){$("wf").reset();$("pwmsg").textContent="Password changed. Other devices have been signed out."}
else for(const[k,v]of Object.entries(r.data.errors||{x:r.data.error})){const el=document.querySelector(`#wf [data-for="${k}"]`);(el||$("pwmsg")).textContent=v}};
