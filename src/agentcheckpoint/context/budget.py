"""Context size budgeting with priority-preserving truncation."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class BudgetedSection:
    """A single named handoff section with priority (lower number = higher priority)."""

    key: str
    title: str
    priority: int
    lines: list[str]


@dataclass(frozen=True)
class BudgetResult:
    """Result of applying a character budget to ordered context sections."""

    sections: dict[str, list[str]]
    truncated: bool
    omitted_sections: tuple[str, ...]
    total_chars: int


def truncate_text_block(text: str, max_chars: int) -> tuple[str, bool]:
    """Truncate a single text string cleanly while preserving start and label."""
    if len(text) <= max_chars:
        return text, False
    marker = " ...[truncated]"
    keep = max(0, max_chars - len(marker))
    return f"{text[:keep]}{marker}", True


def apply_context_budget(
    sections: list[BudgetedSection],
    *,
    max_chars: int,
) -> BudgetResult:
    """Enforce `max_chars` across sections while preserving critical P0 sections."""
    working: dict[str, list[str]] = {sec.key: list(sec.lines) for sec in sections}
    truncated = False
    omitted: list[str] = []

    def _current_size() -> int:
        return sum(
            len(sec.title) + sum(len(line) + 1 for line in working[sec.key]) for sec in sections
        )

    if _current_size() <= max_chars:
        return BudgetResult(
            sections=working,
            truncated=False,
            omitted_sections=(),
            total_chars=_current_size(),
        )

    # Trim lowest-priority (highest priority integer) sections first.
    # Priority 1 sections (objective, verification status, blockers, next action) are trimmed last.
    for sec in sorted(sections, key=lambda s: s.priority, reverse=True):
        if _current_size() <= max_chars:
            break
        lines = working[sec.key]
        if not lines:
            continue

        if sec.priority >= 3 and len(lines) > 2:
            kept = lines[:2]
            omitted_count = len(lines) - 2
            kept.append(
                f"...[truncated; {omitted_count} additional item(s) omitted due to size budget]"
            )
            working[sec.key] = kept
            truncated = True

        if _current_size() <= max_chars:
            break

        if sec.priority >= 4 and working[sec.key]:
            working[sec.key] = [f"...[truncated; section '{sec.title}' omitted due to size budget]"]
            omitted.append(sec.key)
            truncated = True

    # If still over budget, trim individual long lines in lower-priority sections first.
    if _current_size() > max_chars:
        for sec in sorted(sections, key=lambda s: s.priority, reverse=True):
            if _current_size() <= max_chars:
                break
            trimmed_lines: list[str] = []
            for line in working[sec.key]:
                if len(line) > 180 and _current_size() > max_chars:
                    shortened, did_cut = truncate_text_block(line, 180)
                    trimmed_lines.append(shortened)
                    if did_cut:
                        truncated = True
                else:
                    trimmed_lines.append(line)
            working[sec.key] = trimmed_lines

    return BudgetResult(
        sections=working,
        truncated=truncated,
        omitted_sections=tuple(omitted),
        total_chars=_current_size(),
    )
