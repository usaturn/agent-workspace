"""A disposable event journal for the interactive agy acceptance check."""

from pathlib import Path


def append_event(journal: Path, event: str) -> None:
    """Record one event while retaining all previously recorded events in order."""
    with journal.open("a", encoding="utf-8") as handle:
        handle.write(f"{event}\n")
