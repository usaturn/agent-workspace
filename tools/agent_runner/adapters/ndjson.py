"""NDJSON record splitting shared by the adapters."""


def lines(text: str) -> list[str]:
    """Split NDJSON text on LF only, removing one trailing CR from each record.

    LF is the only record separator. For CRLF input, the CR directly before the
    LF belongs to the line ending and is removed; any other CR is preserved.
    Bare CR, U+2028, U+2029 and U+0085 do not separate records because JSON
    strings may contain them raw, so splitting on them would break a valid
    record into fragments that no longer parse.
    """
    return [line.removesuffix("\r") for line in text.split("\n")]
