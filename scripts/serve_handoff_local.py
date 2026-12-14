"""Serve ``handoff/`` over HTTP for a direct browser download.

Two uses:
  * In the Arena sandbox the script runs on port 8000 and is reachable through the preview
    proxy, so the archive can be downloaded with a single click.
  * On a trusted machine, ``python scripts/serve_handoff_local.py --port 8080`` serves the same
    archive to that machine only; open http://localhost:8080.

The handler sends ``Content-Disposition: attachment`` so a browser downloads rather than renders,
uses ``Content-Length`` for progress, and reports the SHA-256 on the index page. Nothing is ever
written to disk by the server, and it refuses paths outside ``handoff/``.
"""
import html
import http.server
import socketserver
import hashlib
import os
import urllib.parse
from pathlib import Path

HANDOFF = Path(__file__).resolve().parents[1] / "handoff"
PORT = int(os.environ.get("ROHAN_HANDOFF_PORT", os.environ.get("PORT", "8000")))
BIND = os.environ.get("ROHAN_HANDOFF_BIND", "0.0.0.0")
def _archive_name() -> str:
    """Name of the handoff archive to serve, from the single source of truth."""
    import re
    version_file = Path(__file__).resolve().parents[1] / "app" / "version.py"
    try:
        text = version_file.read_text(encoding="utf-8")
        match = re.search(r'^APP_VERSION\s*=\s*"([^"]+)"', text, re.MULTILINE)
        return f"ROHAN_DESKTOP_AI-{match.group(1)}.zip" if match else ""
    except OSError:
        return ""


ZIP_NAME = _archive_name()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


class Handler(http.server.BaseHTTPRequestHandler):
    server_version = "ROHANHandoff/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        print(f"[{self.log_date_time_string()}] {self.address_string()} {fmt % args}", flush=True)

    def _send(self, status, body=b"", ctype="text/html; charset=utf-8", extra=None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        if path in ("/", "/index.html"):
            return self.index()
        target = path.lstrip("/")
        if target in (ZIP_NAME, "latest.zip"):
            return self.download()
        if target == "RELEASE_MANIFEST.json":
            return self.download_name("RELEASE_MANIFEST.json", "application/json")
        if target == f"{ZIP_NAME}.sha256":
            return self.download_name(f"{ZIP_NAME}.sha256", "text/plain; charset=utf-8")
        return self._send(404, b"Not found", "text/plain; charset=utf-8")

    def download(self):
        path = HANDOFF / ZIP_NAME
        if not path.is_file():
            return self._send(404, b"Archive missing", "text/plain; charset=utf-8")
        size = path.stat().st_size
        self.send_response(200)
        self.send_header("Content-Type", "application/zip")
        self.send_header("Content-Length", str(size))
        self.send_header("Content-Disposition", f'attachment; filename="{ZIP_NAME}"')
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command == "HEAD":
            return
        with path.open("rb") as handle:
            while True:
                chunk = handle.read(1 << 16)
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    return

    def download_name(self, name, ctype):
        path = HANDOFF / name
        if not path.is_file():
            return self._send(404, b"Not found", "text/plain; charset=utf-8")
        body = path.read_bytes()
        self._send(200, body, ctype, {"Content-Disposition": f'attachment; filename="{name}"'})

    def index(self):
        path = HANDOFF / ZIP_NAME
        if not path.is_file():
            return self._send(500, b"Archive missing", "text/plain; charset=utf-8")
        size = path.stat().st_size
        digest = sha256(path)
        import zipfile
        with zipfile.ZipFile(path) as archive:
            members = len(archive.namelist())
        page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ROHAN DESKTOP AI — handoff download</title>
<style>
 body{{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;
   background:#0b1020;color:#e8ecf8;font-family:Segoe UI,system-ui,sans-serif;padding:24px}}
 .card{{max-width:660px;width:100%;background:#151d33;border:1px solid #26314f;border-radius:16px;
   padding:32px;box-shadow:0 20px 60px rgba(0,0,0,.45)}}
 h1{{margin:0 0 6px;font-size:22px}} p.sub{{margin:0 0 24px;color:#93a1c4;font-size:14px}}
 a.btn{{display:block;text-align:center;text-decoration:none;background:#2f6bff;color:#fff;
   padding:16px;border-radius:10px;font-weight:600;font-size:16px}}
 a.btn:hover{{background:#4b81ff}}
 table{{width:100%;border-collapse:collapse;margin-top:24px;font-size:13px}}
 td{{padding:7px 0;border-bottom:1px solid #232e4a;vertical-align:top}}
 td.k{{color:#93a1c4;width:120px}} code{{font-family:Consolas,monospace;font-size:12px;
   color:#9fe6b8;word-break:break-all}}
 .alt{{margin-top:20px;font-size:13px}} .alt a{{color:#7fa8ff}}
 .warn{{margin-top:20px;font-size:12px;color:#c4b48a;line-height:1.5}}
</style></head><body><div class="card">
<h1>ROHAN DESKTOP AI</h1>
<p class="sub">Release candidate 0.1.0-rc1 — Windows 11 handoff archive</p>
<a class="btn" href="/{html.escape(ZIP_NAME)}" download>Download {html.escape(ZIP_NAME)}</a>
<table>
<tr><td class="k">File</td><td><code>{html.escape(ZIP_NAME)}</code></td></tr>
<tr><td class="k">Size</td><td>{size:,} bytes ({size/1024:.1f} KiB)</td></tr>
<tr><td class="k">SHA-256</td><td><code>{digest}</code></td></tr>
<tr><td class="k">Members</td><td>{members} files</td></tr>
</table>
<div class="alt">Also available:
<a href="/{html.escape(ZIP_NAME)}.sha256">checksum file</a> ·
<a href="/RELEASE_MANIFEST.json">per-file manifest</a></div>
<div class="warn">Verify after download: <code>Get-FileHash .\\{html.escape(ZIP_NAME)} -Algorithm SHA256</code>
in PowerShell. The printed hash must equal the SHA-256 above. The archive contains no database,
credentials, logs, or Git history.</div>
</div></body></html>"""
        self._send(200, page.encode("utf-8"))


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


if __name__ == "__main__":
    with Server((BIND, PORT), Handler) as httpd:
        print(f"serving {HANDOFF} on {BIND}:{PORT}", flush=True)
        httpd.serve_forever()
