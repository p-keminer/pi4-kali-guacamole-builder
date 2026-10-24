package org.pi4.guacamole;

import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import org.apache.guacamole.GuacamoleException;
import org.apache.guacamole.GuacamoleResourceNotFoundException;
import org.apache.guacamole.GuacamoleSecurityException;
import org.apache.guacamole.net.auth.AbstractAuthenticationProvider;
import org.apache.guacamole.net.auth.Connection;
import org.apache.guacamole.net.auth.Directory;
import org.apache.guacamole.net.auth.UserContext;
import org.apache.guacamole.net.auth.simple.SimpleConnection;
import org.apache.guacamole.net.auth.simple.SimpleUserContext;
import org.apache.guacamole.protocol.GuacamoleClientInformation;
import org.apache.guacamole.protocol.GuacamoleConfiguration;

/** Runs against the actual, pinned Guacamole extension API; no test framework. */
public final class SessionDirectoryTest {
    static void check(boolean result, String message) {
        if (!result) throw new AssertionError(message);
    }
    interface Checked { void run() throws Exception; }
    static void rejected(Class<? extends Exception> type, Checked action) throws Exception {
        try { action.run(); }
        catch (Exception exception) {
            if (type.isInstance(exception)) return;
            throw exception;
        }
        throw new AssertionError("Expected " + type.getSimpleName());
    }
    static final class Control implements Pi4SessionAuthenticationProvider.SessionControl {
        final Map<String, Pi4SessionAuthenticationProvider.Session> sessions = new LinkedHashMap<>();
        int created, deleted;
        @Override public List<Pi4SessionAuthenticationProvider.Session> list() { return new ArrayList<>(sessions.values()); }
        @Override public Pi4SessionAuthenticationProvider.Session create(String kind) {
            if (kind.equals("desktop")) for (Pi4SessionAuthenticationProvider.Session session : sessions.values())
                if (session.protocol.equals("vnc")) return session;
            String id = kind + "-" + String.format("%032x", ++created);
            Pi4SessionAuthenticationProvider.Session session = new Pi4SessionAuthenticationProvider.Session(
                id, kind.equals("shell") ? "Shell " + created : "Desktop", kind.equals("shell") ? "ssh" : "vnc");
            sessions.put(id, session);
            return session;
        }
        @Override public void delete(String id) { sessions.remove(id); deleted++; }
    }
    static GuacamoleConfiguration config(String protocol) {
        GuacamoleConfiguration config = new GuacamoleConfiguration(); config.setProtocol(protocol); return config;
    }
    static Connection request(String protocol) {
        return new SimpleConnection(protocol.equals("ssh") ? "Shell" : "Desktop", null, config(protocol), false);
    }
    public static void main(String[] args) throws Exception {
        Control control = new Control();
        Pi4SessionAuthenticationProvider provider = new Pi4SessionAuthenticationProvider(control);
        Map<String, GuacamoleConfiguration> configs = new LinkedHashMap<>();
        configs.put("Desktop", config("vnc")); configs.put("Shell", config("ssh"));
        configs.get("Shell").setParameter("hostname", "127.0.0.1");
        configs.get("Shell").setParameter("command", "old-command-must-not-be-mutated");
        AbstractAuthenticationProvider originalProvider = new AbstractAuthenticationProvider() {
            @Override public String getIdentifier() { return "default"; }
        };
        UserContext original = new SimpleUserContext(originalProvider, "kali", configs, false);
        UserContext decorated = provider.decorate(original, null, null);
        Directory<Connection> directory = decorated.getConnectionDirectory();
        check(provider.authenticateUser(null) == null, "extension must not authenticate");
        check(provider.getUserContext(null) == null, "extension must not invent a user context");
        check(decorated.getAuthenticationProvider() == originalProvider, "native data source stays default");
        check(decorated.self().getIdentifier().equals("kali"), "existing user remains responsible");
        check(directory.getIdentifiers().size() == 2, "only launchers exist initially");
        rejected(GuacamoleSecurityException.class,
            () -> directory.get("Shell").connect(new GuacamoleClientInformation(), Collections.emptyMap()));

        Connection first = request("ssh"), second = request("ssh");
        directory.add(first); directory.add(second);
        check(!first.getIdentifier().equals(second.getIdentifier()), "shells have separate identities");
        check(directory.getIdentifiers().size() == 4, "actual sessions appear beside launchers");
        Connection firstRead = directory.get(first.getIdentifier());
        String command = firstRead.getConfiguration().getParameter("command");
        check(command.contains("attach-session -t '=pi4-"), "reconnect attaches the exact tmux session");
        check(!command.contains("new-session") && !command.contains(" -A"), "reconnect cannot recreate deleted sessions");
        check(firstRead.getConfiguration().getParameter("username") == null
            && firstRead.getConfiguration().getParameter("password") == null, "Linux credentials remain separate and empty");
        check(configs.get("Shell").getParameter("command").equals("old-command-must-not-be-mutated"), "base configuration unchanged");
        Directory<Connection> reopened = provider.decorate(original, null, null).getConnectionDirectory();
        check(reopened.get(first.getIdentifier()) != null, "new user context rediscovers actual Pi sessions");
        check(decorated.getRootConnectionGroup().getConnectionIdentifiers().size() == 2,
            "native home still contains only the two launchers");

        directory.remove(first.getIdentifier());
        check(directory.get(first.getIdentifier()) == null, "deleted id is no longer resolvable");
        check(directory.get(second.getIdentifier()) != null, "deleting one session preserves the other");
        rejected(GuacamoleResourceNotFoundException.class,
            () -> firstRead.connect(new GuacamoleClientInformation(), Collections.emptyMap()));
        control.sessions.remove(second.getIdentifier()); // tmux shell exits independently of Guacamole
        check(directory.get(second.getIdentifier()) == null, "shell exit removes authoritative entry");

        Connection desktopA = request("vnc"), desktopB = request("vnc");
        directory.add(desktopA); directory.add(desktopB);
        check(desktopA.getIdentifier().equals(desktopB.getIdentifier()), "desktop remains a singleton");
        directory.remove(desktopA.getIdentifier());
        Connection desktopC = request("vnc"); directory.add(desktopC);
        check(!desktopC.getIdentifier().equals(desktopA.getIdentifier()), "new desktop has a fresh incarnation");
        check(directory.get(desktopA.getIdentifier()) == null, "old desktop URL stays invalid");

        Connection injected = request("ssh"); injected.getConfiguration().setParameter("command", "must-not-run");
        rejected(GuacamoleSecurityException.class, () -> directory.add(injected));
        rejected(GuacamoleSecurityException.class, () -> directory.add(request("rdp")));
        rejected(GuacamoleSecurityException.class, () -> directory.update(desktopC));
        rejected(GuacamoleSecurityException.class, () -> directory.remove("Desktop"));
        rejected(GuacamoleSecurityException.class, () -> directory.remove("shell-;touch anything"));
        check(directory.get("shell-invalid") == null, "invalid IDs do not reach helper");

        String legacyId = "shell-00000000000000000000000000000000";
        check(directory.get(legacyId) == null, "legacy session is not synthesized");
        control.sessions.put(legacyId, new Pi4SessionAuthenticationProvider.Session(legacyId, "Shell (existing)", "ssh"));
        Connection legacy = directory.get(legacyId);
        check(legacy.getConfiguration().getParameter("command").equals(
            "exec /usr/bin/tmux -N -L pi4-guacamole attach-session -t '=pi4'"),
            "only the reserved existing session attaches to the old socket without creating a server");
        directory.remove(legacyId);
        check(directory.get(legacyId) == null, "legacy session disappears after termination");
        rejected(GuacamoleResourceNotFoundException.class,
            () -> legacy.connect(new GuacamoleClientInformation(), Collections.emptyMap()));
        System.out.println("SessionDirectory: native auth/data source, independent shells, reattach-only, deletion, desktop generation and rejected overrides passed.");
    }
}
