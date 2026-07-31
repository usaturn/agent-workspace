Theme API
=========

MaatLog themes are Sphinx HTML themes plus a small contract: a manifest,
required templates and Jinja blocks, a stable ``maatlog`` context namespace,
semantic CSS classes, and CSS custom properties.

API version
-----------

Initial Theme API version is **1.0**.

* **major** — incompatible changes to required templates, context keys,
  semantics, or required classes
* **minor** — optional keys/blocks/classes and compatible extensions

Core accepts themes that implement major ``1``. If a theme requires a higher
minor than core provides, validation fails.

Manifest
--------

The *selected* theme root must contain ``maatlog-theme.toml``::

    [maatlog]
    api = "1.0"
    implementation = "inherits-base"

``implementation`` values:

* ``inherits-base`` — Sphinx inheritance chain includes ``maatlog-base``
* ``standalone`` — theme ships all required templates without inheriting
  ``maatlog-base``

Unknown keys under ``[maatlog]`` are ignored for forward compatibility.
``[maatlog]``, ``api``, and ``implementation`` are required. A parent-only
manifest is not enough; the final theme must declare its own API support.

Official themes
---------------

* ``maatlog-base`` — contract implementation (inherits Sphinx ``basic``)
* ``maatlog-default`` — ready-to-use theme (inherits ``maatlog-base``)

Enable the default with::

    html_theme = "maatlog-default"

Required templates
------------------

* ``maatlog/post.html``
* ``maatlog/archive.html``
* ``maatlog/components/post-card.html``
* ``maatlog/components/pagination.html``
* ``maatlog/components/sidebar.html``
* ``maatlog/components/feed-links.html``

``post.html`` and ``archive.html`` are full page templates (may extend
``layout.html``). Components are include/import only and must not rely on
implicit global mutation.

Required Jinja blocks
---------------------

.. list-table::
   :header-rows: 1
   :widths: 28 72

   * - Block
     - Responsibility
   * - ``maatlog_head``
     - Canonical URL, feed discovery, theme head extras
   * - ``maatlog_post_header``
     - Title and publication chrome
   * - ``maatlog_post_meta``
     - Datetime, taxonomies, authors, external badge
   * - ``maatlog_post_body``
     - Sphinx-rendered body (or external excerpt + link)
   * - ``maatlog_post_navigation``
     - Newer / older post links
   * - ``maatlog_archive_header``
     - Archive kind, label, count
   * - ``maatlog_archive_items``
     - Post-card sequence
   * - ``maatlog_pagination``
     - Page links
   * - ``maatlog_sidebar``
     - Taxonomy navigation and feeds

Block contracts use only the ``maatlog`` context namespace (not ad-hoc top-level
globals).

Context namespace
----------------

Every MaatLog template receives a top-level ``maatlog`` mapping. Keys always
exist; unused values are ``None`` or empty sequences.

::

    maatlog.api_version   # "1.0"
    maatlog.page_kind     # "post" | "archive" | "normal"
    maatlog.post          # PostView | None
    maatlog.posts         # tuple[PostCardView, ...]
    maatlog.archive       # ArchiveView | None
    maatlog.pagination    # PaginationView | None
    maatlog.navigation    # NavigationView
    maatlog.feeds         # tuple[FeedLinkView, ...]
    maatlog.taxonomies    # TaxonomyNavigationView

**PostView** fields: ``title``, ``slug``, ``docname``, ``page_url``,
``canonical_url``, ``external_url``, ``published_at``, ``expires_at``,
``excerpt``, ``image_url``, ``tags``, ``categories``, ``authors``,
``body_html``.

**PostCardView** fields: ``title``, ``page_url``, ``published_at``, ``excerpt``,
``image_url``, ``tags``, ``categories``, ``authors``, ``external_url``.

**ArchiveView** fields: ``kind``, ``id``, ``label``, ``docname``,
``page_number``, ``total_posts`` (``kind`` is ``all`` and ``id`` is ``None`` for
the site-wide list).

**PaginationView** fields: ``current``, ``total_pages``, ``previous_url``,
``next_url``, ``pages`` (ordered page number / URL pairs).

**NavigationView** fields: ``newer_post``, ``older_post`` (each
``PostCardView | None``).

Semantic classes and data attributes
------------------------------------

Required classes include ``.maatlog-post``, ``.maatlog-post-header``,
``.maatlog-post-meta``, ``.maatlog-post-body``, ``.maatlog-post-navigation``,
``.maatlog-post-list``, ``.maatlog-post-card``, ``.maatlog-taxonomy``,
``.maatlog-archive``, ``.maatlog-pagination``, ``.maatlog-sidebar``,
``.maatlog-external-link``, and ``.maatlog-feed-link``.

Component roots expose
``data-maatlog-component="post|post-card|archive|pagination|sidebar|feed-links"``.
MaatLog core ships no required JavaScript; data attributes are stable hooks for
progressive enhancement.

CSS custom properties
---------------------

``maatlog-base`` defines at least:

* ``--maatlog-content-width``
* ``--maatlog-sidebar-width``
* ``--maatlog-space-xs``, ``--maatlog-space-sm``, ``--maatlog-space-md``,
  ``--maatlog-space-lg``
* ``--maatlog-color-text``, ``--maatlog-color-muted``, ``--maatlog-color-link``,
  ``--maatlog-color-border``
* ``--maatlog-card-background``

Themes should provide fallbacks at use sites. Named property meanings do not
change within a major API version.

Validation
----------

On ``builder-inited`` for full HTML builders, MaatLog validates the selected
theme: manifest presence/schema, API major/minor, inheritance for
``inherits-base``, required templates for ``standalone``, required Jinja
blocks, and resolvable ``static/maatlog.css``. Failures are fatal diagnostics
(for example ``maatlog.theme.api-incompatible``).
