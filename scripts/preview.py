"""Workspace preview only. Real inference is unavailable until models are installed."""
import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("LOAD_MODELS", "0")
parser = argparse.ArgumentParser()
parser.add_argument("--host", default="127.0.0.1")
parser.add_argument("--port", default=5173, type=int)
parser.add_argument("--strictPort", action="store_true")
args = parser.parse_args()
import uvicorn
uvicorn.run("backend.app.main:app", host=args.host, port=args.port)
