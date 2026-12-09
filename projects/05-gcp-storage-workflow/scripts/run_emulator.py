#!/usr/bin/env python3
"""Stand up the GCS emulator as a real, long-running HTTP server (for manual
testing with curl, or for another script/process to talk to over the
network). Not used by the automated tests (those use an in-process thread
server for speed) -- this is the "run it like you would in real life" entry
point.

Usage:
    python3 scripts/run_emulator.py [--port 5200] [--root ./gcs-data]
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.gcs_emulator import create_app  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the local GCS emulator.")
    parser.add_argument("--port", type=int, default=5200)
    parser.add_argument("--root", default="./gcs-data")
    parser.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args()

    app = create_app(args.root)
    print(f"GCS emulator listening on http://{args.host}:{args.port} (storage root: {args.root})")
    app.run(host=args.host, port=args.port)


if __name__ == "__main__":
    main()
