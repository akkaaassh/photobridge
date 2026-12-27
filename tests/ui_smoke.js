// Headless DOM contract test for the bundled UI; no WebView2 runtime required.
const assert=require('node:assert/strict'), fs=require('node:fs'), vm=require('node:vm'), path=require('node:path');
const classes=()=>{const s=new Set();return {add:(...x)=>x.forEach(c=>s.add(c)),remove:(...x)=>x.forEach(c=>s.delete(c)),contains:c=>s.has(c),toggle(c,on=!s.has(c)){on?s.add(c):s.delete(c);return on}}};
const make=()=>{const at={};return {innerHTML:'',textContent:'',value:'',hidden:false,dataset:{},classList:classes(),style:{setProperty(k,v){this[k]=v}},open:false,scrollTop:0,children:[],offsetHeight:0,replaceChildren(){this.children=[]},append(x){this.children.push(x)},insertAdjacentHTML(_,h){this.innerHTML+=h},setAttribute(k,v){at[k]=String(v)},removeAttribute(k){delete at[k]},getAttribute:k=>at[k]??null,querySelector:()=>null,remove(){},focus(){},showModal(){this.open=true},close(){this.open=false}}};
const nodes=new Map(),ids=new Set([...fs.readFileSync(path.join(__dirname,'../ui/index.html'),'utf8').matchAll(/id="([\w-]+)"/g)].map(m=>'#'+m[1]));
const node=sel=>{if(!ids.has(sel))return null;if(!nodes.has(sel))nodes.set(sel,make());return nodes.get(sel)};
const document={querySelector:node,querySelectorAll:()=>[],documentElement:{dataset:{}},body:make(),createElement:make,addEventListener(){},activeElement:null};
const cfg={source:'D:/Incoming',library:'D:/<Photos>',theme:'Dark',monitor:true,startup:false,awake:true,shortcuts:false,repository:'owner/PhotoBridge'};
const stats={bytes:32400000000,confirmed:30000000000,pending_bytes:2400000000,photos:8426,videos:612,last_received:null,duplicates:324,errors:0,count:9038,pending:24,held:1,verified_bytes:32400000000};
const A='a'.repeat(64),B='b'.repeat(64),row=(sha,name,more)=>({sha,name,size:8000000,kind:'Photo',media_date:'2026-12-20T10:00:00',added:'2026-12-20T10:00:00',source:'iPhone',integrity:'verified',queue_state:'queued',cloud_state:'unverified',origin:'camera',camera:'iPhone <17> Pro',choice:'',ready:1,fresh:false,...more});
const files=[row(A,'IMG_<test>.HEIC',{fresh:true}),row(B,'Party <1>.HEIC',{queue_state:'held',camera:'iPhone 15'})];
let extra={},queued=null,confirmed=null,busy={};const cameras=[{model:'iPhone <17> Pro',files:12,mine:null,on_phone:1}];
const phone={id:'p1',name:'My <iPhone>',online:true,last_seen:1,battery:74,charging:null,free_bytes:0,waiting:0,files:3,assets:2,duplicates:1,last:null,sending:null};
const gateway={running:true,host:'192.168.1.2',port:8765,tailscale:'',addresses:['192.168.1.2'],delivered:7,phones:[phone],device:{name:'Pixel',online:false,last_seen:1,battery:81,free_bytes:21e9}};
const api={state:async()=>({config:{...cfg},stats:{...stats},busy:false,task:'',cameras:cameras.map(x=>({...x})),status:'Ready',version:'0.8.0',build:4,gateway:JSON.parse(JSON.stringify(gateway)),last_check:null,backups:2,transparency:true,shortcuts:{count:0,updated:null,error:''},system_dark:false,update_status:'',update_candidate:null,disk:{used:32400000000,total:1000000000000,free:967600000000},...busy,...extra}),
  photos:async(show,group,q,offset)=>({counts:show==='held'?{camera:1}:{},more:false,files:files.filter(x=>show==='all'||x.queue_state===({pixel:'queued',held:'held',delivered:'delivered'}[show])).slice(offset)}),
  thumbs:async()=>({}),set_camera:async(m,v)=>{cameras[0].mine=v?1:0},set_queue:async(x,to)=>{queued=[x,to]},cloud:async(x,v)=>{confirmed=[x,v]},
  activity:async()=>[{time:'2026-12-20T12:00:03',level:'Error',message:'Rejected <b>.MOV from the iPhone: received data does not match its hash.'},{time:'2026-12-20T12:00:02',level:'Info',message:'Received from iPhone: 2.HEIC'},{time:'2026-12-20T12:00:01',level:'Info',message:'Received from iPhone: 1.HEIC'},{time:'2026-12-20T12:00:00',level:'Info',message:'Something <new>'}],
  preference:async(k,v)=>{cfg[k]=v},check_update:async()=>(extra={update_candidate:{version:'build-5',build:5,notes:'<release>'}},extra.update_candidate),detail:async sha=>({...files.find(x=>x.sha===sha),date_source:'EXIF',path:'D:/<test>.jpg',thumbnail:'',checked:'2026-12-20T10:00:00'})};
const window={addEventListener(){},innerWidth:1110,innerHeight:760};
const ctx=vm.createContext({console,document,window,setInterval(){},setTimeout(){},clearTimeout(){},requestAnimationFrame(){},Date,Math});
vm.runInContext(fs.readFileSync(path.join(__dirname,'../ui/app.js'),'utf8')+'\n;globalThis.test={start,navigate,refresh,action,openPhoto,closePhoto,setSelecting};',ctx);
window.pywebview={api};
const html=id=>node(id).innerHTML,t=ctx.test;
(async()=>{
  await t.start();
  assert.equal(document.documentElement.dataset.theme,'dark');
  for(const word of ['Photos','Devices','Storage','Activity','Settings'])assert.match(html('#tabs'),new RegExp('>'+word));
  assert.match(html('#grids'),/New today/);assert.match(html('#grids'),/IMG_&lt;test&gt;\.HEIC/);assert.match(html('#grids'),/Ready for the Pixel/);
  assert.match(html('#sheet-head'),/24 photos for the Pixel/);assert.match(html('#sheet-body'),/Uploads from the Pixel\. Check there\./);
  assert.match(html('#notice'),/iPhone &lt;17&gt; Pro/);await t.action('camera-yes','iPhone <17> Pro');assert.equal(cameras[0].mine,1);assert.doesNotMatch(html('#notice'),/your own cameras\?/);
  // Only photos picked by hand, and only after a confirmation, are sent from "PC only".
  await t.navigate('photos','held');assert.match(html('#notice'),/Other cameras · 1/);assert.match(html('#grids'),/Party &lt;1&gt;\.HEIC/);assert.doesNotMatch(html('#grids'),/IMG_/);
  t.setSelecting(true);await t.action('select-all');assert.equal(node('#sel-count').textContent,'1 selected');await t.action('send');assert.equal(queued,null);assert.match(html('#modal-content'),/1 file will go/);
  await node('#modal-actions').children[1].onclick();assert.equal(JSON.stringify(queued),JSON.stringify([[B],'queued']));
  await t.navigate('photos','all');await t.openPhoto(A);assert.match(html('#v-panel'),/Waiting for the Pixel/);assert.match(html('#v-panel'),/Not confirmed yet/);assert.match(html('#v-panel'),/D:\/&lt;test&gt;\.jpg/);
  await t.action('confirm');assert.equal(JSON.stringify(confirmed),JSON.stringify([[A],true]));t.closePhoto();
  await t.navigate('devices');assert.match(html('#devices'),/My &lt;iPhone&gt;/);assert.match(html('#devices'),/7 files delivered/);assert.match(html('#devices'),/doesn’t mean backed up to Google Photos/);assert.match(html('#devices'),/192\.168\.1\.2:8765/);
  await t.navigate('storage');assert.match(html('#storage'),/32\.4 GB/);assert.match(html('#storage'),/968 GB free/);assert.match(html('#storage'),/Not checked yet/);
  await t.navigate('activity');assert.match(html('#activity'),/2 files arrived from iPhone/);assert.match(html('#activity'),/&lt;b&gt;\.MOV didn’t arrive complete/);assert.match(html('#activity'),/Something &lt;new&gt;/);
  await t.navigate('settings');for(const k of ['monitor','startup','awake','shortcuts'])assert.match(html('#settings'),new RegExp('data-pref="'+k+'"'));assert.match(html('#settings'),/D:\/&lt;Photos&gt;/);
  await api.preference('theme','Light');await t.refresh(true);assert.equal(document.documentElement.dataset.theme,'light');
  await t.action('check-update');assert.match(html('#settings'),/Sandook build-5 is ready/);assert.match(html('#tabs'),/Update available/);
  await t.action('install-update');assert.equal(node('#modal').open,true);assert.match(html('#modal-content'),/&lt;release&gt;/);node('#modal').close();
  extra={update_candidate:{version:'build-6',build:6,notes:'Automatic release'},update_installing:true,update_progress:.45,update_status:'Downloading installer'};await t.refresh();assert.match(html('#settings'),/width:45%/);assert.match(html('#sheet-head'),/Updating Sandook/);
  // The status bar says "All photos stored" only when nothing is on its way.
  extra={};stats.pending=0;phone.waiting=5;await t.refresh();assert.match(html('#sheet-head'),/5 photos waiting/);phone.sending={name:'x.HEIC',progress:.5};await t.refresh();assert.match(html('#sheet-head'),/5 photos arriving/);
  phone.waiting=0;phone.sending=null;await t.refresh();assert.match(html('#sheet-head'),/All photos stored/);
  busy={busy:true,task:'verify',status:'Verifying 3/12'};await t.refresh();assert.match(html('#sheet-body'),/data-action="stop"/);
  extra={transparency:false};await t.refresh();assert.equal(document.body.classList.contains('flat'),true);
  await t.navigate('settings');assert.doesNotMatch(html('#settings'),/setup guide/);
  await t.navigate('storage');assert.match(html('#storage'),/Choose old backup/);
  extra={old_backups:[{folder:'E:/<August>',checked:'2026-12-20T10:00:00',complete:1,files:1200,bytes:5000000000,matched:900,available:true}]};await t.refresh(true);
  assert.match(html('#storage'),/E:\/&lt;August&gt;/);assert.match(html('#storage'),/900 already on your iPhone and skipped/);
  // Deleting always asks first, and says what happens.
  let deleted=null;api.delete=async x=>{deleted=x;return {deleted:x,kept:[]}};api.answer_gone=async v=>{deleted=v};
  await t.navigate('photos','all');await t.openPhoto(A);assert.match(html('#v-panel'),/data-action="delete"/);await t.action('delete');assert.equal(deleted,null);assert.match(html('#modal-content'),/Recycle Bin/);assert.match(html('#modal-content'),/hasn’t reached the Pixel yet/);
  await node('#modal-actions').children[1].onclick();assert.equal(JSON.stringify(deleted),JSON.stringify([A]));
  extra={gone:80,deleted:3};await t.refresh(true);assert.match(html('#notice'),/80 files disappeared/);await t.action('gone-yes');assert.notEqual(deleted,true);await node('#modal-actions').children[1].onclick();assert.equal(deleted,true);
  await t.navigate('storage');assert.match(html('#storage'),/3 deleted files/);
  console.log('UI contract: all 5 pages, both themes, picking by hand, file details, status bar, update check and confirmation passed.');
})().catch(e=>{console.error(e);process.exitCode=1});
