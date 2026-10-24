'use strict';
// Lifecycle tests use the actual Guacamole request service/identifier generator.
// Native hash routing is tested here; real SSH/VNC persistence remains a runtime test.
const assert = require('node:assert/strict');
const {test} = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {spawnSync} = require('node:child_process');
const war = process.argv[2] || path.resolve(__dirname, '../../build/evidence/remote-upstream/guacamole-1.6.0.war');
const python = process.env.PYTHON || (process.platform === 'win32' ? 'py' : 'python3');
const args = process.platform === 'win32' && !process.env.PYTHON ? ['-3'] : [];
const extracted = spawnSync(python, [...args, '-c',
    'import zipfile,json,sys;z=zipfile.ZipFile(sys.argv[1]);print(json.dumps([z.read(p).decode() for p in ["app/navigation/types/ClientIdentifier.js","app/rest/services/connectionService.js","app/rest/types/Error.js","app/rest/services/requestService.js","app/storage/services/localStorageService.js","app/history/types/HistoryEntry.js","app/history/services/guacHistory.js"]]))', war], {encoding: 'utf8'});
assert.equal(extracted.status, 0, extracted.stderr);
const upstream = JSON.parse(extracted.stdout);
const source = fs.readFileSync(path.join(__dirname, 'resources/sessions.js'), 'utf8');
const invoke = (fn, services) => fn.at(-1)(...fn.slice(0, -1).map(name => services[name]));
const flush = () => new Promise(resolve => setImmediate(resolve));
const item = protocol => ({dataSource: 'default', name: protocol === 'vnc' ? 'Desktop' : 'Shell', protocol});

function fixture(existing = new Map()) {
    const definitions = {}, directives = {}, providers = {}, events = [], requests = [], delayed = [], hashChanges = [];
    const delayedGets = [], delayedDeletes = [], stored = new Map(), storageWrites = [];
    const module = {factory(name, fn) { definitions[name] = fn; return this; }, directive(name, fn) { directives[name] = fn; return this; },
        provider(name, fn) { providers[name] = fn; return this; }, run() { return this; }, config() { return this; }};
    const context = {angular: {module: () => module}};
    for (const code of [...upstream, source]) vm.runInNewContext(code, context);
    let count = existing.size, offline = false, failDelete = false, holdGets = false, holdDeletes = false;
    const document = {hidden: false, events: {}, addEventListener(name, fn) { this.events[name] = fn; }};
    let address = new URL('https://pi4/remote/#/');
    const window = {location: {
        get href() { return address.href; },
        set href(value) { assert.fail('same-document navigation must not assign location.href'); },
        get hash() { return address.hash; },
        set hash(value) { address.hash = value; hashChanges.push(address.hash); events.push('hash'); }
    }, events: {}, open() { assert.fail('no popup is allowed'); },
        btoa: value => Buffer.from(value, 'binary').toString('base64'),
        addEventListener(name, fn) { this.events[name] = fn; }
    };
    const localStorage = {getItem: key => stored.get(key) || null,
        setItem(key, value) { storageWrites.push(key); stored.set(key, value); },
        removeItem(key) { storageWrites.push(key); stored.delete(key); }};
    context.window = window; context.localStorage = window.localStorage = localStorage;
    const storageProvider = {};
    providers.localStorageService.at(-1).call(storageProvider);
    const storage = invoke(storageProvider.$get, {$injector: {}});
    const RestError = invoke(definitions.Error, {});
    const nativeRequest = invoke(definitions.requestService, {$injector: {get: name => ({
        $http: request => Promise.reject({status: 404, data: request.error}), $log: {}, $rootScope: {}, Error: RestError
    }[name])}});
    const history = invoke(definitions.guacHistory, {$injector: {get: name => ({
        HistoryEntry: invoke(definitions.HistoryEntry, {}), localStorageService: storage,
        preferenceService: {preferences: {numberOfRecentConnections: 10}}
    }[name])}});
    const authentication = {request(request) {
        events.push(request.method); requests.push(request);
        if (request.method === 'GET') {
            const snapshot = Object.fromEntries([...existing].map(([id, session]) => [id, {...session}]));
            if (offline) return Promise.reject(new Error('offline'));
            return holdGets ? new Promise((resolve, reject) => delayedGets.push({resolve: () => resolve(snapshot), reject}))
                : Promise.resolve(snapshot);
        }
        if (request.method === 'POST') return new Promise((resolve, reject) => delayed.push({resolve() {
            let session = request.data.protocol === 'vnc' && [...existing.values()].find(s => s.protocol === 'vnc');
            if (!session) {
                const identifier = (request.data.protocol === 'vnc' ? 'desktop-' : 'shell-') + (++count).toString(16).padStart(32, '0');
                session = {identifier, name: request.data.name + ' ' + count, protocol: request.data.protocol}; existing.set(identifier, session);
            }
            resolve({...session});
        }, reject}));
        if (request.method === 'DELETE') {
            const remove = () => {
                if (failDelete) return Promise.reject(new RestError(typeof failDelete === 'object' ? failDelete : {}));
                if (!existing.delete(request.url.split('/').at(-1)))
                    return nativeRequest({error: {type: 'NOT_FOUND'}});
                return Promise.resolve();
            };
            return holdDeletes ? new Promise((resolve, reject) => delayedDeletes.push({resolve: () => remove().then(resolve, reject), reject})) : remove();
        }
        throw new Error('Unexpected method ' + request.method);
    }};
    const cache = {connections: {removeAll() {}}, users: {removeAll() {}}};
    const ClientIdentifier = invoke(definitions.ClientIdentifier, {$injector: {get: name => ({$window: window, authenticationService: authentication}[name])}});
    const nativeConnections = invoke(definitions.connectionService, {$injector: {get: name => ({authenticationService: authentication, cacheService: cache}[name])}});
    const timers = new Set();
    const interval = fn => { timers.add(fn); return fn; }; interval.cancel = fn => timers.delete(fn);
    const service = invoke(definitions.pi4Sessions, {$window: window, $document: [document], $interval: interval,
        $rootScope: {$evalAsync: callback => callback()}, localStorageService: storage,
        authenticationService: authentication, connectionService: nativeConnections, ClientIdentifier});
    return {service, window, hashChanges, document, events, requests, delayed, delayedGets, delayedDeletes, existing, timers, directives,
        storage, stored, storageWrites, history, ClientIdentifier, RestError,
        offline(value) { offline = value; }, failDelete(value) { failDelete = value; },
        holdGets(value) { holdGets = value; }, holdDeletes(value) { holdDeletes = value; }};
}

test('new shells POST once each, then use distinct native hashes without reload, popup or supplied credentials', async () => {
    const f = fixture(), state = f.service.watch('default'); await flush();
    f.events.length = 0;
    const first = f.service.create(item('ssh'));
    assert.deepEqual(f.events, ['POST']);
    assert.equal(f.window.location.hash, '#/');
    const body = f.requests.at(-1).data;
    assert.deepEqual(Object.keys(body.parameters), []); assert.equal(body.password, undefined);
    f.delayed.shift().resolve(); await first; await flush();
    const firstHash = f.window.location.hash;
    assert.equal(firstHash, f.service.url('default', state.sessions[0]));
    f.window.location.hash = '#/';
    const second = f.service.create(item('ssh')); f.delayed.shift().resolve(); await second; await flush();
    assert.equal(state.sessions.length, 2);
    assert.notEqual(firstHash, f.window.location.hash);
    assert.equal(f.window.location.hash, f.service.url('default', state.sessions[1]));
    assert.equal(f.requests.filter(r => r.method === 'POST').length, 2);
    assert.equal(f.requests.filter(r => r.method === 'DELETE').length, 0);
});

test('known Desktop reuses its server incarnation without POST; Home and a new overview retain it', async () => {
    const desktop = {identifier:'desktop-' + 'a'.repeat(32), protocol:'vnc', name:'Desktop'};
    const f = fixture(new Map([[desktop.identifier, desktop]])), state = f.service.watch('default'); await flush();
    f.service.create(item('vnc'));
    const hash = f.window.location.hash;
    assert.equal(hash, f.service.url('default', desktop));
    f.window.location.hash = '#/'; f.service.create(item('vnc'));
    assert.equal(f.window.location.hash, hash);
    assert.equal(f.requests.filter(r => r.method === 'POST').length, 0);
    assert.equal(f.requests.filter(r => r.method === 'DELETE').length, 0);
    assert.equal(state.sessions[0].identifier, desktop.identifier);
    const fresh = fixture(f.existing), recovered = fresh.service.watch('default'); await flush();
    assert.equal(recovered.sessions[0].identifier, desktop.identifier);
});

test('first Desktop is created once; subsequent main-button navigation uses the returned active ID', async () => {
    const f = fixture(), state = f.service.watch('default'); await flush();
    const creating = f.service.create(item('vnc'));
    assert.equal(f.window.location.hash, '#/');
    f.delayed.shift().resolve(); await creating; await flush();
    const id = state.sessions[0].identifier, hash = f.window.location.hash;
    f.window.location.hash = '#/'; f.service.create(item('vnc'));
    assert.equal(f.window.location.hash, hash); assert.equal(state.sessions[0].identifier, id);
    assert.equal(f.requests.filter(r => r.method === 'POST').length, 1);
});

test('in-flight creation is shared across both launchers for the same source; retry after completion is independent', async () => {
    const f = fixture(), state = f.service.watch('default'); await flush();
    const pending = f.service.create(item('ssh'));
    assert.equal(f.service.create(item('ssh')), pending);
    assert.equal(f.service.create(item('vnc')), pending);
    assert.equal(state.creating, pending);
    assert.equal(f.delayed.length, 1); assert.equal(f.hashChanges.length, 0);
    f.delayed.shift().resolve(); await pending; await flush();
    assert.equal(state.creating, null); assert.equal(state.sessions.length, 1);
    f.window.location.hash = '#/';
    const again = f.service.create(item('ssh'));
    assert.notEqual(again, pending); assert.equal(f.delayed.length, 1);
    f.delayed.shift().resolve(); await again; await flush();
    assert.equal(state.sessions.length, 2);
});

test('creation locks are per source, not shared between unrelated source directories', async () => {
    const f = fixture();
    const first = f.service.create(item('ssh'));
    const second = f.service.create({...item('ssh'), dataSource:'other-source'});
    assert.notEqual(first,second); assert.equal(f.delayed.length,2);
    f.delayed.shift().reject(new Error('first')); f.delayed.shift().reject(new Error('second'));
    await Promise.all([first,second]);
    assert.equal(f.hashChanges.length,0);
});

test('failed creation does not navigate or delete; releases lock and a successful retry clears error', async () => {
    const desktop = {identifier:'desktop-' + 'a'.repeat(32), protocol:'vnc', name:'Desktop'};
    const f = fixture(new Map([[desktop.identifier, desktop]])), state = f.service.watch('default'); await flush();
    const failed = f.service.create(item('ssh'));
    f.delayed.shift().reject(new Error('failed')); await failed; await flush();
    assert.equal(f.window.location.hash,'#/'); assert.equal(f.hashChanges.length,0);
    assert.equal(state.creating,null); assert.equal(state.error,'PI4.SESSION_CREATE_FAILED');
    assert.equal(state.sessions.length,1);
    const retry = f.service.create(item('ssh')); f.delayed.shift().resolve(); await retry; await flush();
    assert.equal(state.error,null); assert.equal(state.sessions.length,2);
    assert.match(f.window.location.hash,/^#\/client\//);
    assert.equal(f.requests.filter(r=>r.method==='DELETE').length,0);
});

test('only explicit X sends DELETE; shell exit and stale preview IDs never create replacements', async () => {
    const f = fixture(), state = f.service.watch('default'); await flush();
    for (let i=0;i<2;i++) { const pending=f.service.create(item('ssh')); f.delayed.shift().resolve(); await pending; await flush(); }
    const ended=state.sessions[0], remaining=state.sessions[1], stale=f.service.url('default',ended);
    await f.service.stop('default',ended); await flush();
    assert.equal(state.sessions.length,1); assert.equal(state.sessions[0].identifier,remaining.identifier);
    const posts=f.requests.filter(r=>r.method==='POST').length;
    f.window.location.hash=stale;
    assert.equal(f.service.url('default',ended),stale);
    assert.equal(f.requests.filter(r=>r.method==='POST').length,posts,'stale native route cannot create');
    assert.equal(f.requests.filter(r=>r.method==='DELETE').length,1);
    f.existing.delete(remaining.identifier); await f.service.refresh('default');
    assert.equal(state.sessions.length,0,'tmux exit is authoritative');
});

test('preview links use native hash navigation without target, custom click handler, or session API call', async () => {
    const f=fixture(), directive=invoke(f.directives.pi4ActiveSessions,{pi4Sessions:f.service});
    const scope={item:item('ssh'),$on(){}}; directive.link(scope); await flush();
    const anchor=directive.template.match(/<a\s[^>]+>/)[0];
    assert.match(anchor,/ng-href="\{\{sessionUrl\(session\)\}\}"/);
    assert.doesNotMatch(anchor,/target=|ng-click|ng-keydown|noopener|noreferrer/);
    assert.equal(scope.open,undefined); assert.equal(scope.sessionTarget,undefined); assert.equal(f.service.target,undefined);
    const hashes=[];
    for (const protocol of ['ssh','ssh','vnc']) {
        const pending=f.service.create(item(protocol)); f.delayed.shift().resolve(); await pending; await flush();
        const session=scope.state.sessions.at(-1), requests=f.requests.length;
        const hash=scope.sessionUrl(session);
        assert.equal(hash,f.window.location.hash); assert.equal(f.requests.length,requests);
        assert.notEqual(f.service.url('other-source',session),hash);
        hashes.push(hash);
    }
    assert.equal(new Set(hashes).size,3,'two shells and the Desktop retain independent native identifiers');
    f.service.unwatch('default');
});

test('inventory failures retain existing sessions and recover; failed X leaves the session available', async () => {
    const f=fixture(),state=f.service.watch('default'); await flush();
    const pending=f.service.create(item('ssh')); f.delayed.shift().resolve(); await pending; await flush();
    f.offline(true); await f.service.refresh('default');
    assert.equal(state.sessions.length,1); assert.equal(state.error,'PI4.SESSIONS_UNAVAILABLE');
    f.offline(false); await f.service.refresh('default'); assert.equal(state.error,null);
    f.failDelete(true); await f.service.stop('default',state.sessions[0]); await flush();
    assert.equal(state.sessions.length,1); assert.equal(state.error,'PI4.SESSION_STOP_FAILED');
});

test('leaving Home stops only its bounded polling, never the server session', async () => {
    const f=fixture(),state=f.service.watch('default'); f.service.watch('default'); await flush();
    assert.equal(f.timers.size,1);
    const pending=f.service.create(item('ssh')); f.delayed.shift().resolve(); await pending; await flush();
    const before=f.requests.length; f.document.hidden=true; [...f.timers].forEach(fn=>fn()); await flush();
    assert.equal(f.requests.length,before);
    f.service.unwatch('default'); assert.equal(f.timers.size,1);
    f.service.unwatch('default'); assert.equal(f.timers.size,0);
    assert.equal(state.sessions.length,1); assert.equal(f.requests.filter(r=>r.method==='DELETE').length,0);
});

for (const protocol of ['ssh', 'vnc']) test(`${protocol}: repeated X stays locked across polling and stale GET cannot restore deleted row`, async () => {
    const entry = {identifier: (protocol === 'ssh' ? 'shell-' : 'desktop-') + 'a'.repeat(32), protocol, name: 'Own test'};
    const f = fixture(new Map([[entry.identifier, entry]]));
    const state = f.service.watch('default'); await flush();
    const original = state.sessions[0];
    f.holdDeletes(true);
    const deleting = f.service.stop('default', original);
    assert.equal(state.stopping[entry.identifier], true, 'first click synchronously disables X');
    f.service.stop('default', original);
    await f.service.refresh('default');
    assert.notEqual(state.sessions[0], original, 'native inventory supplies a new row object');
    f.service.stop('default', state.sessions[0]);
    assert.equal(state.stopping[entry.identifier], true, 'new row is still disabled');
    assert.equal(f.requests.filter(r => r.method === 'DELETE').length, 1);

    f.holdGets(true);
    const stalePoll = f.service.refresh('default');
    f.delayedDeletes.shift().resolve(); await deleting;
    assert.equal(state.sessions.length, 0, 'confirmed deletion removes row before another poll completes');
    f.service.stop('default', original);
    assert.equal(f.requests.filter(r => r.method === 'DELETE').length, 1, 'removed row cannot be deleted again');
    f.holdGets(false); f.delayedGets.shift().resolve(); await stalePoll;
    assert.equal(state.sessions.length, 0, 'stale GET containing deleted ID was ignored');
    assert.equal(state.error, null);
    assert.equal(state.busy, false);
    const directive = invoke(f.directives.pi4ActiveSessions, {pi4Sessions: f.service});
    assert.match(directive.template, /ng-disabled="state\.stopping\[session\.identifier\]"/);
});

test('native NOT_FOUND means already ended; permission, transport and server errors remain failures with retry', async () => {
    const entry = {identifier: 'shell-' + 'b'.repeat(32), protocol: 'ssh', name: 'Own test'};
    const f = fixture(new Map([[entry.identifier, entry]]));
    const state = f.service.watch('default'); await flush();
    for (const failure of [{type: 'PERMISSION_DENIED'}, {type: 'INTERNAL_ERROR'}, {type: 'STREAM_ERROR', statusCode: 404}]) {
        f.failDelete(failure);
        await f.service.stop('default', state.sessions[0]); await flush();
        assert.equal(state.error, 'PI4.SESSION_STOP_FAILED');
        assert.equal(state.sessions.length, 1);
        assert.equal(state.stopping[entry.identifier], undefined, 'a real failure permits retry');
    }
    f.failDelete(false);
    f.existing.delete(entry.identifier); // Another tab / Shell exit won the race.
    await f.service.stop('default', state.sessions[0]); await flush();
    assert.equal(state.sessions.length, 0);
    assert.equal(state.error, null, 'real native requestService/REST Error NOT_FOUND is idempotent');
});

test('active previews reuse exact native history serialization and source-specific IDs without modifying history', async () => {
    const shell = {identifier: 'shell-' + 'c'.repeat(32), protocol: 'ssh', name: 'Shell 1'};
    const desktop = {identifier: 'desktop-' + 'd'.repeat(32), protocol: 'vnc', name: 'Desktop'};
    const f = fixture(new Map([[shell.identifier, shell], [desktop.identifier, desktop]]));
    const id = (source, identifier) => f.ClientIdentifier.toString({dataSource: source, type: f.ClientIdentifier.Types.CONNECTION, id: identifier});
    const png1 = 'data:image/png;base64,AQID', png2 = 'data:image/png;base64,BAUG';
    f.history.updateThumbnail(id('default', shell.identifier), png1);
    f.history.updateThumbnail(id('other-source', desktop.identifier), png2);
    f.history.updateThumbnail(id('default', 'shell-' + 'e'.repeat(32)), png2);
    assert.ok(f.stored.has('GUAC_HISTORY'), 'upstream storage key has no prefix');
    const serialized = JSON.parse(f.stored.get('GUAC_HISTORY'));
    assert.deepEqual(Object.keys(serialized[0]).sort(), ['id', 'thumbnail'], 'actual native HistoryEntry shape');
    f.storageWrites.length = 0;
    const state = f.service.watch('default'); await flush();
    assert.equal(state.sessions.length, 2, 'history cannot add a non-running session');
    assert.equal(state.sessions[0].thumbnail, png1);
    assert.equal(state.sessions[1].thumbnail, null, 'another datasource cannot supply a preview');

    f.stored.set('GUAC_HISTORY', JSON.stringify([{id: id('default', shell.identifier), thumbnail: png2}]));
    const requests = f.requests.length;
    f.window.events.storage({key: 'GUAC_HISTORY'});
    assert.equal(state.sessions[0].thumbnail, png2, 'other-tab storage event updates active preview');
    assert.equal(f.requests.length, requests, 'thumbnail event needs no API call or new tunnel');
    assert.equal(f.timers.size, 1, 'existing inventory timer only');
    assert.deepEqual(f.storageWrites, [], 'preview does not rewrite native history');

    const directive = invoke(f.directives.pi4ActiveSessions, {pi4Sessions: f.service});
    assert.match(directive.template, /<a[^>]*aria-label="\{\{item\.name\}\}"[^>]*>[\s\S]*<img[^>]*ng-if="session\.thumbnail"[^>]*ng-src="\{\{session\.thumbnail\}\}"[^>]*>[\s\S]*<\/a><button/,
        'preview is inside its native hash link; X stays a separate button');
    assert.doesNotMatch(directive.template, /<h3|PI4\.ACTIVE_SESSIONS|\{\{session\.name\}\}/, 'no repeated heading or numbered session caption');
    assert.match(directive.template, /class="pi4-session-placeholder" ng-if="!session\.thumbnail" ng-class="session\.protocol" aria-hidden="true"/,
        'a session without a snapshot still has a protocol icon');
    assert.match(directive.template, /aria-label="\{\{'PI4\.STOP_SESSION' \| translate\}\}: \{\{item\.name\}\}"/,
        'close control names its category without exposing internal session numbers');
});

test('preview refresh follows existing visible polling/focus, tolerates absent/corrupt storage and rejects external image URLs', async () => {
    const entry = {identifier: 'shell-' + 'f'.repeat(32), protocol: 'ssh', name: 'Shell 1'};
    const f = fixture(new Map([[entry.identifier, entry]]));
    const id = f.ClientIdentifier.toString({dataSource: 'default', type: f.ClientIdentifier.Types.CONNECTION, id: entry.identifier});
    const png = 'data:image/png;base64,AQID';
    const state = f.service.watch('default'); await flush();
    assert.equal(state.sessions[0].thumbnail, null);
    f.stored.set('GUAC_HISTORY', JSON.stringify([{id, thumbnail: png}]));
    f.document.hidden = true; f.window.events.storage({key: 'GUAC_HISTORY'});
    assert.equal(state.sessions[0].thumbnail, null);
    f.document.hidden = false; f.window.events.focus(); await flush();
    assert.equal(state.sessions[0].thumbnail, png);
    for (const value of ['not JSON', '{}', JSON.stringify([{id, thumbnail: 'https://other.test/tracker.png'}]), '[]']) {
        f.stored.set('GUAC_HISTORY', value);
        [...f.timers].forEach(fn => fn()); await flush();
        assert.equal(state.sessions[0].thumbnail, null);
        assert.equal(state.error, null, 'unavailable preview must not break session control');
    }
    f.stored.set('GUAC_HISTORY', JSON.stringify([{id, thumbnail: png}]));
    f.window.events.storage({key: 'some-other-key'});
    assert.equal(state.sessions[0].thumbnail, null);
    f.window.events.storage({key: null});
    assert.equal(state.sessions[0].thumbnail, png, 'storage clear/update reconciles from the native store');
    assert.equal(f.timers.size, 1);
    f.service.unwatch('default');
    assert.equal(f.timers.size, 0);
});
