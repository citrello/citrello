"""A pretend Google for "Continue with Google" tests: serves public keys at /certs (like googleapis.com/oauth2/v3/certs)
and makes ID tokens signed with the matching private key. Needs the `cryptography` package."""
import base64
import http.server
import json
import os
import threading
import time

from cryptography.hazmat.primitives import hashes, serialization  # noqa: F401
from cryptography.hazmat.primitives.asymmetric import padding, rsa

PORT = 8796
CLIENT_ID = "test-client.apps.googleusercontent.com"
KID = "test-key-" + base64.urlsafe_b64encode(os.urandom(6)).decode()  # new each run: the server caches keys by name
_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _b64(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _int(n):
    return _b64(n.to_bytes((n.bit_length() + 7) // 8, "big"))


def jwks():
    pub = _key.public_key().public_numbers()
    return {"keys": [{"kty": "RSA", "alg": "RS256", "use": "sig", "kid": KID, "n": _int(pub.n), "e": _int(pub.e)}]}


def id_token(email, aud=CLIENT_ID, verified=True, exp_in=3600, key=None, iss="https://accounts.google.com"):
    head = _b64(json.dumps({"alg": "RS256", "kid": KID, "typ": "JWT"}).encode())
    t = int(time.time())
    body = _b64(json.dumps({"iss": iss, "aud": aud, "sub": "1234567890", "email": email, "email_verified": verified,
                            "iat": t, "exp": t + exp_in, "name": "Test Person"}).encode())
    sig = (key or _key).sign(f"{head}.{body}".encode(), padding.PKCS1v15(), hashes.SHA256())
    return f"{head}.{body}.{_b64(sig)}"


def other_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


class _H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        data = json.dumps(jwks()).encode()
        self.send_response(200 if self.path.startswith(("/certs", "/button")) else 404)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


_server = None


def start():
    global _server
    if _server is None:
        try:
            _server = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), _H)
        except OSError:  # already running (another test started it)
            return
        threading.Thread(target=_server.serve_forever, daemon=True).start()
