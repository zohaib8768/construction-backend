import html
import json

from fastapi import HTTPException

from app.scenarios.calculator import REPORT_VERSION


def render_report(scenario, format):
    if scenario.report_version != REPORT_VERSION:
        raise HTTPException(409, "Pinned report renderer is unavailable")
    document = {
        "report_version": scenario.report_version,
        "scope": "Conceptual scenario comparison; human review required. No approval or application of changes.",
        "provenance": {
            "baseline_hash": scenario.baseline.content_hash,
            "scenario_hash": scenario.content_hash,
            "calculation_engine_version": scenario.engine_version,
            "proposed_estimate_engine_hash": scenario.proposed_estimate.content_hash,
            "proposed_schedule_engine_hash": scenario.proposed_schedule.content_hash,
            "correspondence": "Proposed geometry has no persisted IDs. IDs inside proposed estimate/schedule refer to frozen source evidence, not changed database records.",
            "hash_policy": "Proposed estimate/schedule hashes cover pure calculation-engine results. Scenario hash additionally covers changes, override evidence, comparisons and frozen baseline.",
        },
        "scenario": scenario.model_dump(mode="json"),
    }
    encoded = json.dumps(document, sort_keys=True, indent=2, ensure_ascii=True) + "\n"
    if format == "json":
        return encoded, "application/json"

    def esc(value):
        return html.escape(str(value), quote=True)

    def display(value):
        return "Unavailable" if value is None else esc(value)

    rows = "".join(
        f"<tr><th>{esc(metric.label)}</th><td>{esc(metric.unit)}</td><td>{display(metric.baseline)}</td><td>{display(metric.proposed)}</td><td>{display(metric.delta)}</td><td>{display(metric.percent_change) if metric.percent_change is not None else esc(metric.percentage_status)}</td></tr>"
        for metric in scenario.metrics
    )

    def text_list(items):
        return "<ul>" + "".join(f"<li>{esc(item)}</li>" for item in items) + "</ul>"

    return (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<title>Conceptual scenario review</title><style>body{font-family:system-ui;margin:2rem;line-height:1.5;max-width:90rem}table{border-collapse:collapse;width:100%}td,th{border:1px solid #bbb;padding:.5rem;text-align:left}pre{white-space:pre-wrap;overflow-wrap:anywhere}section{overflow:auto}@media print{body{margin:0;font-size:10pt}th,td{padding:.25rem}}</style></head><body>"
        f"<h1>{esc(scenario.name)}</h1><p>{esc(document['scope'])}</p>"
        f"<p>Baseline: {esc(scenario.baseline.name)} · Status: {esc(scenario.status)} · Scenario: {esc(scenario.id)}</p>"
        f"<p>Report version: {esc(scenario.report_version)} · Engine: {esc(scenario.engine_version)}</p>"
        f"<p>Baseline SHA256: {esc(scenario.baseline.content_hash)}<br>Scenario SHA256: {esc(scenario.content_hash)}</p>"
        f"<p>{esc(document['provenance']['correspondence'])}</p>"
        f"<p>{esc(document['provenance']['hash_policy'])}</p>"
        "<section><h2>Signed comparison</h2><table><thead><tr><th>Metric</th><th>Unit</th><th>Baseline</th><th>Proposed</th><th>Delta</th><th>Percent change</th></tr></thead><tbody>"
        f"{rows}</tbody></table></section><h2>Changes</h2><pre>{esc(json.dumps([change.model_dump(mode='json') for change in scenario.changes], indent=2))}</pre>"
        f"<h2>Warnings</h2>{text_list(scenario.warnings)}<h2>Assumptions</h2>{text_list(scenario.assumptions)}<h2>Exclusions</h2>{text_list(scenario.exclusions)}"
        f"<h2>Complete evidence and frozen inputs</h2><pre>{esc(encoded)}</pre></body></html>\n",
        "text/html",
    )
