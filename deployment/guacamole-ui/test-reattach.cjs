'use strict';
// Native browser lifecycle regression; no Pi connection and no Safari acceptance.
// Requires Node 22+ and local Edge/Chromium (PI4_TEST_BROWSER overrides discovery).
// PI4_FIXTURE_SERVE_ONLY=1 serves only the fixture on localhost for CUA; no tests/browser process.
// Local Chromium lifecycle fixture. Native pinned Guacamole templates, Angular,
// guacClient/guacTiledClients/guacResize execute unchanged; transport is synthetic.
const fs = require('node:fs'), path = require('node:path'), os = require('node:os');
const assert = require('node:assert/strict'), http = require('node:http');
const {spawn, spawnSync} = require('node:child_process');
const {createHash} = require('node:crypto');
const {test} = require('node:test');
const root = path.resolve(__dirname, '../..');
const war = process.argv[2] || path.join(root, 'build/evidence/remote-upstream/guacamole-1.6.0.war');
assert.equal(createHash('sha256').update(fs.readFileSync(war)).digest('hex'), 'b41ceb1e2df010b54db563e0b00edb8d5fe9f073c6168462e4c978df0fc6e716');
const python=process.env.PYTHON||(process.platform==='win32'?'py':'python3');
const args=process.platform==='win32'&&!process.env.PYTHON?['-3']:[];
const assets=['jquery.min.js','angular.min.js','lodash.min.js','guacamole-common-js/all.min.js',
 '1.guacamole.c2fc19251fc606ad2140.css','app/element/templates/blank.html',
 'app/client/types/ManagedClientGroup.js','app/client/directives/guacViewport.js',
 'app/client/directives/guacTiledClients.js','app/client/directives/guacClient.js',
 'app/element/directives/guacResize.js','app/clipboard/directives/guacClipboard.js',
 'app/textInput/directives/guacTextInput.js','app/textInput/templates/guacTextInput.html',
 'app/textInput/directives/guacKey.js','app/textInput/templates/guacKey.html',
 ...['client','guacClient','guacTiledClients','guacViewport'].map(s=>'app/client/templates/'+s+'.html')];
const extracted = spawnSync(python, [...args, '-c',
 'import zipfile,json,sys; z=zipfile.ZipFile(sys.argv[1]); print(json.dumps({p:z.read(p).decode() for p in json.loads(sys.argv[2])}))', war, JSON.stringify(assets)], {encoding:'utf8', maxBuffer:12*1024*1024});
assert.equal(extracted.status, 0, extracted.stderr);
const files=JSON.parse(extracted.stdout), resources=path.join(root,'deployment/guacamole-ui/resources');
const viewport=fs.readFileSync(path.join(resources,'desktop-viewport.js'),'utf8');
const js = code => '<script>'+code.replace(/<\/script/gi,'<\\/script')+'</script>';
const templateNames=['client','guacClient','guacTiledClients','guacViewport'].map(s=>'app/client/templates/'+s+'.html')
 .concat(['app/textInput/templates/guacTextInput.html','app/textInput/templates/guacKey.html']);
const terminalKeys=fs.readFileSync(path.join(resources,'terminal-keys.html'),'utf8');
assert.equal((terminalKeys.match(/<meta name="after-children" content="\.text-input-buttons">/g)||[]).length,1);
const terminalKeyChildren=terminalKeys.replace('<meta name="after-children" content=".text-input-buttons">','');
const nativeCss=['1.guacamole.c2fc19251fc606ad2140.css'];
const setup=`
window.errors=[]; window.trace=[];
window.onerror=function(message,source,line,column,error){errors.push(String(error||message));};
angular.module('client',[]);angular.module('element',[]);angular.module('textInput',[]);angular.module('clipboard',[]);
angular.module('pi4Ui',['client','element','textInput','clipboard'])
.filter('translate',function(){return function(s){return s;};})
.factory('$exceptionHandler',function(){return function(error){errors.push(String(error.stack||error));};})
.value('clipboardService',{}).value('ClipboardData',function(v){Object.assign(this,v);})
.value('guacClientManager',{getManagedClients:function(){return {};}})
.value('ManagedClient',{connect:function(c,w,h){trace.push({event:'connect-call',state:c.clientState.connectionState,w:w,h:h});},isShared:function(){return false;}})
.run(['$templateCache',function(c){ ${templateNames.map(p=>'c.put('+JSON.stringify(p)+','+JSON.stringify(files[p])+');').join('\n')}
// Apply the shipped extension fragment's after-children rule before compiling native keys.
var key='app/textInput/templates/guacTextInput.html',wrapper=jQuery('<div>').html(c.get(key));
wrapper.find('.text-input-buttons').append(${JSON.stringify(terminalKeyChildren)});c.put(key,wrapper.html());
}]);
`;
const body=`
window.fixtureReady=false;
var injector=angular.bootstrap(document,['pi4Ui']), root=injector.get('$rootScope'),compile=injector.get('$compile'),cache=injector.get('$templateCache');
var currentScope=null, nodes=null, stage='initial', inputMethod='text';
var tunnel=new Guacamole.Tunnel(), client=new Guacamole.Client(tunnel), display=client.getDisplay();
var managed={id:'desktop-fixture',protocol:'vnc',client:client,clientState:{connectionState:'CONNECTED'},requiredParameters:null,
clientProperties:{focused:true,scale:1/3,autoFit:true,minScale:1/3,maxScale:3,scrollLeft:0,scrollTop:0},managedDisplay:{size:{width:1170,height:1821}},arguments:{},forms:[],filesystems:[]};
var group=new (injector.get('ManagedClientGroup'))({clients:[managed]});
var measured=function(event,extra){var main=document.querySelector('.client-main'),body=document.querySelector('.client-body'),bottom=document.querySelector('.client-bottom'),content=document.querySelector('.client-view-content');
trace.push(Object.assign({event:event,stage:stage,t:performance.now(),main:main&&[main.offsetWidth,main.offsetHeight],body:body&&[body.offsetWidth,body.offsetHeight],bottom:bottom&&bottom.offsetHeight,stable:content&&content.classList.contains('pi4-stable-desktop'),remote:[display.getWidth(),display.getHeight()],scale:display.getScale()},extra||{}));};
client.sendSize=function(w,h){measured('sendSize',{w:w,h:h});setTimeout(function(){display.resize(display.getDefaultLayer(),w,h);display.flush(function(){managed.managedDisplay.size={width:w,height:h};root.$applyAsync();measured('ack');});},70);};
display.resize(display.getDefaultLayer(),1170,1821);display.flush();
window.openFixture=function(){currentScope=root.$new();currentScope.clientGroup=group;currentScope.focusedClient=null;currentScope.menu={inputMethod:inputMethod,emulateAbsoluteMouse:false};currentScope.showTextInput=inputMethod==='text';currentScope.showOSK=false;
currentScope.$on('guacClientFocused',function(event,c){currentScope.focusedClient=c;measured('focus-broadcast');});
nodes=compile(cache.get('app/client/templates/client.html'))(currentScope);angular.element(document.getElementById('fixture')).append(nodes);root.$digest();measured('digest-complete');};
window.closeFixture=function(){currentScope.$destroy();nodes.remove();currentScope=null;nodes=null;};
window.reopenFixture=function(){stage='reattach';openFixture();};
window.reportFixture=function(){measured('final');return {trace:trace,errors:errors,coarse:matchMedia('(pointer:coarse)').matches,width:innerWidth,height:innerHeight};};
window.toolbarSnapshot=function(){
var content=document.querySelector('.client-view-content'),body=document.querySelector('.client-body'),main=document.querySelector('.client-main'),bottom=document.querySelector('.client-bottom');
function box(node){var r=node.getBoundingClientRect();return {top:r.top,bottom:r.bottom,width:r.width,height:r.height,offsetWidth:node.offsetWidth,offsetHeight:node.offsetHeight};}
var displayBox=box(display.getElement()),point=document.elementFromPoint(displayBox.width/2,displayBox.bottom-1);
return {body:box(body),main:box(main),bottom:box(bottom),display:displayBox,
compact:parseFloat(content.style.getPropertyValue('--pi4-toolbar-height'))||0,
extra:parseFloat(content.style.getPropertyValue('--pi4-toolbar-extra-height'))||0,
remote:[display.getWidth(),display.getHeight()],scale:display.getScale(),dpr:devicePixelRatio,
shell:content.classList.contains('pi4-stable-shell'),lastRowHit:!!point&&main.contains(point),
expanded:document.querySelector('.pi4-keys-toggle').getAttribute('aria-expanded')==='true',
keyButtons:document.querySelectorAll('.text-input-buttons button').length,
navigationButtons:document.querySelectorAll('.pi4-navigation-keys button').length,
sends:trace.filter(function(e){return e.event==='sendSize';}).length};};
window.toggleFixtureKeys=function(){document.querySelector('.pi4-keys-toggle').click();root.$digest();};
window.startFixture=function(){openFixture();setTimeout(function(){window.fixtureReady=true;},300);};
window.mutateFixture=function(scenario){stage='away';closeFixture();
if(scenario==='new-client') {managed=Object.assign({},managed);group=new (injector.get('ManagedClientGroup'))({clients:[managed]});}
if(scenario==='auth')managed.requiredParameters={username:'',password:''};
if(scenario==='idle')managed.clientState.connectionState='IDLE';
if(scenario==='shell')managed.protocol='ssh';
if(scenario==='input-method')inputMethod='none';
};
`;
const html='<!doctype html><html><head><meta name="viewport" content="width=device-width,initial-scale=1"><meta charset="utf-8"><style>'
 +nativeCss.map(p=>files[p]||'').join('\n')+'\n'+fs.readFileSync(path.join(resources,'pi4.css'),'utf8')+'\n'+fs.readFileSync(path.join(resources,'desktop-viewport.css'),'utf8')
 +'</style></head><body class="client"><div id="fixture"></div>'
 +js(files['jquery.min.js'])+js(files['angular.min.js'])+js(files['lodash.min.js'])+js(files['guacamole-common-js/all.min.js'])
 +js(setup)+['app/client/types/ManagedClientGroup.js','app/client/directives/guacViewport.js','app/client/directives/guacTiledClients.js','app/client/directives/guacClient.js','app/element/directives/guacResize.js','app/clipboard/directives/guacClipboard.js','app/textInput/directives/guacKey.js','app/textInput/directives/guacTextInput.js'].map(p=>{assert.ok(files[p],p);return js(files[p]);}).join('')
 +js(fs.readFileSync(path.join(resources,'shortcuts.js'),'utf8'))+js(viewport)+js(body)+'</body></html>';
const sleep=ms=>new Promise(resolve=>setTimeout(resolve,ms));
const browser=[process.env.PI4_TEST_BROWSER,
 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
 '/usr/bin/chromium','/usr/bin/google-chrome'].find(p=>p&&fs.existsSync(p));
function fixtureServer() {
 return http.createServer((req,res)=>{const p=decodeURIComponent(req.url.split('?')[0]).replace(/^\//,'');res.setHeader('Content-Type',p.endsWith('.js')?'text/javascript':p.endsWith('.css')?'text/css':'text/html');res.end(p ? files[p]||'' : html);});
}
async function exercise(scenario) {
 const server=fixtureServer();
 await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
 const profile=fs.mkdtempSync(path.join(os.tmpdir(),'pi4-reattach-'));
 const edge=spawn(browser,['--headless=new','--disable-gpu','--no-sandbox','--disable-extensions','--no-first-run','--no-default-browser-check','--remote-debugging-port=0','--user-data-dir='+profile,'about:blank'],{windowsHide:true,stdio:'ignore'});
 let ws;
 try {
  const portFile=path.join(profile,'DevToolsActivePort');for(let i=0;i<100&&!fs.existsSync(portFile);i++)await sleep(100);assert.ok(fs.existsSync(portFile),'debugging startup');
  const port=fs.readFileSync(portFile,'utf8').split('\n')[0], pages=await (await fetch('http://127.0.0.1:'+port+'/json')).json();
  ws=new WebSocket(pages.find(x=>x.type==='page').webSocketDebuggerUrl);await new Promise((resolve,reject)=>{ws.onopen=resolve;ws.onerror=reject;});
  let id=0;const pending=new Map();ws.onmessage=({data})=>{const o=JSON.parse(data);if(pending.has(o.id)){const {resolve,reject}=pending.get(o.id);pending.delete(o.id);o.error?reject(Error(JSON.stringify(o.error))):resolve(o.result);}};
  const call=(method,params={})=>new Promise((resolve,reject)=>{const seq=++id;pending.set(seq,{resolve,reject});ws.send(JSON.stringify({id:seq,method,params}));});
  await call('Emulation.setDeviceMetricsOverride',{width:390,height:651,deviceScaleFactor:3,mobile:true});await call('Emulation.setTouchEmulationEnabled',{enabled:scenario!=='fine',maxTouchPoints:5});
  await call('Page.navigate',{url:'http://127.0.0.1:'+server.address().port+'/'});await sleep(300);
  const keysScenario=scenario==='keys-shell'||scenario==='keys-desktop';
  if(scenario==='keys-shell')await call('Runtime.evaluate',{expression:"managed.protocol='ssh'"});
  let started=await call('Runtime.evaluate',{expression:'startFixture()',returnByValue:true});assert.ok(!started.exceptionDetails,JSON.stringify(started));
  await sleep(400);
  let compactKeys;
  const snapshotKeys=async()=>{
   const value=await call('Runtime.evaluate',{expression:'toolbarSnapshot()',returnByValue:true});
   assert.ok(!value.exceptionDetails,JSON.stringify(value));return value.result.value;
  };
  // Native sizing uses integer offsetHeight; DOMRect retains fractional CSS pixels.
  const near=(actual,expected,message)=>assert.ok(Math.abs(actual-expected)<1,message+': '+actual+' vs '+expected);
  if(keysScenario) {
   compactKeys=await snapshotKeys();
   assert.equal(compactKeys.expanded,false);
   assert.equal(compactKeys.extra,0);
   assert.equal(compactKeys.compact,57,'fixture uses the actual compact native text-input footer');
   await call('Runtime.evaluate',{expression:'toggleFixtureKeys()'});await sleep(350);
   const expanded=await snapshotKeys();
   assert.equal(expanded.expanded,true,'real shortcut button expanded native special-key rows');
   assert.equal(expanded.keyButtons,12,'native key directive and shipped fragment render all twelve controls');
   assert.equal(expanded.navigationButtons,6,'second row contains the six shipped navigation keys');
   assert.ok(expanded.bottom.height>compactKeys.bottom.height);
   assert.equal(expanded.compact,compactKeys.compact,'expansion must not replace the frozen compact reference');
   near(expanded.extra,expanded.bottom.height-compactKeys.bottom.height,'extra rows equal measured toolbar growth');
   near(expanded.extra,92,'two actual 40px key rows plus their two 6px gaps are reserved');
   if(scenario==='keys-shell') {
    assert.equal(expanded.shell,true);
    near(expanded.main.height,compactKeys.main.height-expanded.extra,'SSH removes only the extra key-row height');
    near(expanded.main.bottom,expanded.bottom.top,'SSH container ends above the expanded toolbar');
    near(expanded.display.bottom,expanded.bottom.top,'acknowledged native display last row remains above the controls');
    assert.equal(expanded.lastRowHit,true,'last native display row is hit-testable, not covered by the toolbar');
    assert.deepEqual(expanded.remote,[expanded.main.offsetWidth*expanded.dpr,expanded.main.offsetHeight*expanded.dpr],
     'server surface uses native integer offsets multiplied by DPR, not rounded DOMRect pixels');
    near(expanded.display.width,compactKeys.display.width,'settled terminal retains full width');
   } else {
    assert.deepEqual(expanded.body,compactKeys.body,'VNC body position and dimensions remain unchanged');
    assert.deepEqual(expanded.remote,compactKeys.remote,'VNC remote dimensions stay frozen');
    assert.equal(expanded.sends,compactKeys.sends,'special keys do not send VNC resize requests');
   }
   await call('Runtime.evaluate',{expression:'toggleFixtureKeys()'});await sleep(350);
   const collapsed=await snapshotKeys();
   assert.equal(collapsed.expanded,false);
   assert.equal(collapsed.extra,0);
   assert.deepEqual(collapsed.body,compactKeys.body,'collapse restores the entire compact-footer body');
   assert.deepEqual(collapsed.remote,compactKeys.remote,'collapse restores the native terminal dimensions');
   if(scenario==='keys-shell') {
    near(collapsed.display.bottom,collapsed.bottom.top,'full-height terminal last row remains visible');
    assert.equal(collapsed.lastRowHit,true);
   } else assert.equal(collapsed.sends,compactKeys.sends,'collapse does not resize VNC either');
   // Leave while expanded, then exercise the real destroy/prelink/child-attach path.
   await call('Runtime.evaluate',{expression:'toggleFixtureKeys()'});await sleep(350);
  }
  if(scenario==='expanded-rotation') {
   const expanded=await call('Runtime.evaluate',{expression:"document.querySelector('.pi4-keys-toggle').click();root.$digest();document.querySelector('.client-bottom').offsetHeight",returnByValue:true});
   assert.ok(!expanded.exceptionDetails&&expanded.result.value>57,'special keys actually expand the toolbar');
   await call('Emulation.setDeviceMetricsOverride',{width:651,height:390,deviceScaleFactor:3,mobile:true});
   await sleep(200);
  }
  await call('Runtime.evaluate',{expression:'mutateFixture('+JSON.stringify(scenario)+')'});
  if(scenario==='rotation')await call('Emulation.setDeviceMetricsOverride',{width:651,height:390,deviceScaleFactor:3,mobile:true});
  await call('Runtime.evaluate',{expression:'reopenFixture()'});
  await sleep(350);
  if(scenario==='expanded-rotation') {
   await call('Emulation.setDeviceMetricsOverride',{width:390,height:651,deviceScaleFactor:3,mobile:true});
   await sleep(200);
  }
  const result=await call('Runtime.evaluate',{expression:'reportFixture()',returnByValue:true});assert.ok(!result.exceptionDetails,JSON.stringify(result));
  const report=result.result.value;
  assert.deepEqual(report.errors,[]);
  const original=report.trace.filter(e=>e.stage==='initial'&&e.body).at(-1).body;
  const again=report.trace.filter(e=>e.stage==='reattach');
  const first=again.find(e=>e.event==='focus-broadcast');
  const sends=again.filter(e=>e.event==='sendSize');
  if(keysScenario) {
   const returned=await snapshotKeys();
   assert.equal(returned.expanded,false,'new view starts with the compact special-key control');
   assert.equal(returned.compact,compactKeys.compact,'expanded height never poisons the retained toolbar reference');
   assert.equal(returned.extra,0);
   assert.deepEqual(first.body,[compactKeys.body.offsetWidth,compactKeys.body.offsetHeight],
    'first native child attach already has the original compact-footer area');
   assert.deepEqual(returned.body,compactKeys.body,'reattach preserves full compact-footer area');
   assert.deepEqual(returned.remote,compactKeys.remote);
   if(scenario==='keys-shell') {
    near(returned.display.bottom,returned.bottom.top,'reattached native last row ends above the toolbar');
    assert.equal(returned.lastRowHit,true);
    assert.ok(sends.every(e=>e.w===compactKeys.main.offsetWidth*compactKeys.dpr&&e.h===compactKeys.main.offsetHeight*compactKeys.dpr),
     'reattach requests only the full compact-footer terminal size');
   } else {
    assert.equal(sends.length,0,'VNC reattach after key expansion still does not resize remotely');
    assert.equal(returned.sends,compactKeys.sends);
   }
  } else if(scenario==='same') {
   assert.equal(first.stable,true,'parent prelink must precede native child focus/attach');
   assert.equal(sends.length,0,'reattach must not change remote dimensions');
   assert.ok(again.every(e=>!e.body||e.body.every((value,index)=>value===original[index])),
    'body must start and remain at its captured dimensions');
  } else if(scenario==='expanded-rotation') {
   assert.equal(first.stable,true);
   assert.deepEqual(first.body,original,'reattach preserves the rotated body');
   assert.deepEqual(again.at(-1).body,[390,594],
    'second rotation subtracts the compact 57px reference, not previously expanded keys');
  } else {
   assert.equal(first.stable,false,'incompatible reattach must not restore old geometry');
   assert.ok(again.at(-1).body.every(value=>value>0),'native view remains usable');
   if(scenario==='rotation')assert.equal(again.at(-1).body[0],651,'rotation uses new layout width');
   if(scenario==='input-method') {
    assert.equal(again.at(-1).bottom,57,'no-input mode retains the compact Back control');
    assert.equal(again.at(-1).body[1],594,'available height excludes only the Back control');
   }
  }
  await call('Browser.close');
 } finally {if(ws)ws.close();edge.kill();server.close();await sleep(300);assert.equal(path.dirname(profile),os.tmpdir());fs.rmSync(profile,{recursive:true,force:true,maxRetries:5,retryDelay:100});}
}

const scenarios = {
 same: 'same connected desktop restores its captured size before native child attach',
 'new-client': 'new ManagedClient with the same ID does not inherit cached geometry',
 rotation: 'rotation uses the new layout rather than the old desktop dimensions',
 auth: 'native credential prompts do not restore the frozen desktop',
 idle: 'an idle client follows the native initial connection path',
 shell: 'SSH does not inherit VNC geometry',
 fine: 'fine-pointer clients retain native layout',
 'input-method': 'changed input mode recalculates the actual available height',
 'expanded-rotation': 'expanded keys during rotation cannot poison the compact toolbar reference',
 'keys-shell': 'native SSH last row remains usable with expanded keys, collapse and reattach restore full height',
 'keys-desktop': 'special-key expansion and reattach leave VNC position and remote dimensions unchanged'
};
if(process.env.PI4_FIXTURE_SERVE_ONLY==='1') {
 const server=fixtureServer();
 server.listen(0,'127.0.0.1',()=>console.log(JSON.stringify({
  url:'http://127.0.0.1:'+server.address().port+'/',mode:'serve-only',browserStarted:false,testsStarted:false
 })));
 for(const signal of ['SIGINT','SIGTERM'])process.once(signal,()=>server.close());
} else for (const [scenario, name] of Object.entries(scenarios))
 test(name, {skip: !browser || typeof WebSocket === 'undefined', timeout: 25000}, () => exercise(scenario));
