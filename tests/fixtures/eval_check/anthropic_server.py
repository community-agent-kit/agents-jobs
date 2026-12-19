"""Локальный сервер вместо API Anthropic для офлайн-проверки настоящего класса AnthropicLlm.

Запуск: ANTHROPIC_EXPECT_KEY=<ключ> python anthropic_server.py <режим> <файл-счётчик>
  quota   — на каждый запрос 429 rate_limit_error с retry-after 3600 (ждать бессмысленно);
  error   — на каждый запрос 400 invalid_request_error;
  ok      — на каждый запрос 200 с ответом «ВЕРДИКТ: ПРИНЯТЬ»;
  flaky   — первый запрос 529 overloaded_error, дальше как ok (повтор на сбое сервера);
  garbled — 200 с длинным (3000 знаков) ответом без строки вердикта; в нём присланный ключ.
Слушает 127.0.0.1 на свободном порту и печатает его первой строкой: «PORT <n>».
Каждый запрос дописывает в файл-счётчик строку «<путь> <модель> key=<ok|bad>» — само значение
ключа в файл не попадает. В тело ошибки сервер вставляет присланный ключ: так проверяется,
что eval не печатает ответ API (и ключ) целиком.
"""

from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler
from http.server import ThreadingHTTPServer
import os

MODE, HITS = sys.argv[1], sys.argv[2]
EXPECT = os.environ.get("ANTHROPIC_EXPECT_KEY", "")
LOCK = threading.Lock()
COUNT = {"n": 0}


class Handler(BaseHTTPRequestHandler):
  def do_POST(self) -> None:  # noqa: N802
    raw_body = self.rfile.read(int(self.headers.get("content-length", 0)))
    try:
      model = json.loads(raw_body).get("model", "?")
    except ValueError:
      model = "?"
    # SDK 2.x шлёт ключ как «Authorization: Bearer <ключ>», прежние — в x-api-key
    key = str(self.headers.get("x-api-key") or str(self.headers.get("authorization")).removeprefix("Bearer "))
    with LOCK:
      COUNT["n"] += 1
      n = COUNT["n"]
      with open(HITS, "a", encoding="utf-8") as f:
        f.write(f"{self.path.split('?')[0]} {model} key={'ok' if key == EXPECT else 'bad'}\n")
    headers = {}
    if MODE == "quota":
      code, body = 429, {"type": "error", "error": {"type": "rate_limit_error",
                                                    "message": f"This request would exceed your rate limit. key={key}"}}
      headers["retry-after"] = "3600"
    elif MODE == "error":
      code, body = 400, {"type": "error", "error": {"type": "invalid_request_error",
                                                    "message": f"model: not found. key={key}"}}
    elif MODE == "flaky" and n == 1:
      code, body = 529, {"type": "error", "error": {"type": "overloaded_error", "message": f"Overloaded. key={key}"}}
    elif MODE == "garbled":
      code, body = 200, {"id": "msg_offline", "type": "message", "role": "assistant", "model": model,
                         "content": [{"type": "text", "text": f"Думаю, нужно подумать. key={key} " + "ы" * 3000}],
                         "stop_reason": "end_turn", "stop_sequence": None,
                         "usage": {"input_tokens": 10, "output_tokens": 5}}
    else:
      code, body = 200, {"id": "msg_offline", "type": "message", "role": "assistant", "model": model,
                         "content": [{"type": "text", "text": "ВЕРДИКТ: ПРИНЯТЬ"}],
                         "stop_reason": "end_turn", "stop_sequence": None,
                         "usage": {"input_tokens": 10, "output_tokens": 5}}
    raw = json.dumps(body, ensure_ascii=False).encode()
    self.send_response(code)
    self.send_header("content-type", "application/json")
    self.send_header("content-length", str(len(raw)))
    for k, v in headers.items():
      self.send_header(k, v)
    self.end_headers()
    self.wfile.write(raw)

  def log_message(self, *args) -> None:  # noqa: ANN002
    pass


srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
print(f"PORT {srv.server_address[1]}", flush=True)
srv.serve_forever()
