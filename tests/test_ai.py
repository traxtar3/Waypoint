import io
import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import ai
import app
import access_demo as access
import doc_reader
from intake import transcribe as intake_transcribe


class FakeModelServer:
    """Speaks just enough of the Ollama and OpenAI-compatible APIs for tests."""

    def __init__(self):
        self.requests = []
        self.reply = {
            "title": "Hotel booking",
            "category": "Reservation",
            "summary": "Two nights.",
        }
        self.tags = [
            {"name": "small-vision:3b", "details": {"parameter_size": "3B"}},
            {"name": "big-text:70b", "details": {"parameter_size": "70.6B"}},
            {"name": "embedder:latest", "details": {"parameter_size": "137M"}},
        ]
        self.capabilities = {
            "small-vision:3b": ["completion", "vision"],
            "big-text:70b": ["completion", "thinking"],
            "embedder:latest": ["embedding"],
        }
        self.reject_response_format = False
        self.reject_json_mode = False
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply_json(self, code, value):
                body = json.dumps(value).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                server.requests.append(("GET", self.path, None, dict(self.headers)))
                if self.path == "/api/tags":
                    return self.reply_json(200, {"models": server.tags})
                if self.path == "/v1/models":
                    return self.reply_json(
                        200, {"data": [{"id": "router-auto"}, {"id": "gpt-local"}]}
                    )
                self.reply_json(404, {"error": "not found"})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                server.requests.append(("POST", self.path, body, dict(self.headers)))
                if self.path == "/api/show":
                    return self.reply_json(
                        200, {"capabilities": server.capabilities[body["model"]]}
                    )
                if self.path == "/api/chat":
                    if server.reject_json_mode and "format" in body:
                        return self.reply_json(
                            501, {"error": "structured output is unavailable"}
                        )
                    content = (
                        server.reply
                        if isinstance(server.reply, str)
                        else json.dumps(server.reply)
                    )
                    if server.reject_json_mode:
                        content = "```json\n" + content + "\n```"
                    return self.reply_json(200, {"message": {"content": content}})
                if self.path == "/v1/chat/completions":
                    if server.reject_response_format and "response_format" in body:
                        return self.reply_json(
                            400, {"error": {"message": "response_format unsupported"}}
                        )
                    return self.reply_json(
                        200,
                        {
                            "model": "routed-model-7b",
                            "choices": [
                                {"message": {"content": json.dumps(server.reply)}}
                            ],
                        },
                    )
                self.reply_json(404, {"error": "not found"})

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_port}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def posts(self, path):
        return [r for r in self.requests if r[0] == "POST" and r[1] == path]


class AITest(unittest.TestCase):
    def setUp(self):
        self.server = FakeModelServer()
        self.addCleanup(self.server.close)
        ai._cache.clear()

    def cfg(self, **overrides):
        return ai.validate(
            {
                **ai.defaults(),
                "url": self.server.url,
                "default_model": "auto",
                **overrides,
            }
        )

    def test_validation_rejects_bad_settings(self):
        for bad in (
            {"api": "other"},
            {"url": "ftp://example"},
            {"url": "not a url"},
            {"timeout": 1},
            {"timeout": "soon"},
            {"models": "documents"},
        ):
            with self.assertRaises(ValueError):
                self.cfg(**bad)
        # Unknown tasks are ignored; blank task choices fall back to the default.
        cfg = self.cfg(models={"documents": " ", "nonexistent": "x"})
        self.assertEqual(cfg["models"], {})
        self.assertEqual(self.cfg(url=self.server.url + "/")["url"], self.server.url)

    def test_auto_picks_largest_capable_installed_model(self):
        cfg = self.cfg()
        models = ai.list_models(cfg)
        self.assertEqual(
            [m["name"] for m in models],
            ["small-vision:3b", "big-text:70b", "embedder:latest"],
        )
        self.assertEqual(models[2]["capabilities"], ["embedding"])
        self.assertEqual(ai.resolve(cfg, "documents"), "big-text:70b")
        self.assertEqual(
            ai.plan(cfg),
            {
                "documents": "big-text:70b",
                "images": "small-vision:3b",  # The only model with vision.
                "assistant": "big-text:70b",
            },
        )

    def test_auto_reports_when_nothing_can_do_the_task(self):
        self.server.tags = [self.server.tags[2]]
        cfg = self.cfg()
        with self.assertRaises(ai.AIError):
            ai.resolve(cfg, "documents")
        self.assertTrue(ai.plan(cfg)["documents"].startswith("Unavailable"))

    def test_router_alias_specific_and_per_task_models(self):
        self.assertEqual(
            ai.resolve(self.cfg(auto_model="router-auto"), "documents"), "router-auto"
        )
        cfg = self.cfg(default_model="small-vision:3b", models={"assistant": "auto"})
        self.assertEqual(ai.resolve(cfg, "documents"), "small-vision:3b")
        self.assertEqual(ai.resolve(cfg, "assistant"), "big-text:70b")
        cfg = self.cfg(default_model="auto", models={"documents": "custom:1b"})
        self.assertEqual(ai.resolve(cfg, "documents"), "custom:1b")

    def test_ollama_chat_requests_json_and_disables_thinking(self):
        text, model = ai.chat(
            self.cfg(), "documents", [{"role": "user", "content": "hi"}], max_tokens=123
        )
        self.assertEqual(model, "big-text:70b")
        self.assertEqual(json.loads(text)["title"], "Hotel booking")
        body = self.server.posts("/api/chat")[-1][2]
        self.assertEqual(body["format"], "json")
        self.assertIs(body["think"], False)
        self.assertEqual(body["options"]["num_predict"], 123)
        self.assertEqual(body["options"]["num_ctx"], ai.MIN_CONTEXT)
        big = [{"role": "user", "content": "x" * 40_000}]
        self.assertEqual(ai.context_size(big, 1000), 16384)
        self.assertEqual(ai.context_size(big * 10, 1000), ai.MAX_CONTEXT)
        # Non-thinking models don't get the think flag.
        ai.chat(
            self.cfg(default_model="small-vision:3b"),
            "documents",
            [{"role": "user", "content": "hi"}],
        )
        self.assertNotIn("think", self.server.posts("/api/chat")[-1][2])

    def test_models_without_json_mode_still_work(self):
        self.server.reject_json_mode = True
        trip = {"start_date": "2027-01-17"}
        result = doc_reader.analyze(self.cfg(), trip, [], "b.txt", "Booking", {"Other"})
        self.assertEqual(result["title"], "Hotel booking")
        first, second = self.server.posts("/api/chat")[-2:]
        self.assertIn("format", first[2])
        self.assertNotIn("format", second[2])
        self.assertEqual(ai.parse_json('Sure! {"a": 1} done'), {"a": 1})
        with self.assertRaises(ValueError):
            ai.parse_json("no json here")

    def test_openai_compatible_router(self):
        cfg = self.cfg(api="openai", api_key="secret-key", auto_model="router-auto")
        self.assertEqual(
            [m["name"] for m in ai.list_models(cfg)], ["router-auto", "gpt-local"]
        )
        text, model = ai.chat(cfg, "documents", [{"role": "user", "content": "hi"}])
        self.assertEqual(
            model, "routed-model-7b"
        )  # The model the router actually used.
        method, path, body, headers = self.server.posts("/v1/chat/completions")[-1]
        self.assertEqual(body["model"], "router-auto")
        self.assertEqual(body["response_format"], {"type": "json_object"})
        self.assertEqual(headers["Authorization"], "Bearer secret-key")
        # Servers that reject response_format are retried without it.
        self.server.reject_response_format = True
        ai.chat(cfg, "documents", [{"role": "user", "content": "hi"}])
        self.assertNotIn(
            "response_format", self.server.posts("/v1/chat/completions")[-1][2]
        )

    def test_unreachable_service_and_http_errors_are_clear(self):
        cfg = self.cfg(url="http://127.0.0.1:9")
        with self.assertRaisesRegex(ai.AIError, "unavailable"):
            ai.list_models(cfg)
        with self.assertRaisesRegex(ai.AIError, "404"):
            ai._request(self.cfg(), "/missing")

    def test_document_reading_uses_configured_service(self):
        trip = {"start_date": "2027-01-17"}
        result = doc_reader.analyze(
            self.cfg(), trip, ["Naha"], "b.txt", "Booking for two nights", {"Other"}
        )
        self.assertEqual(
            (result["title"], result["category"], result["model"]),
            ("Hotel booking", "Reservation", "big-text:70b"),
        )
        sent = self.server.posts("/api/chat")[-1][2]["messages"]
        self.assertIn("friends", sent[0]["content"])
        self.server.reply = "not json at all"
        with self.assertRaisesRegex(ValueError, "big-text:70b did not return"):
            doc_reader.analyze(self.cfg(), trip, [], "b.txt", "Booking", {"Other"})
        with self.assertRaisesRegex(ValueError, "unavailable"):
            doc_reader.analyze(
                self.cfg(url="http://127.0.0.1:9"), trip, [], "b.txt", "x", {"Other"}
            )

    def test_images_are_sent_to_vision_models(self):
        png = b"\x89PNG\r\n\x1a\nfake"
        self.server.reply = "Gate 12, boarding 9:40"
        text, model = intake_transcribe(self.cfg(), [png, png])
        self.assertEqual(model, "small-vision:3b")
        self.assertIn("[Page 2]", text)
        body = self.server.posts("/api/chat")[-1][2]
        self.assertEqual(body["model"], "small-vision:3b")
        self.assertEqual(len(body["messages"][0]["images"]), 1)
        self.assertNotIn("format", body)
        # OpenAI-compatible servers get image parts.
        cfg = self.cfg(api="openai", auto_model="router-auto")
        intake_transcribe(cfg, [png])
        content = self.server.posts("/v1/chat/completions")[-1][2]["messages"][0][
            "content"
        ]
        self.assertEqual(content[1]["type"], "image_url")
        self.assertTrue(
            content[1]["image_url"]["url"].startswith("data:image/png;base64,")
        )

    def test_admin_settings_api(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            app, "DB", Path(tmp) / "ai.db"
        ), patch.object(app, "ACCESS_DEMO", True):
            app.init()
            with app.connect() as db:
                admin, _ = access.login(db, "admin@example.invalid")
                member, _ = access.login(db, "alex@example.invalid")

            def call(path, token, p=None):
                result = []
                body = json.dumps(p).encode() if p is not None else b""
                h = SimpleNamespace(
                    path=path,
                    headers={
                        "Content-Type": "application/json",
                        "Content-Length": str(len(body)),
                        "Cookie": "waypoint_demo_session=" + token,
                    },
                    rfile=io.BytesIO(body),
                    send=lambda code, data, *args, **kwargs: result.append(
                        (code, data)
                    ),
                )
                (app.Handler.do_POST if p is not None else app.Handler.do_GET)(h)
                return result[0]

            self.assertEqual(call("/api/admin/ai", member)[0], 403)
            self.assertEqual(call("/api/admin/ai", member, {"api": "ollama"})[0], 403)
            self.assertEqual(call("/api/admin/ai/models", member, {})[0], 403)
            code, data = call("/api/admin/ai", admin)
            self.assertEqual(code, 200)
            self.assertNotIn("api_key", data["config"])
            self.assertEqual(
                [t["key"] for t in data["tasks"]], ["documents", "images", "assistant"]
            )

            settings = {
                "api": "ollama",
                "url": self.server.url,
                "api_key": "top-secret",
                "auto_model": "",
                "default_model": "auto",
                "models": {"assistant": "small-vision:3b"},
                "timeout": 60,
            }
            code, data = call("/api/admin/ai", admin, settings)
            self.assertEqual(code, 200)
            self.assertTrue(data["config"]["api_key_set"])
            self.assertNotIn("top-secret", json.dumps(data))
            # Saving without a key keeps the stored one; clear_api_key removes it.
            call("/api/admin/ai", admin, {**settings, "api_key": ""})
            with app.connect() as db:
                self.assertEqual(ai.config(db)["api_key"], "top-secret")
                self.assertEqual(
                    ai.config(db)["models"], {"assistant": "small-vision:3b"}
                )
            call(
                "/api/admin/ai",
                admin,
                {**settings, "api_key": "", "clear_api_key": True},
            )
            with app.connect() as db:
                self.assertEqual(ai.config(db)["api_key"], "")
            self.assertEqual(
                call("/api/admin/ai", admin, {**settings, "url": "nope"})[0], 400
            )

            code, data = call("/api/admin/ai/models", admin, {"url": self.server.url})
            self.assertTrue(data["ok"])
            self.assertEqual(len(data["models"]), 3)
            self.assertEqual(
                data["plan"],
                {
                    "documents": "big-text:70b",
                    "images": "small-vision:3b",
                    "assistant": "small-vision:3b",
                },
            )
            code, data = call(
                "/api/admin/ai/models", admin, {"url": "http://127.0.0.1:9"}
            )
            self.assertFalse(data["ok"])
            self.assertIn("unavailable", data["error"])


if __name__ == "__main__":
    unittest.main()
