'use strict';

const assert = require('node:assert/strict');
const {test} = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const resources = path.join(__dirname, 'resources');
const source = fs.readFileSync(path.join(resources, 'pi4.js'), 'utf8');

function load() {
    const module = {requires: [], runs: [], configs: [], directives: {}, constants: {}};
    module.constant = (name, value) => { module.constants[name] = value; return module; };
    module.directive = (name, value) => { module.directives[name] = value; return module; };
    module.run = value => { module.runs.push(value); return module; };
    module.config = value => { module.configs.push(value); return module; };
    vm.runInNewContext(source, {angular: {module: () => module}});
    return module;
}

function invoke(injected, services) {
    return injected.at(-1)(...injected.slice(0, -1).map(name => {
        assert.ok(name in services, `Missing dependency ${name}`);
        return services[name];
    }));
}

function runDefaults(coarse, previous = {}) {
    const module = load();
    const stored = new Map();
    const templates = new Map([['app/client/templates/client.html', '<menu><guac-clipboard></guac-clipboard></menu>']]);
    const preferences = {preferences: {...previous}, inputMethods: {TEXT: 'text'}, saves: 0, save() { this.saves++; }};
    const services = {
        preferenceService: preferences,
        localStorageService: {getItem: key => stored.get(key), setItem: (key, value) => stored.set(key, value)},
        $window: {matchMedia: () => ({matches: coarse})},
        $templateCache: {get: key => templates.get(key), put: (key, value) => templates.set(key, value)}
    };
    invoke(module.runs[0], services);
    return {module, services, templates, preferences};
}

function clientScope(protocol, coarse, originalCompile) {
    const module = load();
    const decorators = {};
    invoke(module.configs[0], {$provide: {decorator: (name, value) => { decorators[name] = value; }}});
    const native = {compile: originalCompile};
    invoke(decorators.guacClientDirective, {$delegate: [native], $window: {matchMedia: () => ({matches: coarse})}});
    const handlers = {};
    const keys = [];
    const client = {sendKeyEvent: (...args) => keys.push(args)};
    const scope = {
        client: {protocol, client}, emulateAbsoluteMouse: 'unchanged',
        $watch: (name, callback) => { assert.equal(name, 'client.protocol'); callback(protocol); },
        $on: (name, callback) => { handlers[name] = callback; }
    };
    const link = native.compile();
    if (link.pre) link.pre(scope);
    link.post(scope);
    return {scope, keys, handlers, client};
}

test('phone defaults are applied once and subsequent user preference survives', () => {
    const result = runDefaults(true);
    assert.equal(result.preferences.preferences.inputMethod, 'text');
    assert.equal(result.preferences.preferences.emulateAbsoluteMouse, false);
    result.preferences.preferences.inputMethod = 'keyboard';
    result.preferences.preferences.emulateAbsoluteMouse = true;
    invoke(result.module.runs[0], result.services);
    assert.equal(result.preferences.preferences.inputMethod, 'keyboard');
    assert.equal(result.preferences.preferences.emulateAbsoluteMouse, true);
    assert.equal(result.preferences.saves, 1);
});

test('desktop input preferences are not overwritten', () => {
    const result = runDefaults(false, {inputMethod: 'none', emulateAbsoluteMouse: true});
    assert.equal(result.preferences.preferences.inputMethod, 'none');
    assert.equal(result.preferences.preferences.emulateAbsoluteMouse, true);
    assert.equal(result.preferences.saves, 0);
});

test('clipboard editor is instantiated only after the explicit action', () => {
    const result = runDefaults(true);
    const template = result.templates.get('app/client/templates/client.html');
    assert.ok(template.includes('<guac-clipboard ng-if="pi4Clipboard.open">'));
    assert.ok(template.includes('pi4Clipboard = {open: false}'));
    assert.ok(template.includes('ng-click="pi4Clipboard.open = true"'));
    invoke(result.module.runs[0], result.services);
    assert.equal(result.templates.get('app/client/templates/client.html'), template);
});

test('neither SSH nor VNC overrides the shared native mouse preference', () => {
    assert.equal(clientScope('ssh', true).scope.emulateAbsoluteMouse, 'unchanged');
    assert.equal(clientScope('vnc', true).scope.emulateAbsoluteMouse, 'unchanged');
    assert.equal(clientScope('ssh', false).scope.emulateAbsoluteMouse, 'unchanged');
});

test('scroll history keys affect only the corresponding SSH client', () => {
    const shell = clientScope('ssh', true);
    const scroll = shell.handlers.guacClientMouseDown;
    scroll({}, {state: {up: true}}, {});
    scroll({}, {state: {left: true}}, shell.client);
    assert.deepEqual(shell.keys, []);
    scroll({}, {state: {up: true}}, shell.client);
    scroll({}, {state: {down: true}}, shell.client);
    assert.deepEqual(shell.keys, [
        [1, 0xffe9], [1, 0xff55], [0, 0xff55], [0, 0xffe9],
        [1, 0xffe9], [1, 0xff56], [0, 0xff56], [0, 0xffe9]
    ]);
    const desktop = clientScope('vnc', true);
    desktop.handlers.guacClientMouseDown({}, {state: {up: true}}, desktop.client);
    assert.deepEqual(desktop.keys, []);
});

test('native directive pre and post linking remain intact', () => {
    const calls = [];
    clientScope('ssh', true, () => ({pre: () => calls.push('pre'), post: () => calls.push('post')}));
    clientScope('vnc', true, () => () => calls.push('function'));
    assert.deepEqual(calls, ['pre', 'post', 'function']);
});

test('language selection uses the existing preference service', async () => {
    const module = load();
    let language = 'de-DE';
    const preferences = {preferences: {}, saves: 0, save() { this.saves++; }};
    const directive = invoke(module.directives.pi4Language, {
        preferenceService: preferences,
        $translate: {use(value) { if (value) { language = value; return Promise.resolve(); } return language; }}
    });
    const scope = {};
    directive.link(scope);
    assert.equal(scope.active('de'), true);
    scope.choose('en');
    await Promise.resolve();
    assert.equal(preferences.preferences.language, 'en');
    assert.equal(preferences.saves, 1);
});

test('extension contains all declared local resources and matching translations', () => {
    const manifest = JSON.parse(fs.readFileSync(path.join(resources, 'guac-manifest.json'), 'utf8'));
    assert.equal(manifest.authProviders, undefined);
    const entries = [...manifest.js, ...manifest.css, ...manifest.html, ...manifest.translations, ...Object.keys(manifest.resources)];
    for (const entry of entries) {
        assert.ok(!entry.includes('..') && !path.isAbsolute(entry));
        assert.ok(fs.statSync(path.join(resources, entry)).isFile(), entry);
    }
    const german = JSON.parse(fs.readFileSync(path.join(resources, 'translations/de.json'), 'utf8'));
    const english = JSON.parse(fs.readFileSync(path.join(resources, 'translations/en.json'), 'utf8'));
    for (const namespace of ['HOME', 'PI4']) {
        assert.deepEqual(Object.keys(german[namespace]).sort(), Object.keys(english[namespace]).sort());
        for (const labels of [german[namespace], english[namespace]])
            assert.ok(Object.values(labels).every(value => typeof value === 'string' && value.trim()));
    }
    const code = [source, ...manifest.html.map(file => fs.readFileSync(path.join(resources, file), 'utf8'))].join('\n');
    for (const match of code.matchAll(/PI4\.([A-Z_]+)/g)) assert.equal(typeof german.PI4[match[1]], 'string', match[0]);
    assert.ok(!code.includes('api/session/ext/maintenance'));
});
