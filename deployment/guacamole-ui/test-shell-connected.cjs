'use strict';
// Reuse the pinned WAR/real Angular/Chromium fixture, without editing product files.
// Transport is the native WebSocketTunnel; only its WebSocket peer is synthetic.
// Run with PYTHON set to Python 3: node test-shell-connected.cjs
const fs = require('node:fs'), path = require('node:path'), Module = require('node:module');
const assert = require('node:assert/strict'), {spawnSync} = require('node:child_process');
const root = path.resolve(__dirname, '../..');
const base = path.join(root, 'deployment/guacamole-ui/test-reattach.cjs');
const cases = ['stock', 'candidate', 'late-protocol', 'vnc', 'reattach', 'reattach-resize'];
const mode = process.env.PI4_SIZE_CASE;
if (!mode) {
    for (const name of cases) {
        const child = spawnSync(process.execPath, [__filename], {
            env: {...process.env, PI4_SIZE_CASE: name}, encoding: 'utf8', timeout: 30000
        });
        process.stdout.write(child.stdout || ''); process.stderr.write(child.stderr || '');
        assert.equal(child.status, 0, name);
    }
} else {
    assert.ok(cases.includes(mode));
    let source = fs.readFileSync(base, 'utf8').replace(/\r\n/g, '\n');
    function replace(before, after) {
        assert.equal(source.split(before).length, 2, 'unique fixture anchor: ' + before.slice(0, 50));
        source = source.replace(before, after);
    }
    replace("const assets=['jquery.min.js'", "const assets=['app/client/types/ManagedDisplay.js','jquery.min.js'");
    replace(".value('ManagedClient',{connect:function(c,w,h){trace.push({event:'connect-call',state:c.clientState.connectionState,w:w,h:h});},isShared:function(){return false;}})",
        ".value('ManagedClient',{connect:function(c,w,h){trace.push({event:'connect-call',state:c.clientState.connectionState,w:w,h:h});if(c.clientState.connectionState==='IDLE'){window.handshake=[w*devicePixelRatio,h*devicePixelRatio];c.client.connect('fixture');}},isShared:function(){return false;}})");
    replace("var tunnel=new Guacamole.Tunnel(), client=new Guacamole.Client(tunnel), display=client.getDisplay();", `
var peer, stamp=1;
window.wire=[];window.wireAtReopen=0;
window.WebSocket=function(){peer=this;this.send=function(message){wire.push(message);var parser=new Guacamole.Parser();parser.oninstruction=function(op,args){if(op==='size')setTimeout(function(){receive('size','0',args[0],args[1]);receive('sync',String(++stamp));},${mode === 'reattach' ? 250 : 40});};parser.receive(message);};this.close=function(){};};
var tunnel=new Guacamole.WebSocketTunnel('ws://fixture.invalid/'),client=new Guacamole.Client(tunnel),display=client.getDisplay();
function receive(){peer.onmessage({data:Guacamole.Parser.toInstruction(Array.from(arguments))});}
`);
    replace("protocol:'vnc',client:client,clientState:{connectionState:'CONNECTED'}",
        "protocol:" + JSON.stringify(mode === 'vnc' ? 'vnc' : mode === 'late-protocol' ? null : 'ssh') + ",client:client,clientState:{connectionState:'IDLE'}");
    replace("client.sendSize=function(w,h){measured('sendSize',{w:w,h:h});setTimeout(function(){display.resize(display.getDefaultLayer(),w,h);display.flush(function(){managed.managedDisplay.size={width:w,height:h};root.$applyAsync();measured('ack');});},70);};\ndisplay.resize(display.getDefaultLayer(),1170,1821);display.flush();",
        `managed.managedDisplay=injector.get('ManagedDisplay').getInstance(display);
client.onstatechange=function(state){managed.clientState.connectionState=Object.keys(Guacamole.Client.State).find(function(key){return Guacamole.Client.State[key]===state;});root.$evalAsync();};
window.completeHandshake=function(){receive('', 'fixture');receive('size','0',String(handshake[0]),String(handshake[1]));receive('sync',String(++stamp));};
`);
    replace("stage='away';closeFixture();", "measured('before-home');stage='away';closeFixture();");
    replace("scale:display.getScale()},extra||{}))", "scale:display.getScale(),bounds:[display.getElement().getBoundingClientRect().width,display.getElement().getBoundingClientRect().height],state:managed.clientState.connectionState,protocol:managed.protocol},extra||{}))");
    replace("height:innerHeight};", "height:innerHeight,wire:wire,wireAtReopen:wireAtReopen,handshake:handshake};");
    if (mode.startsWith('reattach')) {
        if (mode === 'reattach-resize')
            replace("await call('Runtime.evaluate',{expression:'reopenFixture()'});", `
  await call('Emulation.setDeviceMetricsOverride',{width:375,height:700,deviceScaleFactor:3,mobile:true});
  await sleep(100);
  await call('Runtime.evaluate',{expression:'reopenFixture()'});
`);
        replace("window.reopenFixture=function(){stage='reattach';openFixture();};", `
window.reopenFixture=function(){stage='reattach';wireAtReopen=wire.length;openFixture();
var until=performance.now()+300;function sample(){measured('reattach-frame');if(performance.now()<until)requestAnimationFrame(sample);}requestAnimationFrame(sample);};
`);
        replace("await call('Browser.close');", `
  const resumedSizes=report.wire.slice(report.wireAtReopen).filter(message=>message.startsWith('4.size,'));
  const frames=again.filter(event=>event.event==='reattach-frame');
  assert.ok(frames.length>5,'sample actual native display across delayed resize replies');
  const expectedHeight=${mode === 'reattach-resize' ? 643 : 755};
  assert.deepEqual(first.body,[375,expectedHeight],'first child attach already uses current viewport minus compact toolbar');
  assert.ok(resumedSizes.every(message=>{
   const size=/^4\\.size,4\\.1125,4\\.(\\d+);$/.exec(message);
   return size && Number(size[1])===expectedHeight*3;
  }),'reattach must never request the pre-toolbar 812px height: '+JSON.stringify(resumedSizes));
  if (${JSON.stringify(mode)}==='reattach') assert.ok(frames.every(event=>Math.abs(event.bounds[0]-375)<0.02),
   'native autofit must not narrow the display after a transient oversized height: '+JSON.stringify(frames));
  else assert.ok(resumedSizes.length>0,'a real viewport change still requests its new size');
  assert.deepEqual(again.at(-1).remote,[1125,expectedHeight*3]);
  assert.deepEqual(again.at(-1).bounds,[375,expectedHeight]);
  console.log(JSON.stringify({case:${JSON.stringify(mode)},resumedSizes:resumedSizes,frameCount:frames.length,
   firstBody:first.body,lastBounds:again.at(-1).bounds}));
  await call('Browser.close');
`);
    }
    replace(".map(p=>{assert.ok(files[p],p);return js(files[p]);}).join('')", ".map(p=>{assert.ok(files[p],p);return js(files[p]);}).join('')+js(files['app/client/types/ManagedDisplay.js'])");
    if (mode === 'stock') {
        const marker = '\n// Recheck SSH after the tunnel opens:';
        const resource = fs.readFileSync(path.join(__dirname, 'resources/desktop-viewport.js'), 'utf8');
        assert.equal(resource.split(marker).length, 2, 'unique production connection-state decorator');
        replace("const viewport=fs.readFileSync(path.join(resources,'desktop-viewport.js'),'utf8');",
            "const viewport=fs.readFileSync(path.join(resources,'desktop-viewport.js'),'utf8').split(" + JSON.stringify(marker) + ")[0];");
    }
    replace("assert.ok(fs.existsSync(portFile),'debugging startup');", "assert.ok(fs.existsSync(portFile),'debugging startup');await sleep(100);");
    replace("{width:390,height:651,deviceScaleFactor:3,mobile:true});await call", "{width:375,height:703,deviceScaleFactor:3,mobile:true});await call");
    replace("await sleep(400);", `await sleep(250);
  await call('Emulation.setDeviceMetricsOverride',{width:375,height:812,deviceScaleFactor:3,mobile:true});
  await sleep(250);
  const before=await call('Runtime.evaluate',{expression:'reportFixture()',returnByValue:true});
  assert.equal(before.result.value.wire.length,0,'native tunnel must discard all pre-open size attempts');
  await call('Runtime.evaluate',{expression:'completeHandshake()'});
  await sleep(350);
  ${mode === 'late-protocol' ? "await call('Runtime.evaluate',{expression:\"root.$apply(function(){managed.protocol='ssh';})\"});await sleep(200);" : ''}
  const connected=await call('Runtime.evaluate',{expression:'reportFixture()',returnByValue:true});
  assert.ok(!connected.exceptionDetails,JSON.stringify(connected));
  const connectedReport=connected.result.value, final=connectedReport.trace.at(-1);
  assert.deepEqual(connectedReport.errors,[]);
  const initialConnect=connectedReport.trace.find(event=>event.event==='connect-call');
  assert.ok(initialConnect&&initialConnect.w>0&&initialConnect.h>0,'native initial dimensions were observed');
  assert.deepEqual(connectedReport.handshake,[initialConnect.w*3,initialConnect.h*3],
   'handshake captures the actual native pre-toolbar container, not an obsolete fixture height');
  assert.equal(connectedReport.handshake[0],1125);
  assert.deepEqual(final.main,[375,755],'final native container is already correct');
  const wireSizes=connectedReport.wire.filter(message=>message.startsWith('4.size,'));
  if (${JSON.stringify(mode)}==='stock' || ${JSON.stringify(mode)}==='vnc') {
    assert.deepEqual(wireSizes,[],'baseline/native VNC does not remeasure on connect');
    assert.deepEqual(final.remote,connectedReport.handshake);
    assert.ok(final.main[1]-final.bounds[1]>1,'baseline gap persists without a new layout event');
  } else {
    assert.deepEqual(wireSizes,['4.size,4.1125,4.2265;']);
    assert.deepEqual(final.remote,[1125,2265]);
    assert.deepEqual(final.bounds,[375,755],'actual native display fills the container');
  }
  console.log(JSON.stringify({case:${JSON.stringify(mode)},handshake:connectedReport.handshake,main:final.main,remote:final.remote,bounds:final.bounds,wireSizes:wireSizes}));
`);
    replace("for (const [scenario, name] of Object.entries(scenarios))", "for (const [scenario, name] of [['shell', 'native delayed-open SSH surface: ' + " + JSON.stringify(mode) + "]])");
    // The existing compatible-view assertions still run after a genuine home/reopen.
    const instance = new Module(base, module);
    instance.filename = base; instance.paths = Module._nodeModulePaths(path.dirname(base));
    instance._compile(source, base);
}
