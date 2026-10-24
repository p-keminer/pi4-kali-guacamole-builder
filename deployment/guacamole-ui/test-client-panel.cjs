'use strict';

const assert = require('node:assert/strict');
const {test} = require('node:test');
const fs = require('node:fs'), path = require('node:path'), os = require('node:os'), vm = require('node:vm');
const {spawnSync} = require('node:child_process');
const {createHash} = require('node:crypto');
const resources = path.join(__dirname, 'resources');
const war = path.resolve(__dirname, '../../build/evidence/remote-upstream/guacamole-1.6.0.war');
assert.equal(createHash('sha256').update(fs.readFileSync(war)).digest('hex'),
    'b41ceb1e2df010b54db563e0b00edb8d5fe9f073c6168462e4c978df0fc6e716');
const python = process.env.PYTHON || (process.platform === 'win32' ? 'py' : 'python3');
const extracted = spawnSync(python, [...(process.platform === 'win32' && !process.env.PYTHON ? ['-3'] : []), '-c',
    'import sys,zipfile,json;z=zipfile.ZipFile(sys.argv[1]);print(json.dumps([z.read(p).decode() for p in ["index.html","app/client/templates/guacClientPanel.html","app/index/styles/other-connections.css","angular.min.js"]]))', war], {encoding:'utf8'});
assert.equal(extracted.status, 0, extracted.stderr || extracted.error?.message);
const [index, nativePanel, nativeCss, angular] = JSON.parse(extracted.stdout);
const nativeHost = index.match(/<div id="other-connections">[\s\S]*?<\/div>/)?.[0];
assert.ok(nativeHost, 'pinned native panel host');
const directives = {};
const moduleStub = {directive(name, fn) { directives[name] = fn; return this; },
    factory() { return this; }, run() { return this; }, config() { return this; }};
vm.runInNewContext(fs.readFileSync(path.join(resources, 'sessions.js'), 'utf8'),
    {angular:{module:() => moduleStub}});
const ownTemplate = directives.pi4ActiveSessions.at(-1)({}).template;
const browser = [process.env.PI4_TEST_BROWSER, 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    '/usr/bin/chromium', '/usr/bin/google-chrome'].find(file => file && fs.existsSync(file));

test('native corner panel stays mounted but invisible while both home previews and their stop buttons remain usable',
    {skip: !browser}, () => {
    const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'pi4-client-panel-check-'));
    const script = source => '<script>' + source.replace(/<\/script/gi, '<\\/script') + '</script>';
    const html = '<!doctype html><meta charset="utf-8"><style>' + nativeCss
        + fs.readFileSync(path.join(resources, 'pi4.css'), 'utf8')
        + fs.readFileSync(path.join(resources, 'sessions.css'), 'utf8') + '</style>'
        + nativeHost.replace(/<guac-client-panel[^>]*><\/guac-client-panel>/, nativePanel)
        + '<div class="home-view"><div ng-repeat="item in items">' + ownTemplate + '</div></div>'
        + script(angular) + script(`
angular.module('fixture', []).filter('translate',function(){return function(x){return x;};})
.run(['$rootScope',function(s){
 s.clientGroups=[{attached:false,lastUsed:1}]; s.hidden=false;
 s.hasClientGroups=function(){return true;};s.panelHidden=function(){return s.hidden;};
 s.hasStatusUpdate=function(){return true;};s.getIdentifier=function(){return 'native';};
 s.getTitle=function(){return 'Native';};s.disconnect=function(){throw Error('native disconnect invoked');};
 s.items=[{name:'Desktop',protocol:'vnc'},{name:'Shell',protocol:'ssh'}];
 s.state={sessions:s.items.map(function(item){return {identifier:item.protocol,protocol:item.protocol,
 thumbnail:'data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7'};}),stopping:{}};
 s.sessionUrl=function(session){return '#/client/'+session.identifier;};
 s.sessionTarget=function(session){return 'fixture-'+session.identifier;};
 s.stopped=[];s.stop=function(session){s.stopped.push(session.identifier);};
}]);
var injector=angular.bootstrap(document,['fixture']),root=injector.get('$rootScope');
var out=document.createElement('pre');out.id='result';document.body.appendChild(out);
try {
 var check=function(ok,reason){if(!ok)throw Error(reason);};
 var host=document.getElementById('other-connections'),panel=host.querySelector('.client-panel');
 check(panel&&panel.querySelector('guac-tiled-thumbnails'),'native thumbnail element remains mounted');
 for(var hidden of [false,true]) {
  root.hidden=hidden;root.$digest();
  check(getComputedStyle(host).display==='none','native corner host is hidden');
  check(!panel.getClientRects().length&&!panel.querySelector('.close-other-connection').getClientRects().length,'native panel/close cannot occupy or receive pointer space');
 }
 for(var width of [390,1024]) {
  document.querySelector('.home-view').style.width=width+'px';
  var previews=document.querySelectorAll('.home-view .pi4-session-preview');
  check(previews.length===2,'both product previews present');
  for(var preview of previews)check(preview.getBoundingClientRect().width>0&&preview.getBoundingClientRect().height===128,'home preview remains visible');
 }
 var buttons=document.querySelectorAll('.home-view .pi4-session-row button');
 check(buttons.length===2,'both product stop buttons remain');buttons[0].click();buttons[1].click();
 check(root.stopped.join(',')==='vnc,ssh','home stop handlers still target their own sessions');
 out.textContent=JSON.stringify({passed:true,nativeMounted:true,ownPreviews:2,ownStopActions:root.stopped});
}catch(error){out.textContent=JSON.stringify({passed:false,error:error.stack});}
`);
    try {
        const file = path.join(directory,'panel.html');fs.writeFileSync(file,html);
        const result = spawnSync(browser,['--headless=new','--disable-gpu','--no-sandbox','--disable-extensions',
            '--no-first-run','--no-default-browser-check','--user-data-dir='+path.join(directory,'profile'),
            '--virtual-time-budget=1200','--dump-dom',require('node:url').pathToFileURL(file).href],
            {encoding:'utf8',timeout:25000,maxBuffer:4*1024*1024,windowsHide:true});
        assert.equal(result.status,0,result.stderr||result.error?.message);
        const match=result.stdout.match(/<pre id="result">([\s\S]*?)<\/pre>/);
        assert.ok(match,'browser returned no DOM result');
        const report=JSON.parse(match[1].replace(/&quot;/g,'"').replace(/&lt;/g,'<').replace(/&gt;/g,'>').replace(/&amp;/g,'&'));
        assert.equal(report.passed,true,JSON.stringify(report));
    } finally {
        assert.equal(path.dirname(path.resolve(directory)),path.resolve(os.tmpdir()));
        assert.ok(path.basename(directory).startsWith('pi4-client-panel-check-'));
        fs.rmSync(directory,{recursive:true,force:true,maxRetries:5,retryDelay:100});
    }
});
