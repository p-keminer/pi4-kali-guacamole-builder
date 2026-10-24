'use strict';

// Keep native clipboard transport. Copy uses received selection, never Ctrl+C.
angular.module('pi4Ui').factory('pi4ClipboardState', ['$rootScope', function (root) {
    var state = {data: null, remote: {}, pressed: {}};
    root.$on('guacClipboard', function (event, data) {
        state.data = data;
        if (data.source) state.remote[data.source] = data;
    });
    root.$on('guacSyntheticKeydown', function (event, key) { state.pressed[key] = true; });
    root.$on('guacSyntheticKeyup', function (event, key) { delete state.pressed[key]; });
    return state;
}]);

angular.module('pi4Ui').directive('pi4ClipboardAction', ['$rootScope', '$window', function (root, window) {
    return {restrict: 'A', link: function (scope, element) {
        var isActivation = function (event) { return event.key === ' ' || event.key === 'Spacebar' || event.key === 'Enter'; };
        var down = function (event) {
            if (!isActivation(event)) return;
            event.preventDefault();
            // jQuery exposes repeat only through the original DOM event.
            if (!(event.originalEvent || event).repeat && !element[0].disabled) element[0].click();
        };
        var up = function (event) { if (isActivation(event)) event.preventDefault(); };
        var mouse = function (event) { event.preventDefault(); };
        var guard = function (event, key) {
            if (window.document.activeElement === element[0] && (key === 32 || key === 65293)) event.preventDefault();
        };
        var offDown = root.$on('guacBeforeKeydown', guard), offUp = root.$on('guacBeforeKeyup', guard);
        element.on('mousedown', mouse); element.on('keydown', down); element.on('keyup', up);
        scope.$on('$destroy', function () {
            element.off('mousedown', mouse); element.off('keydown', down); element.off('keyup', up);
            offDown(); offUp();
        });
    }};
}]);

angular.module('pi4Ui').directive('pi4ClipboardButton', function () {
    return {restrict: 'E', replace: true,
        template: '<div class="pi4-input-actions">'
            + '<button type="button" class="pi4-keys-toggle" pi4-clipboard-action ng-click="pi4ToggleKeys()" ng-attr-aria-expanded="{{pi4Clipboard.keys}}" aria-label="{{(pi4Clipboard.keys ? \'PI4.HIDE_KEYS\' : \'PI4.SHOW_KEYS\') | translate}}" title="{{(pi4Clipboard.keys ? \'PI4.HIDE_KEYS\' : \'PI4.SHOW_KEYS\') | translate}}"><span aria-hidden="true"></span></button>'
            + '<pi4-clipboard-actions pi4-copy-only></pi4-clipboard-actions></div>',
        link: function (scope) {
            scope.pi4Clipboard = {keys: false};
            scope.pi4ToggleKeys = function () {
                scope.pi4Clipboard.keys = !scope.pi4Clipboard.keys;
            };
        }};
});

angular.module('pi4Ui').directive('pi4ClipboardActions', ['$rootScope', '$window', 'clipboardService',
    'ClipboardData', 'ManagedClient', 'guacClientManager', 'pi4ClipboardState',
    function (root, window, clipboard, ClipboardData, ManagedClient, clients, state) {
        return {restrict: 'E', replace: true,
            template: function (element, attrs) {
                var status = '<p role="status" ng-if="pi4ClipboardMessage">{{pi4ClipboardMessage | translate}}</p>';
                // Lucide clipboard icon; see icons/LICENSE. The toolbar copies
                // directly; native textarea Paste remains the input path.
                if (attrs.pi4CopyOnly !== undefined) return '<div class="pi4-clipboard-actions pi4-copy-action"><button type="button" pi4-clipboard-action ng-click="pi4Copy()" aria-label="{{\'PI4.COPY\' | translate}}" title="{{\'PI4.COPY\' | translate}}"><svg aria-hidden="true" focusable="false" xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect width="8" height="4" x="8" y="2" rx="1" ry="1"></rect><path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"></path></svg></button>' + status + '</div>';
                return '<div class="pi4-clipboard-actions"><div class="buttons"><button type="button" pi4-clipboard-action ng-click="pi4Copy()">{{\'PI4.COPY\' | translate}}</button><button type="button" pi4-clipboard-action ng-click="pi4Paste()">{{\'PI4.PASTE\' | translate}}</button><button type="button" pi4-clipboard-action ng-if="pi4IsShell()" ng-click="pi4SendToShell()">{{\'PI4.PASTE_IN_SHELL\' | translate}}</button></div>' + status + '</div>';
            },
            link: function (scope, element) {
                var field = element[0].parentNode.querySelector('textarea.clipboard');
                // The optional native settings editor remains a local field.
                var guard = function (event) {
                    if (field && window.document.activeElement === field) event.preventDefault();
                };
                var offDown = root.$on('guacBeforeKeydown', guard), offUp = root.$on('guacBeforeKeyup', guard);
                var messageTimer = null, reportGeneration = 0, destroyed = false;
                var cancelMessageTimer = function () {
                    if (messageTimer !== null) window.clearTimeout(messageTimer);
                    messageTimer = null;
                };
                scope.$on('$destroy', function () {
                    destroyed = true;
                    reportGeneration++;
                    cancelMessageTimer();
                    offDown(); offUp();
                });
                var focused = function () {
                    // Detached native groups retain their own focus flags.
                    // Only the currently displayed group can own these actions.
                    var groups = clients.getManagedClientGroups().filter(function (group) { return group.attached; });
                    if (groups.length !== 1) return;
                    var selected = groups[0].clients.filter(function (client) { return client.clientProperties.focused; });
                    return selected.length === 1 ? selected[0] : undefined;
                };
                var beginReport = function () {
                    var generation = ++reportGeneration;
                    cancelMessageTimer();
                    scope.pi4ClipboardMessage = '';
                    return function (key) {
                        if (destroyed || generation !== reportGeneration) return;
                        scope.$evalAsync(function () {
                            if (destroyed || generation !== reportGeneration) return;
                            scope.pi4ClipboardMessage = key;
                            // Only successful Copy is a transient confirmation.
                            // A newer action owns its own status and deadline.
                            if (key === 'PI4.COPIED') messageTimer = window.setTimeout(function () {
                                if (destroyed || generation !== reportGeneration) return;
                                messageTimer = null;
                                scope.$evalAsync(function () {
                                    if (!destroyed && generation === reportGeneration)
                                        scope.pi4ClipboardMessage = '';
                                });
                            }, 2000);
                        });
                    };
                };
                scope.contentsShown = true;
                scope.pi4IsShell = function () { var client = focused(); return client && client.protocol === 'ssh'; };
                scope.pi4Copy = function () {
                    var report = beginReport();
                    if (!field) {
                        var client = focused(), selection = client && state.remote[client.id];
                        if (!selection || typeof selection.data !== 'string' || !selection.data.length) {
                            report('PI4.SELECT_TEXT'); return;
                        }
                        // Copy on the Pi even when the browser cannot access
                        // the device clipboard. Source must be removed to set
                        // CLIPBOARD as well as the received PRIMARY selection.
                        try {
                            ManagedClient.setClipboard(client, new ClipboardData({type: 'text/plain', data: selection.data}));
                        } catch (ignore) { report('PI4.COPY_FAILED'); return; }
                        try {
                            if (window.navigator.clipboard && window.navigator.clipboard.writeText) {
                                window.navigator.clipboard.writeText(selection.data).then(function () { report('PI4.COPIED'); },
                                    function () { report('PI4.COPIED_DEVICE_UNAVAILABLE'); });
                                return;
                            }
                        } catch (ignore) {}
                        report('PI4.COPIED_DEVICE_UNAVAILABLE'); return;
                    }
                    try {
                        if (window.navigator.clipboard && window.navigator.clipboard.writeText) {
                            window.navigator.clipboard.writeText(field.value).catch(function () { report('PI4.COPY_MANUALLY'); });
                            return;
                        }
                    } catch (ignore) {}
                    field.focus(); field.select();
                    try { if (window.document.execCommand('copy')) return; } catch (ignore) {}
                    report('PI4.COPY_MANUALLY');
                };
                scope.pi4Paste = function () {
                    if (!field) return;
                    var report = beginReport();
                    try {
                        if (window.navigator.clipboard && window.navigator.clipboard.readText) {
                            window.navigator.clipboard.readText().then(function (text) {
                                clipboard.setClipboard(new ClipboardData({type: 'text/plain', data: text}));
                            }, function () { report('PI4.PASTE_MANUALLY'); });
                            return;
                        }
                    } catch (ignore) {}
                    field.focus(); report('PI4.PASTE_MANUALLY');
                };
                scope.pi4SendToShell = function () {
                    if (!field) return;
                    var client = focused();
                    if (!client || client.protocol !== 'ssh') return;
                    // Native StringWriter queues clipboard data before the keys.
                    ManagedClient.setClipboard(client, new ClipboardData({type: 'text/plain', data: field.value}));
                    var ctrl = state.pressed[65507] || state.pressed[65508];
                    var shift = state.pressed[65505] || state.pressed[65506];
                    if (!ctrl) root.$broadcast('guacSyntheticKeydown', 65507);
                    if (!shift) root.$broadcast('guacSyntheticKeydown', 65505);
                    root.$broadcast('guacSyntheticKeydown', 86);
                    root.$broadcast('guacSyntheticKeyup', 86);
                    if (!shift) root.$broadcast('guacSyntheticKeyup', 65505);
                    if (!ctrl) root.$broadcast('guacSyntheticKeyup', 65507);
                };
            }};
    }]);

angular.module('pi4Ui').config(['$provide', function (provide) {
    provide.decorator('guacClipboardDirective', ['$delegate', '$injector', '$q', 'clipboardService', 'pi4ClipboardState',
        function (directives, injector, q, clipboard, state) {
            var directive = directives[0], nativeController = directive.controller;
            directive.controller = ['$scope', '$element', function (scope, element) {
                // Preserve received remote text instead of replacing it with an
                // OS read when opening the native editor. Its controller calls
                // getClipboard synchronously; immediately restore the service.
                var get = clipboard.getClipboard;
                if (state.data) clipboard.getClipboard = function () { return q.when(state.data); };
                try { injector.invoke(nativeController, this, {$scope: scope, $element: element}); }
                finally { clipboard.getClipboard = get; }
            }];
            return directives;
        }]);
}]);

angular.module('pi4Ui').run(['$templateCache', 'pi4ClipboardState', function (templates, state) {
    var key = 'app/textInput/templates/guacTextInput.html', input = templates.get(key);
    // Use Guacamole's native home route, which resolves through userPageService.
    // This changes the view only; it never deletes a server session or logs out.
    var home = '<a class="button pi4-home-link" href="#/" pi4-clipboard-action aria-label="{{\'PI4.BACK_TO_HOME\' | translate}}" title="{{\'PI4.BACK_TO_HOME\' | translate}}"><span aria-hidden="true"></span></a>';
    if (typeof input === 'string') templates.put(key, input
        .replace('<div class="text-input-field">', '<div class="pi4-text-input-row">' + home + '<div class="text-input-field">')
        .replace('</textarea></div><div class="text-input-buttons">', '</textarea></div><pi4-clipboard-button></pi4-clipboard-button></div><div class="text-input-buttons" ng-show="pi4Clipboard.keys">'));
    // Native none/OSK modes remove guacTextInput entirely. Keep navigation in
    // the same bottom area without changing the chosen input method.
    key = 'app/client/templates/client.html';
    var client = templates.get(key);
    if (typeof client === 'string') templates.put(key, client.replace('<div class="client-bottom">',
        '<div class="client-bottom"><div class="pi4-home-fallback" ng-if="!showTextInput">' + home + '</div>'));
    key = 'app/clipboard/templates/guacClipboard.html';
    var editor = templates.get(key);
    if (typeof editor === 'string') templates.put(key, editor.replace(/<\/div>\s*$/, '<pi4-clipboard-actions></pi4-clipboard-actions></div>'));
}]);
