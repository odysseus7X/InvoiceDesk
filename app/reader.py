"""Turns a PDF into text: uses the text layer if there is one, otherwise OCR."""
import csv
import io
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import pdfplumber

OCR_DPI = 200
MAX_OCR_PAGES = 10


class ReadError(Exception):
    """The file cannot be read. The message is shown to the reviewer."""


@dataclass
class ReadResult:
    text: str
    method: str  # text_layer | ocr
    pages: int
    ocr_confidence: float | None = None  # 0-100, average over words


def read_pdf(path: Path) -> ReadResult:
    try:
        with pdfplumber.open(path) as pdf:
            pages = len(pdf.pages)
            text = "\n".join((page.extract_text() or "") for page in pdf.pages)
    except Exception as exc:
        raise ReadError(f"PDF could not be opened ({type(exc).__name__}). It may be damaged or password protected.") from exc
    if pages == 0:
        raise ReadError("PDF has no pages.")
    if len(re.sub(r"\W", "", text)) >= 40:
        return ReadResult(text=text, method="text_layer", pages=pages)
    return _ocr(path, pages)


def _ocr(path: Path, pages: int) -> ReadResult:
    with tempfile.TemporaryDirectory() as tmp:
        try:
            subprocess.run(
                ["pdftoppm", "-r", str(OCR_DPI), "-l", str(MAX_OCR_PAGES), "-gray", "-png", str(path), f"{tmp}/p"],
                check=True, capture_output=True, timeout=120,
            )
            all_lines, confs = [], []
            for image in sorted(Path(tmp).glob("p*.png")):
                out = subprocess.run(
                    ["tesseract", str(image), "stdout", "--psm", "6", "tsv"],
                    check=True, capture_output=True, text=True, timeout=120,
                ).stdout
                lines, page_confs = _parse_tsv(out)
                all_lines += lines
                confs += page_confs
        except (subprocess.SubprocessError, FileNotFoundError) as exc:
            raise ReadError(f"Scanned PDF could not be read by OCR ({type(exc).__name__}).") from exc
    text = "\n".join(all_lines)
    if len(re.sub(r"\W", "", text)) < 20:
        raise ReadError("Scanned PDF has no readable text. The scan may be blank or too poor.")
    return ReadResult(text=text, method="ocr", pages=pages, ocr_confidence=round(sum(confs) / len(confs), 1))


def _parse_tsv(tsv: str) -> tuple[list, list]:
    lines, confs = {}, []
    for row in csv.DictReader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE):
        word = (row.get("text") or "").strip()
        conf = float(row.get("conf") or -1)
        if not word or conf < 0:
            continue
        lines.setdefault((row["block_num"], row["par_num"], row["line_num"]), []).append(word)
        confs.append(conf)
    return [" ".join(words) for words in lines.values()], confs
