"""JSON result helpers for both directions of an adapter exchange.

``request_prompt`` appends the instruction a request asks for when the role's
result shape is JSON; ``json_object`` and ``first_json_object`` extract the
JSON object a response offers as its result. Both reject a malformed object
candidate or a malformed array or pseudo object wrapper that starts like a
result container and contains one, instead of falling back to an earlier result
or an object nested in the broken container. Inside a scanned wrapper, a
``//`` line comment starts at the beginning of the text or after whitespace,
``{``, ``[``, or ``,`` — and, while the wrapper's extent is scanned, right
after ``]`` or ``}`` as well — and runs to the end of the line, and an unclosed ``/*``
attached to the opening ``{`` runs to the end of the scanned range, so closers
inside those comments do not end the wrapper. Inside an array attempt the
separators — the gap after ``[``, after an element, and after ``,`` — skip
non-JSON Unicode whitespace as well as JSON whitespace and treat a line
comment like whitespace, and an object candidate inside a skipped separator
comment already makes the array a wrapper. When a line comment leaves the
wrapper open to the end of the scanned range and no object candidate is hidden
inside a comment, the range is read again without the line-comment rule, so a
result after a code-like fragment in prose stays visible. Ordinary prose
scanning has no line-comment rule, so a URL in prose stays ordinary text. A bare bracket in prose is
ordinary text, so a later independent result stays visible. A malformed
container in prose that encloses only an explicit example is scanned as prose:
its object candidates do not reject the response, and the example's valid
object keeps the usual selection. A closed inline code span or a closed code
fence with an explicit non-JSON language is an example: a malformed container
inside it does not reject the response and an object nested in that broken
container is not rescued, while a valid object inside the example remains a
normal candidate. Inside an example, a broken object or malformed wrapper that
stays open to the end of the example because of an unpaired double quote (an
inch mark) is read again with quotes paired only within their own line, so the
quote does not swallow a later independent result in the same example. The
re-read range is used only when an object candidate starts right after it,
that candidate's brace was hidden only because the unpaired quote ran to the
end or closed at the candidate's own first quote, the quote that opened the
hiding span directly follows a letter or digit, as an inch mark or a shifted
closing quote does, and the broken range has no
single quote or triple quote, whose strings an unpaired double quote cannot be
told apart from; otherwise the example is skipped to its end, so a sample
inside a quoted value or nested in the broken example is not rescued. Outside
an example, quote spans still cross lines and no quote re-read happens. Inside an example neither line-comment
extension applies: a ``//`` after ``]`` or ``}`` does not start a comment and a
separator does not skip one. A code fence may also open on a list item line,
after one bullet or ordered marker; the item's content column bounds its
closing lines, and a line carrying a list marker never closes a fence.
"""

import json
from typing import NamedTuple, cast

from tools.agent_runner.adapters import JsonReason
from tools.agent_runner.models import ResultShape

_JSON_WHITESPACE = " \t\n\r"


def _layout_space(character: str) -> bool:
    """Return whether *character* is whitespace for malformed-wrapper scanning.

    Used only by the lexical checks for malformed wrappers: tracking
    *previous*, skipping the whitespace right after ``{``/``[`` in
    :func:`_container_start` and :func:`_scalar_array_container` and the
    separators between elements of a scalar array (after an element and after
    a comma) in :func:`_skip_array_layout`, and counting object candidates
    inside a wrapper with ``_object_candidate(layout=True)``.
    The set of whitespace valid in JSON stays ``_JSON_WHITESPACE``; this is not
    used for the top-level :func:`_object_candidate` check or for the text
    passed to the JSON decoder.
    """
    return character.isspace()


def _line_comment_at(text: str, index: int, limit: int, *, after_closer: bool) -> bool:
    """Return whether a ``//`` line comment starts at *index*.

    A comment starts at the beginning of the text or right after whitespace,
    ``{``, ``[``, or ``,``; only when *after_closer* is true does one also
    start right after ``]`` or ``}``. The character immediately before
    decides, so the colon of ``scheme://`` never opens a comment.
    """
    openers = "{[,]}" if after_closer else "{[,"
    return text.startswith("//", index, limit) and (
        index == 0 or text[index - 1].isspace() or text[index - 1] in openers
    )


class _ArrayLayout(NamedTuple):
    end: int
    hidden_object: bool


def _skip_array_layout(text: str, position: int, limit: int, *, comments: bool = True) -> _ArrayLayout:
    """Skip whitespace and line comments at an array separator.

    Every separator — the gap right after ``[`` and the gaps between elements
    (after an element and after ``,``) — skips Unicode whitespace with
    :func:`_layout_space`. The set of whitespace valid in JSON stays
    ``_JSON_WHITESPACE`` and the text passed to the JSON decoder is unchanged.
    When *comments* is true, a ``//`` line comment — including one right after
    ``]`` or ``}`` — is skipped to the end of its line like whitespace. The
    result reports the position after the run and whether a skipped comment
    hid an object candidate, which already makes the array a wrapper.
    """
    hidden = False
    while position < limit:
        character = text[position]
        if _layout_space(character):
            position += 1
        elif comments and _line_comment_at(text, position, limit, after_closer=True):
            newline = text.find("\n", position, limit)
            end = limit if newline == -1 else newline
            hidden = hidden or _span_contains_object(text, position, end)
            position = end
        else:
            break
    return _ArrayLayout(position, hidden)


class _Fence(NamedTuple):
    marker: str
    size: int
    info: str
    line_end: int
    start: int
    depth: int
    indent: int
    item: bool


class _FencePrefix(NamedTuple):
    start: int
    depth: int
    indent: int
    column: int
    item: bool


class _FenceClose(NamedTuple):
    start: int
    end: int


class _ContainerLine(NamedTuple):
    depth: int
    indent: int
    content: bool
    column: int


class _ContainerExtent(NamedTuple):
    end: int
    contains_object: bool
    contains_example: bool


def _object_candidate(text: str, index: int, *, layout: bool = False) -> bool:
    """Return whether the ``{`` at *index* begins a JSON object candidate.

    A brace in prose such as ``{name}`` or ``{key: value}`` is not a candidate;
    the next non-whitespace character must be a quote, a closing brace, or the
    end of the response. When *layout* is true, the skip after the brace also
    treats non-JSON Unicode whitespace as whitespace; only the object-candidate
    counts inside a malformed wrapper use it, while the top-level check keeps
    the JSON whitespace set.
    """
    index += 1
    if layout:
        while index < len(text) and _layout_space(text[index]):
            index += 1
    else:
        while index < len(text) and text[index] in _JSON_WHITESPACE:
            index += 1
    return index == len(text) or text[index] in '"}'


def _reread_frees_result(text: str, start: int, end: int, limit: int, quote_spans: list[tuple[int, int]]) -> bool:
    """Return whether a line-local quote re-read ending at *end* may be used.

    The caller re-reads the broken range starting at *start* only after its
    scan ran into an unpaired quote; *quote_spans* are the ``(start, end)``
    quote spans of that scan. The re-read moves the end of the range forward
    to *end*, and the text after it becomes visible to the normal scan, so the
    re-read is used only for the shape of a stray quote followed by an
    independent result:

    - the broken range from *start* to *end* has no single quote and no
      triple quote: with those strings in the range, an unpaired double quote
      cannot be told apart from the delimiter of another string style;
    - the next non-whitespace character after *end* starts an object
      candidate, or nothing follows before *limit*: a key, a comma, or prose
      after the range means the later object belongs to the broken example;
    - that candidate's ``{`` was hidden in the scan by a quote span that
      either never closed or closed at the candidate's own first quote. Only
      then did the stray quote hide the candidate; a candidate inside a quote
      span that closes later, or one visible to the scan as a nested object,
      is part of the broken example and is not rescued;
    - the quote that opened that span directly follows a letter or digit,
      the way an inch mark or a shifted closing quote does. Any other
      position, including after whitespace, a comment, a closed string,
      ``=``, ``{``, ``[``, ``,``, or ``:``, may be the start of a real string,
      so a sample it hides is not rescued. A quote with no such character
      before it in the broken range does not count either.
    """
    if end >= limit or "'" in text[start:end] or '"""' in text[start:end]:
        return False
    position = end
    while position < limit and text[position].isspace():
        position += 1
    if position >= limit:
        return True
    if text[position] != "{" or not _object_candidate(text, position):
        return False
    first = position + 1
    while first < limit and text[first] in _JSON_WHITESPACE:
        first += 1
    return any(
        begin < position < stop
        and (stop - 1 == first or (stop == limit and text[limit - 1] != text[begin]))
        and _follows_word(text, start, begin)
        for begin, stop in quote_spans
    )


def _follows_word(text: str, start: int, begin: int) -> bool:
    """Return whether the quote at *begin* directly follows a letter or digit.

    The stray quote the re-read recovers is an inch mark or a shifted closing
    quote, so a letter or digit follows it with no whitespace between. A quote
    at or before *start*, or one after any other character, may be the start
    of a real string and does not count.
    """
    return begin - 1 >= start and text[begin - 1].isalnum()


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


def _run_length(text: str, index: int, character: str) -> int:
    """Return the length of the run of *character* starting at *index*."""
    end = index
    while end < len(text) and text[end] == character:
        end += 1
    return end - index


def _line_start(text: str, index: int) -> bool:
    """Return whether *index* is the first character of a line."""
    return index == 0 or text[index - 1] == "\n"


def _fence_prefix(text: str, index: int, line_end: int) -> _FencePrefix | None:
    """Parse the whitespace, blockquote, and list marker prefix of a fence line.

    Return the marker start offset in the original text, the ``>`` quote
    depth, the effective indent in columns, the absolute-column indent, and
    whether a list marker opened the fence, or ``None`` when no fence marker
    follows the prefix. Spaces and tabs before the first ``>`` and between
    quote markers are unlimited, and a ``>`` needs no following whitespace.
    The effective indent is the leading whitespace without quotes, or the
    whitespace after the last ``>`` with quotes: one literal space right
    after a ``>`` is the quote separator and does not count, while a tab
    always counts, advancing to the next four-column tab stop.

    One list marker may follow the quote prefix: ``-``, ``*``, ``+``, or one
    to nine digits with ``.`` or ``)``. One to four columns of whitespace
    must separate it from the fence marker; a wider gap is indented code
    inside the item, and no gap or a second marker is not a fence. With a
    list marker, *column* is the item's content column ``W``; without one it
    is the indent at the quote depth. Both count absolute columns from the
    start of the original line, tabs advancing to the next four-column tab
    stop, minus the quote content start: the column after the last ``>``
    plus one separator column when a space or tab follows it (a tab spends
    only one column on the separator).
    """
    position = index
    depth = 0
    indent = 0
    column = 0
    content_start = 0
    after_quote = False
    while position < line_end:
        character = text[position]
        if character == ">":
            depth += 1
            indent = 0
            after_quote = True
            column += 1
            content_start = column
            if position + 1 < line_end and text[position + 1] in " \t":
                content_start += 1
        elif character == " ":
            if after_quote:
                after_quote = False
            else:
                indent += 1
            column += 1
        elif character == "\t":
            after_quote = False
            indent += 4 - indent % 4
            column += 4 - column % 4
        else:
            break
        position += 1
    if position >= line_end:
        return None
    if text[position] in "`~":
        return _FencePrefix(position, depth, indent, column - content_start, False)
    marker_end = position
    if text[position] in "-*+":
        marker_end += 1
    else:
        while marker_end < line_end and marker_end - position < 9 and text[marker_end] in "0123456789":
            marker_end += 1
        if marker_end == position or marker_end >= line_end or text[marker_end] not in ".)":
            return None
        marker_end += 1
    if marker_end >= line_end or text[marker_end] not in " \t":
        return None
    gap_start = column + marker_end - position
    gap_end = gap_start
    scan = marker_end
    while scan < line_end and text[scan] in " \t":
        if text[scan] == "\t":
            gap_end += 4 - gap_end % 4
        else:
            gap_end += 1
        scan += 1
    if not 1 <= gap_end - gap_start <= 4 or scan >= line_end or text[scan] not in "`~":
        return None
    return _FencePrefix(scan, depth, indent, gap_end - content_start, True)


def _fence_line(text: str, index: int) -> _Fence | None:
    """Parse a code fence line at *index*, if one starts there.

    The marker may follow leading whitespace, a blockquote prefix, and one
    list marker; the original marker offset, quote depth, and effective
    indent are kept so every fence consumer shares the same boundary. The
    failed-array resume is the one scan path that can land past a line
    start, and it moves back to the line start whenever the line parses
    here as a fence. A fence opened on a list item line keeps the item
    flag and the item's content column ``W`` as its indent.
    """
    line_end = text.find("\n", index)
    if line_end == -1:
        line_end = len(text)
    prefix = _fence_prefix(text, index, line_end)
    if prefix is None:
        return None
    start = prefix.start
    marker = text[start]
    size = _run_length(text, start, marker)
    if size < 3:
        return None
    info = text[start + size : line_end].strip()
    if marker == "`" and "`" in info:
        return None
    indent = prefix.column if prefix.item else prefix.indent
    return _Fence(marker, size, info, line_end, start, prefix.depth, indent, prefix.item)


def _in_fence_marker(text: str, index: int) -> bool:
    """Return whether *index* is part of a line-start code fence marker."""
    line_start = text.rfind("\n", 0, index) + 1
    fence = _fence_line(text, line_start)
    return fence is not None and fence.start <= index < fence.start + fence.size


def _fence_at(text: str, index: int) -> _Fence | None:
    """Return the code fence whose marker starts at *index*, if one does."""
    line_start = text.rfind("\n", 0, index) + 1
    fence = _fence_line(text, line_start)
    return fence if fence is not None and fence.start == index else None


def _container_line(text: str, index: int, line_end: int, depth: int) -> _ContainerLine | None:
    """Return the quote depth of a line and its indents at the opening's level.

    The indent is measured where the prefix crosses the opening's quote
    *depth*: the leading whitespace when *depth* is zero, or the whitespace
    after the *depth*-th ``>`` and before a deeper ``>`` or the line content,
    where one space right after that ``>`` is the quote separator and does
    not count. *column* measures the same indent in absolute columns from
    the start of the original line, tabs advancing to the next four-column
    tab stop, minus the quote content start: the column after the
    *depth*-th ``>`` plus one separator column when a space or tab follows
    it. *content* reports whether a character follows the prefix, so
    quote markers that only continue the opening's level stay inside the
    container. A whitespace-only line is ``None`` and never ends it.
    """
    if line_end > index and text[line_end - 1] == "\r":
        line_end -= 1
    position = index
    current = 0
    indent = 0
    column = 0
    content_start = 0
    level: int | None = None
    column_level: int | None = None
    after_quote = False
    while position < line_end:
        character = text[position]
        if character == ">":
            if current == depth:
                level = indent
                column_level = column - content_start
            current += 1
            indent = 0
            after_quote = True
            column += 1
            if current == depth:
                content_start = column
                if position + 1 < line_end and text[position + 1] in " \t":
                    content_start += 1
        elif character == " ":
            if after_quote:
                after_quote = False
            else:
                indent += 1
            column += 1
        elif character == "\t":
            after_quote = False
            indent += 4 - indent % 4
            column += 4 - column % 4
        else:
            break
        position += 1
    if position >= line_end and current == 0:
        return None
    return _ContainerLine(
        current,
        indent if level is None else level,
        position < line_end,
        column - content_start if column_level is None else column_level,
    )


def _closed_fence_end(text: str, fence: _Fence) -> _FenceClose | None:
    """Return the closing fence position for *fence*, if it is closed.

    The closing line keeps the opening quote depth and the original line
    offsets, and never carries a list marker: such a line starts a new item
    instead of closing any fence. Its effective indent stays within three
    columns when the opening indent is at most three columns, and within
    the opening indent plus three columns for a deeper opening, so a more
    deeply indented or quoted marker inside the example does not close it
    early. A fence opened inside a quote or four or more columns deep ends
    with its container: a line shallower than the opening quote depth, or
    content clearly shallower than a deeply indented opening, ends the
    search without a close instead of taking a marker outside the container.

    A fence opened on a list item line closes within the item: the closing
    line's absolute-column indent is at most the content column ``W`` plus
    three. Content at the opening depth, or a deeper quote, whose
    absolute-column indent is below ``W`` ends the item and the search
    without a close.
    """
    max_indent = fence.indent + 3 if fence.item or fence.indent > 3 else 3
    position = fence.line_end + 1
    while position < len(text):
        line_end = text.find("\n", position)
        if line_end == -1:
            line_end = len(text)
        line = _container_line(text, position, line_end, fence.depth)
        if line is not None:
            if line.depth < fence.depth:
                return None
            if fence.item:
                if (line.content or line.depth > fence.depth) and line.column < fence.indent:
                    return None
            elif fence.indent > 3 and (line.content or line.depth > fence.depth) and line.indent < fence.indent - 3:
                return None
        prefix = _fence_prefix(text, position, line_end)
        if (
            prefix is not None
            and not prefix.item
            and prefix.depth == fence.depth
            and (prefix.column if fence.item else prefix.indent) <= max_indent
            and text[prefix.start] == fence.marker
        ):
            size = _run_length(text, prefix.start, fence.marker)
            if size >= fence.size and not text[prefix.start + size : line_end].strip():
                end = line_end + 1 if line_end < len(text) else len(text)
                return _FenceClose(position, end)
        if line_end == len(text):
            break
        position = line_end + 1
    return None


def _example_fence(fence: _Fence) -> bool:
    """Return whether *fence* explicitly names a non-JSON language."""
    if not fence.info:
        return False
    language = fence.info.split(maxsplit=1)[0]
    return not language.lower().startswith("json")


def _blank_line_after(text: str, newline: int) -> bool:
    """Return whether the line after the newline at *newline* is blank."""
    start = newline + 1
    end = text.find("\n", start)
    if end == -1:
        end = len(text)
    return not text[start:end].strip()


def _inline_code_end(text: str, index: int, decoder: json.JSONDecoder) -> int | None:
    """Return the end of a closed inline code span starting at *index*.

    Valid JSON containers are consumed whole while looking for the closing
    backticks, so a backtick inside a decoded string does not end the span.
    A line-start code fence is a boundary of the span search: it is block
    structure that an inline span cannot cross, so the span stays unclosed
    and the opening backticks remain literal characters.
    """
    size = _run_length(text, index, "`")
    position = index + size
    while position < len(text):
        if text[position] == "\n" and _blank_line_after(text, position):
            return None
        if _line_start(text, position) and _fence_line(text, position) is not None:
            return None
        if text[position] == "`":
            run = _run_length(text, position, "`")
            if run == size:
                return position + run
            position += run
            continue
        if text[position] in "{[":
            try:
                _, end = decoder.raw_decode(text, position)
            except json.JSONDecodeError:
                pass
            else:
                position = end
                continue
        position += 1
    return None


def _lexical_span_end(
    text: str,
    index: int,
    limit: int,
    *,
    previous: str,
    line_comments: bool = True,
    after_closer: bool = False,
    line_quotes: bool = False,
) -> int | None:
    """Return the end of a limited quote or comment span, if one starts here.

    Single quotes start only at a structural key/value position, not at an
    apostrophe in prose. *previous* is the last character outside a comment
    that is not whitespace, counting Unicode whitespace (``str.isspace()``).
    A ``//`` line comment starts at the beginning of the text or
    right after whitespace, ``{``, ``[``, or ``,``; the character immediately
    before it decides, not *previous*, so the colon of ``scheme://`` never
    opens one. Only when *after_closer* is true does a comment also start
    right after ``]`` or ``}``; the wrapper extent scan asks for that so a
    ``//`` following a nested closer still hides what it comments out. It ends
    at the next newline, which is not part of the span, or
    at *limit* when the line has no newline. When *line_comments* is false,
    ``//`` does not start a span: the caller is re-reading a range without the
    line-comment rule. A closed block comment starts at
    any ``/*`` in the scanned container. An unclosed ``/*`` attached to a ``{``
    runs to *limit* whatever follows it; any other unclosed comment needs a
    whitespace/structural opener and whitespace or the limit after it.

    When *line_quotes* is true, a quote span ends at the first matching quote
    on its own line and is no span at all when that line holds none: JSON
    strings cannot contain a newline, so the example re-read treats an
    unpaired quote as ordinary text instead of letting it hide the rest of
    the example. An escape (a backslash) still skips the next character; only
    the search for the closing quote stops at the newline, or at *limit* when
    there is none. Line and block comments ignore *line_quotes*.
    """
    character = text[index]
    if character in "\"'":
        if character == "'":
            if not previous or previous not in "{[,:":
                return None
        span_limit = limit
        if line_quotes:
            newline = text.find("\n", index, limit)
            if newline != -1:
                span_limit = newline
        position = index + 1
        while position < span_limit:
            if text[position] == "\\":
                position += 2
            elif text[position] == character:
                return position + 1
            else:
                position += 1
        return None if line_quotes else limit
    if line_comments and text.startswith("//", index, limit):
        if _line_comment_at(text, index, limit, after_closer=after_closer):
            newline = text.find("\n", index, limit)
            return limit if newline == -1 else newline
        return None
    if not text.startswith("/*", index, limit):
        return None
    after = index + 2
    close = text.find("*/", after, limit)
    if close != -1:
        return close + 2
    if index > 0 and text[index - 1] == "{":
        return limit
    if (index == 0 or text[index - 1].isspace() or text[index - 1] in "{}[],:") and (
        after == limit or text[after].isspace()
    ):
        return limit
    return None


def _span_contains_object(text: str, start: int, end: int) -> bool:
    """Find candidates inside a lexical span without interpreting its contents."""
    return any(
        text[position] == "{" and _object_candidate(text, position, layout=True) for position in range(start, end)
    )


def _malformed_array_tail(text: str, position: int, limit: int, *, previous: str, examples: bool = False) -> bool:
    """Return whether a malformed array remainder holds an object candidate.

    This is the fallback for an element that is not valid standard JSON.
    *previous* is the last significant character before *position* — the
    decoded element's last character or ``,`` — supplied by the caller so a
    separator comment skipped by :func:`_skip_array_layout` is not mistaken
    for the line's last character. Double quotes are tracked only to the end
    of the line; candidates inside them do not establish an array wrapper.
    Single-quoted and block-comment spans can cross lines and their object
    candidates do establish a wrapper.
    When the scan reaches the end of a line, it continues to the next line if
    the last significant character outside comments, carried across lines in
    *previous*, is a comma. This is the only way a line with a ``//`` comment
    or no content (whitespace-only or comment-only) can continue. A line with
    content and no ``//`` comment continues under that comma condition too: a
    closed block comment after the comma does not update *previous*. Such a
    line also continues when its text ends with a comma after trailing
    whitespace is stripped, even if the comma is inside an unclosed
    line-limited double quote. A ``]`` or ``)`` outside a recognized span ends
    the array attempt as prose.
    When *examples* is true, a closed inline code span is skipped so an object
    inside an explicit example is not a malformed array candidate. A span that
    ends on a later line is skipped as a unit and scanning resumes after it
    without applying the line-end rules to the skipped boundaries.
    """
    decoder = json.JSONDecoder()
    while position < limit:
        line_end = text.find("\n", position, limit)
        if line_end == -1:
            line_end = limit
        offset = position
        line_comment = False
        line_content = False
        while offset < line_end:
            character = text[offset]
            if character == '"':
                # Entry detection is deliberately line-limited, unlike the extent
                # scan after a wrapper has been established.
                offset = cast(int, _lexical_span_end(text, offset, line_end, previous=previous))
                previous = character
                line_content = True
                continue
            span_end = _lexical_span_end(text, offset, limit, previous=previous)
            if span_end is not None:
                if character != "/":
                    previous = character
                    line_content = True
                elif text.startswith("//", offset, limit):
                    line_comment = True
                if _span_contains_object(text, offset, span_end):
                    return True
                if span_end > line_end:
                    position = span_end
                    break
                offset = span_end
                continue
            if examples and character == "`" and not _in_fence_marker(text, offset):
                inline_end = _inline_code_end(text, offset, decoder)
                if inline_end is not None:
                    if inline_end > limit:
                        return False
                    previous = character
                    line_content = True
                    if inline_end > line_end:
                        position = inline_end
                        break
                    offset = inline_end
                    continue
                previous = character
                line_content = True
                offset += 1
                continue
            elif character in "])":
                return False
            elif character == "{" and _object_candidate(text, offset, layout=True):
                return True
            if not _layout_space(character):
                previous = character
                line_content = True
            offset += 1
        else:
            # A comma carried in *previous* keeps the attempt alive even when a
            # closed block comment follows it on the line. A content line with
            # no ``//`` comment also continues when its text ends with a comma:
            # an unclosed line-limited double quote leaves *previous* at its
            # opening quote while a comma inside it ends the line.
            if previous != "," and (
                line_comment or not line_content or not text[position:line_end].rstrip().endswith(",")
            ):
                return False
            position = line_end + 1
    return False


def _contains_object(value: object) -> bool:
    """Return whether a decoded value contains an object."""
    if isinstance(value, dict):
        return True
    if isinstance(value, list):
        return any(_contains_object(item) for item in cast(list[object], value))
    return False


def _scalar_array_container(
    text: str, index: int, limit: int, *, examples: bool = False, comments: bool = True
) -> bool:
    """Return whether a scalar-prefixed array holds a result candidate.

    A standard JSON scalar starts an array attempt when an object candidate
    follows before the array closes or the line ends like prose. Each
    separator — the gap after ``[``, after an element, and after ``,`` — skips
    non-JSON Unicode whitespace (``str.isspace()``) as well as JSON
    whitespace, and the element after the skip is read as JSON from the
    original text, so the contents of strings do not change the decision.
    When *comments* is true, each separator also skips a ``//`` line comment
    like whitespace, and an object candidate inside a skipped separator
    comment makes the array a wrapper on the spot. When the scan of a malformed
    element reaches the end of a line, it continues if the last significant
    character outside comments, carried across lines, is a comma. A closed
    block comment after that comma does not hide it. Only a line with content
    and no ``//`` comment can also continue when its text ends with a comma
    after trailing whitespace is stripped, including when the comma is inside
    an unclosed line-limited double quote. Double quotes are line-limited at
    this entry stage; single quotes and block comments can cross lines. A span
    that crosses lines is skipped as a unit before scanning resumes. The scan
    stops at a ``]`` or ``)`` outside a recognized span: a closed range such as
    ``[0, 1)`` and a bracketed note such as ``[27" monitor]`` end like prose
    before an object and stay ordinary text.
    A closed inline example is skipped when *examples* is true, so its object
    does not make the array a malformed result container. *comments* is false
    inside an explicit example: separators then skip whitespace only, with no
    line-comment rule.
    """
    decoder = json.JSONDecoder()
    skipped = _skip_array_layout(text, index + 1, limit, comments=comments)
    if skipped.hidden_object:
        return True
    position = skipped.end
    if position >= limit:
        return False
    try:
        value, position = decoder.raw_decode(text, position)
    except json.JSONDecodeError:
        return False
    if isinstance(value, (dict, list)):
        return False
    while True:
        previous = text[position - 1]
        skipped = _skip_array_layout(text, position, limit, comments=comments)
        if skipped.hidden_object:
            return True
        position = skipped.end
        if position >= limit:
            return False
        character = text[position]
        if character in "])":
            return False
        if character != ",":
            return _malformed_array_tail(text, position, limit, previous=previous, examples=examples)
        skipped = _skip_array_layout(text, position + 1, limit, comments=comments)
        if skipped.hidden_object:
            return True
        position = skipped.end
        if position >= limit:
            return False
        if text[position] in "])":
            return False
        if text[position] == "{" and _object_candidate(text, position):
            return True
        try:
            value, position = decoder.raw_decode(text, position)
        except json.JSONDecodeError:
            return _malformed_array_tail(text, position, limit, previous=",", examples=examples)
        if _contains_object(value):
            return True


def _container_start(text: str, index: int, limit: int, *, examples: bool = False, comments: bool = True) -> bool:
    """Return whether the bracket at *index* opens a result container.

    Only wrappers that start like a result container are scanned for a result:
    ``{`` followed by another brace, a comma, a slash, a single quote, a double
    quote, or an unquoted key ending in a colon, and ``[`` followed by a brace,
    a bracket, a comma, or a standard JSON scalar whose array attempt holds an
    object candidate. Right after the opening bracket and after an unquoted
    key, non-JSON Unicode whitespace is skipped as well. For ``[`` the gap
    after the bracket also skips a ``//`` line comment like whitespace when
    *comments* is true, and an object candidate inside that comment already
    makes the array a wrapper; ``{`` keeps whitespace only. A bare bracket in
    prose, an array of scalars, and a range such as ``[0, 1)`` are ordinary
    text, so they do not consume a later result. When *examples* is true, an
    object inside a closed inline example is not a scalar array candidate.
    """
    opening = text[index]
    position = index + 1
    while position < limit and _layout_space(text[position]):
        position += 1
    if opening == "[":
        skipped = _skip_array_layout(text, position, limit, comments=comments)
        if skipped.hidden_object:
            return True
        position = skipped.end
    if position >= limit:
        return False
    character = text[position]
    if opening == "[":
        return character in "[{," or _scalar_array_container(text, index, limit, examples=examples, comments=comments)
    if character in "{,'/\"":
        return True
    if not (character.isascii() and (character.isalpha() or character == "_")):
        return False
    while position < limit and text[position].isascii() and (text[position].isalnum() or text[position] in "_$"):
        position += 1
    while position < limit and _layout_space(text[position]):
        position += 1
    return position < limit and text[position] == ":"


def _container_extent(
    text: str,
    index: int,
    limit: int,
    *,
    examples: bool = False,
    line_comments: bool = True,
    comments: bool = True,
    in_example: bool = False,
    line_quotes: bool = False,
) -> _ContainerExtent:
    """Return the extent of the result container starting at *index*.

    The opening ``{`` or ``[`` is not decoded; braces and brackets outside
    recognized quoted strings, line comments, and block comments are followed
    so a malformed result container is consumed as a unit. When *comments* is
    true, a ``//`` line comment also starts right after ``]`` or ``}``, so a
    closer hidden behind ``//`` inside the wrapper does not end it; inside an
    explicit example *comments* is false and the narrower start condition
    applies. *contains_object* reports whether an object candidate
    starts anywhere in that range, including one hidden by a quote: a later
    result is then rejected instead of being skipped. When *examples* is true,
    a closed inline code span or a closed code fence with an explicit non-JSON
    language, including an indented or blockquoted fence, is skipped as
    an example and its object does not set *contains_object*; *contains_example* then asks the caller to resume
    ordinary scanning so a valid object inside the example stays a candidate.
    Single-quoted spans start at structural key/value positions; comments and
    unterminated spans follow :func:`_lexical_span_end`. An unterminated
    container ends at *limit*.

    When a line comment was read as a span, the container stays open to
    *limit*, and no object candidate sits inside a comment span, the range is
    read once more with *line_comments* false: the closer hidden by the line
    comment then ends the container, so a code-like fragment in prose does not
    swallow a later independent result. A result hidden inside a comment keeps
    the rejection, and the second read cannot trigger another line-comment
    re-read; inside an example it can still be followed by a quote re-read.

    When *in_example* is true — the range starts inside an explicit example —
    a container that stays open at *limit* while its scan ran into an unpaired
    quote is read once more with *line_quotes* true, and the re-read extent is
    used only when :func:`_reread_frees_result` accepts it; otherwise the
    scan's extent is kept. When every quote is paired, the open range is
    caused by a bracket and no quote re-read happens. The line-comment re-read
    is judged first and each re-read happens at most once, so a call scans at
    most three times. A range outside an example keeps the quote spans that
    cross lines.
    """
    decoder = json.JSONDecoder()
    closers: list[str] = []
    contains_object = False
    contains_example = False
    used_line_comment = False
    object_in_comment = False
    unpaired_quote = False
    quote_spans: list[tuple[int, int]] = []
    position = index
    previous = ""
    end = limit
    while position < limit:
        character = text[position]
        if character == "{" and _object_candidate(text, position, layout=True):
            contains_object = True
        span_end = _lexical_span_end(
            text,
            position,
            limit,
            previous=previous,
            line_comments=line_comments,
            after_closer=comments,
            line_quotes=line_quotes,
        )
        if span_end is not None:
            if character in "\"'":
                quote_spans.append((position, span_end))
                if span_end == limit and text[limit - 1] != character:
                    unpaired_quote = True
            span_object = _span_contains_object(text, position, span_end)
            contains_object = contains_object or span_object
            if character != "/":
                previous = character
            else:
                object_in_comment = object_in_comment or span_object
                if text.startswith("//", position, limit):
                    used_line_comment = True
            position = span_end
            continue
        if examples and character in "`~":
            fence = _fence_at(text, position)
            if fence is not None:
                close = _closed_fence_end(text, fence)
                if close is not None and _example_fence(fence):
                    contains_example = True
                    previous = character
                    position = min(close.end, limit)
                    continue
        if examples and character == "`" and not _in_fence_marker(text, position):
            inline_end = _inline_code_end(text, position, decoder)
            if inline_end is not None and inline_end <= limit:
                contains_example = True
                previous = character
                position = inline_end
                continue
        elif character in "{[":
            closers.append("}" if character == "{" else "]")
        elif character in "}]":
            if closers and character == closers[-1]:
                closers.pop()
                if not closers:
                    end = position + 1
                    break
        if not _layout_space(character):
            previous = character
        position += 1
    if closers and used_line_comment and not object_in_comment:
        return _container_extent(
            text,
            index,
            limit,
            examples=examples,
            line_comments=False,
            comments=comments,
            in_example=in_example,
            line_quotes=line_quotes,
        )
    if closers and in_example and not line_quotes and unpaired_quote:
        reread = _container_extent(
            text,
            index,
            limit,
            examples=examples,
            line_comments=line_comments,
            comments=comments,
            in_example=True,
            line_quotes=True,
        )
        if _reread_frees_result(text, index, reread.end, limit, quote_spans):
            return reread
    return _ContainerExtent(end, contains_object, contains_example)


def _object_extent(text: str, index: int, limit: int, *, line_quotes: bool = False) -> int:
    """Return the end of the object-shaped text starting at *index*.

    The text is not decoded; braces outside recognized quotes, line comments,
    and block comments are followed so a malformed object example is skipped
    as a unit and an object nested inside it is not picked up as an independent
    result. An unterminated object ends at *limit*.

    This is called only for an object inside an explicit example. When the
    braces do not close before *limit* and the scan ran into an unpaired
    quote, the range is read once more with *line_quotes* true, and the
    re-read end is used only when :func:`_reread_frees_result` accepts it.
    Otherwise, including when every quote is paired, the object ends at
    *limit*.
    """
    depth = 0
    position = index
    previous = ""
    unpaired_quote = False
    quote_spans: list[tuple[int, int]] = []
    while position < limit:
        character = text[position]
        span_end = _lexical_span_end(text, position, limit, previous=previous, line_quotes=line_quotes)
        if span_end is not None:
            if character in "\"'":
                quote_spans.append((position, span_end))
                if span_end == limit and text[limit - 1] != character:
                    unpaired_quote = True
            if character != "/":
                previous = character
            position = span_end
            continue
        if character == "{":
            depth += 1
        elif character == "}":
            depth -= 1
            if depth == 0:
                return position + 1
        if not _layout_space(character):
            previous = character
        position += 1
    if line_quotes:
        return limit
    if unpaired_quote:
        reread = _object_extent(text, index, limit, line_quotes=True)
        if _reread_frees_result(text, index, reread, limit, quote_spans):
            return reread
    return limit


def _scan(text: str, *, first: bool) -> tuple[dict[str, object] | None, JsonReason | None]:
    """Scan *text* for a result object, reporting why no object was selected.

    A closed inline code span or a closed code fence with an explicit non-JSON
    language is an example: a malformed object candidate inside it does not
    reject the response, and an object nested in that broken candidate is not
    rescued. A valid object inside the example is still a candidate, so the
    usual first/last selection is unchanged. Inside an example, a broken
    object or malformed wrapper that stays open because of an unpaired quote
    may end at the end of its line instead (see the module docstring and
    :func:`_reread_frees_result`), so a stray quote does not swallow a later
    independent result in the same example. JSON fences and fences without a
    language are scanned as results, and a malformed candidate inside one
    still rejects the response. Scan text is consumed one decoded JSON
    container at a time, so a delimiter inside a decoded string does not start
    an example.

    A successful object decode is consumed whole, including an empty object; a
    successful array is consumed whole too, except that the first policy reads
    its first non-empty object because that was the codex/cursor behavior. A
    failed object candidate outside an example rejects the response even when
    an earlier or nested object decoded successfully. A failed array or a
    pseudo object wrapper that starts like a result container is consumed to
    its matching close, or to the end of the enclosing text, example, or result
    fence. When that container holds an object candidate outside an example,
    including one hidden by an unterminated quote, the whole response is
    rejected before an earlier or nested result can be selected. Inside an
    example the malformed container is skipped as a unit without rejecting the
    response. A malformed container in ordinary prose that holds only closed
    explicit examples (inline code or a non-JSON fence) is not consumed as a
    unit: scanning resumes inside it so a valid object in an example remains a
    candidate and a later independent result is selected as before. A bare
    bracket in prose is ordinary text: scanning resumes one character later, or
    at the decoder's error position for a failed array, so a later independent
    result remains visible. When that error position lands inside a fence
    line, the resume moves back to the line start so the line is still read
    as a fence.
    """
    decoder = json.JSONDecoder()
    candidate: dict[str, object] | None = None
    index = 0
    result_fence_end: int | None = None
    result_fence_resume: int | None = None
    example_end: int | None = None
    example_resume: int | None = None
    while index < len(text):
        if example_end is not None:
            if index >= example_end:
                index = example_resume if example_resume is not None else example_end
                example_end = None
                example_resume = None
                continue
        elif result_fence_end is not None:
            if index >= result_fence_end:
                index = result_fence_resume if result_fence_resume is not None else len(text)
                result_fence_end = None
                result_fence_resume = None
                continue
        elif _line_start(text, index):
            fence = _fence_line(text, index)
            if fence is not None:
                close = _closed_fence_end(text, fence)
                if close is not None and _example_fence(fence):
                    example_end = close.start
                    example_resume = close.end
                    index = min(fence.line_end + 1, len(text))
                    continue
                if close is not None:
                    result_fence_end = close.start
                    result_fence_resume = close.end
                index = min(fence.line_end + 1, len(text))
                continue
        if example_end is None and result_fence_end is None and text[index] == "`":
            inline_end = _inline_code_end(text, index, decoder)
            if inline_end is not None:
                example_end = inline_end
                index += _run_length(text, index, "`")
                continue
        limit = len(text)
        if example_end is not None:
            limit = example_end
        elif result_fence_end is not None:
            limit = result_fence_end
        scan_examples = example_end is None and result_fence_end is None
        character = text[index]
        if character == "{":
            if not _object_candidate(text, index):
                if not _container_start(text, index, limit, examples=scan_examples, comments=example_end is None):
                    index += 1
                    continue
                extent = _container_extent(
                    text,
                    index,
                    limit,
                    examples=scan_examples,
                    comments=example_end is None,
                    in_example=example_end is not None,
                )
                if extent.contains_object and example_end is None:
                    return None, "malformed_container"
                if extent.contains_example:
                    index += 1
                    continue
                index = extent.end
                continue
            try:
                value, end = decoder.raw_decode(text, index)
            except json.JSONDecodeError:
                if example_end is not None:
                    index = _object_extent(text, index, example_end)
                    continue
                return None, "malformed_candidate"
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
            if not _container_start(text, index, limit, examples=scan_examples, comments=example_end is None):
                resume = max(index + 1, error.pos)
                line = text.rfind("\n", index, resume) + 1
                if line > index and _fence_line(text, line) is not None:
                    resume = line
                index = resume
                continue
            extent = _container_extent(
                text,
                index,
                limit,
                examples=scan_examples,
                comments=example_end is None,
                in_example=example_end is not None,
            )
            if extent.contains_object and example_end is None:
                return None, "malformed_container"
            if extent.contains_example:
                index += 1
                continue
            index = extent.end
            continue
        if first and candidate is None:
            candidate = _first_object(value)
        index = end
    return candidate, "no_candidate" if candidate is None else None


def _extract_object(text: str, *, first: bool) -> dict[str, object] | None:
    return _scan(text, first=first)[0]


def json_object(text: str) -> dict[str, object] | None:
    """Return the last JSON object in *text*, or ``None`` when there is none.

    When all of *text* is JSON, only an object is accepted; an array or another
    value is not searched for nested objects. Otherwise an object candidate
    starts at a ``{`` whose next non-whitespace character is ``"``, ``}``, or
    the end of the text. Braces in prose such as ``{name}`` are ignored, but a
    decode failure at a candidate outside an explicit example rejects the
    whole response; the decoder does not advance into the broken candidate,
    return to an earlier result, or search past it. A malformed array or a
    pseudo object wrapper that starts like a result container and contains an
    object candidate rejects the whole response for the same reason and is not
    searched for a nested result. Such a container without an object candidate
    is skipped to its matching close or the end of the enclosing text, except
    that a container in ordinary prose holding only closed explicit examples
    is rescanned as prose so the example's valid object and any later
    independent result keep their usual selection. A bare bracket in prose is
    ordinary text, so scanning continues after it and a later independent
    result stays a candidate. A successful array is consumed whole, so its
    members are not candidates. The last successfully decoded object wins,
    including an empty one.

    A closed inline code span or a closed code fence with an explicit non-JSON
    language is an example. A malformed object candidate inside an example does
    not reject a result outside it, and an object nested in that broken
    candidate is not rescued; a valid object inside the example is still a
    candidate, so the first/last selection is unchanged. Inside an example, a
    stray quote in a broken object does not swallow a later independent
    result, under the conditions in the module docstring. JSON fences, fences
    without a language, and bare object candidates keep the rejection
    behavior: intent is not inferred, so a malformed correction rejects even after a
    complete earlier result. A malformed array or pseudo object wrapper that
    contains a result candidate is rejected as a broken result container; one
    without a candidate is skipped, but scanning still stops at the end of an
    enclosing result fence rather than consuming a later independent result.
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
    response. Candidate detection, malformed result containers, explicit
    examples, and rejection follow :func:`json_object`; intent is not inferred,
    and arbitrary pseudo-language syntax is outside this helper's guarantees.
    """
    return _extract_object(text, first=True)


def json_object_reason(text: str, *, first: bool) -> JsonReason | None:
    """Return the selected policy's rejection reason, or ``None`` on success."""
    if not first:
        try:
            whole: object = json.loads(text)
        except json.JSONDecodeError:
            pass
        else:
            return None if isinstance(whole, dict) else "not_object"
    return _scan(text, first=first)[1]


JSON_REQUEST = "Answer with a single JSON object as your final message."


def request_prompt(prompt: str, shape: ResultShape) -> str:
    if shape != "json":
        return prompt
    return f"{prompt}\n\n{JSON_REQUEST}"
