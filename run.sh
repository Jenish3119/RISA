#!/usr/bin/env bash
# Start the Growth Center on http://localhost:8000
# Optional AI key (pick one):  export GEMINI_API_KEY=...   (free at aistudio.google.com)   or   export ANTHROPIC_API_KEY=...
cd "$(dirname "$0")"
python3 -m pip install -q -r requirements.txt
python3 -m uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
