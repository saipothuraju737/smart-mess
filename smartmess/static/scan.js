document.getElementById("paste").onsubmit=e=>e.preventDefault();
const $=id=>document.getElementById(id);let token=null,stream=null;
const parse=raw=>{raw=String(raw||"").trim();const m=raw.match(/[#&?]t=([\w-]+)\s*$/)||raw.match(/^([\w-]{20,})$/);return m&&m[1]};
const csrf=async()=>(await(await fetch("/api/csrf")).json()).token;
const post=async b=>{const r=await fetch("/api/attendance/scan",{method:"POST",headers:{"Content-Type":"application/json","X-CSRFToken":await csrf()},body:JSON.stringify(b)});return{status:r.status,d:await r.json().catch(()=>({error:r.status===429?"Too many attempts. Wait a minute.":"Something went wrong."}))}};
function gotToken(t){token=t;if(stream)stream.getTracks().forEach(x=>x.stop());$("cam").hidden=$("paste").hidden=true;$("pick").hidden=false;$("status").textContent="QR code read. Choose your food to finish.";history.replaceState(null,"",location.pathname)}
async function camera(){$("paste").hidden=false;if(!("BarcodeDetector" in window)||!navigator.mediaDevices?.getUserMedia){$("status").textContent="Scan the mess QR code with your phone's camera app, or paste its link below.";return}
try{stream=await navigator.mediaDevices.getUserMedia({video:{facingMode:"environment"}});$("video").srcObject=stream;await $("video").play();$("cam").hidden=false;$("status").textContent="Scan the QR code in the mess.";
const det=new BarcodeDetector({formats:["qr_code"]});const tick=async()=>{if(token)return;try{const c=await det.detect($("video"));const t=c.length&&parse(c[0].rawValue);if(t)return gotToken(t)}catch{}setTimeout(tick,400)};tick()}
catch{$("status").textContent="Camera unavailable. Scan with your phone's camera app, paste the link below, or ask the mess staff to mark you."}}
$("usel").onclick=()=>{const t=parse($("link").value);t?gotToken(t):$("err").textContent="That does not look like a mess QR link."};
document.querySelectorAll("[data-c]").forEach(b=>b.onclick=async()=>{$("err").textContent="";const r=await post({token,choice:b.dataset.c});
if(r.d.ok){$("pick").hidden=true;$("status").textContent="";$("done").hidden=false;$("done").textContent=`✔ Present — ${r.d.name}, ${r.d.college}, ${r.d.date}, ${r.d.meal[0].toUpperCase()+r.d.meal.slice(1)} (${r.d.choice==="veg"?"Veg":"Non-veg"})`}
else{$("err").textContent=r.d.error||"Could not mark attendance";if(r.status!==409&&r.status!==429){token=null;$("pick").hidden=true;camera()}else $("pick").hidden=true}});
(async()=>{const me=(await(await fetch("/api/me")).json()).user;const fromHash=parse(location.hash);
if(!me||me.role!=="student"){location="/student/login?next="+encodeURIComponent("/scan"+location.hash);return}
if(fromHash)gotToken(fromHash);else camera()})();
