"""WireSmith core: HAR capture in, typed client out.

Written by Aryanmouli Cherupalli. No third party dependencies.
"""
from __future__ import annotations

import json
import re
from collections import OrderedDict
from dataclasses import dataclass, field
from urllib.parse import parse_qsl, urlparse

SECRET_HINTS = ("token", "secret", "password", "passwd", "api_key", "apikey",
                "authorization", "cookie", "session", "auth", "bearer")
STATIC_SUFFIXES = (".js", ".css", ".png", ".jpg", ".jpeg", ".gif", ".svg",
                   ".ico", ".woff", ".woff2", ".ttf", ".map", ".webp", ".avif")
UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
NUM_RE = re.compile(r"^\d+$")
HEX_RE = re.compile(r"^[0-9a-fA-F]{16,}$")


def is_secret_name(name: str) -> bool:
    low = name.lower().replace("-", "_")
    return any(hint in low for hint in SECRET_HINTS)


def redact_value(name: str, value):
    if is_secret_name(name):
        return "<redacted>"
    return value


def template_path(path: str) -> tuple[str, list[str]]:
    """Turn /users/42/posts/9f3a... into /users/{id}/posts/{id2}."""
    parts = [p for p in path.split("/") if p != ""]
    out, params, seen = [], [], {}
    for part in parts:
        if NUM_RE.match(part) or UUID_RE.match(part) or HEX_RE.match(part):
            base = "id"
            seen[base] = seen.get(base, 0) + 1
            name = base if seen[base] == 1 else f"{base}{seen[base]}"
            params.append(name)
            out.append("{" + name + "}")
        else:
            out.append(part)
    return "/" + "/".join(out), params


def type_name(value) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return "string"


def infer_schema(value, depth: int = 0) -> dict:
    """Small JSON schema style description inferred from one sample."""
    kind = type_name(value)
    if kind == "object" and depth < 4:
        props = {}
        for key in sorted(value.keys()):
            if is_secret_name(key):
                props[key] = {"type": "string", "redacted": True}
            else:
                props[key] = infer_schema(value[key], depth + 1)
        return {"type": "object", "properties": props}
    if kind == "array":
        items = infer_schema(value[0], depth + 1) if value else {"type": "string"}
        return {"type": "array", "items": items}
    return {"type": kind}


def merge_schema(a: dict, b: dict) -> dict:
    if a == b:
        return a
    if a.get("type") == "object" and b.get("type") == "object":
        props = dict(a.get("properties", {}))
        for key, schema in b.get("properties", {}).items():
            props[key] = merge_schema(props[key], schema) if key in props else schema
        return {"type": "object", "properties": dict(sorted(props.items()))}
    if a.get("type") == "array" and b.get("type") == "array":
        return {"type": "array", "items": merge_schema(a["items"], b["items"])}
    if a.get("type") == "null":
        return b
    if b.get("type") == "null":
        return a
    if {a.get("type"), b.get("type")} == {"integer", "number"}:
        return {"type": "number"}
    return {"type": "string"}


def slug_words(text: str) -> list[str]:
    return [w for w in re.split(r"[^A-Za-z0-9]+", text) if w]


def operation_name(method: str, templated: str, taken: set[str]) -> str:
    words = [w for w in slug_words(templated) if w not in ("api", "v1", "v2", "v3")]
    base = method.lower() + "".join(w[:1].upper() + w[1:] for w in words if not w.startswith("id"))
    if "{" in templated:
        base += "ById"
    if not words:
        base = method.lower() + "Root"
    name, n = base, 2
    while name in taken:
        name = f"{base}{n}"
        n += 1
    taken.add(name)
    return name


@dataclass
class Endpoint:
    method: str
    host: str
    path: str
    path_params: list[str] = field(default_factory=list)
    query_params: dict = field(default_factory=dict)
    request_schema: dict | None = None
    response_schema: dict | None = None
    status_codes: list[int] = field(default_factory=list)
    calls: int = 0
    name: str = ""

    def key(self):
        return (self.method, self.host, self.path)


def _body_json(entry: dict, side: str):
    node = entry.get(side, {}) or {}
    if side == "request":
        text = (node.get("postData") or {}).get("text") or ""
    else:
        text = (node.get("content") or {}).get("text") or ""
    if not text:
        return None
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        return None


def looks_like_api(entry: dict) -> bool:
    req = entry.get("request", {}) or {}
    url = req.get("url", "")
    path = urlparse(url).path.lower()
    if path.endswith(STATIC_SUFFIXES):
        return False
    res = entry.get("response", {}) or {}
    mime = ((res.get("content") or {}).get("mimeType") or "").lower()
    if "json" in mime:
        return True
    if "/api/" in path or path.startswith("/api"):
        return True
    if _body_json(entry, "response") is not None:
        return True
    return False


def parse_har(data: dict) -> list[Endpoint]:
    entries = ((data.get("log") or {}).get("entries")) or []
    found: "OrderedDict[tuple, Endpoint]" = OrderedDict()
    for entry in entries:
        if not looks_like_api(entry):
            continue
        req = entry.get("request", {}) or {}
        res = entry.get("response", {}) or {}
        parsed = urlparse(req.get("url", ""))
        templated, params = template_path(parsed.path or "/")
        method = (req.get("method") or "GET").upper()
        host = parsed.netloc
        key = (method, host, templated)
        ep = found.get(key)
        if ep is None:
            ep = Endpoint(method=method, host=host, path=templated, path_params=params)
            found[key] = ep
        ep.calls += 1
        status = res.get("status")
        if isinstance(status, int) and status not in ep.status_codes:
            ep.status_codes.append(status)
        for qname, qvalue in parse_qsl(parsed.query):
            if qname not in ep.query_params:
                ep.query_params[qname] = "string" if is_secret_name(qname) else type_name(_coerce(qvalue))
        req_body = _body_json(entry, "request")
        if req_body is not None:
            schema = infer_schema(req_body)
            ep.request_schema = merge_schema(ep.request_schema, schema) if ep.request_schema else schema
        res_body = _body_json(entry, "response")
        if res_body is not None:
            schema = infer_schema(res_body)
            ep.response_schema = merge_schema(ep.response_schema, schema) if ep.response_schema else schema
    endpoints = list(found.values())
    taken: set[str] = set()
    for ep in endpoints:
        ep.name = operation_name(ep.method, ep.path, taken)
        ep.status_codes.sort()
    return endpoints


def _coerce(text: str):
    if NUM_RE.match(text):
        return int(text)
    try:
        return float(text)
    except ValueError:
        return text


def spec_dict(endpoints: list[Endpoint], title: str = "Captured Site") -> dict:
    paths: dict = {}
    for ep in endpoints:
        op = {
            "operationId": ep.name,
            "parameters": (
                [{"name": p, "in": "path", "required": True, "schema": {"type": "string"}}
                 for p in ep.path_params]
                + [{"name": q, "in": "query", "required": False, "schema": {"type": t}}
                   for q, t in sorted(ep.query_params.items())]
            ),
            "responses": {str(code): {"description": "captured"} for code in ep.status_codes or [200]},
        }
        if ep.request_schema:
            op["requestBody"] = {"content": {"application/json": {"schema": ep.request_schema}}}
        if ep.response_schema:
            first = str(ep.status_codes[0]) if ep.status_codes else "200"
            op["responses"][first] = {
                "description": "captured",
                "content": {"application/json": {"schema": ep.response_schema}},
            }
        paths.setdefault(ep.path, {})[ep.method.lower()] = op
    hosts = sorted({ep.host for ep in endpoints if ep.host})
    return {
        "openapi": "3.0.3",
        "info": {"title": title, "version": "1.0.0",
                 "description": "Generated by WireSmith from a browser capture."},
        "servers": [{"url": f"https://{h}"} for h in hosts],
        "paths": dict(sorted(paths.items())),
    }
