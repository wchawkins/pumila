"""Small text helpers shared by tools and the agent loop."""
from __future__ import annotations


def truncate_middle(text: str, max_chars: int = 8000, max_lines: int = 200) -> str:
    """Keep the start and end of long output; small models need both (headers and the final error)."""
    lines = text.splitlines()
    if len(text) <= max_chars and len(lines) <= max_lines:
        return text
    head_n, tail_n = max_lines // 2, max_lines // 2
    if len(lines) > max_lines:
        omitted = len(lines) - head_n - tail_n
        text = "\n".join(lines[:head_n] + [f"[... {omitted} lines omitted ...]"] + lines[-tail_n:])
    if len(text) > max_chars:
        half = max_chars // 2
        omitted = len(text) - 2 * half
        text = text[:half] + f"\n[... {omitted} characters omitted ...]\n" + text[-half:]
    return text


def estimate_tokens(text: str) -> int:
    """Rough token count (about 3.5 characters per token for code and English).

    Good enough for budgeting; exact counts would need each model's tokenizer.
    """
    return max(1, int(len(text) / 3.5)) if text else 0
