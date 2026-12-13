const LEVEL={none:"Not enough data",preliminary:"Preliminary (rough guide)",model:"Trained models compared"};
const say=t=>$("msg").textContent=t||"";const iso=d=>d.toLocaleDateString("en-CA");
const fmt=x=>x===null||x===undefined?"—":x;
async function ready(){try{const d=await get("/api/demand/status");const tb=$("ready").tBodies[0];tb.textContent="";
Object.entries(d.meals).forEach(([m,v])=>row(tb,[m[0].toUpperCase()+m.slice(1),v.observations,v.first||"—",v.last||"—",LEVEL[v.status]]));
$("needs").textContent=`Active students: ${d.eligible}. ${d.needs.min} recorded meals give a rough estimate; ${d.needs.model} let the system compare machine-learning models.`}catch{say("Could not load data status.")}}
async function perf(){try{const d=await get("/api/demand/performance");$("perfmsg").textContent=d.available?`Based on ${d.rows} recorded meals.`:d.message;const box=$("perf");box.textContent="";if(!d.available)return;
Object.entries(d.targets).forEach(([t,x])=>{const h=document.createElement("h3");h.textContent=`${t==="veg"?"Veg":"Non-veg"} · used: ${x.chosen} (trained on ${x.n_train}, tested on ${x.n_test} recent meals)`;box.append(h);
const w=document.createElement("div");w.className="scroll";const tb=document.createElement("table");tb.innerHTML="<thead><tr><th>Model</th><th>Validation MAE</th><th>Test MAE</th><th>RMSE</th><th>R²</th></tr></thead><tbody></tbody>";
Object.entries(x.table).forEach(([n,r])=>row(tb.tBodies[0],[n+(n===x.chosen?" ✔":""),r.cv_mae,r.test.mae,r.test.rmse,r.test.r2===null?"—":r.test.r2]));w.append(tb);box.append(w)})}catch{$("perfmsg").textContent="Could not load model comparison."}}
$("pf").onsubmit=async e=>{e.preventDefault();say();const b=Object.fromEntries(new FormData($("pf")));const r=await send("/api/demand/predict","POST",b);
if(!r.data.ok){say(r.data.error||"Something went wrong");return}const d=r.data;$("out").hidden=false;
const range=x=>x.range?`likely ${x.range[0]}–${x.range[1]}`:"";
$("v").textContent=fmt(d.veg.final);$("n").textContent=fmt(d.nonveg.final);$("t").textContent=fmt(d.total);$("vr").textContent=range(d.veg);$("nr").textContent=range(d.nonveg);
$("cap").textContent=`of ${d.eligible} active students`;
$("banner").textContent=d.status==="insufficient"?"Not enough history for a prediction yet.":d.status==="preliminary"?"Preliminary estimate — rough guide only.":"Based on your recorded history.";
$("banner").className="banner "+d.status;$("method").textContent=(d.method?"Method: "+d.method+". ":"")+(d.menu?"Menu: "+d.menu+".":"");
const ul=$("notes");ul.textContent="";d.notes.forEach(n=>{const li=document.createElement("li");li.textContent=n;ul.append(li)})};
const t=new Date();t.setDate(t.getDate()+1);$("pf").elements.date.value=iso(t);ready();perf();
