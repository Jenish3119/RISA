#!/usr/bin/env bash
# Start the Growth Center on http://localhost:8000
# Optional free-tier AI: export GROQ_API_KEY=... (create a key at console.groq.com/keys)
cd "$(dirname "$0")"
python3 -m pip install -q -r requirements.txt
python3 -m uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
