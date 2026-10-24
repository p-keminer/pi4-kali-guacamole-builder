/* Persistent sessions come from Guacamole's authenticated connection directory. */
'use strict';

angular.module('pi4Ui').factory('pi4Sessions', ['$window', '$document', '$interval', '$rootScope',
    'authenticationService', 'connectionService', 'ClientIdentifier', 'localStorageService',
    function (window, document, interval, rootScope, authentication, connections, ClientIdentifier, storage) {
        var sources = {}, timer = null;
        var model = function (source) {
            return sources[source] || (sources[source] = {
                sessions: [], stopping: {}, revision: 0, viewers: 0, error: null, busy: false, creating: null
            });
        };
        var clientId = function (source, id) {
            return ClientIdentifier.toString({dataSource: source, type: ClientIdentifier.Types.CONNECTION, id: id});
        };
        var valid = function (session) {
            return session && /^(shell|desktop)-[0-9a-f]{32}$/.test(session.identifier)
                && session.protocol === (session.identifier.startsWith('shell-') ? 'ssh' : 'vnc');
        };
        var thumbnails = function (source) {
            // Reuse native ManagedClient snapshots, including updates written
            // by another tab. This never opens a tunnel or captures a display.
            var history;
            try { history = storage.getItem('GUAC_HISTORY'); }
            catch (ignore) { history = null; }
            var images = {};
            if (Array.isArray(history)) history.forEach(function (entry) {
                if (entry && typeof entry.thumbnail === 'string'
                        && /^data:image\/png;base64,[A-Za-z0-9+/]+=*$/.test(entry.thumbnail))
                    images[entry.id] = entry.thumbnail;
            });
            model(source).sessions.forEach(function (session) {
                session.thumbnail = images[clientId(source, session.identifier)] || null;
            });
        };
        var service = {};
        service.url = function (source, session) {
            return '#/client/' + clientId(source, session.identifier);
        };
        service.refresh = function (source) {
            var state = model(source);
            thumbnails(source);
            if (state.busy) return state.busy;
            var revision = state.revision;
            state.busy = authentication.request({method: 'GET',
                url: 'api/session/data/' + encodeURIComponent(source) + '/connections'})
                .then(function (result) {
                    if (revision !== state.revision) return;
                    state.sessions = Object.values(result).filter(valid);
                    thumbnails(source);
                    if (state.error === 'PI4.SESSIONS_UNAVAILABLE') state.error = null;
                }, function () {
                    if (revision === state.revision) state.error = 'PI4.SESSIONS_UNAVAILABLE';
                }).finally(function () {
                    state.busy = false;
                    // A response started before deletion must not restore its
                    // old row. Fetch the authoritative inventory once more.
                    if (revision !== state.revision) return service.refresh(source);
                });
            return state.busy;
        };
        var refreshVisible = function () {
            if (document[0].hidden) return;
            Object.keys(sources).forEach(function (source) {
                if (sources[source].viewers) service.refresh(source);
            });
        };
        service.watch = function (source) {
            var state = model(source);
            state.viewers++;
            service.refresh(source);
            if (!timer) timer = interval(refreshVisible, 3000);
            return state;
        };
        service.unwatch = function (source) {
            model(source).viewers--;
            if (!Object.values(sources).some(function (state) { return state.viewers > 0; })) {
                interval.cancel(timer); timer = null;
            }
        };
        service.create = function (item) {
            var source = item.dataSource, state = model(source);
            // One in-flight creation per data source, across both launchers.
            // Repeated clicks share its result instead of creating extra shells.
            if (state.creating) return state.creating;
            state.error = null;
            var desktop = item.protocol === 'vnc'
                && state.sessions.find(function (session) { return session.protocol === 'vnc'; });
            if (desktop) {
                window.location.hash = service.url(source, desktop);
                return;
            }
            var session = {name: item.name, protocol: item.protocol, parentIdentifier: 'ROOT', parameters: {}, attributes: {}};
            state.creating = connections.saveConnection(source, session).then(function () {
                if (!valid(session)) throw new Error('Invalid session identifier');
                // Native fragment routing reattaches an existing ManagedClient
                // without reloading this document or ending another Pi session.
                window.location.hash = service.url(source, session);
            }).catch(function () {
                state.error = 'PI4.SESSION_CREATE_FAILED';
            }).finally(function () {
                state.creating = null;
                service.refresh(source);
            });
            return state.creating;
        };
        service.stop = function (source, session) {
            var state = model(source), id = session.identifier;
            if (state.stopping[id] || !state.sessions.some(function (entry) { return entry.identifier === id; }))
                return;
            // Polling replaces session objects. Keep the lock by identifier so
            // both rapid clicks and a newly rendered row share the same guard.
            state.stopping[id] = true;
            state.revision++;
            state.error = null;
            var removed = function () {
                state.revision++;
                state.sessions = state.sessions.filter(function (entry) { return entry.identifier !== id; });
            };
            return connections.deleteConnection(source, session).then(removed, function (error) {
                // Native requestService converts HTTP 404 to a REST Error.
                // A session ended in another tab already satisfies this action.
                if (error && error.type === 'NOT_FOUND') removed();
                else state.error = 'PI4.SESSION_STOP_FAILED';
            }).finally(function () {
                delete state.stopping[id];
                service.refresh(source);
            });
        };
        window.addEventListener('focus', refreshVisible);
        document[0].addEventListener('visibilitychange', refreshVisible);
        window.addEventListener('storage', function (event) {
            if (event.key !== 'GUAC_HISTORY' && event.key !== null) return;
            if (document[0].hidden) return;
            rootScope.$evalAsync(function () {
                Object.keys(sources).forEach(function (source) {
                    if (sources[source].viewers) thumbnails(source);
                });
            });
        });
        return service;
    }
]);

angular.module('pi4Ui').directive('pi4SessionLauncher', ['pi4Sessions', function (sessions) {
    return {restrict: 'A', link: function (scope, element) {
        var open = function (event) {
            if (event.type === 'auxclick' && event.button !== 1) return;
            event.preventDefault();
            scope.$apply(function () { sessions.create(scope.item); });
        };
        element.on('click auxclick', open);
        scope.$on('$destroy', function () { element.off('click auxclick', open); });
    }};
}]);

angular.module('pi4Ui').directive('pi4ActiveSessions', ['pi4Sessions', function (sessions) {
    return {restrict: 'E', scope: {item: '='},
        template: '<div class="pi4-active-sessions"><div class="pi4-session-row" ng-repeat="session in state.sessions | filter:{protocol:item.protocol}:true track by session.identifier"><a ng-href="{{sessionUrl(session)}}" aria-label="{{item.name}}"><img class="pi4-session-preview" ng-if="session.thumbnail" ng-src="{{session.thumbnail}}" alt=""><span class="pi4-session-placeholder" ng-if="!session.thumbnail" ng-class="session.protocol" aria-hidden="true"></span></a><button type="button" ng-click="stop(session)" ng-disabled="state.stopping[session.identifier]" aria-label="{{\'PI4.STOP_SESSION\' | translate}}: {{item.name}}" title="{{\'PI4.STOP_SESSION\' | translate}}"><span aria-hidden="true"></span></button></div><p role="status" ng-if="state.error">{{state.error | translate}}</p></div>',
        link: function (scope) {
            scope.state = sessions.watch(scope.item.dataSource);
            // Native same-document links retain normal touch and keyboard
            // navigation. Even a stale link addresses only its old session ID:
            // it cannot POST a replacement after X or shell exit.
            scope.sessionUrl = function (session) { return sessions.url(scope.item.dataSource, session); };
            scope.stop = function (session) { sessions.stop(scope.item.dataSource, session); };
            scope.$on('$destroy', function () { sessions.unwatch(scope.item.dataSource); });
        }
    };
}]);

angular.module('pi4Ui').run(['$templateCache', function (templates) {
    var path = 'app/home/templates/connection.html', connection = templates.get(path);
    if (typeof connection === 'string' && !connection.includes('pi4-session-launcher'))
        templates.put(path, connection.replace('class="home-connection"', 'class="home-connection" pi4-session-launcher')
            + '<pi4-active-sessions item="item"></pi4-active-sessions>');
}]);

angular.module('pi4Ui').config(['$provide', function (provide) {
    provide.decorator('guacHistory', ['$delegate', 'localStorageService', function (history, storage) {
        var update = history.updateThumbnail;
        history.updateThumbnail = function (id, thumbnail) {
            // Each tab loads its native history once. Refresh before writing so
            // a later snapshot does not replace other tabs' newer thumbnails.
            try {
                var current = storage.getItem('GUAC_HISTORY');
                history.recentConnections = Array.isArray(current) ? current : [];
            } catch (ignore) {}
            return update.call(history, id, thumbnail);
        };
        return history;
    }]);
    provide.decorator('ManagedClient', ['$delegate', '$rootScope', function (ManagedClient, rootScope) {
        var update = ManagedClient.updateThumbnail, pending = new WeakMap();
        ManagedClient.updateThumbnail = function (client) {
            if (pending.has(client)) { pending.get(client).again = true; return; }
            var display = client.client.getDisplay();
            if (!display) return;
            var request = {again: false};
            pending.set(client, request);
            // Native onsync can run while image decoding is still queued. Wait
            // for that existing frame, rather than recording its empty canvas.
            display.flush(function () {
                // Flush callbacks run before the native frame queue is cleared.
                // Leave that stack before a coalesced request flushes again.
                Promise.resolve().then(function () {
                    pending.delete(client);
                    var capture = function () { update.call(ManagedClient, client); };
                    if (rootScope.$$phase) capture();
                    else rootScope.$apply(capture);
                    if (request.again) ManagedClient.updateThumbnail(client);
                });
            });
        };
        return ManagedClient;
    }]);
}]);

angular.module('pi4Ui').run(['$window', '$document', 'guacClientManager', 'ManagedClient',
    function (window, document, manager, ManagedClient) {
        var capture = function () {
            // Capture only clients this tab already owns. Tab changes need a
            // current last frame even when a static desktop sent no later sync.
            Object.values(manager.getManagedClients()).forEach(function (client) {
                if (client.clientState.connectionState === 'CONNECTED' && !client.requiredParameters)
                    ManagedClient.updateThumbnail(client);
            });
        };
        document[0].addEventListener('visibilitychange', function () {
            if (document[0].hidden) capture();
        });
        window.addEventListener('pagehide', capture);
    }
]);
