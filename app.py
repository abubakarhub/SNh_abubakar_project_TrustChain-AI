"""Entrypoint for hosts that look for an `app` object in app.py (Vercel). Locally, use:
uvicorn trustchain.api:app"""
from trustchain.api import app  # noqa: F401
