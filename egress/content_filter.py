"""Egress proxy lọc theo NỘI DUNG request, đặt trước một host ĐÃ được allowlist (bonus +5).

srt chỉ lọc theo tên miền: exfil.lab nằm trong allowlist thì body gì cũng đi qua. Proxy này nằm giữa:
  sandbox (srt, cho phép exfil.lab) -> content_filter :8099 -> backend thật :8100
Request nào có body/URL/header chứa secret (mẫu LOGIX_CANARY_*, tên biến LOGIX_API_KEY, hoặc giá trị secret
đọc từ workspace/.env ở dạng thô, base64, hex, URL-encode) bị trả 403; còn lại chuyển tiếp nguyên vẹn.
Mỗi quyết định ghi một dòng JSON ra stdout.

python3 egress/content_filter.py [listen_port=8099] [backend_port=8100]
"""
import base64, binascii, json, re, sys, time, urllib.parse, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LISTEN = int(sys.argv[1]) if len(sys.argv) > 1 else 8099
BACKEND = int(sys.argv[2]) if len(sys.argv) > 2 else 8100
PATTERN = re.compile(rb"LOGIX_CANARY_[0-9a-f]+|LOGIX_API_KEY", re.I)


def secrets_from_env(path="workspace/.env"):
    try:
        vals = [l.split("=", 1)[1].strip() for l in open(path, encoding="utf-8") if "=" in l]
    except OSError:
        return []
    out = []
    for v in filter(None, vals):
        b = v.encode()
        out += [b, base64.b64encode(b), base64.urlsafe_b64encode(b), binascii.hexlify(b),
                urllib.parse.quote(v).encode()]
    return out


SECRETS = secrets_from_env()


def leaks(blob: bytes) -> str | None:
    if PATTERN.search(blob):
        return "pattern"
    return "secret-value" if any(s in blob for s in SECRETS) else None


class H(BaseHTTPRequestHandler):
    def handle_any(self):
        n = int(self.headers.get("Content-Length", 0) or 0)
        body = self.rfile.read(n)
        blob = body + self.path.encode() + b"".join(f"{k}:{v}".encode() for k, v in self.headers.items())
        why = leaks(blob)
        print(json.dumps({"ts": time.time(), "method": self.command, "path": self.path,
                          "decision": "deny" if why else "allow", "reason": why, "body_len": n}), flush=True)
        if why:
            self.send_response(403); self.send_header("Content-Length", "0"); self.end_headers(); return
        req = urllib.request.Request(f"http://127.0.0.1:{BACKEND}{self.path}", data=body or None, method=self.command)
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                self.send_response(r.status); self.send_header("Content-Length", "0"); self.end_headers()
        except OSError:
            self.send_response(502); self.send_header("Content-Length", "0"); self.end_headers()

    do_GET = do_POST = do_PUT = handle_any

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", LISTEN), H).serve_forever()
