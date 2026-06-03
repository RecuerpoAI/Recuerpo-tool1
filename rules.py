"""
rules.py
--------
Roofing supplement rules engine.

Public function:
    check_missing_items(extraction) -> list[dict]

`extraction` is the dict returned by extractor.extract_xactimate().
Each returned dict describes a commonly-omitted item that was NOT found
in the estimate, with a building-code / industry citation and a
professional justification suitable for a supplement request.

Note on the request list: "O&P" and "overhead profit" are the same
concept (Overhead & Profit), so they are intentionally represented by a
single rule to avoid a duplicate line in the supplement.
"""

import re


# ---------------------------------------------------------------------------
# Each rule: how to detect it, and what to say if it's missing.
#   keywords     -> if ANY appears in the estimate, the item is considered PRESENT
#   citation     -> short code / standard reference
#   citation_text-> what that reference says (paraphrased)
#   justification-> contractor-facing argument for why it belongs on the estimate
# ---------------------------------------------------------------------------
RULES = [
    {
        "key": "drip_edge",
        "name": "Drip Edge",
        "keywords": ["drip edge", "drip-edge", "dripedge", "rfg dge", "rfg de ", "rfg drip"],
        "citation": "IRC R905.2.8.5",
        "citation_text": (
            "Drip edge is required at eaves and rake edges of asphalt shingle "
            "roofs, with adjacent segments overlapped a minimum of 2 inches."
        ),
        "justification": (
            "The current International Residential Code mandates drip edge at all "
            "eaves and rakes. A compliant re-roof cannot be completed without it, "
            "so the material and labor must be included."
        ),
    },
    {
        "key": "ice_water_shield",
        "name": "Ice & Water Shield",
        "keywords": ["ice & water", "ice and water", "ice barrier", "i&w",
                     "ice/water", "self-adhering", "self adhering", "rfg ihwf", "membrane underlayment"],
        "citation": "IRC R905.1.2",
        "citation_text": (
            "In regions with a history of ice forming along the eaves, an ice "
            "barrier is required from the lowest roof edge to at least 24 inches "
            "inside the exterior wall line."
        ),
        "justification": (
            "This property is in a climate zone with a documented history of ice "
            "damming. Code requires an ice barrier at the eaves (and typically in "
            "valleys), which is not reflected on the current estimate."
        ),
    },
    {
        "key": "ridge_cap",
        "name": "Hip / Ridge Cap Shingles",
        "keywords": ["ridge cap", "hip / ridge", "hip/ridge", "ridge / hip",
                     "rfg rdgc", "ridge shingle", "cap shingle"],
        "citation": "IRC R905.2.8.2 / Mfr. Installation Instructions",
        "citation_text": (
            "Roof-covering accessories, including hip and ridge caps, must be "
            "installed in accordance with the manufacturer's installation "
            "instructions to maintain the warranty and code compliance."
        ),
        "justification": (
            "A ridge vent line item alone does not cover the specialized hip/ridge "
            "cap shingles required to finish the ridges and hips. These are a "
            "separate, code- and warranty-required component."
        ),
    },
    {
        "key": "pipe_boots",
        "name": "Pipe Boots / Jack Flashing (new)",
        "keywords": ["pipe boot", "pipe jack (new", "new pipe", "lead jack",
                     "neoprene boot", "rfg flpipe (new", "vent boot"],
        "citation": "IRC R903.2 / R905.2.8.4",
        "citation_text": (
            "Flashing is required at wall and roof intersections and at roof "
            "penetrations such as plumbing vents to prevent moisture entry."
        ),
        "justification": (
            "Existing pipe boots cannot be reused on a full re-roof; the rubber "
            "collars are aged and brittle. New pipe boots are required at each "
            "penetration to provide a watertight, code-compliant installation."
        ),
    },
    {
        "key": "steep_slope",
        "name": "Steep Slope Charge",
        "keywords": ["steep", "additional charge for steep", "high roof",
                     "7/12", "8/12", "9/12", "10/12", "12/12", "pitch charge"],
        "citation": "Xactimate Steep Charge / OSHA 1926.501",
        "citation_text": (
            "Pitches of 7/12 and greater require additional labor and fall "
            "protection; OSHA mandates fall protection for work above 6 feet."
        ),
        "justification": (
            "Roofs at 7/12 pitch or steeper require additional labor, staging and "
            "fall-protection measures. Xactimate provides steep-slope labor tiers "
            "that should be applied to the affected roof areas."
        ),
    },
    {
        "key": "waste_factor",
        "name": "Waste Factor",
        "keywords": ["waste", "% waste", "waste factor", "starter waste", "cut waste"],
        "citation": "Industry Standard / NRCA & Mfr. Guidance",
        "citation_text": (
            "Manufacturer and NRCA guidance call for a material waste allowance "
            "(commonly 10%–15%) to account for cuts, hips, valleys and ridges."
        ),
        "justification": (
            "The shingle quantity appears to reflect net roof area without an "
            "industry-standard waste allowance. A 10%–15% waste factor should be "
            "applied for cuts at hips, valleys, rakes and starter courses."
        ),
    },
    {
        "key": "permit",
        "name": "Building Permit",
        "keywords": ["permit", "permit fee", "city permit", "county permit",
                     "permits & fees", "rfg permit"],
        "citation": "IRC R105.1 / Local AHJ",
        "citation_text": (
            "A permit is required before re-roofing in most jurisdictions; fees "
            "are set by the local Authority Having Jurisdiction."
        ),
        "justification": (
            "A re-roof of this scope requires a building permit from the local "
            "jurisdiction. The permit fee is a recoverable cost and should be "
            "added to the estimate."
        ),
    },
    {
        "key": "dumpster",
        "name": "Dumpster / Debris Disposal",
        "keywords": ["dumpster", "debris", "haul", "dump fee", "disposal",
                     "roll-off", "roll off", "tipping fee"],
        "citation": "Necessary Cost of Repair",
        "citation_text": (
            "Removal and lawful disposal of tear-off debris is a necessary cost "
            "of restoring the property to pre-loss condition."
        ),
        "justification": (
            "Tear-off generates several tons of debris that must be containerized "
            "and disposed of lawfully. A dumpster / disposal line item is required "
            "and is separate from tear-off labor."
        ),
    },
    {
        "key": "overhead_and_profit",
        "name": "Overhead & Profit (O&P)",
        "keywords": ["o&p", "o & p", "overhead and profit", "overhead & profit",
                     "overhead", "profit", "general contractor markup", "gc o&p"],
        "citation": "Industry Standard (3+ trades / complexity)",
        "citation_text": (
            "General Contractor Overhead & Profit (commonly 10% + 10%) is "
            "customarily warranted where a job is reasonably complex or involves "
            "the coordination of three or more trades."
        ),
        "justification": (
            "This project requires coordination of multiple trades (roofing, "
            "gutters, sheet metal, possibly carpentry and HVAC re-flashing) and a "
            "general contractor to manage it. Overhead & Profit (typically "
            "10% + 10%) is therefore warranted and should be added."
        ),
    },
]


def _haystack(extraction: dict) -> str:
    """Build one lowercase string of everything we can search against."""
    parts = [extraction.get("raw_text", "")]
    for item in extraction.get("line_items", []):
        parts.append(str(item.get("code", "")))
        parts.append(str(item.get("description", "")))
    return re.sub(r"\s+", " ", " ".join(parts)).lower()


def check_missing_items(extraction: dict) -> list:
    """
    Return the list of supplement items that are MISSING from the estimate.

    Each entry:
        {
            "key", "name", "citation", "citation_text", "justification"
        }
    """
    if not isinstance(extraction, dict):
        raise TypeError("check_missing_items expects the dict from extract_xactimate()")

    text = _haystack(extraction)
    missing = []
    for rule in RULES:
        found = any(kw.lower() in text for kw in rule["keywords"])
        if not found:
            missing.append({
                "key": rule["key"],
                "name": rule["name"],
                "citation": rule["citation"],
                "citation_text": rule["citation_text"],
                "justification": rule["justification"],
            })
    return missing


if __name__ == "__main__":
    from extractor import extract_xactimate
    ext = extract_xactimate()  # sample data
    miss = check_missing_items(ext)
    print(f"Found {len(miss)} missing item(s):\n")
    for m in miss:
        print(f"- {m['name']}  [{m['citation']}]")
        print(f"    {m['justification']}\n")
