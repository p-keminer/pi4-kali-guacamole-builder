/* Mobile controls adapted from network-sensor; see NOTICE.txt and its MIT license. */
'use strict';

angular.module('pi4Ui', ['settings']).constant('PI4_GUAC_USERNAME', 'kali');
angular.module('index').requires.push('pi4Ui');

angular.module('pi4Ui').directive('pi4Language', ['preferenceService', '$translate', function (preferences, translate) {
    return {restrict: 'E', replace: true, scope: {},
        template: '<div class="pi4-language" role="group" aria-label="{{\'PI4.LANGUAGE\' | translate}}"><button type="button" ng-click="choose(\'de\')" ng-attr-aria-pressed="{{active(\'de\')}}" lang="de">DE</button><button type="button" ng-click="choose(\'en\')" ng-attr-aria-pressed="{{active(\'en\')}}" lang="en">EN</button></div>',
        link: function (scope) {
            scope.active = function (language) { return (translate.use() || '').slice(0, 2) === language; };
            scope.choose = function (language) {
                translate.use(language).then(function () {
                    preferences.preferences.language = language;
                    preferences.save();
                });
            };
        }
    };
}]);

angular.module('pi4Ui').directive('pi4PasswordToggle', function () {
    return {restrict: 'A', link: function (scope, element) {
        var spacePressed = false;
        var isSpace = function (event) { return event.key === ' ' || event.key === 'Spacebar'; };
        var keydown = function (event) { spacePressed = isSpace(event); };
        var clear = function () { spacePressed = false; };
        var keyup = function (event) {
            // Guacamole.Keyboard cancels keyup in document capture phase,
            // suppressing Space's native button click. Restore only that click.
            // Angular's jQuery wrapper exposes this through isDefaultPrevented().
            var cancelled = event.isDefaultPrevented ? event.isDefaultPrevented() : event.defaultPrevented;
            if (spacePressed && isSpace(event) && cancelled && !element[0].disabled)
                element[0].click();
            clear();
        };
        element.on('keydown', keydown);
        element.on('keyup', keyup);
        element.on('blur', clear);
        scope.$on('$destroy', function () {
            element.off('keydown', keydown);
            element.off('keyup', keyup);
            element.off('blur', clear);
        });
    }};
});

angular.module('pi4Ui').run(['preferenceService', 'localStorageService', '$window', '$templateCache', function (preferences, storage, window, templates) {
    // Keep Guacamole's input, model and visibility controller. Only replace its
    // mouse-only toggle with a keyboard-accessible button and our shared icons.
    var passwordPath = 'app/form/templates/passwordField.html';
    var password = templates.get(passwordPath);
    if (typeof password === 'string')
        templates.put(passwordPath, password
            .replace('class="password-field"', 'class="password-field pi4-password-field"')
            .replace('<div class="icon toggle-password" ng-click="togglePassword()" title="{{getTogglePasswordHelpText() | translate}}"></div>',
                '<button type="button" class="pi4-password-toggle" pi4-password-toggle ng-disabled="disabled" ng-click="togglePassword()" ng-attr-aria-pressed="{{passwordInputType === \'text\'}}" aria-label="{{getTogglePasswordHelpText() | translate}}" title="{{getTogglePasswordHelpText() | translate}}"><span aria-hidden="true"></span></button>'));

    // Creating Guacamole's clipboard editor reads the OS clipboard. Opening
    // settings must not trigger Safari's Paste prompt; instantiate on request.
    var path = 'app/client/templates/client.html';
    var client = templates.get(path);
    if (typeof client === 'string')
        templates.put(path, client.replace('<guac-clipboard></guac-clipboard>',
            '<div ng-init="pi4Clipboard = {open: false}"><button type="button" class="pi4-open-clipboard" ng-if="!pi4Clipboard.open" ng-click="pi4Clipboard.open = true">{{\'PI4.OPEN_CLIPBOARD\' | translate}}</button><guac-clipboard ng-if="pi4Clipboard.open"></guac-clipboard></div>'));

    // With two fixed connections there is no filter. Bind the native list
    // directly, so removing the filter does not leave its output undefined.
    var homePath = 'app/home/templates/home.html';
    var home = templates.get(homePath);
    if (typeof home === 'string')
        templates.put(homePath, home
            .replace(/<guac-group-list-filter\b[\s\S]*?<\/guac-group-list-filter>/, '')
            .replace('connection-groups="filteredRootConnectionGroups"', 'connection-groups="rootConnectionGroups"'));

    // Apply phone defaults once. Later input-mode choices remain native
    // Guacamole preferences rather than being reset on every page load.
    var key = 'PI4_TOUCH_DEFAULTS_V1';
    if (window.matchMedia('(pointer: coarse)').matches && !storage.getItem(key)) {
        preferences.preferences.inputMethod = preferences.inputMethods.TEXT;
        preferences.preferences.emulateAbsoluteMouse = false;
        preferences.save();
        storage.setItem(key, true);
    }
}]);

angular.module('pi4Ui').config(['$provide', function ($provide) {
    // Only the outer Guacamole login has one fixed account. Connection-level
    // SSH/VNC credential forms use guacClientNotification and stay unchanged.
    $provide.decorator('guacLoginDirective', ['$delegate', 'PI4_GUAC_USERNAME', function (directives, username) {
        var directive = directives[0];
        var originalCompile = directive.compile;
        directive.compile = function () {
            var nativeLink = originalCompile ? originalCompile.apply(this, arguments) : null;
            var nativePost = typeof nativeLink === 'function' ? nativeLink : nativeLink && nativeLink.post;
            return {
                pre: nativeLink && nativeLink.pre,
                post: function (scope) {
                    if (nativePost) nativePost.apply(this, arguments);
                    scope.$watchGroup(['form', 'values', 'enteredValues'], function () {
                        scope.enteredValues.username = username;
                        scope.remainingFields = scope.remainingFields.filter(function (field) { return field.name !== 'username'; });
                        if (scope.relevantField && scope.relevantField.name === 'username')
                            scope.relevantField = scope.remainingFields.find(function (field) { return !scope.enteredValues[field.name]; }) || null;
                    });
                    var nativeLogin = scope.login;
                    scope.login = function () {
                        scope.enteredValues.username = username;
                        return nativeLogin.apply(this, arguments);
                    };
                }
            };
        };
        return directives;
    }]);

    $provide.decorator('guacClientDirective', ['$delegate', '$window', function (directives, window) {
        var directive = directives[0];
        var originalCompile = directive.compile;
        // Keep native linking intact. Guacamole 1.6.0 implements its client in
        // the controller; Angular has already normalized compile at this point.
        directive.compile = function () {
            var nativeLink = originalCompile ? originalCompile.apply(this, arguments) : null;
            var nativePost = typeof nativeLink === 'function' ? nativeLink : nativeLink && nativeLink.post;
            return {
                pre: nativeLink && nativeLink.pre,
                post: function (scope) {
                    if (nativePost) nativePost.apply(this, arguments);
                    scope.$watch('client.protocol', function (protocol) {
                        if (window.matchMedia('(pointer: coarse)').matches && (protocol === 'ssh' || protocol === 'vnc'))
                            scope.emulateAbsoluteMouse = protocol === 'vnc';
                    });
                    // Guacamole supplies the gestures; tmux supplies history
                    // that survives reconnects. Ignore events from other tiles.
                    scope.$on('guacClientMouseDown', function (event, mouse, client) {
                        if (!scope.client || scope.client.client !== client || scope.client.protocol !== 'ssh') return;
                        var key = mouse.state.up ? 0xff55 : mouse.state.down ? 0xff56 : null;
                        if (key === null) return;
                        client.sendKeyEvent(1, 0xffe9);
                        client.sendKeyEvent(1, key);
                        client.sendKeyEvent(0, key);
                        client.sendKeyEvent(0, 0xffe9);
                    });
                }
            };
        };
        return directives;
    }]);
}]);
