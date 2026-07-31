Builders and static-site constraints
====================================

MaatLog support depends on the Sphinx builder. Full blog surfaces (archives,
Theme API validation, Atom feeds, MaatLog HTML metadata injection) are limited
to static multi-page HTML builders.

Support matrix
--------------

.. list-table::
   :header-rows: 1
   :widths: 22 14 16 22 26

   * - Builder class
     - Post body
     - MaatLog roles
     - Archive / list / theme
     - Atom and HTML metadata
   * - ``html``
     - Guaranteed
     - Guaranteed
     - Guaranteed
     - Guaranteed
   * - ``dirhtml``
     - Guaranteed
     - Guaranteed
     - Guaranteed
     - Guaranteed
   * - Non-HTML builders
     - Guaranteed
     - ``:maatlog:post:`` links; taxonomy roles as inline labels
     - Not guaranteed
     - Disabled
   * - Other HTML builders
     - Guaranteed
     - Post links; taxonomy as labels
     - Disabled
     - Disabled

Non-HTML representatives tested by the suite include ``text`` and LaTeX source
generation. A TeX toolchain is not a MaatLog dependency; LaTeX builds are
validated through source generation, not PDF production.

Partial HTML support
--------------------

If another HTML-format builder is detected (for example ``singlehtml``), MaatLog
emits a single warning ``maatlog.builder.partial-support`` and **disables**
archives, Theme API validation, feeds, and MaatLog HTML metadata injection.
Partial archive or feed output is never written for those builders.

URIs and outputs
----------------

* Internal page URIs come from the active builder (``get_target_uri`` and
  Sphinx relative-URI helpers). MaatLog does not hard-code ``.html`` vs
  trailing-slash rules.
* Generated archive pages are produced via ``html-collect-pages``.
* Atom feeds and owned archive HTML paths are committed on successful
  ``build-finished`` with separate ownership manifests for **pages** and
  **feeds** so cleanup of one never deletes the other.
* Writers for archives and feeds run as single-writer main-process handlers
  after parallel document reading merges, so serial and parallel builds must
  produce equivalent archive card order and identical Atom bytes.

Coexistence with Sphinx features
--------------------------------

The same project may mix:

* Ordinary ``.rst`` / ``.md`` documentation
* reST and MyST posts
* ``autodoc`` / Python domain pages
* ``:doc:``, ``:ref:``, ``:py:obj:``, and MaatLog roles
* toctree and orphan pages

MaatLog does not replace document titles, search indexing, toctree, Pygments,
image nodes, autodoc, or intersphinx. Sphinx HTML search remains the standard
static search; MaatLog does not add a custom index or tokenizer.

Static hosting expectations
---------------------------

* Deploy the HTML builder output directory as a static site.
* Set ``html_baseurl`` to the public origin (and path prefix) so feed and
  canonical absolute URLs are correct.
* Prefer ``SOURCE_DATE_EPOCH`` in CI for reproducible publication boundaries.
* Changing ``maatlog_*`` env-scoped settings requires an environment rebuild;
  feed-only settings rebuild HTML.

Diagnostics
-----------

Contract violations that make public output ambiguous (metadata schema, slug
duplicates, taxonomy, images, theme API, feed prerequisites, unsafe output
paths) fail the build with structured diagnostics of the form::

    <source>:<line>: ERROR: [maatlog.<code>] <summary>; field=<name>; value=<repr>; expected=<condition>

Missing cross-references and partial-builder notices are ordinary Sphinx
warnings and follow ``-W`` policy.
