# -*- coding: utf-8 -*-
"""HTTP API: GPU (or CPU) scan-match for Valetudo wall maps.

CUDA-capable host recommended; CPU fallback via force_cpu.
Listen default: 0.0.0.0:8090 (restrict reachability; no built-in auth).
"""
from __future__ import print_function, division

import json
import logging
import threading
import time
import traceback
import uuid

try:
    from http.server import BaseHTTPRequestHandler, HTTPServer
except ImportError:
    from BaseHTTPServer import BaseHTTPRequestHandler, HTTPServer

try:
    from socketserver import ThreadingMixIn
except ImportError:
    from SocketServer import ThreadingMixIn

from engine import match_walls, health_info
from particle import match_walls_particle

LOG = logging.getLogger("mapmatch.server")

MAX_BODY_BYTES = 8 * 1024 * 1024


def run_match(payload):
    """Dispatch grid match vs particle filter from payload['mode']."""
    mode = str((payload or {}).get("mode") or "grid").lower()
    if mode in ("particle", "particles", "pf"):
        return match_walls_particle(payload)
    return match_walls(payload)


class _ThreadingHTTPServer(ThreadingMixIn, HTTPServer):
    daemon_threads = True


class JobStore(object):
    def __init__(self):
        self._lock = threading.Lock()
        self._jobs = {}
        self._worker_lock = threading.Lock()  # serialize GPU work

    def create(self, payload):
        job_id = uuid.uuid4().hex[:12]
        with self._lock:
            self._jobs[job_id] = {
                "job_id": job_id,
                "status": "queued",
                "created_at": time.time(),
                "result": None,
                "error": None,
            }
        t = threading.Thread(target=self._run, args=(job_id, payload))
        t.daemon = True
        t.start()
        return job_id

    def get(self, job_id):
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            return dict(job)

    def _run(self, job_id, payload):
        with self._lock:
            self._jobs[job_id]["status"] = "running"
        try:
            with self._worker_lock:
                result = run_match(payload)
            with self._lock:
                self._jobs[job_id]["status"] = "done"
                self._jobs[job_id]["result"] = result
                self._jobs[job_id]["finished_at"] = time.time()
        except Exception as exc:
            LOG.exception("job %s failed", job_id)
            with self._lock:
                self._jobs[job_id]["status"] = "failed"
                self._jobs[job_id]["error"] = str(exc)
                self._jobs[job_id]["finished_at"] = time.time()


JOBS = JobStore()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        LOG.debug("%s - " + fmt, self.address_string(), *args)

    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def _json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._cors()
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self):
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length > MAX_BODY_BYTES:
            raise ValueError("body too large (max {} bytes)".format(MAX_BODY_BYTES))
        raw = self.rfile.read(length) if length else b"{}"
        if not raw:
            return {}
        return json.loads(raw.decode("utf-8"))

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/health":
            return self._json(200, health_info())
        if path.startswith("/v1/jobs/"):
            job_id = path[len("/v1/jobs/") :]
            job = JOBS.get(job_id)
            if job is None:
                return self._json(404, {"error": "unknown job_id", "job_id": job_id})
            return self._json(200, job)
        if path in ("/v1/match", "/v1/particle_match", "/v1/jobs"):
            return self._json(405, {"error": "method not allowed", "hint": "use POST"})
        return self._json(404, {"error": "not found"})

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        try:
            payload = self._read_json()
        except ValueError as exc:
            return self._json(400, {"error": str(exc)})
        except Exception as exc:
            return self._json(400, {"error": "invalid json: {}".format(exc)})

        if path in ("/v1/match", "/v1/particle_match"):
            try:
                if path == "/v1/particle_match":
                    if not isinstance(payload, dict):
                        raise ValueError("body must be object")
                    payload = dict(payload)
                    payload["mode"] = "particle"
                with JOBS._worker_lock:
                    result = run_match(payload)
                return self._json(200, result)
            except ValueError as exc:
                return self._json(400, {"error": str(exc)})
            except Exception as exc:
                LOG.exception("match failed")
                return self._json(500, {"error": str(exc), "trace": traceback.format_exc()})

        if path == "/v1/jobs":
            try:
                # light validation up-front
                if not isinstance(payload, dict):
                    raise ValueError("body must be object")
                job_id = JOBS.create(payload)
                return self._json(202, {"job_id": job_id, "status": "queued"})
            except ValueError as exc:
                return self._json(400, {"error": str(exc)})

        return self._json(404, {"error": "not found"})


def main():
    import os

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    host = os.environ.get("MAPMATCH_HOST", "0.0.0.0")
    port = int(os.environ.get("MAPMATCH_PORT", "8090"))
    httpd = _ThreadingHTTPServer((host, port), Handler)
    LOG.info("map-matcher-gpu listening on %s:%s", host, port)
    LOG.info("health=%s", health_info())
    httpd.serve_forever()


if __name__ == "__main__":
    main()
