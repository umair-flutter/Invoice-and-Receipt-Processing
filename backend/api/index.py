"""Vercel entry point: Vercel's Python runtime serves the ASGI `app` found here.

Set SERVERLESS=true on Vercel so uploads are processed inside the request and the database
is created at import. Use Supabase (DATABASE_URL + STORAGE_BACKEND=supabase) for data that
persists: /tmp on a serverless function is wiped whenever the instance is recycled.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.main import app  # noqa: E402,F401
