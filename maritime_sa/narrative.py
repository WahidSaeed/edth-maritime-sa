"""The operator brief: the computed card, written up as prose.

Sits between the pipeline and the PDF. It builds a digest of what the ledger
already decided, asks :mod:`maritime_sa.sources.featherless` to phrase it, and
falls back to a deterministic template when there is no key, no network, or the
API refuses.

The brief never replaces the card. It is printed above the verbatim
:func:`~maritime_sa.pipeline.evidence_card` text, under a line naming which
model wrote it, so a reader can always check the prose against the arithmetic
it claims to describe. That is the only arrangement in which a language model
belongs anywhere near an evidence artefact.

Briefs are memoised per (contact, instant, source-text). Exporting the same
card twice must produce the same document -- an evidence artefact that changes
between exports cannot be checked against a copy someone else holds -- and it
also means opening the viewer twice costs one API call, not two.
"""

from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover
    from .pipeline import WatchResult

_CACHE: dict[str, tuple[str, str]] = {}
_CACHE_MAX = 64


def _digest(result: "WatchResult", contact_id: str) -> dict[str, Any]:
    """Everything the model is allowed to know, and nothing else."""

    scene = result.scene
    contact = scene.contact(contact_id)
    pr = result.prioritisation
    q = next((x for x in pr.queue + pr.suppressed + pr.monitoring
              if x.contact_id == contact_id), None)

    d: dict[str, Any] = {
        "vessel": (contact.name if contact and contact.name else contact_id),
        "contact_id": contact_id,
        "area": scene.aoi_name,
        "kind": getattr(getattr(contact, "kind", None), "value", None),
        "manifested": getattr(contact, "manifested", None),
    }
    if q is not None:
        d.update({
            "queued": q in pr.queue,
            "monitored_not_alerted": q in pr.monitoring,
            "suppressed": q in pr.suppressed,
            "recommended_action": getattr(q.recommended_action, "value", str(q.recommended_action)),
            "probability_of_threat": round(q.p_threat, 2),
            "posterior_decibels": round(q.posterior_db, 1),
            "abstain": bool(getattr(q, "abstain", False)),
            "indicators": list(getattr(q, "indicator_kinds", []) or []),
            "rationale": list(getattr(q, "rationale", []) or [])[:6],
        })
        led = getattr(q, "ledger", None)
        terms = getattr(led, "terms", None) if led is not None else None
        if terms:
            d["ledger_terms"] = [
                {"label": getattr(t, "label", ""), "decibels": round(getattr(t, "db", 0.0), 1)}
                for t in terms
            ][:14]
    else:
        d["note"] = "no queue entry: the pipeline raised nothing for this contact"
    return d


def _template(d: dict[str, Any]) -> str:
    """Deterministic prose. Reached with no key, no network, or an API refusal."""

    v = d.get("vessel", "The contact")
    if "recommended_action" not in d:
        return (f"{v} is present in the {d.get('area', 'area')} window but the pipeline "
                f"raised no indicator against it. No action is recommended.")

    act = str(d["recommended_action"]).replace("_", " ")
    p, db = d.get("probability_of_threat"), d.get("posterior_decibels")
    where = "on the dispatch queue" if d.get("queued") else (
        "under monitoring, deliberately not alerted on" if d.get("monitored_not_alerted")
        else "suppressed by the feasibility or restraint gate")

    out = [f"{v} sits {where} in the {d.get('area', 'area')} window, "
           f"with the recommended action being to {act}."]
    if p is not None and db is not None:
        out.append(f"The ledger puts the probability of a threat at {p:.2f}, a posterior of "
                   f"{db:+.1f} dB.")
    if d.get("indicators"):
        out.append("Indicators: " + ", ".join(str(i).replace("_", " ") for i in d["indicators"]) + ".")
    if d.get("abstain"):
        out.append("The system abstained rather than assert a call, and defers to the watch officer.")
    if d.get("rationale"):
        out.append(str(d["rationale"][0]).rstrip(".") + ".")
    return " ".join(out)


def card_brief(result: "WatchResult", contact_id: str, card_text: str) -> tuple[str, str]:
    """``(prose, attribution)`` for one contact's card.

    ``attribution`` names what wrote it, and is printed on the page: the reader
    must never have to guess whether a paragraph was computed or generated.
    """

    d = _digest(result, contact_id)
    key = hashlib.sha256(
        f"{contact_id}|{int(result.scene.now)}|{card_text}".encode()
    ).hexdigest()
    hit = _CACHE.get(key)
    if hit is not None:
        return hit

    from .sources import featherless
    from .sources.base import SourceUnavailable

    try:
        prose = featherless.summarise(d)
        attribution = f"Narrative written by featherless.ai ({featherless.model()}) from the computed card below."
    except SourceUnavailable as exc:
        prose = _template(d)
        attribution = f"Narrative from the built-in template ({exc.reason})."
    except Exception as exc:  # never let the brief take the card down with it
        prose = _template(d)
        attribution = f"Narrative from the built-in template ({type(exc).__name__})."

    if len(_CACHE) >= _CACHE_MAX:
        _CACHE.pop(next(iter(_CACHE)))
    _CACHE[key] = (prose, attribution)
    return prose, attribution


def _forensic_digest(pkg, shape: str) -> dict[str, Any]:
    inc = pkg.incident
    return {
        "document": f"{shape} report",
        "incident_id": inc.incident_id,
        "vessel": inc.victim_name,
        "casualty_type": getattr(inc.kind, "value", str(inc.kind)),
        "narrative": getattr(inc, "narrative", None),
        "gnss_interference": pkg.gnss_interference,
        "nearby_contacts": len(pkg.nearby_contacts),
        "navtex_in_force": len(pkg.navtex_in_force),
        "indicator_timeline": pkg.indicator_timeline[:8],
        "contra_evidence": pkg.contra_evidence,
        "limits": pkg.limits,
        "signature_valid": pkg.verify(),
    }


def forensic_brief(pkg, shape: str) -> tuple[str, str]:
    """``(prose, attribution)`` for a forensic export.

    Same contract as :func:`card_brief`: the model is handed findings that are
    already established and writes them up. It is told the limits explicitly,
    because the one way a summary of an incident package can mislead is by
    sounding more certain than the package is.
    """

    d = _forensic_digest(pkg, shape)
    key = hashlib.sha256(f"forensic|{shape}|{pkg.signature}".encode()).hexdigest()
    hit = _CACHE.get(key)
    if hit is not None:
        return hit

    from .sources import featherless
    from .sources.base import SourceUnavailable

    try:
        prose = featherless.summarise(d)
        attribution = (f"Narrative written by featherless.ai ({featherless.model()}) from the "
                       f"package below. The findings and limits are the package's own.")
    except SourceUnavailable as exc:
        prose = _forensic_template(d)
        attribution = f"Narrative from the built-in template ({exc.reason})."
    except Exception as exc:
        prose = _forensic_template(d)
        attribution = f"Narrative from the built-in template ({type(exc).__name__})."

    if len(_CACHE) >= _CACHE_MAX:
        _CACHE.pop(next(iter(_CACHE)))
    _CACHE[key] = (prose, attribution)
    return prose, attribution


def _forensic_template(d: dict[str, Any]) -> str:
    parts = [f"{d.get('vessel', 'The vessel')}: {d.get('casualty_type', 'incident')} "
             f"recorded as {d.get('incident_id')}."]
    if d.get("narrative"):
        parts.append(str(d["narrative"]).rstrip(".") + ".")
    gnss = d.get("gnss_interference") or {}
    if gnss.get("present"):
        parts.append(f"GNSS interference was present at the incident "
                     f"(mean {gnss.get('mean')}).")
    parts.append(f"{d.get('nearby_contacts', 0)} contact(s) were within range in the "
                 f"preceding hour, and {d.get('navtex_in_force', 0)} navigational "
                 f"warning(s) were in force.")
    if d.get("limits"):
        parts.append(f"The package states {len(d['limits'])} explicit limits, which "
                     f"qualify every finding above.")
    return " ".join(parts)
