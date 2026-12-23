// Headless DOM contract test for the bundled UI; no WebView2 runtime required.
const assert=require('node:assert/strict'), fs=require('node:fs'), vm=require('node:vm'), path=require('node:path');
const nodes=new Map(); const node=sel=>{if(!nodes.has(sel))nodes.set(sel,{innerHTML:'',textContent:'',dataset:{},style:{},open:false,scrollTop:0,children:[],replaceChildren(){this.children=[]},append(x){this.children.push(x)},showModal(){this.open=true},close(){this.open=false}});return nodes.get(sel)};
const document={querySelector:node,documentElement:{dataset:{}},createElement:()=>({}),addEventListener(){}};
const cfg={source:'D:/Incoming',library:'D:/<Photos>',theme:'Dark',monitor:true,startup:false,repository:'owner/PhotoBridge'};
const stats={bytes:32400000000,confirmed:30000000000,pending_bytes:2400000000,photos:8426,videos:612,last_received:null,duplicates:324,errors:0,count:9038,pending:24,held:0,verified_bytes:32400000000};
let autoCandidate=null,queued=null;const cameras=[{model:'iPhone <17> Pro',files:12,mine:null,on_phone:1}];const api={state:async()=>({config:{...cfg},stats,busy:false,cameras:cameras.map(x=>({...x})),status:'Ready',version:'0.5.0',build:4,...(autoCandidate?{update_candidate:autoCandidate,update_progress:.45,update_installing:true}:{}),system_dark:false,update_status:'',disk:{used:32400000000,total:1000000000000,free:967600000000}}),media:async()=>[{sha:'a'.repeat(64),name:'IMG_<test>.HEIC',size:8000000,integrity:'verified',queue_state:'queued',cloud_state:'unverified'}],choices:async()=>({counts:{camera:1,other:1},files:[{sha:'b'.repeat(64),name:'Party <1>.HEIC',size:5000000,kind:'Photo',origin:'camera',camera:'iPhone 15',choice:'',queue_state:'held'}]}),thumbs:async()=>({}),set_camera:async(m,v)=>{cameras[0].mine=v?1:0},set_queue:async(ids,to)=>{queued=[ids,to]},activity:async()=>[{time:'2026-12-20T12:00:00',level:'Info',message:'Ready'}],preference:async(k,v)=>{cfg[k]=v},check_update:async()=>({version:'build-5',build:5,notes:'<release>'}),detail:async()=>({name:'Test photo',size:8000000,media_date:'2026-12-20',date_source:'EXIF',integrity:'verified',cloud_state:'unverified',path:'D:/test.jpg',sha:'a'.repeat(64)})};
const window={addEventListener(){}};
const ctx=vm.createContext({console,document,window,setInterval(){},setTimeout(){},clearTimeout(){},Date,Math});
vm.runInContext(fs.readFileSync(path.join(__dirname,'../ui/app.js'),'utf8')+'\n;globalThis.test={start,navigate,refresh,action,detail};',ctx);
window.pywebview={api};
(async()=>{
  await ctx.test.start();
  assert.equal(document.documentElement.dataset.theme,'dark');
  assert.match(node('#heading').innerHTML,/Overview/);
  for(const p of ['Library','Choose','Transfers','Devices','Backup','Storage','Activity','Settings']){
    await ctx.test.navigate(p);assert.match(node('#heading').innerHTML,new RegExp(p));assert.ok(node('#content').innerHTML.length>100);
  }
  await ctx.test.navigate('Home');assert.match(node('#content').innerHTML,/iPhone &lt;17&gt; Pro/);
  await ctx.test.action('camera-yes','iPhone <17> Pro');assert.equal(cameras[0].mine,1);assert.doesNotMatch(node('#content').innerHTML,/your own cameras\?/);
  await ctx.test.navigate('Choose');assert.match(node('#content').innerHTML,/Party &lt;1&gt;\.HEIC/);
  await ctx.test.action('pick-all');await ctx.test.action('send');assert.match(node('#modal-content').innerHTML,/1 file will go/);
  await node('#modal-actions').children[1].onclick();assert.equal(JSON.stringify(queued),JSON.stringify([['b'.repeat(64)],'queued']));node('#modal').close();
  await ctx.test.navigate('Library');assert.match(node('#content').innerHTML,/IMG_&lt;test&gt;\.HEIC/);
  await ctx.test.detail('a'.repeat(64));assert.equal(node('#modal').open,true);node('#modal').close();
  await ctx.test.navigate('Settings');await api.preference('theme','Light');await ctx.test.refresh(true);assert.equal(document.documentElement.dataset.theme,'light');
  await ctx.test.action('check-update');assert.match(node('#content').innerHTML,/Install build-5/);
  await ctx.test.action('install-update');assert.equal(node('#modal').open,true);assert.match(node('#modal-content').innerHTML,/&lt;release&gt;/);
  node('#modal').close();autoCandidate={version:'build-6',build:6,notes:'Automatic release'};await ctx.test.refresh();assert.match(node('#content').innerHTML,/Install build-6/);assert.equal(node('#update-progress-fill').style.width,'45%');assert.match(node('#nav').innerHTML,/Update available/);
  console.log('UI contract: all 9 pages, both themes, file details, update check and confirmation passed.');
})().catch(e=>{console.error(e);process.exitCode=1});
