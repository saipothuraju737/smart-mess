const say=t=>$("msg").textContent=t||"";
function errors(form,e){form.querySelectorAll("[data-for]").forEach(x=>x.textContent="");for(const[k,v]of Object.entries(e||{})){const el=form.querySelector(`[data-for="${k}"]`);(el||$("msg")).textContent=v}}
async function load(){try{const d=await get("/api/profile"),c=d.college,dl=$("college");dl.textContent="";
[["College / mess",c.name],["Official name",c.official_name],["Affiliation ID",c.affiliation_id],["Account status",c.status],["Student capacity",c.capacity],["Safety margin",c.safety_margin+"%"]].forEach(([a,b])=>{const t=document.createElement("dt"),v=document.createElement("dd");t.textContent=a;v.textContent=b;dl.append(t,v)});
$("pf").elements.full_name.value=d.owner.full_name;$("pf").elements.mobile.value=d.owner.mobile||"";$("uname").textContent=d.owner.username;$("email").textContent=d.owner.email}catch{say("Could not load your profile.")}}
$("pf").onsubmit=async e=>{e.preventDefault();say();const r=await send("/api/profile","PUT",Object.fromEntries(new FormData($("pf"))));errors($("pf"),r.data.errors);if(r.data.ok)say("Details saved.")};
$("wf").onsubmit=async e=>{e.preventDefault();say();const r=await send("/api/auth/password","POST",Object.fromEntries(new FormData($("wf"))));errors($("wf"),r.data.errors||(r.data.ok?{}:{x:r.data.error}));
if(r.data.ok){$("wf").reset();say("Password changed. Other devices have been signed out.")}};
load();
