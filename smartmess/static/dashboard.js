const GREEN="#16804B",NAVY="#0F1E33",AMBER="#B45309",say=t=>$("msg").textContent=t||"",iso=d=>d.toLocaleDateString("en-CA"),cap=s=>s[0].toUpperCase()+s.slice(1),f=x=>x===null||x===undefined?"—":x;
let charts={};
function draw(id,config,empty){if(charts[id])charts[id].destroy();$(id).parentElement.hidden=empty;$(id+"e").hidden=!empty;if(!empty)charts[id]=new Chart($(id),config)}
function tile(box,label,value,sub){const c=document.createElement("div");c.className="stat";const a=document.createElement("span");a.textContent=label;const b=document.createElement("strong");b.textContent=value;c.append(a,b);if(sub){const s=document.createElement("small");s.textContent=sub;c.append(s)}box.append(c)}
async function load(){say();try{const d=await get(`/api/dashboard?date=${$("day").value}&meal=${$("meal").value}`);
const t=$("tiles");t.textContent="";tile(t,"Registered students",d.students.total,`${d.students.active} active`);
const att=Object.values(d.meals).reduce((s,m)=>s+(m.attendance||0),0),exp=Object.values(d.meals).reduce((s,m)=>s+(m.expected||0),0);
tile(t,"Attendance recorded (actual)",att);tile(t,"Expected attendance (prediction)",exp?exp:"—");
const w=d.waste;tile(t,"Plates wasted (actual)",w.day.meals?w.day.waste_plates:"—",w.previous_day.meals?`day before: ${w.previous_day.waste_plates}`:"no record the day before");
const al=$("alerts");al.textContent="";d.alerts.forEach(a=>{const li=document.createElement("li");const l=document.createElement("a");l.href=a.link;l.textContent=a.text;li.append((a.level==="warning"?"⚠ ":"ℹ "),l);al.append(li)});$("noalerts").hidden=d.alerts.length>0;
const m=$("meals");m.textContent="";for(const[name,x]of Object.entries(d.meals)){const c=document.createElement("div");c.className="stat meal";const h=document.createElement("h3");h.textContent=cap(name);c.append(h);
const line=(cls,text)=>{const p=document.createElement("p");p.className="ln "+cls;p.textContent=text;c.append(p)};
line("actual",`Attended: ${f(x.attendance)}`+(x.attendance!==null?` (${x.veg} veg, ${x.nonveg} non-veg)`:""));line("pred",`Expected: ${f(x.expected)}`);line("pred",`Recommended to cook: ${f(x.recommended)}`);
line("actual",`Cooked: ${f(x.cooked)} · Wasted: ${f(x.waste_plates)} · Short: ${f(x.shortage)}`);m.append(c)}
const s=d.series,labels=s.map(r=>r.period.slice(5));
draw("c1",{type:"bar",data:{labels,datasets:[{label:"Veg (actual)",data:s.map(r=>r.veg),backgroundColor:GREEN,stack:"a"},{label:"Non-veg (actual)",data:s.map(r=>r.nonveg),backgroundColor:NAVY,stack:"a"},
{type:"line",label:"Expected total (prediction)",data:s.map(r=>r.predicted),borderColor:AMBER,borderDash:[6,4],backgroundColor:AMBER,spanGaps:false}]},options:{maintainAspectRatio:false,scales:{x:{stacked:true},y:{stacked:true,beginAtZero:true,title:{display:true,text:"Students"}}}}},!s.some(r=>r.attendance));
draw("c2",{type:"bar",data:{labels,datasets:[{label:"Plates wasted",data:s.map(r=>r.waste_plates),backgroundColor:AMBER},{type:"line",label:"Plates short",data:s.map(r=>r.shortage),borderColor:"#B42318",backgroundColor:"#B42318"}]},options:{maintainAspectRatio:false,scales:{y:{beginAtZero:true,title:{display:true,text:"Plates"}}}}},!s.some(r=>r.waste_plates!==null));
const a=d.weekly_waste.this_week,b=d.weekly_waste.last_week;$("wk").textContent=a.meals&&b.meals?`Average waste per meal: ${a.avg_waste_plates} plates in the last 7 days, ${b.avg_waste_plates} in the 7 days before.`:"Weekly comparison appears once both weeks have waste records.";
const p=d.performance;$("perf").textContent=p.compared?`${p.compared} saved predictions compared with actual attendance. Average difference: ${p.mean_abs_error} students (${p.bias>0?"actual was higher by "+p.bias:"actual was lower by "+Math.abs(p.bias)} on average). Recommendation was enough ${p.recommendation_covered} times and short ${p.recommendation_short} times.`:"No saved prediction has recorded attendance to compare yet."}catch{say("Could not load the dashboard.")}}
$("day").value=iso(new Date());$("day").max=iso(new Date());["day","meal"].forEach(i=>$(i).onchange=load);load();
