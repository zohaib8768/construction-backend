"""Self-contained exports of immutable IFC comparison and review evidence."""

import hashlib
import html
import json

from fastapi import HTTPException

from app.models.revision_diff import REPORT_VERSION


def canonical_json(value):
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    )


def report_document(comparison, reviews):
    result = comparison.result
    if result.report_version != REPORT_VERSION:
        raise HTTPException(409, "Pinned revision report renderer is unavailable")
    frozen_comparison = comparison.model_dump(mode="json")
    frozen_comparison["review_status"] = reviews[-1].status_after if reviews else "needs_review"
    frozen_comparison["latest_review_id"] = str(reviews[-1].id) if reviews else None
    document = {
        "report_version": result.report_version,
        "scope": "Retained IFC attributes, scalar property literals and saved SI quantities. Human review is not engineering certification or approval to apply changes.",
        "review_cutoff_id": str(reviews[-1].id) if reviews else None,
        "review_status": reviews[-1].status_after if reviews else "needs_review",
        "comparison": frozen_comparison,
        "reviews": [review.model_dump(mode="json") for review in reviews],
        "reproduction": {
            "policy": "The comparison-only report and a report pinned to an explicit review cutoff are immutable. Later reviews are excluded. No recalculation or source modification occurs during export.",
            "report_hash_policy": "SHA256 of the UTF-8 canonical JSON document excluding report_hash: sorted keys, compact separators, ASCII escapes, no nonfinite numbers.",
            "source_policy": "Both complete saved IFC read models, original source SHA256 hashes, snapshot hashes and import engines are frozen in the comparison result. Element and field references resolve within those models.",
        },
    }
    document["report_hash"] = hashlib.sha256(canonical_json(document).encode()).hexdigest()
    return document


def render_revision_report(comparison, reviews, format):
    document = report_document(comparison, reviews)
    encoded = (
        json.dumps(document, sort_keys=True, indent=2, ensure_ascii=True, allow_nan=False) + "\n"
    )
    if format == "json":
        return encoded, "application/json"

    def esc(value):
        return html.escape(str(value), quote=True)

    def text_list(values):
        return "<ul>" + "".join(f"<li>{esc(value)}</li>" for value in values) + "</ul>"

    result = comparison.result
    counts = " · ".join(
        f"{esc(key)}: {esc(value)}" for key, value in result.counts.model_dump().items()
    )
    entries = "".join(
        f"<section><h3>{esc(entry.category)} · {esc(entry.guid or 'Unresolved identity')}</h3>"
        f"<pre>{esc(json.dumps(entry.model_dump(mode='json'), indent=2, ensure_ascii=True))}</pre></section>"
        for entry in result.entries
    )
    review_rows = "".join(
        f"<tr><td>{esc(review.ordinal)}</td><td>{esc(review.actor_email)} · {esc(review.actor_id)} · {esc(review.actor_role)}</td>"
        f"<td>{esc(review.decision)}</td><td>{esc(review.comment)}</td>"
        f"<td>{esc(review.created_at)}</td><td>{esc(review.content_hash)}</td></tr>"
        for review in reviews
    )
    return (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<title>IFC revision review</title><style>body{font-family:system-ui;margin:2rem;line-height:1.5;max-width:90rem}table{border-collapse:collapse;width:100%}td,th{border:1px solid #bbb;padding:.5rem;text-align:left}pre{white-space:pre-wrap;overflow-wrap:anywhere}section{overflow:auto}@media print{body{margin:0;font-size:10pt}}</style></head><body>"
        f"<h1>{esc(comparison.name)}</h1><p>{esc(document['scope'])}</p>"
        f"<p>Review status at selected cutoff: {esc(document['review_status'])}</p>"
        f"<p>Before: {esc(result.before.name)} · After: {esc(result.after.name)}</p>"
        f"<p>{counts}</p><p>Comparison SHA256: {esc(comparison.content_hash)}<br>"
        f"Report SHA256: {esc(document['report_hash'])}</p>"
        "<p>Candidate cost and schedule impacts require explicit recalculation and review. Full geometry comparison and property-unit interpretation are unsupported.</p>"
        f"<h2>Revision evidence</h2>{entries}"
        "<h2>Human review history at cutoff</h2><section><table><thead><tr><th>Ordinal</th><th>Actor ID</th><th>Decision</th><th>Comment</th><th>Recorded</th><th>Review SHA256</th></tr></thead>"
        f"<tbody>{review_rows}</tbody></table></section>"
        f"<h2>Warnings</h2>{text_list(result.warnings)}"
        f"<h2>Assumptions</h2>{text_list(result.assumptions)}"
        f"<h2>Exclusions</h2>{text_list(result.exclusions)}"
        f"<h2>Reproduction policy</h2><pre>{esc(json.dumps(document['reproduction'], indent=2))}</pre>"
        f"<h2>Complete frozen evidence</h2><pre>{esc(encoded)}</pre></body></html>\n",
        "text/html",
    )
