"""
extractor.py
------------
Reads a roofing insurance estimate (Xactimate-style) PDF and pulls out
line-item codes, descriptions and prices.

Public function:
    extract_xactimate(pdf_path=None, pdf_bytes=None) -> dict

Returns a dict shaped like:
    {
        "line_items": [
            {"code": "RFG 240", "description": "...", "quantity": 32.5,
             "unit": "SQ", "unit_price": 245.0, "total": 7962.5},
            ...
        ],
        "raw_text": "<full extracted text of the pdf>",
        "rcv_total": 18420.55,        # best-effort grand total (or None)
        "source": "pdf" | "test_data" # tells you whether real text was parsed
    }

If no PDF is supplied, or the PDF cannot be parsed into anything useful,
the function falls back to built-in TEST_LINE_ITEMS so the rest of the
app keeps working for demos.
"""

import io
import re

try:
    import pdfplumber
except ImportError:  # pragma: no cover - surfaced clearly at runtime
    pdfplumber = None


# ---------------------------------------------------------------------------
# Test data — a realistic but DELIBERATELY INCOMPLETE roof estimate.
# It contains the main shingle line, felt, and a couple of accessories,
# but is missing drip edge, ridge cap, ice & water shield, O&P, permit,
# dumpster, steep-slope charges, etc. — so the rules engine has things to find.
# ---------------------------------------------------------------------------
TEST_LINE_ITEMS = [
    {"code": "RFG 240",   "description": "Laminated - comp. shingle rfg. - w/out felt",
     "quantity": 32.50, "unit": "SQ", "unit_price": 245.00, "total": 7962.50},
    {"code": "RFG FELT15","description": "Roofing felt - 15 lb.",
     "quantity": 32.50, "unit": "SQ", "unit_price": 38.00,  "total": 1235.00},
    {"code": "RFG 220",   "description": "3 tab - 25 yr. - comp. shingle roofing - incl. felt (starter)",
     "quantity": 2.00,  "unit": "SQ", "unit_price": 210.00, "total": 420.00},
    {"code": "RFG HVY",   "description": "Tear off, haul and dispose of comp. shingles - 3 tab",
     "quantity": 32.50, "unit": "SQ", "unit_price": 62.00,  "total": 2015.00},
    {"code": "RFG VENTA", "description": "Continuous ridge vent - aluminum",
     "quantity": 48.00, "unit": "LF", "unit_price": 9.10,   "total": 436.80},
    {"code": "RFG FLPIPE","description": "Flashing - pipe jack (split boot - existing reuse)",
     "quantity": 2.00,  "unit": "EA", "unit_price": 41.00,  "total": 82.00},
    {"code": "RFG STEP",  "description": "Step flashing",
     "quantity": 18.00, "unit": "LF", "unit_price": 8.40,   "total": 151.20},
]

TEST_RAW_TEXT = "\n".join(
    f'{i+1}. {it["code"]}  {it["description"]}  '
    f'{it["quantity"]:.2f} {it["unit"]}  {it["unit_price"]:.2f}  {it["total"]:.2f}'
    for i, it in enumerate(TEST_LINE_ITEMS)
) + "\n\nLine Item Total ............ 12,302.50\nReplacement Cost Value ..... 12,302.50\n"

TEST_RCV_TOTAL = 12302.50


# ---------------------------------------------------------------------------
# Parsing helpers
# ---------------------------------------------------------------------------
_MONEY = r"\d{1,3}(?:,\d{3})*(?:\.\d{2})|\d+\.\d{2}"

# Matches a typical Xactimate line:
#   "12. RFG 240 Laminated - comp. shingle ... 32.50 SQ 245.00 ... 7,962.50"
_LINE_RE = re.compile(
    r"^\s*(?:\d+[.)]\s*)?"                       # optional leading line number
    r"([A-Z]{2,4}\s?[A-Z0-9+/\-]{1,8})\s+"        # code, e.g. RFG 240 / RFG FELT15
    r"(.+?)\s+"                                     # description (non-greedy)
    r"(" + _MONEY + r")\s+"                        # quantity
    r"([A-Za-z]{1,4})\s+"                           # unit (SQ, LF, EA, SF...)
    r"(?:.*?)"                                       # whatever is in the middle
    r"(" + _MONEY + r")\s*$"                        # final money value = line total
)

_TOTAL_RE = re.compile(
    r"(?:replacement cost value|line item total|net claim|total)\D{0,20}(" + _MONEY + r")",
    re.IGNORECASE,
)


def _to_float(s: str):
    try:
        return float(s.replace(",", ""))
    except (ValueError, AttributeError):
        return None


def _parse_text(text: str):
    """Best-effort parse of raw PDF text into structured line items."""
    items = []
    for line in text.splitlines():
        m = _LINE_RE.match(line.strip())
        if not m:
            continue
        code, desc, qty, unit, total = m.groups()
        items.append({
            "code": re.sub(r"\s+", " ", code).strip(),
            "description": desc.strip(),
            "quantity": _to_float(qty),
            "unit": unit.upper(),
            "unit_price": None,
            "total": _to_float(total),
        })
    return items


def _find_total(text: str):
    best = None
    for m in _TOTAL_RE.finditer(text):
        val = _to_float(m.group(1))
        if val is not None:
            best = val if best is None else max(best, val)
    return best


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------
def extract_xactimate(pdf_path: str = None, pdf_bytes: bytes = None) -> dict:
    """
    Extract line items + raw text from a roofing estimate PDF.

    Provide either `pdf_path` (a path on disk) or `pdf_bytes` (raw bytes,
    e.g. from an upload). If neither is given, or parsing yields nothing
    usable, returns built-in test data instead.
    """
    # No input at all -> demo mode.
    if not pdf_path and not pdf_bytes:
        return {
            "line_items": TEST_LINE_ITEMS,
            "raw_text": TEST_RAW_TEXT,
            "rcv_total": TEST_RCV_TOTAL,
            "source": "test_data",
        }

    if pdfplumber is None:
        raise RuntimeError(
            "pdfplumber is not installed. Run: pip install pdfplumber"
        )

    raw_text_parts = []
    try:
        opener = (
            pdfplumber.open(pdf_path)
            if pdf_path
            else pdfplumber.open(io.BytesIO(pdf_bytes))
        )
        with opener as pdf:
            for page in pdf.pages:
                page_text = page.extract_text() or ""
                raw_text_parts.append(page_text)
    except Exception as exc:  # corrupt / unreadable PDF -> graceful fallback
        return {
            "line_items": TEST_LINE_ITEMS,
            "raw_text": TEST_RAW_TEXT,
            "rcv_total": TEST_RCV_TOTAL,
            "source": "test_data",
            "warning": f"Could not read PDF ({exc}); using sample data.",
        }

    raw_text = "\n".join(raw_text_parts).strip()
    line_items = _parse_text(raw_text)

    # If the PDF had no extractable text or we parsed nothing, fall back.
    if not raw_text or not line_items:
        return {
            "line_items": TEST_LINE_ITEMS,
            "raw_text": raw_text or TEST_RAW_TEXT,
            "rcv_total": _find_total(raw_text) or TEST_RCV_TOTAL,
            "source": "test_data",
            "warning": "No line items parsed from PDF; using sample data.",
        }

    return {
        "line_items": line_items,
        "raw_text": raw_text,
        "rcv_total": _find_total(raw_text),
        "source": "pdf",
    }


if __name__ == "__main__":
    # Quick self-test with the bundled sample data.
    result = extract_xactimate()
    print(f"source = {result['source']}")
    print(f"line items = {len(result['line_items'])}")
    for it in result["line_items"]:
        print(f"  {it['code']:<11} {it['description'][:45]:<45} ${it['total']}")
    print(f"RCV total = {result['rcv_total']}")
