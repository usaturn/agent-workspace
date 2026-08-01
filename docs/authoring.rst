Authoring posts
===============

A document becomes a MaatLog post only when ``maatlog-post`` is boolean ``true``.
Other documents remain ordinary Sphinx pages. Each source file is at most one
post; there is no in-body directive that declares additional posts.

Title
-----

The Sphinx/Docutils document title is the only title source. MaatLog does not
provide a title-override metadata key.

reStructuredText
----------------

Put a Docutils field list before (or immediately after) the title so docinfo
collects the fields::

    :maatlog-post: true
    :maatlog-published-at: 2026-08-01T09:00:00+09:00
    :maatlog-expires-at: 2027-01-01T00:00:00+09:00
    :maatlog-slug: sphinx-extension
    :maatlog-tags: sphinx, python
    :maatlog-categories: engineering
    :maatlog-authors: alice
    :maatlog-excerpt: Design notes for a Sphinx extension.
    :maatlog-image: _static/images/sphinx-extension.png
    :maatlog-canonical-url: https://example.com/blog/sphinx-extension/
    :maatlog-external-url: https://publisher.example/articles/42

    Sphinx extension design
    =======================

    Body…

Comma-separated multi-value fields trim surrounding whitespace and reject empty
items.

MyST Markdown
-------------

Use top-level YAML front matter keys with the same names. Prefer YAML sequences
for multi-value fields; comma-separated scalars are also accepted::

    ---
    maatlog-post: true
    maatlog-published-at: 2026-08-01T09:00:00+09:00
    maatlog-slug: sphinx-extension
    maatlog-tags: [sphinx, python]
    maatlog-categories: [engineering]
    maatlog-authors: [alice]
    maatlog-excerpt: Design notes for a Sphinx extension.
    maatlog-image: _static/images/sphinx-extension.png
    ---

    # Sphinx extension design

    Body…

MyST front matter follows implicit YAML typing. MaatLog does not coerce YAML
booleans, numbers, or date objects back into strings. Quote ambiguous taxonomy
IDs and use a timestamp containing both a time and an offset, for example::

    maatlog-tags: ["on", "1.2"]
    maatlog-published-at: "2026-07-01T00:00:00Z"

A date-only value such as ``2026-07-01`` is not a MaatLog datetime string.

Metadata schema
---------------

.. list-table::
   :header-rows: 1
   :widths: 22 18 12 48

   * - Key
     - Normalized type
     - Required
     - Rules
   * - ``maatlog-post``
     - ``bool``
     - Marker
     - Only ``true`` creates a post. ``false`` or absent means a normal page.
   * - ``maatlog-published-at``
     - aware ``datetime`` or ``None``
     - Optional
     - Absent → draft. Offset-less values use ``maatlog_timezone``.
   * - ``maatlog-expires-at``
     - aware ``datetime`` or ``None``
     - Optional
     - Requires ``maatlog-published-at``; must be strictly later.
   * - ``maatlog-slug``
     - ``str``
     - Required on posts
     - Pattern ``[a-z0-9][a-z0-9._-]*`` (no uppercase). Unique across all posts.
   * - ``maatlog-tags``
     - ``tuple[str, ...]``
     - Optional
     - Taxonomy IDs; de-duplicated, first-seen order.
   * - ``maatlog-categories``
     - ``tuple[str, ...]``
     - Optional
     - Same ID rules as tags.
   * - ``maatlog-authors``
     - ``tuple[str, ...]``
     - Optional
     - Same ID rules as tags.
   * - ``maatlog-excerpt``
     - ``str`` or ``None``
     - Optional*
     - Plain text, stripped; empty string forbidden. *Required when
       ``maatlog-external-url`` is set.
   * - ``maatlog-image``
     - source-relative URI or ``None``
     - Optional
     - Local file only; no fragment, query, or absolute URL.
   * - ``maatlog-canonical-url``
     - absolute URL or ``None``
     - Optional
     - ``http``/``https`` only; no userinfo or fragment.
   * - ``maatlog-external-url``
     - absolute URL or ``None``
     - Optional
     - Same URL rules as canonical; requires non-empty ``maatlog-excerpt``.

Taxonomy IDs and slugs share the character pattern
``[a-z0-9][a-z0-9._-]*``. Unknown ``maatlog-*`` keys are errors
(``maatlog.metadata.unknown``). Non-post documents must not carry other
``maatlog-*`` post fields (``maatlog.metadata.without-post``).

Publication status
------------------

Build time is fixed once per build (``SOURCE_DATE_EPOCH`` if set, otherwise the
system clock in UTC):

* no ``maatlog-published-at`` → **draft**
* ``published_at`` after build time → **scheduled**
* ``expires_at`` present and build time ≥ expiry → **expired**
* otherwise → **published**

Only **published** posts appear in archives, ``maatlog:post-list``, sidebar
counts, newer/older navigation, and Atom feeds. Drafts, scheduled, and expired
posts still resolve ``:maatlog:post:`` links to their source pages.

Roles and embedded lists
------------------------

Cross-reference roles (domain ``maatlog``):

* ``:maatlog:post:`` — post by slug
* ``:maatlog:tag:`` — tag archive by ID
* ``:maatlog:category:`` — category archive by ID
* ``:maatlog:author:`` — author archive by ID
* ``:maatlog:month:`` — month archive by ``YYYY-MM``

Examples::

    See :maatlog:post:`sphinx-extension` and :maatlog:tag:`Sphinx <sphinx>`.

Embedded list directive
~~~~~~~~~~~~~~~~~~~~~~~

``.. maatlog:post-list::`` embeds a filtered list of **published** posts.
It does not paginate; filters apply against the site-wide publication order
and ``limit`` keeps the first *N* matches.

.. list-table::
   :header-rows: 1
   :widths: 18 28 54

   * - Option
     - Type
     - Rules
   * - ``tags``
     - comma-separated IDs
     - Same-axis OR: a post matches if it has any listed tag.
   * - ``categories``
     - comma-separated IDs
     - Same-axis OR for categories.
   * - ``authors``
     - comma-separated IDs
     - Same-axis OR for authors.
   * - ``month``
     - single ``YYYY-MM``
     - Posts whose published local month equals this value.
   * - ``limit``
     - positive integer
     - Cap after filtering; omit for all matches.

IDs must appear on the corresponding conf.py allowlist. Unknown options, empty
lists, invalid IDs, undefined allowlist IDs, bad months, and non-positive
limits are build errors at the directive location. Axes combine as AND across
axes (tags **and** categories **and** authors **and** month when set).

Example::

    .. maatlog:post-list::
       :tags: sphinx, python
       :categories: engineering
       :authors: alice
       :month: 2026-08
       :limit: 5

MyST can use the standard fenced directive form for ``maatlog:post-list``.
