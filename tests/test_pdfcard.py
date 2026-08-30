"""The operator card as a PDF.

The tests that matter here are not "does it produce bytes". They are:

* the document is structurally a PDF a reader will open (header, xref, one
  offset per object, trailer pointing at both);
* nothing is lost between the card the operator reads and the card they
  attach -- in particular the family clamp row and the considered-and-rejected
  list, the two things CLAUDE.md names as the ones a second renderer drops;
* it does not silently truncate; and
* the same window exports the same bytes, so a copy can be checked against a
  copy.
"""

from __future__ import annotations

import re

from maritime_sa.pdfcard import (
    COLUMNS,
    LINES_PER_PAGE,
    card_filename,
    card_pdf,
    render_pdf,
    wrap,
)
from maritime_sa.pipeline import evidence_card, run_watch
from maritime_sa.scenario import build_watch_scene


def _result():
    bundle = build_watch_scene()
    return run_watch(bundle.scene, bundle.feed)


def _streams(pdf: bytes) -> str:
    """Every content stream's text, concatenated. Enough to assert on."""

    return "\n".join(
        m.decode("latin-1") for m in re.findall(rb"stream\n(.*?)\nendstream", pdf, re.S)
    )


def _unescape(literal: str) -> str:
    out, i = [], 0
    while i < len(literal):
        if literal[i] == "\\" and i + 1 < len(literal):
            out.append(literal[i + 1])
            i += 2
        else:
            out.append(literal[i])
            i += 1
    return "".join(out)


def _shown_text(pdf: bytes) -> str:
    """What the reader will draw: the operand of every ``Tj``, unescaped.

    Greedy to the closing ``) Tj ET`` on the line, then unescaped, so a row
    containing its own parentheses -- ``(cap +10)`` -- reads back as written
    rather than being cut at the first one.
    """

    return "\n".join(
        _unescape(m.group(1))
        for m in re.finditer(r"\((.*)\) Tj ET$", _streams(pdf), re.M)
    )


def test_pdf_is_structurally_valid():
    pdf = card_pdf(_result(), "EO-FAST-01")
    assert pdf.startswith(b"%PDF-1.4\n")
    assert pdf.rstrip().endswith(b"%%EOF")

    # The xref must have one entry per object plus the free head, and
    # startxref must point at the table's first byte -- get either wrong and
    # readers that do not rebuild the table refuse the file.
    size = int(re.search(rb"/Size (\d+)", pdf).group(1))
    startxref = int(re.search(rb"startxref\n(\d+)", pdf).group(1))
    assert pdf[startxref : startxref + 4] == b"xref"
    entries = re.findall(rb"^(\d{10}) (\d{5}) ([nf])", pdf[startxref:], re.M)
    assert len(entries) == size
    assert entries[0][2] == b"f"
    # Every in-use offset lands on the object it claims.
    for num, (off, _, kind) in enumerate(entries):
        if kind == b"n":
            assert pdf[int(off) :].startswith(b"%d 0 obj" % num)

    root = int(re.search(rb"/Root (\d+) 0 R", pdf).group(1))
    assert pdf[int(entries[root][0]) :].startswith(b"%d 0 obj\n<< /Type /Catalog" % root)


def test_pdf_carries_the_card_text_unedited():
    result = _result()
    pdf = card_pdf(result, "EO-FAST-01")
    shown = _shown_text(pdf)
    for line in evidence_card(result, "EO-FAST-01").splitlines():
        if line.strip() and len(line) <= COLUMNS:
            assert line in shown


def test_pdf_shows_the_rejected_hypotheses_and_the_weights_hash():
    """Half the card is what it ruled out; a page without it is one-sided."""

    from maritime_sa.weights import weights_hash

    shown = _shown_text(card_pdf(_result(), "EO-FAST-01"))
    assert "CONSIDERED AND REJECTED" in shown
    assert "no row in the transit manifest matches this contact" in shown
    # The stamp that says which weight table produced these numbers.
    assert weights_hash() in shown


def test_clamped_family_row_survives_the_export():
    """A discount that shrank between the card and the PDF is the failure mode."""

    result = _result()
    clamped = [
        q.contact_id
        for q in result.prioritisation.queue
        + result.prioritisation.monitoring
        + result.prioritisation.suppressed
        if any(f.get("clamped") for f in q.ledger.get("family_caps", []))
    ]
    assert clamped, "seeded scenario no longer exercises a family cap"
    for cid in clamped:
        cap_rows = [
            ln
            for ln in evidence_card(result, cid).splitlines()
            if "(cap " in ln and "->" in ln
        ]
        assert cap_rows, f"{cid} has a clamped family but no cap row on its card"
        shown = _shown_text(card_pdf(result, cid))
        assert "CORRELATED-TERM CAPS" in shown
        for row in cap_rows:
            assert len(row) <= COLUMNS and row in shown


def test_footer_disclaims_engagement_on_every_page():
    pdf = render_pdf(
        [f"line {i}" for i in range(LINES_PER_PAGE * 2 + 3)],
        title="T",
        subtitle="S",
        doc_title="T",
        instant=0.0,
    )
    assert int(re.search(rb"/Count (\d+)", pdf).group(1)) == 3
    shown = _shown_text(pdf)
    assert shown.count("not an engagement") == 3
    assert "page 3 of 3" in shown
    # Pagination must not eat a line at a page boundary.
    for i in range(LINES_PER_PAGE * 2 + 3):
        assert f"line {i}" in shown


def test_overlong_lines_wrap_rather_than_being_cropped():
    tail = "END-OF-ROW"
    line = "  * indicator: " + "x" * (COLUMNS * 2) + tail
    wrapped = wrap([line])
    assert len(wrapped) > 1
    assert all(len(w) <= COLUMNS for w in wrapped)
    assert "".join(w.lstrip(" ") if i else w for i, w in enumerate(wrapped)).endswith(tail)


def test_non_latin1_names_do_not_break_the_export():
    result = _result()
    contact = result.scene.contact("EO-FAST-01")
    contact.name = "МВ ОДЕСА"
    try:
        pdf = card_pdf(result, "EO-FAST-01")
    finally:
        contact.name = None
    assert pdf.startswith(b"%PDF-1.4")


def test_export_is_deterministic_and_named_for_the_instant():
    result = _result()
    assert card_pdf(result, "EO-FAST-01") == card_pdf(result, "EO-FAST-01")
    name = card_filename(result, "EO-FAST-01")
    assert name.startswith("evidence-card_EO-FAST-01_")
    assert name.endswith("Z.pdf")


def test_unknown_contact_raises():
    import pytest

    with pytest.raises(KeyError):
        card_pdf(_result(), "NOT-A-HULL")


# --------------------------------------------------------------------------
# the endpoint the console's PDF button hits
# --------------------------------------------------------------------------

def _client():
    from fastapi.testclient import TestClient

    from maritime_sa import api

    api._STATE.clear()
    return TestClient(api.app)


def test_endpoint_serves_the_pdf_inline_so_the_console_can_show_it_first():
    """Default is inline: an escalation is reviewed on screen before it is sent,
    and a file that lands unread in Downloads is not a review."""

    c = _client()
    r = c.get("/contacts/EO-FAST-01/evidence.pdf")
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/pdf"
    # The instant belongs in the filename: a card that leaves the console
    # still has to say which window it was computed in.
    disposition = r.headers["content-disposition"]
    assert disposition.startswith("inline; ")
    assert "evidence-card_EO-FAST-01_" in disposition and ".pdf" in disposition
    assert r.headers["cache-control"] == "no-store"
    assert r.content.startswith(b"%PDF-1.4")
    # Same document as the text the drawer renders, from the same scene.
    assert "EVIDENCE CARD" in _shown_text(r.content)


def test_download_flag_switches_to_a_named_attachment():
    c = _client()
    r = c.get("/contacts/EO-FAST-01/evidence.pdf?download=1")
    assert r.status_code == 200
    disposition = r.headers["content-disposition"]
    assert disposition.startswith("attachment; ")
    assert "evidence-card_EO-FAST-01_" in disposition


def test_pdf_carries_an_operator_brief_above_the_verbatim_card():
    """The brief is prose *about* the ledger, printed above it and attributed.

    With no FEATHERLESS_API_KEY the narrative comes from the deterministic
    template -- the card must still export, and must still say who wrote the
    paragraph, or a reader cannot tell computed text from generated text.
    """

    import os

    prev = os.environ.pop("FEATHERLESS_API_KEY", None)
    try:
        from maritime_sa import narrative

        narrative._CACHE.clear()
        c = _client()
        text = _shown_text(c.get("/contacts/EO-FAST-01/evidence.pdf").content)
    finally:
        if prev is not None:
            os.environ["FEATHERLESS_API_KEY"] = prev
        from maritime_sa import narrative as _n

        _n._CACHE.clear()

    assert "Operator brief" in text
    assert "template" in text.lower()          # attribution line, not silent
    # "EVIDENCE CARD" is the running page header, so order is checked against a
    # marker that only the card body carries.
    assert "INDICATORS" in text                # the ledger still follows verbatim
    assert text.index("Operator brief") < text.index("INDICATORS")
    # the designed sections are present and in order
    assert text.index("Assessment") < text.index("Operator brief") < text.index("Computed card")


def test_endpoint_404s_for_a_hull_that_was_not_in_the_window():
    assert _client().get("/contacts/NOT-A-HULL/evidence.pdf").status_code == 404


# --- forensic report -------------------------------------------------------

def test_every_export_shape_renders_a_pdf():
    from maritime_sa.forensic import EXPORTS
    from maritime_sa.pdfcard import forensic_pdf
    from maritime_sa.pipeline import run_forensic
    from maritime_sa.scenario import historical_incident

    scene, incident, s1 = historical_incident()
    pkg = run_forensic(scene, incident, s1)
    assert "summary" in EXPORTS
    for shape in EXPORTS:
        pdf = forensic_pdf(pkg, shape)
        assert pdf.startswith(b"%PDF-1.4")
        assert len(pdf) > 4000, shape


def test_forensic_report_leads_with_the_limits():
    """A reader who stops after page one must not stop before the caveats."""

    from maritime_sa.pdfcard import forensic_pdf
    from maritime_sa.pipeline import run_forensic
    from maritime_sa.scenario import historical_incident

    scene, incident, s1 = historical_incident()
    pkg = run_forensic(scene, incident, s1)
    text = _shown_text(forensic_pdf(pkg, "summary"))
    assert "Statement of limits" in text
    assert "Document" in text
    assert text.index("Statement of limits") < text.index("Document")


def test_forensic_pdf_endpoint_serves_each_shape():
    from maritime_sa.forensic import EXPORTS

    c = _client()
    for shape in EXPORTS:
        r = c.get(f"/forensic/incident.pdf?export={shape}")
        assert r.status_code == 200, shape
        assert r.headers["content-type"] == "application/pdf"
        assert r.headers["content-disposition"].startswith("inline; ")
        assert f"forensic-{shape}_" in r.headers["content-disposition"]
    assert c.get("/forensic/incident.pdf?export=nonsense").status_code == 400
    r = c.get("/forensic/incident.pdf?export=summary&download=1")
    assert r.headers["content-disposition"].startswith("attachment; ")
