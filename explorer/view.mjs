import {clamp, course, DEG, groundReader, stationKind, TAU, wrap} from "./flight.mjs";
import {SatelliteMap} from "./satellite.mjs";

const RELIEF = 2.4;
export const iconInfo = {
  home: ["Home radio", "#ffbd68", "M3 11L12 3l9 8 M6 10v10h12V10 M10 20v-6h4v6"],
  relay: ["Relay", "#a9beff", "M12 7l-5 14m5-14l5 14m-8-5h6 M5 4a9 9 0 0 0 0 10m14-10a9 9 0 0 1 0 10 M8 6a5 5 0 0 0 0 6m8-6a5 5 0 0 1 0 6"],
  tracker: ["Tracker", "#a1e1a8", "M20 3L4 11l7 2 2 7z M11 13l6-6"],
  sensor: ["Sensor", "#f6a6b7", "M2 13h5l3-8 4 15 3-9 2 2h3"],
  base: ["Base station", "#a5d8ff", "M4 20h16M6 20v-9h12v9 M12 11V4m-3 3a3 3 0 0 1 6 0 M9 15h1m4 0h1"],
  radio: ["Radio", "#78dfd4", "M8 8V3l6-2 M6 8h12v13H6z M9 11h6v3H9z M9 17h1m3 0h2"]
};
const icons = new Map();

export function iconCanvas(kind, active = false, emoji = "") {
  const key = kind + Number(active) + emoji;
  if (icons.has(key)) return icons.get(key);
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = 72;
  const ctx = canvas.getContext("2d");
  if(icons.size>=240)icons.clear();
  if(emoji) {
    ctx.font='50px "Apple Color Emoji","Segoe UI Emoji","Noto Color Emoji",sans-serif';
    ctx.textAlign="center";ctx.textBaseline="middle";ctx.fillText(emoji,36,38);
    const rgba=ctx.getImageData(0,0,72,72).data;
    // Some WebViews show a monochrome missing-glyph box. Keep the role symbol in that case.
    for(let i=0;i<rgba.length;i+=4)if(rgba[i+3]>100 && Math.max(rgba[i],rgba[i+1],rgba[i+2])-Math.min(rgba[i],rgba[i+1],rgba[i+2])>20){
      icons.set(key,canvas);return canvas;
    }
    ctx.clearRect(0,0,72,72);
  }
  const [, color, path] = iconInfo[kind];
  ctx.scale(3, 3);
  ctx.strokeStyle = active ? "#ffc36c" : color;
  ctx.lineWidth = 1.8;
  ctx.lineCap = "round"; ctx.lineJoin = "round";
  ctx.stroke(new Path2D(path));
  icons.set(key, canvas);
  return canvas;
}

function poly(ctx, points, fill) {
  ctx.beginPath();
  ctx.moveTo(points[0].x, points[0].y);
  for (let i = 1; i < points.length; ++i) ctx.lineTo(points[i].x, points[i].y);
  ctx.closePath(); ctx.fillStyle = fill; ctx.fill();
}
function rounded(ctx, x, y, w, h, radius) {
  ctx.beginPath(); ctx.roundRect(x, y, w, h, radius);
}

function craftMesh() {
  const parts = [];
  const face = (color, ...points) => parts.push({color, points});
  // Sections from tail to nose. The cockpit, engine nacelles and wing plates share this frame.
  const shells = (sections, colors) => {
    const rings = sections.map(([x, z, mid, width, height]) => [
      [x-width,mid,z],[x-width*.55,mid+height,z],[x+width*.55,mid+height,z],[x+width,mid,z],
      [x+width*.56,mid-height*.62,z],[x-width*.56,mid-height*.62,z]
    ]);
    for (let j=1; j<rings.length; j++) for (let k=0; k<6; k++)
      face(colors[k], rings[j-1][k], rings[j-1][(k+1)%6], rings[j][(k+1)%6], rings[j][k]);
    face(colors[5], ...rings[0]); face(colors[1], ...rings[rings.length-1]);
  };
  shells([[0,-1.18,0,.30,.18],[0,-.55,.02,.41,.28],[0,.54,.04,.32,.22],[0,1.65,.02,.035,.035]],
    ["#a55e35","#f5c48a","#bd7948","#653e32","#765146","#9c6345"]);
  shells([[0,-.48,.23,.26,.04],[0,-.22,.24,.27,.20],[0,.53,.21,.19,.13],[0,.92,.13,.06,.02]],
    ["#517e8a","#b2d2c6","#365f71","#263e51","#293d47","#4b6170"]);
  for (const side of [-1,1]) {
    const wing = (x,y,z) => [side*x,y,z];
    face(side<0?"#edab62":"#d78e51",wing(.21,.10,.71),wing(1.66,-.045,-.26),wing(1.79,-.02,-.78),wing(.32,.10,-.57));
    face("#774534",wing(1.79,-.02,-.78),wing(.32,.10,-.57),wing(.32,-.02,-.61),wing(1.71,-.10,-.79));
    face("#efe5ce",wing(1.25,0,-.05),wing(1.44,-.02,-.15),wing(1.53,-.015,-.72),wing(1.37,.01,-.69));
    face("#394b51",wing(.62,.087,.23),wing(.70,.083,.18),wing(.87,.044,-.64),wing(.75,.061,-.61));
    face("#e5a25c",wing(.12,.12,-.67),wing(.72,.20,-1.21),wing(.71,.18,-1.37),wing(.18,.10,-1.15));
    face("#efbd7e",wing(.22,.15,-.62),wing(.35,.63,-1.06),wing(.36,.65,-1.25),wing(.22,.15,-1.12));
    face("#985035",wing(.36,.65,-1.25),wing(.39,.56,-1.21),wing(.29,.16,-1.12),wing(.22,.15,-1.12));
    shells([[side*.57,-1.02,-.015,.18,.17],[side*.57,-.73,.01,.20,.18],[side*.55,.13,.02,.13,.10]],
      ["#57636a","#a7a99b","#67737b","#3d494e","#303b46","#38414d"]);
    face("#61ddd5",wing(1.62,-.02,-.46),wing(1.74,-.018,-.52),wing(1.76,-.01,-.65),wing(1.65,-.015,-.63));
  }
  return parts;
}
const model = craftMesh();

export class FlightView {
  constructor(canvas, scope) {
    this.canvas = canvas;
    this.scope = scope;
    this.ctx = canvas.getContext("2d", {alpha:false});
    this.mini = scope.getContext("2d");
    this.grids = [];
    this.satellite = new SatelliteMap();
    this.useSatellite = true;
    this.mapCells = {};
    this.hits = [];
    this.sky = null;
  }

  resize() {
    const rect = this.canvas.getBoundingClientRect();
    const ratio = Math.min(window.devicePixelRatio || 1, 1.75);
    const w = Math.max(1, Math.round(rect.width)), h = Math.max(1, Math.round(rect.height));
    if (w !== this.w || h !== this.h || ratio !== this.ratio) {
      this.w=w; this.h=h; this.ratio=ratio;
      this.canvas.width=Math.round(w*ratio); this.canvas.height=Math.round(h*ratio);
      this.ctx.setTransform(ratio,0,0,ratio,0,0);
      this.sky=null;
    }
  }

  draw(flight, nodes, base, ownId, selected, clock) {
    this.resize();
    const {ctx,w,h}=this;
    if (!w || !h) return;
    const imagery = Boolean(flight && this.useSatellite && this.satellite.prepare(flight.point) === "ready");
    if (!this.sky || this.photoSky !== imagery) {
      this.photoSky = imagery;
      this.sky=ctx.createLinearGradient(0,0,0,h*.43);
      const colours = imagery
        ? [[0,"#457ba9"],[.28,"#8bb5d2"],[.54,"#c5d4db"],[1,"#bdced5"]]
        : [[0,"#193b53"],[.22,"#577e8d"],[.43,"#a3b9b0"],[.58,"#e8cca8"],[.75,"#9ba99a"],[1,"#536e64"]];
      for (const [stop,color] of colours)
        this.sky.addColorStop(Number(stop),String(color));
    }
    ctx.fillStyle=this.sky;ctx.fillRect(0,0,w,h);
    if (!flight) { this.hits=[]; this.minimap([],0); return; }
    const yaw=flight.viewHeading, sin=Math.sin(yaw), cos=Math.cos(yaw);
    const sample=groundReader(this.grids,flight.point), terrain=sample(0,0)*RELIEF;
    const back=.63+flight.clearance*.22, cameraY=terrain+flight.clearance+back*.53;
    const tilt=.235+Math.min(.12,flight.clearance*.022), st=Math.sin(tilt), ct=Math.cos(tilt);
    const f=Math.min(h*.97, w*1.22);
    const sx=w*.5, sy=h*.475;
    const project=(right,z,y) => {
      const dy=y-cameraY, dz=z+back, depth=dz*ct-dy*st;
      if(depth<=.015) return null;
      return {x:sx+f*right/depth, y:sy-f*(dz*st+dy*ct)/depth, depth};
    };
    this.drawSun(wrap(295*DEG-yaw+Math.PI,TAU)-Math.PI, f, sy-f*Math.tan(tilt));
    if (imagery) {
      this.satellite.draw(ctx,w,h,this.ratio,flight.point,sample,sin,cos,f,back,cameraY,st,ct,RELIEF);
    } else {
      this.ground(sample,project,sin,cos,f,back,cameraY,flight.point);
    }
    this.landmarks(flight.point,project,sample,sin,cos,imagery);
    const planned=flight.orbit||flight.route?.circle;
    if(planned)this.orbitPath(flight.point,planned,project,sample,sin,cos);
    const visible=[];
    for(const node of nodes) {
      if(!node.point) continue;
      const c=course(flight.point,node.point);
      const east=c.distance*Math.sin(c.bearing), north=c.distance*Math.cos(c.bearing);
      visible.push({node,east,north,distance:c.distance});
    }
    const homeAtBase=base && visible.some(entry=>entry.node.id===ownId && course(base,entry.node.point).distance<.25);
    if(base && !homeAtBase){
      const c=course(flight.point,base);
      visible.push({node:{id:"@launch",name:"Launch point",point:base,role:"CLIENT_BASE",heard:0},
        east:c.distance*Math.sin(c.bearing),north:c.distance*Math.cos(c.bearing),distance:c.distance});
    }
    const marked=selected==="@launch"&&homeAtBase?ownId:selected;
    this.beacons(visible,project,sample,sin,cos,ownId,marked,clock);
    this.drawCraft(flight,project,back,terrain,clock);
    this.minimap(visible,flight.heading,marked,ownId,imagery ? flight.point : null);
  }

  drawSun(angle, focal, horizon) {
    if(Math.abs(angle)>1.35) return;
    const {ctx,w}=this, x=w/2+Math.tan(angle)*focal, y=horizon-this.h*.082;
    const radius=this.h*.17;
    const glow=ctx.createRadialGradient(x,y,1,x,y,radius);
    glow.addColorStop(0,"rgba(255,214,155,.38)");glow.addColorStop(1,"rgba(255,213,156,0)");
    ctx.fillStyle=glow;ctx.fillRect(x-radius,y-radius,radius*2,radius*2);
    ctx.fillStyle="#ffe1ad";ctx.beginPath();ctx.arc(x,y,Math.max(3,this.h*.011),0,TAU);ctx.fill();
  }

  ground(sample,project,sin,cos,focal,back,camY,origin) {
    const {ctx,w,h}=this, cols=w<600?30:48, rows=40;
    const lonKm=111.195*Math.max(.001,Math.cos(origin.lat*DEG));
    const start=Math.max(.035,camY*.34), end=82+camY*5;
    const layers=[];
    for(let j=0;j<=rows;j++){
      const z=start*(end/start)**(j/rows)-back;
      const half=(z+back+camY*.45)*(w*.56/focal)+.20;
      const layer=[];
      for(let i=0;i<=cols;i++){
        const right=(i/cols*2-1)*half;
        const east=right*cos+z*sin, north=-right*sin+z*cos;
        const ground=sample(east,north);
        const p=project(right,z,ground*RELIEF);
        layer.push(p?{...p,east,north,ground,gridLon:origin.lon+east/lonKm,gridLat:origin.lat+north/111.195}:null);
      }
      layers.push(layer);
    }
    for(let j=0;j<=rows;j++)for(let i=0;i<=cols;i++){
      const p=layers[j][i];
      if(!p)continue;
      const l=layers[j][Math.max(0,i-1)]||p,r=layers[j][Math.min(cols,i+1)]||p;
      const n=layers[Math.max(0,j-1)][i]||p,s=layers[Math.min(rows,j+1)][i]||p;
      const ux=r.east-l.east,uz=r.north-l.north,vx=s.east-n.east,vz=s.north-n.north;
      const det=ux*vz-uz*vx || 1,du=r.ground-l.ground,dv=s.ground-n.ground;
      const slopeE=(du*vz-uz*dv)/det,slopeN=(ux*dv-du*vx)/det;
      const light=clamp((slopeN*.55-slopeE)*3.9,-.32,.50);
      const fog=Math.min(.91,1-Math.exp(-Math.max(0,p.depth)/39)),hill=Math.min(1,p.ground/1.1);
      const tint=p.ground<.001?[29,72,82]:[56+hill*66+light*101,96+hill*35+light*93,76+hill*22+light*71];
      const rgb=tint.map((v,k)=>Math.round(v*(1-fog)+[168,179,159][k]*fog));
      p.light=rgb[0]+rgb[1];p.fill="rgb("+rgb.join(",")+")";
    }
    for(let j=rows-1;j>=0;j--){
      const near=layers[j],far=layers[j+1];
      const contours=new Path2D(), grid=new Path2D();
      for(let i=0;i<cols;i++){
        const a=near[i],b=near[i+1],c=far[i+1],d=far[i];
        if(!a||!b||!c||!d || Math.min(a.y,b.y,c.y,d.y)>h+1)continue;
        const height=(a.ground+b.ground+c.ground+d.ground)/4;
        let low=a,high=a;
        for(const v of [b,c,d]){if(v.light<low.light)low=v;if(v.light>high.light)high=v;}
        let paint=a.fill;
        if(high.light-low.light>5 && a.depth<45){
          paint=ctx.createLinearGradient(low.x,low.y,high.x,high.y);
          paint.addColorStop(0,low.fill);paint.addColorStop(1,high.fill);
        }
        // Shared edges are stroked in the fill colour to avoid subpixel gaps on high-DPI screens.
        ctx.fillStyle=paint;ctx.strokeStyle=paint;ctx.lineWidth=.6;
        ctx.beginPath();ctx.moveTo(a.x,a.y);ctx.lineTo(b.x,b.y);ctx.lineTo(c.x,c.y);ctx.lineTo(d.x,d.y);ctx.closePath();ctx.fill();ctx.stroke();
        if(a.depth<44){
          isolines(contours,a,b,c,d,"ground",height>.8?.15:.06);
          if(a.depth<30){
            isolines(grid,a,b,c,d,"gridLon",.05);
            isolines(grid,a,b,c,d,"gridLat",.025);
          }
        }
      }
      ctx.lineWidth=.72;ctx.strokeStyle="rgba(196,219,154,.35)";ctx.stroke(contours);
      ctx.lineWidth=.65;ctx.strokeStyle="rgba(174,213,190,.17)";ctx.stroke(grid);
    }
  }

  landmarks(origin,project,sample,sin,cos,imagery) {
    const {ctx,w,h}=this, lonKm=111.195*Math.max(.001,Math.cos(origin.lat*DEG));
    const tileX=Math.floor(wrap(origin.lon+180,360)/2),tileY=Math.min(89,Math.floor((origin.lat+90)/2));
    const span=Math.min(90,Math.ceil(50/(2*lonKm))), labels=[], water=new Path2D(),roads=new Path2D();
    const vertex=(x,y)=>{
      const e=wrap(x*.001-origin.lon+180,360)*lonKm-180*lonKm,n=(y*.001-origin.lat)*111.195;
      if(e*e+n*n>50*50)return null;
      const z=e*sin+n*cos;
      if(z<-.25)return null;
      const p=project(e*cos-n*sin,z,sample(e,n)*RELIEF+.003);
      return p&&p.depth>.2 ? p : null;
    };
    for(let j=Math.max(0,tileY-1);j<=Math.min(89,tileY+1);j++)for(let i=-span;i<=span;i++){
      const cell=this.mapCells[j*180+wrap(tileX+i,180)];if(!cell)continue;
      for(const [key,path] of /** @type {Array<[string,Path2D]>} */ (imagery ? [] : [["r",roads],["w",water]])){
        const list=cell[key]||[];
        for(let index=0;index<list.length;index+=4){
          const a=vertex(list[index],list[index+1]),b=vertex(list[index+2],list[index+3]);
          if(a&&b){path.moveTo(a.x,a.y);path.lineTo(b.x,b.y);}
        }
      }
      for(const [x,y,name,population] of cell.p||[]){
        const p=vertex(x,y);
        if(p&&p.x>15&&p.x<w-15&&p.y>h*.18&&p.y<h-40&&p.depth>1.3)
          labels.push({...p,name,rank:Math.sqrt(population)/(3+p.depth)});
      }
    }
    ctx.lineJoin="round";ctx.lineCap="round";
    ctx.strokeStyle="rgba(40,77,74,.7)";ctx.lineWidth=2.4;ctx.stroke(roads);
    ctx.strokeStyle="rgba(225,193,139,.71)";ctx.lineWidth=1.05;ctx.stroke(roads);
    ctx.strokeStyle="rgba(105,204,216,.72)";ctx.lineWidth=1.55;ctx.stroke(water);
    labels.sort((a,b)=>b.rank-a.rank);
    const placed=[];ctx.font="600 11px system-ui,sans-serif";ctx.textBaseline="middle";
    for(const l of labels){
      if(placed.length>=(w<600?4:7))break;
      const name=l.name.toLocaleUpperCase(), width=ctx.measureText(name).width+10;
      if(placed.some(p=>Math.abs(l.y-p.y)<21&&Math.abs(l.x-p.x)<(p.width+width)/2+8))continue;
      const x=clamp(l.x-width/2,2,Math.max(2,w-width-2));
      ctx.lineWidth=2.8;ctx.strokeStyle="rgba(27,55,54,.90)";ctx.strokeText(name,x+5,l.y);
      ctx.fillStyle="#e0ddbb";ctx.fillText(name,x+5,l.y);placed.push({x:l.x,y:l.y,width});
    }
  }

  beacons(entries,project,sample,sin,cos,own,selected,clock) {
    const {ctx,w,h}=this, hit=[];
    const marks=[];
    for(const entry of entries){
      const {node,east,north,distance}=entry;
      if(distance>96)continue;
      const right=east*cos-north*sin,z=east*sin+north*cos, floor=sample(east,north)*RELIEF;
      const base=project(right,z,floor), top=project(right,z,floor+.20+Math.min(1.3,distance*.032));
      if(!base||!top||top.x< -50||top.x>w+50||top.y< -50||top.y>h+25)continue;
      const active=node.id===selected, kind=node.id==="@launch"?"home":stationKind(node,own);
      marks.push({node,distance,base,top,active,kind});
    }
    marks.sort((a,b)=>Number(a.active)-Number(b.active)||b.distance-a.distance);
    for(const m of marks){
      const {node,base,top,kind,active}=m;
      const color=active?"#ffc371":iconInfo[kind][1];
      const radius=active?15:clamp(13-m.distance*.16,8,13);
      ctx.globalAlpha=active||kind==="home"||Date.now()/1000-node.heard<=7200?1:.78;
      ctx.strokeStyle=color;ctx.lineWidth=active?1.8:1;
      ctx.beginPath();ctx.moveTo(base.x,base.y);ctx.lineTo(top.x,top.y);ctx.stroke();
      ctx.beginPath();ctx.ellipse(base.x,base.y,active?12:7,active?3.4:2,0,0,TAU);ctx.stroke();
      ctx.fillStyle=active?"#473a29":"#132d35";ctx.beginPath();ctx.arc(top.x,top.y,radius,0,TAU);ctx.fill();ctx.stroke();
      ctx.drawImage(iconCanvas(kind,active,node.emoji),top.x-radius*.78,top.y-radius*.78,radius*1.56,radius*1.56);
      if(active){
        ctx.globalAlpha=.65;ctx.beginPath();ctx.arc(top.x,top.y,radius+4+(clock%2200)/1100,0,TAU);ctx.stroke();
      }
      ctx.globalAlpha=1;
      hit.push({id:node.id,x:top.x-radius-4,y:top.y-radius-4,w:radius*2+8,h:radius*2+8});
    }
    const taken=[];
    const sorted=marks.slice().sort((a,b)=>Number(b.active)-Number(a.active)||a.distance-b.distance);
    for(const m of sorted){
      if(taken.length>=(w<600?6:12))break;
      const name=(m.node.short||m.node.name).slice(0,23), text=m.active?m.node.name.slice(0,27):name;
      ctx.font=(m.active?"bold ":"")+"12px system-ui, sans-serif";
      const ww=ctx.measureText(text).width+12, hh=21, x=clamp(m.top.x-ww/2,3,Math.max(3,w-ww-3));
      const y=m.top.y-(m.active?42:38);
      if(y<3 || taken.some(box=>x<box.x+box.w+3 && x+ww+3>box.x && y<box.y+box.h+2 && y+hh+2>box.y))continue;
      rounded(ctx,x,y,ww,hh,4);ctx.fillStyle=m.active?"rgba(67,49,34,.95)":"rgba(9,29,36,.82)";ctx.fill();
      ctx.fillStyle=m.active?"#ffd291":"#e2eee8";ctx.textBaseline="middle";ctx.fillText(text,x+6,y+hh/2);
      taken.push({x,y,w:ww,h:hh});hit.push({id:m.node.id,x,y,w:ww,h:hh});
    }
    this.hits=hit;
  }

  orbitPath(origin,orbit,project,sample,sin,cos) {
    const c=course(origin,orbit.centre);
    if(c.distance>18)return;
    const east=c.distance*Math.sin(c.bearing), north=c.distance*Math.cos(c.bearing);
    const ctx=this.ctx;
    ctx.save();ctx.strokeStyle="rgba(255,207,127,.66)";ctx.lineWidth=1.4;ctx.setLineDash([5,7]);ctx.beginPath();
    let drawing=false;
    for(let i=0;i<=80;i++){
      const angle=i*TAU/80, e=east+Math.sin(angle)*orbit.radius, n=north+Math.cos(angle)*orbit.radius;
      const p=project(e*cos-n*sin,e*sin+n*cos,sample(e,n)*RELIEF+.012);
      if(!p||p.depth<.2){drawing=false;continue;}
      if(drawing)ctx.lineTo(p.x,p.y);else ctx.moveTo(p.x,p.y);
      drawing=true;
    }
    ctx.stroke();ctx.restore();
  }

  drawCraft(flight,project,back,ground,clock) {
    const {ctx}=this, scale=back*.112, yaw=flight.heading-flight.viewHeading;
    const cb=Math.cos(flight.bank),sb=Math.sin(flight.bank),cp=Math.cos(flight.pitch),sp=Math.sin(flight.pitch);
    const cy=Math.cos(yaw),sy=Math.sin(yaw);
    const vertex=p=>{
      const up=p[1]*cp+p[2]*sp, front=p[2]*cp-p[1]*sp;
      const right=p[0]*cb+up*sb, y=up*cb-p[0]*sb;
      return project((right*cy+front*sy)*scale,(front*cy-right*sy)*scale,ground+flight.clearance+y*scale);
    };
    const faces=[];
    for(const side of [-1,1]){
      const thrust=Math.min(1,Math.abs(flight.speed)), tail=-1.13-.5*thrust-.035*Math.sin(clock*.028);
      const nozzle=vertex([side*.57,-.025,-1.01]);
      const plume=vertex([side*.57,-.03,tail]);
      if(nozzle&&plume){
        const size=Math.max(3,Math.abs(nozzle.y-plume.y)*.85+3);
        const glow=ctx.createRadialGradient(plume.x,plume.y,0,plume.x,plume.y,size);
        glow.addColorStop(0,"rgba(148,243,255,.93)");glow.addColorStop(.35,"rgba(71,211,234,.55)");glow.addColorStop(1,"rgba(47,199,234,0)");
        ctx.fillStyle=glow;ctx.fillRect(plume.x-size,plume.y-size,size*2,size*2);
      }
      const flame=[[side*.57-.11,-.03,-1.01],[side*.57,.08,-1.02],[side*.57+.11,-.03,-1.01],[side*.57,-.03,tail]].map(vertex);
      if(flame.every(Boolean)) faces.push({p:flame,d:flame.reduce((a,p)=>a+p.depth,0)/4,color:"#88e8e7"});
    }
    for(const face of model){
      const p=face.points.map(vertex);
      if(p.every(Boolean))faces.push({p,d:p.reduce((sum,q)=>sum+q.depth,0)/p.length,color:face.color});
    }
    faces.sort((a,b)=>b.d-a.d);
    for(const face of faces)poly(ctx,face.p,face.color);
  }

  minimap(entries,heading,selected="",own="",origin=null) {
    const ctx=this.mini, size=this.scope.width, mid=size/2, edge=mid-9, range=20;
    ctx.clearRect(0,0,size,size);ctx.save();ctx.translate(mid,mid);
    ctx.fillStyle="#132a30";ctx.beginPath();ctx.arc(0,0,edge,0,TAU);ctx.fill();
    if (origin) this.satellite.drawScope(ctx, origin, 111.195 * edge / range);
    ctx.strokeStyle=origin?"#cbe4e08a":"#3c5d5e";ctx.lineWidth=1;
    for(const k of [.5,1]){ctx.beginPath();ctx.arc(0,0,edge*k,0,TAU);ctx.stroke();}
    ctx.beginPath();ctx.moveTo(-edge,0);ctx.lineTo(edge,0);ctx.moveTo(0,-edge);ctx.lineTo(0,edge);ctx.stroke();
    for(const e of entries){
      if(e.distance>range)continue;
      ctx.beginPath();ctx.arc(e.east/range*edge,-e.north/range*edge,e.node.id===selected?4:2.5,0,TAU);
      ctx.fillStyle=e.node.id===selected?"#ffc371":iconInfo[stationKind(e.node,own)][1];ctx.fill();
    }
    ctx.fillStyle="#f5d09b";ctx.rotate(heading);ctx.beginPath();ctx.moveTo(0,-7);ctx.lineTo(4.5,5);ctx.lineTo(0,2);ctx.lineTo(-4.5,5);ctx.fill();ctx.restore();
    ctx.fillStyle="#d3e6dc";ctx.font="bold 10px monospace";ctx.textAlign="center";ctx.fillText("N",mid,10);
  }

  pick(x,y) {
    for(let i=this.hits.length-1;i>=0;i--){
      const box=this.hits[i];
      if(x>=box.x&&x<=box.x+box.w&&y>=box.y&&y<=box.y+box.h)return box.id;
    }
    return null;
  }
}

// Draw intersections of fixed world grid or height levels with one projected terrain cell.
function isolines(path,a,b,c,d,key,interval) {
  const lo=Math.min(a[key],b[key],c[key],d[key]), hi=Math.max(a[key],b[key],c[key],d[key]);
  const corners=[a,b,c,d];
  for(let level=Math.floor(lo/interval)*interval+interval, n=0;level<=hi && n<5;level+=interval,n++){
    let first=true;
    for(let i=0;i<4;i++){
      const p=corners[i],q=corners[(i+1)%4];
      if((p[key]<level)===(q[key]<level))continue;
      const t=(level-p[key])/(q[key]-p[key]), x=p.x+(q.x-p.x)*t, y=p.y+(q.y-p.y)*t;
      if(first)path.moveTo(x,y);else path.lineTo(x,y);
      first=!first;
    }
  }
}
