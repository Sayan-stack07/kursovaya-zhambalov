import hashlib
import json


def request_signature(method, path, query, body, timestamp, nonce, api_key):
    if isinstance(query, bytes):
        query = query.decode("ascii")
    if isinstance(body, bytes):
        body = body.decode("utf-8")
    params = [method.upper(), path, query, body, timestamp, nonce]
    line = json.dumps(params, ensure_ascii=False, separators=(",", ":"))
    return hashlib.md5((line + api_key).encode("utf-8")).hexdigest()
