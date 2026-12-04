"""Local UI for the helpdesk agent (not part of the exam CLI).
Run:  python app.py
  Student page:   http://127.0.0.1:8000/        -> answers only
  Admin console:  http://127.0.0.1:8000/admin   -> sources, traces, student log, test queries, knowledge base, reset
Admin API requires header X-Admin-Token == ATLAS_ADMIN_TOKEN (env or .env.local); unset -> admin API disabled.
Stdlib only. Binds to localhost. Single-threaded on purpose: the agent loop and stub state are not thread-safe."""
import csv, hmac, importlib, itertools, json, os, time
from collections import deque
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer

import run  # also loads .env.local
import tools_stub

WEB = run.ROOT / "web"
STATIC = {"/": ("index.html", "text/html"), "/admin": ("admin.html", "text/html"), "/style.css": ("style.css", "text/css"),
          "/logo.png": ("logo.png", "image/png")}
MAX_BODY = 4096
ADMIN_TOKEN = os.getenv("ATLAS_ADMIN_TOKEN", "")
SIDE_EFFECTS = ("tool: withdraw_application", "tool: raise_ticket")
LOG = deque(maxlen=200)  # ponytail: in-memory log, lost on restart; persist to a file if it needs to survive restarts
_ids = itertools.count(1)
state = {"dirty": False}


def samples():
    rows = [{"query": r["query"], "type": r["type"]} for r in csv.DictReader(open(run.ROOT / "data" / "qna.csv", encoding="utf-8"))]
    rows += [{"query": r["query"], "type": r["type"]} for r in json.load(open(run.ROOT / "data" / "dev_extra.json", encoding="utf-8"))]
    return rows


def ask(query, origin):
    t = time.perf_counter()
    try:
        result = run.answer_query(query)
    except Exception as e:  # surface errors instead of a dead request
        print(f"answer_query failed: {type(e).__name__}: {e}", flush=True)
        result = {"query": query, "answer": "Sorry, something went wrong. Please try again or contact the admissions helpdesk.",
                  "source": "none", "confidence_or_reasoning": f"exception: {e}"}
    record = {"id": next(_ids), "time": datetime.now().strftime("%H:%M:%S"), "origin": origin,
              "elapsed_s": round(time.perf_counter() - t, 1), **result}
    LOG.append(record)
    if any(s in record["source"] for s in SIDE_EFFECTS):
        state["dirty"] = True
    return record


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype if ctype.startswith("image/") else f"{ctype}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _admin_ok(self):
        if not ADMIN_TOKEN:
            self._send(403, {"error": "Admin console disabled: set ATLAS_ADMIN_TOKEN in .env.local and restart."})
            return False
        if not hmac.compare_digest(self.headers.get("X-Admin-Token", "").encode(), ADMIN_TOKEN.encode()):
            self._send(401, {"error": "invalid admin token"})
            return False
        return True

    def _body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            self._send(413, {"error": "request too large"})
            return None
        try:
            return json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            self._send(400, {"error": "invalid JSON"})
            return None

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in STATIC:
            name, ctype = STATIC[path]
            return self._send(200, (WEB / name).read_bytes(), ctype)
        if path.startswith("/api/admin/"):
            if not self._admin_ok():
                return
            if path == "/api/admin/info":
                return self._send(200, {"model": run.MODEL, "concepts": len(run.CONCEPTS), "dirty": state["dirty"]})
            if path == "/api/admin/log":
                return self._send(200, list(reversed(LOG)))
            if path == "/api/admin/samples":
                return self._send(200, samples())
            if path == "/api/admin/concepts":
                return self._send(200, [{"id": cid, "title": c["title"], "description": c["description"],
                                         "source": c["source"], "body": c["body"]} for cid, c in run.CONCEPTS.items()])
        self._send(404, {"error": "not found"})

    def do_POST(self):
        path = self.path.split("?")[0]
        if path == "/api/ask":  # student: answer only, everything else stays server-side in LOG
            payload = self._body()
            if payload is None:
                return
            query = str(payload.get("query", "")).strip()
            if not query:
                return self._send(400, {"error": "empty query"})
            return self._send(200, {"answer": ask(query, "student")["answer"]})
        if path.startswith("/api/admin/"):
            if not self._admin_ok():
                return
            payload = self._body()
            if payload is None:
                return
            if path == "/api/admin/ask":
                query = str(payload.get("query", "")).strip()
                if not query:
                    return self._send(400, {"error": "empty query"})
                return self._send(200, ask(query, "admin"))
            if path == "/api/admin/reset":
                importlib.reload(tools_stub)  # same module object run.dispatch uses -> state reset in place
                state["dirty"] = False
                return self._send(200, {"ok": True})
        self._send(404, {"error": "not found"})

    def log_message(self, fmt, *args):
        print(f"[{self.log_date_time_string()}] {fmt % args}")


if __name__ == "__main__":
    print(f"Student page  http://127.0.0.1:8000/\nAdmin console http://127.0.0.1:8000/admin  "
          f"({'token set' if ADMIN_TOKEN else 'DISABLED: set ATLAS_ADMIN_TOKEN'})  model: {run.MODEL}")
    HTTPServer(("127.0.0.1", 8000), Handler).serve_forever()
