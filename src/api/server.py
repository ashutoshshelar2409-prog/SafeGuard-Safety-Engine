"""
SafeGuard HTTP API Server Entrypoint (FastAPI + Uvicorn).

Provides `create_app()` and `run_server()` while preserving CLI compatibility:
    python -m src.api.server [port]
    uvicorn src.api.server:app --host 0.0.0.0 --port 8000
"""

import os
import sys
import uvicorn

# Ensure project root is in sys.path when running script directly
project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if project_root not in sys.path:
    sys.path.insert(0, project_root)

from src.api.app import create_app


def _load_dotenv_if_available() -> None:
    try:
        from dotenv import load_dotenv  # type: ignore[import-not-found]
        load_dotenv()
    except ImportError:
        pass


_load_dotenv_if_available()
app = create_app()


def run_server(host: str = "127.0.0.1", port: int = 8000) -> None:
    """Run the FastAPI server using Uvicorn."""
    _load_dotenv_if_available()
    print("==================================================", flush=True)
    print(" Safora — SafeGuard Safety Engine (FastAPI)", flush=True)
    print(f" Running on http://{host}:{port}", flush=True)
    print(f" Docs:          GET   http://{host}:{port}/docs", flush=True)
    print(f" Health check:  GET   http://{host}:{port}/api/health", flush=True)
    print(f" Live Events:   GET   http://{host}:{port}/api/events (SSE)", flush=True)
    print("==================================================", flush=True)
    uvicorn.run(create_app(), host=host, port=port, log_level=os.environ.get("LOG_LEVEL", "info").lower())


if __name__ == "__main__":
    env_port = os.environ.get("PORT")
    port = int(env_port) if env_port and env_port.isdigit() else 8000
    host = os.environ.get("HOST") or ("0.0.0.0" if env_port else "127.0.0.1")
    if len(sys.argv) > 1:
        try:
            port = int(sys.argv[1])
        except ValueError:
            pass
    run_server(host=host, port=port)
