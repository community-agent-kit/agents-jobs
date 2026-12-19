"""Локальный сервер вместо Gemini API для офлайн-проверки настоящего класса Gemini.

Запуск: python tests/quota_server.py <режим> <файл-счётчик>
  quota — на каждый запрос 429 RESOURCE_EXHAUSTED с дневной квотой (retryDelay 36000s);
  error — на каждый запрос 400 INVALID_ARGUMENT («ключ неверен»).
Слушает 127.0.0.1 на свободном порту и печатает его первой строкой: «PORT <n>».
Каждый запрос дописывает строку в файл-счётчик. В тело ошибки сервер вставляет
присланный ключ: так проверяется, что eval не печатает ответ API (и ключ) целиком.
"""

from __future__ import annotations

import json
import sys
from http.server import BaseHTTPRequestHandler
from http.server import HTTPServer

MODE, HITS = sys.argv[1], sys.argv[2]


class Handler(BaseHTTPRequestHandler):
  def do_POST(self) -> None:  # noqa: N802
    self.rfile.read(int(self.headers.get("content-length", 0)))
    with open(HITS, "a", encoding="utf-8") as f:
      f.write(f"{self.path}\n")
    key = str(self.headers.get("x-goog-api-key"))
    if MODE == "quota":
      code, body = 429, {"error": {
          "code": 429, "status": "RESOURCE_EXHAUSTED", "message": f"You exceeded your current quota. key={key}",
          "details": [
              {"@type": "type.googleapis.com/google.rpc.QuotaFailure",
               "violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]},
              {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "36000s"}]}}
    else:
      code, body = 400, {"error": {"code": 400, "status": "INVALID_ARGUMENT",
                                   "message": f"API key not valid. key={key}"}}
    raw = json.dumps(body).encode()
    self.send_response(code)
    self.send_header("content-type", "application/json")
    self.send_header("content-length", str(len(raw)))
    self.end_headers()
    self.wfile.write(raw)

  def log_message(self, *args) -> None:  # noqa: ANN002
    pass


srv = HTTPServer(("127.0.0.1", 0), Handler)
print(f"PORT {srv.server_address[1]}", flush=True)
srv.serve_forever()
