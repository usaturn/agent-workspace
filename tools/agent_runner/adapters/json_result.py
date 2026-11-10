"""JSON result helpers for both directions of an adapter exchange.

``request_prompt`` appends the instruction a request asks for when the role's
result shape is JSON; ``json_object`` extracts the JSON object a response
offers as its result.
"""

import json
from typing import cast

from tools.agent_runner.models import ResultShape


def json_object(text: str) -> dict[str, object] | None:
    """Return the last JSON object in *text*, or ``None`` when there is none.

    When the whole text is JSON, only an object is accepted; an array or another
    value is not searched for nested objects. Otherwise the text is scanned from
    the left for an object or array, skipping a failed candidate one character at
    a time. After a successful decode, scanning resumes at the end of the decoded
    container, so members of an outer object and objects inside an array are not
    additional candidates. The last successfully decoded object wins, including
    an empty one.
    """
    try:
        whole: object = json.loads(text)
    except json.JSONDecodeError:
        pass
    else:
        return cast(dict[str, object], whole) if isinstance(whole, dict) else None

    decoder = json.JSONDecoder()
    candidate: dict[str, object] | None = None
    index = 0
    while index < len(text):
        if text[index] not in "{[":
            index += 1
            continue
        try:
            value: object
            value, end = decoder.raw_decode(text, index)
        except json.JSONDecodeError:
            index += 1
            continue
        if isinstance(value, dict):
            candidate = cast(dict[str, object], value)
        index = end
    return candidate


JSON_REQUEST = "Answer with a single JSON object as your final message."


def request_prompt(prompt: str, shape: ResultShape) -> str:
    if shape != "json":
        return prompt
    return f"{prompt}\n\n{JSON_REQUEST}"
