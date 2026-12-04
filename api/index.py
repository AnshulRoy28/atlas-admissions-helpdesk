"""Vercel entrypoint: reuses the local server's request handler (app.Handler) as a serverless function."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import Handler  # noqa: E402


class handler(Handler):  # Vercel's Python runtime looks for a top-level `handler` class
    pass
