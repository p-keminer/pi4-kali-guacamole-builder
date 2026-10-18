"""Configuration/asset boundaries, not a claim of a running Pi desktop."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
import zipfile

from builder import remote


class RemoteConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.access = SimpleNamespace(username="kali", guacamole_password=' x:<>"&ü ${GUAC_USERNAME} ')
        self.host_key = "[127.0.0.1]:2222 ssh-ed25519 AAAATEST"
        self.files = remote.render(self.access, self.host_key)

    def test_guacamole_gate_and_independent_linux_authentication(self):
        mode, xml = self.files["etc/guacamole/user-mapping.xml"]
        self.assertEqual(mode, 0o640)
        document = ET.fromstring(xml)
        accounts = document.findall("authorize")
        self.assertEqual(len(accounts), 1)
        self.assertEqual(accounts[0].attrib,
                         {"username": "kali", "encoding": "sha256",
                          "password": hashlib.sha256(self.access.guacamole_password.encode("utf-8")).hexdigest()})
        connections = {node.attrib["name"]: node for node in accounts[0].findall("connection")}
        self.assertEqual(set(connections), {"Desktop", "Shell"})
        self.assertEqual(connections["Desktop"].findtext("protocol"), "vnc")
        self.assertEqual(connections["Shell"].findtext("protocol"), "ssh")
        shell = {node.attrib["name"]: node.text for node in connections["Shell"].findall("param")}
        for connection in connections.values():
            parameters = {node.attrib["name"]: node.text for node in connection.findall("param")}
            self.assertNotIn("username", parameters)
            self.assertNotIn("password", parameters)
            self.assertFalse(any("${GUAC_" in value for value in parameters.values()))
        self.assertEqual(shell["host-key"], self.host_key)
        self.assertIn("new-session -A -s pi4", shell["command"])
        self.assertEqual(shell["enable-sftp"], "true")
        self.assertIsNone(connections["Desktop"].find("param[@name='enable-sftp']"))

    def test_remote_transports_listen_on_loopback_without_root_login(self):
        ssh = self.files["etc/pi4/sshd_config"][1]
        self.assertIn("ListenAddress 127.0.0.1:2222\n", ssh)
        self.assertNotIn("0.0.0.0", ssh)
        self.assertIn("AllowUsers kali\n", ssh)
        self.assertIn("PermitRootLogin no\n", ssh)
        guacd = self.files["etc/systemd/system/pi4-guacd.service"][1]
        self.assertIn("-b 127.0.0.1 -l 4822", guacd)
        desktop = self.files["etc/systemd/system/pi4-desktop.service"][1]
        self.assertIn("User=kali\n", desktop)
        self.assertIn("-localhost yes", desktop)
        self.assertIn("-SecurityTypes Plain -PAMService tigervnc -PlainUsers kali", desktop)
        self.assertNotIn("VncAuth", desktop)
        self.assertNotIn("PasswordFile", desktop)
        self.assertIn("PAMName=tigervnc\n", desktop)
        self.assertIn("Environment=XDG_SESSION_TYPE=x11\n", desktop)
        self.assertNotIn("Environment=XDG_RUNTIME_DIR=", desktop)
        # Linux sudo and the standard Polkit agent must retain normal privileges.
        self.assertNotIn("NoNewPrivileges", desktop)
        server = ET.fromstring(self.files["opt/pi4/tomcat-base/conf/server.xml"][1])
        connectors = server.findall("./Service/Connector")
        self.assertEqual(len(connectors), 1)
        self.assertEqual(connectors[0].attrib["address"], "127.0.0.1")
        self.assertEqual(connectors[0].attrib["port"], "8080")

    def test_direct_ssh_is_explicit_and_waits_for_firewall(self):
        access = SimpleNamespace(username="kali", guacamole_password="x", direct_ssh=True)
        files = remote.render(access, self.host_key)
        ssh = files["etc/pi4/sshd_config"][1]
        self.assertIn("ListenAddress 127.0.0.1:2222\n", ssh)
        self.assertIn("ListenAddress 0.0.0.0:22\n", ssh)
        self.assertIn("AllowUsers kali\n", ssh)
        self.assertIn("PermitRootLogin no\n", ssh)
        unit = files["etc/systemd/system/pi4-shell.service"][1]
        self.assertIn("Requires=nftables.service\n", unit)
        self.assertIn("After=network.target cloud-config.service nftables.service\n", unit)

    def test_linux_connections_wait_for_standard_first_boot_account_setup(self):
        for name in ("pi4-desktop.service", "pi4-shell.service"):
            unit = self.files["etc/systemd/system/" + name][1]
            self.assertIn("After=network.target cloud-config.service\n", unit)
            # The stock generator schedules cloud-config on first boot only.
            # Pulling it in ourselves would also activate network-online on
            # later boots even when its cloud-init.disabled condition skips it.
            self.assertNotIn("Wants=cloud-config.service\n", unit)
            # cloud-final and cloud-init.target start after multi-user.target;
            # waiting for either here would create an ordering cycle.
            self.assertNotIn("cloud-final", unit)
            self.assertNotIn("cloud-init.target", unit)

    def test_install_accepts_first_boot_kali_without_creating_linux_login(self):
        class ReachedServiceAccounts(Exception):
            pass
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            (root / "etc").mkdir()
            (root / "etc/os-release").write_text("ID=kali\n")
            passwd = root / "etc/passwd"
            passwd.write_text("root:x:0:0:root:/root:/bin/bash\n")
            first_boot = "ready\n"
            def chroot(*command, **kwargs):
                if command == ("python3", "-", "/"):
                    self.assertEqual(kwargs["input_text"],
                        (remote.SOURCE / "check-firstboot.py").read_text(encoding="utf-8"))
                    return first_boot
                self.assertEqual(command, ("useradd", "--system", "--user-group",
                    "--no-create-home", "--home-dir", "/nonexistent", "--shell",
                    "/usr/sbin/nologin", "pi4-web"))
                raise ReachedServiceAccounts()
            build = SimpleNamespace(root=root, check_cancel=lambda: None, chroot=chroot)
            with patch.object(remote, "verify_artifacts"):
                with self.assertRaises(ReachedServiceAccounts):
                    remote.install(build, self.access, root, root)
                self.assertEqual(passwd.read_text(), "root:x:0:0:root:/root:/bin/bash\n")
                first_boot = "unavailable\n"
                with self.assertRaisesRegex(ValueError, "Erststarteinrichtung"):
                    remote.install(build, self.access, root, root)
                passwd.write_text("kali:x:0:0:wrong:/root:/bin/bash\n")
                with self.assertRaisesRegex(ValueError, "Benutzerkonto"):
                    remote.install(build, self.access, root, root)

    @unittest.skipUnless(os.name == "posix", "uses the installed Linux cloud-init reader")
    def test_cloud_init_plan_uses_real_parser_and_honours_overrides(self):
        available = subprocess.run(["python3", "-c", "import cloudinit"], capture_output=True)
        if available.returncode:
            self.skipTest("cloud-init Python module unavailable")
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            cloud = root / "etc/cloud"
            (cloud / "cloud.cfg.d").mkdir(parents=True)
            (root / "boot").mkdir()
            (root / "boot/user-data").write_text("#cloud-config\nusers: [default]\n")
            (cloud / "cloud.cfg").write_text(
                "users: [default]\ncloud_init_modules: [users_groups, ssh]\n"
                "cloud_config_modules: [keyboard, set_passwords]\n"
                "system_info:\n  default_user:\n    name: kali\n")
            command = ["python3", str(remote.SOURCE / "check-firstboot.py"), str(root)]
            def result():
                return subprocess.check_output(command, text=True).strip()
            self.assertEqual(result(), "ready")
            override = cloud / "cloud.cfg.d/99-override.cfg"
            override.write_text("cloud_config_modules: [keyboard]\n")
            self.assertEqual(result(), "unavailable")
            override.write_text("system_info:\n  default_user:\n    name: other\n")
            self.assertEqual(result(), "unavailable")
            override.unlink()
            (root / "boot/user-data").write_text("#cloud-config\nusers: []\n")
            self.assertEqual(result(), "unavailable")
            (root / "boot/user-data").write_text("#cloud-config\nusers: [default]\n")
            (cloud / "cloud-init.disabled").touch()
            self.assertEqual(result(), "unavailable")

    def test_browser_network_failure_cannot_bind_desktop_to_control_network(self):
        for path, (_, text) in self.files.items():
            if path.endswith(".service"):
                self.assertNotIn("BindsTo=", text, path)
                self.assertNotIn("hostapd", text, path)
                self.assertNotIn("network-online.target", text, path)
        # Account setup must not create a new privileged shell account.
        with self.assertRaisesRegex(ValueError, "Kali-Konto"):
            remote.render(SimpleNamespace(username="root", guacamole_password="x"), self.host_key)

    def test_guacamole_password_cannot_become_a_linux_password(self):
        # Only the Guacamole SHA256 digest is stored. Linux credentials are prompted.
        for name, (mode, value) in self.files.items():
            self.assertNotIn(self.access.guacamole_password, value, name)
            self.assertNotIn("${GUAC_PASSWORD}", value, name)

    def test_extension_retains_licences_and_rejects_custom_auth(self):
        with tempfile.TemporaryDirectory() as work:
            work = Path(work)
            resources = work / "resources"
            resources.mkdir()
            manifest = {"guacamoleVersion": "1.6.0", "namespace": "pi4", "name": "Pi4"}
            (resources / "guac-manifest.json").write_text(json.dumps(manifest))
            (resources / "LICENSE").write_text("upstream licence")
            remote.extension_jar(resources, work / "extension.jar")
            with zipfile.ZipFile(work / "extension.jar") as archive:
                self.assertEqual(set(archive.namelist()), {"LICENSE", "guac-manifest.json"})
            manifest["authProviders"] = ["old.CustomAuthentication"]
            (resources / "guac-manifest.json").write_text(json.dumps(manifest))
            with self.assertRaisesRegex(ValueError, "Standardanmeldung"):
                remote.extension_jar(resources, work / "rejected.jar")

    def test_zip_path_cannot_escape_install_directory(self):
        with tempfile.TemporaryDirectory() as work:
            work = Path(work)
            archive = work / "bad.war"
            with zipfile.ZipFile(archive, "w") as target:
                target.writestr("../outside", "unexpected")
            with self.assertRaisesRegex(ValueError, "Pfad"):
                remote._extract_zip(archive, work / "app")
            self.assertFalse((work / "outside").exists())

    def test_missing_or_changed_artifact_and_cancellation(self):
        entry = {"file": "test.war", "algorithm": "sha256",
                 "digest": hashlib.sha256(b"verified").hexdigest()}
        with tempfile.TemporaryDirectory() as work, patch.object(remote, "ARTIFACTS", (entry,)):
            work = Path(work)
            with self.assertRaisesRegex(ValueError, "fehlt"):
                remote.verify_artifacts(work)
            path = work / "test.war"
            path.write_bytes(b"verified")
            remote.verify_artifacts(work)
            path.write_bytes(b"modified")
            with self.assertRaisesRegex(ValueError, "beschädigt"):
                remote.verify_artifacts(work)
            def cancelled():
                raise InterruptedError("cancelled")
            with self.assertRaises(InterruptedError):
                remote.verify_artifacts(work, cancelled)

    @unittest.skipUnless(os.name == "posix" and shutil.which("cc") and shutil.which("patch"),
                         "native C preprocessor and patch required")
    def test_upstream_patch_prevents_repeated_feature_macro_definition(self):
        archive_path = Path(os.environ.get("PI4_TEST_GUAC_SOURCE", str(
            remote.SOURCE.parent.parent / "build/evidence/remote-upstream/guacamole-server-1.6.0.tar.gz")))
        if not archive_path.is_file():
            self.skipTest("verified local Guacamole source archive unavailable")
        pin = next(item for item in remote.ARTIFACTS if item["file"] == archive_path.name)
        self.assertEqual(hashlib.sha256(archive_path.read_bytes()).hexdigest(), pin["digest"])
        with tempfile.TemporaryDirectory(prefix="pi4-guac-patch-test-") as work:
            with tarfile.open(archive_path) as archive:
                archive.extractall(work, filter="data")
            source = Path(work) / "guacamole-server-1.6.0"
            (source / "config.h").write_text("#define _GNU_SOURCE 1\n#define _XOPEN_SOURCE 700\n")
            # Reproduce the actual glibc 2.42 transition after the first system
            # header, using the released raw_encoder.h that failed in the build.
            fixture = '#include "config.h"\n#include <unistd.h>\n#undef _XOPEN_SOURCE\n#define _XOPEN_SOURCE 800\n#include "src/libguac/raw_encoder.h"\n'
            command = ["cc", "-E", "-Werror", "-I", str(source),
                       "-I", str(source / "src/libguac"), "-x", "c", "-"]
            before = subprocess.run(command, input=fixture, text=True, capture_output=True)
            self.assertNotEqual(before.returncode, 0)
            self.assertIn("_XOPEN_SOURCE", before.stderr)
            def run(args):
                result = subprocess.run(args, text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                # PR 690 targets the identical function 15 lines later on the
                # upstream patch branch; no reduced context is permitted.
                offsets = [line for line in result.stdout.splitlines() if "offset" in line]
                expected = (["Hunk #1 succeeded at 103 (offset -15 lines)."]
                            if args[-1].endswith("GUACAMOLE-2136.patch") else [])
                self.assertEqual(offsets, expected)
                self.assertNotIn("fuzz", result.stdout)
            remote.patch_source(SimpleNamespace(run=run), source)
            after = subprocess.run(command, input=fixture, text=True, capture_output=True)
            self.assertEqual(after.returncode, 0, after.stderr)
            self.assertEqual(after.stderr, "")
            # Strict forward application refuses another application to modified
            # sources instead of silently assuming the build is still pinned.
            with self.assertRaises(AssertionError):
                remote.patch_source(SimpleNamespace(run=run), source)

    def test_changed_patch_is_rejected_before_modifying_source(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            for name, _ in remote.SOURCE_PATCHES:
                shutil.copyfile(remote.SOURCE / (name + ".patch"), folder / (name + ".patch"))
            # A changed final patch must not leave the first patch applied.
            last = folder / (remote.SOURCE_PATCHES[-1][0] + ".patch")
            last.write_bytes(last.read_bytes() + b"\nmodified\n")
            with patch.object(remote, "SOURCE", folder), patch.object(subprocess, "run") as run:
                with self.assertRaisesRegex(ValueError, "verändert"):
                    remote.patch_source(SimpleNamespace(run=run), folder)
                run.assert_not_called()

    @unittest.skipUnless(os.name == "posix" and shutil.which("cc") and shutil.which("patch"),
                         "native C compiler and patch required")
    def test_vnc_resize_waits_for_connection_and_preserves_pending_and_connected_sizes(self):
        archive_path = Path(os.environ.get("PI4_TEST_GUAC_SOURCE", str(
            remote.SOURCE.parent.parent / "build/evidence/remote-upstream/guacamole-server-1.6.0.tar.gz")))
        if not archive_path.is_file():
            self.skipTest("verified local Guacamole source archive unavailable")
        pin = next(item for item in remote.ARTIFACTS if item["file"] == archive_path.name)
        self.assertEqual(hashlib.sha256(archive_path.read_bytes()).hexdigest(), pin["digest"])
        with tempfile.TemporaryDirectory(prefix="pi4-guac-vnc-resize-test-") as temporary:
            work = Path(temporary)
            with tarfile.open(archive_path) as archive:
                archive.extractall(work, filter="data")
            source = work / "guacamole-server-1.6.0"
            driver = work / "resize.c"
            binary = work / "resize"
            # Run the actual upstream handler with a display-boundary sentinel.
            # Exit 86 proves it passed NULL before the fix without creating cores.
            types = r'''
#include <assert.h>
#include <stdlib.h>
typedef struct { int marker; } rfbClient;
typedef struct { rfbClient* rfb_client; } guac_vnc_client;
typedef struct { void* data; } guac_client;
typedef struct {
    guac_client* client;
    struct { int optimal_width; int optimal_height; } info;
} guac_user;
#define GUAC_LOG_TRACE 0
#define guac_user_log(...) ((void)0)
static int calls, seen_width, seen_height;
static void guac_vnc_display_set_size(rfbClient* client, int width, int height) {
    if (client == NULL) exit(86);
    assert(client->marker == 42);
    calls++;
    seen_width = width;
    seen_height = height;
}
'''
            exercise = r'''
int main(void) {
    guac_vnc_client vnc = {0};
    guac_client client = { .data = &vnc };
    guac_user user = { .client = &client, .info = {1280, 720} };
    assert(guac_vnc_user_size_handler(&user, 800, 400) == 0);
    assert(calls == 0 && user.info.optimal_width == 800 && user.info.optimal_height == 400);
    assert(guac_vnc_user_size_handler(&user, 900, 500) == 0);
    assert(calls == 0 && user.info.optimal_width == 900 && user.info.optimal_height == 500);
    rfbClient connected = { .marker = 42 };
    vnc.rfb_client = &connected;
    assert(guac_vnc_user_size_handler(&user, 1024, 768) == 0);
    assert(calls == 1 && seen_width == 1024 && seen_height == 768);
    assert(guac_vnc_user_size_handler(&user, 640, 480) == 0);
    assert(calls == 2 && seen_width == 640 && seen_height == 480);
    return 0;
}
'''

            def compile_and_run():
                original = (source / "src/protocols/vnc/input.c").read_text()
                start = original.index("int guac_vnc_user_size_handler(")
                end = original.index("#endif // LIBVNC_HAS_RESIZE_SUPPORT", start)
                driver.write_text(types + original[start:end] + exercise)
                compiled = subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                    str(driver), "-o", str(binary)], text=True, capture_output=True)
                self.assertEqual(compiled.returncode, 0, compiled.stderr)
                return subprocess.run([str(binary)], capture_output=True).returncode

            self.assertEqual(compile_and_run(), 86, "released handler reaches the display code with NULL")
            remote.patch_source(SimpleNamespace(run=lambda args:
                subprocess.run(args, check=True, capture_output=True)), source)
            self.assertEqual(compile_and_run(), 0)

    @unittest.skipUnless(os.name == "posix" and shutil.which("cc") and shutil.which("patch"),
                         "native C compiler and patch required")
    def test_const_patch_preserves_bounded_search_and_terminal_colours(self):
        archive_path = Path(os.environ.get("PI4_TEST_GUAC_SOURCE", str(
            remote.SOURCE.parent.parent / "build/evidence/remote-upstream/guacamole-server-1.6.0.tar.gz")))
        if not archive_path.is_file():
            self.skipTest("verified local Guacamole source archive unavailable")
        pin = next(item for item in remote.ARTIFACTS if item["file"] == archive_path.name)
        self.assertEqual(hashlib.sha256(archive_path.read_bytes()).hexdigest(), pin["digest"])
        with tempfile.TemporaryDirectory(prefix="pi4-guac-const-test-") as work:
            work = Path(work)
            with tarfile.open(archive_path) as archive:
                archive.extractall(work, filter="data")
            source = work / "guacamole-server-1.6.0"
            (source / "config.h").write_text("#define _GNU_SOURCE 1\n#define _XOPEN_SOURCE 700\n")
            compatibility = work / "const-results.h"
            # These callers pass const inputs. Reproduce C23's const result
            # types even on a test host with older GCC/glibc, retaining -Werror.
            compatibility.write_text('#include "config.h"\n#include <stdlib.h>\n#include <string.h>\n'
                '#define memchr(s,c,n) ((const void*)memchr((s),(c),(n)))\n'
                '#define bsearch(k,b,n,s,c) ((const void*)bsearch((k),(b),(n),(s),(c)))\n')
            flags = ["cc", "-Wall", "-Werror", "-pedantic", "-ffunction-sections",
                     "-include", str(compatibility), "-I", str(source),
                     "-I", str(source / "src/libguac"), "-I", str(source / "src/terminal")]
            units = ("src/libguac/string.c", "src/terminal/named-colors.c")
            def compile_unit(name):
                return subprocess.run(flags + ["-c", str(source / name),
                    "-o", str(work / (Path(name).stem + ".o"))], text=True, capture_output=True)
            for name in units:
                before = compile_unit(name)
                self.assertNotEqual(before.returncode, 0)
                self.assertIn("discard", before.stderr, before.stderr)
                self.assertIn("const", before.stderr, before.stderr)
            remote.patch_source(SimpleNamespace(run=lambda args:
                subprocess.run(args, check=True, capture_output=True)), source)
            for name in units:
                after = compile_unit(name)
                self.assertEqual(after.returncode, 0, after.stderr)
                self.assertEqual(after.stderr, "")
            driver = work / "search-test.c"
            driver.write_text(r'''
#include "config.h"
#include <guacamole/string.h>
#include <terminal/palette.h>
#include <terminal/named-colors.h>
#include <assert.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>
int main(void) {
    const char* text = "aaaab";
    assert(guac_strnstr(text, "", 0) == text);
    assert(guac_strnstr(text, "a", 0) == NULL);
    assert(guac_strnstr(text, "aab", 5) == text + 2);
    assert(guac_strnstr(text, "aab", 4) == NULL);
    assert(guac_strnstr(text, "aaaab", 5) == text);
    assert(guac_strnstr(text, "z", 5) == NULL);
    long size = sysconf(_SC_PAGESIZE);
    assert(size > 0);
    char* pages = mmap(NULL, 2 * size, PROT_READ | PROT_WRITE,
                      MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    assert(pages != MAP_FAILED);
    assert(mprotect(pages + size, size, PROT_NONE) == 0);
    char* edge = pages + size - 3;
    memcpy(edge, "abc", 3);
    assert(guac_strnstr(edge, "abc", 3) == edge);
    assert(guac_strnstr(edge, "abcd", 3) == NULL);
    assert(guac_strnstr(edge, "c", 2) == NULL);
    assert(guac_strnstr(edge, "c", 3) == edge + 2);
    assert(munmap(pages, 2 * size) == 0);
    guac_terminal_color color;
    assert(guac_terminal_find_color("red", &color) == 0);
    assert(color.red == 255 && color.green == 0 && color.blue == 0);
    assert(guac_terminal_find_color("not-a-colour", &color) != 0);
    return 0;
}
''')
            executable = work / "search-test"
            linked = subprocess.run(["cc", "-Wall", "-Werror", "-I", str(source),
                "-I", str(source / "src/libguac"), "-I", str(source / "src/terminal"),
                str(driver), str(work / "string.o"), str(work / "named-colors.o"),
                "-Wl,--gc-sections", "-o", str(executable)], text=True, capture_output=True)
            self.assertEqual(linked.returncode, 0, linked.stderr)
            executed = subprocess.run([str(executable)], text=True, capture_output=True, timeout=5)
            self.assertEqual(executed.returncode, 0, executed.stderr)

    @unittest.skipUnless(os.name == "posix" and shutil.which("tmux"), "needs native Linux tmux")
    def test_native_tmux_mobile_bindings_and_terminal_disconnect(self):
        import pty
        with tempfile.TemporaryDirectory(prefix="pi4-tmux-test-") as work:
            command = ["tmux", "-S", str(Path(work) / "socket"),
                       "-f", str(remote.SOURCE / "pi4.tmux.conf")]
            def run(*args, check=True):
                return subprocess.run(command + list(args), check=check,
                                      capture_output=True, text=True)
            master = slave = None
            client = None
            try:
                run("new-session", "-d", "-s", "probe", "-x", "80", "-y", "24")
                self.assertEqual(run("show-options", "-gv", "history-limit").stdout.strip(), "3000")
                self.assertEqual(run("show-options", "-sv", "escape-time").stdout.strip(), "500")
                self.assertIn("scroll-up", run("list-keys", "-T", "copy-mode").stdout)
                master, slave = pty.openpty()
                client = subprocess.Popen(command + ["attach-session", "-t", "probe"],
                    stdin=slave, stdout=slave, stderr=slave,
                    env={**os.environ, "TERM": "xterm-256color"}, start_new_session=True)
                os.close(slave)
                slave = None
                deadline = time.monotonic() + 3
                while time.monotonic() < deadline:
                    if run("list-clients").stdout.strip():
                        break
                    if client.poll() is not None:
                        self.fail("tmux client exited before attachment")
                    time.sleep(.05)
                else:
                    self.fail("tmux client never attached")
                os.close(master)
                master = None
                client.wait(timeout=3)
                # The user's shell and scrollback survive a dropped terminal.
                self.assertEqual(run("has-session", "-t", "probe", check=False).returncode, 0)
            finally:
                for descriptor in (master, slave):
                    if descriptor is not None:
                        os.close(descriptor)
                if client is not None and client.poll() is None:
                    client.terminate()
                    client.wait(timeout=3)
                run("kill-server", check=False)


if __name__ == "__main__":
    unittest.main()
