import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from wiresmith.cli import SAMPLE_HAR, describe, main, write_bundle
from wiresmith.core import (infer_schema, is_secret_name, merge_schema,
                            parse_har, spec_dict, template_path)
from wiresmith.generate import python_client, typescript_client


def entry(method, url, status=200, req_body=None, res_body=None, mime="application/json"):
    e = {"request": {"method": method, "url": url},
         "response": {"status": status,
                      "content": {"mimeType": mime,
                                  "text": json.dumps(res_body) if res_body is not None else ""}}}
    if req_body is not None:
        e["request"]["postData"] = {"text": json.dumps(req_body)}
    return e


class TemplateTests(unittest.TestCase):
    def test_numeric_id(self):
        self.assertEqual(template_path("/users/42/posts"), ("/users/{id}/posts", ["id"]))

    def test_uuid_and_second_id(self):
        path, params = template_path("/a/123e4567-e89b-12d3-a456-426614174000/b/99")
        self.assertEqual(path, "/a/{id}/b/{id2}")
        self.assertEqual(params, ["id", "id2"])

    def test_plain_path_unchanged(self):
        self.assertEqual(template_path("/api/products"), ("/api/products", []))


class SchemaTests(unittest.TestCase):
    def test_infer_object(self):
        schema = infer_schema({"id": 1, "name": "x", "price": 1.5, "ok": True})
        self.assertEqual(schema["properties"]["id"]["type"], "integer")
        self.assertEqual(schema["properties"]["price"]["type"], "number")
        self.assertEqual(schema["properties"]["ok"]["type"], "boolean")

    def test_secret_fields_marked(self):
        schema = infer_schema({"apiKey": "sk-live-123", "name": "x"})
        self.assertTrue(schema["properties"]["apiKey"].get("redacted"))

    def test_merge_adds_fields(self):
        merged = merge_schema(infer_schema({"a": 1}), infer_schema({"b": "x"}))
        self.assertEqual(sorted(merged["properties"]), ["a", "b"])

    def test_merge_int_and_float(self):
        self.assertEqual(merge_schema({"type": "integer"}, {"type": "number"}), {"type": "number"})

    def test_secret_names(self):
        self.assertTrue(is_secret_name("Authorization"))
        self.assertTrue(is_secret_name("session_token"))
        self.assertFalse(is_secret_name("productId"))


class ParseTests(unittest.TestCase):
    def test_sample_finds_three_endpoints(self):
        endpoints = parse_har(SAMPLE_HAR)
        self.assertEqual(len(endpoints), 3)

    def test_static_files_ignored(self):
        har = {"log": {"entries": [entry("GET", "https://x.com/app.js", mime="application/javascript")]}}
        self.assertEqual(parse_har(har), [])

    def test_same_endpoint_clustered(self):
        har = {"log": {"entries": [
            entry("GET", "https://x.com/api/users/1", res_body={"id": 1}),
            entry("GET", "https://x.com/api/users/2", res_body={"id": 2, "name": "A"}),
        ]}}
        endpoints = parse_har(har)
        self.assertEqual(len(endpoints), 1)
        self.assertEqual(endpoints[0].calls, 2)
        self.assertIn("name", endpoints[0].response_schema["properties"])

    def test_query_params_typed(self):
        endpoints = parse_har(SAMPLE_HAR)
        listing = [e for e in endpoints if e.path == "/api/products"][0]
        self.assertEqual(listing.query_params["page"], "integer")

    def test_operation_names_unique(self):
        endpoints = parse_har(SAMPLE_HAR)
        names = [e.name for e in endpoints]
        self.assertEqual(len(names), len(set(names)))

    def test_empty_har(self):
        self.assertEqual(parse_har({}), [])
        self.assertIn("No API calls", describe([]))


class GenerateTests(unittest.TestCase):
    def setUp(self):
        self.endpoints = parse_har(SAMPLE_HAR)

    def test_python_client_compiles(self):
        compile(python_client(self.endpoints), "client.py", "exec")

    def test_python_client_has_methods(self):
        text = python_client(self.endpoints)
        for ep in self.endpoints:
            self.assertIn(f"def {ep.name}(", text)

    def test_typescript_client_shape(self):
        text = typescript_client(self.endpoints)
        self.assertIn("export class SiteClient", text)
        self.assertIn("async getProducts", text)

    def test_no_secret_values_leak(self):
        bundle = python_client(self.endpoints) + typescript_client(self.endpoints)
        bundle += json.dumps(spec_dict(self.endpoints))
        self.assertNotIn("abc123", bundle)

    def test_spec_is_openapi(self):
        spec = spec_dict(self.endpoints, "Shop")
        self.assertEqual(spec["openapi"], "3.0.3")
        self.assertIn("/api/products/{id}", spec["paths"])
        self.assertEqual(spec["servers"], [{"url": "https://shop.example.com"}])

    def test_bundle_written(self):
        with tempfile.TemporaryDirectory() as tmp:
            written = write_bundle(self.endpoints, tmp, "Shop")
            self.assertEqual(written, ["README.md", "client.py", "client.ts",
                                       "example_usage.py", "openapi.json"])
            compile(Path(tmp, "client.py").read_text(), "client.py", "exec")


class CliTests(unittest.TestCase):
    def test_demo_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(main(["demo", "--out", tmp]), 0)
            self.assertTrue(Path(tmp, "client.py").exists())

    def test_generate_from_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            har = Path(tmp, "capture.har")
            har.write_text(json.dumps(SAMPLE_HAR))
            out = Path(tmp, "out")
            self.assertEqual(main(["generate", str(har), "--out", str(out), "--title", "Shop"]), 0)
            self.assertTrue((out / "openapi.json").exists())

    def test_inspect_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            har = Path(tmp, "capture.har")
            har.write_text(json.dumps(SAMPLE_HAR))
            self.assertEqual(main(["inspect", str(har)]), 0)


if __name__ == "__main__":
    unittest.main()
