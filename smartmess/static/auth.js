document.querySelectorAll(".eye").forEach(b=>b.onclick=()=>{const i=b.previousElementSibling;i.type=i.type==="password"?"text":"password"});
const form=document.querySelector("form[data-url]");
if(form)form.onsubmit=async e=>{e.preventDefault();const err=form.querySelector(".err");err.textContent="";
form.querySelectorAll(".fe").forEach(x=>x.textContent="");
const body=Object.fromEntries(new FormData(form));const btn=form.querySelector(".go");btn.disabled=true;
try{const t=(await(await fetch("/api/csrf")).json()).token;
const r=await fetch(form.dataset.url,{method:"POST",headers:{"Content-Type":"application/json","X-CSRFToken":t},body:JSON.stringify(body)});
const d=await r.json().catch(()=>({error:"Something went wrong. Try again."}));
if(d.ok){if(form.dataset.next){const n=new URLSearchParams(location.search).get("next");location=d.role==="admin"?"/admin":(n&&/^\/[^\/\\]/.test(n)?n:form.dataset.next)}else{form.hidden=true;const p=document.createElement("p");p.className="okmsg";p.textContent=form.dataset.done;form.after(p)}}
else{if(d.errors)for(const[k,v]of Object.entries(d.errors)){const f=form.querySelector(`[data-for="${k}"]`);if(f)f.textContent=v}
else err.textContent=d.error||(r.status===429?"Too many attempts. Wait a minute.":"Something went wrong.")}
}catch{err.textContent="Cannot reach the server."}btn.disabled=false};
