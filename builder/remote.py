"""Install stock Guacamole, loopback XFCE/VNC and SSH into a mounted Kali image.

APT and downloads belong to the shared package bundle, not this module. No live
services are started here. Standard XML authentication is retained; a small native
directory extension exposes the actual tmux/systemd sessions after authentication.
"""
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import tarfile
import tempfile
import xml.etree.ElementTree as ET
import zipfile

SOURCE = Path(__file__).resolve().parent.parent / "deployment" / "remote"
LOCK = json.loads((SOURCE / "runtime.lock.json").read_text(encoding="utf-8"))
ARTIFACTS = tuple(LOCK["artifacts"])
REQUIRED = (
    "build-essential", "autoconf", "automake", "libtool-bin", "pkg-config",
    "libcairo2-dev", "libjpeg62-turbo-dev", "libpng-dev", "uuid-dev",
    "libvncserver-dev", "libpango1.0-dev", "libssh2-1-dev", "libssl-dev",
    "libwebp-dev", "fonts-dejavu-core", "openjdk-21-jdk-headless",
    "tigervnc-standalone-server", "tigervnc-tools", "xfce4-session",
    "xfce4-panel", "xfwm4", "xfdesktop4", "xfce4-terminal", "dbus-x11",
    "network-manager-applet", "nm-connection-editor", "mate-polkit",
    "openssh-server", "tmux", "openssl",
    "gettext", "libgtk-3-dev", "libxfce4util-dev", "libxfce4ui-2-dev",
    "libxfce4windowing-0-dev", "libxfconf-0-dev", "libexo-2-dev",
    "libgarcon-1-dev", "libgarcon-gtk3-1-dev", "libthunarx-3-dev",
    "libnotify-dev", "libyaml-dev", "libgtk-layer-shell-dev",
)
SERVICES = ("pi4-guacd.service", "pi4-web.service", "pi4-desktop.service",
            "pi4-shell.service", "pi4-sessions.service", "pi4-session-tmux.service")
BOOT_SERVICES = ("pi4-guacd.service", "pi4-web.service", "pi4-shell.service", "pi4-sessions.service")
SOURCE_PATCHES = (
    ("GUACAMOLE-2182", "f721b24342ca663b34075c894d185b718bde49ae3d5e2daa54988d4ebe105777"),
    ("GUACAMOLE-2136", "7f587042af139ef397f1061338c0b76453c97d0a6f96433278502e0777d598fc"),
    ("GUACAMOLE-2148", "c7135cc63374907937004b25189c5f1be44c865bdf3677906c38de48987d0801"),
)


def verify_artifacts(folder, check_cancel=lambda: None):
    """Check official release pins before extraction/installation; never download."""
    folder = Path(folder)
    for artifact in ARTIFACTS:
        check_cancel()
        path = folder / artifact["file"]
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"Guacamole-Datei fehlt: {artifact['file']}")
        digest = hashlib.new(artifact["algorithm"])
        with path.open("rb") as stream:
            while block := stream.read(4 * 1024 * 1024):
                check_cancel()
                digest.update(block)
        if digest.hexdigest() != artifact["digest"]:
            raise ValueError(f"Guacamole-Datei beschädigt: {artifact['file']}")


def _connection(parent, name, protocol, params):
    connection = ET.SubElement(parent, "connection", name=name)
    ET.SubElement(connection, "protocol").text = protocol
    for key, value in params.items():
        ET.SubElement(connection, "param", name=key).text = str(value)


def user_mapping(guacamole_password, ssh_host_key):
    """Keep the Guacamole gate separate from each protocol's Linux/PAM prompt."""
    mapping = ET.Element("user-mapping")
    user = ET.SubElement(mapping, "authorize", username="kali", encoding="sha256",
                         password=hashlib.sha256(guacamole_password.encode("utf-8")).hexdigest())
    # Omitted credentials trigger Guacamole's native prompts. Plain is confined
    # to loopback; TigerVNC validates the supplied Linux credentials through PAM.
    _connection(user, "Desktop", "vnc", {
        "hostname": "127.0.0.1", "port": "5901", "color-depth": "24",
    })
    _connection(user, "Shell", "ssh", {
        "hostname": "127.0.0.1", "port": "2222", "host-key": ssh_host_key,
        # The native session directory supplies an exact attach-only command.
        # Fail closed if that extension is absent instead of merging shells.
        "command": "exec /usr/bin/false",
        "scrollback": "0", "font-name": "DejaVu Sans Mono", "font-size": "12",
        # SSH reuses its already authenticated session for SFTP. VNC cannot
        # safely do so: its separate SFTP login precedes the VNC/PAM prompt.
        "enable-sftp": "true",
    })
    ET.indent(mapping, space="  ")
    return ET.tostring(mapping, encoding="unicode") + "\n"


def render(access, ssh_host_key):
    """Configuration only. Secrets occur only in root/pi4-web-readable files."""
    if access.username != "kali":
        raise ValueError("Desktop und Shell verwenden das Kali-Konto kali.")
    direct_ssh = getattr(access, "direct_ssh", False)
    ssh_listeners = "ListenAddress 127.0.0.1:2222\n"
    if direct_ssh:
        # External SSH is opt-in and constrained to ctrl0 by the root-owned
        # nftables rules. Never race their startup when binding this listener.
        ssh_listeners += "ListenAddress 0.0.0.0:22\n"
    files = {
        "etc/guacamole/guacamole.properties": (0o644,
            "guacd-hostname: 127.0.0.1\nguacd-port: 4822\nallowed-languages: de, en\n"),
        "etc/guacamole/user-mapping.xml": (0o640,
            user_mapping(access.guacamole_password, ssh_host_key)),
        "opt/pi4/tomcat-base/conf/context.xml": (0o644,
            '<Context useHttpOnly="true"><CookieProcessor sameSiteCookies="strict" /></Context>\n'),
        "opt/pi4/tomcat-base/conf/logging.properties": (0o644,
            "handlers=java.util.logging.ConsoleHandler\n.level=INFO\n"
            "java.util.logging.ConsoleHandler.level=INFO\n"),
        "etc/pi4/sshd_config": (0o600, "Port 2222\n" + ssh_listeners + """
AddressFamily inet
HostKey /etc/pi4/ssh_host_ed25519_key
PidFile /run/pi4-shell/sshd.pid
AllowUsers kali
PermitRootLogin no
PasswordAuthentication yes
KbdInteractiveAuthentication no
PubkeyAuthentication no
UsePAM yes
PermitEmptyPasswords no
PermitTTY yes
DisableForwarding yes
PermitUserRC no
PermitUserEnvironment no
X11Forwarding no
Subsystem sftp internal-sftp
"""),
        "etc/systemd/system/pi4-shell.service": (0o644, """[Unit]
Description=Pi4 separate SSH shell through Guacamole
After=network.target cloud-config.service

[Service]
Type=simple
RuntimeDirectory=pi4-shell sshd
RuntimeDirectoryMode=0755
ExecStart=/usr/sbin/sshd -D -e -f /etc/pi4/sshd_config
Restart=on-failure
RestartSec=2
# tmux owns persistent shell sessions, not the transient SSH connection.
KillMode=process
LimitCORE=0

[Install]
WantedBy=multi-user.target
"""),
        "etc/systemd/system/pi4-desktop.service": (0o644, """[Unit]
Description=Pi4 Kali XFCE desktop on local VNC
After=network.target cloud-config.service

[Service]
Type=simple
User=kali
Group=kali
PAMName=tigervnc
Environment=HOME=/home/kali
Environment=XDG_SESSION_TYPE=x11
Environment=XDG_SESSION_CLASS=user
WorkingDirectory=/home/kali
ExecStart=/usr/bin/tigervncserver :1 -fg -localhost yes -geometry 1280x720 -depth 24 -SecurityTypes Plain -PAMService tigervnc -PlainUsers kali -AlwaysShared -xstartup /opt/pi4/desktop-start
Restart=on-failure
RestartSec=2
KillMode=control-group
LimitCORE=0

[Install]
WantedBy=multi-user.target
"""),
    }
    for name, destination, mode in (
        ("server.xml", "opt/pi4/tomcat-base/conf/server.xml", 0o644),
        ("desktop-start", "opt/pi4/desktop-start", 0o755),
        ("pi4.tmux.conf", "etc/pi4/tmux.conf", 0o644),
        ("pi4-web.service", "etc/systemd/system/pi4-web.service", 0o644),
        ("pi4-guacd.service", "etc/systemd/system/pi4-guacd.service", 0o644),
        ("pi4-sessions.service", "etc/systemd/system/pi4-sessions.service", 0o644),
        ("pi4-session-tmux.service", "etc/systemd/system/pi4-session-tmux.service", 0o644),
        ("pi4-session-control", "usr/local/libexec/pi4-session-control", 0o755),
    ):
        files[destination] = (mode, (SOURCE / name).read_text(encoding="utf-8"))
    if direct_ssh:
        key = "etc/systemd/system/pi4-shell.service"
        mode, text = files[key]
        files[key] = (mode, text.replace("After=network.target cloud-config.service\n",
            "After=network.target cloud-config.service nftables.service\nRequires=nftables.service\n"))
    return files


def _extract_zip(archive, destination):
    with zipfile.ZipFile(archive) as source:
        for entry in source.infolist():
            name = PurePosixPath(entry.filename)
            if name.is_absolute() or ".." in name.parts or "\\" in entry.filename:
                raise ValueError("Unerwarteter Pfad im Guacamole-Archiv.")
        source.extractall(destination)


def theme_start_page(path, ui_revision=None):
    """Apply the initial theme and optionally version the extension asset URLs."""
    if ui_revision is not None and (not isinstance(ui_revision, str)
                                   or re.fullmatch(r"[0-9a-f]{64}", ui_revision) is None):
        raise ValueError("Ungültige UI-Revision für die Guacamole-Startseite.")
    path = Path(path)
    page = path.read_bytes()
    updated = page
    head = b"<head>"
    style = b'<style id="pi4-initial-theme">html{background:#101721;color-scheme:dark}</style>'
    if page.count(head) != 1 or page.count(b"</head>") != 1 or page.index(head) > page.index(b"</head>"):
        raise ValueError("Unerwarteter HTML-Kopf der Guacamole-Startseite.")
    if b' id="pi4-initial-theme"' in page:
        if page.count(b' id="pi4-initial-theme"') != 1 or page.count(style) != 1 or head + style not in page:
            raise ValueError("Unerwartetes Hintergrundformat der Guacamole-Startseite.")
    else:
        updated = page.replace(head, head + style, 1)
    if ui_revision is not None:
        builds = re.findall(rb'<meta name="build" content="([0-9]{14})">', updated)
        if updated.count(b'<meta name="build"') != 1 or len(builds) != 1:
            raise ValueError("Unerwartete Buildkennung der Guacamole-Startseite.")
        # Keep the upstream b/meta build identifier: verifyCachedVersion uses it.
        # A distinct URL avoids a cached future Last-Modified after a Pi reboot.
        for asset, prefix, suffix in (
                (b"app.js", b'<script src="', b'"></script>'),
                (b"app.css", b'<link rel="stylesheet" href="', b'">')):
            pattern = (re.escape(prefix + asset) + rb'\?b=([0-9]{14})'
                       + rb'(?:(?:&amp;|&)pi4=[0-9a-f]{64})?' + re.escape(suffix))
            matches = list(re.finditer(pattern, updated))
            if (updated.count(asset + b"?") != 1 or len(matches) != 1
                    or matches[0].group(1) != builds[0]):
                raise ValueError("Unerwartete Ressourcenadresse der Guacamole-Startseite.")
            match = matches[0]
            replacement = (prefix + asset + b"?b=" + builds[0] + b"&amp;pi4="
                           + ui_revision.encode("ascii") + suffix)
            updated = updated[:match.start()] + replacement + updated[match.end():]
    if updated != page:
        path.write_bytes(updated)


def extension_jar(resources, destination):
    """Preserve the standard extension structure, including bundled licences."""
    resources = Path(resources)
    manifest = json.loads((resources / "guac-manifest.json").read_text(encoding="utf-8"))
    if manifest["guacamoleVersion"] != LOCK["guacamole"] or manifest.get("authProviders"):
        raise ValueError("Die Guacamole-Oberfläche passt nicht zur Standardanmeldung.")
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(resources.rglob("*")):
            if path.is_symlink():
                raise ValueError("Guacamole-Oberfläche enthält eine Dateiverknüpfung.")
            if path.is_file():
                archive.write(path, path.relative_to(resources).as_posix())


def patch_source(build, source):
    """Apply pinned source fixes without weakening compiler diagnostics."""
    # Verify the complete set before applying any patch to the pinned archive.
    for name, digest in SOURCE_PATCHES:
        if hashlib.sha256((SOURCE / (name + ".patch")).read_bytes()).hexdigest() != digest:
            raise ValueError("Der Guacamole-Kompatibilitätspatch wurde verändert.")
    for name, _ in SOURCE_PATCHES:
        build.run(["patch", "--batch", "--forward", "--fuzz=0", "-p1",
                   "-d", str(source), "-i", str(SOURCE / (name + ".patch"))])


def sessions_extension_jar(build, destination):
    """Compile the native decorator against the already verified stock WAR APIs."""
    source = SOURCE.parent / "guacamole-sessions"
    root = Path(build.root).resolve()
    libraries = root / "opt/pi4/tomcat-base/webapps/remote/WEB-INF/lib"
    manifest = json.loads((source / "guac-manifest.json").read_text(encoding="utf-8"))
    if manifest["guacamoleVersion"] != LOCK["guacamole"]:
        raise ValueError("Die Sitzungs-Erweiterung passt nicht zu Guacamole.")
    with tempfile.TemporaryDirectory(prefix="pi4-sessions-", dir=root / "var/tmp") as temporary:
        staging = Path(temporary)
        shutil.copytree(source / "src", staging / "src")
        classes = staging / "classes"
        classes.mkdir()
        inside = lambda path: "/" + Path(path).relative_to(root).as_posix()
        build.chroot("javac", "--release", "11", "-encoding", "UTF-8", "-cp", inside(libraries) + "/*",
                     "-d", inside(classes), *(inside(path) for path in sorted((staging / "src").rglob("*.java"))))
        with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.write(source / "guac-manifest.json", "guac-manifest.json")
            for path in sorted(classes.rglob("*.class")):
                archive.write(path, path.relative_to(classes).as_posix())


def install_xfdesktop(build, artifact_folder):
    """Build the pinned backdrop fix offline; retain the distribution's other files."""
    root = Path(build.root).resolve()
    if root == Path("/") or not (root / "etc/os-release").is_file():
        raise ValueError("XFCE benötigt die eingehängte Kali-Imagekopie.")
    pin = LOCK["xfdesktop"]
    versions = build.chroot("dpkg-query", "-W", "-f=${Package}\t${Version}\t${Architecture}\n",
                            "xfdesktop4", "xfdesktop4-data").strip().splitlines()
    expected = {"xfdesktop4\t" + pin["package_version"] + "\tarm64",
                "xfdesktop4-data\t" + pin["package_version"] + "\tall"}
    binary = root / "usr/bin/xfdesktop"
    if (build.chroot("dpkg", "--print-architecture").strip() != "arm64"
            or set(versions) != expected or binary.is_symlink() or not binary.is_file()):
        raise ValueError("Die XFCE-Paketversion oder Architektur passt nicht zum geprüften Backport.")
    artifact = next(item for item in ARTIFACTS if item["file"] == f"xfdesktop-{pin['version']}.tar.bz2")
    source_archive = Path(artifact_folder) / artifact["file"]
    patch = SOURCE / "xfdesktop-current-geometry.patch"
    if (source_archive.is_symlink() or not source_archive.is_file()
            or hashlib.sha256(source_archive.read_bytes()).hexdigest() != artifact["digest"]
            or patch.is_symlink() or not patch.is_file()
            or hashlib.sha256(patch.read_bytes()).hexdigest() != pin["patch_sha256"]):
        raise ValueError("Die XFCE-Quelldatei oder der Backport wurde verändert.")
    original_sha256 = hashlib.sha256(binary.read_bytes()).hexdigest()
    flags = build.chroot("env", "DEB_BUILD_MAINT_OPTIONS=hardening=+all",
        "DEB_LDFLAGS_MAINT_APPEND=-Wl,-z,defs -Wl,-O1", "dpkg-buildflags", "--export=sh")
    script = """#!/bin/sh
set -eu
export DEB_BUILD_MAINT_OPTIONS=hardening=+all
export DEB_LDFLAGS_MAINT_APPEND='-Wl,-z,defs -Wl,-O1'
eval "$(dpkg-buildflags --export=sh)"
./configure --prefix=/usr --sysconfdir=/etc --localstatedir=/var \\
  --with-default-backdrop-filename=/usr/share/images/desktop-base/default \\
  --enable-x11 --enable-wayland --enable-desktop-icons --enable-file-icons \\
  --enable-desktop-menu --enable-thunarx --enable-notifications \\
  --disable-tests --disable-maintainer-mode --disable-dependency-tracking
make -j2
strip --strip-unneeded src/xfdesktop
"""
    with tempfile.TemporaryDirectory(prefix="pi4-xfdesktop-", dir=root / "var/tmp") as temporary:
        staging = Path(temporary)
        with tarfile.open(source_archive) as archive:
            archive.extractall(staging, filter="data")
        source = staging / f"xfdesktop-{pin['version']}"
        manager = source / "src/xfdesktop-backdrop-manager.c"
        if hashlib.sha256(manager.read_bytes()).hexdigest() != pin["source_file_sha256"]:
            raise ValueError("Die XFCE-Quelldatei oder der Backport wurde verändert.")
        build.run(["patch", "--batch", "--forward", "--fuzz=0", "-p1",
                   "-d", str(source), "-i", str(patch)])
        if hashlib.sha256(manager.read_bytes()).hexdigest() != pin["patched_file_sha256"]:
            raise ValueError("Die XFCE-Quelldatei oder der Backport wurde verändert.")
        (source / "pi4-build.sh").write_text(script, encoding="utf-8")
        inside = "/" + source.relative_to(root).as_posix()
        build.chroot("/bin/sh", "-ec", 'cd "$1" && /bin/sh ./pi4-build.sh', "sh", inside)
        config = (source / "config.h").read_text(encoding="utf-8")
        features = ("ENABLE_X11", "ENABLE_WAYLAND", "ENABLE_DESKTOP_ICONS", "ENABLE_FILE_ICONS",
                    "ENABLE_DESKTOP_MENU", "HAVE_THUNARX", "HAVE_LIBNOTIFY")
        if any(f"#define {feature} 1" not in config.splitlines() for feature in features):
            raise RuntimeError("Der XFCE-Neubau enthält nicht die benötigten Desktopfunktionen.")
        candidate = source / "src/xfdesktop"
        header = candidate.read_bytes()[:20]
        if (candidate.is_symlink() or header[:6] != b"\x7fELF\x02\x01"
                or len(header) != 20 or int.from_bytes(header[18:20], "little") != 183):
            raise RuntimeError("Der XFCE-Neubau ist nicht mit der Kali-Laufzeit kompatibel.")
        linking = build.chroot("env", "LC_ALL=C", "ldd", "-r", inside + "/src/xfdesktop")
        if "not found" in linking or "undefined symbol" in linking:
            raise RuntimeError("Der XFCE-Neubau ist nicht mit der Kali-Laufzeit kompatibel.")
        manifest = {"version": pin["version"], "distribution_packages": sorted(versions),
            "source": artifact, "backport": pin, "build_flags": flags,
            "original_binary_sha256": original_sha256,
            "binary_sha256": hashlib.sha256(candidate.read_bytes()).hexdigest()}
        notices = root / "usr/share/doc/pi4-xfdesktop"
        notices.mkdir(parents=True, exist_ok=True)
        for path in (source_archive, patch, source / "COPYING", SOURCE / "xfdesktop-current-geometry.txt"):
            shutil.copyfile(path, notices / path.name)
        (notices / "build.sh").write_text(script, encoding="utf-8")
        (notices / "build-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        # Only replace after build, ABI checks and complete source provenance succeed.
        # A later distribution package upgrade may replace this local backport.
        with tempfile.NamedTemporaryFile(prefix=".xfdesktop-pi4-", dir=binary.parent, delete=False) as stream:
            replacement = Path(stream.name)
        try:
            shutil.copyfile(candidate, replacement)
            replacement.chmod(0o755)
            build.check_cancel()
            replacement.replace(binary)
        finally:
            replacement.unlink(missing_ok=True)
        return manifest


def install(build, access, artifact_folder, ui_resources):
    """Install into Build.root after the shared APT package phase. No network I/O."""
    root = Path(build.root).resolve()
    if root == Path("/") or not (root / "etc/os-release").is_file():
        raise ValueError("Guacamole benötigt die eingehängte Kali-Imagekopie.")
    if access.username != "kali":
        raise ValueError("Desktop und Shell verwenden das Kali-Konto kali.")
    verify_artifacts(artifact_folder, build.check_cancel)
    # Fresh Kali ARM images create kali through cloud-init on their first boot.
    # Keep that standard account/password/sudo setup intact; the two services
    # wait for cloud-config.service, which completes its password module too.
    # If an image already has the account, reject an incompatible replacement.
    account = next((line.split(":") for line in (root / "etc/passwd").read_text().splitlines()
                    if line.startswith("kali:")), None)
    if account and (int(account[2]) < 1000 or account[5] != "/home/kali"):
        raise ValueError("Das vorhandene Kali-Benutzerkonto passt nicht zum Basisimage.")
    if not account:
        first_boot = build.chroot("python3", "-", "/",
            input_text=(SOURCE / "check-firstboot.py").read_text(encoding="utf-8"))
        if first_boot.strip() != "ready":
            raise ValueError("Die Kali-Erststarteinrichtung für das Benutzerkonto fehlt im Basisimage.")
    xfdesktop = install_xfdesktop(build, artifact_folder)
    for account_name in ("pi4-web", "pi4-guacd"):
        build.chroot("useradd", "--system", "--user-group", "--no-create-home", "--home-dir", "/nonexistent",
                     "--shell", "/usr/sbin/nologin", account_name)
    # The Guacamole password must never change or substitute the Linux password.
    # Both native connections authenticate against the unchanged Kali account.
    prefix = root / "opt/pi4"
    prefix.mkdir(parents=True, exist_ok=True)
    temporary = root / "var/tmp"
    with tempfile.TemporaryDirectory(prefix="pi4-guacamole-", dir=temporary) as staging_name:
        staging = Path(staging_name)
        source_archive = Path(artifact_folder) / f"guacamole-server-{LOCK['guacamole']}.tar.gz"
        with tarfile.open(source_archive) as archive:
            archive.extractall(staging, filter="data")
        source = staging / f"guacamole-server-{LOCK['guacamole']}"
        patch_source(build, source)
        within = "/" + source.relative_to(root).as_posix()
        build.chroot("/bin/sh", "-c", 'cd "$1" && ./configure --prefix=/opt/pi4/guacamole '
                     '--disable-guacenc --disable-guaclog --without-rdp --without-telnet '
                     '--disable-kubernetes && make -j2 && make install', "sh", within)
        for protocol in ("ssh", "vnc"):
            if not list((prefix / "guacamole/lib").glob(f"libguac-client-{protocol}.so*")):
                raise RuntimeError(f"Guacamole-Unterstützung fehlt: {protocol}")
        notices = root / "usr/share/doc/pi4-guacamole-server"
        notices.mkdir(parents=True)
        for name in ("LICENSE", "NOTICE"):
            shutil.copyfile(source / name, notices / name)
        for name, _ in SOURCE_PATCHES:
            for suffix in (".patch", ".txt"):
                shutil.copyfile(SOURCE / (name + suffix), notices / (name + suffix))
        with tarfile.open(Path(artifact_folder) / f"apache-tomcat-{LOCK['tomcat']}.tar.gz") as archive:
            archive.extractall(staging, filter="data")
        shutil.copytree(staging / f"apache-tomcat-{LOCK['tomcat']}", prefix / "tomcat")
    # Use a dedicated empty webapp directory; upstream examples/manager are never deployed.
    tomcat_base = prefix / "tomcat-base"
    # HostConfig checks both appBase and conf/<Engine>/<Host> before deployment.
    # Precreate its configuration directory: pi4-web must not write into conf.
    (tomcat_base / "conf/Catalina/localhost").mkdir(parents=True)
    for name in ("web.xml", "catalina.properties"):
        shutil.copyfile(prefix / "tomcat/conf" / name, tomcat_base / "conf" / name)
    _extract_zip(Path(artifact_folder) / f"guacamole-{LOCK['guacamole']}.war",
                 tomcat_base / "webapps/remote")
    # Apache archives may restrict JARs to their extracting user's group.
    for path in (prefix / "tomcat", *(prefix / "tomcat").rglob("*")):
        if not path.is_symlink():
            path.chmod(0o755 if path.is_dir() or path.suffix == ".sh" else 0o644)
    extension = root / "etc/guacamole/extensions/pi4-ui.jar"
    extension.parent.mkdir(parents=True)
    extension_jar(ui_resources, extension)
    theme_start_page(tomcat_base / "webapps/remote/index.html",
                     ui_revision=hashlib.sha256(extension.read_bytes()).hexdigest())
    sessions_extension_jar(build, extension.with_name("pi4-sessions.jar"))
    (root / "etc/pi4").mkdir(exist_ok=True)
    build.chroot("ssh-keygen", "-q", "-t", "ed25519", "-N", "",
                 "-f", "/etc/pi4/ssh_host_ed25519_key")
    public_key = (root / "etc/pi4/ssh_host_ed25519_key.pub").read_text().split()
    host_key = "[127.0.0.1]:2222 " + " ".join(public_key[:2])
    for destination, (mode, content) in render(access, host_key).items():
        build.write(destination, content, mode)
    build.chroot("chown", "root:pi4-web", "/etc/guacamole/user-mapping.xml")
    for name in ("work", "logs", "temp"):
        destination = root / "var/cache/pi4-web" / name
        destination.mkdir(parents=True)
        (tomcat_base / name).symlink_to("/var/cache/pi4-web/" + name, target_is_directory=True)
    build.chroot("chown", "-R", "pi4-web:pi4-web", "/var/cache/pi4-web")
    notices = root / "usr/share/doc/pi4-remote"
    notices.mkdir(parents=True)
    shutil.copyfile(SOURCE / "LICENSE.txt", notices / "LICENSE.txt")
    # OpenSSH's config check requires its normal privilege-separation directory.
    (root / "run/sshd").mkdir(mode=0o755, exist_ok=True)
    build.chroot("/usr/sbin/sshd", "-t", "-f", "/etc/pi4/sshd_config")
    build.chroot("systemd-analyze", "verify", *("/etc/systemd/system/" + name for name in SERVICES))
    # User sessions start through the authenticated native directory. Disabling
    # boot activation never stops a running desktop when applying this locally.
    build.chroot("systemctl", "disable", "pi4-desktop.service")
    build.chroot("systemctl", "enable", *BOOT_SERVICES)
    return {"guacamole": LOCK["guacamole"], "tomcat": LOCK["tomcat"], "xfdesktop": xfdesktop,
            "connections": ["Desktop", "Shell"], "username": "kali"}
