package org.pi4.guacamole;

import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.Map;
import org.apache.guacamole.GuacamoleResourceNotFoundException;
import org.apache.guacamole.GuacamoleSecurityException;
import org.apache.guacamole.net.auth.AbstractAuthenticationProvider;
import org.apache.guacamole.net.auth.Connection;
import org.apache.guacamole.net.auth.Directory;
import org.apache.guacamole.net.auth.UserContext;
import org.apache.guacamole.net.auth.permission.SystemPermission;
import org.apache.guacamole.net.auth.simple.SimpleUserContext;
import org.apache.guacamole.net.event.DirectoryEvent;
import org.apache.guacamole.protocol.GuacamoleConfiguration;
import org.apache.guacamole.rest.connection.APIConnection;
import org.apache.guacamole.rest.connection.ConnectionDirectoryResource;
import org.apache.guacamole.rest.connection.ConnectionObjectTranslator;
import org.apache.guacamole.rest.connection.ConnectionResource;

/** Exercises the pinned WAR's REST resource/translator, not a copied API facade. */
public final class SessionRestTest {
    public static void main(String[] args) throws Exception {
        SessionDirectoryTest.Control control = new SessionDirectoryTest.Control();
        Map<String, GuacamoleConfiguration> configs = new LinkedHashMap<>();
        configs.put("Desktop", SessionDirectoryTest.config("vnc"));
        configs.put("Shell", SessionDirectoryTest.config("ssh"));
        AbstractAuthenticationProvider auth = new AbstractAuthenticationProvider() {
            @Override public String getIdentifier() { return "default"; }
        };
        UserContext context = new Pi4SessionAuthenticationProvider(control).decorate(
            new SimpleUserContext(auth, "kali", configs, false), null, null);
        Directory<Connection> directory = context.getConnectionDirectory();
        ConnectionObjectTranslator translator = new ConnectionObjectTranslator();
        // Only event delivery is omitted: this test has no Guice ListenerService.
        ConnectionDirectoryResource resource = new ConnectionDirectoryResource(null, context, directory, translator,
            (user, ctx, dir, object) -> new ConnectionResource(user, ctx, dir, object, translator) {
                @Override protected void fireDirectorySuccessEvent(DirectoryEvent.Operation operation) {}
                @Override protected void fireDirectoryFailureEvent(DirectoryEvent.Operation operation, Throwable failure) {}
            }) {
                @Override protected void fireDirectorySuccessEvent(DirectoryEvent.Operation operation, String id, Connection object) {}
                @Override protected void fireDirectoryFailureEvent(DirectoryEvent.Operation operation, String id, Connection object, Throwable failure) {}
            };

        SessionDirectoryTest.check(!context.self().getSystemPermissions().hasPermission(SystemPermission.Type.ADMINISTER),
            "test user must not have administrator rights");
        SessionDirectoryTest.check(resource.getObjects(null).size() == 2, "GET exposes native launchers initially");
        APIConnection request = new APIConnection();
        request.setName("Shell"); request.setProtocol("ssh"); request.setParentIdentifier("ROOT");
        request.setParameters(Collections.emptyMap()); request.setAttributes(Collections.emptyMap());
        APIConnection response = resource.createObject(request);
        SessionDirectoryTest.check(response == request && response.getIdentifier().startsWith("shell-"),
            "native POST wrapper returns the new helper-generated identifier");
        SessionDirectoryTest.check(resource.getObjects(null).containsKey(response.getIdentifier()),
            "native GET lists actual session without additional system privileges");
        resource.getObjectResource(response.getIdentifier()).deleteObject();
        SessionDirectoryTest.check(!resource.getObjects(null).containsKey(response.getIdentifier()),
            "native DELETE removes exactly the actual session");
        SessionDirectoryTest.rejected(GuacamoleResourceNotFoundException.class,
            () -> resource.getObjectResource(response.getIdentifier()));
        request.setIdentifier(null); request.setParameters(Collections.singletonMap("command", "must-not-run"));
        SessionDirectoryTest.rejected(GuacamoleSecurityException.class, () -> resource.createObject(request));
        SessionDirectoryTest.check(control.sessions.isEmpty(), "rejected parameter overrides have no process side effects");
        System.out.println("Session REST: actual pinned GET/POST/DELETE and API wrapper passed with unchanged non-admin context.");
    }
}
