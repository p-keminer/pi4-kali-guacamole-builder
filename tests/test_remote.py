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


class XfdesktopInstallerTests(unittest.TestCase):
    """Installation boundaries; native GTK behaviour is tested independently."""

    def setUp(self):
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = self.work / "root"
        for name in ("etc", "usr/bin", "usr/share/xfdesktop", "var/tmp"):
            (self.root / name).mkdir(parents=True, exist_ok=True)
        (self.root / "etc/os-release").write_text("ID=kali\n")
        self.binary = self.root / "usr/bin/xfdesktop"
        self.binary.write_bytes(b"unchanged distribution binary")
        self.data_file = self.root / "usr/share/xfdesktop/distribution-data"
        self.data_file.write_bytes(b"unchanged distribution data")
        self.source = self.work / "source"
        self.source.mkdir()
        (self.source / "xfdesktop-current-geometry.patch").write_bytes(b"fixture patch\n")
        (self.source / "xfdesktop-current-geometry.txt").write_text("fixture provenance\n")
        release = self.work / "release/xfdesktop-4.20.2"
        (release / "src").mkdir(parents=True)
        (release / "src/xfdesktop-backdrop-manager.c").write_bytes(b"original source\n")
        (release / "COPYING").write_text("fixture licence\n")
        self.artifacts = self.work / "artifacts"
        self.artifacts.mkdir()
        archive = self.artifacts / "xfdesktop-4.20.2.tar.bz2"
        with tarfile.open(archive, "w:bz2") as contents:
            contents.add(release, arcname=release.name)
        self.pin = {"version": "4.20.2", "package_version": "4.20.2-2",
            "patch_sha256": hashlib.sha256(b"fixture patch\n").hexdigest(),
            "source_file_sha256": hashlib.sha256(b"original source\n").hexdigest(),
            "patched_file_sha256": hashlib.sha256(b"patched source\n").hexdigest()}
        self.enterContext(patch.dict(remote.LOCK, xfdesktop=self.pin))
        self.enterContext(patch.object(remote, "SOURCE", self.source))
        self.enterContext(patch.object(remote, "ARTIFACTS", ({"file": archive.name,
            "algorithm": "sha256", "digest": hashlib.sha256(archive.read_bytes()).hexdigest()},)))
        self.version = "4.20.2-2"
        self.architecture = "arm64"
        self.fail_build = False
        self.linking = "fixture resolved runtime libraries\n"
        self.machine = 183
        self.missing_feature = None
        self.commands = []
        self.built_binary = b"\x7fELF\x02\x01" + b"\0" * 12 + (183).to_bytes(2, "little") + b"fixture executable"
        self.build = SimpleNamespace(root=self.root, run=self.run_command, chroot=self.chroot, check_cancel=lambda: None)

    def run_command(self, command):
        self.commands.append(command)
        source = Path(command[command.index("-d") + 1])
        (source / "src/xfdesktop-backdrop-manager.c").write_bytes(b"patched source\n")

    def chroot(self, *command):
        self.commands.append(command)
        if command[0] == "dpkg-query":
            return f"xfdesktop4\t{self.version}\tarm64\nxfdesktop4-data\t{self.version}\tall\n"
        if command[0] == "dpkg":
            return self.architecture + "\n"
        if "dpkg-buildflags" in command:
            return "CFLAGS='-O2 -fstack-protector-strong'; export CFLAGS\n"
        if command[0] == "/bin/sh":
            if self.fail_build:
                raise RuntimeError("fixture compiler failure")
            source = self.root / command[-1].lstrip("/")
            features = ("ENABLE_X11", "ENABLE_WAYLAND", "ENABLE_DESKTOP_ICONS", "ENABLE_FILE_ICONS",
                        "ENABLE_DESKTOP_MENU", "HAVE_THUNARX", "HAVE_LIBNOTIFY")
            (source / "config.h").write_text("\n".join(f"#define {name} 1" for name in features
                                                     if name != self.missing_feature))
            (source / "src/xfdesktop").write_bytes(self.built_binary[:18] + self.machine.to_bytes(2, "little")
                                                 + self.built_binary[20:])
            return "fixture compiler success\n"
        if "ldd" in command:
            return self.linking
        raise AssertionError(command)

    def assert_not_adopted(self):
        self.assertEqual(self.binary.read_bytes(), b"unchanged distribution binary")
        self.assertEqual(self.data_file.read_bytes(), b"unchanged distribution data")
        self.assertEqual(list((self.root / "var/tmp").iterdir()), [])
        self.assertEqual(list(self.binary.parent.glob(".xfdesktop-pi4-*")), [])

    def test_wrong_distribution_version_or_architecture_never_builds_or_replaces(self):
        for version, architecture in (("4.20.3-1", "arm64"), ("4.20.2-2", "amd64")):
            with self.subTest(version=version, architecture=architecture):
                self.version, self.architecture = version, architecture
                self.commands.clear()
                with self.assertRaisesRegex(ValueError, "Paketversion oder Architektur"):
                    remote.install_xfdesktop(self.build, self.artifacts)
                self.assertFalse(any(command[0] == "patch" for command in self.commands))
                self.assert_not_adopted()

    def test_build_failure_preserves_original_binary_and_data(self):
        self.fail_build = True
        with self.assertRaisesRegex(RuntimeError, "compiler failure"):
            remote.install_xfdesktop(self.build, self.artifacts)
        self.assert_not_adopted()
        self.assertFalse((self.root / "usr/share/doc/pi4-xfdesktop").exists())

    def test_incompatible_binary_or_missing_feature_is_not_adopted(self):
        for field, bad, normal in (("machine", 62, 183), ("linking", "libbad.so => not found\n", "resolved\n"),
                                   ("missing_feature", "HAVE_THUNARX", None)):
            with self.subTest(field=field):
                setattr(self, field, bad)
                with self.assertRaises(RuntimeError):
                    remote.install_xfdesktop(self.build, self.artifacts)
                self.assert_not_adopted()
                setattr(self, field, normal)

    def test_changed_patch_is_rejected_before_build(self):
        (self.source / "xfdesktop-current-geometry.patch").write_bytes(b"changed patch\n")
        with self.assertRaisesRegex(ValueError, "Backport wurde verändert"):
            remote.install_xfdesktop(self.build, self.artifacts)
        self.assertFalse(any(command[0] == "patch" for command in self.commands))
        self.assert_not_adopted()

    def test_success_replaces_only_binary_and_supplies_complete_source_provenance(self):
        manifest = remote.install_xfdesktop(self.build, self.artifacts)
        self.assertEqual(self.binary.read_bytes(), self.built_binary)
        self.assertEqual(self.data_file.read_bytes(), b"unchanged distribution data")
        notices = self.root / "usr/share/doc/pi4-xfdesktop"
        self.assertEqual({path.name for path in notices.iterdir()}, {
            "xfdesktop-4.20.2.tar.bz2", "xfdesktop-current-geometry.patch", "xfdesktop-current-geometry.txt",
            "COPYING", "build.sh", "build-manifest.json"})
        self.assertEqual(json.loads((notices / "build-manifest.json").read_text()), manifest)
        self.assertEqual(manifest["binary_sha256"], hashlib.sha256(self.built_binary).hexdigest())
        with tarfile.open(notices / "xfdesktop-4.20.2.tar.bz2") as archive:
            self.assertEqual(archive.extractfile("xfdesktop-4.20.2/src/xfdesktop-backdrop-manager.c").read(),
                             b"original source\n")
        self.assertEqual(list((self.root / "var/tmp").iterdir()), [])
        self.assertEqual(list(self.binary.parent.glob(".xfdesktop-pi4-*")), [])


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
        self.assertEqual(shell["command"], "exec /usr/bin/false")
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

    def test_session_control_keeps_web_sandbox_and_linux_session_privileges(self):
        web = self.files["etc/systemd/system/pi4-web.service"][1]
        self.assertIn("NoNewPrivileges=true", web)
        self.assertIn("ProtectHome=true", web)
        self.assertIn("SuccessExitStatus=143\n", web)
        self.assertIn("Restart=on-failure\n", web)
        self.assertNotIn("SuccessExitStatus=1\n", web)
        controller = self.files["etc/systemd/system/pi4-sessions.service"][1]
        self.assertIn("Type=notify", controller)
        self.assertIn("NoNewPrivileges=true", controller)
        self.assertIn("RestrictAddressFamilies=AF_UNIX", controller)
        tmux = self.files["etc/systemd/system/pi4-session-tmux.service"][1]
        self.assertIn("User=kali", tmux)
        self.assertNotIn("NoNewPrivileges", tmux)
        self.assertNotIn("Requires=pi4-sessions", tmux)
        self.assertNotIn("pi4-desktop.service", remote.BOOT_SERVICES)
        self.assertNotIn("pi4-session-tmux.service", remote.BOOT_SERVICES)
        self.assertIn("pi4-sessions.service", remote.BOOT_SERVICES)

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
            with patch.object(remote, "verify_artifacts"), patch.object(remote, "install_xfdesktop", return_value={}):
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

    @unittest.skipUnless(os.name == "posix" and shutil.which("javac"), "needs Linux JDK")
    def test_native_session_jar_build_and_real_guacamole_directory_contract(self):
        war = Path(os.environ.get("PI4_TEST_GUAC_WAR", str(
            remote.SOURCE.parent.parent / "build/evidence/remote-upstream/guacamole-1.6.0.war")))
        if not war.is_file():
            self.skipTest("pinned Guacamole WAR unavailable")
        pin = next(item for item in remote.ARTIFACTS if item["file"] == war.name)
        self.assertEqual(hashlib.sha256(war.read_bytes()).hexdigest(), pin["digest"])
        with tempfile.TemporaryDirectory(prefix="pi4-session-jar-test-") as directory:
            root = Path(directory)
            (root / "var/tmp").mkdir(parents=True)
            app = root / "opt/pi4/tomcat-base/webapps/remote"
            with zipfile.ZipFile(war) as archive:
                for name in archive.namelist():
                    if (name.startswith("WEB-INF/lib/") and name.endswith(".jar")) or name.startswith("WEB-INF/classes/"):
                        archive.extract(name, app)
            def chroot(*args):
                # Execute the same compiler command against an isolated image
                # tree; native ABI compatibility is checked by the JVM below.
                command = [str(root / arg.lstrip("/")) if arg.startswith("/") else arg for arg in args]
                subprocess.run(command, check=True, capture_output=True, text=True, timeout=30)
            jar = root / "pi4-sessions.jar"
            remote.sessions_extension_jar(SimpleNamespace(root=root, chroot=chroot), jar)
            with zipfile.ZipFile(jar) as archive:
                manifest = json.loads(archive.read("guac-manifest.json"))
                self.assertEqual(manifest["authProviders"], ["org.pi4.guacamole.Pi4SessionAuthenticationProvider"])
                self.assertIn("org/pi4/guacamole/Pi4SessionAuthenticationProvider.class", archive.namelist())
                self.assertFalse(any(name.endswith(".java") or name.startswith("com/") for name in archive.namelist()))
            test_source = remote.SOURCE.parent / "guacamole-sessions/test/org/pi4/guacamole/SessionDirectoryTest.java"
            rest_source = test_source.with_name("SessionRestTest.java")
            classes = root / "tests"
            classes.mkdir()
            classpath = str(jar) + ":" + str(app / "WEB-INF/classes") + ":" + str(app / "WEB-INF/lib/*")
            subprocess.run(["javac", "--release", "11", "-encoding", "UTF-8", "-cp", classpath,
                            "-d", str(classes), str(test_source), str(rest_source)], check=True, capture_output=True, timeout=30)
            for test_name in ("SessionDirectoryTest", "SessionRestTest"):
                result = subprocess.run(["java", "-cp", str(classes) + ":" + classpath,
                                         "org.pi4.guacamole." + test_name], capture_output=True, text=True, timeout=20)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_zip_path_cannot_escape_install_directory(self):
        with tempfile.TemporaryDirectory() as work:
            work = Path(work)
            archive = work / "bad.war"
            with zipfile.ZipFile(archive, "w") as target:
                target.writestr("../outside", "unexpected")
            with self.assertRaisesRegex(ValueError, "Pfad"):
                remote._extract_zip(archive, work / "app")
            self.assertFalse((work / "outside").exists())

    def pinned_start_page(self):
        war = Path(os.environ.get("PI4_TEST_GUAC_WAR", str(
            remote.SOURCE.parent.parent / "build/evidence/remote-upstream/guacamole-1.6.0.war")))
        if not war.is_file():
            self.skipTest("pinned Guacamole WAR unavailable")
        pin = next(item for item in remote.ARTIFACTS if item["file"] == war.name)
        self.assertEqual(hashlib.sha256(war.read_bytes()).hexdigest(), pin["digest"])
        with zipfile.ZipFile(war) as archive:
            return archive.read("index.html")

    def test_pinned_war_start_page_only_adds_early_theme_and_is_idempotent(self):
        original = self.pinned_start_page()
        style = b'<style id="pi4-initial-theme">html{background:#101721;color-scheme:dark}</style>'
        with tempfile.TemporaryDirectory() as work:
            page = Path(work) / "index.html"
            page.write_bytes(original)
            remote.theme_start_page(page)
            self.assertEqual(page.read_bytes(), original.replace(b"<head>", b"<head>" + style, 1))
            with patch.object(Path, "write_bytes", side_effect=AssertionError("already themed")):
                remote.theme_start_page(page)
            self.assertEqual(page.read_bytes().count(style), 1)

    def test_start_page_versions_both_assets_without_changing_native_build(self):
        original = self.pinned_start_page()
        style = b'<style id="pi4-initial-theme">html{background:#101721;color-scheme:dark}</style>'
        native_build = b"20250616225313"
        with tempfile.TemporaryDirectory() as work:
            work = Path(work)
            resources = remote.SOURCE.parent / "guacamole-ui/resources"
            jar = work / "pi4-ui.jar"
            remote.extension_jar(resources, jar)
            revision = hashlib.sha256(jar.read_bytes()).hexdigest()
            page = work / "index.html"
            page.write_bytes(original)
            remote.theme_start_page(page, revision)
            expected = original.replace(b"<head>", b"<head>" + style, 1)
            for asset in (b"app.js", b"app.css"):
                expected = expected.replace(asset + b"?b=" + native_build,
                    asset + b"?b=" + native_build + b"&amp;pi4=" + revision.encode())
            self.assertEqual(page.read_bytes(), expected)
            with patch.object(Path, "write_bytes", side_effect=AssertionError("already versioned")):
                remote.theme_start_page(page, revision)
                remote.theme_start_page(page)
            next_revision = hashlib.sha256(b"new UI extension").hexdigest()
            remote.theme_start_page(page, next_revision)
            self.assertEqual(page.read_bytes(), expected.replace(revision.encode(), next_revision.encode()))
            self.assertEqual(page.read_bytes().count(b"pi4="), 2)
            # Accept an existing equivalent raw ampersand, then serialize valid HTML.
            page.write_bytes(page.read_bytes().replace(b"&amp;pi4=", b"&pi4="))
            remote.theme_start_page(page, revision)
            self.assertEqual(page.read_bytes(), expected)

    def test_start_page_rejects_invalid_revision_without_changes(self):
        original = self.pinned_start_page()
        with tempfile.TemporaryDirectory() as work:
            page = Path(work) / "index.html"
            for revision in ("", "a" * 63, "a" * 65, "A" * 64, "g" * 64,
                             "a" * 64 + "&extra=1", b"a" * 64, 42):
                with self.subTest(revision=revision):
                    page.write_bytes(original)
                    with self.assertRaisesRegex(ValueError, "UI-Revision"):
                        remote.theme_start_page(page, revision)
                    self.assertEqual(page.read_bytes(), original)

    def test_start_page_rejects_ambiguous_asset_or_build_without_partial_write(self):
        original = self.pinned_start_page()
        js = b'<script src="app.js?b=20250616225313"></script>'
        css = b'<link rel="stylesheet" href="app.css?b=20250616225313">'
        build = b'<meta name="build" content="20250616225313">'
        revision = hashlib.sha256(b"UI extension").hexdigest()
        malformed = (
            original.replace(js, b""), original.replace(js, js + js),
            original.replace(css, b""), original.replace(css, css + css),
            original.replace(build, b""), original.replace(build, build + build),
            original.replace(build, build + b'<meta name="build" content="invalid">'),
            original.replace(js, js.replace(b"20250616225313", b"20250616225314")),
            original.replace(css, css.replace(b"20250616225313", b"20250616225314")),
            original.replace(css, css.replace(b'">', b'&extra=1">')),
            original.replace(js, js.replace(b'">', b'&pi4=invalid">')),
            original.replace(js, js.replace(b'">', b'&pi4=' + revision.encode()
                + b'&pi4=' + revision.encode() + b'">')),
        )
        with tempfile.TemporaryDirectory() as work:
            page = Path(work) / "index.html"
            for index, content in enumerate(malformed):
                with self.subTest(case=index):
                    page.write_bytes(content)
                    with self.assertRaisesRegex(ValueError, "Guacamole-Startseite"):
                        remote.theme_start_page(page, revision)
                    self.assertEqual(page.read_bytes(), content)

    def test_start_page_rejects_unexpected_head_without_changes(self):
        with tempfile.TemporaryDirectory() as work:
            page = Path(work) / "index.html"
            for original in (b"<html></html>", b"<head></head><head></head>",
                             b"<HEAD></HEAD>", b"</head><head>",
                             b'<head><style id="pi4-initial-theme">changed</style></head>'):
                with self.subTest(page=original):
                    page.write_bytes(original)
                    with self.assertRaisesRegex(ValueError, "Guacamole-Startseite"):
                        remote.theme_start_page(page)
                    self.assertEqual(page.read_bytes(), original)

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


@unittest.skipUnless(os.name == "posix" and shutil.which("tmux"), "needs native Linux tmux")
class PersistentSessionTests(unittest.TestCase):
    def setUp(self):
        import importlib.machinery
        import importlib.util
        loader = importlib.machinery.SourceFileLoader("pi4_session_fixture", str(remote.SOURCE / "pi4-session-control"))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        self.helper = importlib.util.module_from_spec(spec)
        loader.exec_module(self.helper)
        self.work = tempfile.TemporaryDirectory(prefix="pi4-session-test-")
        self.addCleanup(self.work.cleanup)
        self.directory = Path(self.work.name)
        self.helper.TMUX = self.directory / "tmux.sock"
        self.helper.LEGACY = self.directory / "legacy.sock"
        self.desktop_id = None
        self.starts = 0
        self.server = None
        original_run = self.helper.run
        def fixture_run(command, allow_failure=False):
            if command[0] == "/usr/bin/systemctl":
                if command[1:3] == ["show", "pi4-desktop.service"]:
                    return 0, "ActiveState=" + ("active" if self.desktop_id else "inactive") + "\nInvocationID=" + (self.desktop_id or "") + "\n"
                if command[1:3] == ["start", "pi4-desktop.service"]:
                    self.starts += 1
                    self.desktop_id = ("%032x" % self.starts)
                elif command[1:3] == ["stop", "pi4-desktop.service"]:
                    self.desktop_id = None
                elif command[1:3] == ["start", "pi4-session-tmux.service"] and self.server is None:
                    self.server = subprocess.Popen(["tmux", "-D", "-S", str(self.helper.TMUX), "-f", str(remote.SOURCE / "pi4.tmux.conf")],
                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        env={**os.environ, "HOME": str(self.directory), "SHELL": "/bin/bash"})
                    self.helper.main(["--wait-tmux"])
                return 0, "active\n"
            if command[0] == "/usr/sbin/runuser":
                command = command[4:]
                command = [str(self.directory) if item == "/home/kali" else item for item in command]
            return original_run(command, allow_failure)
        self.helper.run = fixture_run
        self.sessions = self.helper.Sessions()
        # The fixture has no real VNC server; its readiness is controlled below.
        self.desktop_ready = patch.object(self.sessions, "desktop_listening", return_value=True)
        self.desktop_ready.start()
        self.addCleanup(self.desktop_ready.stop)
        self.addCleanup(self.cleanup_server)

    def cleanup_server(self):
        if self.helper.LEGACY.exists():
            subprocess.run(["tmux", "-S", str(self.helper.LEGACY), "kill-server"], capture_output=True)
        if self.server:
            subprocess.run(["tmux", "-S", str(self.helper.TMUX), "kill-server"], capture_output=True)
            self.server.wait(timeout=3)

    def wait_for(self, predicate):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            if predicate():
                return
            time.sleep(.03)
        self.fail("session condition did not become true")

    def test_two_real_shells_survive_attach_disconnect_and_end_independently(self):
        import pty
        first, second = self.sessions.create("shell"), self.sessions.create("shell")
        self.assertEqual([first["name"], second["name"]], ["Shell 1", "Shell 2"])
        targets = ["=pi4-" + session["id"][6:] for session in (first, second)]
        pids = [self.sessions.tmux("display-message", "-p", "-t", target + ":", "#{pane_pid}")[1] for target in targets]
        self.assertNotEqual(*pids)
        for target, marker in zip(targets, ("first", "second")):
            self.sessions.tmux("send-keys", "-t", target + ":", "PI4_TEST_MARK=" + marker, "Enter")
        master, slave = pty.openpty()
        client = subprocess.Popen(["tmux", "-N", "-S", str(self.helper.TMUX), "attach-session", "-t", targets[0]],
            stdin=slave, stdout=slave, stderr=slave, env={**os.environ, "TERM": "xterm-256color"}, start_new_session=True)
        os.close(slave)
        try:
            self.wait_for(lambda: bool(self.sessions.tmux("list-clients")[1].strip()))
        finally:
            os.close(master)
            client.wait(timeout=3)
        self.assertEqual({item["id"] for item in self.sessions.list()}, {first["id"], second["id"]})
        self.assertEqual(self.sessions.tmux("display-message", "-p", "-t", targets[0] + ":", "#{pane_pid}")[1], pids[0])
        for target, marker in zip(targets, ("first", "second")):
            self.sessions.tmux("send-keys", "-t", target + ":", "printf '\\nMARK:%s\\n' \"$PI4_TEST_MARK\"", "Enter")
            self.wait_for(lambda: "MARK:" + marker in self.sessions.tmux("capture-pane", "-p", "-t", target + ":")[1].splitlines())
        self.sessions.delete(first["id"])
        self.assertEqual([item["id"] for item in self.sessions.list()], [second["id"]])
        self.sessions.delete(first["id"])
        stale = subprocess.run(["tmux", "-N", "-S", str(self.helper.TMUX), "attach-session", "-t", targets[0]], capture_output=True)
        self.assertNotEqual(stale.returncode, 0)
        self.assertEqual([item["id"] for item in self.sessions.list()], [second["id"]])
        self.sessions.tmux("send-keys", "-t", targets[1] + ":", "exit", "Enter")
        self.wait_for(lambda: self.sessions.list() == [])

    def test_desktop_singleton_and_stale_generation_cannot_stop_replacement(self):
        first = self.sessions.create("desktop")
        self.assertEqual(self.sessions.create("desktop"), first)
        self.assertEqual(self.starts, 1)
        self.sessions.delete(first["id"])
        self.assertEqual(self.sessions.list(), [])
        second = self.sessions.create("desktop")
        self.assertNotEqual(first["id"], second["id"])
        self.sessions.delete(first["id"])
        self.assertEqual(self.sessions.list(), [second])
        self.assertEqual(self.starts, 2)

    def test_desktop_create_waits_for_listener_without_restarting_existing_desktop(self):
        with patch.object(self.sessions, "desktop_listening", side_effect=[False, False, True]) as ready, \
                patch.object(self.helper.time, "sleep") as sleep:
            current = self.sessions.create("desktop")
            self.assertEqual(ready.call_count, 3)
            self.assertEqual(sleep.call_count, 2)
        with patch.object(self.sessions, "desktop_listening", side_effect=AssertionError("existing desktop must not be probed")):
            self.assertEqual(self.sessions.create("desktop"), current)
        self.assertEqual(self.starts, 1)

    def test_desktop_not_ready_fails_within_the_bound(self):
        with patch.object(self.sessions, "desktop_listening", return_value=False), \
                patch.object(self.helper.time, "monotonic", side_effect=[0, 5]), \
                patch.object(self.helper.time, "sleep") as sleep:
            with self.assertRaisesRegex(RuntimeError, "did not become ready"):
                self.sessions.create("desktop")
            sleep.assert_not_called()
        self.assertEqual(self.starts, 1)

    def test_desktop_readiness_reads_real_listener_without_making_a_connection(self):
        import socket
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind(("127.0.0.1", 0))
            endpoint = "0100007F:" + format(listener.getsockname()[1], "04X")
            with patch.object(self.helper, "DESKTOP_LISTENER", endpoint):
                self.assertFalse(self.helper.Sessions.desktop_listening(self.sessions))
                listener.listen()
                self.assertTrue(self.helper.Sessions.desktop_listening(self.sessions))
                listener.settimeout(.05)
                with self.assertRaises(socket.timeout):
                    listener.accept()

    def test_delete_reports_real_failure_and_keeps_stale_delete_idempotent(self):
        session = self.sessions.create("shell")
        original = self.sessions.tmux
        for result in ((1, ""), (0, "")):
            def fail_kill(*arguments, **options):
                if arguments[0] == "kill-session":
                    return result
                return original(*arguments, **options)
            with patch.object(self.sessions, "tmux", fail_kill):
                with self.assertRaisesRegex(RuntimeError, "Shell did not stop"):
                    self.helper.dispatch({"action": "delete", "id": session["id"]}, self.sessions)
                self.assertEqual(self.sessions.list(), [session])
        self.sessions.delete(session["id"])
        self.assertEqual(self.helper.dispatch({"action": "delete", "id": session["id"]}, self.sessions), {"ok": True})

    def test_socket_contract_rejects_commands_paths_and_oversized_messages(self):
        import socket
        for request in ({"action": "list", "command": "id"}, {"action": "create", "kind": "shell;id"},
                        {"action": "delete", "id": "shell-../Desktop"}, {"action": "delete", "id": []}):
            with self.assertRaises(ValueError):
                self.helper.dispatch(request, self.sessions)
        left, right = socket.socketpair()
        with left, right:
            left.sendall(b"x" * (self.helper.MAX_MESSAGE + 1))
            with self.assertRaisesRegex(ValueError, "too large"):
                self.helper.receive(right)
        self.assertEqual(self.helper.dispatch({"action": "list"}, self.sessions), {"sessions": []})

    def test_systemd_readiness_uses_native_unix_datagram(self):
        import socket
        for address in (str(self.directory / "notify.sock"), "@pi4-test-" + self.directory.name):
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as receiver:
                receiver.bind("\0" + address[1:] if address.startswith("@") else address)
                receiver.settimeout(1)
                with patch.dict(os.environ, {"NOTIFY_SOCKET": address}):
                    self.helper.notify_ready()
                self.assertEqual(receiver.recv(100), b"READY=1")

    def test_optional_legacy_inventory_preserves_process_and_deletes_only_old_pi4(self):
        legacy = ["tmux", "-S", str(self.helper.LEGACY), "-f", str(remote.SOURCE / "pi4.tmux.conf")]
        subprocess.run(legacy + ["new-session", "-d", "-s", "pi4"], check=True)
        subprocess.run(legacy + ["new-session", "-d", "-s", "unrelated"], check=True)
        original_pid = subprocess.check_output(legacy + ["display-message", "-p", "-t", "=pi4:", "#{pane_pid}"])
        current = self.sessions.create("shell")
        listed = self.sessions.list()
        self.assertEqual([item["id"] for item in listed], [self.helper.LEGACY_ID, current["id"]])
        self.assertEqual(listed[0]["name"], "Shell (bisherig)")
        self.assertEqual(subprocess.check_output(legacy + ["display-message", "-p", "-t", "=pi4:", "#{pane_pid}"]), original_pid)
        self.sessions.delete(self.helper.LEGACY_ID)
        self.sessions.delete(self.helper.LEGACY_ID)
        self.assertEqual(self.sessions.list(), [current])
        self.assertEqual(subprocess.run(legacy + ["has-session", "-t", "=unrelated"]).returncode, 0)
        self.assertNotEqual(subprocess.run(legacy + ["has-session", "-t", "=pi4"], capture_output=True).returncode, 0)


if __name__ == "__main__":
    unittest.main()
