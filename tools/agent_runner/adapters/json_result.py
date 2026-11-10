"""JSON result helpers for both directions of an adapter exchange.

``request_prompt`` appends the instruction a request asks for when the role's
result shape is JSON; ``json_object`` and ``first_json_object`` extract the
JSON object a response offers as its result. Both reject a malformed object
candidate instead of falling back to an earlier result or an object nested in
the broken candidate.
"""

import json
from typing import cast

from tools.agent_runner.models import ResultShape

_JSON_WHITESPACE = " \t\n\r"


def _object_candidate(text: str, index: int) -> bool:
    """Return whether the ``{`` at *index* begins a JSON object candidate.

    A brace in prose such as ``{name}`` or ``{key: value}`` is not a candidate;
    the next non-whitespace character must be a quote, a closing brace, or the
    end of the response.
    """
    index += 1
    while index < len(text) and text[index] in _JSON_WHITESPACE:
        index += 1
    return index == len(text) or text[index] in '"}'


def _first_object(value: object) -> dict[str, object] | None:
    """Return the first non-empty object in a successfully decoded value."""
    if isinstance(value, dict):
        mapping = cast(dict[str, object], value)
        return mapping or None
    if isinstance(value, list):
        for item in cast(list[object], value):
            found = _first_object(item)
            if found is not None:
                return found
    return None


def _extract_object(text: str, *, first: bool) -> dict[str, object] | None:
    """Scan *text*, rejecting any malformed JSON object candidate.

    A successful object decode is consumed whole, including an empty object; a
    successful array is consumed whole too, except that the first policy reads
    its first non-empty object because that was the codex/cursor behavior. A
    failed array is skipped to the decoder's error position without rejecting
    the response. A failed object candidate rejects the response even when an
    earlier or nested object decoded successfully.
    """
    decoder = json.JSONDecoder()
    candidate: dict[str, object] | None = None
    index = 0
    while index < len(text):
        character = text[index]
        if character == "{":
            if not _object_candidate(text, index):
                index += 1
                continue
            try:
                value, end = decoder.raw_decode(text, index)
            except json.JSONDecodeError:
                return None
            mapping = cast(dict[str, object], value)
            if not first:
                candidate = mapping
            elif candidate is None and mapping:
                candidate = mapping
            index = end
            continue
        if character != "[":
            index += 1
            continue
        try:
            value, end = decoder.raw_decode(text, index)
        except json.JSONDecodeError as error:
            index = max(index + 1, error.pos)
            continue
        if first and candidate is None:
            candidate = _first_object(value)
        index = end
    return candidate


def json_object(text: str) -> dict[str, object] | None:
    """Return the last JSON object in *text*, or ``None`` when there is none.

    When all of *text* is JSON, only an object is accepted; an array or another
    value is not searched for nested objects. Otherwise an object candidate
    starts at a ``{`` whose next non-whitespace character is ``"``, ``}``, or
    the end of the text. Braces in prose such as ``{name}`` are ignored, but a
    decode failure at a candidate rejects the whole response; the decoder does
    not advance into the broken candidate, return to an earlier result, or
    search past it. A failed array is not a rejection: scanning resumes at the
    decoder's error position (at least one character later). A successful array
    is consumed whole, so its members are not candidates. The last successfully
    decoded object wins, including an empty one.

    Intent is not inferred. A malformed JSON-shaped example in prose is rejected
    just like a broken correction, while a broken array wrapper, an unquoted
    key, or a single-quoted pseudo object gets no new meaning here.
    """
    try:
        whole: object = json.loads(text)
    except json.JSONDecodeError:
        pass
    else:
        return cast(dict[str, object], whole) if isinstance(whole, dict) else None
    return _extract_object(text, first=False)


def first_json_object(text: str) -> dict[str, object] | None:
    """Return the first non-empty JSON object in *text*, or ``None``.

    This keeps the codex/cursor selection policy: whole-text objects and the
    first non-empty object inside a valid array are accepted, while empty
    objects are skipped. The response is still scanned to its end, so a
    malformed object candidate after the selected result rejects the whole
    response. Candidate detection and rejection follow :func:`json_object`;
    intent is not inferred, and broken array wrappers, unquoted keys, and
    single-quoted pseudo objects are outside this helper's guarantees.
    """
    return _extract_object(text, first=True)


JSON_REQUEST = "Answer with a single JSON object as your final message."


def request_prompt(prompt: str, shape: ResultShape) -> str:
    if shape != "json":
        return prompt
    return f"{prompt}\n\n{JSON_REQUEST}"
