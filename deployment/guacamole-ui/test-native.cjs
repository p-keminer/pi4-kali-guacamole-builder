'use strict';

// Execute the pinned upstream login controller, not a rewritten approximation.
// Usage: node test-native.cjs /path/guacamole-1.6.0.war (PYTHON may select Python).
const assert = require('node:assert/strict');
const {test} = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {spawnSync} = require('node:child_process');

const war = process.argv[2] || path.resolve(__dirname, '../../build/evidence/remote-upstream/guacamole-1.6.0.war');
const python = process.env.PYTHON || (process.platform === 'win32' ? 'py' : 'python3');
const args = (process.platform === 'win32' && !process.env.PYTHON) ? ['-3'] : [];
const extraction = spawnSync(python, [...args, '-c', 'import sys,zipfile,json; z=zipfile.ZipFile(sys.argv[1]); print(json.dumps([z.read(p).decode() for p in ["app/login/directives/login.js","app/client/directives/guacClientNotification.js","app/home/templates/home.html","app/form/controllers/passwordFieldController.js","app/form/templates/passwordField.html","guacamole-common-js/modules/Keyboard.js","app/index/controllers/indexController.js","jquery.min.js","app/home/templates/connection.html","app/groupList/types/GroupListItem.js","app/navigation/types/ClientIdentifier.js"]]))', war], {encoding: 'utf8'});
assert.equal(extraction.status, 0, extraction.stderr || extraction.error?.message);
const [upstream, upstreamNotification, upstreamHome, upstreamPasswordController, upstreamPasswordTemplate, upstreamKeyboard, upstreamIndex, upstreamJQuery, upstreamConnection, upstreamGroupListItem, upstreamClientIdentifier] = JSON.parse(extraction.stdout);
const extension = fs.readFileSync(path.join(__dirname, 'resources/pi4.js'), 'utf8');

function invoke(injected, services) {
    return injected.at(-1)(...injected.slice(0, -1).map(name => services[name]));
}

function loginFixture() {
    const definitions = {}, decorators = {}, constants = {};
    const module = {requires: [], directive(name, value) { definitions[name] = value; return this; }, constant(name, value) { constants[name] = value; return this; }, run() { return this; }, config(value) { invoke(value, {$provide: {decorator(name, value) { decorators[name] = value; }}}); return this; }};
    const angular = {module: () => module, extend: Object.assign, forEach: (array, callback) => array.forEach(callback)};
    vm.runInNewContext(upstream, {angular});
    vm.runInNewContext(extension, {angular});
    const native = invoke(definitions.guacLogin, {});
    const watchers = [], groups = [], events = {}, submissions = [];
    const scope = {
        form: [{name: 'username', type: 'USERNAME'}, {name: 'password', type: 'PASSWORD'}], values: {},
        $watch(name, callback) { watchers.push([name, callback]); },
        $watchGroup(names, callback) { groups.push(callback); }
    };
    const services = {
        Error: {Type: {INSUFFICIENT_CREDENTIALS: 'INSUFFICIENT_CREDENTIALS', INVALID_CREDENTIALS: 'INVALID_CREDENTIALS'}},
        Field: {Type: {USERNAME: 'USERNAME'}},
        $location: {search: () => ({username: 'url-must-not-override', destination: 'unchanged'})},
        $rootScope: {$on(name, callback) { events[name] = callback; }},
        $route: {reload() {}}, requestService: {IGNORE() {}},
        authenticationService: {authenticate(params) { submissions.push(params); return Promise.resolve(); }}
    };
    invoke(native.controller, {$scope: scope, $injector: {get: name => services[name]}});
    invoke(decorators.guacLoginDirective, {$delegate: [native], ...constants});
    native.compile().post(scope);
    const digest = () => { watchers.forEach(([name, fn]) => fn(scope[name])); groups.forEach(fn => fn()); };
    digest();
    return {scope, events, submissions, digest, decorators};
}

test('native Guacamole login shows password only, focuses it, and submits the fixed account', () => {
    const {scope, submissions} = loginFixture();
    assert.deepEqual(Array.from(scope.remainingFields, field => field.name), ['password']);
    assert.equal(scope.relevantField.name, 'password');
    assert.equal(scope.isContinuation(), false);
    scope.enteredValues.password = 'fixture-only';
    scope.enteredValues.username = 'not-the-fixed-account';
    scope.login();
    assert.equal(submissions[0].username, 'kali');
    assert.equal(submissions[0].password, 'fixture-only');
    assert.equal(submissions[0].destination, 'unchanged');
});

test('native invalid-password feedback, password clearing and retry are retained', () => {
    const {scope, events, submissions, digest} = loginFixture();
    scope.enteredValues.password = 'wrong';
    scope.login();
    events.guacLoginPending();
    assert.equal(scope.submitted, true);
    events.guacLoginFailed({}, {}, {type: 'INVALID_CREDENTIALS'});
    assert.equal(scope.submitted, false);
    assert.equal(scope.loginError.key, 'LOGIN.ERROR_INVALID_LOGIN');
    assert.equal(scope.enteredValues.password, '');
    assert.equal(scope.enteredValues.username, 'kali');
    digest();
    scope.enteredValues.password = 'fixture-only';
    scope.login();
    assert.equal(submissions.length, 2);
    assert.equal(submissions[1].username, 'kali');
});

test('native route resets recover the fixed user and client credential forms have no decorator', () => {
    const {scope, events, digest, decorators} = loginFixture();
    events.$routeChangeSuccess();
    digest();
    assert.equal(scope.enteredValues.username, 'kali');
    assert.deepEqual(Object.keys(decorators).sort(), ['guacClientDirective', 'guacLoginDirective']);
    assert.equal(decorators.guacClientNotificationDirective, undefined);
    assert.equal(decorators.guacFormDirective, undefined);
});

function connectionFixture(protocol) {
    let definition, update;
    const sent = [], replacements = [], events = {};
    let disconnected = 0;
    vm.runInNewContext(upstreamNotification, {angular: {module: () => ({directive: (_, value) => { definition = value; }})}});
    const scope = {
        client: {id: protocol, protocol, requiredParameters: {username: '', password: ''},
            forms: [{name: 'authentication', fields: [{name: 'username', type: 'TEXT'}, {name: 'password', type: 'PASSWORD'}]}],
            clientState: {connectionState: 'WAITING', statusCode: 0},
            clientProperties: {focused: true}, client: {disconnect() { disconnected++; }}},
        $watchGroup(_, callback) { update = callback; }, $on(name, callback) { events[name] = callback; }
    };
    const states = ['CONNECTING', 'WAITING', 'CONNECTED', 'DISCONNECTED', 'CLIENT_ERROR', 'TUNNEL_ERROR'];
    const services = {
        ManagedClient: {sendArguments: (client, params) => sent.push({client, params})},
        ManagedClientState: {ConnectionState: Object.fromEntries(states.map(state => [state, state]))},
        Protocol: {getNamespace: value => 'PROTOCOL_' + value.toUpperCase()},
        $location: {path: () => '/client', search: () => ({}), url() {}},
        authenticationService: {updateCurrentToken: () => Promise.resolve(), logout: () => Promise.resolve()},
        guacClientManager: {replaceManagedClient(id) { replacements.push(id); return {id}; }},
        guacTranslate: id => Promise.resolve({id}), requestService: {IGNORE() {}, WARN() {}},
        userPageService: {getHomePage: () => Promise.resolve({url: '/'})}
    };
    invoke(invoke(definition, {}).controller, {$scope: scope, $injector: {get: name => services[name]}, $element: {}});
    const refresh = () => update([scope.client.clientState.connectionState, scope.client.requiredParameters, protocol, scope.client.forms]);
    refresh();
    return {scope, sent, replacements, events, refresh, disconnected: () => disconnected};
}

for (const protocol of ['ssh', 'vnc']) test(`native ${protocol} credentials stay empty until entered and submit only connection arguments`, () => {
    const fixture = connectionFixture(protocol);
    const {scope, sent, events} = fixture;
    assert.equal(scope.status.className, 'parameters-required');
    assert.equal(scope.status.formNamespace, 'PROTOCOL_' + protocol.toUpperCase());
    assert.equal(scope.status.formModel.username, '');
    assert.equal(scope.status.formModel.password, '');
    let prevented = 0;
    events.guacBeforeKeydown({preventDefault() { prevented++; }});
    assert.equal(prevented, 1, 'login typing must not reach the desktop behind the dialog');
    scope.status.formModel.username = 'kali';
    scope.status.formModel.password = 'linux-fixture-only';
    scope.status.formSubmitCallback();
    assert.equal(scope.client.requiredParameters, null);
    assert.equal(sent[0].params.username, 'kali');
    assert.equal(sent[0].params.password, 'linux-fixture-only');
});

test('native connection credential cancel disconnects and does not submit', () => {
    const fixture = connectionFixture('ssh');
    fixture.scope.status.actions.find(action => action.name === 'CLIENT.ACTION_CANCEL').callback();
    assert.equal(fixture.disconnected(), 1);
    assert.equal(fixture.sent.length, 0);
    assert.equal(fixture.scope.client.requiredParameters, null);
});

test('native authorization failure offers explicit reconnect without automatic retry', async () => {
    const fixture = connectionFixture('vnc');
    fixture.scope.client.requiredParameters = null;
    fixture.scope.client.clientState = {connectionState: 'CLIENT_ERROR', statusCode: 0x0300};
    fixture.refresh();
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(fixture.scope.status.text.key, 'CLIENT.ERROR_CLIENT_300');
    assert.equal(fixture.scope.status.countdown, null);
    fixture.scope.status.actions.find(action => action.name === 'CLIENT.ACTION_RECONNECT').callback();
    assert.deepEqual(fixture.replacements, ['vnc']);
    assert.equal(fixture.scope.status, false);
});

test('native password visibility button preserves input binding and value with accessible keyboard semantics', () => {
    const runs = [];
    let controller;
    const module = {requires: [], directive() { return this; }, constant() { return this; }, run(value) { runs.push(value); return this; }, config() { return this; }, controller(name, value) { controller = value; return this; }};
    const context = {angular: {module: () => module}};
    vm.runInNewContext(extension, context);
    vm.runInNewContext(upstreamPasswordController, context);
    const passwordPath = 'app/form/templates/passwordField.html';
    const templates = new Map([[passwordPath, upstreamPasswordTemplate]]);
    const services = {
        preferenceService: {}, localStorageService: {},
        $window: {matchMedia: () => ({matches: false})},
        $templateCache: {get: key => templates.get(key), put: (key, value) => templates.set(key, value)}
    };
    invoke(runs[0], services);
    const template = templates.get(passwordPath);
    assert.equal(template.match(/<input\b[^>]*>/)[0], upstreamPasswordTemplate.match(/<input\b[^>]*>/)[0],
        'keep the exact native input, including ng-model, no trimming, focus and disabled state');
    const button = template.match(/<button\b[^>]*>/)[0];
    assert.match(button, /type="button"/, 'native button supports Enter/Space without submitting the credential form');
    assert.match(button, /ng-disabled="disabled"/);
    assert.match(button, /ng-click="togglePassword\(\)"/);
    assert.match(button, /aria-label="{{getTogglePasswordHelpText\(\) \| translate}}"/);
    assert.match(button, / pi4-password-toggle /, 'button uses its scoped native-Space compatibility hook');
    const pressedExpression = button.match(/ng-attr-aria-pressed="{{([^}]+)}}"/)[1];
    const scope = {model: '  fixture-ä-!  '};
    invoke(controller, {$scope: scope});
    const initialValue = scope.model;
    assert.equal(scope.passwordInputType, 'password');
    assert.equal(vm.runInNewContext(pressedExpression, scope), false);
    assert.equal(scope.getTogglePasswordHelpText(), 'FORM.HELP_SHOW_PASSWORD');
    scope.togglePassword();
    assert.equal(scope.passwordInputType, 'text');
    assert.equal(vm.runInNewContext(pressedExpression, scope), true);
    assert.equal(scope.getTogglePasswordHelpText(), 'FORM.HELP_HIDE_PASSWORD');
    assert.equal(scope.model, initialValue);
    scope.togglePassword();
    assert.equal(scope.passwordInputType, 'password');
    assert.equal(scope.model, initialValue);
    invoke(runs[0], services);
    assert.equal(templates.get(passwordPath), template, 'template patch is idempotent');
});

for (const eventLayer of ['native', 'jquery']) test(`Space restores exactly one password click after Guacamole capture cancellation (${eventLayer} events)`, () => {
    const directives = {}, captured = {}, handlers = {}, scopeEvents = {}, remoteKeys = [];
    let controller, clicks = 0;
    const module = {requires: [], directive(name, value) { directives[name] = value; return this; }, constant() { return this; }, run() { return this; }, config() { return this; }, controller(name, value) { controller = value; return this; }};
    const context = vm.createContext({
        angular: {module: () => module}, navigator: {platform: 'Win32'},
        window: {setTimeout() { return 1; }, clearTimeout() {}, setInterval() { return 2; }, clearInterval() {}}
    });
    vm.runInContext(extension, context);
    vm.runInContext(upstreamPasswordController, context);
    vm.runInContext(upstreamKeyboard, context);
    const keyboard = new context.Guacamole.Keyboard({addEventListener(name, handler, capture) {
        if (/^key/.test(name)) assert.equal(capture, true);
        captured[name] = handler;
    }});
    const notification = connectionFixture('ssh');
    context.keyboard = keyboard;
    context.ApplicationState = {READY: 'READY'};
    context.$scope = {applicationState: 'READY', $broadcast(name, ...args) {
        const event = {defaultPrevented: false, preventDefault() { this.defaultPrevented = true; }};
        if (notification.events[name]) notification.events[name](event, ...args);
        if (name === 'guacKeydown' || name === 'guacKeyup') remoteKeys.push(name);
        return event;
    }};
    // Execute the actual index-controller wiring and native notification guards.
    vm.runInContext(upstreamIndex.slice(upstreamIndex.indexOf('keyboard.onkeydown ='),
        upstreamIndex.indexOf('// Release all keys when window loses focus')), context);
    const scope = {model: '  fixture-ä-!  ', $on(name, handler) { scopeEvents[name] = handler; }};
    invoke(controller, {$scope: scope});
    const button = {disabled: false, click() { if (!this.disabled) { clicks++; scope.togglePassword(); } }};
    const element = {0: button, on(name, handler) { handlers[name] = handler; }, off(name, handler) { if (handlers[name] === handler) delete handlers[name]; }};
    // Angular uses the bundled jQuery. Execute its actual Event constructor and
    // prototype, including the native-event default-prevention normalization.
    const jqueryStart = upstreamJQuery.indexOf('ce.Event=function(');
    const jqueryEnd = upstreamJQuery.indexOf(',ce.each({altKey:', jqueryStart);
    assert.ok(jqueryStart >= 0 && jqueryEnd > jqueryStart);
    const jqueryContext = {ce: {extend: Object.assign, expando: 'fixture'}, Ne: () => true, qe: () => false};
    vm.runInNewContext(upstreamJQuery.slice(jqueryStart, jqueryEnd), jqueryContext);
    function dispatch(type, key = ' ', repeat = false, useCapture = true) {
        const event = {type, key, keyCode: key === 'Enter' ? 13 : 32, which: key === 'Enter' ? 13 : 32,
            charCode: key === 'Enter' ? 13 : 32, location: 0, repeat, defaultPrevented: false,
            getModifierState() { return false; }, preventDefault() { this.defaultPrevented = true; }};
        if (useCapture && captured[type]) captured[type](event);
        const delivered = eventLayer === 'jquery' ? new jqueryContext.ce.Event(event, {key}) : event;
        if (eventLayer === 'jquery') {
            assert.equal(delivered.defaultPrevented, undefined);
            assert.equal(delivered.isDefaultPrevented(), event.defaultPrevented);
        }
        if (handlers[type]) handlers[type](delivered);
        // Browser button defaults: Enter activates on down, Space on release.
        if (!event.defaultPrevented && ((key === 'Enter' && type === 'keydown') || (key === ' ' && type === 'keyup')))
            button.click();
        return event;
    }
    const space = (useCapture = true) => {
        dispatch('keydown', ' ', false, useCapture);
        dispatch('keypress', ' ', false, useCapture);
        return dispatch('keyup', ' ', false, useCapture);
    };
    assert.equal(space().defaultPrevented, true, 'upstream capture cancels the Space keyup default');
    assert.equal(clicks, 0, 'reproduce the missing native click before the compatibility hook');
    directives.pi4PasswordToggle().link(scope, element);
    space();
    assert.equal(clicks, 1);
    assert.equal(scope.passwordInputType, 'text');
    dispatch('keydown'); dispatch('keydown', ' ', true); dispatch('keypress'); dispatch('keyup');
    assert.equal(clicks, 2, 'holding Space still activates only on release');
    assert.equal(scope.passwordInputType, 'password');
    dispatch('keydown', 'Enter'); dispatch('keyup', 'Enter');
    assert.equal(clicks, 3, 'Enter retains native activation without an extra toggle');
    space(false);
    assert.equal(clicks, 4, 'without capture cancellation native Space is not duplicated');
    button.disabled = true;
    space();
    assert.equal(clicks, 4);
    button.disabled = false;
    dispatch('keydown'); handlers.blur(); dispatch('keyup');
    assert.equal(clicks, 4, 'moving focus away cancels a pending Space activation');
    assert.equal(scope.model, '  fixture-ä-!  ');
    assert.deepEqual(remoteKeys, [], 'credential dialog still suppresses all remote key events');
    scopeEvents.$destroy();
    assert.deepEqual(Object.keys(handlers), [], 'destroying the field removes local handlers');
    keyboard.reset();
});

test('Home keeps native access links and history while adding the persistent session launchers', () => {
    const runs = [];
    const module = {requires: [], factory() { return this; }, directive() { return this; }, constant() { return this; }, run(value) { runs.push(value); return this; }, config() { return this; }};
    vm.runInNewContext(extension, {angular: {module: () => module}});
    vm.runInNewContext(fs.readFileSync(path.join(__dirname, 'resources/sessions.js'), 'utf8'), {angular: {module: () => module}});
    const homePath = 'app/home/templates/home.html';
    const connectionPath = 'app/home/templates/connection.html';
    const templates = new Map([[homePath, upstreamHome], [connectionPath, upstreamConnection]]);
    const storage = new Map([['GUAC_RECENT_CONNECTIONS', 'preserved-history']]);
    const services = {
        preferenceService: {}, localStorageService: storage,
        $window: {matchMedia: () => ({matches: false}), addEventListener() {}},
        $document: [{addEventListener() {}}], guacClientManager: {getManagedClients: () => ({})},
        ManagedClient: {updateThumbnail() { assert.fail('Home initialization must not capture a display'); }},
        $templateCache: {get: key => templates.get(key), put: (key, value) => templates.set(key, value)}
    };
    runs.forEach(run => invoke(run, services));
    const home = templates.get(homePath);
    assert.ok(!home.includes('guac-group-list-filter'));
    assert.ok(!home.includes('filteredRootConnectionGroups'));
    assert.match(home, /<guac-group-list\s+connection-groups="rootConnectionGroups"/);
    assert.ok(!home.includes('guac-recent-connections'));
    assert.ok(!home.includes('section-header-recent-connections'));
    assert.equal((home.match(/<guac-user-menu>/g) || []).length, 1);
    assert.equal(storage.get('GUAC_RECENT_CONNECTIONS'), 'preserved-history');
    const connection = templates.get(connectionPath);
    assert.ok(connection.includes('ng-href="{{ item.getClientURL() }}"'));
    assert.equal(connection, upstreamConnection.replace('class="home-connection"',
        'class="home-connection" pi4-session-launcher')
        + '<pi4-active-sessions item="item"></pi4-active-sessions>');

    // Use Guacamole's actual identity/URL generators, including datasource.
    const factories = {}, types = {};
    const angular = {module: () => ({factory(name, value) { factories[name] = value; }})};
    vm.runInNewContext(upstreamClientIdentifier, {angular});
    vm.runInNewContext(upstreamGroupListItem, {angular});
    const injector = {get(name) {
        if (name === '$window') return {btoa: value => Buffer.from(value, 'binary').toString('base64')};
        if (name === 'authenticationService') return {};
        if (name === 'ConnectionGroup') return {};
        return types[name];
    }};
    types.ClientIdentifier = invoke(factories.ClientIdentifier, {$injector: injector});
    types.GroupListItem = invoke(factories.GroupListItem, {$injector: injector});
    const make = (identifier, dataSource = 'xml') => new types.GroupListItem({
        type: 'connection', dataSource, identifier, name: identifier});
    const target = item => 'pi4-access-' + item.getClientIdentifier();
    const desktop = make('Desktop'), shell = make('Shell');
    assert.notEqual(target(desktop), target(shell));
    assert.equal(target(make('Desktop')), target(desktop));
    assert.notEqual(target(make('Desktop', 'another-source')), target(desktop));
    for (const item of [desktop, shell]) {
        assert.match(target(item), /^pi4-access-[A-Za-z0-9_-]+$/);
        const address = new URL(item.getClientURL(), 'https://pi4/remote/');
        assert.equal(address.origin, 'https://pi4');
        assert.equal(address.pathname, '/remote/');
        assert.match(address.hash, /^#\/client\//);
    }
    runs.forEach(run => invoke(run, services));
    assert.equal(templates.get(homePath), home);
    assert.equal(templates.get(connectionPath), connection);
});
