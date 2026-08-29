"""The operator card as a PDF, for the half of the workflow that leaves the console.

A watch officer who escalates does it on paper or by attachment: to a duty
commander, to a port authority, to an insurer. Until now the card existed only
as terminal text and as a ``<pre>`` block in the drawer, so escalating meant
a screenshot -- an artefact with no weights hash, no scene instant, and no way
to tell a full card from a cropped one.

Two decisions worth stating, because both are load-bearing:

**The body is :func:`~maritime_sa.pipeline.evidence_card`'s own text, verbatim.**
Not a re-render of the ledger from `queue_item`. A second renderer is a second
chance to disagree with the first, and the disagreement this system cannot
afford is precisely the one a re-render invites: a family clamp that appears in
the card and not in the PDF, or a `considered_and_rejected` list that one
renderer drops. The clamp row and the rejected hypotheses are already in that
string; passing it through unedited is what keeps the exported document and the
screen the same witness. It also means the PDF inherits, for free, every future
rule about what a card must show.

**No new dependency, and no font embedding.** Courier is one of the PDF base-14
faces, so it needs no font file and no metrics table -- and being monospaced, it
holds the ASCII ledger table's alignment, which a proportional face would
destroy. `reportlab` would draw a prettier document at the cost of a wheel in
the install path of a tool whose whole demo claim is that it runs offline with
no keys; the writer below is ~150 lines and produces PDF 1.4 that every reader
opens.

The bytes are deterministic: the document's dates come from the scene instant,
not from the wall clock, so the same window exports the same file. That is
worth more than a "generated at" line -- an evidence artefact that changes
every time you export it cannot be checked against a copy someone else holds.
"""

from __future__ import annotations

import datetime as _dt
from pathlib import Path
from typing import TYPE_CHECKING

from .weights import weights_hash

if TYPE_CHECKING:  # pragma: no cover - typing only, avoids an import cycle
    from .pipeline import WatchResult

# A4 landscape. Portrait would need ~6 pt type to hold the widest ledger rows
# (the card runs to ~135 columns), which is under the size anyone reads a
# consequence class at.
PAGE_W, PAGE_H = 842.0, 595.0
MARGIN = 36.0

BODY_PT = 8.0
BODY_LEADING = 9.6
# Courier's advance width is exactly 600/1000 em at every size, which is the
# whole reason the table survives the trip.
COURIER_ADVANCE = 0.6
COLUMNS = int((PAGE_W - 2 * MARGIN) / (BODY_PT * COURIER_ADVANCE))

_TITLE_Y = PAGE_H - MARGIN - 11.0
_SUBTITLE_Y = _TITLE_Y - 12.0
_RULE_Y = _SUBTITLE_Y - 6.0
_BODY_TOP_Y = _RULE_Y - 12.0
_FOOTER_Y = 24.0
_BODY_BOTTOM_Y = _FOOTER_Y + 22.0
LINES_PER_PAGE = int((_BODY_TOP_Y - _BODY_BOTTOM_Y) / BODY_LEADING) + 1

# Every card is stamped with this. The tool classifies and prioritises; it is
# not an engagement authority and the exported page has to say so on its own,
# because a PDF travels away from the console that framed it.
_FOOTER_NOTE = (
    "maritime-sa evidence export -- protective actions only, not an engagement "
    "authority. Verdicts as at window end."
)


def _iso(t: float) -> str:
    return _dt.datetime.fromtimestamp(t, _dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _pdf_date(t: float) -> str:
    return _dt.datetime.fromtimestamp(t, _dt.UTC).strftime("D:%Y%m%d%H%M%SZ")


def _escape(text: str) -> bytes:
    """One PDF literal string's worth of bytes, in WinAnsi.

    Anything outside Latin-1 becomes ``?``: a vessel name in Cyrillic is
    plausible here, and a mangled glyph is a better outcome than a writer that
    raises while an operator is trying to escalate.
    """

    raw = text.encode("latin-1", "replace")
    for old, new in ((b"\\", b"\\\\"), (b"(", b"\\("), (b")", b"\\)")):
        raw = raw.replace(old, new)
    return raw


def wrap(lines: list[str], columns: int = COLUMNS) -> list[str]:
    """Hard-wrap to the page width, hanging the continuation under its parent.

    Hard rather than word-wrapped: the input is a fixed-width table as often as
    it is prose, and re-flowing a table on word boundaries is how columns stop
    lining up. Overlong rows are rare (a long vessel name in an indicator
    summary); losing their tail off the right edge silently is not acceptable.
    """

    out: list[str] = []
    for line in lines:
        if len(line) <= columns:
            out.append(line)
            continue
        indent = " " * (len(line) - len(line.lstrip(" ")) + 4)
        rest = line
        first = True
        while rest:
            prefix = "" if first else indent
            take = columns - len(prefix)
            out.append(prefix + rest[:take])
            rest = rest[take:]
            first = False
    return out


def _content_stream(page_lines: list[str], title: str, subtitle: str, footer: str) -> bytes:
    parts = [
        b"BT /F2 11 Tf 1 0 0 1 %.2f %.2f Tm (%s) Tj ET\n"
        % (MARGIN, _TITLE_Y, _escape(title)),
        b"BT /F1 7 Tf 1 0 0 1 %.2f %.2f Tm (%s) Tj ET\n"
        % (MARGIN, _SUBTITLE_Y, _escape(subtitle)),
        b"0.5 w %.2f %.2f m %.2f %.2f l S\n"
        % (MARGIN, _RULE_Y, PAGE_W - MARGIN, _RULE_Y),
    ]
    y = _BODY_TOP_Y
    for line in page_lines:
        if line.strip():
            parts.append(
                b"BT /F1 %.1f Tf 1 0 0 1 %.2f %.2f Tm (%s) Tj ET\n"
                % (BODY_PT, MARGIN, y, _escape(line))
            )
        y -= BODY_LEADING
    parts.append(
        b"BT /F1 7 Tf 1 0 0 1 %.2f %.2f Tm (%s) Tj ET\n"
        % (MARGIN, _FOOTER_Y, _escape(footer))
    )
    return b"".join(parts)


def render_pdf(
    lines: list[str],
    *,
    title: str,
    subtitle: str,
    doc_title: str,
    instant: float,
) -> bytes:
    """A monospaced, paginated PDF 1.4 document. No external writer involved."""

    pages = [
        wrapped[i : i + LINES_PER_PAGE]
        for wrapped in [wrap(lines)]
        for i in range(0, max(len(wrapped), 1), LINES_PER_PAGE)
    ] or [[]]

    objects: list[bytes] = []

    def add(body: bytes) -> int:
        objects.append(body)
        return len(objects)  # object numbers are 1-based

    catalog_id = add(b"")           # patched below, once /Pages has a number
    pages_id = add(b"")
    font_id = add(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier "
        b"/Encoding /WinAnsiEncoding >>"
    )
    bold_id = add(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier-Bold "
        b"/Encoding /WinAnsiEncoding >>"
    )
    info_id = add(
        b"<< /Title (%s) /Producer (maritime-sa) /Creator (maritime-sa) "
        b"/CreationDate (%s) /ModDate (%s) >>"
        % (_escape(doc_title), _pdf_date(instant).encode(), _pdf_date(instant).encode())
    )

    page_ids: list[int] = []
    total = len(pages)
    for n, page_lines in enumerate(pages, start=1):
        footer = f"{_FOOTER_NOTE}   page {n} of {total}"
        stream = _content_stream(page_lines, title, subtitle, footer)
        content_id = add(
            b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream)
        )
        page_ids.append(
            add(
                b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %.2f %.2f] "
                b"/Resources << /Font << /F1 %d 0 R /F2 %d 0 R >> >> "
                b"/Contents %d 0 R >>"
                % (pages_id, PAGE_W, PAGE_H, font_id, bold_id, content_id)
            )
        )

    objects[catalog_id - 1] = b"<< /Type /Catalog /Pages %d 0 R >>" % pages_id
    kids = b" ".join(b"%d 0 R" % i for i in page_ids)
    objects[pages_id - 1] = (
        b"<< /Type /Pages /Kids [%s] /Count %d >>" % (kids, len(page_ids))
    )

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = []
    for num, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % num + body + b"\nendobj\n"

    xref_at = len(out)
    out += b"xref\n0 %d\n" % (len(objects) + 1)
    out += b"0000000000 65535 f \n"
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += (
        b"trailer\n<< /Size %d /Root %d 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n"
        % (len(objects) + 1, catalog_id, info_id, xref_at)
    )
    return bytes(out)


def card_pdf(result: WatchResult, contact_id: str) -> bytes:
    """The operator card for ``contact_id``, as a PDF document.

    Raises :class:`KeyError` for a contact the scene does not hold, so a
    caller cannot export a page about a hull that was never in the window.
    """

    from .pipeline import evidence_card  # local: pipeline imports nothing from here

    contact = result.scene.contact(contact_id)
    if contact is None:
        raise KeyError(contact_id)

    name = contact.name or contact_id
    title = f"EVIDENCE CARD  --  {name}  ({contact_id})"
    subtitle = (
        f"{result.scene.aoi_name} | scene instant {_iso(result.scene.now)} "
        f"(epoch {int(result.scene.now)}) | evidence weights {weights_hash()}"
    )
    return render_pdf(
        evidence_card(result, contact_id).splitlines(),
        title=title,
        subtitle=subtitle,
        doc_title=f"Evidence card {contact_id} @ {_iso(result.scene.now)}",
        instant=result.scene.now,
    )


def card_filename(result: WatchResult, contact_id: str) -> str:
    """A filename that carries the instant: two exports of one hull differ."""

    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in contact_id)
    stamp = _dt.datetime.fromtimestamp(result.scene.now, _dt.UTC).strftime("%Y%m%dT%H%M%SZ")
    return f"evidence-card_{safe}_{stamp}.pdf"


def write_card_pdf(result: WatchResult, contact_id: str, directory: Path | str) -> Path:
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / card_filename(result, contact_id)
    path.write_bytes(card_pdf(result, contact_id))
    return path
