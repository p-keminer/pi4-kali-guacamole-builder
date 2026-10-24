'use strict';

// Native template compatibility and lifecycle only. Actual svh/keyboard layout
// must be checked in a browser; these tests do not emulate CSS or Safari.
// Usage: node test-viewport.cjs /path/guacamole-1.6.0.war (PYTHON selects Python).
const assert = require('node:assert/strict');
const {test} = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {createHash} = require('node:crypto');
const {spawnSync} = require('node:child_process');

const war = process.argv[2] || path.resolve(__dirname, '../../build/evidence/remote-upstream/guacamole-1.6.0.war');
assert.equal(createHash('sha256').update(fs.readFileSync(war)).digest('hex'),
    'b41ceb1e2df010b54db563e0b00edb8d5fe9f073c6168462e4c978df0fc6e716', 'use the pinned upstream WAR');
const python = process.env.PYTHON || (process.platform === 'win32' ? 'py' : 'python3');
const args = (process.platform === 'win32' && !process.env.PYTHON) ? ['-3'] : [];
const extraction = spawnSync(python, [...args, '-c',
    'import sys,zipfile,json; z=zipfile.ZipFile(sys.argv[1]); print(json.dumps([z.read(p).decode() for p in ["app/client/templates/client.html","app/client/types/ManagedClientState.js","app/client/directives/guacViewport.js","app/client/directives/guacClient.js","app/textInput/directives/guacTextInput.js"]]))', war], {encoding: 'utf8'});
assert.equal(extraction.status, 0, extraction.stderr || extraction.error?.message);
const [upstream, upstreamState, upstreamViewport, upstreamClient, upstreamTextInput] = JSON.parse(extraction.stdout);
const resources = path.join(__dirname, 'resources');
let defineState;
vm.runInNewContext(upstreamState, {angular: {module: () => ({factory: (_, value) => { defineState = value; }})}});
const connectionStates = defineState.at(-1)().ConnectionState;

function invoke(definition, services) {
    return definition.at(-1)(...definition.slice(0, -1).map(name => {
        assert.ok(name in services, `Missing dependency ${name}`);
        return services[name];
    }));
}

function load(files = ['desktop-viewport.js']) {
    const definitions = {}, runs = [];
    const module = {
        requires: [], constant() { return this; }, config() { return this; },
        directive(name, definition) { definitions[name] = definition; return this; },
        run(definition) { runs.push(definition); return this; }
    };
    const context = {angular: {module: () => module}};
    for (const file of files)
        vm.runInNewContext(fs.readFileSync(path.join(resources, file), 'utf8'), context);
    return {definitions, runs};
}

test('SSH connection-state hook delegates to native resize and ignores queued work after destroy', () => {
    let config, decorator, watch, destroy, nativeCalls = 0, resized = 0;
    const module = {directive() { return this; }, run() { return this; },
        config(value) { config = value; return this; }};
    vm.runInNewContext(fs.readFileSync(path.join(resources, 'desktop-viewport.js'), 'utf8'),
        {angular: {module: () => module}});
    invoke(config, {$provide: {decorator(name, value) {
        assert.equal(name, 'guacClientDirective'); decorator = value;
    }}});
    const original = ['$scope', function (scope) {
        nativeCalls++;
        scope.mainElementResized = () => { resized++; };
    }];
    const definitions = [{controller: original}];
    const scope = {$watchGroup(names, callback) {
        assert.equal(nativeCalls, 1, 'native controller is installed before the new hook');
        assert.deepEqual(Array.from(names), ['client.protocol', 'client.clientState.connectionState']);
        watch = callback;
    }, $on(name, callback) { assert.equal(name, '$destroy'); destroy = callback; }};
    invoke(decorator, {$delegate: definitions, $injector: {
        invoke(definition, self, locals) { return invoke(definition, locals); }
    }});
    invoke(definitions[0].controller, {$scope: scope, $element: {}});
    for (const state of [undefined, 'IDLE', 'CONNECTING', 'WAITING', 'DISCONNECTED'])
        watch(['ssh', state]);
    watch(['vnc', 'CONNECTED']);
    watch([undefined, 'CONNECTED']);
    assert.equal(resized, 0);
    watch(['ssh', 'CONNECTED']);
    assert.equal(resized, 1, 'delegate only when SSH can receive the size');
    destroy();
    watch(['ssh', 'CONNECTED']);
    assert.equal(resized, 1, 'a queued group callback cannot resize a destroyed view');
});

test('viewport hook composes with the existing extension on the exact native client template', () => {
    const loaded = load(['pi4.js', 'desktop-viewport.js']);
    const key = 'app/client/templates/client.html';
    const templates = new Map([[key, upstream]]);
    const services = {
        preferenceService: {}, localStorageService: {},
        $window: {matchMedia: () => ({matches: false})},
        $templateCache: {get: name => templates.get(name), put: (name, value) => templates.set(name, value)}
    };
    invoke(loaded.runs[0], services);
    const previous = templates.get(key);
    for (const run of loaded.runs.slice(1)) invoke(run, services);
    const result = templates.get(key);
    assert.equal((result.match(/\bpi4-desktop-viewport\b/g) || []).length, 1);
    assert.equal(result.replace(' pi4-desktop-viewport', ''), previous,
        'native body, keyboard, menus, connection bindings and existing clipboard hook remain intact');
    assert.match(result, /class="client-view-content" pi4-desktop-viewport/);
    assert.equal((result.match(/class="client-bottom"/g) || []).length, 1);
    assert.match(result, /emulate-absolute-mouse="menu\.emulateAbsoluteMouse"/);
});

function fixture({coarse = true, svh = true, clip = true, observerAvailable = true, visibleAvailable = true} = {}) {
    const {definitions} = load();
    const classes = new Set(), styles = new Map(), observers = [], events = {};
    const viewportClasses = new Set(), viewportStyles = new Map(), listeners = new Map();
    const touchListeners = new Map();
    const viewport = {
        scrollTop: 0, scrollLeft: 0,
        contains: target => target.inViewport !== false,
        addEventListener(name, listener, options) { touchListeners.set(name, {listener, options}); },
        removeEventListener(name, listener) { assert.equal(touchListeners.get(name).listener, listener); touchListeners.delete(name); },
        classList: {
            toggle(name, enabled) { if (enabled) viewportClasses.add(name); else viewportClasses.delete(name); },
            remove: name => viewportClasses.delete(name)
        },
        style: {setProperty: (name, value) => viewportStyles.set(name, value),
            removeProperty: name => viewportStyles.delete(name)}
    };
    const visible = {
        width: 390, height: 740, offsetTop: 0, offsetLeft: 0,
        addEventListener(name, callback) { listeners.set(name, callback); },
        removeEventListener(name, callback) { assert.equal(listeners.get(name), callback); listeners.delete(name); }
    };
    const toolbar = {offsetHeight: 44};
    const layout = {width: 390, height: 740};
    const body = {
        get offsetWidth() { return classes.has('pi4-stable-shell')
            ? parseFloat(viewportStyles.get('--pi4-visible-width')) || layout.width
            : parseFloat(styles.get('--pi4-desktop-width')) || layout.width; },
        get offsetHeight() { return classes.has('pi4-stable-shell')
            ? Math.max(1, parseFloat(styles.get('--pi4-shell-height') || viewportStyles.get('--pi4-visible-height')) - parseFloat(styles.get('--pi4-toolbar-height') || 0) - parseFloat(styles.get('--pi4-toolbar-extra-height') || 0))
            : parseFloat(styles.get('--pi4-desktop-height')) || layout.height - parseFloat(styles.get('--pi4-toolbar-height') || 0); }
    };
    const frames = new Map(), timers = new Map(), windowListeners = new Map();
    let nextFrame = 0, nextTimer = 0;
    let changed;
    const element = {
        0: {querySelector(selector) { return selector === '.client-body' ? body : toolbar; },
            closest(selector) { assert.equal(selector, '.viewport'); return viewport; },
            style: {setProperty: (name, value) => styles.set(name, value), getPropertyValue: name => styles.get(name) || '', removeProperty: name => styles.delete(name)}},
        toggleClass(name, enabled) { if (enabled) classes.add(name); else classes.delete(name); }
    };
    const window = {
        innerWidth: 390, innerHeight: 740,
        document: {activeElement: null},
        addEventListener: (name, callback) => windowListeners.set(name, callback),
        removeEventListener: name => windowListeners.delete(name),
        requestAnimationFrame(callback) { const id = ++nextFrame; frames.set(id, callback); return id; },
        cancelAnimationFrame: id => frames.delete(id),
        setTimeout(callback, delay) { assert.equal(delay, 120); const id = ++nextTimer; timers.set(id, callback); return id; },
        clearTimeout: id => timers.delete(id),
        matchMedia: () => ({matches: coarse}), CSS: {supports: property => property === 'overflow' ? clip : svh},
        visualViewport: visibleAvailable ? visible : undefined,
        ResizeObserver: observerAvailable ? class {
            constructor(callback) { this.callback = callback; this.targets = []; observers.push(this); }
            observe(target) { this.targets.push(target); }
            disconnect() { this.targets = []; this.disconnected = true; }
        } : undefined
    };
    const scope = {
        showTextInput: true,
        $watchGroup(expressions, callback) {
            assert.deepEqual(Array.from(expressions), ['focusedClient.protocol',
                'focusedClient.clientState.connectionState', 'focusedClient.requiredParameters']);
            changed = callback;
        },
        $on(name, callback) { events[name] = callback; }
    };
    invoke(definitions.pi4DesktopViewport, {$window: window}).link.pre(scope, element);
    const flush = () => { const pending = [...frames.values()]; frames.clear(); pending.forEach(callback => callback()); };
    const flushTimers = () => { const pending = [...timers.values()]; timers.clear(); pending.forEach(callback => callback()); };
    return {classes, styles, observers, toolbar, body, layout, window, windowListeners, events, viewport, timers, flushTimers, touchListeners,
        viewportClasses, viewportStyles, visible, listeners, flush,
        change(protocol, state = connectionStates.CONNECTED, parameters = null) { changed([protocol, state, parameters]); flush(); }};
}

function field(view, {local = true} = {}) {
    return {
        value: 'native value', selectionStart: 3, selectionEnd: 3, focusCalls: [], handlers: new Map(),
        matches: () => local,
        focus(options) {
            this.focusCalls.push(options);
            view.window.document.activeElement = this;
            if (this.onfocus) this.onfocus();
        },
        setSelectionRange(start, end) { this.selectionStart = start; this.selectionEnd = end; },
        addEventListener(name, handler) { this.handlers.set(name, handler); }
    };
}

function touch(view, name, target, {x = 20, y = 20, id = 1, time = 100, count,
    cancelable = true, prevented = false} = {}) {
    const point = {identifier: id, clientX: x, clientY: y};
    const ending = name === 'touchend' || name === 'touchcancel';
    const event = {target, timeStamp: time, cancelable, defaultPrevented: prevented,
        touches: Array(count ?? (ending ? 0 : 1)).fill(point), changedTouches: [point],
        preventDefault() { this.defaultPrevented = true; }};
    view.touchListeners.get(name).listener(event);
    return event;
}

test('fresh short taps focus only the local editable field without a native page-scroll default', () => {
    for (const protocol of ['vnc', 'ssh']) {
        for (const parameters of [null, {username: '', password: ''}]) {
            const view = fixture(); view.change(protocol, connectionStates.CONNECTED, parameters);
            const target = field(view);
            const start = touch(view, 'touchstart', target);
            const end = touch(view, 'touchend', target, {time: 230, x: 26, y: 28});
            assert.equal(start.defaultPrevented, false, 'touchstart keeps native long-press/selection available');
            assert.equal(end.defaultPrevented, true, 'only a completed fresh tap replaces native scrolling focus');
            assert.equal(target.focusCalls.length, 1);
            assert.equal(target.focusCalls[0].preventScroll, true);
            assert.equal(target.value, 'native value');
            assert.equal(target.selectionStart, 3);
            assert.equal(view.touchListeners.get('touchend').options.passive, false);
            view.events.$destroy();
            assert.equal(view.touchListeners.size, 0);
        }
    }
});

test('active fields, drag, long press, multitouch, cancelled and noneditable targets keep native behavior', () => {
    const cases = [
        (view, target) => { view.window.document.activeElement = target; },
        (view, target) => { target.readOnly = true; },
        (view, target) => { target.disabled = true; },
        (view, target) => { target.matches = () => false; },
        (view, target) => touch(view, 'touchmove', target, {x: 31}),
        (view, target) => touch(view, 'touchmove', target, {count: 2}),
        (view, target) => touch(view, 'touchcancel', target),
        (view, target) => { target.inViewport = false; },
        () => ({time: 500}), () => ({id: 2}), () => ({x: 31}),
        () => ({count: 1}), () => ({cancelable: false}), () => ({prevented: true})
    ];
    for (const change of cases) {
        const view = fixture(), target = field(view);
        touch(view, 'touchstart', target);
        const options = change(view, target) || {};
        const end = touch(view, 'touchend', target, {time: 230, ...options});
        assert.equal(target.focusCalls.length, 0);
        assert.equal(end.defaultPrevented, options.prevented || false);
    }
    const view = fixture(), target = field(view);
    view.window.document.activeElement = target;
    touch(view, 'touchstart', target);
    view.window.document.activeElement = null;
    assert.equal(touch(view, 'touchend', target).defaultPrevented, false,
        'a tap begun on an active field must not reclaim focus after blur/Done');
});

test('tap focus composes with the actual Guacamole text-input controller, input and Done remain native', () => {
    const view = fixture(), target = field(view), sent = [], nativeEvents = {};
    let definition;
    vm.runInNewContext(upstreamTextInput, {angular: {module: () => ({directive: (_, value) => { definition = value; }})}});
    invoke(invoke(definition, {}).controller, {
        $scope: {$apply: callback => callback(), $on: (name, callback) => { nativeEvents[name] = callback; }},
        $rootScope: {$broadcast: (...event) => sent.push(event)},
        $element: {find: () => [target]}, $timeout() {}
    });
    target.onblur(); view.window.document.activeElement = null; target.focusCalls = [];
    touch(view, 'touchstart', target); touch(view, 'touchend', target, {time: 200});
    target.value = '\u200b'.repeat(4) + 'a\n' + '\u200b'.repeat(4);
    target.handlers.get('input')({preventDefault() {}});
    assert.deepEqual(sent, [['guacSyntheticKeydown', 97], ['guacSyntheticKeyup', 97],
        ['guacSyntheticKeydown', 0xFF0D], ['guacSyntheticKeyup', 0xFF0D]]);
    assert.equal(target.value, '\u200b'.repeat(8), 'native input padding/reset remains intact');
    target.onblur(); view.window.document.activeElement = null;
    assert.equal(target.focusCalls.length, 1, 'Done/blur does not refocus the input');
    assert.equal(view.touchListeners.has('blur'), false);
});

test('desktop sizing is removed when focus moves from VNC to SSH or no client', () => {
    const view = fixture();
    for (const [protocol, expected] of [[undefined, false], ['vnc', true], ['ssh', false], ['vnc', true], [null, false]]) {
        view.change(protocol);
        assert.equal(view.classes.has('pi4-stable-desktop'), expected, String(protocol));
        assert.equal(view.viewportClasses.has('pi4-desktop-viewport'), expected, String(protocol));
    }
});

test('native Linux credential viewport is separate from the connected desktop freeze', () => {
    const view = fixture();
    for (const state of Object.values(connectionStates)) {
        view.change('vnc', state);
        assert.equal(view.classes.has('pi4-stable-desktop'), state === connectionStates.CONNECTED, state);
        assert.equal(view.viewportClasses.has('pi4-credential-viewport'), false);
    }
    view.change('vnc', connectionStates.CONNECTED, {username: '', password: ''});
    assert.equal(view.classes.has('pi4-stable-desktop'), false, 'credential form remains within the visible area');
    assert.equal(view.viewportClasses.has('pi4-credential-viewport'), true);
    assert.equal(view.styles.has('--pi4-desktop-height'), false, 'Linux form does not freeze remote dimensions');
    view.change('vnc', connectionStates.CONNECTED, null);
    assert.equal(view.classes.has('pi4-stable-desktop'), true);
    assert.equal(view.viewportClasses.has('pi4-credential-viewport'), false);
});

test('username/password focus pans and keyboard resizing update only credential bounds, including native viewport polling', () => {
    const view = fixture();
    let definition, nativePoll;
    const nativeEvents = {}, nativeListeners = new Map();
    const nativeWindow = {innerWidth: 390, innerHeight: 740,
        addEventListener: (name, callback) => nativeListeners.set(name, callback),
        removeEventListener: name => nativeListeners.delete(name),
        setInterval(callback) { nativePoll = callback; return 1; }, clearInterval() {},
        scrollTo() { assert.fail('credential viewport must not ask the browser to scroll the page'); }};
    vm.runInNewContext(upstreamViewport, {angular: {module: () => ({directive: (_, value) => { definition = value; }})}});
    invoke(invoke(definition, {}).controller, {
        $scope: {$on: (name, callback) => { nativeEvents[name] = callback; }},
        $injector: {get: () => nativeWindow}, $element: {find: () => [view.viewport]}
    });
    const entered = {username: 'kali', password: 'local-fixture-value'};
    for (const protocol of ['vnc', 'ssh']) {
        view.change(protocol, connectionStates.CONNECTED, entered);
        assert.equal(view.viewportClasses.has('pi4-credential-viewport'), true);
        for (const [height, top] of [[740, 0], [330, 150], [330, 205], [340, 195], [740, 0]]) {
            Object.assign(view.visible, {height, offsetTop: top});
            view.listeners.get('resize')(); view.listeners.get('scroll')();
            nativePoll();
            assert.equal(view.viewport.style.height, '740px', 'native layout-height poll may still run');
            assert.equal(view.viewportStyles.get('--pi4-visible-height'), height + 'px');
            assert.equal(view.viewportStyles.get('--pi4-visible-top'), top + 'px');
            assert.equal(view.styles.has('--pi4-desktop-height'), false);
        }
    }
    assert.deepEqual(entered, {username: 'kali', password: 'local-fixture-value'}, 'viewport hook does not modify native form values');
    view.change('vnc', connectionStates.DISCONNECTED, null);
    assert.equal(view.viewportClasses.has('pi4-credential-viewport'), false);
    nativeEvents.$destroy(); view.events.$destroy();
    assert.equal(view.viewportClasses.size, 0);
    assert.equal(view.listeners.size, 0);
});

test('Safari visual resize and pan follow actual visible bounds despite the native innerHeight poll', () => {
    const view = fixture();
    let definition, nativePoll;
    const nativeEvents = {}, nativeListeners = new Map();
    const window = {
        innerWidth: 390, innerHeight: 740,
        addEventListener: (name, callback) => nativeListeners.set(name, callback),
        removeEventListener: name => nativeListeners.delete(name),
        setInterval(callback) { nativePoll = callback; return 1; },
        clearInterval() {}, scrollTo() { assert.fail('clipped viewport must not request page scrolling'); }
    };
    vm.runInNewContext(upstreamViewport, {angular: {module: () => ({directive: (_, value) => { definition = value; }})}});
    const directive = invoke(definition, {});
    invoke(directive.controller, {
        $scope: {$on: (name, callback) => { nativeEvents[name] = callback; }},
        $injector: {get: name => { assert.equal(name, '$window'); return window; }},
        $element: {find: selector => { assert.equal(selector, '.viewport'); return [view.viewport]; }}
    });
    view.change('vnc');
    nativePoll();
    assert.equal(view.viewport.style.height, '740px');
    assert.equal(view.viewportStyles.get('--pi4-visible-height'), '740px');
    Object.assign(view.visible, {height: 330, offsetTop: 150, offsetLeft: 12, width: 366});
    view.listeners.get('resize')();
    view.listeners.get('scroll')();
    nativePoll();
    assert.equal(view.viewport.style.height, '740px', 'native layout height may stay large with the keyboard open');
    for (const [name, value] of Object.entries({height: 330, top: 150, left: 12, width: 366}))
        assert.equal(view.viewportStyles.get('--pi4-visible-' + name), value + 'px');
    assert.equal(view.styles.get('--pi4-toolbar-height'), '44px');
    Object.assign(view.visible, {height: 740, offsetTop: 0, offsetLeft: 0, width: 390});
    view.listeners.get('resize')();
    assert.equal(view.viewportStyles.get('--pi4-visible-height'), '740px');
    assert.equal(view.viewportStyles.get('--pi4-visible-top'), '0px');
    view.change('ssh');
    view.visible.height = 330;
    view.listeners.get('resize')();
    assert.equal(view.viewportStyles.get('--pi4-visible-height'), '330px', 'shell controls follow the keyboard immediately');
    assert.equal(view.styles.get('--pi4-shell-height'), '740px', 'terminal waits for keyboard animation to settle');
    view.flushTimers();
    assert.equal(view.styles.get('--pi4-shell-height'), '330px');
    nativeEvents.$destroy();
    assert.equal(nativeListeners.size, 0);
});

test('compact text toolbar is captured after ng-if layout, never frozen at an early zero height', () => {
    for (const protocol of ['vnc', 'ssh']) {
        const view = fixture();
        view.toolbar.offsetHeight = 0;
        view.change(protocol);
        assert.equal(view.styles.get('--pi4-toolbar-height'), '0px');
        assert.equal(view.styles.has('--pi4-desktop-height'), false);
        view.toolbar.offsetHeight = 44;
        view.observers[0].callback(); view.flush();
        assert.equal(view.styles.get('--pi4-toolbar-height'), '44px');
        view.toolbar.offsetHeight = 220;
        view.observers[0].callback(); view.flush();
        assert.equal(view.styles.get('--pi4-toolbar-height'), '44px');
    }
});

test('existing layout/toolbar signals recover a settled SSH viewport without a visualViewport event', () => {
    for (const signal of ['layout', 'toolbar']) {
        const view = fixture();
        view.toolbar.offsetHeight = 57;
        view.visible.height = 500;
        view.change('ssh');
        const sent = [], remote = {width: 0, height: 0};
        const scope = {client: {}, $evalAsync() {}};
        const start = upstreamClient.indexOf('$scope.mainElementResized = function');
        const end = upstreamClient.indexOf('// Scroll client display', start);
        assert.ok(start >= 0 && end > start);
        vm.runInNewContext(upstreamClient.slice(start, end), {
            $scope: scope, $window: {devicePixelRatio: 3}, main: view.body,
            ManagedClient: {connect() {}}, updateDisplayScale() {},
            display: {getWidth: () => remote.width, getHeight: () => remote.height},
            client: {sendSize(width, height) { sent.push([width, height]); Object.assign(remote, {width, height}); }}
        });
        scope.mainElementResized();
        assert.deepEqual(sent, [[1170, 1329]]);
        // Safari's actual bounds have settled, but neither VV resize nor scroll
        // is dispatched. Only one of the already-observed layout signals fires.
        view.visible.height = view.window.innerHeight = 740;
        const notify = signal === 'layout' ? view.windowListeners.get('resize') : view.observers[0].callback;
        notify(); view.flush();
        assert.equal(view.viewportStyles.get('--pi4-visible-height'), '740px', signal);
        assert.equal(view.styles.get('--pi4-shell-height'), '500px', 'terminal keeps its previous height until settled');
        assert.equal(view.styles.get('--pi4-toolbar-height'), '57px');
        assert.equal(view.timers.size, 1);
        const timer = [...view.timers.keys()][0];
        for (let i = 0; i < 4; i++) { notify(); view.flush(); scope.mainElementResized(); }
        assert.equal([...view.timers.keys()][0], timer, 'identical observer/layout notifications do not restart the deadline');
        assert.equal(sent.length, 1, 'no intermediate or shrinking terminal size is sent');
        view.flushTimers(); scope.mainElementResized();
        assert.deepEqual(sent, [[1170, 1329], [1170, 2049]], 'only the final 740−57px area reaches the native sender');
        // A follow-up observer delivery caused by settling is idempotent.
        view.observers[0].callback(); view.windowListeners.get('resize')(); view.flush();
        scope.mainElementResized();
        assert.equal(view.timers.size, 0); assert.equal(sent.length, 2);
        // A short-lived smaller viewport that recovers before the deadline
        // must never shrink the terminal, regardless of which signal delivered it.
        view.visible.height = 330; notify();
        view.visible.height = 740; notify(); view.flushTimers(); scope.mainElementResized();
        assert.equal(view.styles.get('--pi4-shell-height'), '740px');
        assert.equal(view.timers.size, 0); assert.equal(sent.length, 2);
        view.visible.height = 330; notify(); view.events.$destroy();
        assert.equal(view.timers.size, 0, 'route teardown still cancels pending shell work');
    }
});

test('SSH reserves expanded special keys, restores rows on collapse, and still debounces keyboard changes', () => {
    const view = fixture();
    view.change('ssh');
    assert.equal(view.classes.has('pi4-stable-shell'), true);
    assert.equal(view.viewportClasses.has('pi4-shell-viewport'), true);
    assert.equal(view.styles.has('--pi4-desktop-height'), false);
    const sent = [], remote = {width: 0, height: 0};
    const scope = {client: {}, $evalAsync() {}};
    const start = upstreamClient.indexOf('$scope.mainElementResized = function');
    const end = upstreamClient.indexOf('// Scroll client display', start);
    vm.runInNewContext(upstreamClient.slice(start, end), {
        $scope: scope, $window: {devicePixelRatio: 3}, main: view.body,
        ManagedClient: {connect() {}}, updateDisplayScale() {},
        display: {getWidth: () => remote.width, getHeight: () => remote.height},
        client: {sendSize(width, height) { sent.push([width, height]); Object.assign(remote, {width, height}); }}
    });
    scope.mainElementResized();
    assert.deepEqual(sent, [[1170, 2088]]);
    for (const height of [44, 144, 230, 44]) {
        view.toolbar.offsetHeight = height; view.observers[0].callback();
        view.visible.offsetTop += 40; view.listeners.get('scroll')();
        scope.mainElementResized();
        assert.equal(view.body.offsetHeight + height, view.visible.height,
            'last terminal row ends above the entire visible toolbar');
        assert.deepEqual(sent.at(-1), [1170, (740 - height) * 3]);
    }
    assert.equal(view.timers.size, 0, 'focus pan and panels create no terminal resize timer');
    assert.equal(sent.length, 4, 'each real expansion/collapse reaches the native terminal');
    for (const height of [680, 620, 500, 330]) {
        view.visible.height = height; view.listeners.get('resize')();
        scope.mainElementResized();
        assert.equal(view.timers.size, 1, 'intermediate keyboard frames share one final resize');
    }
    assert.equal(sent.length, 4, 'keyboard animation adds no intermediate size requests');
    view.flushTimers(); scope.mainElementResized();
    assert.deepEqual(sent.at(-1), [1170, 858]);
    assert.equal(view.body.offsetHeight + 44, view.visible.height, 'last terminal row and compact input fit above keyboard');
    view.visible.offsetTop += 40; view.listeners.get('scroll')(); scope.mainElementResized();
    assert.equal(sent.length, 5, 'subsequent focus/paste panning does not change terminal rows');
    view.toolbar.offsetHeight = 144; view.observers[0].callback(); scope.mainElementResized();
    assert.deepEqual(sent.at(-1), [1170, (330 - 144) * 3], 'expanded keys also fit with keyboard open');
    view.toolbar.offsetHeight = 44; view.observers[0].callback(); scope.mainElementResized();
    view.visible.height = 740; view.listeners.get('resize')();
    view.flushTimers(); scope.mainElementResized();
    assert.deepEqual(sent.at(-1), [1170, 2088]);
    Object.assign(view.visible, {width: 740, height: 390}); view.listeners.get('resize')();
    view.flushTimers(); scope.mainElementResized();
    assert.deepEqual(sent.at(-1), [2220, 1038]);
    view.visible.height = 200; view.listeners.get('resize')();
    view.change('ssh', connectionStates.DISCONNECTED);
    assert.equal(view.timers.size, 0, 'disconnect cancels pending terminal layout work');
    assert.equal(view.styles.has('--pi4-shell-height'), false);
    view.events.$destroy();
    assert.equal(view.viewportClasses.size, 0);
});

test('expanded toolbar tracks only its extra height without resizing the frozen desktop', () => {
    const view = fixture();
    view.change('vnc');
    assert.equal(view.observers.length, 1);
    const observer = view.observers[0];
    assert.deepEqual(observer.targets, [view.toolbar]);
    assert.equal(view.styles.get('--pi4-toolbar-height'), '44px');
    for (const height of [0, 210, 44]) {
        view.toolbar.offsetHeight = height;
        observer.callback();
        assert.equal(view.styles.get('--pi4-toolbar-height'), '44px');
        assert.equal(view.styles.get('--pi4-desktop-height'), '696px');
        assert.equal(view.styles.get('--pi4-toolbar-extra-height'), Math.max(0, height - 44) + 'px');
    }
    view.events.$destroy();
    assert.equal(observer.disconnected, true);
    assert.deepEqual(observer.targets, []);
    assert.equal(view.listeners.size, 0);
    assert.equal(view.viewportClasses.size, 0);
    assert.equal(view.viewportStyles.size, 0);
    assert.equal(view.styles.size, 0);
    assert.equal(view.windowListeners.size, 0);
});

test('native size sender stays fixed for keyboard/browser bars/panels, resizes on rotation and resets on reconnect', () => {
    const view = fixture();
    view.visible.height = 330; // The native login may leave the OS keyboard open.
    view.change('vnc');
    assert.equal(view.body.offsetHeight, 696, 'first size comes from svh layout, not the keyboard-sized visible area');
    const sent = [], remote = {width: 0, height: 0};
    const scope = {client: {}, $evalAsync() {}};
    const start = upstreamClient.indexOf('$scope.mainElementResized = function');
    const end = upstreamClient.indexOf('// Scroll client display', start);
    assert.ok(start >= 0 && end > start);
    vm.runInNewContext(upstreamClient.slice(start, end), {
        $scope: scope, $window: {devicePixelRatio: 3}, main: view.body,
        ManagedClient: {connect() {}}, updateDisplayScale() {},
        display: {getWidth: () => remote.width, getHeight: () => remote.height},
        client: {sendSize(width, height) { sent.push([width, height]); Object.assign(remote, {width, height}); }}
    });
    scope.mainElementResized();
    assert.deepEqual(sent, [[1170, 2088]]);
    for (const height of [330, 770, 725, 740]) {
        view.visible.height = height;
        view.layout.height = height; // Safari may revise the svh fallback too.
        view.window.innerHeight = height;
        view.listeners.get('resize')();
        view.windowListeners.get('resize')(); view.flush();
        for (const toolbarHeight of [44, 144, 230, 44]) {
            view.toolbar.offsetHeight = toolbarHeight;
            view.observers[0].callback();
            scope.mainElementResized();
        }
    }
    assert.equal(sent.length, 1, 'all height-only changes leave native remote dimensions unchanged');
    view.visible.width = 280; view.listeners.get('resize')(); scope.mainElementResized();
    assert.equal(sent.length, 1, 'pinch/visible width does not resize the remote desktop');
    Object.assign(view.layout, {width: 740, height: 390}); view.window.innerWidth = 740;
    view.windowListeners.get('resize')(); view.flush(); scope.mainElementResized();
    assert.deepEqual(sent.at(-1), [2220, 1038]);
    view.change('vnc', connectionStates.DISCONNECTED);
    Object.assign(view.layout, {width: 390, height: 740}); view.window.innerWidth = 390;
    view.visible.height = 330;
    view.change('vnc'); scope.mainElementResized();
    assert.deepEqual(sent.at(-1), [1170, 2088], 'reconnect discards previous frozen landscape pixels');
});

test('fine pointers and browsers missing required layout support keep native behavior', () => {
    for (const options of [{coarse: false}, {svh: false}, {clip: false}, {observerAvailable: false}, {visibleAvailable: false}]) {
        const view = fixture(options);
        assert.equal(view.observers.length, 0);
        assert.equal(view.classes.size, 0);
        assert.equal(view.styles.size, 0);
        assert.deepEqual(view.events, {});
        assert.equal(view.listeners.size, 0);
    }
});
