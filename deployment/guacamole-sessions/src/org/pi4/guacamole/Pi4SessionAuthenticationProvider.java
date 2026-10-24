package org.pi4.guacamole;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.io.IOException;
import java.util.ArrayList;
import java.util.Collection;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.TimeUnit;
import org.apache.guacamole.GuacamoleException;
import org.apache.guacamole.GuacamoleResourceNotFoundException;
import org.apache.guacamole.GuacamoleSecurityException;
import org.apache.guacamole.GuacamoleServerException;
import org.apache.guacamole.net.GuacamoleTunnel;
import org.apache.guacamole.net.auth.AbstractAuthenticationProvider;
import org.apache.guacamole.net.auth.AuthenticatedUser;
import org.apache.guacamole.net.auth.Connection;
import org.apache.guacamole.net.auth.Credentials;
import org.apache.guacamole.net.auth.DelegatingUserContext;
import org.apache.guacamole.net.auth.Directory;
import org.apache.guacamole.net.auth.UserContext;
import org.apache.guacamole.net.auth.simple.SimpleConnection;
import org.apache.guacamole.protocol.GuacamoleClientInformation;
import org.apache.guacamole.protocol.GuacamoleConfiguration;

/** Adds persistent Pi sessions to the existing authenticated XML context. */
public final class Pi4SessionAuthenticationProvider extends AbstractAuthenticationProvider {

    static final String ID_PATTERN = "(?:shell|desktop)-[0-9a-f]{32}";
    private final SessionControl control;

    public Pi4SessionAuthenticationProvider() { this(new ProcessControl()); }
    Pi4SessionAuthenticationProvider(SessionControl control) { this.control = control; }

    @Override
    public String getIdentifier() { return "pi4-sessions"; }

    @Override
    public UserContext decorate(UserContext context, AuthenticatedUser user, Credentials credentials)
            throws GuacamoleException {
        final Directory<Connection> original = context.getConnectionDirectory();
        Connection desktop = original.get("Desktop"), shell = original.get("Shell");
        if (desktop == null || shell == null
                || !"vnc".equals(desktop.getConfiguration().getProtocol())
                || !"ssh".equals(shell.getConfiguration().getProtocol())) return context;
        final Directory<Connection> sessions = new SessionDirectory(original, control);
        return new DelegatingUserContext(context) {
            @Override
            public Directory<Connection> getConnectionDirectory() { return sessions; }
        };
    }

    static final class Session {
        final String id, name, protocol;
        Session(String id, String name, String protocol) {
            this.id = id; this.name = name; this.protocol = protocol;
        }
    }

    interface SessionControl {
        List<Session> list() throws GuacamoleException;
        Session create(String kind) throws GuacamoleException;
        void delete(String id) throws GuacamoleException;
    }

    static final class ProcessControl implements SessionControl {
        private static final ObjectMapper JSON = new ObjectMapper();
        private JsonNode invoke(String... arguments) throws GuacamoleException {
            List<String> command = new ArrayList<>();
            command.add("/usr/local/libexec/pi4-session-control");
            Collections.addAll(command, arguments);
            Process process = null;
            try {
                process = new ProcessBuilder(command).redirectError(ProcessBuilder.Redirect.DISCARD).start();
                if (!process.waitFor(15, TimeUnit.SECONDS))
                    throw new GuacamoleServerException("Pi session operation timed out.");
                byte[] result = process.getInputStream().readNBytes(65537);
                if (process.exitValue() != 0 || result.length > 65536)
                    throw new GuacamoleServerException("Pi session operation failed.");
                JsonNode response = JSON.readTree(result);
                if (response == null || !response.isObject())
                    throw new GuacamoleServerException("Invalid Pi session response.");
                return response;
            }
            catch (IOException exception) {
                throw new GuacamoleServerException("Pi session service is unavailable.", exception);
            }
            catch (InterruptedException exception) {
                Thread.currentThread().interrupt();
                throw new GuacamoleServerException("Pi session operation interrupted.", exception);
            }
            finally {
                if (process != null && process.isAlive()) process.destroyForcibly();
            }
        }
        private Session parse(JsonNode node) throws GuacamoleException {
            if (node == null) throw new GuacamoleServerException("Missing Pi session.");
            String id = node.path("id").asText(), name = node.path("name").asText();
            String protocol = node.path("protocol").asText();
            if (!id.matches(ID_PATTERN) || name.isEmpty() || name.length() > 100
                    || !(id.startsWith("shell-") ? "ssh" : "vnc").equals(protocol))
                throw new GuacamoleServerException("Invalid Pi session.");
            return new Session(id, name, protocol);
        }
        @Override
        public List<Session> list() throws GuacamoleException {
            JsonNode nodes = invoke("list").get("sessions");
            if (nodes == null || !nodes.isArray()) throw new GuacamoleServerException("Missing Pi session list.");
            List<Session> result = new ArrayList<>();
            for (JsonNode node : nodes) result.add(parse(node));
            return result;
        }
        @Override
        public Session create(String kind) throws GuacamoleException { return parse(invoke("create", kind).get("session")); }
        @Override
        public void delete(String id) throws GuacamoleException {
            if (!id.matches(ID_PATTERN)) throw new GuacamoleSecurityException("Invalid session identifier.");
            if (!invoke("delete", id).path("ok").asBoolean(false))
                throw new GuacamoleServerException("Pi session could not be stopped.");
        }
    }

    static final class SessionDirectory implements Directory<Connection> {
        private final Directory<Connection> original;
        private final SessionControl control;
        SessionDirectory(Directory<Connection> original, SessionControl control) {
            this.original = original; this.control = control;
        }
        private Map<String, Session> snapshot() throws GuacamoleException {
            Map<String, Session> result = new LinkedHashMap<>();
            for (Session session : control.list()) result.put(session.id, session);
            return result;
        }
        private GuacamoleConfiguration configuration(Connection template) {
            GuacamoleConfiguration result = new GuacamoleConfiguration();
            result.setProtocol(template.getConfiguration().getProtocol());
            for (Map.Entry<String, String> entry : template.getConfiguration().getParameters().entrySet())
                result.setParameter(entry.getKey(), entry.getValue());
            return result;
        }
        private Connection launcher(String id) throws GuacamoleException {
            Connection base = original.get(id);
            SimpleConnection result = new SimpleConnection(base.getName(), id, configuration(base), false) {
                @Override
                public GuacamoleTunnel connect(GuacamoleClientInformation info, Map<String, String> tokens)
                        throws GuacamoleException {
                    throw new GuacamoleSecurityException("Open a Pi session from the access page.");
                }
            };
            result.setParentIdentifier(base.getParentIdentifier());
            return result;
        }
        private Connection connection(Session session) throws GuacamoleException {
            Connection base = original.get("ssh".equals(session.protocol) ? "Shell" : "Desktop");
            GuacamoleConfiguration config = configuration(base);
            if ("ssh".equals(session.protocol)) {
                // Only a still-running pre-upgrade session receives this reserved ID.
                // Attach-only keeps an old URL from recreating it after exit/delete.
                String command = "shell-00000000000000000000000000000000".equals(session.id)
                    ? "exec /usr/bin/tmux -N -L pi4-guacamole attach-session -t '=pi4'"
                    : "exec /usr/bin/tmux -N -S /run/pi4-sessions/shells/tmux.sock attach-session -t '=pi4-"
                        + session.id.substring("shell-".length()) + "'";
                config.setParameter("command", command);
            }
            SimpleConnection result = new SimpleConnection(session.name, session.id, config, false) {
                @Override
                public GuacamoleTunnel connect(GuacamoleClientInformation info, Map<String, String> tokens)
                        throws GuacamoleException {
                    if (!snapshot().containsKey(session.id))
                        throw new GuacamoleResourceNotFoundException("Pi session has ended.");
                    return super.connect(info, tokens);
                }
            };
            result.setParentIdentifier(base.getParentIdentifier());
            return result;
        }
        @Override
        public Connection get(String id) throws GuacamoleException {
            if ("Desktop".equals(id) || "Shell".equals(id)) return launcher(id);
            if (id == null || !id.matches(ID_PATTERN)) return null;
            Session session = snapshot().get(id);
            return session == null ? null : connection(session);
        }
        @Override
        public Collection<Connection> getAll(Collection<String> identifiers) throws GuacamoleException {
            Map<String, Session> sessions = snapshot();
            List<Connection> result = new ArrayList<>();
            for (String id : identifiers) {
                if ("Desktop".equals(id) || "Shell".equals(id)) result.add(launcher(id));
                else if (sessions.containsKey(id)) result.add(connection(sessions.get(id)));
            }
            return result;
        }
        @Override
        public Set<String> getIdentifiers() throws GuacamoleException {
            Set<String> result = new LinkedHashSet<>();
            result.add("Desktop"); result.add("Shell"); result.addAll(snapshot().keySet());
            return result;
        }
        @Override
        public void add(Connection requested) throws GuacamoleException {
            GuacamoleConfiguration config = requested.getConfiguration();
            String kind = "ssh".equals(config.getProtocol()) ? "shell" : "vnc".equals(config.getProtocol()) ? "desktop" : null;
            if (kind == null || !config.getParameters().isEmpty() || requested.getIdentifier() != null)
                throw new GuacamoleSecurityException("Only fixed Pi sessions may be created.");
            Session session = control.create(kind);
            requested.setIdentifier(session.id);
            requested.setName(session.name);
        }
        @Override
        public void update(Connection requested) throws GuacamoleException {
            throw new GuacamoleSecurityException("Pi session settings are fixed.");
        }
        @Override
        public void remove(String id) throws GuacamoleException {
            if (id == null || !id.matches(ID_PATTERN)) throw new GuacamoleSecurityException("Invalid session identifier.");
            if (!snapshot().containsKey(id)) throw new GuacamoleResourceNotFoundException("Pi session has ended.");
            control.delete(id);
        }
    }
}
