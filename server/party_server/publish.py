"""`party-server publish APK [--build N] --version V [--notes TEXT]`: publish an app build
to the running server, which the app then offers as an update.

The server is found from the same config the server reads (`server.toml` / `PARTY_*`):
`http://<host>:<port>` with the configured token. `--url` and `--token` (or `PARTY_URL`)
point it at another server. `--build` defaults to the current Unix time, which fits
Android's versionCode until 2036; it must be greater than the latest published build.
The sha256 is computed here and checked by the server.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid

from . import config as configmod


def _multipart(fields: dict, file_field: str, filename: str, data: bytes) -> tuple[bytes, str]:
    boundary = "party-" + uuid.uuid4().hex
    parts = []
    for k, v in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{file_field}"; '
                 f'filename="{filename}"\r\nContent-Type: application/vnd.android.package-archive'
                 f'\r\n\r\n'.encode() + data + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def server_url(cfg) -> str:
    host = cfg.host if cfg.host not in ("0.0.0.0", "::", "") else "127.0.0.1"
    if ":" in host:
        host = f"[{host}]"
    return f"http://{host}:{cfg.port}"


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="party-server publish", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("apk")
    p.add_argument("--version", required=True, help="the app's version name, e.g. 0.1.0")
    p.add_argument("--build", type=int, default=0, help="build number (default: Unix time)")
    p.add_argument("--notes", default="")
    p.add_argument("--url", default="", help="server URL (default: from the server config)")
    p.add_argument("--token", default="", help="API token (default: from the server config)")
    args = p.parse_args(argv)

    try:
        with open(os.path.expanduser(args.apk), "rb") as f:
            data = f.read()
    except OSError as e:
        print(f"cannot read {args.apk}: {e}", file=sys.stderr)
        return 1
    cfg = configmod.load(generate_token=False)
    url = (args.url or os.environ.get("PARTY_URL") or server_url(cfg)).rstrip("/")
    token = args.token or cfg.token
    build = args.build or int(time.time())
    sha = hashlib.sha256(data).hexdigest()
    body, ctype = _multipart({"build": build, "version": args.version, "notes": args.notes,
                              "sha256": sha}, "file", os.path.basename(args.apk), data)
    req = urllib.request.Request(url + "/releases/android", data=body, method="POST",
                                 headers={"Content-Type": ctype, "Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            release = json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read()).get("detail")
        except Exception:  # noqa: BLE001
            detail = ""
        print(f"publish failed ({e.code}): {detail}", file=sys.stderr)
        return 1
    except (urllib.error.URLError, OSError) as e:
        print(f"the Party server at {url} did not answer: {getattr(e, 'reason', e)}", file=sys.stderr)
        return 1
    print(f"published build {release['build']} ({release['version']},"
          f" {release['size'] / 1048576:.1f} MB, sha256 {release['sha256'][:12]}) to {url}")
    return 0
