"""Persistent local trust anchor; only the server key enters the image."""
from dataclasses import dataclass, field
from pathlib import Path
import secrets
import shutil
import tempfile


ADDRESS = "10.78.0.1"
HOSTNAME = "pi4"
PUBLIC_NAME = "pi4-ca.crt"


@dataclass(frozen=True)
class CertificateFiles:
    ca_certificate: str
    server_certificate: str
    server_key: str = field(repr=False)


def _check_ca(build, openssl, directory):
    certificate, key = directory / "ca.crt", directory / "ca.key"
    if any(path.is_symlink() or not path.is_file() for path in (certificate, key)):
        raise RuntimeError("Die lokale Zertifikatsbasis ist unvollständig. Vorhandene CA prüfen; sie wird nicht ersetzt.")
    key.chmod(0o600)
    try:
        build.run([openssl, "pkey", "-in", str(key), "-check", "-noout"])
        public_key = build.run([openssl, "pkey", "-in", str(key), "-pubout"])
        public_certificate = build.run([openssl, "x509", "-in", str(certificate), "-pubkey", "-noout"])
        constraints = build.run([openssl, "x509", "-in", str(certificate), "-ext", "basicConstraints", "-noout"])
        if public_key != public_certificate or "CA:TRUE" not in constraints:
            raise ValueError("CA-Zertifikat und Schlüssel passen nicht zusammen.")
        build.run([openssl, "verify", "-x509_strict", "-check_ss_sig", "-CAfile", str(certificate), str(certificate)])
    except (RuntimeError, ValueError) as error:
        raise RuntimeError("Die vorhandene lokale Zertifikatsbasis ist ungültig. Sie wird nicht automatisch ersetzt.") from error
    return certificate, key


def prepare(build, private_dir, output_dir):
    """Reuse a valid local CA, issue a fresh server certificate, export public CA."""
    openssl = shutil.which("openssl")
    if not openssl:
        raise RuntimeError("Bauwerkzeug fehlt: openssl")
    private_dir, output_dir = Path(private_dir), Path(output_dir)
    if private_dir.is_symlink():
        raise RuntimeError("Das private Zertifikatsverzeichnis darf keine Verknüpfung sein.")
    private_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    private_dir.chmod(0o700)
    ca_dir = private_dir / "ca"
    if ca_dir.is_symlink():
        raise RuntimeError("Die lokale Zertifikatsbasis darf keine Verknüpfung sein.")
    if not ca_dir.exists():
        with tempfile.TemporaryDirectory(prefix=".ca-", dir=private_dir) as temporary:
            staging = Path(temporary)
            build.run([openssl, "req", "-x509", "-newkey", "rsa:3072", "-sha256", "-noenc", "-batch",
                       "-keyout", str(staging / "ca.key"), "-out", str(staging / "ca.crt"),
                       "-days", "3650", "-subj", "/CN=Pi4 local CA",
                       "-addext", "basicConstraints=critical,CA:TRUE,pathlen:0",
                       "-addext", "keyUsage=critical,keyCertSign,cRLSign",
                       "-addext", "subjectKeyIdentifier=hash"])
            _check_ca(build, openssl, staging)
            staging.rename(ca_dir)
    ca_certificate, ca_key = _check_ca(build, openssl, ca_dir)
    with tempfile.TemporaryDirectory(prefix=".server-", dir=private_dir) as temporary:
        staging = Path(temporary)
        key, request, certificate = staging / "server.key", staging / "server.csr", staging / "server.crt"
        build.run([openssl, "req", "-new", "-newkey", "rsa:2048", "-sha256", "-noenc", "-batch",
                   "-keyout", str(key), "-out", str(request), "-subj", f"/CN={ADDRESS}"])
        key.chmod(0o600)
        extensions = staging / "server.ext"
        extensions.write_text("basicConstraints=critical,CA:FALSE\n"
                              "keyUsage=critical,digitalSignature,keyEncipherment\n"
                              "extendedKeyUsage=serverAuth\n"
                              f"subjectAltName=IP:{ADDRESS},DNS:{HOSTNAME}\n"
                              "subjectKeyIdentifier=hash\n"
                              "authorityKeyIdentifier=keyid,issuer\n", encoding="ascii")
        build.run([openssl, "x509", "-req", "-in", str(request), "-CA", str(ca_certificate),
                   "-CAkey", str(ca_key), "-set_serial", hex(secrets.randbits(159) or 1),
                   "-sha256", "-days", "397", "-extfile", str(extensions), "-out", str(certificate)])
        build.run([openssl, "verify", "-x509_strict", "-purpose", "sslserver", "-verify_ip", ADDRESS,
                   "-CAfile", str(ca_certificate), str(certificate)])
        build.run([openssl, "verify", "-x509_strict", "-purpose", "sslserver", "-verify_hostname", HOSTNAME,
                   "-CAfile", str(ca_certificate), str(certificate)])
        files = CertificateFiles(ca_certificate.read_text(encoding="ascii"),
                                 certificate.read_text(encoding="ascii"), key.read_text(encoding="ascii"))
    output_dir.mkdir(parents=True, exist_ok=True)
    public = output_dir / PUBLIC_NAME
    if public.is_symlink() or (public.exists() and public.read_text(encoding="ascii") != files.ca_certificate):
        raise RuntimeError("Im Ausgabeordner liegt bereits ein anderes Vertrauenszertifikat.")
    public.write_text(files.ca_certificate, encoding="ascii")
    public.chmod(0o644)
    return files
