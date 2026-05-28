"""Keyword rules for incidents that arrive with logs but no telemetry."""

KEYWORD_RULES = [
    ("out of memory", "mem", 0.6),
    ("oomkilled", "mem", 0.6),
    ("no space left", "disk", 0.6),
    ("too many open files", "socket", 0.6),
    ("connection reset", "loss", 0.5),
    ("timeout", "delay", 0.4),
    ("latency", "delay", 0.4),
    ("cpu", "cpu", 0.4),
]


def keyword_predict(text: str) -> tuple[str | None, float]:
    text = (text or "").lower()
    for keyword, label, score in KEYWORD_RULES:
        if keyword in text:
            return label, score
    return None, 0.3
