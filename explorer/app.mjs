import {Flight, course, DEG, launchHeading, launchPoint, nextTourStop, readRelief, stationKind, stations, wrap} from "./flight.mjs";
import {FlightView, iconCanvas, iconInfo} from "./view.mjs";

const el = id => document.getElementById(id);
const world = /** @type {HTMLCanvasElement} */ (el("world"));
const scope = /** @type {HTMLCanvasElement} */ (el("scope"));
const search = /** @type {HTMLInputElement} */ (el("search"));
const visit = /** @type {HTMLButtonElement} */ (el("visit"));
const home = /** @type {HTMLButtonElement} */ (el("home"));
const guide = /** @type {HTMLDialogElement} */ (el("guide"));
const mobile = matchMedia("(max-width:760px)");
const reduceMotion = matchMedia("(prefers-reduced-motion:reduce)");
const view = new FlightView(world,scope);
const satellite = el("satellite");
try { view.useSatellite = localStorage.getItem("mc.satellite") !== "off"; } catch {}
satellite.setAttribute("aria-pressed",String(view.useSatellite));
const tour = {enabled:false,visited:new Set(),current:""};
const pressed = new Set(), pointers = new Map();
const motions = {KeyW:"forward",ArrowUp:"forward",KeyS:"reverse",ArrowDown:"reverse",KeyA:"left",ArrowLeft:"left",
  KeyD:"right",ArrowRight:"right",KeyR:"up",KeyF:"down",ShiftLeft:"boost",ShiftRight:"boost"};
let nodes=[], ownId="", base=null, flight=null, selection="", filter="all", lastList="", busy=false;
let awaitingHash=true, waypoint="", failed=false, available=false, frame=0, previous=0, painted=0, instrumentTime=0, dirty=true;
let renderedDest="", compassStep=null;
let terrainStatus = "Loading terrain…";
const tickMarks=Array.from({length:11},()=>{const n=document.createElement("i");n.className="tick";el("compassTape").append(n);return n;});

function text(id,value) { const target=el(id); if(target.textContent!==value)target.textContent=value; }
function notice(value) { text("flightNotice",value);el("flightNotice").hidden=!value; }
function distance(km) { return km<1?Math.round(km*1000)+" m":km.toFixed(km<10?1:0)+" km"; }
function ago(ts) {
  if(!ts)return "Unknown";
  const sec=Math.max(0,Date.now()/1000-ts);
  if(sec<60)return "Just now";
  if(sec<3600)return Math.floor(sec/60)+" min ago";
  if(sec<86400)return Math.floor(sec/3600)+" h ago";
  return Math.floor(sec/86400)+" d ago";
}
function linkState(connected,message) {
  el("linkState").dataset.online=String(connected);
  text("linkState",message);el("linkState").title=message;
}
function changeDrawer(open) {
  el("directory").classList.toggle("open",open);
  el("listToggle").setAttribute("aria-expanded",String(open));
  if(mobile.matches && open)el("closeList").focus({preventScroll:true});
}
function drawIcon(box,kind,active=false,emoji="") {
  const canvas=document.createElement("canvas");canvas.width=canvas.height=72;canvas.setAttribute("aria-hidden","true");
  canvas.getContext("2d").drawImage(iconCanvas(kind,active,emoji),0,0);box.replaceChildren(canvas);
}
function placeOf(n) { return n.point?(n.locality?"Near "+n.locality:"Last shared position"):"No shared position"; }
function kindOf(n) { return stationKind(n,ownId); }

function drawList() {
  const total=nodes.length, mapped=nodes.filter(n=>n.point).length;
  text("counts",mapped+" on map · "+(total-mapped)+" unplaced");
  const q=search.value.trim().toLocaleLowerCase();
  const filtered=nodes.filter(n=>(filter==="all"||(filter==="plotted"?!!n.point:!n.point)) &&
    (!q||[n.name,n.short,n.id,n.locality].join(" ").toLocaleLowerCase().includes(q)));
  const key=JSON.stringify([selection,ownId,filter,q,filtered.map(n=>[n.id,n.name,n.emoji,n.role,placeOf(n)])]);
  if(key===lastList)return;
  lastList=key;
  const box=el("stations"), fragment=document.createDocumentFragment();
  const focused=document.activeElement instanceof HTMLElement?document.activeElement.dataset.stationId:null;
  const scroll=box.scrollTop;
  for(const n of filtered){
    const button=document.createElement("button");button.type="button";button.className="station";
    button.dataset.stationId=n.id;button.setAttribute("aria-pressed",String(selection===n.id));
    const icon=document.createElement("span");icon.className="icon";drawIcon(icon,kindOf(n),selection===n.id,n.emoji);
    const words=document.createElement("span");words.className="words";
    const name=document.createElement("strong"),place=document.createElement("small");
    name.textContent=n.name;place.textContent=placeOf(n);words.append(name,place);
    button.append(icon,words);button.addEventListener("click",()=>select(n.id));fragment.append(button);
  }
  if(!filtered.length){const p=document.createElement("p");p.className="empty";p.textContent=q?"No matching stations.":"No stations in this group.";fragment.append(p);}
  box.replaceChildren(fragment);box.scrollTop=scroll;
  if(focused){const same=Array.from(box.querySelectorAll("button")).find(b=>b.dataset.stationId===focused);same?.focus({preventScroll:true});}
}
function drawDetail() {
  const n=nodes.find(n=>n.id===selection);
  el("stationDetail").hidden=!n;if(!n)return;
  drawIcon(el("detailIcon"),kindOf(n),true,n.emoji);
  text("detailKind",iconInfo[kindOf(n)][0]);text("detailName",n.name);text("detailPlace",placeOf(n));
  text("detailHeard",ago(n.heard));text("detailHops",n.hops==null?"Unknown":n.hops===0?"Direct":n.hops+" hop"+(n.hops===1?"":"s"));
  text("detailRange",n.point&&flight?distance(course(flight.point,n.point).distance):"Unavailable");
  visit.disabled=!n.point||!flight;
  visit.title=n.point?"Fly to the last shared position":"This station has no shared position";
}
function select(id) {
  if(!tour.enabled && !flight?.route && waypoint!==id)waypoint="";
  selection=id;drawList();drawDetail();dirty=true;
}
function disarm() {
  tour.enabled=false;tour.visited.clear();tour.current="";waypoint="";
  el("autoTour").setAttribute("aria-pressed","false");
  if(flight)flight.stop();
  dirty=true;renderedDest="";
}
function pilot() { if(tour.enabled||flight?.route||flight?.orbit||waypoint)disarm(); }
function goTo(n) {
  if(!n?.point||!flight)return;
  disarm();select(n.id);waypoint=n.id;flight.approach(n.point,n.id);
  changeDrawer(false);world.focus({preventScroll:true});
}
function returnHome() {
  if(!base||!flight)return;
  disarm();waypoint="@launch";flight.approach(base,"@launch");changeDrawer(false);world.focus({preventScroll:true});
}
function advanceTour() {
  if(!tour.enabled||!flight)return;
  if(flight.route)return;
  if(flight.orbit&&flight.orbit.time<flight.orbit.period)return;
  const next=nextTourStop(nodes,ownId,tour.current,tour.visited);
  if(!next){flight.stop();tour.current="";return;}
  if(flight.orbit&&next.id===tour.current&&course(flight.orbit.centre,next.point).distance<.15){
    flight.orbit.time%=flight.orbit.period;return;
  }
  tour.current=next.id;tour.visited.add(next.id);waypoint=next.id;select(next.id);
  flight.tourTo(next.point,next.id);
}
function toggleTour() {
  if(tour.enabled){disarm();return;}
  disarm();tour.enabled=true;el("autoTour").setAttribute("aria-pressed","true");
  changeDrawer(false);advanceTour();world.focus({preventScroll:true});
}

async function json(path,signal) {
  const response=await fetch(path,{cache:"no-store",signal});
  if(!response.ok)throw Error(response.status===401?"Sign in to Mesh Radar to view the stations.":"Station register unavailable. Retrying…");
  return response.json();
}
async function refresh() {
  if(busy||document.hidden)return;
  busy=true;
  const abort=new AbortController(), timeout=setTimeout(()=>abort.abort(),7500);
  try{
    const [state,rows]=await Promise.all([json("/api/state",abort.signal),json("/api/nodes",abort.signal)]);
    if(!Array.isArray(rows))throw Error("Station register unavailable. Retrying…");
    nodes=stations(rows);
    ownId=state.me?.id||"";
    base=launchPoint(state,nodes);
    if(!flight&&base)flight=new Flight(base,launchHeading(base,nodes));
    if(!base){if(flight)disarm();flight=null;}
    if(selection&&!nodes.some(n=>n.id===selection))selection="";
    const destination=nodes.find(n=>n.id===waypoint);
    if(waypoint&&waypoint!=="@launch"&&(!destination?.point || (tour.enabled&&destination.id===ownId))){
      flight?.stop();waypoint="";tour.current="";
    }
    home.disabled=!base;available=true;failed=false;
    text("onlineCount",Number.isFinite(state.counts?.online)?String(state.counts.online):"—");
    linkState(Boolean(state.connected),state.connected?"Radio linked":"Radio offline · saved stations");
    if(awaitingHash){
      awaitingHash=false;
      let id="";try{id=decodeURIComponent(location.hash.slice(1));}catch{ /* Ignore invalid fragment encoding. */ }
      const initial=nodes.find(n=>n.id===id);
      if(initial){select(id);if(initial.point)goTo(initial);}
    }
    drawList();drawDetail();advanceTour();dirty=true;renderedDest="";
    notice(base?"":"Waiting for a launch position. Set a home location or wait for a station to share coordinates.");
  }catch(error){
    failed=true;text("onlineCount","—");linkState(false,available?"Register offline · last snapshot":"Register offline");
    notice(error.name==="AbortError"?"Station register timed out. Retrying…":error.message);
  }finally{clearTimeout(timeout);busy=false;}
}
async function loadTerrain() {
  const files=["yorkshire","britain-ireland","world"];
  const grids=Promise.allSettled(files.map(async name=>{
    const r=await fetch("/explorer/"+name+".relief");if(!r.ok)throw Error("Terrain unavailable");
    return readRelief(await r.arrayBuffer());
  }));
  const details=fetch("/explorer/landmarks.json").then(r=>{
    if(!r.ok)throw Error("Map detail unavailable");return r.json();
  }).then(cells=>{view.mapCells=cells;dirty=true;}).catch(()=>{});
  view.grids=(await grids).flatMap(r=>r.status==="fulfilled"?[r.value]:[]);
  terrainStatus=view.grids.length===files.length?"Terrain · Mapzen":view.grids.length?"Partial terrain · Mapzen":"Survey grid · terrain unavailable";
  dirty=true;
  await details;
}
function instruments(){
  const status = view.useSatellite && flight ? view.satellite.state : "off";
  const mapStatus = {ready:"Satellite · ESA 2021",loading:"Loading satellite…",outside:"Relief · outside coverage",offline:"Relief · imagery unavailable"};
  text("terrainState",mapStatus[status] || terrainStatus);
  text("credits",status==="ready"?"© ESA WorldCover":"Map credits");
  if(!flight){text("mode",tour.enabled?"Waiting":"Hover");el("destination").hidden=true;return;}
  const deg=wrap(Math.round(flight.heading/DEG),360), yaw=wrap(flight.viewHeading/DEG,360);
  text("heading",String(deg).padStart(3,"0")+"°");
  text("height",Math.round(flight.clearance*1000).toLocaleString()+" m");
  text("speed",Math.round(Math.abs(flight.speed)*3600).toLocaleString()+" km/h");
  const moving=flight.route||Math.abs(flight.speed)>.004||Math.abs(flight.bank)>.02||Math.abs(flight.pitch)>.01;
  text("mode",tour.enabled?(flight.orbit?"Orbit":flight.route?"Auto tour":"Waiting"):flight.route?"Approach":moving?"Manual":"Hover");
  const center=Math.round(yaw/15);
  const points=["N","NE","E","SE","S","SW","W","NW"];
  tickMarks.forEach((tick,i)=>{
    const value=(center+i-5)*15;
    tick.style.left=(50+(value-yaw)*1.6)+"%";
    if(compassStep!==center)tick.textContent=value%45===0?points[wrap(value/45,8)]:String(wrap(value,360));
  });
  compassStep=center;
  const target=nodes.find(n=>n.id===waypoint);
  const name=waypoint==="@launch"?"Launch point":target?.name||"";
  const stage=tour.enabled?(flight.orbit?"Orbiting station":"Auto tour · next station"):(flight.route?"Approaching":"Waypoint");
  const key=JSON.stringify([stage,waypoint,name,target?.locality,!!flight.orbit,ownId]);
  if(key!==renderedDest){
    renderedDest=key;el("destination").hidden=!name;
    if(name){drawIcon(el("destIcon"),target?kindOf(target):"home",true,target?.emoji);text("leg",stage);text("destName",name);text("destPlace",target?.locality?"Near "+target.locality:"");}
  }
  if(!failed&&base){
    notice(tour.enabled&&!tour.current?"Auto tour is waiting for another station with a position and a last-heard time.":"");
  }
  const inspected=nodes.find(n=>n.id===selection);
  if(inspected?.point)text("detailRange",distance(course(flight.point,inspected.point).distance));
}
function inputState() {
  const held=new Set([...Array.from(pressed,code=>motions[code]),...pointers.values()]);
  return {thrust:Number(held.has("forward"))-Number(held.has("reverse")),turn:Number(held.has("right"))-Number(held.has("left")),
    climb:Number(held.has("up"))-Number(held.has("down")),boost:held.has("boost")};
}
function animate(time){
  frame=0;if(document.hidden)return;
  const dt=previous?(time-previous)/1000:0;previous=time;
  const input=inputState();if(input.thrust||input.turn||input.climb)pilot();
  if(flight){flight.step(input,dt);advanceTour();}
  const active=flight&&(flight.route||flight.orbit||Math.abs(flight.speed)>.0001||Math.abs(flight.bank)>.002||Math.abs(flight.pitch)>.002||
    Math.abs(Math.sin(flight.viewHeading-flight.heading))>.01);
  const nowPaint=dirty || time-painted>(active?1000/40:reduceMotion.matches?900:300);
  if(nowPaint){view.draw(flight,nodes,base,ownId,waypoint||selection,reduceMotion.matches?0:time);dirty=false;painted=time;}
  if(time-instrumentTime>140){instruments();instrumentTime=time;}
  frame=requestAnimationFrame(animate);
}
function clearHeld() {
  pressed.clear();pointers.clear();document.querySelectorAll(".held").forEach(b=>b.classList.remove("held"));
}
document.addEventListener("keydown",event=>{
  if(guide.open||event.altKey||event.metaKey||event.ctrlKey)return;
  if(event.key==="Escape"){changeDrawer(false);return;}
  if(event.target instanceof HTMLInputElement||event.target instanceof HTMLTextAreaElement)return;
  if(event.key==="?"){guide.showModal();clearHeld();return;}
  if(event.code==="Home"){event.preventDefault();if(!event.repeat)returnHome();return;}
  if(event.code==="Space" && !(event.target instanceof HTMLButtonElement)){event.preventDefault();clearHeld();disarm();return;}
  if(motions[event.code]){event.preventDefault();pressed.add(event.code);if(motions[event.code]!=="boost")pilot();}
});
document.addEventListener("keyup",event=>pressed.delete(event.code));
for(const b of document.querySelectorAll("button[data-motion]")){
  if(!(b instanceof HTMLButtonElement))continue;
  const release=event=>{pointers.delete(event.pointerId);b.classList.remove("held");};
  b.addEventListener("pointerdown",event=>{event.preventDefault();pilot();b.setPointerCapture(event.pointerId);pointers.set(event.pointerId,b.dataset.motion);b.classList.add("held");});
  for(const t of ["pointerup","pointercancel","lostpointercapture"])b.addEventListener(t,release);
  b.addEventListener("contextmenu",e=>e.preventDefault());
}
world.addEventListener("click",event=>{
  const rect=world.getBoundingClientRect(),id=view.pick(event.clientX-rect.left,event.clientY-rect.top);
  if(id==="@launch"){returnHome();return;}
  if(id){select(id);if(mobile.matches)changeDrawer(true);}
});
el("autoTour").addEventListener("click",toggleTour);
satellite.addEventListener("click",()=>{
  view.useSatellite = !view.useSatellite;
  satellite.setAttribute("aria-pressed",String(view.useSatellite));
  try { localStorage.setItem("mc.satellite",view.useSatellite ? "on" : "off"); } catch {}
  dirty = true;
  world.focus({preventScroll:true});
});
home.addEventListener("click",returnHome);
visit.addEventListener("click",()=>goTo(nodes.find(n=>n.id===selection)));
search.addEventListener("input",drawList);
for(const b of document.querySelectorAll("button[data-group]"))b.addEventListener("click",()=>{
  filter=b.getAttribute("data-group");
  document.querySelectorAll("button[data-group]").forEach(n=>n.setAttribute("aria-pressed",String(n===b)));drawList();
});
el("listToggle").addEventListener("click",()=>changeDrawer(!el("directory").classList.contains("open")));
el("closeList").addEventListener("click",()=>{changeDrawer(false);el("listToggle").focus();});
el("help").addEventListener("click",()=>{clearHeld();guide.showModal();});
window.addEventListener("blur",clearHeld);
document.addEventListener("visibilitychange",()=>{
  clearHeld();previous=0;
  if(document.hidden){cancelAnimationFrame(frame);frame=0;}
  else{dirty=true;if(!frame)frame=requestAnimationFrame(animate);refresh();}
});
window.addEventListener("resize",()=>{dirty=true;});
home.disabled=true;
refresh();loadTerrain();setInterval(refresh,8000);
frame=requestAnimationFrame(animate);
