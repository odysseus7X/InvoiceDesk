import os
import tempfile

os.environ["RUNTIME_DIR"] = tempfile.mkdtemp(prefix="invoicedesk-test-")
os.environ["STAGE_PACING_MS"] = "0"
os.environ.pop("ANTHROPIC_API_KEY", None)
