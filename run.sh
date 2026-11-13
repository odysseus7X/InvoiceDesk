#!/usr/bin/env bash
# Starts InvoiceDesk at http://localhost:8000. Needs tesseract and poppler-utils for scanned PDFs.
set -e
cd "$(dirname "$0")"
[ -d .venv ] || python3 -m venv .venv
.venv/bin/python -m pip install -q -r requirements.txt
exec .venv/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
