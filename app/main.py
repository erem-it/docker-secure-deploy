"""Tiny web view of the SSH brute-force report (uses erem-it/ssh-log-analyzer).

GET /health          -> 200 "ok"         (no auth, for the healthcheck)
GET /                -> HTML report      (Bearer token or ?token=, read from a Docker secret)
"""
import glob
import hmac
import html
import os
from pathlib import Path

from flask import Flask, Response, abort, request
from ssh_log_analyzer.parser import read_events
from ssh_log_analyzer.report import analyze, to_markdown

app = Flask(__name__)
LOG_GLOB = os.environ.get("LOG_GLOB", "/logs/auth.log*")
TOKEN = Path(os.environ.get("TOKEN_FILE", "/run/secrets/report_token")).read_text().strip()


@app.after_request
def security_headers(resp):
    resp.headers["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.get("/health")
def health():
    return "ok"


@app.get("/")
def report():
    given = request.headers.get("Authorization", "").removeprefix("Bearer ") or request.args.get("token", "")
    if not hmac.compare_digest(given.encode(), TOKEN.encode()):  # constant-time compare
        abort(401)
    st = analyze(read_events(sorted(glob.glob(LOG_GLOB))))
    md = to_markdown(st, top=15, mask=True)
    body = f"<!doctype html><meta charset=utf-8><title>SSH report</title><pre style='font:14px monospace'>{html.escape(md)}</pre>"
    return Response(body, mimetype="text/html")
