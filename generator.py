"""
generator.py
------------
Builds a professional Word (.docx) supplement-request document from the
missing-items list produced by rules.check_missing_items().

Public function:
    generate_supplement(meta, missing_items, extraction=None) -> bytes

`meta` is a dict with keys:
    contractor_name, claim_number, insured_name, carrier
    (optional: property_address, date_of_loss, contractor_company,
     contractor_phone, contractor_email)

Returns the .docx file as raw bytes, ready to stream as a download.

If the environment variable GROQ_API_KEY is set, the opening narrative
paragraph is polished by the Groq API. Otherwise a clean built-in
template paragraph is used, so the app runs with no API key.
"""

import io
import os
from datetime import date

from docx import Document
from docx.shared import Pt, Inches, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn


# Brand-ish colors
NAVY = RGBColor(0x1F, 0x2D, 0x3D)
ACCENT = RGBColor(0x2E, 0x75, 0xB6)
GREY = RGBColor(0x55, 0x55, 0x55)
HEADER_FILL = "1F2D3D"
ZEBRA_FILL = "EEF3F8"


# ---------------------------------------------------------------------------
# Low-level docx helpers
# ---------------------------------------------------------------------------
def _shade_cell(cell, fill_hex):
    """Set a table cell background color (python-docx has no native API)."""
    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill_hex)
    tcPr.append(shd)


def _set_cell_text(cell, text, bold=False, color=None, size=10, align_left=True):
    cell.text = ""
    p = cell.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.LEFT if align_left else WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run(str(text))
    run.bold = bold
    run.font.size = Pt(size)
    if color is not None:
        run.font.color.rgb = color


def _bottom_border(paragraph, color="2E75B6", size=12):
    """Add a bottom rule under a paragraph (used as a divider)."""
    pPr = paragraph._p.get_or_add_pPr()
    pbdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), str(size))
    bottom.set(qn("w:space"), "4")
    bottom.set(qn("w:color"), color)
    pbdr.append(bottom)
    pPr.append(pbdr)


# ---------------------------------------------------------------------------
# Optional Groq narrative
# ---------------------------------------------------------------------------
def _groq_narrative(meta, missing_items):
    """
    Return a polished opening paragraph using Groq, or None if unavailable.
    Never raises — any failure falls back to the template.
    """
    api_key = os.environ.get("GROQ_API_KEY")
    if not api_key:
        return None
    try:
        from groq import Groq

        client = Groq(api_key=api_key)
        item_names = ", ".join(m["name"] for m in missing_items) or "various items"
        prompt = (
            "Write a single concise, professional paragraph (3-4 sentences) for the "
            "opening of a roofing insurance supplement request letter. "
            f"Carrier: {meta.get('carrier','the carrier')}. "
            f"Claim number: {meta.get('claim_number','N/A')}. "
            f"Insured: {meta.get('insured_name','the insured')}. "
            f"The following code-required or industry-standard items were omitted "
            f"from the original estimate and are being requested: {item_names}. "
            "Tone: firm, courteous, factual. Do not invent dollar amounts. "
            "Return only the paragraph text, no salutation or signature."
        )
        resp = client.chat.completions.create(
            model="llama-3.3-70b-versatile",  # change to any current Groq model
            messages=[{"role": "user", "content": prompt}],
            temperature=0.4,
            max_tokens=300,
        )
        text = resp.choices[0].message.content.strip()
        return text or None
    except Exception:
        return None


def _template_narrative(meta, missing_items):
    n = len(missing_items)
    return (
        f"On behalf of {meta.get('insured_name','the insured')}, we are submitting this "
        f"supplement request in connection with claim number {meta.get('claim_number','N/A')}. "
        f"Upon review of the original estimate, we identified {n} "
        f"code-required or industry-standard item{'s' if n != 1 else ''} that were omitted "
        f"and are necessary to restore the property to its pre-loss condition in compliance "
        f"with current building code. Each item is itemized below with the applicable code "
        f"reference and justification. We respectfully request that these items be reviewed "
        f"and added to the approved scope of loss."
    )


# ---------------------------------------------------------------------------
# Main builder
# ---------------------------------------------------------------------------
def generate_supplement(meta: dict, missing_items: list, extraction: dict = None) -> bytes:
    """Build the supplement .docx and return it as bytes."""
    if not isinstance(meta, dict):
        raise TypeError("meta must be a dict")
    missing_items = missing_items or []

    doc = Document()

    # Base style + 1-inch margins, US Letter
    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(11)
    for section in doc.sections:
        section.page_width = Inches(8.5)
        section.page_height = Inches(11)
        section.top_margin = Inches(1)
        section.bottom_margin = Inches(1)
        section.left_margin = Inches(1)
        section.right_margin = Inches(1)

    # ---- Letterhead -------------------------------------------------------
    company = meta.get("contractor_company") or meta.get("contractor_name") or "Roofing Contractor"
    head = doc.add_paragraph()
    run = head.add_run(company)
    run.bold = True
    run.font.size = Pt(18)
    run.font.color.rgb = NAVY

    contact_bits = [b for b in [
        meta.get("contractor_phone"),
        meta.get("contractor_email"),
    ] if b]
    if contact_bits:
        sub = doc.add_paragraph()
        r = sub.add_run("  |  ".join(contact_bits))
        r.font.size = Pt(9)
        r.font.color.rgb = GREY

    title = doc.add_paragraph()
    tr = title.add_run("ROOFING SUPPLEMENT REQUEST")
    tr.bold = True
    tr.font.size = Pt(14)
    tr.font.color.rgb = ACCENT
    _bottom_border(title)

    doc.add_paragraph()  # spacer

    # ---- Claim info table -------------------------------------------------
    info_rows = [
        ("Date:", date.today().strftime("%B %d, %Y")),
        ("Insurance Carrier:", meta.get("carrier", "N/A")),
        ("Claim Number:", meta.get("claim_number", "N/A")),
        ("Insured Name:", meta.get("insured_name", "N/A")),
        ("Prepared By:", meta.get("contractor_name", "N/A")),
    ]
    if meta.get("property_address"):
        info_rows.insert(4, ("Property Address:", meta["property_address"]))
    if meta.get("date_of_loss"):
        info_rows.insert(2, ("Date of Loss:", meta["date_of_loss"]))

    info = doc.add_table(rows=len(info_rows), cols=2)
    info.alignment = WD_TABLE_ALIGNMENT.LEFT
    info.columns[0].width = Inches(1.9)
    info.columns[1].width = Inches(4.6)
    for i, (label, value) in enumerate(info_rows):
        info.cell(i, 0).width = Inches(1.9)
        info.cell(i, 1).width = Inches(4.6)
        _set_cell_text(info.cell(i, 0), label, bold=True, color=NAVY, size=10)
        _set_cell_text(info.cell(i, 1), value, size=10)

    doc.add_paragraph()

    # ---- Narrative --------------------------------------------------------
    narrative = _groq_narrative(meta, missing_items) or _template_narrative(meta, missing_items)
    para = doc.add_paragraph(narrative)
    para.paragraph_format.space_after = Pt(10)

    # ---- Missing items heading -------------------------------------------
    h = doc.add_paragraph()
    hr = h.add_run("Requested Supplement Items")
    hr.bold = True
    hr.font.size = Pt(13)
    hr.font.color.rgb = NAVY

    if not missing_items:
        doc.add_paragraph(
            "Our review did not identify any of the commonly-omitted code or "
            "industry-standard items. No supplement items are being requested at this time."
        )
    else:
        # ---- Items table --------------------------------------------------
        table = doc.add_table(rows=1, cols=4)
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        widths = [Inches(0.4), Inches(1.7), Inches(1.7), Inches(2.7)]
        headers = ["#", "Item", "Code / Standard", "Justification"]
        try:
            table.style = "Table Grid"
        except KeyError:
            pass

        hdr = table.rows[0].cells
        for c, htext in enumerate(headers):
            hdr[c].width = widths[c]
            _set_cell_text(hdr[c], htext, bold=True, color=RGBColor(0xFF, 0xFF, 0xFF),
                           size=10, align_left=(c == 3 or c == 1))
            _shade_cell(hdr[c], HEADER_FILL)

        for idx, item in enumerate(missing_items, start=1):
            row = table.add_row().cells
            row[0].width = widths[0]
            row[1].width = widths[1]
            row[2].width = widths[2]
            row[3].width = widths[3]
            _set_cell_text(row[0], idx, size=9, align_left=False)
            _set_cell_text(row[1], item["name"], bold=True, size=9)
            _set_cell_text(row[2], item["citation"], size=8, color=ACCENT)
            just = f'{item["citation_text"]} {item["justification"]}'
            _set_cell_text(row[3], just, size=8)
            if idx % 2 == 0:
                for c in range(4):
                    _shade_cell(row[c], ZEBRA_FILL)

    # ---- Closing ----------------------------------------------------------
    doc.add_paragraph()
    closing = doc.add_paragraph(
        "Please review the items above and revise the estimate accordingly. "
        "Supporting documentation and photographs are available upon request. "
        "Thank you for your prompt attention to this matter."
    )
    closing.paragraph_format.space_after = Pt(18)

    sig = doc.add_paragraph()
    sig.add_run("Respectfully,\n\n").font.size = Pt(11)
    name_run = sig.add_run(meta.get("contractor_name", ""))
    name_run.bold = True
    if company and company != meta.get("contractor_name"):
        sig.add_run(f"\n{company}")
    for extra in (meta.get("contractor_phone"), meta.get("contractor_email")):
        if extra:
            r = sig.add_run(f"\n{extra}")
            r.font.size = Pt(9)
            r.font.color.rgb = GREY

    # ---- Footer note ------------------------------------------------------
    foot = doc.add_paragraph()
    fr = foot.add_run(
        "This supplement is provided for claim-adjustment purposes. Code citations "
        "are general references; the local Authority Having Jurisdiction governs in all cases."
    )
    fr.font.size = Pt(7.5)
    fr.font.color.rgb = GREY
    fr.italic = True

    # ---- Serialize to bytes ----------------------------------------------
    buf = io.BytesIO()
    doc.save(buf)
    buf.seek(0)
    return buf.getvalue()


if __name__ == "__main__":
    from extractor import extract_xactimate
    from rules import check_missing_items

    ext = extract_xactimate()
    missing = check_missing_items(ext)
    meta = {
        "contractor_name": "Jordan Reyes",
        "contractor_company": "Summit Roofing & Restoration",
        "contractor_phone": "(716) 555-0142",
        "contractor_email": "claims@summitroofing.example",
        "claim_number": "CLM-2025-884213",
        "insured_name": "Patricia Donnelly",
        "carrier": "Northgate Mutual Insurance",
        "property_address": "412 Maple Crest Dr, Niagara Falls, NY",
        "date_of_loss": "April 18, 2026",
    }
    data = generate_supplement(meta, missing, ext)
    with open("sample_supplement.docx", "wb") as f:
        f.write(data)
    print(f"Wrote sample_supplement.docx ({len(data)} bytes), "
          f"{len(missing)} supplement items.")
