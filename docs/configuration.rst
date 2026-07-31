Configuration
=============

All settings are Sphinx ``conf.py`` values registered by MaatLog. Invalid values
fail the build at ``config-inited`` with ``maatlog.config.invalid``.

Settings
--------

.. list-table::
   :header-rows: 1
   :widths: 28 22 28 12

   * - Name
     - Type
     - Default
     - Rebuild
   * - ``maatlog_timezone``
     - IANA timezone ``str``
     - ``"UTC"``
     - ``env``
   * - ``maatlog_tags``
     - ``dict[str, str] | None``
     - ``None``
     - ``env``
   * - ``maatlog_categories``
     - ``dict[str, str] | None``
     - ``None``
     - ``env``
   * - ``maatlog_authors``
     - ``dict[str, str] | None``
     - ``None``
     - ``env``
   * - ``maatlog_archive_docname``
     - relative docname ``str``
     - ``"blog"``
     - ``env``
   * - ``maatlog_page_size``
     - positive ``int``
     - ``10``
     - ``env``
   * - ``maatlog_generate_feeds``
     - ``bool``
     - ``True``
     - ``html``
   * - ``maatlog_feed_taxonomies``
     - sequence of axis names
     - ``("tag", "category", "author", "month")``
     - ``html``
   * - ``maatlog_feed_limit``
     - positive ``int``
     - ``20``
     - ``html``

Related Sphinx settings
-----------------------

* ``html_baseurl`` — absolute site base URL. **Required** when feeds are enabled
  on full HTML builders (``html`` / ``dirhtml``). Used for Atom ``link`` /
  ``id`` values and HTML feed discovery.
* ``html_theme`` — set to ``"maatlog-default"`` for the bundled theme, or to a
  Theme API–compatible third-party theme.
* ``html_search_language`` and other Sphinx search options are left alone;
  MaatLog does not install a custom search index.

Taxonomy dictionaries
---------------------

When ``maatlog_tags``, ``maatlog_categories``, or ``maatlog_authors`` is
``None``, IDs used in posts are auto-registered and the display name equals the
ID. When a mapping is provided, only those keys are allowed; undefined IDs
raise ``maatlog.taxonomy.undefined``.

Keys must match ``[a-z0-9][a-z0-9._-]*``. Values must be non-empty display
names. Configured IDs that no published post uses do not create archive pages
or inventory objects.

Archive root
------------

``maatlog_archive_docname`` is the root docname for generated pages (default
``blog``). It must be a relative Sphinx document name without leading/trailing
slashes, empty segments, ``.``, or ``..``.

Generated paths (with root ``blog``):

* All posts: ``blog``, ``blog/page/<n>``
* Tag: ``blog/tag/<id>``, ``blog/tag/<id>/page/<n>``
* Category: ``blog/category/<id>``, …
* Author: ``blog/author/<id>``, …
* Month: ``blog/month/YYYY-MM``, …
* Site Atom feed: ``blog/atom.xml``
* Taxonomy feeds: ``blog/<axis>/<id>/atom.xml``

Feeds
-----

When ``maatlog_generate_feeds`` is ``True`` and the builder is full HTML:

* ``html_baseurl`` must be set
* site and taxonomy feeds are written after a successful build
* ``maatlog_feed_taxonomies`` selects which axes get feeds (``tag``,
  ``category``, ``author``, ``month``)
* ``maatlog_feed_limit`` caps entries per feed

Set ``maatlog_generate_feeds = False`` to skip feed generation and discovery
links.

Timezone and build clock
------------------------

* Offset-less post datetimes are interpreted in ``maatlog_timezone``.
* Publication month archives use the configured timezone calendar month
  (``YYYY-MM``), not the UTC date alone.
* ``SOURCE_DATE_EPOCH`` freezes build time for reproducible public/private
  boundaries across CI hosts.

Example
-------

::

    extensions = ["maatlog"]

    html_theme = "maatlog-default"
    html_baseurl = "https://example.com/docs/"

    maatlog_timezone = "Asia/Tokyo"
    maatlog_tags = {
        "sphinx": "Sphinx",
        "python": "Python",
    }
    maatlog_categories = {
        "engineering": "Engineering",
    }
    maatlog_authors = {
        "alice": "Alice",
    }
    maatlog_archive_docname = "blog"
    maatlog_page_size = 10
    maatlog_generate_feeds = True
    maatlog_feed_taxonomies = ("tag", "category", "author", "month")
    maatlog_feed_limit = 20
