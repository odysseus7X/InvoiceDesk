"""Web API and static UI."""
import asyncio
import json
import shutil
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import db, extract_llm, pipeline, refdata, rules

ROOT = Path(__file__).resolve().parent
SAMPLES = ROOT.parent / "samples"
MAX_BYTES = 15 * 1024 * 1024

app = FastAPI(title="InvoiceDesk")
# One worker: invoices run in order, so two runs cannot both spend the same PO balance.
worker = ThreadPoolExecutor(max_workers=1)


@app.on_event("startup")
def startup():
    db.connect()


def _scenarios() -> list:
    return json.loads((SAMPLES / "scenarios.json").read_text())


def _start_run(filename: str, path: Path, scenario: str | None = None) -> str:
    run_id = path.stem
    db.insert_run(id=run_id, filename=filename, file_path=str(path), sha256=pipeline.sha256_of(path), scenario=scenario,
                  state="queued", created_at=pipeline.now(), stages=pipeline.new_stages())
    worker.submit(pipeline.process, run_id)
    return run_id


def _start_sample(s: dict) -> str:
    dest = db.UPLOADS / f"{uuid.uuid4().hex[:10]}.pdf"
    shutil.copy(SAMPLES / s["file"], dest)
    return _start_run(s["file"], dest, s["key"])


@app.post("/api/runs")
async def create_runs(files: list[UploadFile] = File(...)):
    ids = []
    for f in files:
        data = await f.read()
        if not data.startswith(b"%PDF"):
            raise HTTPException(400, f"{f.filename} is not a PDF. Invoices must be sent as PDF files.")
        if len(data) > MAX_BYTES:
            raise HTTPException(400, f"{f.filename} is over the 15 MB limit.")
        dest = db.UPLOADS / f"{uuid.uuid4().hex[:10]}.pdf"
        dest.write_bytes(data)
        ids.append(_start_run(Path(f.filename or "invoice.pdf").name, dest))
    return {"ids": ids}


@app.get("/api/runs")
def list_runs():
    return db.list_runs()


def _get(run_id: str) -> dict:
    run = db.get_run(run_id)
    if not run:
        raise HTTPException(404, "Run not found")
    return run


@app.get("/api/runs/{run_id}")
def get_run(run_id: str):
    return _get(run_id)


@app.get("/api/runs/{run_id}/file")
def run_file(run_id: str):
    return FileResponse(_get(run_id)["file_path"], media_type="application/pdf",
                        content_disposition_type="inline", filename="invoice.pdf")


@app.get("/api/runs/{run_id}/stream")
async def stream(run_id: str):
    _get(run_id)

    async def events():
        last = None
        while True:
            run = db.get_run(run_id)
            payload = json.dumps(run)
            if payload != last:
                last = payload
                yield f"data: {payload}\n\n"
            if run["state"] in ("done", "failed"):
                yield "event: end\ndata: {}\n\n"
                return
            await asyncio.sleep(0.15)

    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


class Review(BaseModel):
    action: str
    reviewer: str
    note: str = ""


@app.post("/api/runs/{run_id}/review")
def review(run_id: str, body: Review):
    run = _get(run_id)
    if run["final_status"] != "NEEDS_REVIEW" or run["review"]:
        raise HTTPException(409, "This invoice is not waiting for a review.")
    if body.action not in ("approve", "reject"):
        raise HTTPException(400, "Action must be approve or reject.")
    if not body.reviewer.strip() or not body.note.strip():
        raise HTTPException(400, "Name and a reason are both required, because they go on the audit trail.")
    approved = body.action == "approve"
    db.set_ledger_state(run_id, "approved" if approved else "rejected")
    db.update_run(run_id, final_status="APPROVED" if approved else "REJECTED",
                  review={"action": body.action, "reviewer": body.reviewer.strip(), "note": body.note.strip(), "at": pipeline.now()})
    return db.get_run(run_id)


@app.get("/api/samples")
def samples():
    return _scenarios()


@app.get("/api/samples/{key}/file")
def sample_file(key: str):
    s = next((x for x in _scenarios() if x["key"] == key), None)
    if not s:
        raise HTTPException(404, "Sample not found")
    return FileResponse(SAMPLES / s["file"], media_type="application/pdf", filename=s["file"])


@app.post("/api/samples/{key}/run")
def run_sample(key: str):
    s = next((x for x in _scenarios() if x["key"] == key), None)
    if not s:
        raise HTTPException(404, "Sample not found")
    return {"id": _start_sample(s)}


@app.post("/api/samples/run-all")
def run_all():
    return {"ids": [_start_sample(s) for s in _scenarios()]}


@app.get("/api/reference")
def reference():
    ref = refdata.load()
    ledger = db.ledger_rows()
    pos = []
    for po in ref.pos:
        rows = [r for r in ledger if r["po_number"] == po["po_number"]]
        pos.append({**po, "vendor": (ref.vendor_by_id(po["vendor_id"]) or {}).get("name"),
                    "billed": round(sum(r["net"] or 0 for r in rows if r["state"] == "approved"), 2),
                    "pending": round(sum(r["net"] or 0 for r in rows if r["state"] == "pending"), 2)})
    return {"vendors": ref.vendors, "pos": pos, "policy": ref.policy,
            "claude_enabled": extract_llm.available(),  # kept so the current UI does not break
            "ai_enabled": extract_llm.available(), "ai_provider": "Groq",
            "ai_models": {"text": extract_llm.TEXT_MODEL, "vision": extract_llm.VISION_MODEL},
            "history": [r for r in ledger if r["source"] == "history"]}

@app.post("/api/ai/test")
def ai_test():
    """Run this before recording: proves the key, model and network work."""
    if not extract_llm.available():
        raise HTTPException(400, "GROQ_API_KEY is not set.")
    try:
        return extract_llm.ping()
    except extract_llm.LLMError as err:
        raise HTTPException(502, str(err))

@app.get("/api/ai/models")
def ai_models():
    """Which Groq models this key can use right now."""
    try:
        return {"models": extract_llm.list_models(), "using": {"text": extract_llm.TEXT_MODEL, "vision": extract_llm.VISION_MODEL}}
    except extract_llm.LLMError as err:
        raise HTTPException(502, str(err))


@app.post("/api/reset")
def reset():
    # Goes through the worker, so it waits for any run in progress instead of cutting it off.
    worker.submit(db.reset).result()
    return {"ok": True}


app.mount("/", StaticFiles(directory=ROOT / "static", html=True), name="static")
