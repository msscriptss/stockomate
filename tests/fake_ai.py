"""A local stand-in for the AI services. It speaks both the OpenAI and the Claude protocol.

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
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                claude = self.path.split("?")[0].endswith("/messages")
                fake.requests.append(SimpleNamespace(
                    path=self.path, headers={k.lower(): v for k, v in self.headers.items()}, body=body, text=json.dumps(body)))
                if fake.status != 200:
                    kind = "application/json"
                    reply = json.dumps({"type": "error", "error": {"type": "invalid_request_error",
                                                                  "message": "sample refusal"}})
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

    def _claude(self, body):
        bulk = [t["name"] for t in body.get("tools", []) if "prices" in t["name"]]
        if bulk and "tool_result" not in json.dumps(body["messages"]):
            start = {"type": "tool_use", "id": "toolu_1", "name": bulk[0], "input": {}}
            delta = {"type": "input_json_delta", "partial_json": '{"tickers": "SAMPLEUP"}'}
            reason = "tool_use"
        else:
            start = {"type": "text", "text": ""}
            delta, reason = {"type": "text_delta", "text": self._answer()}, "end_turn"
        events = [
            {"type": "message_start", "message": {
                "id": "msg_1", "type": "message", "role": "assistant", "model": body["model"], "content": [],
                "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}}},
            {"type": "content_block_start", "index": 0, "content_block": start},
            {"type": "content_block_delta", "index": 0, "delta": delta},
            {"type": "content_block_stop", "index": 0},
            {"type": "message_delta", "delta": {"stop_reason": reason, "stop_sequence": None},
             "usage": {"output_tokens": 1}},
            {"type": "message_stop"},
        ]
        return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)
