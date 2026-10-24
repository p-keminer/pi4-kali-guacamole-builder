"""Standard nginx TLS endpoint and public certificate download for Guacamole."""


NGINX_CONFIG = """# Fit the entry-document map keys on ARM builds with a 32-byte default.
map_hash_bucket_size 64;

map $http_upgrade $pi4_connection_upgrade {
    default upgrade;
    '' close;
}

# Always read the entry document so it exposes the current UI asset revision.
# Other resources retain normal conditional requests and native caching.
map $uri $pi4_index_modified_since {
    default $http_if_modified_since;
    /remote/ '';
    /remote/index.html '';
}
map $uri $pi4_index_none_match {
    default $http_if_none_match;
    /remote/ '';
    /remote/index.html '';
}

server {
    listen 0.0.0.0:80 default_server;
    server_name _;
    access_log off;

    location = /cert {
        alias /etc/pi4/tls/ca.crt;
        default_type application/x-x509-ca-cert;
        add_header Content-Disposition 'attachment; filename="pi4-ca.crt"';
    }
    location = /pi4-ca.crt {
        alias /etc/pi4/tls/ca.crt;
        default_type application/x-x509-ca-cert;
        add_header Content-Disposition 'attachment; filename="pi4-ca.crt"';
    }
    location / { return 404; }
}

server {
    listen 0.0.0.0:443 ssl default_server;
    server_name _;
    ssl_certificate /etc/pi4/tls/server.crt;
    ssl_certificate_key /etc/pi4/tls/server.key;
    ssl_protocols TLSv1.2 TLSv1.3;
    access_log off;

    location = /cert {
        alias /etc/pi4/tls/ca.crt;
        default_type application/x-x509-ca-cert;
        add_header Content-Disposition 'attachment; filename="pi4-ca.crt"';
    }
    location = / { return 302 /remote/; }
    location = /remote { return 301 /remote/; }
    location /remote/ {
        proxy_pass http://127.0.0.1:8080;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection $pi4_connection_upgrade;
        proxy_set_header If-Modified-Since $pi4_index_modified_since;
        proxy_set_header If-None-Match $pi4_index_none_match;
        proxy_buffering off;
        proxy_request_buffering off;
        proxy_read_timeout 3600s;
        proxy_send_timeout 3600s;
        client_max_body_size 0;
    }
    location / { return 404; }
}
"""


def render(certificates):
    return {
        "etc/pi4/tls/ca.crt": (0o644, certificates.ca_certificate),
        "etc/pi4/tls/server.crt": (0o644, certificates.server_certificate),
        "etc/pi4/tls/server.key": (0o600, certificates.server_key),
        "etc/nginx/conf.d/pi4-remote.conf": (0o644, NGINX_CONFIG),
        "etc/systemd/system/nginx.service.d/pi4-firewall.conf": (0o644, "[Unit]\nRequires=nftables.service\nAfter=nftables.service\n"),
    }


def install(build, certificates):
    default = build.root / "etc/nginx/sites-enabled/default"
    if default.exists() or default.is_symlink():
        if not default.is_symlink() or str(default.readlink()) not in (
                "/etc/nginx/sites-available/default", "../sites-available/default"):
            raise RuntimeError("Unerwartete nginx-Standardkonfiguration; nicht überschrieben.")
        default.unlink()
    for relative, (mode, content) in render(certificates).items():
        build.write(relative, content, mode)
    build.chroot("nginx", "-t")
    build.chroot("systemctl", "enable", "nginx.service")
