"""A disposable event journal for the interactive agy acceptance check."""

from pathlib import Path


def append_event(journal: Path, event: str) -> None:
    """Record one event while retaining all previously recorded events in order."""
    journal.write_text(f"{event}\n", encoding="utf-8")
