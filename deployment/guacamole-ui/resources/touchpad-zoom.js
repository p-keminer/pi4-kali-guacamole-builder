'use strict';

// Keep Guacamole's relative pointer, clicks and wheel handling. Only claimed
// two-finger pinches use its existing scale/center calculation instead.
angular.module('pi4Ui').factory('pi4TouchpadZoom', function () {
    return function (scope, element, pad, nativeEnd) {
        var mode = null, origin = null, pinching = false, suppressed = false;
        var threshold = pad.clickMoveThreshold, dispatch = pad.dispatch;
        var eligible = function () {
            return scope.client && scope.client.protocol === 'vnc'
                && !scope.emulateAbsoluteMouse && !scope.client.multiTouchSupport;
        };
        var geometry = function (event) {
            var a = event.touches[0], b = event.touches[1];
            return {length: Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY),
                x: (a.clientX + b.clientX) / 2, y: (a.clientY + b.clientY) / 2};
        };
        var zoom = function (active, current) {
            if (!scope.client) return;
            var apply = function () {
                var absolute = scope.emulateAbsoluteMouse;
                // Restore before Angular's digest: native input-mode watchers
                // must never switch the active pointer implementation.
                try {
                    scope.emulateAbsoluteMouse = true;
                    scope.clientPinch(active, origin.length, current.length, current.x, current.y);
                } finally { scope.emulateAbsoluteMouse = absolute; }
            };
            if (scope.$root.$$phase) apply();
            else scope.$apply(apply);
        };
        var stopZoom = function () {
            if (pinching) { pinching = false; zoom(false, origin); }
        };
        pad.dispatch = function (event) {
            // Guacamole Event.stopPropagation() only stops the associated DOM
            // event, not subsequent Guacamole listeners. Filter at dispatch.
            if (!suppressed) {
                if (mode === 'pending') mode = 'native';
                return dispatch.call(this, event);
            }
        };
        var start = function (event) {
            if (suppressed) {
                if (event.touches.length !== 2) stopZoom();
                return;
            }
            if (mode) return;
            if (event.touches.length === 2 && eligible()) {
                origin = geometry(event);
                mode = origin.length ? 'pending' : 'native';
            } else if (event.touches.length > 2) mode = 'native';
        };
        var move = function (event) {
            if (suppressed) {
                if (pinching && event.touches.length === 2 && eligible()) zoom(true, geometry(event));
                else stopZoom();
                return;
            }
            if (mode !== 'pending' || event.touches.length !== 2) return;
            if (!eligible()) { mode = 'native'; return; }
            var current = geometry(event);
            var spread = Math.abs(current.length - origin.length);
            var travel = Math.hypot(current.x - origin.x, current.y - origin.y);
            // Decide before the native 20px wheel threshold. Lock parallel
            // motion to native scrolling for the remainder of this gesture.
            if (spread >= 10 && spread > travel * 1.25) {
                pad.reset(); // Release an existing drag before suppressing output.
                threshold = pad.clickMoveThreshold;
                pad.clickMoveThreshold = 0; // No right-click/tap timer after a pinch.
                suppressed = pinching = true;
                mode = 'pinch';
                zoom(true, current);
            } else if (travel >= 10) mode = 'native';
        };
        var end = function (event) {
            if (event.touches.length < 2) {
                stopZoom();
                if (mode === 'pending') mode = 'native';
            }
        };
        var finished = function (event) {
            if (event.touches.length) return;
            // Runs after the native touchend handler has ended its gesture.
            if (suppressed) pad.clickMoveThreshold = threshold;
            suppressed = false; mode = origin = null;
        };
        var cancel = function () {
            stopZoom();
            var previous = pad.clickMoveThreshold;
            pad.clickMoveThreshold = 0;
            // Native reset() releases buttons but does not clear its private
            // gesture/tap timer. End that state through its original handler.
            nativeEnd.call(element, {touches: [], preventDefault: function () {}, stopPropagation: function () {}});
            pad.reset();
            pad.clickMoveThreshold = suppressed ? threshold : previous;
            suppressed = false; mode = origin = null;
        };
        element.addEventListener('touchstart', start, true);
        element.addEventListener('touchmove', move, true);
        element.addEventListener('touchend', end, true);
        element.addEventListener('touchend', finished, false);
        element.addEventListener('touchcancel', cancel, false);
        scope.$on('$destroy', function () {
            cancel();
            pad.dispatch = dispatch;
            element.removeEventListener('touchstart', start, true);
            element.removeEventListener('touchmove', move, true);
            element.removeEventListener('touchend', end, true);
            element.removeEventListener('touchend', finished, false);
            element.removeEventListener('touchcancel', cancel, false);
        });
    };
});

angular.module('pi4Ui').config(['$provide', function (provide) {
    provide.decorator('guacClientDirective', ['$delegate', '$injector', '$window', 'pi4TouchpadZoom',
        function (directives, injector, window, attach) {
            var directive = directives[0], controller = directive.controller;
            directive.controller = ['$scope', '$element', function (scope, element) {
                var display = element.find('.display')[0];
                var Mouse = window.Guacamole.Mouse, Original = Mouse.Touchpad;
                var pad, nativeEnd;
                if (!display || !window.matchMedia('(pointer: coarse)').matches)
                    return injector.invoke(controller, this, {$scope: scope, $element: element});
                // Capture this controller's native instance without retaining
                // a global constructor hook or replacing any DOM touch stream.
                Mouse.Touchpad = function (target) {
                    if (target !== display) return new Original(target);
                    var own = Object.prototype.hasOwnProperty.call(target, 'addEventListener');
                    var add = target.addEventListener;
                    target.addEventListener = function (name, listener, options) {
                        if (name === 'touchend') nativeEnd = listener;
                        return add.call(this, name, listener, options);
                    };
                    try { pad = new Original(target); return pad; }
                    finally {
                        if (own) target.addEventListener = add;
                        else delete target.addEventListener;
                    }
                };
                try { injector.invoke(controller, this, {$scope: scope, $element: element}); }
                finally { Mouse.Touchpad = Original; }
                if (pad && nativeEnd) attach(scope, display, pad, nativeEnd);
            }];
            return directives;
        }]);
}]);
