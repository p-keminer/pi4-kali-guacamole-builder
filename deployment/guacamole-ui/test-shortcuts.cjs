'use strict';

// Native editor + scoped actions only; this does not certify iOS clipboard permissions.
const assert = require('node:assert/strict');
const {test} = require('node:test');
const fs = require('node:fs'), path = require('node:path'), vm = require('node:vm');
const {spawnSync} = require('node:child_process');
const {createHash} = require('node:crypto');
const resources = path.join(__dirname, 'resources');
const war = process.argv[2] || path.resolve(__dirname, '../../build/evidence/remote-upstream/guacamole-1.6.0.war');
assert.equal(createHash('sha256').update(fs.readFileSync(war)).digest('hex'), 'b41ceb1e2df010b54db563e0b00edb8d5fe9f073c6168462e4c978df0fc6e716');
const python = process.env.PYTHON || (process.platform === 'win32' ? 'py' : 'python3');
const extraction = spawnSync(python, [...(process.platform === 'win32' && !process.env.PYTHON ? ['-3'] : []), '-c',
    'import sys,zipfile,json; z=zipfile.ZipFile(sys.argv[1]); print(json.dumps([z.read(p).decode() for p in ["app/clipboard/directives/guacClipboard.js","app/clipboard/templates/guacClipboard.html","jquery.min.js","app/textInput/templates/guacTextInput.html","app/textInput/directives/guacTextInput.js","app/textInput/styles/textInput.css","app/client/controllers/clientController.js","angular.min.js","lodash.min.js","app/client/types/ManagedClientGroup.js","app/client/services/guacClientManager.js","app/client/templates/client.html","app/client/styles/client.css","app/notification/styles/modal.css","app/client/styles/notification.css","app/client/templates/guacClientNotification.html","app/client/templates/guacTiledClients.html","app/client/styles/tiled-client-grid.css"]]))', war], {encoding: 'utf8'});
assert.equal(extraction.status, 0, extraction.stderr || extraction.error?.message);
const [nativeEditor, nativeTemplate, jquery, nativeTextInput, nativeTextInputSource, nativeTextInputCss, nativeClientController, nativeAngular,
    nativeLodash, nativeClientGroup, nativeClientManager, nativeClientTemplate, nativeClientCss,
    nativeModalCss, nativeClientNotificationCss, nativeClientNotification, nativeTiledTemplate, nativeTiledCss] = JSON.parse(extraction.stdout);
const invoke = (definition, services, owner) => Array.isArray(definition)
    ? definition.at(-1).apply(owner, definition.slice(0, -1).map(name => { assert.ok(name in services, name); return services[name]; })) : definition();

function load() {
    const directives = {}, factories = {}, decorators = {}, runs = [];
    const module = {directive(n, d) { directives[n] = d; return this; }, factory(n, d) { factories[n] = d; return this; },
        config(d) { invoke(d, {$provide: {decorator(n, value) { decorators[n] = value; }}}); return this; }, run(d) { runs.push(d); return this; }};
    const angular = {module: () => module, noop() {}};
    vm.runInNewContext(nativeEditor, {angular});
    vm.runInNewContext(nativeTextInputSource, {angular});
    vm.runInNewContext(fs.readFileSync(path.join(resources, 'shortcuts.js'), 'utf8'), {angular});
    return {directives, factories, decorators, runs};
}
function bus() {
    const handlers = {}, events = [];
    return {events, $on(name, handler) { (handlers[name] ||= []).push(handler); return () => handlers[name].splice(handlers[name].indexOf(handler), 1); },
        $broadcast(name, ...args) { const e = {defaultPrevented: false, preventDefault() { this.defaultPrevented = true; }};
            events.push([name, ...args]); (handlers[name] || []).slice().forEach(h => h(e, ...args)); return e; }};
}
function fixture(protocol = 'ssh', direct = false) {
    const definitions = load(), root = bus(), field = {value: '', focus() { this.focused = true; }, select() { this.selected = true; }, addEventListener() {}};
    const managed = {id: 'fixture', protocol, clientProperties: {focused: true},
        client: {sendKeyEvent(pressed, key) { root.events.push(['nativeKey', pressed, key]); }}};
    const group = {attached: true, clients: [managed]};
    const writes = [], reads = [], clipboardSets = [], transfers = [];
    const state = invoke(definitions.factories.pi4ClipboardState, {$rootScope: root});
    const scope = {$evalAsync: fn => fn(), $on: (...args) => root.$on(...args)};
    const timers = new Map(); let now = 0, timerId = 0;
    const window = {navigator: {clipboard: {writeText(text) { writes.push(text); return Promise.resolve(); }, readText() { reads.push(true); return Promise.resolve('phone text'); }}}, document: {},
        setTimeout(fn, delay) { const id = ++timerId; timers.set(id, {fn, due: now + delay}); return id; },
        clearTimeout(id) { timers.delete(id); }};
    const advance = milliseconds => {
        const target = now + milliseconds;
        while (true) {
            const next = [...timers].filter(([, timer]) => timer.due <= target).sort((a,b) => a[1].due - b[1].due)[0];
            if (!next) break;
            now = next[1].due; timers.delete(next[0]); next[1].fn();
        }
        now = target;
    };
    function ClipboardData(value = {}) { Object.assign(this, {type: 'text/plain', data: ''}, value); }
    const clipboard = {getClipboard() { reads.push('native'); return Promise.resolve(new ClipboardData({data: 'old phone text'})); },
        setClipboard(data) { clipboardSets.push(data); root.$broadcast('guacClipboard', data); return Promise.resolve(); }};
    const services = {$rootScope: root, $window: window, clipboardService: clipboard, ClipboardData,
        ManagedClient: {setClipboard(client, data) { transfers.push([client, data]); root.events.push(['transfer', data.data]); }},
        guacClientManager: {getManagedClients: () => ({fixture: managed}), getManagedClientGroups: () => [group]}, pi4ClipboardState: state};
    const element = {0: {parentNode: {querySelector: () => direct ? null : field}}};
    invoke(definitions.directives.pi4ClipboardActions, services).link(scope, element);
    return {definitions, root, field, managed, group, writes, reads, clipboardSets, transfers, state, scope, window, clipboard, services, timers, advance};
}
const flush = () => new Promise(resolve => setImmediate(resolve));

test('special keys start collapsed, preserve focus/modifiers, and right-hand icon copies without a panel', () => {
    const f = fixture();
    assert.deepEqual(f.reads, []); assert.deepEqual(f.writes, []); assert.deepEqual(f.root.events, []);
    assert.equal(f.scope.contentsShown, true);
    let focused = 0;
    const target = {focus() { focused++; }};
    const element = {0: {closest(selector) { assert.equal(selector, '.text-input'); return {
        querySelector(selector) { assert.equal(selector, 'textarea.target'); return target; }
    }; }}};
    const scope = {};
    const button = invoke(f.definitions.directives.pi4ClipboardButton, {});
    button.link(scope, element);
    assert.equal(scope.pi4Clipboard.keys, false);
    f.root.$broadcast('guacSyntheticKeydown', 65507); f.root.events.length = 0;
    scope.pi4ToggleKeys();
    assert.equal(scope.pi4Clipboard.keys, true);
    scope.pi4ToggleKeys();
    assert.equal(scope.pi4Clipboard.keys, false);
    assert.equal(focused, 0);
    assert.equal(f.state.pressed[65507], true); assert.deepEqual(f.root.events, []);
    assert.match(button.template, /aria-expanded/); assert.match(button.template, /aria-label/);
    assert.match(button.template, /PI4.SHOW_KEYS/); assert.match(button.template, /PI4.HIDE_KEYS/);
    assert.match(button.template, /<pi4-clipboard-actions pi4-copy-only>/);
    assert.doesNotMatch(button.template, /pi4ToggleClipboard|pi4Clipboard.open/);
    const copy = invoke(f.definitions.directives.pi4ClipboardActions, f.services).template(null, {pi4CopyOnly: ''});
    assert.match(copy, /pi4-clipboard-action ng-click="pi4Copy\(\)"/);
    assert.match(copy, /aria-label="{{'PI4.COPY'/);
    assert.match(copy, /<svg aria-hidden="true" focusable="false"/);
    assert.doesNotMatch(copy, /pi4Paste|pi4SendToShell|aria-expanded/);
    assert.equal((copy.match(/<button /g) || []).length, 1);
});

test('clipboard editor typing stays local; closing its scope restores native remote keyboard handling', () => {
    const f = fixture();
    f.window.document.activeElement = f.field;
    for (const key of [99, 65507, 65505, 65293, 65289, 32, 65307]) {
        assert.equal(f.root.$broadcast('guacBeforeKeydown', key).defaultPrevented, true);
        assert.equal(f.root.$broadcast('guacBeforeKeyup', key).defaultPrevented, true);
    }
    assert.equal(f.root.events.some(event => /^guacSyntheticKey/.test(event[0])), false);
    f.window.document.activeElement = {};
    assert.equal(f.root.$broadcast('guacBeforeKeydown', 99).defaultPrevented, false);
    f.root.$broadcast('$destroy');
    f.window.document.activeElement = f.field;
    assert.equal(f.root.$broadcast('guacBeforeKeydown', 99).defaultPrevented, false);
    assert.equal(f.root.$broadcast('guacBeforeKeyup', 99).defaultPrevented, false);
});

test('native editor opens with received remote selection, restoring getClipboard immediately', async () => {
    const f = fixture();
    f.root.$broadcast('guacClipboard', {source: 'fixture', type: 'text/plain', data: 'selected remote text'});
    const injector = {get: name => f.services[name], invoke(d, owner, locals) { return invoke(d, {...f.services, $injector: injector, ...locals}, owner); }};
    const native = invoke(f.definitions.directives.guacClipboard, {$injector: injector});
    const originalGet = f.clipboard.getClipboard;
    invoke(f.definitions.decorators.guacClipboardDirective, {$delegate: [native], $injector: injector, $q: {when: Promise.resolve.bind(Promise)}, ...f.services});
    invoke(native.controller, {$scope: f.scope, $element: {0: {querySelectorAll: () => [f.field]}}});
    assert.equal(f.clipboard.getClipboard, originalGet);
    await flush();
    assert.equal(f.field.value, 'selected remote text'); assert.deepEqual(f.reads, []);
    f.scope.pi4Copy(); await flush();
    assert.deepEqual(f.writes, ['selected remote text']);
    assert.equal(f.root.events.some(e => /^guacSyntheticKey/.test(e[0])), false, 'Copy cannot send Ctrl+C');
});

test('direct Copy uses only focused remote selection despite newer device or other-session clipboard data', async () => {
    for (const protocol of ['vnc', 'ssh']) {
        const f = fixture(protocol, true);
        f.root.$broadcast('guacClipboard', {source: 'fixture', type: 'text/plain', data: 'selected text'});
        f.root.$broadcast('guacClipboard', {source: 'other', type: 'text/plain', data: 'other session'});
        f.root.$broadcast('guacClipboard', {type: 'text/plain', data: 'local phone clipboard'});
        f.root.events.length = 0;
        f.scope.pi4Copy(); await flush();
        assert.deepEqual(f.writes, ['selected text']);
        assert.equal(f.transfers.length, 1); assert.equal(f.transfers[0][0], f.managed);
        assert.equal(f.transfers[0][1].data, 'selected text'); assert.equal(f.transfers[0][1].source, undefined);
        assert.deepEqual(f.root.events, [['transfer', 'selected text']], 'Copy sends no Ctrl+C or other key');
        assert.deepEqual(f.reads, []);
        assert.equal(f.scope.pi4ClipboardMessage, 'PI4.COPIED');
        f.managed.clientProperties.focused = false; f.scope.pi4Copy();
        assert.equal(f.scope.pi4ClipboardMessage, 'PI4.SELECT_TEXT'); assert.equal(f.writes.length, 1);
    }
});

test('native Desktop/Home/Shell route lifecycle targets only the attached group despite retained focus elsewhere', async () => {
    const factories = {}, context = {angular: {module: () => ({factory: (name, definition) => { factories[name] = definition; }})}};
    vm.createContext(context);
    for (const source of [nativeLodash, nativeClientGroup, nativeClientManager]) vm.runInContext(source, context);
    const services = {$window: {addEventListener() {}}, sessionStorageFactory: {create(initial) {
        let value = initial; return function (next) { if (arguments.length) value = next; return value; };
    }}, ManagedClient: {getInstance(id) { return {id, protocol: id === 'Desktop' ? 'vnc' : 'ssh',
        clientProperties: {focused: false}, clientState: {connectionState: 'CONNECTED'},
        client: {disconnect() { assert.fail('navigation must preserve connected clients'); }}};
    }}};
    const injector = {get: name => services[name]};
    services.ManagedClientGroup = invoke(factories.ManagedClientGroup, {$injector: injector});
    const manager = invoke(factories.guacClientManager, {$injector: injector});
    const start = nativeClientController.indexOf('const setAttachedGroup = function');
    const end = nativeClientController.indexOf('// Init sets of clients', start);
    assert.ok(start > 0 && end > start);
    let view = null;
    const navigate = id => {
        if (view) { view.attach(null); view = null; }
        if (!id) return;
        view = {$scope: {clientGroup: null}, _: context._, guacClientManager: manager,
            ManagedClientState: {ConnectionState: {DISCONNECTED: 'DISCONNECTED', TUNNEL_ERROR: 'TUNNEL_ERROR', CLIENT_ERROR: 'CLIENT_ERROR'}}};
        vm.runInNewContext(nativeClientController.slice(start, end) + '\nthis.attach = setAttachedGroup;', view);
        view.attach(manager.getManagedClientGroup(id));
    };
    const toolbar = fixture('vnc', true), editor = fixture('ssh');
    for (const f of [toolbar, editor]) Object.assign(f.services.guacClientManager, manager);
    for (const id of ['Desktop', 'Shell1', 'Shell2'])
        toolbar.root.$broadcast('guacClipboard', {source: id, type: 'text/plain', data: id + ' selection'});

    for (const id of ['Desktop', null, 'Shell1', null, 'Shell2', null, 'Desktop']) {
        navigate(id);
        toolbar.writes.length = toolbar.transfers.length = editor.transfers.length = editor.root.events.length = 0;
        toolbar.scope.pi4Copy(); await flush();
        editor.field.value = 'paste only into ' + id;
        editor.scope.pi4SendToShell();
        assert.equal(!!editor.scope.pi4IsShell(), !!id && id !== 'Desktop');
        if (!id) {
            assert.deepEqual(toolbar.writes, []); assert.deepEqual(toolbar.transfers, []);
            assert.deepEqual(editor.transfers, []); assert.deepEqual(editor.root.events, []);
            assert.equal(toolbar.scope.pi4ClipboardMessage, 'PI4.SELECT_TEXT');
            continue;
        }
        assert.deepEqual(toolbar.writes, [id + ' selection']);
        assert.equal(toolbar.transfers.length, 1); assert.equal(toolbar.transfers[0][0], manager.getManagedClients()[id]);
        if (id === 'Desktop') {
            assert.deepEqual(editor.transfers, []); assert.deepEqual(editor.root.events, []);
        } else {
            assert.equal(editor.transfers.length, 1); assert.equal(editor.transfers[0][0], manager.getManagedClients()[id]);
            assert.equal(editor.transfers[0][1].data, 'paste only into ' + id);
            assert.equal(editor.root.events.filter(event => event[0] === 'guacSyntheticKeydown').length, 3);
        }
    }
    assert.equal(manager.getManagedClientGroups().length, 3);
    assert.ok(manager.getManagedClientGroups().every(group => group.clients[0].clientProperties.focused),
        'native group focus remains intact; attachment alone selects the visible session');
    assert.deepEqual(toolbar.reads, []); assert.deepEqual(editor.reads, []);
});

test('ambiguous attached groups or multiple focused tiles do not choose an arbitrary clipboard target', async () => {
    const f = fixture('vnc', true);
    f.root.$broadcast('guacClipboard', {source: 'fixture', type: 'text/plain', data: 'selection'});
    f.services.guacClientManager.getManagedClientGroups = () => [f.group, {attached: true, clients: [f.managed]}];
    f.scope.pi4Copy(); await flush(); assert.deepEqual(f.writes, []); assert.deepEqual(f.transfers, []);
    f.services.guacClientManager.getManagedClientGroups = () => [f.group];
    f.group.clients.push({id: 'other', clientProperties: {focused: true}});
    f.scope.pi4Copy(); await flush(); assert.deepEqual(f.writes, []); assert.deepEqual(f.transfers, []);
});

test('direct Copy rejects missing/non-text selection and reports clipboard permission failure without a field', async () => {
    const f = fixture('vnc', true);
    f.scope.pi4Copy(); assert.equal(f.scope.pi4ClipboardMessage, 'PI4.SELECT_TEXT');
    f.root.$broadcast('guacClipboard', {source: 'fixture', type: 'image/png', data: {}});
    f.scope.pi4Copy(); assert.equal(f.scope.pi4ClipboardMessage, 'PI4.SELECT_TEXT'); assert.equal(f.writes.length, 0);
    f.root.$broadcast('guacClipboard', {source: 'fixture', type: 'text/plain', data: 'selection'});
    f.window.navigator.clipboard.writeText = () => Promise.reject(new Error('denied'));
    f.scope.pi4Copy(); await flush(); assert.equal(f.scope.pi4ClipboardMessage, 'PI4.COPIED_DEVICE_UNAVAILABLE');
    assert.equal(f.transfers.at(-1)[1].data, 'selection');
    f.window.navigator.clipboard.writeText = () => Promise.resolve();
    f.scope.pi4Copy(); await flush(); assert.equal(f.scope.pi4ClipboardMessage, 'PI4.COPIED');
    delete f.window.navigator.clipboard;
    const before = f.transfers.length;
    f.scope.pi4Copy();
    assert.equal(f.transfers.length, before + 1, 'Pi copy does not require device clipboard support');
    assert.equal(f.transfers.at(-1)[1].source, undefined);
    assert.equal(f.scope.pi4ClipboardMessage, 'PI4.COPIED_DEVICE_UNAVAILABLE');
    assert.equal(f.field.focused, undefined); assert.equal(f.field.selected, undefined);
});

test('Desktop and Shell Copy confirmations expire at two seconds without additional clipboard access', async () => {
    for (const protocol of ['vnc', 'ssh']) {
        const f = fixture(protocol, true);
        f.root.$broadcast('guacClipboard', {source: 'fixture', type: 'text/plain', data: 'selection'});
        assert.equal(f.timers.size, 0); assert.deepEqual(f.reads, []); assert.deepEqual(f.writes, []);
        f.scope.pi4Copy(); await flush();
        assert.equal(f.scope.pi4ClipboardMessage, 'PI4.COPIED');
        f.advance(1999); assert.equal(f.scope.pi4ClipboardMessage, 'PI4.COPIED');
        f.advance(1); assert.equal(f.scope.pi4ClipboardMessage, '');
        assert.equal(f.timers.size, 0);
        assert.deepEqual(f.writes, ['selection']); assert.deepEqual(f.reads, []);
    }
});

test('another Copy replaces the previous deadline instead of clearing the newer confirmation early', async () => {
    const f = fixture('ssh', true);
    f.root.$broadcast('guacClipboard', {source: 'fixture', type: 'text/plain', data: 'selection'});
    f.scope.pi4Copy(); await flush(); f.advance(1500);
    f.scope.pi4Copy(); await flush(); assert.equal(f.timers.size, 1);
    f.advance(500); assert.equal(f.scope.pi4ClipboardMessage, 'PI4.COPIED');
    f.advance(1499); assert.equal(f.scope.pi4ClipboardMessage, 'PI4.COPIED');
    f.advance(1); assert.equal(f.scope.pi4ClipboardMessage, '');
});

test('out-of-order clipboard completion cannot replace a newer failure with an old success or vice versa', async () => {
    for (const newestFails of [true, false]) {
        const f = fixture('vnc', true), requests = [];
        f.root.$broadcast('guacClipboard', {source: 'fixture', type: 'text/plain', data: 'selection'});
        f.window.navigator.clipboard.writeText = () => new Promise((resolve, reject) => requests.push({resolve, reject}));
        f.scope.pi4Copy(); f.scope.pi4Copy();
        if (newestFails) {
            requests[1].reject(new Error('permission denied')); await flush();
            requests[0].resolve(); await flush();
            assert.equal(f.scope.pi4ClipboardMessage, 'PI4.COPIED_DEVICE_UNAVAILABLE');
            assert.equal(f.timers.size, 0, 'an error is never scheduled as copied');
            f.advance(2000); assert.equal(f.scope.pi4ClipboardMessage, 'PI4.COPIED_DEVICE_UNAVAILABLE');
        } else {
            requests[1].resolve(); await flush();
            requests[0].reject(new Error('old failure')); await flush();
            assert.equal(f.scope.pi4ClipboardMessage, 'PI4.COPIED');
            f.advance(2000); assert.equal(f.scope.pi4ClipboardMessage, '');
        }
    }
});

test('an already queued expiry cannot clear the status of a newer action', async () => {
    const f = fixture('ssh', true), queue = [];
    f.scope.$evalAsync = fn => queue.push(fn);
    f.root.$broadcast('guacClipboard', {source: 'fixture', type: 'text/plain', data: 'selection'});
    f.scope.pi4Copy(); await flush(); queue.shift()();
    assert.equal(f.scope.pi4ClipboardMessage, 'PI4.COPIED');
    f.advance(2000); assert.equal(queue.length, 1, 'expiry awaits Angular digest');
    f.managed.clientProperties.focused = false;
    f.scope.pi4Copy();
    while (queue.length) queue.shift()();
    assert.equal(f.scope.pi4ClipboardMessage, 'PI4.SELECT_TEXT');
});

test('view destruction cancels confirmation timers and suppresses pending clipboard callbacks', async () => {
    const f = fixture('ssh', true);
    f.root.$broadcast('guacClipboard', {source: 'fixture', type: 'text/plain', data: 'selection'});
    f.scope.pi4Copy(); await flush(); assert.equal(f.timers.size, 1);
    f.root.$broadcast('$destroy'); assert.equal(f.timers.size, 0);
    f.scope.$evalAsync = () => assert.fail('no digest work after destruction');
    f.advance(5000);

    const pending = fixture('vnc', true); let finish;
    pending.root.$broadcast('guacClipboard', {source: 'fixture', type: 'text/plain', data: 'selection'});
    pending.window.navigator.clipboard.writeText = () => new Promise(resolve => { finish = resolve; });
    pending.scope.pi4Copy(); pending.root.$broadcast('$destroy');
    pending.scope.$evalAsync = () => assert.fail('late write resolution must not touch destroyed view');
    finish(); await flush();
    assert.equal(pending.timers.size, 0); assert.equal(pending.scope.pi4ClipboardMessage, '');
});

test('Paste imports device text; failed browser access preserves visible text and offers manual fallback', async () => {
    const f = fixture('vnc');
    f.scope.pi4Paste(); await flush();
    assert.equal(f.clipboardSets[0].data, 'phone text'); assert.deepEqual(f.transfers, []);
    assert.equal(f.scope.pi4IsShell(), false);
    f.field.value = 'keep me';
    f.window.navigator.clipboard.readText = () => Promise.reject(new Error('denied'));
    f.scope.pi4Paste(); await flush();
    assert.equal(f.scope.pi4ClipboardMessage, 'PI4.PASTE_MANUALLY'); assert.equal(f.field.value, 'keep me');
    f.window.navigator.clipboard.writeText = () => Promise.reject(new Error('denied'));
    f.scope.pi4Copy(); await flush();
    assert.equal(f.scope.pi4ClipboardMessage, 'PI4.COPY_MANUALLY'); assert.equal(f.field.value, 'keep me');
    assert.equal(f.clipboardSets.length, 1);
});

test('SSH paste sends clipboard first, exact native uppercase V chord, preserving held modifiers', () => {
    const f = fixture(); f.field.value = 'one\ntwo'; f.scope.pi4SendToShell();
    assert.deepEqual(f.root.events, [['transfer', 'one\ntwo'], ['guacSyntheticKeydown',65507], ['guacSyntheticKeydown',65505],
        ['guacSyntheticKeydown',86], ['guacSyntheticKeyup',86], ['guacSyntheticKeyup',65505], ['guacSyntheticKeyup',65507]]);
    f.root.$broadcast('guacSyntheticKeydown', 65507); f.root.$broadcast('guacSyntheticKeydown', 65506); f.root.events.length = 0;
    f.scope.pi4SendToShell();
    assert.deepEqual(f.root.events, [['transfer', 'one\ntwo'], ['guacSyntheticKeydown',86], ['guacSyntheticKeyup',86]]);
    assert.equal(f.state.pressed[65507], true); assert.equal(f.state.pressed[65506], true);
    f.managed.protocol = 'vnc'; f.root.events.length = 0; f.scope.pi4SendToShell(); assert.deepEqual(f.root.events, []);
    f.managed.protocol = 'ssh'; f.managed.clientProperties.focused = false; f.scope.pi4SendToShell(); assert.deepEqual(f.root.events, []);
});

test('native multiline Paste sends every line, resets the target, and keeps history within the compact row', () => {
    const definitions = load(), root = bus(), listeners = {}, timers = [];
    const target = {value: '', selectionStart: 0,
        addEventListener(name, handler) { listeners[name] = handler; },
        setSelectionRange(start, end) { this.selectionStart = start; this.selectionEnd = end; },
        focus() { this.onfocus(); }};
    const scope = {$apply: fn => fn(), $on: (...args) => root.$on(...args)};
    const directive = invoke(definitions.directives.guacTextInput, {});
    invoke(directive.controller, {$scope: scope, $rootScope: root,
        $element: {find: selector => { assert.equal(selector, '.target'); return [target]; }},
        $timeout: (fn, delay) => { assert.equal(delay, 1000); timers.push(fn); }});
    const padding = '\u200b'.repeat(4), text = 'one\ntwo\nä';
    assert.equal(target.value, padding + padding);
    target.value = padding + text + padding;
    listeners.compositionstart();
    listeners.input({preventDefault() { assert.fail('composition must remain native'); }});
    assert.deepEqual(root.events, []);
    listeners.compositionend();
    let prevented = false;
    listeners.input({preventDefault() { prevented = true; }});
    assert.equal(prevented, true);
    assert.deepEqual(root.events, [...text].flatMap(character => {
        const key = character === '\n' ? 0xff0d : character.charCodeAt(0);
        return [['guacSyntheticKeydown',key], ['guacSyntheticKeyup',key]];
    }));
    assert.equal(target.value, padding + padding);
    assert.equal(target.selectionStart, 4);
    assert.equal(scope.sentText[0], text, 'history retains content; CSS alone limits its presentation');
    timers.forEach(fn => fn()); assert.equal(scope.sentText.length, 0);
    assert.match(nativeTextInputCss, /\.sent-text\s*\{[^}]*white-space:\s*pre;/);
    const css = fs.readFileSync(path.join(resources, 'pi4.css'), 'utf8');
    const rule = selector => {
        const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
        const block = css.match(new RegExp(escaped + '\\s*\\{([^}]+)\\}'));
        assert.ok(block, selector); return block[1];
    };
    assert.match(rule('.text-input .pi4-text-input-row'), /(?:^|;)\s*height:\s*44px;/);
    assert.match(rule('.text-input-container .text-input-field'), /max-height:\s*44px;/);
    assert.match(rule('.text-input-container .text-input textarea.target'), /max-height:\s*42px;/);
    assert.match(rule('.text-input .sent-history .sent-text'), /white-space:\s*nowrap;/);
    assert.match(rule('.text-input .pi4-copy-action p[role=status]'), /position:\s*absolute;/);
});

for (const wrapped of [false, true]) test(`button focus/key-repeat triggers once, without leaking Enter or Space (${wrapped ? 'native jQuery Event' : 'DOM event'})`, () => {
    const f = fixture(), handlers = {}, lifecycle = {}, window = {document: {activeElement: null}};
    let clicks = 0;
    const button = {disabled: false, click() { if (!this.disabled) clicks++; }};
    const element = {0: button, on(name, fn) { handlers[name] = fn; }, off(name, fn) { if (handlers[name] === fn) delete handlers[name]; }};
    invoke(f.definitions.directives.pi4ClipboardAction, {$rootScope: f.root, $window: window}).link({$on: (n,h) => lifecycle[n] = h}, element);
    const context = {ce: {extend: Object.assign, expando: 'fixture'}, Ne: () => true, qe: () => false};
    const start = jquery.indexOf('ce.Event=function('), end = jquery.indexOf(',ce.each({altKey:', start);
    vm.runInNewContext(jquery.slice(start, end), context);
    function event(type, key, repeat = false) {
        const dom = {type, key, repeat, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; }};
        const delivered = wrapped ? new context.ce.Event(dom, {key}) : dom;
        if (wrapped) assert.equal(delivered.repeat, undefined);
        handlers[type]?.(delivered); return dom;
    }
    const textInput = {}; window.document.activeElement = textInput;
    const down = event('mousedown'); assert.equal(down.defaultPrevented, true); assert.equal(window.document.activeElement, textInput);
    window.document.activeElement = button;
    for (const key of ['Enter',' ']) {
        const keysym = key === 'Enter' ? 65293 : 32;
        assert.equal(f.root.$broadcast('guacBeforeKeydown', keysym).defaultPrevented, true);
        assert.equal(event('keydown', key).defaultPrevented, true);
        assert.equal(event('keydown', key, true).defaultPrevented, true);
        assert.equal(event('keyup', key).defaultPrevented, true);
        assert.equal(f.root.$broadcast('guacBeforeKeyup', keysym).defaultPrevented, true);
    }
    assert.equal(clicks, 2);
    assert.equal(f.root.$broadcast('guacBeforeKeydown', 99).defaultPrevented, false);
    window.document.activeElement = textInput;
    assert.equal(f.root.$broadcast('guacBeforeKeydown', 65293).defaultPrevented, false);
    button.disabled = true; event('keydown','Enter'); assert.equal(clicks, 2);
    lifecycle.$destroy(); assert.deepEqual(Object.keys(handlers), []);
    window.document.activeElement = button;
    assert.equal(f.root.$broadcast('guacBeforeKeydown', 65293).defaultPrevented, false);
});

test('native text field gains home navigation on the left and keeps Copy and special keys on the right', () => {
    const f = fixture('vnc'), templates = new Map([['app/textInput/templates/guacTextInput.html',nativeTextInput],
        ['app/clipboard/templates/guacClipboard.html',nativeTemplate], ['app/client/templates/client.html',nativeClientTemplate]]);
    invoke(f.definitions.runs[0], {$templateCache: {get: n => templates.get(n), put: (n,v) => templates.set(n,v)}, pi4ClipboardState: f.state});
    const input = templates.get('app/textInput/templates/guacTextInput.html');
    const home = input.match(/<a class="button pi4-home-link"[^>]*>[\s\S]*?<\/a>/)?.[0];
    assert.ok(home);
    assert.match(home, /href="#\/"/);
    assert.match(home, /pi4-clipboard-action/);
    assert.match(home, /aria-label="{{'PI4.BACK_TO_HOME' \| translate}}"/);
    assert.match(home, /title="{{'PI4.BACK_TO_HOME' \| translate}}"/);
    assert.doesNotMatch(home, /ng-click|target=|logout|disconnect|terminate/);
    assert.ok(input.indexOf(home) < input.indexOf('<div class="text-input-field">'));
    assert.match(input, /<\/textarea><\/div><pi4-clipboard-button><\/pi4-clipboard-button><\/div>/);
    assert.match(input, /class="text-input-buttons" ng-show="pi4Clipboard.keys"/);
    assert.doesNotMatch(input, /pi4-toolbar-clipboard|pi4Clipboard.open|pi4Paste/);
    assert.doesNotMatch(input, /<guac-clipboard|textarea class="clipboard"/);
    assert.equal(input.replace('<div class="pi4-text-input-row">', '')
        .replace(home, '')
        .replace('<pi4-clipboard-button></pi4-clipboard-button></div>', '')
        .replace(' ng-show="pi4Clipboard.keys"', '').trim(),
        nativeTextInput.trim(), 'native field, Ctrl/Alt sticky bindings and other keys remain intact');
    const editor = templates.get('app/clipboard/templates/guacClipboard.html');
    assert.equal(editor.replace('<pi4-clipboard-actions></pi4-clipboard-actions>', '').trim(), nativeTemplate.trim());
    const client = templates.get('app/client/templates/client.html');
    assert.equal(client.replace('<div class="pi4-home-fallback" ng-if="!showTextInput">' + home + '</div>', ''),
        nativeClientTemplate, 'fallback changes only navigation, not native mode/preferences or client lifecycle');
    const toolbar = fs.readFileSync(path.join(resources,'terminal-keys.html'),'utf8');
    assert.doesNotMatch(toolbar, /pi4-clipboard-button|pi4-shortcut|KEY_CTRL_[CV]/);
    const actionTemplate = invoke(f.definitions.directives.pi4ClipboardActions, f.services).template(null, {});
    assert.equal((actionTemplate.match(/class="buttons"/g) || []).length, 1, 'copy/paste actions share one row');
    for (const lang of ['de','en']) {
        const strings = JSON.parse(fs.readFileSync(path.join(resources,`translations/${lang}.json`),'utf8')).PI4;
        for (const key of ['BACK_TO_HOME','SHOW_KEYS','HIDE_KEYS','OPEN_CLIPBOARD','COPY','PASTE','PASTE_IN_SHELL','COPY_MANUALLY','PASTE_MANUALLY',
            'SELECT_TEXT','COPIED','COPY_FAILED','COPIED_DEVICE_UNAVAILABLE']) assert.ok(strings[key]);
    }
});

test('native client route teardown detaches connected Shell/Desktop without removing their managed identities', () => {
    const start = nativeClientController.indexOf('const setAttachedGroup = function');
    const end = nativeClientController.indexOf('// Init sets of clients', start);
    const destroy = nativeClientController.indexOf("$scope.$on('$destroy'");
    assert.ok(start > 0 && end > start && destroy > end);
    for (const protocol of ['ssh', 'vnc']) {
        const client = {id: 'persistent-fixture-' + protocol, protocol,
            clientState: {connectionState: 'CONNECTED'}};
        const group = {clients: [client], attached: true}, removed = [], fullscreen = [];
        let leave;
        vm.runInNewContext(nativeClientController.slice(start, end)
            + nativeClientController.slice(destroy, nativeClientController.lastIndexOf('}]);')), {
            $scope: {clientGroup: group, $on(name, callback) { assert.equal(name, '$destroy'); leave = callback; }},
            _: {filter: (items, callback) => items.filter(callback)},
            ManagedClientState: {ConnectionState: {DISCONNECTED: 'DISCONNECTED', TUNNEL_ERROR: 'TUNNEL_ERROR', CLIENT_ERROR: 'CLIENT_ERROR'}},
            guacClientManager: {removeManagedClient: id => removed.push(id)},
            guacFullscreen: {setFullscreenMode: value => fullscreen.push(value)}
        });
        leave();
        assert.equal(group.attached, false);
        assert.equal(group.clients[0], client);
        assert.deepEqual(removed, []);
        assert.deepEqual(fullscreen, [false]);
    }
});

const browser = [process.env.PI4_TEST_BROWSER,
    'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    '/usr/bin/chromium', '/usr/bin/google-chrome'].find(file => file && fs.existsSync(file));
test('real native Angular toolbar DOM keeps 44px controls at phone widths and follows the home hash in the same view',
    {skip: !browser}, () => {
    const os = require('node:os');
    const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'pi4-toolbar-check-'));
    const script = source => '<script>' + source.replace(/<\/script/gi, '<\\/script') + '</script>';
    const labels = Object.fromEntries(['de', 'en'].map(lang => [lang,
        JSON.parse(fs.readFileSync(path.join(resources, `translations/${lang}.json`), 'utf8')).PI4]));
    const document = '<!doctype html><meta charset="utf-8"><style>' + nativeTextInputCss
        + fs.readFileSync(path.join(resources, 'pi4.css'), 'utf8') + '</style>'
        + '<div id="fixture" class="text-input-container"><guac-text-input></guac-text-input></div>'
        + script(jquery) + script(nativeAngular)
        + script(`window.fixtureLanguage='de'; window.fixtureLabels=${JSON.stringify(labels)};
angular.module('clipboard', []); angular.module('textInput', []);
angular.module('pi4Ui', ['clipboard','textInput'])
.config(['$locationProvider', function(p) { p.hashPrefix(''); }])
.filter('translate', function() { var translate=function(key) { return fixtureLabels[fixtureLanguage][key.replace('PI4.','')] || key; }; translate.$stateful=true; return translate; })
.value('clipboardService', {}).value('ClipboardData', function(value) { Object.assign(this,value); })
.value('ManagedClient', {}).value('guacClientManager', {getManagedClients:function(){return {};}})
.run(['$templateCache','$location',function(cache,location) {
cache.put('app/textInput/templates/guacTextInput.html', ${JSON.stringify(nativeTextInput)});
location.path('/client/fixture');
}]);`)
        + script(nativeEditor) + script(nativeTextInputSource)
        + script(fs.readFileSync(path.join(resources, 'shortcuts.js'), 'utf8'))
        + script(`var injector=angular.bootstrap(document,['pi4Ui']);
var root=injector.get('$rootScope'), loc=injector.get('$location');
var output=document.createElement('pre'); output.id='result'; document.body.appendChild(output);
try {
var host=document.getElementById('fixture'), row=host.querySelector('.pi4-text-input-row'), back=row.querySelector('.pi4-home-link');
var assert=function(ok,why){if(!ok)throw Error(why);};
var measurements=[];
for(var width of [320,390,768]) {
 host.style.width=width+'px';
 var r=row.getBoundingClientRect(), b=back.getBoundingClientRect(), field=row.querySelector('.text-input-field').getBoundingClientRect();
 var copy=row.querySelector('.pi4-copy-action button').getBoundingClientRect();
 assert(r.height===44&&b.width===44&&b.height===44,'row/back size');
 assert(field.width>0&&field.left>=b.right&&copy.right<=r.right+.5,'field/actions fit');
 measurements.push({width:width,row:r.height,back:b.width,field:field.width});
}
for(var language of ['de','en']) {
 fixtureLanguage=language; root.$digest();
 assert(back.getAttribute('aria-label')===fixtureLabels[language].BACK_TO_HOME,'translated aria');
 assert(back.title===fixtureLabels[language].BACK_TO_HOME,'translated title');
}
row.querySelector('.pi4-keys-toggle').click(); root.$digest();
assert(row.getBoundingClientRect().height===44,'expanded keys changed compact row');
assert(loc.path()==='/client/fixture','starting route');
back.click(); root.$digest();
assert(loc.path()==='/'&&location.hash==='#/','native same-view home route');
output.textContent=JSON.stringify({passed:true,measurements:measurements});
} catch(error) {output.textContent=JSON.stringify({passed:false,error:error.stack});}`);
    try {
        const file = path.join(directory, 'toolbar.html'); fs.writeFileSync(file, document);
        const result = spawnSync(browser, ['--headless=new', '--disable-gpu', '--no-sandbox', '--disable-extensions',
            '--no-first-run', '--no-default-browser-check', '--user-data-dir=' + path.join(directory, 'profile'),
            '--virtual-time-budget=1200', '--dump-dom', require('node:url').pathToFileURL(file).href],
            {encoding: 'utf8', timeout: 25000, maxBuffer: 4 * 1024 * 1024, windowsHide: true});
        assert.equal(result.status, 0, result.stderr || result.error?.message);
        const match = result.stdout.match(/<pre id="result">([\s\S]*?)<\/pre>/);
        assert.ok(match, 'browser produced no toolbar result');
        const report = JSON.parse(match[1].replace(/&quot;/g, '"').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&amp;/g, '&'));
        assert.equal(report.passed, true, JSON.stringify(report));
    } finally {
        assert.equal(path.dirname(path.resolve(directory)), path.resolve(os.tmpdir()));
        assert.ok(path.basename(directory).startsWith('pi4-toolbar-check-'));
        fs.rmSync(directory, {recursive: true, force: true, maxRetries: 5, retryDelay: 100});
    }
});

test('native input-mode changes keep exactly one reachable Home link, including the client login modal',
    {skip: !browser}, () => {
    const os = require('node:os'), directory = fs.mkdtempSync(path.join(os.tmpdir(), 'pi4-home-mode-check-'));
    const script = source => '<script>' + source.replace(/<\/script/gi, '<\\/script') + '</script>';
    const start = nativeClientController.indexOf("$scope.$watch('menu.inputMethod'");
    const end = nativeClientController.indexOf('// Update client state/behavior', start);
    assert.ok(start > 0 && end > start);
    const document = '<!doctype html><meta charset="utf-8"><style>' + nativeTextInputCss + nativeClientCss
        + nativeModalCss + nativeClientNotificationCss + nativeTiledCss + fs.readFileSync(path.join(resources, 'pi4.css'), 'utf8')
        + fs.readFileSync(path.join(resources, 'desktop-viewport.css'), 'utf8')
        + '\nbody{margin:0}.viewport{position:relative;width:100%;height:600px}</style><div id="fixture"></div>'
        + script(jquery) + script(nativeAngular)
        + script(`angular.module('clipboard', []); angular.module('textInput', []);
angular.module('pi4Ui', ['clipboard','textInput'])
.config(['$locationProvider',function(p){p.hashPrefix('');}])
.filter('translate',function(){return function(key){return key;};})
.value('clipboardService',{}).value('ClipboardData',function(){}).value('ManagedClient',{})
.value('guacClientManager',{getManagedClientGroups:function(){return [];}})
.directive('guacViewport',function(){return {restrict:'E',replace:true,transclude:true,template:'<div class="viewport" ng-transclude></div>'};})
.directive('guacTiledClients',function(){return {restrict:'E',template:${JSON.stringify(nativeTiledTemplate)},link:function(scope){var grid=[[]];scope.getClientGrid=function(){grid[0][0]=scope.focusedClient;return grid;};}};})
.directive('guacClientNotification',function(){return {restrict:'E',template:${JSON.stringify(nativeClientNotification)}};})
.directive('guacNotification',function(){return {restrict:'E',template:'<div class="notification parameters-required"><input type="text" aria-label="Linux username"></div>'};})
.directive('guacOsk',function(){return {restrict:'E',template:'<div class="fixture-osk" style="height:120px"></div>'};})
.run(['$templateCache','$rootScope',function(cache,$scope){
cache.put('app/client/templates/client.html',${JSON.stringify(nativeClientTemplate)});
cache.put('app/textInput/templates/guacTextInput.html',${JSON.stringify(nativeTextInput)});
$scope.menu={inputMethod:'text'};
${nativeClientController.slice(start,end)}
}]);`)
        + script(nativeEditor) + script(nativeTextInputSource)
        + script(fs.readFileSync(path.join(resources, 'shortcuts.js'), 'utf8'))
        + script(`var injector=angular.bootstrap(document,['pi4Ui']), root=injector.get('$rootScope'), loc=injector.get('$location');
var host=document.getElementById('fixture'), source=injector.get('$templateCache').get('app/client/templates/client.html');
// Keep the actual client body/bottom DOM; menus/transfers are unrelated to input visibility.
host.appendChild(injector.get('$compile')(source.slice(0,source.indexOf('<!-- File transfers -->'))+'</guac-viewport>')(root)[0]);
var output=document.createElement('pre'); output.id='result'; document.body.appendChild(output);
try {
 var assert=function(ok,why){if(!ok)throw Error(why);}, checked=0;
 for(var width of [320,390,768]) for(var protocol of ['vnc','ssh'])
 for(var coarse of [false,true]) for(var phase of ['CONNECTING','AUTHENTICATING','CONNECTED','DISCONNECTED']) for(var mode of ['none','text','osk','text']) {
  host.style.width=width+'px'; root.menu.inputMethod=mode;
  root.focusedClient={protocol:protocol,clientProperties:{focused:true},clientState:{connectionState:phase},requiredParameters:phase==='AUTHENTICATING'?{}:null};
  root.status=phase==='CONNECTED'?null:{title:phase}; root.$digest();
  var viewport=host.querySelector('.viewport'), content=host.querySelector('.client-view-content');
  viewport.classList.toggle('pi4-credential-viewport',coarse&&phase==='AUTHENTICATING');
  for(var pair of [['width',width],['height',600],['left',0],['top',0]]) viewport.style.setProperty('--pi4-visible-'+pair[0],pair[1]+'px');
  content.style.setProperty('--pi4-toolbar-height',host.querySelector('.client-bottom').offsetHeight+'px');
  var links=host.querySelectorAll('.pi4-home-link');
  assert(links.length===1,'duplicate/missing Home link '+mode);
  var back=links[0], rect=back.getBoundingClientRect(), bottom=host.querySelector('.client-bottom').getBoundingClientRect();
  assert(rect.width===44&&rect.height===44,'44px action '+mode);
  assert(rect.left>=0&&rect.right<=width&&rect.top>=0&&rect.bottom<=600,'action outside viewport');
  var hit=document.elementFromPoint(rect.left+22,rect.top+22);
  assert(hit===back||back.contains(hit),'client modal blocks Home '+phase+'/'+mode);
  assert(host.querySelectorAll('.pi4-text-input-row').length===(mode==='text'?1:0),'native text visibility changed');
  assert(host.querySelectorAll('.keyboard-container').length===(mode==='osk'?1:0),'native OSK visibility changed');
  assert(bottom.height===(mode==='osk'?177:57),'unexpected bottom height '+mode+':'+bottom.height);
  assert(root.menu.inputMethod===mode,'selected preference mutated');
  assert(back.getAttribute('href')==='#/'&&!back.hasAttribute('target'),'non-native Home target');
  if(width===320&&protocol==='vnc'&&coarse&&(phase==='AUTHENTICATING'||phase==='CONNECTED')) {
   loc.path('/client/fixture'); root.$digest(); back.click(); root.$digest();
   assert(loc.path()==='/'&&location.hash==='#/','Home did not use same native route');
  }
  checked++;
 }
 output.textContent=JSON.stringify({passed:true,checked:checked});
}catch(error){output.textContent=JSON.stringify({passed:false,error:error.stack});}`);
    try {
        const file = path.join(directory, 'modes.html'); fs.writeFileSync(file, document);
        const result = spawnSync(browser, ['--headless=new', '--disable-gpu', '--no-sandbox', '--disable-extensions',
            '--window-size=1000,800',
            '--no-first-run', '--no-default-browser-check', '--user-data-dir=' + path.join(directory,'profile'),
            '--virtual-time-budget=1200', '--dump-dom', require('node:url').pathToFileURL(file).href],
            {encoding:'utf8', timeout:25000, maxBuffer:4*1024*1024, windowsHide:true});
        assert.equal(result.status, 0, result.stderr || result.error?.message);
        const match = result.stdout.match(/<pre id="result">([\s\S]*?)<\/pre>/);
        assert.ok(match, 'browser produced no input-mode result');
        const report = JSON.parse(match[1].replace(/&quot;/g,'"').replace(/&lt;/g,'<').replace(/&gt;/g,'>').replace(/&amp;/g,'&'));
        assert.equal(report.passed,true,JSON.stringify(report)); assert.equal(report.checked,192);
    } finally {
        assert.equal(path.dirname(path.resolve(directory)),path.resolve(os.tmpdir()));
        assert.ok(path.basename(directory).startsWith('pi4-home-mode-check-'));
        fs.rmSync(directory,{recursive:true,force:true,maxRetries:5,retryDelay:100});
    }
});
