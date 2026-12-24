"""An invented usage log, to try the product with."""

from __future__ import annotations

import json
import random
from datetime import UTC, datetime, timedelta

NAME = "Example company.jsonl"
FEATURES = (  # feature, model, calls per day, prefix tokens, other input tokens, output tokens, daily growth
    ("support-chat", "claude-opus-5-6", 60, 6200, 900, 350, 0.012),
    ("doc-search", "claude-sonnet-5-6", 45, 3000, 5200, 280, 0.004),
    ("ticket-tags", "claude-haiku-5-5", 120, 900, 300, 12, 0.0),
    ("weekly-digest", "claude-opus-5-6", 4, 4000, 24000, 1800, 0.0),
    ("contract-scan", "claude-haiku-5-5", 3, 1500, 101000, 900, 0.0),
)


def sample_log() -> str:
    rng = random.Random(7)  # noqa: S311
    lines = []
    for day in range(28):
        start = datetime(2026, 11, 23, tzinfo=UTC) + timedelta(days=day)
        share = 0.4 if start.weekday() >= 5 else 1.0
        for name, model, per_day, prefix, other, output, growth in FEATURES:
            for _ in range(max(1, round(per_day * share * (1 + growth) ** day * rng.uniform(0.9, 1.1)))):
                ts = start + timedelta(seconds=rng.triangular(7 * 3600, 20 * 3600, 13 * 3600))
                lines.append(json.dumps({
                    "ts": ts.isoformat(timespec="seconds"), "feature": name, "model": model,
                    "input_tokens": prefix + int(other * rng.uniform(0.6, 1.4)),
                    "output_tokens": max(1, int(output * rng.uniform(0.5, 1.6))),
                    "prefix_id": f"{name}-system-v1", "prefix_tokens": prefix,
                }))
    return "\n".join(lines)
