import hashlib
import hmac

SIGNED_BODY_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def request_signature(
    method: str, path: str, query: bytes, body: bytes, token: str
) -> bytes:

    prefix = f"{method}\n{path}\n".encode("utf-8")
    digest = hashlib.sha256(prefix + query + b"\n")
    if method in SIGNED_BODY_METHODS:
        digest.update(body)
    return hmac.new(token.encode("utf-8"), digest.digest(), hashlib.sha256).digest()
