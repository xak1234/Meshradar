import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {gunzipSync} from "node:zlib";
import {course, Flight, groundReader, launchPoint, nextTourStop, position, readRelief, stationEmoji, stationKind, stations, travel} from "../explorer/flight.mjs";
import {inCoverage, nearbyTiles} from "../explorer/satellite.mjs";

const idle = {thrust:0,turn:0,climb:0,boost:false};
const base = {lat:53.8,lon:-1.55};

test("only real coordinates place a station; fallback launch and role icons",()=>{
  const rows=stations([{node_id:"a",lat:null,lon:null,role:"TRACKER"},{node_id:"b",lat:53,lon:-1,role:"REPEATER"}]);
  assert.equal(rows[0].point,null);assert.deepEqual(launchPoint({home:null},rows),rows[1].point);
  assert.equal(launchPoint({},[]),null);
  assert.equal(position(0,0),null);assert.equal(position(Infinity,0),null);
  assert.deepEqual(position(0,1),{lat:0,lon:1});
  assert.equal(stationKind(rows[0],""),"tracker");assert.equal(stationKind(rows[1],""),"relay");
  assert.equal(stationKind(rows[0],"a"),"home");
});

test("navigation crosses the dateline on the short arc",()=>{
  const start={lat:0,lon:179.98}, east=travel(start,Math.PI/2,10);
  assert.ok(east.lon< -179);assert.ok(Math.abs(course(start,east).distance-10)<1e-8);
});

test("callsign emoji preserve joined glyphs and country flags",()=>{
  assert.equal(stationEmoji("Scout 👩🏽‍🚀"),"👩🏽‍🚀");
  assert.equal(stationEmoji("🇬🇧 Home"),"🇬🇧");
  assert.equal(stationEmoji("Ordinary radio"),"");
});

test("manual flight turns, advances, climbs, brakes and limits ground clearance",()=>{
  const f=new Flight(base,0), start=f.point;
  for(let i=0;i<120;i++)f.step({thrust:1,turn:.3,climb:1,boost:true},1/60);
  assert.ok(course(start,f.point).distance>1);assert.ok(f.clearance>2);assert.ok(f.heading>.4);
  f.stop();assert.equal(f.speed,0);
  for(let i=0;i<400;i++)f.step({...idle,climb:-1},.05);
  assert.equal(f.clearance,.10);
});

test("tour ranks fresh positioned transmitters, includes new arrivals and closes a circuit",()=>{
  const nodes=stations(Array.from({length:8},(_,i)=>({node_id:String(i),lat:53,lon:1,last_heard:i+1})));
  nodes.push({...nodes[3],id:"unknown",heard:100,point:null});
  const visited=new Set();let id="";
  const step=()=>{const n=nextTourStop(nodes,"7",id,visited);id=n.id;visited.add(id);return id;};
  assert.deepEqual([step(),step(),step(),step(),step(),step()],["6","5","4","3","2","6"]);
  nodes.push({...nodes[3],id:"new",heard:101});
  assert.equal(step(),"new");
  assert.equal(nextTourStop([],null,"",visited),null);
  assert.equal(nextTourStop([nodes[0]],null,"0",visited).id,"0");
});

test("auto legs curve, orbit a full turn and release immediately on steering",()=>{
  const f=new Flight(base,0), target=travel(base,1.5,20), start=f.point;
  f.tourTo(target,"peer");
  const leg=f.route, directMid=travel(start,leg.track.bearing,leg.track.distance*.5);
  for(let t=0;t<leg.duration*.5;t+=.02)f.step(idle,.02);
  assert.ok(course(f.point,directMid).distance>1);
  while(f.route)f.step(idle,.05);
  const entry=f.point, circle=f.orbit;
  for(let i=0;i<280;i++)f.step(idle,.05);
  assert.ok(course(entry,f.point).distance<.005);
  assert.ok(Math.abs(course(f.point,target).distance-circle.radius)<.001);
  f.step({...idle,turn:1},.05);assert.equal(f.orbit,null);assert.equal(f.route,null);
});

test("bundled relief decodes and gives different real elevations for sea and upland",()=>{
  const grids=["britain-ireland","world"].map(name=>{
    const bytes=gunzipSync(readFileSync(new URL("../explorer/"+name+".relief.gz",import.meta.url)));
    return readRelief(bytes.buffer.slice(bytes.byteOffset,bytes.byteOffset+bytes.byteLength));
  });
  assert.ok(groundReader(grids,{lat:56.797,lon:-5.004})(0,0)>.6);
  assert.ok(groundReader(grids,{lat:54.0,lon:2.0})(0,0)<.01);
  assert.ok(groundReader(grids,{lat:33,lon:86})(0,0)>2);
  assert.equal(groundReader([],base)(0,0),0);
  assert.throws(()=>readRelief(new ArrayBuffer(9)));
});

test("the offline geographic overlay includes roads and named towns around Leeds",()=>{
  const map=JSON.parse(gunzipSync(readFileSync(new URL("../explorer/landmarks.json.gz",import.meta.url))).toString());
  const key=Math.floor((base.lat+90)/2)*180+Math.floor((base.lon+180)/2);
  assert.ok(map[key].r.length>=4);
  assert.ok(map[key].p.some(p=>p[2]==="Leeds"));
});

test("satellite cells follow the craft across seams and stay inside the supplied map",()=>{
  assert.equal(inCoverage(base),true);
  assert.equal(inCoverage({lat:51.5,lon:-0.12}),false);
  assert.deepEqual(nearbyTiles({lat:52.3,lon:-2.8}),[]);
  const leeds=nearbyTiles(base);
  assert.equal(new Set(leeds.map(t=>t.slot)).size,4);
  assert.ok(leeds.some(t=>t.col===2 && t.row===1));
  for(const lon of [-1.50001,-1.49999]){
    const cells=nearbyTiles({lat:53.75,lon});
    assert.deepEqual(cells.map(t=>t.id),[8,9,14,15]);
  }
  for(let row=0;row<4;row++)for(let col=0;col<6;col++){
    const centre={lat:54.25-(row+.5)/4,lon:-2.25+(col+.5)/4};
    const tiles=nearbyTiles(centre);
    assert.ok(tiles.some(t=>t.row===row && t.col===col));
    assert.ok(tiles.every(t=>t.col<6 && t.row<4 && t.col>=0 && t.row>=0));
    const image=readFileSync(new URL(`../explorer/satellite/${col}-${row}.webp`,import.meta.url));
    assert.equal(image.toString("ascii",8,12),"WEBP");
  }
});

test("the finer elevation grid covers Yorkshire and gives way to regional relief beyond it",()=>{
  const grids=["yorkshire","britain-ireland"].map(name=>{
    const raw=gunzipSync(readFileSync(new URL("../explorer/"+name+".relief.gz",import.meta.url)));
    return readRelief(raw.buffer.slice(raw.byteOffset,raw.byteOffset+raw.byteLength));
  });
  assert.equal(grids[0].size,2048*256);
  assert.ok(groundReader([grids[0]],base)(0,0)>0);
  const peak={lat:56.797,lon:-5.004};
  assert.equal(groundReader([grids[0]],peak)(0,0),0);
  assert.ok(groundReader(grids,peak)(0,0)>.6);
});
