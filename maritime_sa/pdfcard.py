"""The evidence card as a PDF, for the half of the workflow that leaves the console.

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
BODY_TOP = PAGE_H - 46.0 - 22.0          # under the header band
BODY_HEIGHT = BODY_TOP - (_FOOTER_Y + 22.0)
LINES_PER_PAGE = int(BODY_HEIGHT / BODY_LEADING)   # monospace-only worst case

# --- design ------------------------------------------------------------------
# Base-14 faces only, so still no font file and no embedding: Helvetica for the
# chrome and the prose, Courier for the ledger, whose columns only line up
# because its advance width is constant.
INK = (0.09, 0.11, 0.14)
PAPER_RULE = (0.80, 0.84, 0.89)
ACCENT = (0.05, 0.29, 0.55)          # header band
ACCENT_TEXT = (1.0, 1.0, 1.0)
MUTED = (0.42, 0.47, 0.54)

BAND_H = 46.0                        # header band height

# Verdict colours for the chip. Keyed on the recommended action's severity, so
# a reader takes the same meaning from the page as from the console.
CHIP_ALERT = (0.72, 0.16, 0.12)
CHIP_WATCH = (0.72, 0.47, 0.09)
CHIP_CLEAR = (0.13, 0.45, 0.29)

# Line markup. A prefix byte chooses the face; anything unmarked is Courier and
# passes through verbatim, which is what keeps the ledger byte-identical to the
# card on screen.
M_H1 = "\x01"      # section heading
M_P = "\x02"       # proportional prose
M_CHIP = "\x03"    # colour|label  -- a filled chip
M_KV = "\x04"      # key|value
M_RULE = "\x05"    # horizontal rule
M_SPACE = "\x06"   # vertical gap


def h1(text: str) -> str:
    return M_H1 + text


def para(text: str) -> str:
    return M_P + text


def chip(label: str, tone: str = "watch") -> str:
    return f"{M_CHIP}{tone}|{label}"


def kv(key: str, value: str) -> str:
    return f"{M_KV}{key}|{value}"


RULE = M_RULE
GAP = M_SPACE

# Helvetica has no single advance width; 0.5 em is close enough to its mean for
# wrapping body prose, and erring narrow keeps text inside the margin.
_MARKS = (M_H1, M_P, M_CHIP, M_KV, M_RULE, M_SPACE)

# What each kind of line costs vertically. Must match _content_stream's own
# advances, or the page break lands somewhere the renderer did not.
_LINE_COST = {
    M_H1: BODY_LEADING * 1.9 + 4,
    M_CHIP: BODY_LEADING * 1.9,
    M_P: BODY_LEADING * 1.3,
    M_KV: BODY_LEADING * 1.25,
    M_RULE: BODY_LEADING,
    M_SPACE: BODY_LEADING * 0.7,
}


def _line_height(raw: str) -> float:
    return _LINE_COST.get(raw[:1], BODY_LEADING)

HELV_ADVANCE = 0.5


def wrap_prose(text: str, size: float = 9.0, width: float | None = None) -> list[str]:
    """Word-wrap proportional text to the text column."""

    width = width if width is not None else (PAGE_W - 2 * MARGIN)
    limit = max(20, int(width / (size * HELV_ADVANCE)))
    out: list[str] = []
    for block in text.splitlines():
        words, line = block.split(), ""
        if not words:
            out.append("")
            continue
        for w in words:
            if line and len(line) + 1 + len(w) > limit:
                out.append(line)
                line = w
            else:
                line = f"{line} {w}".strip()
        if line:
            out.append(line)
    return out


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


def _rgb(c: tuple[float, float, float]) -> bytes:
    return b"%.3f %.3f %.3f" % c


_TONES = {"alert": CHIP_ALERT, "watch": CHIP_WATCH, "clear": CHIP_CLEAR}


def _content_stream(
    page_lines: list[str], title: str, subtitle: str, footer: str, page_no: int
) -> bytes:
    """One page. Chrome in Helvetica, ledger in Courier, nothing else.

    The band and rules are drawn rather than typed so the document reads as a
    report at a glance -- a watch officer forwarding this to a duty commander
    should not have to explain that the wall of monospace is the important part.
    """

    parts: list[bytes] = []

    # header band, full bleed to the page edge
    parts.append(b"%s rg 0 %.2f %.2f %.2f re f\n" % (_rgb(ACCENT), PAGE_H - BAND_H, PAGE_W, BAND_H))
    parts.append(
        b"BT %s rg /F4 15 Tf 1 0 0 1 %.2f %.2f Tm (%s) Tj ET\n"
        % (_rgb(ACCENT_TEXT), MARGIN, PAGE_H - 27.0, _escape(title))
    )
    parts.append(
        b"BT %s rg /F3 7.5 Tf 1 0 0 1 %.2f %.2f Tm (%s) Tj ET\n"
        % (_rgb(ACCENT_TEXT), MARGIN, PAGE_H - 39.0, _escape(subtitle))
    )

    y = PAGE_H - BAND_H - 22.0
    for raw in page_lines:
        mark = raw[:1]
        rest = raw[1:]

        if mark == M_SPACE:
            y -= BODY_LEADING * 0.7
            continue

        if mark == M_RULE:
            parts.append(
                b"%s RG 0.6 w %.2f %.2f m %.2f %.2f l S\n"
                % (_rgb(PAPER_RULE), MARGIN, y + 3, PAGE_W - MARGIN, y + 3)
            )
            y -= BODY_LEADING
            continue

        if mark == M_H1:
            y -= 4
            parts.append(
                b"BT %s rg /F4 11 Tf 1 0 0 1 %.2f %.2f Tm (%s) Tj ET\n"
                % (_rgb(ACCENT), MARGIN, y, _escape(rest))
            )
            parts.append(
                b"%s RG 1.2 w %.2f %.2f m %.2f %.2f l S\n"
                % (_rgb(ACCENT), MARGIN, y - 4.5, MARGIN + 46, y - 4.5)
            )
            y -= BODY_LEADING * 1.9
            continue

        if mark == M_CHIP:
            tone, _, label = rest.partition("|")
            col = _TONES.get(tone, CHIP_WATCH)
            w = 6.0 * len(label) + 16.0
            parts.append(b"%s rg %.2f %.2f %.2f 14.0 re f\n" % (_rgb(col), MARGIN, y - 3.5, w))
            parts.append(
                b"BT %s rg /F4 8.5 Tf 1 0 0 1 %.2f %.2f Tm (%s) Tj ET\n"
                % (_rgb(ACCENT_TEXT), MARGIN + 8, y, _escape(label))
            )
            y -= BODY_LEADING * 1.9
            continue

        if mark == M_KV:
            key, _, val = rest.partition("|")
            parts.append(
                b"BT %s rg /F3 8.5 Tf 1 0 0 1 %.2f %.2f Tm (%s) Tj ET\n"
                % (_rgb(MUTED), MARGIN, y, _escape(key))
            )
            parts.append(
                b"BT %s rg /F4 8.5 Tf 1 0 0 1 %.2f %.2f Tm (%s) Tj ET\n"
                % (_rgb(INK), MARGIN + 96, y, _escape(val))
            )
            y -= BODY_LEADING * 1.25
            continue

        if mark == M_P:
            if rest.strip():
                parts.append(
                    b"BT %s rg /F3 9 Tf 1 0 0 1 %.2f %.2f Tm (%s) Tj ET\n"
                    % (_rgb(INK), MARGIN, y, _escape(rest))
                )
            y -= BODY_LEADING * 1.3
            continue

        # unmarked: the ledger, verbatim, in Courier
        if raw.strip():
            parts.append(
                b"BT %s rg /F1 %.1f Tf 1 0 0 1 %.2f %.2f Tm (%s) Tj ET\n"
                % (_rgb(INK), BODY_PT, MARGIN, y, _escape(raw))
            )
        y -= BODY_LEADING

    parts.append(
        b"%s RG 0.6 w %.2f %.2f m %.2f %.2f l S\n"
        % (_rgb(PAPER_RULE), MARGIN, _FOOTER_Y + 12, PAGE_W - MARGIN, _FOOTER_Y + 12)
    )
    parts.append(
        b"BT %s rg /F3 7 Tf 1 0 0 1 %.2f %.2f Tm (%s) Tj ET\n"
        % (_rgb(MUTED), MARGIN, _FOOTER_Y, _escape(footer))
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

    # Only the unmarked (Courier) lines get hard-wrapped: a marked line is
    # chrome or already-wrapped prose, and re-flowing it on column counts meant
    # for a monospaced table would shred it.
    flowed: list[str] = []
    for ln in lines:
        flowed.extend([ln] if ln[:1] in _MARKS else wrap([ln]))

    # Paginate by measured height, not by a line count: a heading costs 1.9
    # leadings and a key/value row 1.25, so a fixed count overruns the footer
    # on any page carrying much chrome.
    pages: list[list[str]] = []
    page: list[str] = []
    used = 0.0
    for ln in flowed:
        h = _line_height(ln)
        if used + h > BODY_HEIGHT and page:
            pages.append(page)
            page, used = [], 0.0
        page.append(ln)
        used += h
    pages.append(page)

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
    helv_id = add(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
        b"/Encoding /WinAnsiEncoding >>"
    )
    helv_bold_id = add(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold "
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
        stream = _content_stream(page_lines, title, subtitle, footer, n)
        content_id = add(
            b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream)
        )
        page_ids.append(
            add(
                b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %.2f %.2f] "
                b"/Resources << /Font << /F1 %d 0 R /F2 %d 0 R /F3 %d 0 R "
                b"/F4 %d 0 R >> >> /Contents %d 0 R >>"
                % (pages_id, PAGE_W, PAGE_H, font_id, bold_id, helv_id,
                   helv_bold_id, content_id)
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
    """The evidence card for ``contact_id``, as a PDF document.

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

    card_text = evidence_card(result, contact_id)

    # The brief is prose *about* the card, printed above it and labelled with
    # what wrote it. The card itself still goes in verbatim underneath, so the
    # arithmetic the prose describes is on the same page as the prose -- a
    # summary that drifts from the ledger is visible rather than hidden.
    from .narrative import card_brief

    prose, attribution = card_brief(result, contact_id, card_text)

    pr = result.prioritisation
    q = next((x for x in pr.queue + pr.suppressed + pr.monitoring
              if x.contact_id == contact_id), None)

    lines: list[str] = [h1("Assessment")]
    if q is not None:
        action = getattr(q.recommended_action, "value", str(q.recommended_action))
        if q in pr.queue:
            tone, where = ("alert", "ON THE DISPATCH QUEUE")
        elif q in pr.monitoring:
            tone, where = ("clear", "MONITORED - NOT ALERTED ON")
        else:
            tone, where = ("watch", "SUPPRESSED - GATED OR RESTRAINED")
        lines += [chip(where, tone), GAP]
        lines += [
            kv("recommended action", action.replace("_", " ")),
            kv("probability of threat", f"{q.p_threat:.2f}"),
            kv("posterior", f"{q.posterior_db:+.1f} dB"),
        ]
        if getattr(q, "indicator_kinds", None):
            lines.append(kv("indicators", ", ".join(
                str(i).replace("_", " ") for i in q.indicator_kinds)))
        if getattr(q, "abstain", False):
            lines.append(kv("abstain", "yes - deferred to the watch officer"))
    else:
        lines += [chip("NOTHING RAISED", "clear"), GAP,
                  kv("recommended action", "none")]

    lines += [
        GAP, h1("Operator brief"),
        *[para(x) for x in wrap_prose(prose)],
        GAP,
        *[para(x) for x in wrap_prose(attribution, size=7.5)],
        para("The computed card follows verbatim. Where the two disagree, the card is the record."),
        GAP, RULE, GAP,
        h1("Computed card"),
    ]
    lines.extend(card_text.splitlines())

    return render_pdf(
        lines,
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


# --------------------------------------------------------------------------
# Forensic report
# --------------------------------------------------------------------------

SHAPE_TITLES = {
    "summary": "INCIDENT SUMMARY",
    "underwriter": "UNDERWRITER CLAIM PACK",
    "imo": "IMO / FLAG STATE INCIDENT REPORT",
    "sanctions": "SANCTIONS DOSSIER",
    "prosecutor": "PROSECUTORIAL EVIDENCE BUNDLE",
}

SHAPE_BLURB = {
    "summary": "For the duty commander: findings and limits, without the raw record.",
    "underwriter": "War-risk / P&I: what makes a premium or a claim defensible.",
    "imo": "Casualty report in the shape a flag state and the IMO expect.",
    "sanctions": "Designation support: identity, behaviour, and what is only inference.",
    "prosecutor": "Full record with chain of custody and the signature over it.",
}

# Keys whose values are long structures. Rendered as pretty-printed JSON under
# their own heading rather than squeezed into a key/value row.
_BLOCKY = ("full_record", "victim_track", "indicator_timeline", "nearby_contacts",
           "raw_evidence_hashes", "chain_of_custody", "environmental_conditions")


def _flatten(value: object, indent: int = 0) -> list[str]:
    """A dict or list as indented monospace lines. No JSON braces: the reader
    is a duty officer, not a parser."""

    pad = "  " * indent
    out: list[str] = []
    if isinstance(value, dict):
        for k, v in value.items():
            if isinstance(v, (dict, list)) and v:
                out.append(f"{pad}{k}:")
                out.extend(_flatten(v, indent + 1))
            else:
                out.append(f"{pad}{k}: {v}")
    elif isinstance(value, list):
        for item in value[:40]:
            if isinstance(item, (dict, list)):
                out.extend(_flatten(item, indent))
                out.append("")
            else:
                out.append(f"{pad}- {item}")
        if len(value) > 40:
            out.append(f"{pad}... {len(value) - 40} more")
    else:
        out.append(f"{pad}{value}")
    return out


def forensic_pdf(pkg, shape: str, *, narrative: tuple[str, str] | None = None) -> bytes:
    """One forensic export shape as a PDF.

    The document leads with the findings and the statement of limits, because a
    reader who stops after page one must not stop before the limits. The raw
    record follows for the shapes that carry one.
    """

    from .forensic import EXPORTS

    if shape not in EXPORTS:
        raise KeyError(shape)
    doc = EXPORTS[shape](pkg)
    inc = pkg.incident

    title = f"{SHAPE_TITLES.get(shape, shape.upper())}  --  {inc.incident_id}"
    subtitle = (
        f"{inc.victim_name} | {_iso(inc.t)} | {inc.pos.lat:.3f},{inc.pos.lon:.3f} | "
        f"signature {'valid' if pkg.verify() else 'INVALID'}"
    )

    lines: list[str] = [h1("Incident")]
    lines += [chip(inc.kind.value.replace("_", " ").upper(), "alert"), GAP]
    lines += [
        kv("vessel", str(inc.victim_name)),
        kv("incident", inc.incident_id),
        kv("when", _iso(inc.t)),
        kv("where", f"{inc.pos.lat:.4f}, {inc.pos.lon:.4f}"),
        kv("export shape", f"{shape} -- {SHAPE_BLURB.get(shape, '')}"),
    ]

    if narrative is not None:
        prose, attribution = narrative
        lines += [GAP, h1("Brief"), *[para(x) for x in wrap_prose(prose)], GAP,
                  *[para(x) for x in wrap_prose(attribution, size=7.5)]]

    if getattr(inc, "narrative", None):
        lines += [GAP, h1("Narrative"), *[para(x) for x in wrap_prose(str(inc.narrative))]]

    # Limits first among the record: a reader who stops early must not stop
    # before the caveats.
    if pkg.limits:
        lines += [GAP, h1("Statement of limits")]
        lines += [para(f"- {x}") for x in pkg.limits]

    if pkg.contra_evidence:
        lines += [GAP, h1("Explicit contra-evidence")]
        lines += [para(f"- {x}") for x in pkg.contra_evidence]

    lines += [GAP, RULE, GAP, h1("Document")]
    for key, value in doc.items():
        if key in ("statement_of_limits", "explicit_contra_evidence", "shape"):
            continue          # already shown above, in a form a person reads
        if key in _BLOCKY and value:
            lines += [GAP, h1(key.replace("_", " ").title())]
            lines += _flatten(value)
        elif isinstance(value, (dict, list)) and value:
            lines += [GAP, h1(key.replace("_", " ").title())]
            lines += _flatten(value)
        else:
            lines.append(kv(key.replace("_", " "), str(value)))

    return render_pdf(
        lines,
        title=title,
        subtitle=subtitle,
        doc_title=f"{shape} report {inc.incident_id}",
        instant=pkg.generated_t,
    )


def forensic_filename(pkg, shape: str) -> str:
    stamp = _dt.datetime.fromtimestamp(pkg.incident.t, _dt.UTC).strftime("%Y%m%dT%H%M%SZ")
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in pkg.incident.incident_id)
    return f"forensic-{shape}_{safe}_{stamp}.pdf"
