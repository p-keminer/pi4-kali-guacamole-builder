'use strict';

// Native frame ordering/history tests, not a browser screenshot acceptance.
const assert = require('node:assert/strict');
const {test} = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {spawnSync} = require('node:child_process');
const {createHash} = require('node:crypto');
const war = process.argv[2] || path.resolve(__dirname, '../../build/evidence/remote-upstream/guacamole-1.6.0.war');
assert.equal(createHash('sha256').update(fs.readFileSync(war)).digest('hex'),
    'b41ceb1e2df010b54db563e0b00edb8d5fe9f073c6168462e4c978df0fc6e716');
const python = process.env.PYTHON || (process.platform === 'win32' ? 'py' : 'python3');
const args = process.platform === 'win32' && !process.env.PYTHON ? ['-3'] : [];
const extracted = spawnSync(python, [...args, '-c',
    'import zipfile,json,sys;z=zipfile.ZipFile(sys.argv[1]);print(json.dumps([z.read(p).decode() for p in ["app/history/types/HistoryEntry.js","app/history/services/guacHistory.js","app/client/types/ManagedClientThumbnail.js","app/client/types/ManagedClient.js","guacamole-common-js/modules/Display.js"]]))', war], {encoding: 'utf8'});
assert.equal(extracted.status, 0, extracted.stderr);
const upstream = JSON.parse(extracted.stdout);
const source = fs.readFileSync(path.join(__dirname, 'resources/sessions.js'), 'utf8');
const invoke = (definition, services) => definition.at(-1)(...definition.slice(0, -1).map(name => services[name]));
const tick = () => new Promise(resolve => setImmediate(resolve));

function fixture(shared = new Map()) {
    const definitions = {}, decorators = {}, configs = [], runs = [], captures = [], decoded = [], clients = {};
    const module = {factory(name, definition) { definitions[name] = definition; return this; },
        directive() { return this; }, config(fn) { configs.push(fn); return this; }, run(fn) { runs.push(fn); return this; }};
    const document = {hidden: false, events: {}, addEventListener(name, fn) { this.events[name] = fn; },
        createElement(tag) {
            const node = {style: {}, appendChild() {}};
            if (tag === 'canvas') {
                node.getContext = () => ({drawImage(canvas) { node.image = canvas.image; captures.push(canvas.image); }});
                node.toDataURL = () => 'data:image/png;base64,' + Buffer.from(node.image).toString('base64');
            }
            return node;
        }};
    const window = {events: {}, addEventListener(name, fn) { this.events[name] = fn; },
        createImageBitmap: image => new Promise(resolve => decoded.push(() => resolve(image)))};
    const context = {angular: {module: () => module}, document, window, Guacamole: {Layer: {SRC: 1}}};
    for (const code of [...upstream, source]) vm.runInNewContext(code, context);
    // Rendering surfaces are stubs; the task/frame queues below are native.
    context.Guacamole.Display.VisibleLayer = function () {
        this.getElement = () => document.createElement('div'); this.setChannelMask = () => {};
        this.resize = () => {}; this.drawImage = (x, y, image) => { this.image = image; };
    };
    configs.forEach(fn => invoke(fn, {$provide: {decorator(name, definition) { decorators[name] = definition; }}}));
    const storage = {getItem: key => shared.has(key) ? JSON.parse(shared.get(key)) : null,
        setItem: (key, value) => shared.set(key, JSON.stringify(value))};
    const services = {localStorageService: storage,
        HistoryEntry: invoke(definitions.HistoryEntry, {}),
        ManagedClientThumbnail: invoke(definitions.ManagedClientThumbnail, {}),
        preferenceService: {preferences: {numberOfRecentConnections: 10}}, $document: [document], $window: window};
    services.guacHistory = invoke(definitions.guacHistory, {$injector: {get: name => services[name]}});
    services.guacHistory = invoke(decorators.guacHistory, {$delegate: services.guacHistory, localStorageService: storage});
    const rootScope = {$$phase: false, $apply(callback) { assert.equal(this.$$phase, false); this.$$phase = true; try { callback(); } finally { this.$$phase = false; } }};
    const native = invoke(definitions.ManagedClient, {$rootScope: rootScope, $injector: {get: name => services[name]}});
    const ManagedClient = invoke(decorators.ManagedClient, {$delegate: native, $rootScope: rootScope});
    invoke(runs.at(-1), {$window: window, $document: [document], ManagedClient,
        guacClientManager: {getManagedClients: () => clients}});
    const makeClient = (id = 'desktop') => {
        const display = new context.Guacamole.Display(), layer = display.getDefaultLayer();
        display.resize(layer, 1200, 900); display.flush();
        display.flatten = () => ({width: display.getWidth(), height: display.getHeight(), image: layer.image || 'empty'});
        const client = {id, client: {getDisplay: () => display}, clientState: {connectionState: 'CONNECTED'}, requiredParameters: null};
        clients[id] = client;
        return {client, display, draw(image) { display.drawBlob(layer, 0, 0, image); display.flush(); }};
    };
    return {ManagedClient, history: services.guacHistory, storage, shared, captures, decoded, document, window, makeClient};
}

test('native thumbnail waits for asynchronously decoded frame and keeps the native size/PNG/history path', async () => {
    const f = fixture(), c = f.makeClient();
    c.draw('ready desktop');
    f.ManagedClient.updateThumbnail(c.client);
    assert.deepEqual(f.captures, [], 'no early empty image is stored');
    f.decoded.shift()(); await tick();
    assert.deepEqual(f.captures, ['ready desktop']);
    assert.equal(c.client.thumbnail.canvas.width, 320); assert.equal(c.client.thumbnail.canvas.height, 240);
    assert.equal(f.history.recentConnections[0].id, 'desktop');
    assert.equal(f.history.recentConnections[0].thumbnail, 'data:image/png;base64,cmVhZHkgZGVza3RvcA==');
});

test('queued later frame plus tab hide coalesces without reentrant flush and retains the latest frame', async () => {
    const f = fixture(), c = f.makeClient();
    c.draw('frame one'); f.ManagedClient.updateThumbnail(c.client);
    c.draw('frame two');
    f.document.hidden = true;
    f.document.events.visibilitychange(); f.window.events.pagehide();
    assert.equal(f.decoded.length, 2);
    f.decoded.shift()(); await tick();
    assert.deepEqual(f.captures, ['frame one'], 'blocked later frame does not reenter the native first frame');
    f.decoded.shift()(); await tick();
    assert.deepEqual(f.captures, ['frame one', 'frame two']);
    assert.equal(f.history.recentConnections.length, 1);
    assert.equal(f.history.recentConnections[0].thumbnail, 'data:image/png;base64,ZnJhbWUgdHdv');
});

test('visibility hide captures existing clients only, visibility show and credential entry capture nothing', async () => {
    const f = fixture(), c = f.makeClient();
    c.draw('last frame'); f.decoded.shift()(); await tick();
    f.document.events.visibilitychange(); await tick(); assert.deepEqual(f.captures, []);
    c.client.requiredParameters = {password: null}; f.document.hidden = true;
    f.document.events.visibilitychange(); await tick(); assert.deepEqual(f.captures, []);
    c.client.requiredParameters = null; f.document.events.visibilitychange(); await tick();
    assert.deepEqual(f.captures, ['last frame']);
    c.client.clientState.connectionState = 'DISCONNECTED'; f.window.events.pagehide(); await tick();
    assert.deepEqual(f.captures, ['last frame']);
});

test('separate native histories retain newer images from other tabs and do not resurrect a cleared history', () => {
    const shared = new Map(), a = fixture(shared), b = fixture(shared);
    a.history.updateThumbnail('desktop', 'image A');
    b.history.updateThumbnail('shell', 'image B');
    a.history.updateThumbnail('desktop', 'image C');
    const stored = a.storage.getItem('GUAC_HISTORY');
    assert.deepEqual(stored.map(entry => [entry.id, entry.thumbnail]), [['desktop', 'image C'], ['shell', 'image B']]);
    shared.delete('GUAC_HISTORY');
    b.history.updateThumbnail('shell', 'image D');
    assert.deepEqual(a.storage.getItem('GUAC_HISTORY').map(entry => entry.id), ['shell']);
});
