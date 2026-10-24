/* Test fixture only. Not packaged in the extension or image. */
'use strict';
angular.module('index').controller('pi4ControlsFixture', ['$scope', '$window', function (scope, window) {
    var shellLayout = window.location.pathname === '/_shell-layout';
    scope.showTextInput = shellLayout;
    scope.focusedClient = {protocol: shellLayout ? 'ssh' : 'vnc',
        clientState: {connectionState: shellLayout ? 'CONNECTED' : 'WAITING'},
        requiredParameters: shellLayout ? null : {username: '', password: ''}};
    var record = function () {
        scope.fixtureMessage = 'Nur Layoutfixture: keine Zugangsdaten übertragen.';
        scope.parameters.formModel = {username: '', password: ''};
    };
    scope.parameters = {
        className: 'parameters-required', formNamespace: 'PROTOCOL_SSH',
        forms: [{name: 'authentication', fields: [{name: 'username', type: 'TEXT'}, {name: 'password', type: 'PASSWORD'}]}],
        formModel: {username: '', password: ''}, formSubmitCallback: record,
        actions: [{name: 'CLIENT.ACTION_CONTINUE', className: 'button', callback: record}, {name: 'CLIENT.ACTION_CANCEL', className: 'button', callback: record}]
    };
    scope.$on('guacShowMenu', function () {
        scope.fixtureMessage = 'Menü-Taste ausgelöst. Kein verbundener Desktop in dieser Fixture.';
    });
}]);
