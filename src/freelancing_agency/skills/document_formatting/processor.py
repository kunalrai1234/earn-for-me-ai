"""Clean structured Markdown/report formatting utilities."""

from __future__ import annotations

from pathlib import Path
from typing import Any


def format_structured_markdown_report(
    *,
    title: str,
    sections: list[dict[str, str]],
    metrics: dict[str, Any] | None = None,
    output_path: Path | None = None,
) -> str:
    lines: list[str] = [f"# {title.strip()}", ""]
    if metrics:
        lines.append("## Summary Metrics")
        lines.append("")
        lines.append("| Metric | Value |")
        lines.append("| --- | --- |")
        for k, v in metrics.items():
            lines.append(f"| {k} | {v} |")
        lines.append("")
    for sec in sections:
        heading = sec.get("heading", "Section").strip()
        body = sec.get("body", "").strip()
        lines.append(f"## {heading}")
        lines.append("")
        lines.append(body)
        lines.append("")

    rendered = "\n".join(lines).strip() + "\n"
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(rendered, encoding="utf-8")
    return rendered
