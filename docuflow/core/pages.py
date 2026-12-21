"""Page-range parsing ("1-3, 5, 8-", "last", "odd", "even")."""
from __future__ import annotations

from docuflow.core.errors import ProcessingError


def _parse_num(token: str, total: int) -> int:
    token = token.strip().lower()
    if token in ("last", "end", "n"):
        return total
    if not token.isdigit():
        raise ProcessingError(f"Invalid page number '{token}'.")
    return int(token)


def parse_groups(spec: str | None, total: int) -> list[list[int]]:
    """Parse a range spec into groups of 0-based page indices.

    Each comma-separated part becomes one group: "1-3, 5, 7-" -> [[0,1,2],[4],[6..]].
    Empty/"all" selects every page as a single group.
    """
    if total <= 0:
        raise ProcessingError("The document has no pages.")
    spec = (spec or "").strip().lower()
    if spec in ("", "all", "*"):
        return [list(range(total))]
    groups: list[list[int]] = []
    for part in spec.replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        if part in ("odd", "even"):
            start = 0 if part == "odd" else 1
            groups.append(list(range(start, total, 2)))
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            first = _parse_num(a, total) if a.strip() else 1
            last = _parse_num(b, total) if b.strip() else total
        else:
            first = last = _parse_num(part, total)
        if first < 1 or last < 1 or first > total or last > total:
            raise ProcessingError(f"Page range '{part}' is outside the document (1-{total}).")
        step = 1 if last >= first else -1
        groups.append([p - 1 for p in range(first, last + step, step)])
    if not groups:
        raise ProcessingError("No pages selected.")
    return groups


def parse_pages(spec: str | None, total: int, unique: bool = True) -> list[int]:
    """Flattened 0-based page list in the given order (deduplicated by default)."""
    pages: list[int] = []
    seen: set[int] = set()
    for group in parse_groups(spec, total):
        for p in group:
            if unique and p in seen:
                continue
            seen.add(p)
            pages.append(p)
    return pages


def format_pages(indices: list[int]) -> str:
    """[0,1,2,4] -> "1-3, 5"."""
    if not indices:
        return ""
    nums = sorted(set(i + 1 for i in indices))
    parts, start, prev = [], nums[0], nums[0]
    for n in nums[1:]:
        if n == prev + 1:
            prev = n
            continue
        parts.append(f"{start}-{prev}" if prev != start else f"{start}")
        start = prev = n
    parts.append(f"{start}-{prev}" if prev != start else f"{start}")
    return ", ".join(parts)
