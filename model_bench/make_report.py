#!/usr/bin/env python3
"""Generate Benchmark_Report.docx and Benchmark_Report.html from bench JSON.

Every measured number in the generated document is read from
``bench_report.json`` (and ``manifest.json``). Nothing is typed by hand or
estimated. Models without results are printed as "not run".

Published vendor scores are kept in a separate ``published_scores.json`` file
and shown in a table clearly labelled "published, not measured here".
"""

from __future__ import annotations

import argparse
import base64
import html as html_lib
import json
import sys
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

BENCH_DIR = Path(__file__).resolve().parent


def load_json(path: Path, default: Any = None) -> Any:
    try:
        with Path(path).open("r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, json.JSONDecodeError):
        return default


def pct(value: Any) -> str:
    if value is None:
        return "not run"
    try:
        return f"{float(value) * 100:.1f}%"
    except (TypeError, ValueError):
        return "not run"


def fmt_ci(entry: dict[str, Any]) -> str:
    if entry.get("accuracy") is None:
        return "not run"
    lo, hi = entry.get("ci_low"), entry.get("ci_high")
    if lo is None or hi is None:
        return "not run"
    return f"{float(lo) * 100:.1f}% - {float(hi) * 100:.1f}%"


def fmt_seconds(value: Any) -> str:
    if value is None:
        return "not run"
    try:
        return f"{float(value):.2f}"
    except (TypeError, ValueError):
        return "not run"


def cell(value: Any) -> str:
    if value is None:
        return "not run"
    if isinstance(value, float):
        if value != value:  # NaN
            return "not run"
        return f"{value}"
    return str(value)


# ---------------------------------------------------------------------------
# Report content model
# ---------------------------------------------------------------------------


class ReportBuilder:
    def __init__(self) -> None:
        self.blocks: list[dict[str, Any]] = []

    def title(self, text: str) -> None:
        self.blocks.append({"type": "title", "text": text})

    def heading(self, text: str, level: int = 1) -> None:
        self.blocks.append({"type": "heading", "text": text, "level": level})

    def para(self, text: str) -> None:
        self.blocks.append({"type": "para", "text": text})

    def bullets(self, items: list[str]) -> None:
        self.blocks.append({"type": "bullets", "items": [str(i) for i in items]})

    def table(
        self,
        headers: list[str],
        rows: list[list[Any]],
        caption: str | None = None,
    ) -> None:
        self.blocks.append(
            {
                "type": "table",
                "headers": [str(h) for h in headers],
                "rows": [[cell(c) for c in row] for row in rows],
                "caption": caption,
            }
        )

    def image(self, path: Path, caption: str) -> None:
        self.blocks.append({"type": "image", "path": str(path), "caption": caption})

    def page_break(self) -> None:
        self.blocks.append({"type": "pagebreak"})


# ---------------------------------------------------------------------------
# Charts
# ---------------------------------------------------------------------------


def make_charts(report: dict[str, Any], chart_dir: Path) -> dict[str, Path]:
    """Create the four PNG charts from report JSON. Returns key -> path."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    chart_dir.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {}

    leaderboard = report.get("leaderboard", []) or []
    run_entries = [e for e in leaderboard if e.get("accuracy") is not None]
    models_order = [e["model"] for e in run_entries]

    # 1) Accuracy per model with CI error bars.
    if run_entries:
        names = [str(e.get("display_name") or e["model"]) for e in run_entries]
        acc = [float(e["accuracy"]) * 100.0 for e in run_entries]
        lower = [
            max(0.0, acc[i] - float(e["ci_low"]) * 100.0) if e.get("ci_low") is not None else 0.0
            for i, e in enumerate(run_entries)
        ]
        upper = [
            max(0.0, float(e["ci_high"]) * 100.0 - acc[i]) if e.get("ci_high") is not None else 0.0
            for i, e in enumerate(run_entries)
        ]
        fig, ax = plt.subplots(figsize=(8, 4.5))
        x = np.arange(len(run_entries))
        ax.bar(x, acc, yerr=[lower, upper], capsize=4, color="#3b82f6")
        ax.set_xticks(x)
        ax.set_xticklabels(names, rotation=20, ha="right")
        ax.set_ylabel("Field accuracy (%)")
        ax.set_ylim(0, 105)
        ax.set_title("Field accuracy by model (95% bootstrap CI)")
        for i, value in enumerate(acc):
            ax.text(i, min(103, value + 1.5), f"{value:.1f}%", ha="center", va="bottom", fontsize=9)
        fig.tight_layout()
        p = chart_dir / "accuracy_ci.png"
        fig.savefig(p, dpi=150)
        plt.close(fig)
        paths["accuracy"] = p

    # 2) Accuracy per field per model (grouped bars).
    per_field = report.get("per_field", []) or []
    if per_field and models_order:
        fields = []
        for row in per_field:
            f = str(row.get("field") or "unknown")
            if f not in fields:
                fields.append(f)
        lookup = {
            (str(r.get("model")), str(r.get("field"))): r.get("accuracy") for r in per_field
        }
        fig, ax = plt.subplots(figsize=(max(8, 1.2 * len(fields) + 2), 4.8))
        width = 0.8 / max(1, len(models_order))
        x = np.arange(len(fields))
        for idx, model in enumerate(models_order):
            vals = []
            for field in fields:
                v = lookup.get((model, field))
                vals.append(float(v) * 100.0 if v is not None else 0.0)
            offsets = x - 0.4 + width * (idx + 0.5)
            ax.bar(offsets, vals, width=width, label=str(model))
        ax.set_xticks(x)
        ax.set_xticklabels(fields, rotation=30, ha="right")
        ax.set_ylabel("Field accuracy (%)")
        ax.set_ylim(0, 105)
        ax.set_title("Accuracy per field per model")
        ax.legend(fontsize=8, ncol=2)
        fig.tight_layout()
        p = chart_dir / "per_field.png"
        fig.savefig(p, dpi=150)
        plt.close(fig)
        paths["per_field"] = p

    # 3) Country heatmap.
    per_country = report.get("per_country", []) or []
    if per_country and models_order:
        countries = sorted({str(r.get("country") or "unknown") for r in per_country})
        lookup = {
            (str(r.get("model")), str(r.get("country"))): r.get("accuracy") for r in per_country
        }
        matrix = np.full((len(models_order), len(countries)), np.nan)
        for i, model in enumerate(models_order):
            for j, country in enumerate(countries):
                v = lookup.get((model, country))
                if v is not None:
                    matrix[i, j] = float(v) * 100.0
        fig, ax = plt.subplots(figsize=(max(6, 1.2 * len(countries) + 2), max(3, 0.8 * len(models_order) + 1.5)))
        cmap = plt.get_cmap("RdYlGn").copy()
        cmap.set_bad("#eeeeee")
        im = ax.imshow(matrix, cmap=cmap, vmin=0, vmax=100, aspect="auto")
        ax.set_xticks(np.arange(len(countries)))
        ax.set_xticklabels(countries, rotation=20, ha="right")
        ax.set_yticks(np.arange(len(models_order)))
        ax.set_yticklabels(models_order)
        ax.set_title("Accuracy per country per model (%)")
        for i in range(len(models_order)):
            for j in range(len(countries)):
                val = matrix[i, j]
                text = f"{val:.1f}" if not np.isnan(val) else "n/a"
                ax.text(j, i, text, ha="center", va="center", fontsize=8)
        fig.colorbar(im, ax=ax, label="%")
        fig.tight_layout()
        p = chart_dir / "country_heatmap.png"
        fig.savefig(p, dpi=150)
        plt.close(fig)
        paths["country"] = p

    # 4) Speed vs accuracy scatter.
    speed_points = [e for e in run_entries if e.get("seconds_per_page") is not None]
    if speed_points:
        fig, ax = plt.subplots(figsize=(6.5, 4.5))
        xs = [float(e["seconds_per_page"]) for e in speed_points]
        ys = [float(e["accuracy"]) * 100.0 for e in speed_points]
        ax.scatter(xs, ys, color="#ef4444")
        for xv, yv, entry in zip(xs, ys, speed_points):
            label = str(entry.get("display_name") or entry.get("model"))
            ax.annotate(label, (xv, yv), textcoords="offset points", xytext=(5, 5), fontsize=8)
        ax.set_xlabel("Seconds per page")
        ax.set_ylabel("Field accuracy (%)")
        ax.set_title("Speed vs accuracy")
        ax.set_ylim(0, 105)
        fig.tight_layout()
        p = chart_dir / "speed_vs_accuracy.png"
        fig.savefig(p, dpi=150)
        plt.close(fig)
        paths["speed"] = p

    return paths


# ---------------------------------------------------------------------------
# Content assembly
# ---------------------------------------------------------------------------


def best_by_country(report: dict[str, Any]) -> dict[str, dict[str, Any]]:
    best: dict[str, dict[str, Any]] = {}
    for row in report.get("per_country", []) or []:
        country = str(row.get("country") or "unknown")
        acc = row.get("accuracy")
        if acc is None:
            continue
        if country not in best or acc > best[country]["accuracy"]:
            best[country] = row
    return best


def model_display_lookup(report: dict[str, Any]) -> dict[str, str]:
    lookup = {}
    for entry in report.get("leaderboard", []) or []:
        lookup[str(entry.get("model"))] = str(entry.get("display_name") or entry.get("model"))
    return lookup


def build_content(
    report: dict[str, Any],
    manifest: dict[str, Any],
    charts: dict[str, Path],
    published: dict[str, Any] | None,
    unverified: dict[str, Any] | list[Any] | None,
) -> ReportBuilder:
    rb = ReportBuilder()
    lb = report.get("leaderboard", []) or []
    run_entries = sorted(
        [e for e in lb if e.get("accuracy") is not None],
        key=lambda e: e["accuracy"],
        reverse=True,
    )
    no_results = not run_entries
    dataset = report.get("dataset", {}) or {}
    display = {str(e["model"]): str(e.get("display_name") or e["model"]) for e in lb}

    rb.title("OCR / Document Parsing Model Benchmark Report")
    rb.para(
        "Generated: "
        + str(report.get("generated_at", "not available"))
        + " | DPI: "
        + str(report.get("dpi", "not available"))
        + " | Scope: model_bench/ (isolated benchmark folder)"
    )

    # ---------------- (a) Executive summary ------------------------------
    rb.heading("1. Executive Summary")
    if no_results:
        rb.para(
            "No model has results in this report; every model is reported as \"not run\". "
            "Run `bench.py run` and `bench.py score` first."
        )
        rb.bullets(
            [
                "Best accuracy: not run",
                "Best speed: not run",
                "Best for scanned documents: not run",
                "Best per country: not run",
            ]
        )
    else:
        winner = run_entries[0]
        runner_up = run_entries[1] if len(run_entries) > 1 else None
        rb.para(
            f"Winner: {winner.get('display_name')} ({winner['model']}) — field accuracy "
            f"{pct(winner.get('accuracy'))} (95% CI {fmt_ci(winner)})."
        )
        if runner_up:
            rb.para(
                f"Runner-up: {runner_up.get('display_name')} ({runner_up['model']}) — field accuracy "
                f"{pct(runner_up.get('accuracy'))} (95% CI {fmt_ci(runner_up)})."
            )
            p_value = runner_up.get("p_vs_best")
            if p_value is None:
                for pair in report.get("paired_comparisons", []) or []:
                    if pair.get("model_a") == winner["model"] and pair.get("model_b") == runner_up["model"]:
                        p_value = pair.get("p_value")
                        break
            if p_value is None:
                rb.para("Winner vs runner-up significance: not available.")
            elif float(p_value) < 0.05:
                rb.para(
                    f"Winner vs runner-up difference is statistically significant "
                    f"(McNemar exact p = {float(p_value):.4g})."
                )
            else:
                rb.para(
                    f"Winner vs runner-up difference is NOT statistically significant "
                    f"(McNemar exact p = {float(p_value):.4g}); the runner-up is marked "
                    f"\"NOT significantly different from best\"."
                )
        else:
            rb.para("Runner-up: not run (only one model produced results).")

        speed_entries = [e for e in run_entries if e.get("seconds_per_page") is not None]
        best_speed = min(speed_entries, key=lambda e: e["seconds_per_page"]) if speed_entries else None
        scan_rows = [
            r for r in (report.get("by_source_type", []) or [])
            if str(r.get("source_type")) == "scanned" and r.get("accuracy") is not None
        ]
        best_scanned = max(scan_rows, key=lambda r: r["accuracy"]) if scan_rows else None
        country_best = best_by_country(report)
        if country_best:
            parts = []
            for country in sorted(country_best):
                row = country_best[country]
                model_name = str(row.get("model"))
                parts.append(
                    f"{country}: {display.get(model_name, model_name)} ({pct(row.get('accuracy'))})"
                )
            countries_sentence = "; ".join(parts)
        else:
            countries_sentence = "not run"

        rb.bullets(
            [
                f"Best accuracy: {winner.get('display_name')} ({winner['model']}) — "
                f"{pct(winner.get('accuracy'))}.",
                "Best speed: "
                + (
                    f"{best_speed.get('display_name')} ({best_speed['model']}) — "
                    f"{fmt_seconds(best_speed.get('seconds_per_page'))} seconds/page."
                    if best_speed
                    else "not run"
                ),
                "Best for scanned documents: "
                + (
                    f"{display.get(str(best_scanned.get('model')), str(best_scanned.get('model')))} "
                    f"— {pct(best_scanned.get('accuracy'))}."
                    if best_scanned
                    else "not run"
                ),
                f"Best per country: {countries_sentence}.",
            ]
        )

    # ---------------- (b) Method -----------------------------------------
    rb.heading("2. Method")
    countries = dataset.get("countries") or []
    doc_types = dataset.get("doc_types") or []
    rb.bullets(
        [
            f"Dataset documents: {cell(dataset.get('documents'))}",
            f"Dataset pages: {cell(dataset.get('pages'))}",
            f"Labelled fields in ground truth: {cell(dataset.get('labelled_fields'))}",
            "Countries: " + (", ".join(str(c) for c in countries) if countries else "not available"),
            "Document types: " + (", ".join(str(t) for t in doc_types) if doc_types else "not available"),
            f"Render DPI: {cell(report.get('dpi'))}",
            "Each page is rendered once at this DPI and the same image is passed to every model.",
            "Each model uses its own documented inference method and prompt (see model_bench/models.yaml); "
            "the benchmark has a separate Python environment per model.",
            f"Run date: {manifest.get('run_date') or report.get('generated_at', 'not available')}",
        ]
    )

    hardware = manifest.get("hardware") or {}
    if hardware:
        gpu_names = []
        for gpu in hardware.get("gpus", []) or []:
            if isinstance(gpu, dict):
                name = gpu.get("name") or gpu.get("raw")
                mem = gpu.get("memory_total")
                if name:
                    gpu_names.append(f"{name} ({mem})" if mem else str(name))
        hw_bits = [
            f"Platform: {hardware.get('platform', 'not recorded')}",
            f"CPU: {hardware.get('cpu_model') or hardware.get('processor') or 'not recorded'} "
            f"(cores: {hardware.get('cpu_count', 'not recorded')})",
            f"RAM (GB): {hardware.get('ram_total_gb', 'not recorded')}",
            "GPU: " + (", ".join(gpu_names) if gpu_names else "none/not detected"),
            f"Python: {hardware.get('python_version', 'not recorded')}",
        ]
        rb.para("Hardware: " + "; ".join(hw_bits) + ".")
    else:
        rb.para("Hardware: not recorded in manifest.json.")

    model_versions = manifest.get("models") or {}
    version_rows = []
    for entry in lb:
        model_name = str(entry.get("model"))
        info = model_versions.get(model_name, {}) if isinstance(model_versions, dict) else {}
        if not isinstance(info, dict):
            info = {}
        versions = info.get("versions") if isinstance(info.get("versions"), dict) else {}
        cfg_ref = versions.get("model_id_or_version")
        env_packages = versions.get("env_packages")
        if not info:
            version_rows.append([model_name, entry.get("display_name"), "not run", "not recorded", "not recorded"])
        else:
            version_rows.append(
                [
                    model_name,
                    entry.get("display_name"),
                    info.get("adapter_type", "not recorded"),
                    cfg_ref if cfg_ref else "not recorded",
                    json.dumps(env_packages, ensure_ascii=False) if env_packages else "not recorded",
                ]
            )
    rb.table(
        ["Model", "Display name", "Adapter", "Configured model id/version", "Observed package versions"],
        version_rows,
        caption="Model configuration and versions recorded in manifest.json.",
    )

    rb.heading("Accuracy definition", level=2)
    rb.para(
        "A field is correct only if the normalised value equals the human ground truth. "
        "Fields absent in the ground truth are excluded from the denominator. "
        "Wrong values and invented values (values produced by the model for fields absent in the "
        "ground truth) are counted separately. Accuracy = correct / fields present in ground truth. "
        "The 95% CI is a percentile bootstrap over fields; the Wilson lower bound comes from "
        "verifier.wilson_lower(correct, n). Paired comparisons use the exact two-sided McNemar test "
        "on per-field correct/incorrect vectors; a model is marked \"NOT significantly different "
        "from best\" when p >= 0.05."
    )

    # ---------------- (c) Leaderboard ------------------------------------
    rb.heading("3. Leaderboard")
    lb_rows = []
    for entry in lb:
        if entry.get("accuracy") is None:
            lb_rows.append(
                [
                    entry.get("model"),
                    entry.get("display_name"),
                    "not run",
                    "not run",
                    "not run",
                    "not run",
                    "not run",
                    "not run",
                    "not run",
                    "not run",
                    "not run",
                    "not run",
                ]
            )
        else:
            lb_rows.append(
                [
                    entry.get("model"),
                    entry.get("display_name"),
                    pct(entry.get("accuracy")),
                    fmt_ci(entry),
                    pct(entry.get("wilson_lower")),
                    entry.get("wrong"),
                    entry.get("missing"),
                    entry.get("invented"),
                    pct(entry.get("auto_accept_precision")),
                    fmt_seconds(entry.get("seconds_per_page")),
                    entry.get("failed_pages"),
                    entry.get("significance") or "not available",
                ]
            )
    rb.table(
        [
            "Model",
            "Display name",
            "Accuracy",
            "95% CI",
            "Wilson lower",
            "Wrong",
            "Missing",
            "Invented",
            "Auto-accepted precision",
            "Seconds/page",
            "Failed pages",
            "Significance vs best",
        ],
        lb_rows,
        caption="All values are read directly from bench_report.json.",
    )

    if report.get("paired_comparisons"):
        rb.heading("Paired comparisons (McNemar exact)", level=2)
        pair_rows = []
        for pair in report["paired_comparisons"]:
            pair_rows.append(
                [
                    pair.get("model_a"),
                    pair.get("model_b"),
                    pair.get("n_paired"),
                    pair.get("a_correct_b_wrong"),
                    pair.get("a_wrong_b_correct"),
                    f"{float(pair.get('p_value')):.4g}" if pair.get("p_value") is not None else "not available",
                    "yes" if pair.get("significant") else "no",
                    pair.get("note"),
                ]
            )
        rb.table(
            ["Model A", "Model B", "Paired fields", "A correct / B wrong", "A wrong / B correct", "p-value", "Significant (p<0.05)", "Note"],
            pair_rows,
            caption="McNemar exact test on per-field correctness; p >= 0.05 means NOT significantly different.",
        )

    # ---------------- (d) Charts -----------------------------------------
    rb.heading("4. Charts")
    if charts:
        if "accuracy" in charts:
            rb.image(charts["accuracy"], "Field accuracy per model with 95% bootstrap CI.")
        if "per_field" in charts:
            rb.image(charts["per_field"], "Accuracy per field per model (grouped bars).")
        if "country" in charts:
            rb.image(charts["country"], "Accuracy per country per model (heatmap).")
        if "speed" in charts:
            rb.image(charts["speed"], "Speed (seconds/page) vs field accuracy.")
    else:
        rb.para("No charts generated: no model has results (not run).")

    # ---------------- (e) Detailed tables --------------------------------
    rb.heading("5. Detailed Results")

    def split_table(title: str, key: str, rows_source: list[dict[str, Any]]) -> None:
        rb.heading(title, level=2)
        if no_results or not rows_source:
            rb.para("not run")
            return
        rows = []
        for row in rows_source:
            rows.append(
                [
                    row.get("model"),
                    row.get(key),
                    row.get("n"),
                    row.get("correct"),
                    pct(row.get("accuracy")),
                ]
            )
        rb.table(["Model", key.replace("_", " ").title(), "Fields", "Correct", "Accuracy"], rows)

    split_table("Per field", "field", report.get("per_field", []) or [])
    split_table("Per country", "country", report.get("per_country", []) or [])
    split_table("Per document type", "doc_type", report.get("per_doc_type", []) or [])
    split_table("Digital PDF vs scanned PDF", "source_type", report.get("by_source_type", []) or [])

    rb.heading("Top 20 most common errors", level=2)
    if no_results:
        rb.para("not run")
    else:
        top_errors = (report.get("top_errors", []) or [])[:20]
        if not top_errors:
            rb.para("No errors recorded in the scored rows.")
        else:
            rb.table(
                ["Model", "Field", "Error type", "Expected", "Got", "Count"],
                [
                    [
                        e.get("model"),
                        e.get("field"),
                        e.get("error_type"),
                        e.get("expected"),
                        e.get("got"),
                        e.get("count"),
                    ]
                    for e in top_errors
                ],
                caption="Grouped by model, field, error type, expected and got value; sorted by count.",
            )

    rb.heading("Disagreement examples", level=2)
    disagreements = report.get("disagreements", []) or []
    if no_results:
        rb.para("not run")
    elif not disagreements:
        rb.para("No disagreements recorded between models.")
    else:
        models = report.get("models", []) or []
        headers = ["Country", "Document", "Field", "Expected"] + [str(m) for m in models]
        rows = []
        for item in disagreements[:20]:
            model_values = item.get("models", {}) or {}
            rows.append(
                [item.get("country"), item.get("document"), item.get("field"), item.get("expected")]
                + [model_values.get(str(m), "not run") for m in models]
            )
        rb.table(headers, rows, caption="Fields where at least two models produced different values (first 20).")

    # ---------------- (f) Limitations ------------------------------------
    rb.heading("6. Limitations")
    rb.bullets(
        [
            f"Sample size: {cell(dataset.get('documents'))} documents, {cell(dataset.get('pages'))} pages, "
            f"{cell(dataset.get('labelled_fields'))} labelled fields. Small samples give wide confidence intervals.",
            "Labelling effort: ground truth is human-labelled; label errors propagate directly into accuracy. "
            "Fields absent from the ground truth are excluded from the denominator.",
            "Scope: results apply only to the documents, countries, document types and DPI in this dataset, "
            "not to general document parsing.",
            "Speed depends heavily on hardware, batch size and server warm-up; see the recorded hardware.",
            "Auto-accepted precision depends on the verifier's auto-accept rule and is reported separately from overall accuracy.",
        ]
    )

    rb.heading("Published OmniDocBench scores — published, not measured here", level=2)
    if published and published.get("scores"):
        rb.para(
            "The numbers below were published by the vendors / benchmark leaderboard for general "
            "documents. They are NOT results of this benchmark and were not measured on this dataset."
        )
        rb.table(
            ["Model", "Display name", "Published score", "Source"],
            [
                [
                    row.get("model"),
                    row.get("display_name"),
                    row.get("score"),
                    row.get("source", "see published_scores.json"),
                ]
                for row in published.get("scores", [])
            ],
            caption=str(published.get("label") or "published, not measured here"),
        )
    else:
        rb.para("Published scores file not available (published_scores.json missing).")

    # ---------------- (g) Appendix ---------------------------------------
    rb.heading("7. Appendix")
    rb.heading("UNVERIFIED / TODO", level=2)
    if unverified:
        items = unverified.get("items") if isinstance(unverified, dict) else unverified
        if items:
            if isinstance(items[0], dict):
                rb.table(
                    ["File", "What to verify", "Where"],
                    [[i.get("file"), i.get("item"), i.get("where")] for i in items],
                )
            else:
                rb.bullets([str(i) for i in items])
        else:
            rb.para("No unverified items recorded.")
    else:
        rb.para("unverified.json not available.")

    rb.heading("Commands to reproduce", level=2)
    commands = report.get("commands") or manifest.get("commands") or {}
    if commands:
        rb.table(
            ["Step", "Command"],
            [[key, value] for key, value in commands.items()],
        )
    else:
        rb.para("No commands recorded in bench_report.json / manifest.json.")

    return rb


# ---------------------------------------------------------------------------
# Renderers
# ---------------------------------------------------------------------------


def render_docx(builder: ReportBuilder, path: Path) -> None:
    from docx import Document
    from docx.shared import Inches

    doc = Document()
    for block in builder.blocks:
        kind = block["type"]
        if kind == "title":
            doc.add_heading(block["text"], level=0)
        elif kind == "heading":
            doc.add_heading(block["text"], level=min(int(block.get("level", 1)), 9))
        elif kind == "para":
            doc.add_paragraph(block["text"])
        elif kind == "bullets":
            for item in block["items"]:
                doc.add_paragraph(item, style="List Bullet")
        elif kind == "table":
            if block.get("caption"):
                doc.add_paragraph(block["caption"])
            headers = block["headers"]
            rows = block["rows"]
            table = doc.add_table(rows=1, cols=len(headers))
            table.style = "Table Grid"
            for idx, header in enumerate(headers):
                table.rows[0].cells[idx].text = str(header)
            for row in rows:
                cells = table.add_row().cells
                for idx in range(len(headers)):
                    cells[idx].text = str(row[idx]) if idx < len(row) else ""
            doc.add_paragraph("")
        elif kind == "image":
            img_path = Path(block["path"])
            if img_path.exists():
                doc.add_picture(str(img_path), width=Inches(6.0))
                if block.get("caption"):
                    doc.add_paragraph(block["caption"])
            else:
                doc.add_paragraph(f"[chart missing: {img_path.name}]")
        elif kind == "pagebreak":
            doc.add_page_break()
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))


def render_html(builder: ReportBuilder, path: Path) -> None:
    parts = [
        "<!DOCTYPE html><html><head><meta charset='utf-8'>",
        "<title>OCR Benchmark Report</title>",
        "<style>body{font-family:Arial,Helvetica,sans-serif;margin:32px;line-height:1.45;color:#111}"
        "table{border-collapse:collapse;margin:8px 0 16px 0;font-size:12px}"
        "th,td{border:1px solid #bbb;padding:4px 8px;text-align:left;vertical-align:top}"
        "th{background:#f2f4f7}caption{font-style:italic;text-align:left;margin:4px 0}"
        "img{max-width:100%;border:1px solid #ddd}code{background:#f5f5f5;padding:1px 3px}</style>",
        "</head><body>",
    ]
    esc = html_lib.escape
    for block in builder.blocks:
        kind = block["type"]
        if kind == "title":
            parts.append(f"<h1>{esc(block['text'])}</h1>")
        elif kind == "heading":
            level = min(int(block.get("level", 1)) + 1, 6)
            parts.append(f"<h{level}>{esc(block['text'])}</h{level}>")
        elif kind == "para":
            parts.append(f"<p>{esc(block['text'])}</p>")
        elif kind == "bullets":
            parts.append("<ul>")
            for item in block["items"]:
                parts.append(f"<li>{esc(item)}</li>")
            parts.append("</ul>")
        elif kind == "table":
            if block.get("caption"):
                parts.append(f"<caption>{esc(block['caption'])}</caption>")
            parts.append("<table>")
            parts.append("<tr>" + "".join(f"<th>{esc(str(h))}</th>" for h in block["headers"]) + "</tr>")
            for row in block["rows"]:
                parts.append(
                    "<tr>"
                    + "".join(
                        f"<td>{esc(str(row[i])) if i < len(row) else ''}</td>"
                        for i in range(len(block["headers"]))
                    )
                    + "</tr>"
                )
            parts.append("</table>")
        elif kind == "image":
            img_path = Path(block["path"])
            if img_path.exists():
                b64 = base64.b64encode(img_path.read_bytes()).decode("ascii")
                parts.append(f"<p><img src='data:image/png;base64,{b64}' alt='{esc(block.get('caption',''))}'></p>")
                if block.get("caption"):
                    parts.append(f"<p><em>{esc(block['caption'])}</em></p>")
            else:
                parts.append(f"<p>[chart missing: {esc(img_path.name)}]</p>")
        elif kind == "pagebreak":
            parts.append("<div style='page-break-after:always'></div>")
    parts.append("</body></html>")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(parts), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate benchmark report DOCX + HTML")
    parser.add_argument("--report", default=str(BENCH_DIR / "bench_reports" / "bench_report.json"))
    parser.add_argument("--manifest", default=str(BENCH_DIR / "bench_runs" / "manifest.json"))
    parser.add_argument("--out-dir", default=None)
    parser.add_argument("--docx-name", default="Benchmark_Report.docx")
    parser.add_argument("--html-name", default="Benchmark_Report.html")
    parser.add_argument("--published-scores", default=str(BENCH_DIR / "published_scores.json"))
    parser.add_argument("--unverified", default=str(BENCH_DIR / "unverified.json"))
    args = parser.parse_args(argv)

    report_path = Path(args.report).resolve()
    report = load_json(report_path)
    if not isinstance(report, dict):
        print(f"bench_report.json not found or invalid: {report_path}", file=sys.stderr)
        return 2
    manifest = load_json(Path(args.manifest).resolve()) or report.get("manifest") or {}
    report["manifest"] = manifest
    out_dir = Path(args.out_dir).resolve() if args.out_dir else report_path.parent
    out_dir.mkdir(parents=True, exist_ok=True)

    published = load_json(Path(args.published_scores).resolve())
    unverified = load_json(Path(args.unverified).resolve())

    charts = make_charts(report, out_dir / "charts")
    builder = build_content(report, manifest, charts, published, unverified)
    docx_path = out_dir / args.docx_name
    html_path = out_dir / args.html_name
    render_docx(builder, docx_path)
    render_html(builder, html_path)
    print(f"[report] wrote {docx_path}")
    print(f"[report] wrote {html_path}")
    if charts:
        print(f"[report] charts: {', '.join(str(p) for p in charts.values())}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
