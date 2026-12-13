const J=async(u,m="GET")=>{const o={method:m};if(m!="GET")o.headers={"X-CSRFToken":(await(await fetch("/api/csrf")).json()).token};return fetch(u,o).then(r=>r.json())};
async function load(){const rows=await J("/api/admin/institutions"),l=document.getElementById("list");l.textContent="";
if(!rows.length)l.textContent="No colleges registered yet.";
rows.forEach(r=>{const d=document.createElement("div");d.className="row";const t=document.createElement("span");t.textContent=`${r.name} (${r.affiliation_id}) — ${r.status}`;d.append(t);
[["approve","Approve"],["suspend","Suspend"]].forEach(([a,x])=>{const b=document.createElement("button");b.textContent=x;b.onclick=async()=>{const res=await J(`/api/admin/institutions/${r.id}/${a}`,"POST");document.getElementById("aerr").textContent=res.error||"";load()};d.append(b)});l.append(d)})}
document.getElementById("out").onclick=async e=>{e.preventDefault();await J("/api/auth/logout","POST");location="/login"};load();
