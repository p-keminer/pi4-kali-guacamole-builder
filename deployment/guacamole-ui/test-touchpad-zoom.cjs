'use strict';

// Run the pinned native Touchpad state machine, output handler and pinch math.
// This checks event/timer behavior; physical iPhone gestures still need testing.
const assert = require('node:assert/strict');
const {test} = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {createHash} = require('node:crypto');
const {spawnSync} = require('node:child_process');

const war = process.argv[2] || path.resolve(__dirname, '../../build/evidence/remote-upstream/guacamole-1.6.0.war');
assert.equal(createHash('sha256').update(fs.readFileSync(war)).digest('hex'),
    'b41ceb1e2df010b54db563e0b00edb8d5fe9f073c6168462e4c978df0fc6e716');
const python = process.env.PYTHON || (process.platform === 'win32' ? 'py' : 'python3');
const args = process.platform === 'win32' && !process.env.PYTHON ? ['-3'] : [];
const extracted = spawnSync(python, [...args, '-c',
    'import sys,zipfile,json; z=zipfile.ZipFile(sys.argv[1]); print(json.dumps([z.read(p).decode() for p in ["guacamole-common-js/modules/Event.js","guacamole-common-js/modules/Position.js","guacamole-common-js/modules/Mouse.js","app/client/directives/guacClient.js"]]))', war], {encoding: 'utf8'});
assert.equal(extracted.status, 0, extracted.stderr || extracted.error?.message);
const [eventSource, positionSource, mouseSource, clientSource] = JSON.parse(extracted.stdout);
const extension = fs.readFileSync(path.join(__dirname, 'resources/touchpad-zoom.js'), 'utf8');
const nativeFunction = name => {
    const start = clientSource.indexOf(`function ${name}(`);
    assert.notEqual(start, -1);
    const end = clientSource.indexOf('\n        };', start);
    return clientSource.slice(start, end + '\n        }'.length);
};

function invoke(definition, services, receiver) {
    return definition.at(-1).apply(receiver, definition.slice(0, -1).map(name => {
        assert.ok(name in services, `missing ${name}`); return services[name];
    }));
}

class Element {
    constructor() { this.listeners = []; this.offsetWidth = 1200; this.offsetHeight = 900; }
    addEventListener(name, fn, capture = false) { this.listeners.push({name, fn, capture}); }
    removeEventListener(name, fn, capture = false) {
        this.listeners = this.listeners.filter(item => item.name !== name || item.fn !== fn || item.capture !== capture);
    }
    fire(name, coordinates) {
        const event = {touches: coordinates.map(([x, y], identifier) => ({clientX: x, clientY: y, identifier})),
            preventDefault() { this.defaultPrevented = true; },
            stopPropagation() { this.propagationStopped = true; }};
        // stopPropagation does not skip other listeners on the same target.
        for (const capture of [true, false]) for (const item of [...this.listeners])
            if (item.name === name && item.capture === capture) item.fn.call(this, event);
        return event;
    }
}

function fixture({coarse = true, protocol = 'vnc', absolute = false, multiTouch = 0, fail = false} = {}) {
    const callbacks = {}, definitions = {}, timers = new Map();
    const sent = [], output = {scrollCalls: 0, digests: 0};
    let config, decorator, now = 1000, timerId = 0, pad, other, nativeCalls = 0;
    const module = {factory(name, definition) { definitions[name] = definition; return this; },
        config(definition) { config = definition; return this; }};
    const window = {devicePixelRatio: 1, matchMedia: () => ({matches: coarse}),
        setTimeout(fn, delay) { timers.set(++timerId, {fn, due: now + delay}); return timerId; },
        clearTimeout(id) { timers.delete(id); }};
    const properties = {scale: 1, minScale: 0.5, maxScale: 3, scrollLeft: 0, scrollTop: 0, autoFit: true};
    const scope = {client: {protocol, multiTouchSupport: multiTouch, clientProperties: properties},
        emulateAbsoluteMouse: absolute, $root: {$$phase: null},
        $on(name, callback) { callbacks[name] = callback; },
        $apply(fn) { this.$root.$$phase = '$apply'; try { fn(); } finally { this.$root.$$phase = null; }
            assert.equal(this.emulateAbsoluteMouse, absolute, 'mode restored before digest'); output.digests++; }};
    const context = vm.createContext({window, document: {}, angular: {module: () => module},
        Date: class extends Date { constructor() { super(now); } },
        $scope: scope, display: {showCursor() {}}, client: {sendMouseState(state) { sent.push({...state}); }},
        scrollToMouse() { output.scrollCalls++; }, $rootScope: {$broadcast() {}}, getMouseEventName: event => event.type});
    for (const source of [eventSource, positionSource, mouseSource]) vm.runInContext(source, context);
    window.Guacamole = context.Guacamole;
    const Original = context.Guacamole.Mouse.Touchpad;
    vm.runInContext(`let initialScale = null, initialCenterX = 0, initialCenterY = 0;
        $scope.clientPinch = ${nativeFunction('clientPinch')};
        var nativeOutput = ${nativeFunction('handleEmulatedMouseEvent')};`, context);
    vm.runInContext(extension, context);
    const attach = definitions.pi4TouchpadZoom();
    invoke(config, {$provide: {decorator(name, value) { assert.equal(name, 'guacClientDirective'); decorator = value; }}});
    const display = new Element(), otherDisplay = new Element();
    const controller = ['$scope', '$element', function () {
        nativeCalls++;
        other = new context.Guacamole.Mouse.Touchpad(otherDisplay);
        pad = new context.Guacamole.Mouse.Touchpad(display);
        if (!absolute && !multiTouch) pad.onEach(['mousedown', 'mousemove', 'mouseup'], context.nativeOutput);
        if (fail) throw new Error('controller failed');
    }];
    const compile = () => {};
    const directive = {controller, compile};
    invoke(decorator, {$delegate: [directive], $injector: {invoke: (fn, receiver, locals) => invoke(fn, locals, receiver)},
        $window: window, pi4TouchpadZoom: attach});
    let failure;
    try { invoke(directive.controller, {$scope: scope, $element: {find: () => [display]}}); }
    catch (error) { failure = error; }
    assert.equal(context.Guacamole.Mouse.Touchpad, Original, 'constructor restored');
    assert.equal(Object.hasOwn(display, 'addEventListener'), false, 'temporary DOM hook removed');
    assert.equal(directive.compile, compile, 'other decorators retained');
    assert.equal(nativeCalls, 1);
    assert.equal(otherDisplay.listeners.length, 3, 'unrelated instance has only its native handlers');
    const tick = amount => {
        now += amount;
        for (const [id, timer] of [...timers]) if (timer.due <= now) { timers.delete(id); timer.fn(); }
    };
    return {scope, properties, display, pad, sent, output, timers, failure, callbacks, tick,
        fire(name, points, delay = 20) { tick(delay); return display.fire('touch' + name, points); },
        destroy() { callbacks.$destroy?.(); }};
}

function pinch(view, axis = 'vertical') {
    const points = axis === 'horizontal' ? [[[100, 100], [200, 100]], [[80, 100], [220, 100]]]
        : [[[100, 100], [100, 200]], [[100, 80], [100, 220]]];
    view.fire('start', points[0]); view.fire('move', points[1]);
}

test('native relative movement, left tap, right tap and parallel wheel scrolling remain intact', () => {
    const view = fixture();
    view.fire('start', [[100, 100]]); view.fire('move', [[120, 115]]); view.fire('end', []);
    assert.equal(view.sent.length, 1); assert.ok(view.sent[0].x > 0 && view.sent[0].y > 0);
    view.fire('start', [[100, 100]]); view.fire('end', []); view.tick(300);
    assert.deepEqual(view.sent.slice(-2).map(state => state.left), [true, false]);
    view.fire('start', [[100, 100], [200, 100]]); view.fire('end', []); view.tick(300);
    assert.deepEqual(view.sent.slice(-2).map(state => state.right), [true, false]);
    view.fire('start', [[100, 100], [200, 100]]);
    view.fire('move', [[100, 112], [200, 112]]); view.fire('move', [[100, 130], [200, 130]]);
    // Once scrolling is selected, a later spread must not also zoom.
    view.fire('move', [[80, 160], [220, 160]]); view.fire('end', []); view.tick(300);
    assert.deepEqual(view.sent.slice(-4).map(state => state.down), [true, false, true, false]);
    assert.equal(view.properties.scale, 1); assert.equal(view.timers.size, 0);
});

test('horizontal and vertical pinches use native zoom without remote wheel events or cursor scrolling', () => {
    for (const axis of ['horizontal', 'vertical']) {
        const view = fixture(); pinch(view, axis);
        assert.equal(view.properties.scale, 1.4); assert.equal(view.properties.autoFit, false);
        assert.equal(view.sent.length, 0); assert.equal(view.output.scrollCalls, 0);
        view.fire('end', []);
        assert.equal(view.pad.clickMoveThreshold, 10); assert.equal(view.timers.size, 0);
        // A second gesture starts from the new scale (native initialScale reset).
        pinch(view, axis); assert.ok(Math.abs(view.properties.scale - 1.96) < 1e-12);
        view.fire('end', []); view.tick(300); assert.equal(view.sent.length, 0);
    }
});

test('asymmetric pinch cannot become a native tap when its first finger did not move', () => {
    const view = fixture();
    view.fire('start', [[100, 100], [200, 100]]); view.fire('move', [[100, 100], [240, 100]]);
    assert.equal(view.properties.scale, 1.4); view.fire('end', []); view.tick(300);
    assert.equal(view.sent.length, 0); assert.equal(view.timers.size, 0);
    view.fire('start', [[100, 100]]); view.fire('end', []); view.tick(300);
    assert.deepEqual(view.sent.map(state => state.left), [true, false]);
});

test('a remaining finger or added third finger cannot leak clicks or scrolling after pinch', () => {
    for (const third of [false, true]) {
        const view = fixture(); pinch(view);
        if (third) view.fire('start', [[100, 80], [100, 220], [200, 100]]);
        view.fire('end', [[100, 80]]); view.fire('move', [[100, 150]]); view.fire('end', []); view.tick(300);
        assert.equal(view.sent.length, 0); assert.equal(view.timers.size, 0);
        view.fire('start', [[100, 100]]); view.fire('move', [[120, 100]]); view.fire('end', []);
        assert.equal(view.sent.length, 1); assert.ok(Number.isFinite(view.sent[0].x));
    }
});

test('claiming a pinch releases an existing native drag exactly once', () => {
    const view = fixture();
    view.fire('start', [[100, 100]]); view.fire('end', []);
    assert.equal(view.pad.currentState.left, true);
    view.fire('start', [[100, 100]]); view.fire('start', [[100, 100], [100, 200]]);
    view.fire('move', [[100, 80], [100, 220]]); view.fire('end', []); view.tick(300);
    assert.deepEqual(view.sent.map(state => state.left), [true, false]);
    assert.equal(view.pad.currentState.left, false); assert.equal(view.timers.size, 0);
});

test('cancel clears private native gesture state and allows the very next tap', () => {
    const view = fixture(); pinch(view); view.fire('cancel', []);
    assert.equal(view.pad.clickMoveThreshold, 10); assert.equal(view.timers.size, 0);
    view.fire('start', [[500, 500]]); view.fire('end', []); view.tick(300);
    assert.deepEqual(view.sent.map(state => state.left), [true, false]);
    // Also clear a pending native click-release timer on cancellation.
    view.fire('start', [[500, 500]]); view.fire('end', []); assert.equal(view.timers.size, 1);
    view.fire('cancel', []); assert.equal(view.timers.size, 0); assert.equal(view.pad.currentState.left, false);
});

test('destroy restores instance behavior, threshold, listeners and cancels native tap timers', () => {
    for (const active of ['pinch', 'tap']) {
        const view = fixture();
        if (active === 'pinch') pinch(view);
        else { view.fire('start', [[100, 100]]); view.fire('end', []); }
        view.scope.$root.$$phase = '$destroy'; view.destroy();
        assert.equal(view.pad.clickMoveThreshold, 10); assert.equal(view.timers.size, 0);
        assert.equal(view.display.listeners.length, 3, 'only native listeners remain');
        const before = view.sent.length; view.pad.press('right'); view.pad.release('right');
        assert.equal(view.sent.length, before + 2, 'native dispatch restored');
    }
});

test('native modes, fine pointers and controller failures do not retain constructor hooks', () => {
    for (const options of [{protocol: 'ssh'}, {absolute: true}, {multiTouch: 1}, {multiTouch: 2}, {coarse: false}]) {
        const view = fixture(options); pinch(view); view.fire('end', []); view.tick(300);
        assert.equal(view.properties.scale, 1);
        assert.equal(view.pad.clickMoveThreshold, 10);
        if (options.protocol === 'ssh' || options.coarse === false)
            assert.deepEqual(view.sent.map(state => state.up), [true, false]);
        if (options.coarse === false) assert.equal(view.display.listeners.length, 3);
    }
    const view = fixture({fail: true}); assert.match(view.failure.message, /controller failed/);
    assert.equal(view.display.listeners.length, 3, 'no adapter installed after controller exception');
});
