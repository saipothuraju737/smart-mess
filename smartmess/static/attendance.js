const WIN=["breakfast","lunch","dinner"];
const show=t=>$("msg").textContent=t||"";
const today=()=>new Date().toLocaleDateString("en-CA");
async function qrState(){try{const d=await get("/api/qr");$("qrstate").textContent=d.active?"A QR code is active.":"No active QR code. Generate one to start taking attendance.";$("rev").disabled=!d.active}catch{show("Could not load QR status")}}
$("gen").onclick=async()=>{if(!confirm("Generate a new QR code? The old one stops working."))return;const r=await send("/api/qr","POST");
if(!r.data.ok)return show(r.data.error);$("qrname").textContent=r.data.college;$("qrimg").src=$("qrdl").href=r.data.image;$("qrbox").hidden=false;qrState()};
$("rev").onclick=async()=>{if(!confirm("Revoke the QR code? Nobody can scan until you generate a new one."))return;const r=await send("/api/qr/revoke","POST");r.data.ok?($("qrbox").hidden=true,qrState()):show(r.data.error)};
$("qrprint").onclick=()=>window.print();
async function windows(){try{const w=await get("/api/attendance/windows");const f=$("wf");f.textContent="";
WIN.forEach(m=>{const l=document.createElement("label");l.append(m[0].toUpperCase()+m.slice(1));
["0","1"].forEach(i=>{const x=document.createElement("input");x.type="time";x.name=m+i;x.value=w[m][i];x.required=true;l.append(x)});f.append(l)})}catch{show("Could not load meal times")}}
$("wsave").onclick=async()=>{const f=$("wf").elements,b={};WIN.forEach(m=>b[m]=[f[m+"0"].value,f[m+"1"].value]);const r=await send("/api/attendance/windows","PUT",b);show(r.data.ok?"":r.data.error);if(r.data.ok)show("Meal times saved.")};
async function list(){try{const d=await get(`/api/attendance?date=${$("day").value}&meal=${$("meal").value}`);const tb=$("t").tBodies[0];tb.textContent="";
$("counts").textContent=`Total ${d.counts.total} · Veg ${d.counts.veg} · Non-veg ${d.counts.nonveg}`;$("empty").hidden=d.records.length>0;$("t").hidden=!d.records.length;
d.records.forEach(r=>row(tb,[r.time,r.roll_no,r.name,r.meal,r.choice==="veg"?"Veg":"Non-veg",r.source==="qr"?"QR scan":"Manual",
btn("Remove",async()=>{if(!confirm(`Remove attendance for ${r.name}?`))return;const x=await send(`/api/attendance/${r.id}`,"DELETE");x.data.ok?list():show(x.data.error)})]))}catch{show("Could not load attendance")}}
$("mf").onsubmit=async e=>{e.preventDefault();const b=Object.fromEntries(new FormData($("mf")));if(!b.date)delete b.date;const r=await send("/api/attendance/manual","POST",b);
if(r.data.ok){show("Marked present.");$("mf").elements.roll_no.value="";list()}else show(r.data.error)};
$("day").value=today();$("mf").elements.date.value=today();["day","meal"].forEach(i=>$(i).onchange=list);qrState();windows();list();
