const $=id=>document.getElementById(id);
const csrf=async()=>(await(await fetch("/api/csrf")).json()).token;
async function get(u){const r=await fetch(u);if(r.status===401){location="/login";throw 0}if(!r.ok)throw 0;return r.json()}
async function send(u,m,body){const h={"X-CSRFToken":await csrf()};let b=body;if(body&&!(body instanceof FormData)){h["Content-Type"]="application/json";b=JSON.stringify(body)}
const r=await fetch(u,{method:m,headers:h,body:b});return{status:r.status,data:await r.json().catch(()=>({error:r.status===413?"File is too large (2 MB max)":"Something went wrong"}))}}
function row(tb,cells){const tr=tb.insertRow();cells.forEach(c=>{const td=tr.insertCell();if(c instanceof Node)td.append(c);else td.textContent=c??"";});return tr}
function btn(t,fn,cls="mini"){const b=document.createElement("button");b.className=cls;b.textContent=t;b.onclick=fn;return b}
document.querySelectorAll("[data-close]").forEach(b=>b.onclick=()=>b.closest("dialog").close());
$("logout").onclick=async e=>{e.preventDefault();await send("/api/auth/logout","POST");location=document.body.dataset.login||"/login"};
if(location.pathname==="/student")document.body.dataset.login="/student/login";
