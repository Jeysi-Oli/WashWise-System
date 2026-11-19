"""
MODULE: run.py
DESCRIPTION: Main executable entry point for WashWise. Instantiates the Flask
             app via the application factory pattern and starts the HTTP server
             using environment-controlled host, port, and debug settings.
"""

import os
import sys

from app import create_app


def _get_safe_port(default: int = 5000) -> int:
    """Parses the PORT environment variable within valid TCP bounds (1-65535)."""
    raw_port = os.environ.get("PORT", "").strip()
    if raw_port.isdigit() and 1 <= int(raw_port) <= 65535:
        return int(raw_port)
    return default


app = create_app()

if __name__ == "__main__":
    host = os.environ.get("HOST", "127.0.0.1").strip() or "127.0.0.1"
    port = _get_safe_port(5000)
    debug_mode = bool(app.config.get("DEBUG", False))
    app_env = app.config.get("APP_ENV", "development")

    print("\n" + "=" * 60)
    print("  WASHWISE | Laundry Management System")
    print("-" * 60)
    print("  Business    : BM's Laundry Shop")
    print(f"  Environment : {app_env.upper()} (Debug: {'ON' if debug_mode else 'OFF'})")
    print(f"  Server URL  : http://{host}:{port}")
    print("=" * 60 + "\n", flush=True)

    try:
        app.run(
            host=host,
            port=port,
            debug=debug_mode,
            use_reloader=debug_mode,
            threaded=True,
        )
    except OSError as exc:
        print(f"[CRITICAL] Failed to bind to http://{host}:{port} — {exc}", file=sys.stderr)
        sys.exit(1)