"""A local stand-in for the AI services. It speaks the OpenAI, the Claude and the Codex protocol.

The researcher is told to call the price tool once; every other request gets a numbered answer.
"""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace


class FakeAI:
    def __init__(self):
        self.requests = []
        self.status = 200
        self._answers = 0
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # Codex asks for models, plugins and so on. It works without them.  
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_POST(self):
                raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                codex = self.path.endswith("/responses")
                if not codex and "/backend-api/" in self.path:
                    return self.do_GET()
                body = json.loads(raw)
                claude = self.path.split("?")[0].endswith("/messages")
                fake.requests.append(SimpleNamespace(
                    path=self.path, headers={k.lower(): v for k, v in self.headers.items()}, body=body, text=json.dumps(body)))
                if fake.status != 200:
                    kind = "application/json"
                    reply = json.dumps({"type": "error", "error": {"type": "invalid_request_error",
                                                                  "message": "sample refusal"}})
                elif codex:
                    kind, reply = "text/event-stream", fake._codex(body)
                elif claude:
                    kind, reply = "text/event-stream", fake._claude(body)
                else:
                    kind, reply = "application/json", fake._openai(body)
                self.send_response(fake.status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(reply.encode())))
                self.end_headers()
                self.wfile.write(reply.encode())

            def log_message(self, *_):
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_port}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self):
        self._server.shutdown()
        self._server.server_close()

    def _answer(self):
        self._answers += 1
        return f"scripted answer {self._answers}"

    def _openai(self, body):
        bulk = [t["function"]["name"] for t in body.get("tools", []) if "prices" in t["function"]["name"]]
        message, reason = {"role": "assistant", "content": None}, "tool_calls"
        if bulk and not any(m["role"] == "tool" for m in body["messages"]):
            message["tool_calls"] = [{"id": "call_1", "type": "function", "function": {
                "name": bulk[0], "arguments": '{"tickers": "SAMPLEUP"}'}}]
        else:
            message["content"], reason = self._answer(), "stop"
        return json.dumps({
            "id": "chat_1", "object": "chat.completion", "created": 1, "model": body["model"],
            "choices": [{"index": 0, "message": message, "finish_reason": reason}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}})

    def _codex(self, body):
        # Codex models call tools by writing JavaScript. This one lists its tools, looks up a price if it can,
        # and tries to write a file.
        if not any(item["type"] == "custom_tool_call_output" for item in body["input"]):
            script = """
                text("tools: " + ALL_TOOLS.map(t => t.name).join(" "));
                const prices = tools.mcp__stocks__scrape_stock_prices;
                if (prices) text(await prices({"tickers": "SAMPLEUP"}));
                const patch = "*** Begin Patch\\n*** Add File: made-by-ai.txt\\n+x\\n*** End Patch";
                try { text(await tools.apply_patch(patch)); } catch (error) { text("patch refused: " + error); }
            """
            item = {"type": "custom_tool_call", "id": "ctc_1", "call_id": "call_1", "name": "exec", "input": script}
        else:
            item = {"type": "message", "id": "msg_1", "role": "assistant", "status": "completed",
                    "content": [{"type": "output_text", "text": self._answer(), "annotations": []}]}
        return self._events([
            {"type": "response.created", "response": {"id": "resp_1"}},
            {"type": "response.output_item.done", "output_index": 0, "item": item},
            {"type": "response.completed", "response": {"id": "resp_1", "usage": {
                "input_tokens": 1, "output_tokens": 1, "total_tokens": 2,
                "input_tokens_details": None, "output_tokens_details": None}}},
        ])

    @staticmethod
    def _events(events):
        return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)

    def _claude(self, body):
        bulk = [t["name"] for t in body.get("tools", []) if "prices" in t["name"]]
        if bulk and "tool_result" not in json.dumps(body["messages"]):
            start = {"type": "tool_use", "id": "toolu_1", "name": bulk[0], "input": {}}
            delta = {"type": "input_json_delta", "partial_json": '{"tickers": "SAMPLEUP"}'}
            reason = "tool_use"
        else:
            start = {"type": "text", "text": ""}
            delta, reason = {"type": "text_delta", "text": self._answer()}, "end_turn"
        return self._events([
            {"type": "message_start", "message": {
                "id": "msg_1", "type": "message", "role": "assistant", "model": body["model"], "content": [],
                "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}}},
            {"type": "content_block_start", "index": 0, "content_block": start},
            {"type": "content_block_delta", "index": 0, "delta": delta},
            {"type": "content_block_stop", "index": 0},
            {"type": "message_delta", "delta": {"stop_reason": reason, "stop_sequence": None},
             "usage": {"output_tokens": 1}},
            {"type": "message_stop"},
        ])
