/* Keep the mobile desktop behind the software keyboard instead of resizing it. */
'use strict';

angular.module('pi4Ui').directive('pi4DesktopViewport', ['$window', function (window) {
    var desktopSizes = new WeakMap();
    var shellToolbars = new WeakMap();
    return {restrict: 'A', link: {pre: function (scope, element) {
        if (!window.matchMedia('(pointer: coarse)').matches || !window.CSS
                || !window.CSS.supports('height', '100svh')
                || !window.CSS.supports('overflow', 'clip')
                || !window.ResizeObserver || !window.visualViewport)
            return;

        var content = element[0];
        var bottom = content.querySelector('.client-bottom');
        var body = content.querySelector('.client-body');
        var viewport = content.closest('.viewport');
        if (!bottom || !body || !viewport)
            return;

        // A fresh tap may otherwise make Safari scroll the whole page to reveal
        // its keyboard. Keep this focus inside the user gesture; existing focus,
        // selection, long press and the native text input handlers stay intact.
        var focusTap = null;
        var focusTarget = function (target) {
            return target && target.matches && !target.disabled && !target.readOnly
                && target.matches('.text-input textarea.target, '
                    + '.notification.parameters-required input[type=text], '
                    + '.notification.parameters-required input[type=password]');
        };
        var touchStart = function (event) {
            focusTap = null;
            if (event.touches.length !== 1 || !focusTarget(event.target)
                    || event.target === window.document.activeElement)
                return;
            var point = event.touches[0];
            focusTap = {target: event.target, id: point.identifier,
                x: point.clientX, y: point.clientY, time: event.timeStamp};
        };
        var moved = function (point) {
            return point.identifier !== focusTap.id
                || Math.hypot(point.clientX - focusTap.x, point.clientY - focusTap.y) > 10;
        };
        var touchMove = function (event) {
            if (focusTap && (event.touches.length !== 1 || moved(event.touches[0])))
                focusTap = null;
        };
        var touchEnd = function (event) {
            if (!focusTap) return;
            var tap = focusTap;
            var claim = !event.defaultPrevented && event.cancelable
                && !event.touches.length && event.changedTouches.length === 1
                && event.timeStamp - tap.time <= 350 && !moved(event.changedTouches[0]);
            focusTap = null;
            if (!claim || !viewport.contains(tap.target) || !focusTarget(tap.target)
                    || tap.target === window.document.activeElement)
                return;
            event.preventDefault();
            tap.target.focus({preventScroll: true});
        };
        var touchCancel = function () { focusTap = null; };
        viewport.addEventListener('touchstart', touchStart, {passive: true});
        viewport.addEventListener('touchmove', touchMove, {passive: true});
        viewport.addEventListener('touchend', touchEnd, {passive: false});
        viewport.addEventListener('touchcancel', touchCancel, {passive: true});

        var visible = window.visualViewport;
        var active = false, shell = false, credentials = false;
        var toolbarCaptured = false, frame = null, layoutWidth = null;
        var shellTimer = null, shellHeight = null, pendingShellHeight = null;
        // A connected ManagedClient survives the native home route. Restore
        // only its own captured geometry before native child attach can resize
        // its already-running desktop. A new client/rotation starts normally.
        var groupClients = scope.clientGroup && scope.clientGroup.clients;
        var returningClient = groupClients && groupClients.length === 1 ? groupClients[0] : null;
        var saved = returningClient && desktopSizes.get(returningClient);
        var savedShell = returningClient && shellToolbars.get(returningClient);
        if (saved && returningClient.protocol === 'vnc'
                && returningClient.clientState.connectionState === 'CONNECTED'
                && !returningClient.requiredParameters
                && saved.layoutWidth === window.innerWidth
                && saved.inputMethod === (scope.menu && scope.menu.inputMethod)) {
            active = toolbarCaptured = true;
            layoutWidth = saved.layoutWidth;
            content.style.setProperty('--pi4-toolbar-height', saved.toolbarHeight + 'px');
            content.style.setProperty('--pi4-desktop-width', saved.width + 'px');
            content.style.setProperty('--pi4-desktop-height', saved.height + 'px');
            element.toggleClass('pi4-stable-desktop', true);
            viewport.classList.add('pi4-desktop-viewport');
        }
        // Reattach a live shell with its compact toolbar already accounted for.
        // Use today's visible height, never a cached keyboard-sized rectangle.
        if (savedShell && returningClient.protocol === 'ssh'
                && returningClient.clientState.connectionState === 'CONNECTED'
                && !returningClient.requiredParameters
                && savedShell.layoutWidth === window.innerWidth
                && savedShell.inputMethod === (scope.menu && scope.menu.inputMethod)) {
            shell = toolbarCaptured = true;
            shellHeight = Math.max(1, visible.height);
            content.style.setProperty('--pi4-toolbar-height', savedShell.toolbarHeight + 'px');
            content.style.setProperty('--pi4-shell-height', shellHeight + 'px');
            element.toggleClass('pi4-stable-shell', true);
            viewport.classList.add('pi4-shell-viewport');
        }

        var clearShellSize = function () {
            if (shellTimer !== null) window.clearTimeout(shellTimer);
            shellTimer = shellHeight = pendingShellHeight = null;
            content.style.removeProperty('--pi4-shell-height');
        };
        var updateShellSize = function () {
            var height = Math.max(1, visible.height);
            if (shellHeight === null) {
                shellHeight = height;
                content.style.setProperty('--pi4-shell-height', height + 'px');
                return;
            }
            if (height === pendingShellHeight) return;
            if (shellTimer !== null) window.clearTimeout(shellTimer);
            shellTimer = pendingShellHeight = null;
            if (height === shellHeight) return;
            pendingShellHeight = height;
            // Native guacResize has no debounce. Resize terminal rows once the
            // OS keyboard animation settles; controls follow it immediately.
            shellTimer = window.setTimeout(function () {
                shellTimer = null;
                if (!shell) return;
                shellHeight = pendingShellHeight;
                pendingShellHeight = null;
                content.style.setProperty('--pi4-shell-height', shellHeight + 'px');
            }, 120);
        };
        var updateVisibleArea = function () {
            if (!active && !shell && !credentials)
                return;
            // Safari can pan/shrink only the visual viewport when focusing its
            // software keyboard. Keep controls there, without resizing VNC.
            viewport.style.setProperty('--pi4-visible-top', visible.offsetTop + 'px');
            viewport.style.setProperty('--pi4-visible-left', visible.offsetLeft + 'px');
            viewport.style.setProperty('--pi4-visible-width', visible.width + 'px');
            viewport.style.setProperty('--pi4-visible-height', visible.height + 'px');
            if (shell) updateShellSize();
        };
        var updateToolbar = function () {
            if (!toolbarCaptured)
                content.style.setProperty('--pi4-toolbar-height', bottom.offsetHeight + 'px');
            // Keep the compact reference for reattach/rotation, but reserve the
            // extra rows while special keys are open. Never capture them as the
            // permanent toolbar height or let them cover the terminal prompt.
            var compact = parseFloat(content.style.getPropertyValue('--pi4-toolbar-height')) || 0;
            content.style.setProperty('--pi4-toolbar-extra-height',
                Math.max(0, bottom.offsetHeight - compact) + 'px');
        };
        var clearSize = function () {
            content.style.removeProperty('--pi4-desktop-width');
            content.style.removeProperty('--pi4-desktop-height');
        };
        var freezeSize = function () {
            if (frame !== null) window.cancelAnimationFrame(frame);
            layoutWidth = window.innerWidth;
            frame = window.requestAnimationFrame(function () {
                frame = null;
                if (!active && !shell) return;
                updateToolbar();
                // The text-input ng-if can finish after the connected state.
                // Let its ResizeObserver capture the actual compact row.
                if (scope.showTextInput && !bottom.offsetHeight) return;
                // Measure the svh/svw fallback, never the keyboard/pinch-sized
                // visual viewport or a previous connection's frozen pixels.
                if (!body.offsetWidth || !body.offsetHeight) return;
                if (active) {
                    content.style.setProperty('--pi4-desktop-width', body.offsetWidth + 'px');
                    content.style.setProperty('--pi4-desktop-height', body.offsetHeight + 'px');
                    if (scope.clientGroup && scope.clientGroup.clients.length === 1
                            && scope.clientGroup.clients[0] === scope.focusedClient)
                        desktopSizes.set(scope.focusedClient, {width: body.offsetWidth,
                            height: body.offsetHeight,
                            toolbarHeight: parseFloat(content.style.getPropertyValue('--pi4-toolbar-height')) || 0,
                            layoutWidth: layoutWidth, inputMethod: scope.menu && scope.menu.inputMethod});
                }
                if (shell && scope.clientGroup && scope.clientGroup.clients.length === 1
                        && scope.clientGroup.clients[0] === scope.focusedClient)
                    shellToolbars.set(scope.focusedClient, {
                        toolbarHeight: parseFloat(content.style.getPropertyValue('--pi4-toolbar-height')) || 0,
                        layoutWidth: window.innerWidth, inputMethod: scope.menu && scope.menu.inputMethod});
                toolbarCaptured = true;
            });
        };
        var layoutResized = function () {
            // A route/layout transition may settle before Safari emits a
            // visualViewport event. Re-read it on the existing layout signal.
            updateVisibleArea();
            // Keyboard, browser chrome and toolbar expansion affect height,
            // not layout width. Rotation/window width changes may resize VNC.
            if (active && window.innerWidth !== layoutWidth) {
                clearSize();
                freezeSize();
            }
        };
        var observer = new window.ResizeObserver(function () {
            updateVisibleArea();
            updateToolbar();
            if ((active || shell) && !toolbarCaptured) freezeSize();
        });
        observer.observe(bottom);
        updateToolbar();
        updateVisibleArea();
        visible.addEventListener('resize', updateVisibleArea);
        visible.addEventListener('scroll', updateVisibleArea);
        window.addEventListener('resize', layoutResized);
        scope.$watchGroup(['focusedClient.protocol', 'focusedClient.clientState.connectionState',
            'focusedClient.requiredParameters'], function (values) {
            // $watchGroup queues its callback: the native tiled child may have
            // assigned focus since the individual watches read their values.
            // Use the current focus to avoid clearing restored geometry once.
            if (returningClient && scope.focusedClient === returningClient && (active || shell))
                values = [returningClient.protocol, returningClient.clientState.connectionState,
                    returningClient.requiredParameters];
            returningClient = null;
            // Native Linux credentials follow the visible area, independently
            // of the connected desktop's frozen remote dimensions.
            var wasActive = active, wasShell = shell;
            credentials = !!values[2];
            active = values[0] === 'vnc' && values[1] === 'CONNECTED' && !values[2];
            shell = values[0] === 'ssh' && values[1] === 'CONNECTED' && !values[2];
            element.toggleClass('pi4-stable-desktop', active);
            element.toggleClass('pi4-stable-shell', shell);
            viewport.classList.toggle('pi4-desktop-viewport', active);
            viewport.classList.toggle('pi4-shell-viewport', shell);
            viewport.classList.toggle('pi4-credential-viewport', credentials);
            if ((active && !wasActive) || (shell && !wasShell)) {
                clearSize();
                toolbarCaptured = false;
                freezeSize();
            } else if (!active && !shell) {
                if (frame !== null) window.cancelAnimationFrame(frame);
                frame = null;
                clearSize();
                toolbarCaptured = false;
            }
            if (!shell) clearShellSize();
            updateVisibleArea();
        });
        scope.$on('$destroy', function () {
            observer.disconnect();
            viewport.removeEventListener('touchstart', touchStart);
            viewport.removeEventListener('touchmove', touchMove);
            viewport.removeEventListener('touchend', touchEnd);
            viewport.removeEventListener('touchcancel', touchCancel);
            focusTap = null;
            visible.removeEventListener('resize', updateVisibleArea);
            visible.removeEventListener('scroll', updateVisibleArea);
            window.removeEventListener('resize', layoutResized);
            if (frame !== null) window.cancelAnimationFrame(frame);
            clearSize();
            clearShellSize();
            content.style.removeProperty('--pi4-toolbar-height');
            content.style.removeProperty('--pi4-toolbar-extra-height');
            viewport.classList.remove('pi4-desktop-viewport');
            viewport.classList.remove('pi4-shell-viewport');
            viewport.classList.remove('pi4-credential-viewport');
            ['top', 'left', 'width', 'height'].forEach(function (name) {
                viewport.style.removeProperty('--pi4-visible-' + name);
            });
        });
    }}};
}]);

angular.module('pi4Ui').run(['$templateCache', function (templates) {
    var path = 'app/client/templates/client.html';
    var template = templates.get(path);
    if (typeof template === 'string')
        templates.put(path, template.replace('class="client-view-content"',
            'class="client-view-content" pi4-desktop-viewport'));
}]);

// Recheck SSH after the tunnel opens: pre-open size messages are not queued.
angular.module('pi4Ui').config(['$provide', function (provide) {
    provide.decorator('guacClientDirective', ['$delegate', '$injector',
        function (directives, injector) {
            var directive = directives[0], controller = directive.controller;
            directive.controller = ['$scope', '$element', function (scope, element) {
                injector.invoke(controller, this, {$scope: scope, $element: element});
                var destroyed = false;
                scope.$on('$destroy', function () { destroyed = true; });
                scope.$watchGroup(['client.protocol', 'client.clientState.connectionState'],
                    function (values) {
                        if (!destroyed && values[0] === 'ssh' && values[1] === 'CONNECTED')
                            scope.mainElementResized();
                    });
            }];
            return directives;
        }]);
}]);
