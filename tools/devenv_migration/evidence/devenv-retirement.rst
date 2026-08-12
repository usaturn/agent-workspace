==========================
Devenv Retirement Evidence
==========================

本ドキュメントは Phase 4「レガシー ``devenv`` サブモジュール退役」計画の Task 1 Step 5 に基づき、Step 1・Step 2・Step 3・Step 4・Step 5 参照ゲートで実測されたエビデンスを、実際のコマンド・終了コード・UTC タイムスタンプ・出力とともに一次資料として記録するものである。

計測はすべて 2026-08-12（UTC）に、単一のコーディネート会話セッション内で実施された。生データは ``/workspaces/maatlog/.superpowers/sdd/2026-08-11-devenv-retirement.rst/raw/`` および同ディレクトリ配下の ``step3-evidence/`` に一次ファイルとして保存されている。本書はそれらのファイルを書き写した二次資料であり、齟齬がある場合は raw ファイル側を正とする。

親リポジトリ ``/workspaces/maatlog`` の Git 状態はこの計測作業を通じて変更されていない（``HEAD detached at 9d4ee1e``、クリーン、ローカル ``main`` ブランチが ``c185eba`` に取り残されたまま存在する既知の事前状態を含む）。承認・却下の判断、および本コミット自身のコミット OID は、この時点では存在しないため本書には記載しない（承認は Step 6 で別途行われ、別ファイルに記録される）。

===============
Normal Sessions
===============

Phase 4 計画 Task 1 Step 2 が要求する「3 回の通常セッション検証」のエビデンスである。3 セッションはいずれも 2026-08-12 に、同一のコーディネート会話の中で、親コミット ``ad7989adf6a2389d3078517e30a67710bba55122`` （origin/main、PR #15 のスクワッシュマージ）に対して実施された。origin/main 上にはこの Phase 3 マージ以降のコミットが 1 つしか存在しないため、USER RULING 2（本書末尾「Rulings and Caveats」参照）により、3 つの異なるタイムスタンプ・3 つの異なる clone ディレクトリをもって Step 2 の 3 セッションとみなしている。3 セッションが独立した開発セッション境界（別会話・コンテナ再起動など）を伴わない点は、本書末尾で率直に記録する（Fact 2）。

Session 1 of 3
--------------

Session 1 は 2 回試行された。Attempt 1 は誤ったコミットに着地したため証跡としては不採用（superseded）とし、根本原因を診断のうえブリーフを修正して Attempt 2 を実施し、これを Step 2 session 1 of 3 の採用エビデンスとした。両方の試行をそのまま記録する（Fact 6）。

Attempt 1（不採用・superseded）
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

使い捨て clone パス: ``/tmp/maatlog-phase4-session1.riZ8wx``。 clone 元を親リポジトリのローカルパス ``/workspaces/maatlog`` としたところ、 想定コミット ``ad7989adf6a2389d3078517e30a67710bba55122`` ではなく ``c185eba55dcad08766e3ac3d4c4ae2b6bb148c20`` （PR #13 時点）に着地した。

**コマンド 1** （UTC 2026-08-12T10:12:06Z、終了コード 0）

実行コマンド::

   git clone --no-recurse-submodules /workspaces/maatlog /tmp/maatlog-phase4-session1.riZ8wx/repo

標準出力::

   (出力なし)

標準エラー出力::

   Cloning into '/tmp/maatlog-phase4-session1.riZ8wx/repo'...
   done.
   Note: switching to '9d4ee1e690d82b2278aae0295bc0baa2e388d681'.

   You are in 'detached HEAD' state. You can look around, make experimental
   changes and commit them, and you can discard any commits you make in this
   state without impacting any branches by switching back to a branch.

   If you want to create a new branch to retain commits you create, you may
   do so (now or later) by using -c with the switch command. Example:

     git switch -c <new-branch-name>

   Or undo this operation with:

     git switch -

   Turn off this advice by setting config variable advice.detachedHead to false

**コマンド 2** （UTC 2026-08-12T10:12:09Z、終了コード 0）

実行コマンド::

   git -C /tmp/maatlog-phase4-session1.riZ8wx/repo fetch origin

標準出力::

   (出力なし)

標準エラー出力::

   (出力なし)

**コマンド 3** （UTC 2026-08-12T10:13:20Z、終了コード 0）

実行コマンド::

   git -C /tmp/maatlog-phase4-session1.riZ8wx/repo checkout --detach origin/main

標準出力::

   (出力なし)

標準エラー出力::

   Previous HEAD position was 9d4ee1e chore: devenv の gitlink を origin/main へバンプする (#11)
   HEAD is now at c185eba feat: promote private devenv config to parent repository root (#13)

**コマンド 4** （UTC 2026-08-12T10:13:20Z）

実行コマンド::

   git -C /tmp/maatlog-phase4-session1.riZ8wx/repo rev-parse HEAD

標準出力::

   c185eba55dcad08766e3ac3d4c4ae2b6bb148c20

結果は ``c185eba55dcad08766e3ac3d4c4ae2b6bb148c20`` であり、要求される ``ad7989adf6a2389d3078517e30a67710bba55122`` と一致しない。この時点で precondition 不成立と判断し、以降のコマンド（``git submodule update --init public``、``./scripts/ci/verify.sh full`` などの本編 6 コマンドセットおよび Step 5 参照ゲート）はこの誤ったコミットに対して実行しなかった。

根本原因分析（raw/partB-precondition-analysis.txt 全文）::

   Part B precondition failure — root cause analysis
   ====================================================

   Command sequence run verbatim per brief:
     session="$(mktemp -d /tmp/maatlog-phase4-session1.XXXXXX)"
     git clone --no-recurse-submodules /workspaces/maatlog "$session/repo"
     git -C "$session/repo" fetch origin
     git -C "$session/repo" checkout --detach origin/main
     git -C "$session/repo" submodule update --init public   <-- NOT reached, see below

   Result: git -C "$session/repo" rev-parse HEAD = c185eba55dcad08766e3ac3d4c4ae2b6bb148c20
   Expected (per brief): ad7989adf6a2389d3078517e30a67710bba55122
   MISMATCH.

   Root cause:
   - /workspaces/maatlog has HEAD detached at 9d4ee1e (confirmed: `git status` ->
     "HEAD detached at 9d4ee1e").
   - /workspaces/maatlog also has a local branch ref refs/heads/main pointing at
     c185eba55dcad08766e3ac3d4c4ae2b6bb148c20 (PR #13, "feat: promote private devenv
     config to parent repository root"), which is STALE relative to the true upstream
     origin/main.
   - /workspaces/maatlog's OWN remote-tracking ref refs/remotes/origin/main correctly
     points at ad7989adf6a2389d3078517e30a67710bba55122 (confirmed via
     `git ls-remote /workspaces/maatlog`, which advertised both
     refs/heads/main=c185eba... and refs/remotes/origin/main=ad7989a...).
   - `git clone /workspaces/maatlog "$session/repo"` uses the default clone refspec
     (+refs/heads/*:refs/remotes/origin/*), which only pulls refs/heads/* from the
     source. It does NOT pull the source's own refs/remotes/origin/* refs. So the new
     clone's "origin/main" is seeded from the source's refs/heads/main (c185eba), not
     from the source's refs/remotes/origin/main (ad7989a).
   - `git -C "$session/repo" fetch origin` re-fetches the same refspec from the same
     local path (origin remote URL = /workspaces/maatlog), so it re-fetches
     refs/heads/main = c185eba again. No change.
   - `git -C "$session/repo" checkout --detach origin/main` therefore lands on
     c185eba, not ad7989a.

   Confirms the ad7989a object IS present and reachable in /workspaces/maatlog's local
   object store already (this is not a network/auth problem):
     `git -C /workspaces/maatlog cat-file -t ad7989adf6a2389d3078517e30a67710bba55122`
     -> "commit"

   Content check at the wrong commit (c185eba) confirms this is not cosmetically close
   to ad7989a — it predates the Phase 3 PR entirely:
     - tools/public_sync/ does not exist (only tools/devenv_migration/ exists)
     - .gitmodules declares only the "devenv" submodule; no "public" submodule entry
       exists yet, so `git submodule update --init public` would fail
     - scripts/ci/verify.sh does not exist (no scripts/ci/ directory at all)

   Conclusion: Part B's stated precondition ("must be ad7989a...") is NOT satisfiable
   by running the brief's clone/fetch/checkout sequence verbatim against
   /workspaces/maatlog as it currently stands, because /workspaces/maatlog's local
   refs/heads/main branch was never advanced past PR #13 even though its own
   origin/main remote-tracking ref (and the underlying commit object) correctly
   reflects ad7989a. This is an environment/instruction defect discovered by
   execution, not a network or auth failure. No command was modified or retried to
   route around it; Part B's main command set and Part C (which depends on this same
   $session/repo) were not executed against this mismatched checkout.

診断コマンド ``git ls-remote /workspaces/maatlog`` （UTC 2026-08-12T10:15:34Z、終了コード 0）:

標準出力::

   9d4ee1e690d82b2278aae0295bc0baa2e388d681	HEAD
   c185eba55dcad08766e3ac3d4c4ae2b6bb148c20	refs/heads/main
   db4c93814f17321d1ebab2386d1a415a34fcc8f0	refs/pr-review/12
   c7483bea96dcf4d1f09bdb94b13896419fc95b1c	refs/pr-review/13
   dac41499208c17a1ac8e34dff87306e53537f1ca	refs/pr-review/14
   f4f47d377f2ae5ed682e0d9d92c248f06488d711	refs/pr-review/15
   ad7989adf6a2389d3078517e30a67710bba55122	refs/remotes/origin/HEAD
   ad7989adf6a2389d3078517e30a67710bba55122	refs/remotes/origin/main

診断コマンド ``git -C /workspaces/maatlog cat-file -t ad7989adf6a2389d3078517e30a67710bba55122`` （UTC 2026-08-12T10:15:34Z、終了コード 0）:

標準出力::

   commit

コミット ``c185eba`` におけるコンテンツ確認（UTC 2026-08-12T10:15:34Z、終了コード 0）:

標準出力::

   === session/repo top level (HEAD=c185eba) ===
   total 168
   drwxr-xr-x 15 vscode vscode  4096 Aug 12 19:13 .
   drwx------  3 vscode vscode  4096 Aug 12 19:12 ..
   drwxr-xr-x  3 vscode vscode  4096 Aug 12 19:13 .agents
   drwxr-xr-x  4 vscode vscode  4096 Aug 12 19:13 .claude
   drwxr-xr-x  2 vscode vscode  4096 Aug 12 19:13 .codex
   drwxr-xr-x  3 vscode vscode  4096 Aug 12 19:13 .devcontainer
   drwxr-xr-x  7 vscode vscode  4096 Aug 12 19:13 .git
   drwxr-xr-x  3 vscode vscode  4096 Aug 12 19:12 .github
   -rw-r--r--  1 vscode vscode  2363 Aug 12 19:13 .gitignore
   -rw-r--r--  1 vscode vscode   118 Aug 12 19:12 .gitmodules
   -rw-r--r--  1 vscode vscode   391 Aug 12 19:13 .mcp.json
   drwxr-xr-x  3 vscode vscode  4096 Aug 12 19:12 .superpowers
   -rw-r--r--  1 vscode vscode  3921 Aug 12 19:13 CLAUDE.md
   -rw-r--r--  1 vscode vscode  1064 Aug 12 19:13 LICENSE
   -rw-r--r--  1 vscode vscode  4899 Aug 12 19:12 README.ja.rst
   -rw-r--r--  1 vscode vscode  4049 Aug 12 19:12 README.rst
   drwxr-xr-x  2 vscode vscode  4096 Aug 12 19:12 devenv
   drwxr-xr-x  2 vscode vscode  4096 Aug 12 19:12 docs
   drwxr-xr-x  3 vscode vscode  4096 Aug 12 19:13 docs_draft
   -rw-r--r--  1 vscode vscode   263 Aug 12 19:13 opencode.json
   -rw-r--r--  1 vscode vscode  1221 Aug 12 19:13 pyproject.toml
   drwxr-xr-x  3 vscode vscode  4096 Aug 12 19:12 src
   drwxr-xr-x  6 vscode vscode  4096 Aug 12 19:12 tests
   drwxr-xr-x  3 vscode vscode  4096 Aug 12 19:13 tools
   -rw-r--r--  1 vscode vscode 65579 Aug 12 19:13 uv.lock
   === tools/ ===
   devenv_migration
   === .gitmodules ===
   [submodule "devenv"]
   	path = devenv
   	url = https://github.com/usaturn/maatlog-devenv.git
   	branch = main
   	ignore = all
   === scripts/ci existence ===
   ls: cannot access '/tmp/maatlog-phase4-session1.riZ8wx/repo/scripts/ci/': No such file or directory

Attempt 2（採用エビデンス）
~~~~~~~~~~~~~~~~~~~~~~~~~~~

コーディネータがブリーフの clone 元を実リモート ``https://github.com/usaturn/maatlog-poc.git`` に修正し、新規の使い捨てディレクトリ ``/tmp/maatlog-phase4-session1.t691QS`` で再実行した。 ``rev-parse HEAD`` が ``ad7989adf6a2389d3078517e30a67710bba55122`` と一致することを他コマンド実行前に確認済み。

**コマンド 1** （UTC 2026-08-12T10:18:02Z、終了コード 0）

実行コマンド::

   git clone --no-recurse-submodules https://github.com/usaturn/maatlog-poc.git /tmp/maatlog-phase4-session1.t691QS/repo

標準出力::

   (出力なし)

標準エラー出力::

   Cloning into '/tmp/maatlog-phase4-session1.t691QS/repo'...

**コマンド 2** （UTC 2026-08-12T10:18:07Z、終了コード 0）

実行コマンド::

   git -C /tmp/maatlog-phase4-session1.t691QS/repo checkout --detach origin/main

標準出力::

   (出力なし)

標準エラー出力::

   HEAD is now at ad7989a feat: bootstrap public MaatLog repository and parent superset CI (#15)

**コマンド 3** （UTC 2026-08-12T10:18:07Z）

実行コマンド::

   git -C /tmp/maatlog-phase4-session1.t691QS/repo rev-parse HEAD

標準出力::

   ad7989adf6a2389d3078517e30a67710bba55122

結果は ``ad7989adf6a2389d3078517e30a67710bba55122`` であり、要求される親コミット OID と一致する（precondition 充足を確認したうえで以降のコマンドを実行した）。

**コマンド 4** （UTC 2026-08-12T10:18:12Z、終了コード 0）

実行コマンド::

   git -C /tmp/maatlog-phase4-session1.t691QS/repo submodule update --init public

標準出力::

   Submodule path 'public': checked out '3a4be51b9459f1796ffc322b915174111cbd021f'

標準エラー出力::

   Submodule 'public' (https://github.com/usaturn/maatlog.git) registered for path 'public'
   Cloning into '/tmp/maatlog-phase4-session1.t691QS/repo/public'...

**コマンド 5** （UTC 2026-08-12T10:18:21Z、終了コード 0）

実行コマンド::

   ./scripts/ci/verify.sh full

標準出力::

   ============================= test session starts ==============================
   platform linux -- Python 3.14.4, pytest-9.1.1, pluggy-1.6.0 -- /tmp/maatlog-phase4-session1.t691QS/repo/.venv/bin/python
   cachedir: .pytest_cache
   rootdir: /tmp/maatlog-phase4-session1.t691QS/repo
   configfile: pyproject.toml
   testpaths: tests, tools/public_sync/tests
   collecting ... collected 489 items

   tests/acceptance/test_distribution.py::test_public_interfaces_are_documented PASSED [  0%]
   tests/acceptance/test_distribution.py::test_authoring_documents_myst_yaml_string_quoting PASSED [  0%]
   tests/acceptance/test_distribution.py::test_readme_covers_install_and_quickstart PASSED [  0%]
   tests/acceptance/test_distribution.py::test_wheel_contains_themes_and_package_data PASSED [  0%]
   tests/acceptance/test_distribution.py::test_sdist_exists_alongside_wheel PASSED [  1%]
   tests/acceptance/test_distribution.py::test_distribution_gate_rejects_parent_only_tooling[maatlog-0.1.0/sync/gitleaks.toml] PASSED [  1%]
   tests/acceptance/test_distribution.py::test_distribution_gate_rejects_parent_only_tooling[maatlog-0.1.0/tools/devenv_migration/tests/test_root_contract.py] PASSED [  1%]
   tests/acceptance/test_distribution.py::test_wheel_has_license_and_no_private_paths PASSED [  1%]
   tests/acceptance/test_distribution.py::test_sdist_has_license_and_no_private_paths PASSED [  1%]
   tests/acceptance/test_distribution.py::test_wheel_builds_acceptance_site PASSED [  2%]
   tests/acceptance/test_distribution.py::test_sdist_builds_acceptance_site PASSED [  2%]
   tests/acceptance/test_distribution.py::test_setup_metadata_declares_parallel_write_safe PASSED [  2%]
   tests/acceptance/test_distribution.py::test_extension_and_atom_share_distribution_version PASSED [  2%]
   tests/acceptance/test_mvp.py::test_a01_parser_parity PASSED              [  2%]
   tests/acceptance/test_mvp.py::test_a02_documents_coexist PASSED          [  3%]
   tests/acceptance/test_mvp.py::test_a03_unpublished_posts_are_excluded PASSED [  3%]
   tests/acceptance/test_mvp.py::test_a04_invalid_metadata_is_actionable PASSED [  3%]
   tests/acceptance/test_mvp.py::test_a05_four_taxonomies_are_navigable PASSED [  3%]
   tests/acceptance/test_mvp.py::test_a06_global_and_taxonomy_atom PASSED   [  3%]
   tests/acceptance/test_mvp.py::test_a07_cross_reference_integration PASSED [  4%]
   tests/acceptance/test_mvp.py::test_a08_html_and_dirhtml[html] PASSED     [  4%]
   tests/acceptance/test_mvp.py::test_a08_html_and_dirhtml[dirhtml] PASSED  [  4%]
   tests/acceptance/test_mvp.py::test_a09_default_theme PASSED              [  4%]
   tests/acceptance/test_mvp.py::test_a10_third_party_theme PASSED          [  4%]
   tests/acceptance/test_mvp.py::test_a11_theme_contract_errors PASSED      [  5%]
   tests/acceptance/test_mvp.py::test_a12_non_html_builders[text] PASSED    [  5%]
   tests/acceptance/test_mvp.py::test_a12_non_html_builders[latex] PASSED   [  5%]
   tests/integration/test_archives.py::test_archive_uses_builder_uri[html-blog/tag/sphinx.html-blog/tag/sphinx/page/2.html-sphinx/page/2.html-../../sphinx.html-../../one.html-../../../../two.html] PASSED [  5%]
   tests/integration/test_archives.py::test_archive_uses_builder_uri[dirhtml-blog/tag/sphinx/index.html-blog/tag/sphinx/page/2/index.html-page/2/-../../-../../../one/-../../../../../two/] PASSED [  5%]
   tests/integration/test_archives.py::test_all_posts_archive_paginates[html-blog.html-blog/page/2.html-blog/page/2.html-../../blog.html-blog/page/2.html-card_hrefs_page10-../../three.html] PASSED [  6%]
   tests/integration/test_archives.py::test_all_posts_archive_paginates[dirhtml-blog/index.html-blog/page/2/index.html-page/2/-../../-page/2/-card_hrefs_page11-../../../three/] PASSED [  6%]
   tests/integration/test_archives.py::test_empty_all_posts_archive_is_generated PASSED [  6%]
   tests/integration/test_archives.py::test_archive_root_collision_with_source_doc_fails PASSED [  6%]
   tests/integration/test_archives.py::test_source_page_survives_generated_docname_conflict PASSED [  6%]
   tests/integration/test_atom.py::test_global_and_taxonomy_feeds[html-https://example.com/docs/hello.html] PASSED [  7%]
   tests/integration/test_atom.py::test_global_and_taxonomy_feeds[dirhtml-https://example.com/docs/hello/] PASSED [  7%]
   tests/integration/test_atom.py::test_feed_limit_truncates_entries PASSED [  7%]
   tests/integration/test_atom.py::test_taxonomy_feed_preserves_global_published_order PASSED [  7%]
   tests/integration/test_atom.py::test_disabled_feeds_write_nothing PASSED [  7%]
   tests/integration/test_atom.py::test_empty_global_feed_when_no_published_posts PASSED [  8%]
   tests/integration/test_atom.py::test_parallel_atom_bytes_match_serial PASSED [  8%]
   tests/integration/test_authoring.py::test_rst_and_myst_produce_equal_posts PASSED [  8%]
   tests/integration/test_authoring.py::test_normal_documents_coexist_without_becoming_posts PASSED [  8%]
   tests/integration/test_authoring.py::test_rst_accepts_docinfo_immediately_after_document_title PASSED [  8%]
   tests/integration/test_authoring.py::test_rst_schema_diagnostics_keep_source_and_line[:maatlog-post: true\n:maatlog-slug: valid\n:maatlog-typo: value\n\nTitle\n=====\n-codes0-lines0] PASSED [  9%]
   tests/integration/test_authoring.py::test_rst_schema_diagnostics_keep_source_and_line[:maatlog-slug: orphan\n\nTitle\n=====\n-codes1-lines1] PASSED [  9%]
   tests/integration/test_authoring.py::test_rst_schema_diagnostics_keep_source_and_line[:maatlog-post: true\n\nBody without title.\n-codes2-lines2] PASSED [  9%]
   tests/integration/test_authoring.py::test_myst_sequences_reject_numbers_instead_of_stringifying_them PASSED [  9%]
   tests/integration/test_authoring.py::test_myst_rejects_a_quoted_text_post_marker PASSED [ 10%]
   tests/integration/test_authoring.py::test_myst_uses_final_source_after_later_source_read_listener PASSED [ 10%]
   tests/integration/test_authoring.py::test_myst_quoted_key_diagnostic_uses_parser_key_line PASSED [ 10%]
   tests/integration/test_authoring.py::test_myst_duplicate_key_diagnostic_uses_effective_value_line PASSED [ 10%]
   tests/integration/test_authoring.py::test_descendant_title_does_not_replace_missing_document_title PASSED [ 10%]
   tests/integration/test_authoring.py::test_url_excerpt_and_external_rules[maatlog-canonical-url: /relative-expected_codes0] PASSED [ 11%]
   tests/integration/test_authoring.py::test_url_excerpt_and_external_rules[maatlog-external-url: https://example.com/article-expected_codes1] PASSED [ 11%]
   tests/integration/test_authoring.py::test_url_excerpt_and_external_rules[maatlog-excerpt: '   '-expected_codes2] PASSED [ 11%]
   tests/integration/test_authoring.py::test_build_replaces_existing_domain_entry_by_docname PASSED [ 11%]
   tests/integration/test_builders.py::test_builder_capability[html-full-html] PASSED [ 11%]
   tests/integration/test_builders.py::test_builder_capability[dirhtml-full-html] PASSED [ 12%]
   tests/integration/test_builders.py::test_builder_capability[text-document-only] PASSED [ 12%]
   tests/integration/test_builders.py::test_builder_capability[singlehtml-partial-html] PASSED [ 12%]
   tests/integration/test_builders.py::test_document_only_builds_without_html_feature_failures[text] PASSED [ 12%]
   tests/integration/test_builders.py::test_document_only_builds_without_html_feature_failures[latex] PASSED [ 12%]
   tests/integration/test_builders.py::test_partial_html_warns_once_and_disables_html_features PASSED [ 13%]
   tests/integration/test_builders.py::test_partial_html_warning_sets_status_under_warningiserror PASSED [ 13%]
   tests/integration/test_builders.py::test_full_html_still_emits_archives_and_feeds PASSED [ 13%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[archive-filter-undefined] PASSED [ 13%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[archive-option-invalid] PASSED [ 13%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[bad-baseurl] PASSED [ 14%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[bad-theme] PASSED [ 14%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[config-invalid] PASSED [ 14%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[datetime-invalid] PASSED [ 14%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[datetime-order] PASSED [ 14%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[duplicate] PASSED [ 15%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[external-without-excerpt] PASSED [ 15%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[generated-docname-conflict] PASSED [ 15%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[invalid-image] PASSED [ 15%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[invalid-slug] PASSED [ 15%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[invalid-url] PASSED [ 16%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[metadata-type] PASSED [ 16%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[metadata-value] PASSED [ 16%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[missing-image] PASSED [ 16%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[required-slug] PASSED [ 16%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[source-date-epoch-invalid] PASSED [ 17%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[taxonomy-id-invalid] PASSED [ 17%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[theme-base-not-inherited] PASSED [ 17%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[theme-block-missing] PASSED [ 17%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[theme-manifest-missing] PASSED [ 17%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[theme-template-missing] PASSED [ 18%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[undefined-tag] PASSED [ 18%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[unknown-key] PASSED [ 18%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[without-post] PASSED [ 18%]
   tests/integration/test_diagnostics.py::test_unit_fatal_raise_satisfies_format_diagnostic_contract[maatlog.domain.merge-conflict-docname-merge] PASSED [ 19%]
   tests/integration/test_diagnostics.py::test_unit_fatal_raise_satisfies_format_diagnostic_contract[maatlog.theme.manifest-invalid-api-manifest] PASSED [ 19%]
   tests/integration/test_diagnostics.py::test_unit_fatal_raise_satisfies_format_diagnostic_contract[maatlog.theme.stylesheet-missing-stylesheet-stylesheet] PASSED [ 19%]
   tests/integration/test_diagnostics.py::test_unit_fatal_raise_satisfies_format_diagnostic_contract[maatlog.archive.output-unsafe-path-archive-unsafe] PASSED [ 19%]
   tests/integration/test_diagnostics.py::test_unit_fatal_raise_satisfies_format_diagnostic_contract[maatlog.feed.output-unsafe-path-feed-unsafe] PASSED [ 19%]
   tests/integration/test_diagnostics.py::test_unit_fatal_raise_satisfies_format_diagnostic_contract[maatlog.feed.xml-invalid-path-feed-xml] PASSED [ 20%]
   tests/integration/test_diagnostics.py::test_unit_fatal_raise_satisfies_format_diagnostic_contract[maatlog.feed.render-failed-feeds-feed-render] PASSED [ 20%]
   tests/integration/test_diagnostics.py::test_fatal_code_inventory_is_covered PASSED [ 20%]
   tests/integration/test_diagnostics.py::test_fatal_inventory_covers_production_codes PASSED [ 20%]
   tests/integration/test_diagnostics.py::test_multi_error_order_is_deterministic PASSED [ 20%]
   tests/integration/test_diagnostics.py::test_userinfo_is_redacted_in_url_diagnostic PASSED [ 21%]
   tests/integration/test_diagnostics.py::test_userinfo_is_redacted_for_invalid_baseurl PASSED [ 21%]
   tests/integration/test_diagnostics.py::test_long_diagnostic_value_is_truncated_in_format PASSED [ 21%]
   tests/integration/test_diagnostics.py::test_fatal_failure_does_not_require_warning_as_error PASSED [ 21%]
   tests/integration/test_diagnostics.py::test_valid_project_builds_clean PASSED [ 21%]
   tests/integration/test_domain.py::test_domain_published_posts_returns_rebuilt_snapshot PASSED [ 22%]
   tests/integration/test_domain.py::test_domain_index_matches_direct_build PASSED [ 22%]
   tests/integration/test_domain.py::test_rebuild_index_includes_all_slugs_including_drafts PASSED [ 22%]
   tests/integration/test_domain.py::test_clear_doc_removes_post_before_reindex PASSED [ 22%]
   tests/integration/test_domain.py::test_purge_removes_post_before_reindex PASSED [ 22%]
   tests/integration/test_domain.py::test_merge_rejects_different_values_for_same_docname PASSED [ 23%]
   tests/integration/test_domain.py::test_merge_identical_values_is_idempotent PASSED [ 23%]
   tests/integration/test_domain.py::test_merge_imports_worker_only_docnames PASSED [ 23%]
   tests/integration/test_domain.py::test_finalize_builds_published_snapshot PASSED [ 23%]
   tests/integration/test_domain.py::test_note_post_and_clear_doc_invalidate_stored_index PASSED [ 23%]
   tests/integration/test_domain.py::test_finalize_recomputes_publication_status_with_build_time PASSED [ 24%]
   tests/integration/test_domain.py::test_finalize_rejects_generated_docname_conflict PASSED [ 24%]
   tests/integration/test_domain.py::test_finalize_runs_during_sphinx_build PASSED [ 24%]
   tests/integration/test_html_metadata.py::test_internal_post_head PASSED  [ 24%]
   tests/integration/test_html_metadata.py::test_external_post_only_renders_summary PASSED [ 24%]
   tests/integration/test_html_metadata.py::test_explicit_canonical_url PASSED [ 25%]
   tests/integration/test_html_metadata.py::test_feeds_disabled_omits_atom_discovery PASSED [ 25%]
   tests/integration/test_html_metadata.py::test_missing_baseurl_fails_when_feeds_enabled PASSED [ 25%]
   tests/integration/test_html_metadata.py::test_archive_head_includes_site_feed PASSED [ 25%]
   tests/integration/test_html_metadata.py::test_feed_bodies_are_complete_on_unchanged_incremental_rebuild PASSED [ 25%]
   tests/integration/test_html_metadata.py::test_missing_internal_body_record_is_fatal PASSED [ 26%]
   tests/integration/test_images.py::test_image_is_validated_and_registered PASSED [ 26%]
   tests/integration/test_images.py::test_representative_image_enters_sphinx_pipeline PASSED [ 26%]
   tests/integration/test_images.py::test_invalid_image_fails[missing.png-maatlog.image.missing] PASSED [ 26%]
   tests/integration/test_images.py::test_invalid_image_fails[https://example.com/cover.png-maatlog.image.invalid] PASSED [ 26%]
   tests/integration/test_images.py::test_invalid_image_fails[https://[-maatlog.image.invalid] PASSED [ 27%]
   tests/integration/test_images.py::test_invalid_image_fails[bad%00.png-maatlog.image.invalid] PASSED [ 27%]
   tests/integration/test_images.py::test_invalid_image_fails[images/cover.png?size=large-maatlog.image.invalid] PASSED [ 27%]
   tests/integration/test_images.py::test_invalid_image_fails[images/cover.png#hero-maatlog.image.invalid] PASSED [ 27%]
   tests/integration/test_images.py::test_invalid_image_fails[/absolute.png-maatlog.image.invalid] PASSED [ 28%]
   tests/integration/test_images.py::test_invalid_image_fails[../../outside.png-maatlog.image.invalid] PASSED [ 28%]
   tests/integration/test_images.py::test_invalid_image_fails[images-maatlog.image.missing] PASSED [ 28%]
   tests/integration/test_images.py::test_image_symlink_cannot_escape_source_root PASSED [ 28%]
   tests/integration/test_images.py::test_internal_image_symlink_is_rejected[file] PASSED [ 28%]
   tests/integration/test_images.py::test_internal_image_symlink_is_rejected[directory] PASSED [ 29%]
   tests/integration/test_images.py::test_unpublished_representative_image_is_copied_in_parallel[1] PASSED [ 29%]
   tests/integration/test_images.py::test_unpublished_representative_image_is_copied_in_parallel[4] PASSED [ 29%]
   tests/integration/test_images.py::test_official_post_cards_render_decorative_image PASSED [ 29%]
   tests/integration/test_incremental.py::test_incremental_delete_matches_clean_build PASSED [ 29%]
   tests/integration/test_incremental.py::test_incremental_change_matches_clean_build PASSED [ 30%]
   tests/integration/test_incremental.py::test_incremental_add_matches_clean_build PASSED [ 30%]
   tests/integration/test_incremental.py::test_publication_status_recomputed_at_finalize_without_source_change PASSED [ 30%]
   tests/integration/test_parallel.py::test_parallel_read_matches_serial PASSED [ 30%]
   tests/integration/test_parallel.py::test_parallel_read_matches_serial_j2 PASSED [ 30%]
   tests/integration/test_parallel.py::test_parallel_duplicate_slug_fails PASSED [ 31%]
   tests/integration/test_parallel.py::test_parallel_archive_cards_match_serial PASSED [ 31%]
   tests/integration/test_post_list.py::test_post_list_filters_and_limits PASSED [ 31%]
   tests/integration/test_post_list.py::test_post_list_empty_renders_empty_component PASSED [ 31%]
   tests/integration/test_post_list.py::test_post_list_non_html_bullet_list PASSED [ 31%]
   tests/integration/test_post_list.py::test_post_list_non_html_internal_titles_are_references PASSED [ 32%]
   tests/integration/test_post_list.py::test_post_list_unknown_option_fails PASSED [ 32%]
   tests/integration/test_post_list.py::test_post_list_invalid_options[:tags:\n-maatlog.archive.option-invalid-tags] PASSED [ 32%]
   tests/integration/test_post_list.py::test_post_list_invalid_options[:tags: Not_Valid\n-maatlog.archive.option-invalid-tags] PASSED [ 32%]
   tests/integration/test_post_list.py::test_post_list_invalid_options[:month: 2026-13\n-maatlog.archive.option-invalid-month] PASSED [ 32%]
   tests/integration/test_post_list.py::test_post_list_invalid_options[:limit: 0\n-maatlog.archive.option-invalid-limit] PASSED [ 33%]
   tests/integration/test_post_list.py::test_post_list_invalid_options[:limit: no\n-maatlog.archive.option-invalid-limit] PASSED [ 33%]
   tests/integration/test_post_list.py::test_post_list_undefined_allowlist_id PASSED [ 33%]
   tests/integration/test_post_list.py::test_post_list_undefined_category_message_uses_singular PASSED [ 33%]
   tests/integration/test_post_list.py::test_post_page_has_neighbors_and_sidebar PASSED [ 33%]
   tests/integration/test_post_list.py::test_archive_sidebar_has_taxonomies PASSED [ 34%]
   tests/integration/test_references.py::test_archive_docname_matches_plan04_scheme PASSED [ 34%]
   tests/integration/test_references.py::test_post_and_taxonomy_roles_resolve PASSED [ 34%]
   tests/integration/test_references.py::test_non_html_taxonomy_role_becomes_label PASSED [ 34%]
   tests/integration/test_references.py::test_unpublished_post_resolves_but_stays_out_of_inventory PASSED [ 34%]
   tests/integration/test_references.py::test_python_domain_interop PASSED  [ 35%]
   tests/integration/test_references.py::test_get_objects_covers_five_types PASSED [ 35%]
   tests/integration/test_references.py::test_missing_reference_returns_none PASSED [ 35%]
   tests/integration/test_stale_outputs.py::test_stale_owned_page_is_removed_after_success PASSED [ 35%]
   tests/integration/test_stale_outputs.py::test_unowned_file_is_never_removed PASSED [ 35%]
   tests/integration/test_stale_outputs.py::test_safe_owned_path_rejects_absolute_and_parent PASSED [ 36%]
   tests/integration/test_stale_outputs.py::test_safe_owned_path_rejects_symlink PASSED [ 36%]
   tests/integration/test_stale_outputs.py::test_commit_rejects_intermediate_directory_symlink[False] PASSED [ 36%]
   tests/integration/test_stale_outputs.py::test_commit_rejects_intermediate_directory_symlink[True] PASSED [ 36%]
   tests/integration/test_stale_outputs.py::test_commit_does_not_remove_unowned_or_outside PASSED [ 37%]
   tests/integration/test_stale_outputs.py::test_stale_owned_feed_is_removed_after_success PASSED [ 37%]
   tests/integration/test_stale_outputs.py::test_disabling_feeds_removes_previous_owned_feeds PASSED [ 37%]
   tests/integration/test_stale_outputs.py::test_feed_cleanup_never_removes_page_outputs PASSED [ 37%]
   tests/integration/test_themes.py::test_base_theme_contract PASSED        [ 37%]
   tests/integration/test_themes.py::test_base_theme_external_post_shows_excerpt_not_body PASSED [ 38%]
   tests/integration/test_themes.py::test_validate_selected_theme_accepts_maatlog_base PASSED [ 38%]
   tests/integration/test_themes.py::test_base_theme_package_data_on_disk PASSED [ 38%]
   tests/integration/test_themes.py::test_default_theme_is_usable_without_options PASSED [ 38%]
   tests/integration/test_themes.py::test_default_theme_package_data_on_disk PASSED [ 38%]
   tests/integration/test_themes.py::test_inherits_base_third_party_theme_is_accepted PASSED [ 39%]
   tests/integration/test_themes.py::test_standalone_third_party_theme_is_accepted PASSED [ 39%]
   tests/integration/test_themes.py::test_invalid_third_party_theme_fails[missing-manifest-maatlog.theme.manifest-missing] PASSED [ 39%]
   tests/integration/test_themes.py::test_invalid_third_party_theme_fails[incompatible-maatlog.theme.api-incompatible] PASSED [ 39%]
   tests/integration/test_themes.py::test_invalid_third_party_theme_fails[missing-block-maatlog.theme.block-missing] PASSED [ 39%]
   tests/integration/test_themes.py::test_invalid_third_party_theme_fails[base-not-inherited-maatlog.theme.base-not-inherited] PASSED [ 40%]
   tests/integration/test_themes.py::test_invalid_third_party_theme_fails[missing-templates-maatlog.theme.template-missing] PASSED [ 40%]
   tests/test_extension.py::test_setup_registers_domain_and_myst PASSED     [ 40%]
   tests/test_extension.py::test_setup_registers_config_values_and_validation_handler PASSED [ 40%]
   tests/test_extension.py::test_initialize_build_time_keeps_one_build_local_value PASSED [ 40%]
   tests/test_extension.py::test_inject_sets_empty_maatlog_when_missing_for_non_post PASSED [ 41%]
   tests/test_extension.py::test_inject_preserves_preseeded_maatlog_archive_context_for_non_post PASSED [ 41%]
   tests/unit/test_archives.py::test_archive_docnames PASSED                [ 41%]
   tests/unit/test_archives.py::test_filters_or_within_axis_and_across_axes PASSED [ 41%]
   tests/unit/test_archives.py::test_filter_empty_means_no_constraint PASSED [ 41%]
   tests/unit/test_archives.py::test_filter_month_exact_uses_timezone PASSED [ 42%]
   tests/unit/test_archives.py::test_page_one_has_no_alias PASSED           [ 42%]
   tests/unit/test_archives.py::test_paginate_empty_yields_single_empty_page PASSED [ 42%]
   tests/unit/test_archives.py::test_project_archives_all_posts_even_when_empty PASSED [ 42%]
   tests/unit/test_archives.py::test_project_archives_skips_empty_taxonomy_and_paginates PASSED [ 42%]
   tests/unit/test_archives.py::test_project_archives_uses_configured_labels PASSED [ 43%]
   tests/unit/test_archives.py::test_check_generated_docnames_rejects_source_collision PASSED [ 43%]
   tests/unit/test_archives.py::test_check_generated_docnames_rejects_internal_duplicates PASSED [ 43%]
   tests/unit/test_archives.py::test_check_generated_docnames_accepts_unused_names PASSED [ 43%]
   tests/unit/test_clock.py::test_source_date_epoch_is_preferred_without_reading_system_clock PASSED [ 43%]
   tests/unit/test_clock.py::test_system_clock_is_read_once_when_source_date_epoch_is_absent PASSED [ 44%]
   tests/unit/test_clock.py::test_invalid_source_date_epoch_uses_dedicated_diagnostic_code PASSED [ 44%]
   tests/unit/test_config.py::test_config_defaults PASSED                   [ 44%]
   tests/unit/test_config.py::test_invalid_values_are_aggregated PASSED     [ 44%]
   tests/unit/test_config.py::test_feed_taxonomies_are_stably_deduplicated PASSED [ 44%]
   tests/unit/test_config.py::test_taxonomy_mapping_invalid_keys_and_labels_are_aggregated PASSED [ 45%]
   tests/unit/test_config.py::test_archive_docname_rejects_empty_path_segments PASSED [ 45%]
   tests/unit/test_config.py::test_config_copies_taxonomy_mappings_to_immutable_mappings PASSED [ 45%]
   tests/unit/test_config.py::test_config_is_a_frozen_pydantic_model PASSED [ 45%]
   tests/unit/test_config.py::test_config_forbids_extra_fields PASSED       [ 46%]
   tests/unit/test_errors.py::test_build_error_sorts_diagnostics_by_source_line_and_code PASSED [ 46%]
   tests/unit/test_errors.py::test_diagnostic_is_a_frozen_pydantic_model PASSED [ 46%]
   tests/unit/test_errors.py::test_diagnostic_forbids_extra_fields PASSED   [ 46%]
   tests/unit/test_errors.py::test_format_location_includes_line_when_present PASSED [ 46%]
   tests/unit/test_errors.py::test_format_diagnostic_contract_with_all_fields PASSED [ 47%]
   tests/unit/test_errors.py::test_format_diagnostic_omits_absent_optional_parts PASSED [ 47%]
   tests/unit/test_errors.py::test_safe_value_redacts_userinfo_and_truncates PASSED [ 47%]
   tests/unit/test_errors.py::test_redact_userinfo_in_text_preserves_urls_without_credentials PASSED [ 47%]
   tests/unit/test_errors.py::test_build_error_message_uses_format_diagnostic PASSED [ 47%]
   tests/unit/test_feeds.py::test_serialize_has_xml_declaration_and_atom_namespace PASSED [ 48%]
   tests/unit/test_feeds.py::test_feed_metadata_elements PASSED             [ 48%]
   tests/unit/test_feeds.py::test_empty_feed_updated_uses_build_time PASSED [ 48%]
   tests/unit/test_feeds.py::test_feed_updated_is_newest_entry_published PASSED [ 48%]
   tests/unit/test_feeds.py::test_feed_limit_truncates_published_sequence PASSED [ 48%]
   tests/unit/test_feeds.py::test_external_entry_uses_excerpt_not_source_body PASSED [ 49%]
   tests/unit/test_feeds.py::test_internal_entry_uses_body_and_absolutizes_urls PASSED [ 49%]
   tests/unit/test_feeds.py::test_entry_authors_use_display_names PASSED    [ 49%]
   tests/unit/test_feeds.py::test_entry_without_authors_omits_author_elements PASSED [ 49%]
   tests/unit/test_feeds.py::test_canonical_url_is_entry_id PASSED          [ 49%]
   tests/unit/test_feeds.py::test_datetime_keeps_offset_and_optional_microseconds PASSED [ 50%]
   tests/unit/test_feeds.py::test_atom_is_byte_deterministic PASSED         [ 50%]
   tests/unit/test_feeds.py::test_feed_title_and_author_helpers PASSED      [ 50%]
   tests/unit/test_feeds.py::test_content_html_is_xml_escaped_once PASSED   [ 50%]
   tests/unit/test_feeds.py::test_external_excerpt_special_chars_not_double_escaped PASSED [ 50%]
   tests/unit/test_metadata.py::test_internal_adapter_values_are_frozen_pydantic_models PASSED [ 51%]
   tests/unit/test_metadata.py::test_extract_post_normalizes_and_stably_deduplicates_rst_lists PASSED [ 51%]
   tests/unit/test_metadata.py::test_extract_post_rejects_ids_absent_from_configured_taxonomy PASSED [ 51%]
   tests/unit/test_model.py::test_publication_status[None-None-draft] PASSED [ 51%]
   tests/unit/test_model.py::test_publication_status[2026-08-02T00:00:00Z-None-scheduled] PASSED [ 51%]
   tests/unit/test_model.py::test_publication_status[2026-08-01T00:00:00Z-None-published] PASSED [ 52%]
   tests/unit/test_model.py::test_publication_status[2026-07-01T00:00:00Z-2026-08-01T00:00:00Z-expired] PASSED [ 52%]
   tests/unit/test_model.py::test_optional_datetime_keeps_none PASSED       [ 52%]
   tests/unit/test_model.py::test_parse_datetime_exposes_the_datetime_parser_contract PASSED [ 52%]
   tests/unit/test_model.py::test_optional_datetime_keeps_explicit_offset PASSED [ 52%]
   tests/unit/test_model.py::test_optional_datetime_assigns_configured_timezone_to_naive_input PASSED [ 53%]
   tests/unit/test_model.py::test_optional_datetime_rejects_ambiguous_and_nonexistent_local_times[2026-10-25T02:30:00] PASSED [ 53%]
   tests/unit/test_model.py::test_optional_datetime_rejects_ambiguous_and_nonexistent_local_times[2026-03-29T02:30:00] PASSED [ 53%]
   tests/unit/test_model.py::test_publication_status_rejects_expiry_without_publication PASSED [ 53%]
   tests/unit/test_model.py::test_publication_status_rejects_expiry_at_or_before_publication PASSED [ 53%]
   tests/unit/test_model.py::test_post_is_a_frozen_pydantic_authoring_record PASSED [ 54%]
   tests/unit/test_model.py::test_post_forbids_extra_fields PASSED          [ 54%]
   tests/unit/test_model.py::test_post_rejects_naive_stored_datetimes[published_at] PASSED [ 54%]
   tests/unit/test_model.py::test_post_rejects_naive_stored_datetimes[expires_at] PASSED [ 54%]
   tests/unit/test_navigation.py::test_neighbors_skip_unpublished PASSED    [ 55%]
   tests/unit/test_navigation.py::test_neighbors_boundaries PASSED          [ 55%]
   tests/unit/test_navigation.py::test_neighbors_unknown_slug PASSED        [ 55%]
   tests/unit/test_navigation.py::test_neighbors_stable_for_same_timestamp PASSED [ 55%]
   tests/unit/test_navigation.py::test_taxonomy_navigation_sorts_labels_and_months_desc PASSED [ 55%]
   tests/unit/test_taxonomy.py::test_domain_index_is_stable_and_uses_site_timezone PASSED [ 56%]
   tests/unit/test_taxonomy.py::test_domain_index_ignores_input_mapping_order PASSED [ 56%]
   tests/unit/test_taxonomy.py::test_duplicate_slug_reports_all_locations PASSED [ 56%]
   tests/unit/test_taxonomy.py::test_published_snapshot_excludes_non_published PASSED [ 56%]
   tests/unit/test_taxonomy.py::test_auto_register_uses_id_as_label_for_open_taxonomies PASSED [ 56%]
   tests/unit/test_taxonomy.py::test_allowlist_uses_configured_labels_and_only_used_ids PASSED [ 57%]
   tests/unit/test_taxonomy.py::test_allowlist_rejects_undefined_taxonomy_ids PASSED [ 57%]
   tests/unit/test_taxonomy.py::test_month_axis_uses_site_timezone_boundary PASSED [ 57%]
   tests/unit/test_taxonomy.py::test_published_sort_key_orders_newest_then_slug_then_docname PASSED [ 57%]
   tests/unit/test_taxonomy.py::test_domain_index_is_frozen_pydantic_model PASSED [ 57%]
   tests/unit/test_theme_api.py::test_invalid_manifest[manifest0-maatlog.theme.manifest-invalid] PASSED [ 58%]
   tests/unit/test_theme_api.py::test_invalid_manifest[manifest1-maatlog.theme.api-incompatible] PASSED [ 58%]
   tests/unit/test_theme_api.py::test_invalid_manifest[manifest2-maatlog.theme.api-incompatible] PASSED [ 58%]
   tests/unit/test_theme_api.py::test_invalid_manifest[manifest3-maatlog.theme.manifest-invalid] PASSED [ 58%]
   tests/unit/test_theme_api.py::test_manifest_invalid_diagnostic_includes_theme_chain_and_core PASSED [ 58%]
   tests/unit/test_theme_api.py::test_api_incompatible_diagnostic_includes_theme_chain_core_and_theme_api PASSED [ 59%]
   tests/unit/test_theme_api.py::test_valid_manifest_inherits_base PASSED   [ 59%]
   tests/unit/test_theme_api.py::test_valid_manifest_standalone PASSED      [ 59%]
   tests/unit/test_theme_api.py::test_core_is_compatible_with_equal_or_lower_minor PASSED [ 59%]
   tests/unit/test_theme_api.py::test_load_maatlog_section_reads_toml PASSED [ 59%]
   tests/unit/test_theme_api.py::test_load_maatlog_section_requires_table PASSED [ 60%]
   tests/unit/test_theme_api.py::test_validate_selected_theme_hard_fails_missing_manifest PASSED [ 60%]
   tests/unit/test_theme_api.py::test_theme_models_are_frozen_pydantic PASSED [ 60%]
   tests/unit/test_theme_api.py::test_required_contract_constants PASSED    [ 60%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[] PASSED              [ 60%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[/docs] PASSED         [ 61%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[ftp://example.com] PASSED [ 61%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[https://u:p@example.com] PASSED [ 61%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[https://example.com/#x] PASSED [ 61%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[https://example.com/?q=1] PASSED [ 61%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[https://example.com#frag] PASSED [ 62%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[not-a-url] PASSED     [ 62%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[http://] PASSED       [ 62%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[None] PASSED          [ 62%]
   tests/unit/test_urls.py::test_invalid_baseurl_redacts_userinfo_in_diagnostic PASSED [ 62%]
   tests/unit/test_urls.py::test_invalid_baseurl_redacts_userinfo_with_invalid_port PASSED [ 63%]
   tests/unit/test_urls.py::test_validate_baseurl_normalizes_trailing_slash[https://example.com-https://example.com/] PASSED [ 63%]
   tests/unit/test_urls.py::test_validate_baseurl_normalizes_trailing_slash[https://example.com/-https://example.com/] PASSED [ 63%]
   tests/unit/test_urls.py::test_validate_baseurl_normalizes_trailing_slash[https://example.com/docs-https://example.com/docs/] PASSED [ 63%]
   tests/unit/test_urls.py::test_validate_baseurl_normalizes_trailing_slash[https://example.com/docs/-https://example.com/docs/] PASSED [ 64%]
   tests/unit/test_urls.py::test_validate_baseurl_normalizes_trailing_slash[http://example.com:8080/blog-http://example.com:8080/blog/] PASSED [ 64%]
   tests/unit/test_urls.py::test_post_url_roles PASSED                      [ 64%]
   tests/unit/test_urls.py::test_post_url_roles_prefer_explicit_canonical PASSED [ 64%]
   tests/unit/test_urls.py::test_absolute_page_url_joins_with_urllib_not_os_path PASSED [ 64%]
   tests/unit/test_urls.py::test_absolute_page_url_accepts_base_without_trailing_slash PASSED [ 65%]
   tests/unit/test_urls.py::test_absolutize_url_roles[#section-https://example.com/blog/post/-https://example.com/blog/post/#section] PASSED [ 65%]
   tests/unit/test_urls.py::test_absolutize_url_roles[images/cover.png-https://example.com/blog/post/-https://example.com/blog/post/images/cover.png] PASSED [ 65%]
   tests/unit/test_urls.py::test_absolutize_url_roles[../other.html-https://example.com/blog/post/-https://example.com/blog/other.html] PASSED [ 65%]
   tests/unit/test_urls.py::test_absolutize_url_roles[https://cdn.example/a.png-https://example.com/blog/post/-https://cdn.example/a.png] PASSED [ 65%]
   tests/unit/test_urls.py::test_absolutize_url_roles[mailto:author@example.com-https://example.com/blog/post/-mailto:author@example.com] PASSED [ 66%]
   tests/unit/test_urls.py::test_absolutize_url_roles[tel:+1-555-0100-https://example.com/blog/post/-tel:+1-555-0100] PASSED [ 66%]
   tests/unit/test_urls.py::test_absolutize_url_roles[data:text/plain;base64,SGVsbG8=-https://example.com/blog/post/-data:text/plain;base64,SGVsbG8=] PASSED [ 66%]
   tests/unit/test_urls.py::test_absolutize_fragment_urls_rewrites_href_and_src_only PASSED [ 66%]
   tests/unit/test_urls.py::test_absolutize_fragment_urls_preserves_text_and_comments PASSED [ 66%]
   tests/unit/test_urls.py::test_redact_url_strips_userinfo PASSED          [ 67%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_accepts_existing_regular_file PASSED [ 67%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[missing.png-maatlog.image.missing] PASSED [ 67%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[https://example.com/cover.png-maatlog.image.invalid] PASSED [ 67%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[https://[-maatlog.image.invalid] PASSED [ 67%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[bad%00.png-maatlog.image.invalid] PASSED [ 68%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[images/cover.png?size=large-maatlog.image.invalid] PASSED [ 68%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[images/cover.png#hero-maatlog.image.invalid] PASSED [ 68%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[/absolute.png-maatlog.image.invalid] PASSED [ 68%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[../../outside.png-maatlog.image.invalid] PASSED [ 68%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[images-maatlog.image.missing] PASSED [ 69%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[-maatlog.image.invalid] PASSED [ 69%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_escape_symlink PASSED [ 69%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_internal_symlinks[file] PASSED [ 69%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_internal_symlinks[directory] PASSED [ 69%]
   tests/unit/test_views.py::test_empty_context_has_all_public_keys PASSED  [ 70%]
   tests/unit/test_views.py::test_empty_context_defaults PASSED             [ 70%]
   tests/unit/test_views.py::test_external_post_does_not_expose_body_html PASSED [ 70%]
   tests/unit/test_views.py::test_internal_post_keeps_body_html PASSED      [ 70%]
   tests/unit/test_views.py::test_build_post_context_sets_page_kind PASSED  [ 70%]
   tests/unit/test_views.py::test_as_template_mapping_preserves_public_key_order PASSED [ 71%]
   tools/public_sync/tests/test_ack.py::test_ack_stages_only_the_new_public_gitlink PASSED [ 71%]
   tools/public_sync/tests/test_ack.py::test_ack_when_parent_shared_matches_public_p1 PASSED [ 71%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_unimported_shared_differences PASSED [ 71%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_shared_to_public_owned_rename PASSED [ 71%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_dirty_parent PASSED [ 72%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_dirty_public_checkout PASSED [ 72%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_non_fast_forward PASSED [ 72%]
   tools/public_sync/tests/test_ack.py::test_ack_nothing_when_p0_equals_p1 PASSED [ 72%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_unclassified_parent_paths PASSED [ 73%]
   tools/public_sync/tests/test_bootstrap_export.py::test_unborn_public_fixture_is_unborn PASSED [ 73%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_stages_shared_files_without_committing PASSED [ 73%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_does_not_invent_optional_public_files PASSED [ 73%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_cli_prints_contract PASSED [ 73%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_destination_with_commit PASSED [ 74%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_dirty_destination_untracked PASSED [ 74%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_wrong_remote PASSED [ 74%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_non_absolute_destination PASSED [ 74%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_destination_inside_parent PASSED [ 74%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_non_git_directory PASSED [ 75%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_reports_modified_destination_after_scanner_failure PASSED [ 75%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_cli_maps_parent_head_failure_to_environment PASSED [ 75%]
   tools/public_sync/tests/test_cli.py::test_status_synchronized_prints_json_and_exits_zero PASSED [ 75%]
   tools/public_sync/tests/test_cli.py::test_status_export_required_exits_two PASSED [ 75%]
   tools/public_sync/tests/test_cli.py::test_status_ci_export_required_exits_zero PASSED [ 76%]
   tools/public_sync/tests/test_cli.py::test_status_ci_import_required_exits_two PASSED [ 76%]
   tools/public_sync/tests/test_cli.py::test_status_import_required_exits_two PASSED [ 76%]
   tools/public_sync/tests/test_cli.py::test_status_public_only_next_action_is_ack PASSED [ 76%]
   tools/public_sync/tests/test_cli.py::test_status_unclassified_before_remote_has_null_refs PASSED [ 76%]
   tools/public_sync/tests/test_cli.py::test_status_environment_error_exits_four_without_traceback PASSED [ 77%]
   tools/public_sync/tests/test_cli.py::test_import_unsafe_sync_error_exits_three PASSED [ 77%]
   tools/public_sync/tests/test_cli.py::test_import_ack_required_exits_two PASSED [ 77%]
   tools/public_sync/tests/test_cli.py::test_import_merge_conflict_exits_three PASSED [ 77%]
   tools/public_sync/tests/test_cli.py::test_successful_operation_prints_one_json_object[import] PASSED [ 77%]
   tools/public_sync/tests/test_cli.py::test_successful_operation_prints_one_json_object[export] PASSED [ 78%]
   tools/public_sync/tests/test_cli.py::test_successful_operation_prints_one_json_object[ack] PASSED [ 78%]
   tools/public_sync/tests/test_cli.py::test_export_cli_no_remote_mutation_and_cleanup_hint PASSED [ 78%]
   tools/public_sync/tests/test_cli.py::test_ack_cli_no_remote_mutation PASSED [ 78%]
   tools/public_sync/tests/test_cli.py::test_export_existing_worktree_cli_stderr_names_owner PASSED [ 78%]
   tools/public_sync/tests/test_cli.py::test_export_cli_post_create_failure_leaves_worktree_and_cleanup_on_stderr PASSED [ 79%]
   tools/public_sync/tests/test_export.py::test_export_preserves_public_owned_files_and_remote PASSED [ 79%]
   tools/public_sync/tests/test_export.py::test_export_stages_shared_file_deletion PASSED [ 79%]
   tools/public_sync/tests/test_export.py::test_export_reports_non_ascii_staged_paths PASSED [ 79%]
   tools/public_sync/tests/test_export.py::test_export_parity_failure_names_the_dropped_path PASSED [ 79%]
   tools/public_sync/tests/test_export.py::test_export_refuses_when_public_advanced PASSED [ 80%]
   tools/public_sync/tests/test_export.py::test_export_rejects_dirty_parent PASSED [ 80%]
   tools/public_sync/tests/test_export.py::test_export_rejects_dirty_public_checkout PASSED [ 80%]
   tools/public_sync/tests/test_export.py::test_export_rejects_unclassified_parent_paths PASSED [ 80%]
   tools/public_sync/tests/test_export.py::test_export_existing_worktree_path_names_public_owner PASSED [ 80%]
   tools/public_sync/tests/test_export.py::test_export_leaves_worktree_when_post_create_step_fails PASSED [ 81%]
   tools/public_sync/tests/test_git.py::test_reads_matching_gitlink_checkout_and_remote PASSED [ 81%]
   tools/public_sync/tests/test_git.py::test_rejects_wrong_remote PASSED    [ 81%]
   tools/public_sync/tests/test_git.py::test_rejects_dirty_public_checkout PASSED [ 81%]
   tools/public_sync/tests/test_git.py::test_rejects_attached_public_head PASSED [ 82%]
   tools/public_sync/tests/test_git.py::test_gitlink_oid_parses_submodule_entry PASSED [ 82%]
   tools/public_sync/tests/test_git.py::test_gitlink_oid_parses_a_path_containing_a_space PASSED [ 82%]
   tools/public_sync/tests/test_git.py::test_gitlink_oid_rejects_regular_tree_entry PASSED [ 82%]
   tools/public_sync/tests/test_git.py::test_read_public_refs_fetches_advanced_main PASSED [ 82%]
   tools/public_sync/tests/test_git.py::test_is_ancestor_detects_fast_forward PASSED [ 83%]
   tools/public_sync/tests/test_git.py::test_symbolic_ref_detached_returns_one PASSED [ 83%]
   tools/public_sync/tests/test_git.py::test_symbolic_ref_on_branch_returns_zero PASSED [ 83%]
   tools/public_sync/tests/test_git.py::test_symbolic_ref_invalid_repo_returns_128 PASSED [ 83%]
   tools/public_sync/tests/test_git.py::test_ensure_clean_rejects_dirty_parent PASSED [ 83%]
   tools/public_sync/tests/test_git.py::test_add_worktree_and_stage_gitlink PASSED [ 84%]
   tools/public_sync/tests/test_import.py::test_import_prepares_only_a_local_parent_worktree PASSED [ 84%]
   tools/public_sync/tests/test_import.py::test_import_conflict_creates_no_branch_or_worktree PASSED [ 84%]
   tools/public_sync/tests/test_import.py::test_import_public_only_changes_require_ack PASSED [ 84%]
   tools/public_sync/tests/test_import.py::test_import_rejects_dirty_parent PASSED [ 84%]
   tools/public_sync/tests/test_import.py::test_import_rejects_dirty_public_checkout PASSED [ 85%]
   tools/public_sync/tests/test_import.py::test_import_rejects_unclassified_parent_paths_before_remote PASSED [ 85%]
   tools/public_sync/tests/test_import.py::test_import_uses_origin_main_for_parent_snapshot_and_worktree PASSED [ 85%]
   tools/public_sync/tests/test_import.py::test_import_rejects_non_fast_forward_as_unsafe PASSED [ 85%]
   tools/public_sync/tests/test_import.py::test_import_rejects_shared_file_ignored_by_parent PASSED [ 85%]
   tools/public_sync/tests/test_import.py::test_import_reports_non_ascii_staged_paths PASSED [ 86%]
   tools/public_sync/tests/test_manifest.py::test_repository_manifest_classifies_exact_paths PASSED [ 86%]
   tools/public_sync/tests/test_manifest.py::test_rejects_unsafe_path[../secret] PASSED [ 86%]
   tools/public_sync/tests/test_manifest.py::test_rejects_unsafe_path[/absolute] PASSED [ 86%]
   tools/public_sync/tests/test_manifest.py::test_rejects_unsafe_path[src/../secret] PASSED [ 86%]
   tools/public_sync/tests/test_manifest.py::test_rejects_unsafe_path[.] PASSED [ 87%]
   tools/public_sync/tests/test_manifest.py::test_rejects_cross_ownership_overlap PASSED [ 87%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base0-ours0-theirs0-expected0-None] PASSED [ 87%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base1-ours1-theirs1-expected1-None] PASSED [ 87%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base2-ours2-theirs2-expected2-None] PASSED [ 87%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base3-None-theirs3-None-delete-modify] PASSED [ 88%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[None-ours4-theirs4-expected4-None] PASSED [ 88%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[None-ours5-theirs5-None-add-add] PASSED [ 88%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base6-ours6-theirs6-None-mode] PASSED [ 88%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base7-ours7-theirs7-None-binary] PASSED [ 88%]
   tools/public_sync/tests/test_merge.py::test_disjoint_utf8_text_edits_merge_cleanly PASSED [ 89%]
   tools/public_sync/tests/test_merge.py::test_clean_merge_keeps_rst_section_underlines PASSED [ 89%]
   tools/public_sync/tests/test_merge.py::test_same_line_edit_is_content_conflict PASSED [ 89%]
   tools/public_sync/tests/test_merge.py::test_fake_merge_file_returncode_2_is_content_conflict_without_markers PASSED [ 89%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_parent_workflow_is_a_private_superset PASSED [ 89%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_gitleaks_installer_and_parent_ci_share_approved_pin PASSED [ 90%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_ci_status_exit_mapping[synchronized-0] PASSED [ 90%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_ci_status_exit_mapping[export-required-0] PASSED [ 90%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_ci_status_exit_mapping[import-required-2] PASSED [ 90%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_ci_status_exit_mapping[unsafe-3] PASSED [ 91%]
   tools/public_sync/tests/test_public_owned_bootstrap_files.py::test_public_gitignore_does_not_ignore_product_roots PASSED [ 91%]
   tools/public_sync/tests/test_public_owned_bootstrap_files.py::test_public_workflow_permissions_are_contents_read_only PASSED [ 91%]
   tools/public_sync/tests/test_repository_contract.py::test_both_submodule_contracts_are_recorded PASSED [ 91%]
   tools/public_sync/tests/test_repository_contract.py::test_public_checkout_is_detached_at_parent_gitlink PASSED [ 91%]
   tools/public_sync/tests/test_safety.py::test_scan_uses_redacted_directory_mode_with_pinned_config PASSED [ 92%]
   tools/public_sync/tests/test_safety.py::test_scan_passes_config_flag_so_the_scanned_tree_cannot_supply_one PASSED [ 92%]
   tools/public_sync/tests/test_safety.py::test_scan_drops_gitleaks_config_from_the_child_environment PASSED [ 92%]
   tools/public_sync/tests/test_safety.py::test_scanner_environment_removes_only_the_config_override PASSED [ 92%]
   tools/public_sync/tests/test_safety.py::test_config_path_points_at_the_parent_owned_file PASSED [ 92%]
   tools/public_sync/tests/test_safety.py::test_scan_missing_config_fails_closed PASSED [ 93%]
   tools/public_sync/tests/test_safety.py::test_scan_rejects_a_secret_result PASSED [ 93%]
   tools/public_sync/tests/test_safety.py::test_scan_missing_executable_raises_unavailable PASSED [ 93%]
   tools/public_sync/tests/test_safety.py::test_scan_unexpected_exit_raises_unavailable PASSED [ 93%]
   tools/public_sync/tests/test_safety.py::test_scan_detects_a_secret_despite_a_permissive_config_in_the_tree PASSED [ 93%]
   tools/public_sync/tests/test_shared_quality_entrypoint.py::test_shared_quality_entrypoint_is_public_safe PASSED [ 94%]
   tools/public_sync/tests/test_shared_quality_entrypoint.py::test_shared_readmes_do_not_disclose_private_environment PASSED [ 94%]
   tools/public_sync/tests/test_shared_quality_entrypoint.py::test_shared_quality_entrypoint_is_cwd_independent PASSED [ 94%]
   tools/public_sync/tests/test_shared_quality_entrypoint.py::test_tracked_shared_text_is_public_safe PASSED [ 94%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_replaces_only_shared_roots PASSED [ 94%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_rejects_a_tracked_symlink PASSED [ 95%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_uses_only_tracked_files PASSED [ 95%]
   tools/public_sync/tests/test_snapshot.py::test_file_root_round_trip_preserves_executable_mode PASSED [ 95%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_deletes_missing_file_root_only PASSED [ 95%]
   tools/public_sync/tests/test_snapshot.py::test_regular_file_round_trip_preserves_bytes PASSED [ 95%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_rejects_missing_worktree_file PASSED [ 96%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_rejects_gitlink_entry PASSED [ 96%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_rejects_fifo_worktree_entry PASSED [ 96%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_commit_reads_blob_from_object_store PASSED [ 96%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_digest_distinguishes_entry_boundaries PASSED [ 96%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_digest_is_stable_for_same_content PASSED [ 97%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_rejects_unsafe_blob_mode PASSED [ 97%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_refuses_to_write_through_a_symlinked_ancestor PASSED [ 97%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_refuses_to_remove_through_a_symlinked_ancestor PASSED [ 97%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_still_removes_a_symlinked_root_itself PASSED [ 97%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_entries_are_immutable PASSED [ 98%]
   tools/public_sync/tests/test_state.py::test_unclassified_parent_paths_lists_only_unknown PASSED [ 98%]
   tools/public_sync/tests/test_state.py::test_synchronized_when_gitlink_and_shared_match PASSED [ 98%]
   tools/public_sync/tests/test_state.py::test_parent_shared_edit_requires_export PASSED [ 98%]
   tools/public_sync/tests/test_state.py::test_public_shared_fast_forward_requires_import PASSED [ 98%]
   tools/public_sync/tests/test_state.py::test_public_shared_to_public_owned_rename_requires_import PASSED [ 99%]
   tools/public_sync/tests/test_state.py::test_public_only_fast_forward_requires_ack PASSED [ 99%]
   tools/public_sync/tests/test_state.py::test_public_rewritten_history_is_unsafe PASSED [ 99%]
   tools/public_sync/tests/test_state.py::test_unclassified_parent_path_is_unsafe PASSED [ 99%]
   tools/public_sync/tests/test_state.py::test_unclassified_path_in_public_diff_is_unsafe PASSED [100%]

   ======================== 489 passed in 78.53s (0:01:18) ========================
   89 files already formatted
   All checks passed!
   0 errors, 0 warnings, 0 informations
   ============================= test session starts ==============================
   platform linux -- Python 3.14.4, pytest-9.1.1, pluggy-1.6.0 -- /tmp/maatlog-phase4-session1.t691QS/repo/.venv/bin/python
   cachedir: .pytest_cache
   rootdir: /tmp/maatlog-phase4-session1.t691QS/repo
   configfile: pyproject.toml
   collecting ... collected 13 items

   tests/acceptance/test_distribution.py::test_public_interfaces_are_documented PASSED [  7%]
   tests/acceptance/test_distribution.py::test_authoring_documents_myst_yaml_string_quoting PASSED [ 15%]
   tests/acceptance/test_distribution.py::test_readme_covers_install_and_quickstart PASSED [ 23%]
   tests/acceptance/test_distribution.py::test_wheel_contains_themes_and_package_data PASSED [ 30%]
   tests/acceptance/test_distribution.py::test_sdist_exists_alongside_wheel PASSED [ 38%]
   tests/acceptance/test_distribution.py::test_distribution_gate_rejects_parent_only_tooling[maatlog-0.1.0/sync/gitleaks.toml] PASSED [ 46%]
   tests/acceptance/test_distribution.py::test_distribution_gate_rejects_parent_only_tooling[maatlog-0.1.0/tools/devenv_migration/tests/test_root_contract.py] PASSED [ 53%]
   tests/acceptance/test_distribution.py::test_wheel_has_license_and_no_private_paths PASSED [ 61%]
   tests/acceptance/test_distribution.py::test_sdist_has_license_and_no_private_paths PASSED [ 69%]
   tests/acceptance/test_distribution.py::test_wheel_builds_acceptance_site PASSED [ 76%]
   tests/acceptance/test_distribution.py::test_sdist_builds_acceptance_site PASSED [ 84%]
   tests/acceptance/test_distribution.py::test_setup_metadata_declares_parallel_write_safe PASSED [ 92%]
   tests/acceptance/test_distribution.py::test_extension_and_atom_share_distribution_version PASSED [100%]

   ============================= 13 passed in 11.85s ==============================

標準エラー出力::

   Using CPython 3.14.4 interpreter at: /usr/bin/python3
   Resolved 40 packages in 4ms
   Using CPython 3.14.4 interpreter at: /usr/bin/python3
   Creating virtual environment at: .venv
   Resolved 40 packages in 0.95ms
      Building maatlog @ file:///tmp/maatlog-phase4-session1.t691QS/repo
         Built maatlog @ file:///tmp/maatlog-phase4-session1.t691QS/repo
   Prepared 1 package in 19ms
   Installed 39 packages in 2.83s
    + alabaster==1.0.0
    + annotated-types==0.8.0
    + babel==2.18.0
    + certifi==2026.7.22
    + charset-normalizer==3.4.9
    + docutils==0.22.4
    + idna==3.18
    + imagesize==2.0.0
    + iniconfig==2.3.0
    + jinja2==3.1.6
    + maatlog==0.1.0 (from file:///tmp/maatlog-phase4-session1.t691QS/repo)
    + markdown-it-py==4.2.0
    + markupsafe==3.0.3
    + mdit-py-plugins==0.6.1
    + mdurl==0.1.2
    + myst-parser==5.1.0
    + nodeenv==1.10.0
    + packaging==26.3
    + pluggy==1.6.0
    + pydantic==2.13.4
    + pydantic-core==2.46.4
    + pygments==2.20.0
    + pyright==1.1.411
    + pytest==9.1.1
    + pyyaml==6.0.3
    + requests==2.34.2
    + roman-numerals==4.1.0
    + ruff==0.16.2
    + snowballstemmer==3.1.1
    + sphinx==9.1.0
    + sphinxcontrib-applehelp==2.0.0
    + sphinxcontrib-devhelp==2.0.0
    + sphinxcontrib-htmlhelp==2.1.0
    + sphinxcontrib-jsmath==1.0.1
    + sphinxcontrib-qthelp==2.0.0
    + sphinxcontrib-serializinghtml==2.0.0
    + typing-extensions==4.16.0
    + typing-inspection==0.4.3
    + urllib3==2.7.0
   Building source distribution...
   Building wheel from source distribution...
   Successfully built dist/maatlog-0.1.0.tar.gz
   Successfully built dist/maatlog-0.1.0-py3-none-any.whl

**コマンド 6** （UTC 2026-08-12T10:20:37Z、終了コード 0）

実行コマンド::

   uv run pytest tools/devenv_migration/tests tools/public_sync/tests -v

標準出力::

   ============================= test session starts ==============================
   platform linux -- Python 3.14.4, pytest-9.1.1, pluggy-1.6.0 -- /tmp/maatlog-phase4-session1.t691QS/repo/.venv/bin/python
   cachedir: .pytest_cache
   rootdir: /tmp/maatlog-phase4-session1.t691QS/repo
   configfile: pyproject.toml
   collecting ... collected 148 items

   tools/devenv_migration/tests/test_root_contract.py::test_root_entries_are_tracked_real_files PASSED [  0%]
   tools/devenv_migration/tests/test_root_contract.py::test_devenv_submodule_remains_pinned PASSED [  1%]
   tools/devenv_migration/tests/test_root_contract.py::test_old_devenv_drift_hook_is_absent PASSED [  2%]
   tools/devenv_migration/tests/test_root_contract.py::test_restructure_backup_is_ignored_by_tracked_rules PASSED [  2%]
   tools/devenv_migration/tests/test_root_contract.py::test_operational_config_has_no_legacy_devenv_path PASSED [  3%]
   tools/devenv_migration/tests/test_root_contract.py::test_lock_and_license_are_tracked PASSED [  4%]
   tools/devenv_migration/tests/test_root_contract.py::test_license_is_approved_mit_text PASSED [  4%]
   tools/public_sync/tests/test_ack.py::test_ack_stages_only_the_new_public_gitlink PASSED [  5%]
   tools/public_sync/tests/test_ack.py::test_ack_when_parent_shared_matches_public_p1 PASSED [  6%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_unimported_shared_differences PASSED [  6%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_shared_to_public_owned_rename PASSED [  7%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_dirty_parent PASSED [  8%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_dirty_public_checkout PASSED [  8%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_non_fast_forward PASSED [  9%]
   tools/public_sync/tests/test_ack.py::test_ack_nothing_when_p0_equals_p1 PASSED [ 10%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_unclassified_parent_paths PASSED [ 10%]
   tools/public_sync/tests/test_bootstrap_export.py::test_unborn_public_fixture_is_unborn PASSED [ 11%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_stages_shared_files_without_committing PASSED [ 12%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_does_not_invent_optional_public_files PASSED [ 12%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_cli_prints_contract PASSED [ 13%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_destination_with_commit PASSED [ 14%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_dirty_destination_untracked PASSED [ 14%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_wrong_remote PASSED [ 15%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_non_absolute_destination PASSED [ 16%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_destination_inside_parent PASSED [ 16%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_non_git_directory PASSED [ 17%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_reports_modified_destination_after_scanner_failure PASSED [ 18%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_cli_maps_parent_head_failure_to_environment PASSED [ 18%]
   tools/public_sync/tests/test_cli.py::test_status_synchronized_prints_json_and_exits_zero PASSED [ 19%]
   tools/public_sync/tests/test_cli.py::test_status_export_required_exits_two PASSED [ 20%]
   tools/public_sync/tests/test_cli.py::test_status_ci_export_required_exits_zero PASSED [ 20%]
   tools/public_sync/tests/test_cli.py::test_status_ci_import_required_exits_two PASSED [ 21%]
   tools/public_sync/tests/test_cli.py::test_status_import_required_exits_two PASSED [ 22%]
   tools/public_sync/tests/test_cli.py::test_status_public_only_next_action_is_ack PASSED [ 22%]
   tools/public_sync/tests/test_cli.py::test_status_unclassified_before_remote_has_null_refs PASSED [ 23%]
   tools/public_sync/tests/test_cli.py::test_status_environment_error_exits_four_without_traceback PASSED [ 24%]
   tools/public_sync/tests/test_cli.py::test_import_unsafe_sync_error_exits_three PASSED [ 25%]
   tools/public_sync/tests/test_cli.py::test_import_ack_required_exits_two PASSED [ 25%]
   tools/public_sync/tests/test_cli.py::test_import_merge_conflict_exits_three PASSED [ 26%]
   tools/public_sync/tests/test_cli.py::test_successful_operation_prints_one_json_object[import] PASSED [ 27%]
   tools/public_sync/tests/test_cli.py::test_successful_operation_prints_one_json_object[export] PASSED [ 27%]
   tools/public_sync/tests/test_cli.py::test_successful_operation_prints_one_json_object[ack] PASSED [ 28%]
   tools/public_sync/tests/test_cli.py::test_export_cli_no_remote_mutation_and_cleanup_hint PASSED [ 29%]
   tools/public_sync/tests/test_cli.py::test_ack_cli_no_remote_mutation PASSED [ 29%]
   tools/public_sync/tests/test_cli.py::test_export_existing_worktree_cli_stderr_names_owner PASSED [ 30%]
   tools/public_sync/tests/test_cli.py::test_export_cli_post_create_failure_leaves_worktree_and_cleanup_on_stderr PASSED [ 31%]
   tools/public_sync/tests/test_export.py::test_export_preserves_public_owned_files_and_remote PASSED [ 31%]
   tools/public_sync/tests/test_export.py::test_export_stages_shared_file_deletion PASSED [ 32%]
   tools/public_sync/tests/test_export.py::test_export_reports_non_ascii_staged_paths PASSED [ 33%]
   tools/public_sync/tests/test_export.py::test_export_parity_failure_names_the_dropped_path PASSED [ 33%]
   tools/public_sync/tests/test_export.py::test_export_refuses_when_public_advanced PASSED [ 34%]
   tools/public_sync/tests/test_export.py::test_export_rejects_dirty_parent PASSED [ 35%]
   tools/public_sync/tests/test_export.py::test_export_rejects_dirty_public_checkout PASSED [ 35%]
   tools/public_sync/tests/test_export.py::test_export_rejects_unclassified_parent_paths PASSED [ 36%]
   tools/public_sync/tests/test_export.py::test_export_existing_worktree_path_names_public_owner PASSED [ 37%]
   tools/public_sync/tests/test_export.py::test_export_leaves_worktree_when_post_create_step_fails PASSED [ 37%]
   tools/public_sync/tests/test_git.py::test_reads_matching_gitlink_checkout_and_remote PASSED [ 38%]
   tools/public_sync/tests/test_git.py::test_rejects_wrong_remote PASSED    [ 39%]
   tools/public_sync/tests/test_git.py::test_rejects_dirty_public_checkout PASSED [ 39%]
   tools/public_sync/tests/test_git.py::test_rejects_attached_public_head PASSED [ 40%]
   tools/public_sync/tests/test_git.py::test_gitlink_oid_parses_submodule_entry PASSED [ 41%]
   tools/public_sync/tests/test_git.py::test_gitlink_oid_parses_a_path_containing_a_space PASSED [ 41%]
   tools/public_sync/tests/test_git.py::test_gitlink_oid_rejects_regular_tree_entry PASSED [ 42%]
   tools/public_sync/tests/test_git.py::test_read_public_refs_fetches_advanced_main PASSED [ 43%]
   tools/public_sync/tests/test_git.py::test_is_ancestor_detects_fast_forward PASSED [ 43%]
   tools/public_sync/tests/test_git.py::test_symbolic_ref_detached_returns_one PASSED [ 44%]
   tools/public_sync/tests/test_git.py::test_symbolic_ref_on_branch_returns_zero PASSED [ 45%]
   tools/public_sync/tests/test_git.py::test_symbolic_ref_invalid_repo_returns_128 PASSED [ 45%]
   tools/public_sync/tests/test_git.py::test_ensure_clean_rejects_dirty_parent PASSED [ 46%]
   tools/public_sync/tests/test_git.py::test_add_worktree_and_stage_gitlink PASSED [ 47%]
   tools/public_sync/tests/test_import.py::test_import_prepares_only_a_local_parent_worktree PASSED [ 47%]
   tools/public_sync/tests/test_import.py::test_import_conflict_creates_no_branch_or_worktree PASSED [ 48%]
   tools/public_sync/tests/test_import.py::test_import_public_only_changes_require_ack PASSED [ 49%]
   tools/public_sync/tests/test_import.py::test_import_rejects_dirty_parent PASSED [ 50%]
   tools/public_sync/tests/test_import.py::test_import_rejects_dirty_public_checkout PASSED [ 50%]
   tools/public_sync/tests/test_import.py::test_import_rejects_unclassified_parent_paths_before_remote PASSED [ 51%]
   tools/public_sync/tests/test_import.py::test_import_uses_origin_main_for_parent_snapshot_and_worktree PASSED [ 52%]
   tools/public_sync/tests/test_import.py::test_import_rejects_non_fast_forward_as_unsafe PASSED [ 52%]
   tools/public_sync/tests/test_import.py::test_import_rejects_shared_file_ignored_by_parent PASSED [ 53%]
   tools/public_sync/tests/test_import.py::test_import_reports_non_ascii_staged_paths PASSED [ 54%]
   tools/public_sync/tests/test_manifest.py::test_repository_manifest_classifies_exact_paths PASSED [ 54%]
   tools/public_sync/tests/test_manifest.py::test_rejects_unsafe_path[../secret] PASSED [ 55%]
   tools/public_sync/tests/test_manifest.py::test_rejects_unsafe_path[/absolute] PASSED [ 56%]
   tools/public_sync/tests/test_manifest.py::test_rejects_unsafe_path[src/../secret] PASSED [ 56%]
   tools/public_sync/tests/test_manifest.py::test_rejects_unsafe_path[.] PASSED [ 57%]
   tools/public_sync/tests/test_manifest.py::test_rejects_cross_ownership_overlap PASSED [ 58%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base0-ours0-theirs0-expected0-None] PASSED [ 58%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base1-ours1-theirs1-expected1-None] PASSED [ 59%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base2-ours2-theirs2-expected2-None] PASSED [ 60%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base3-None-theirs3-None-delete-modify] PASSED [ 60%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[None-ours4-theirs4-expected4-None] PASSED [ 61%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[None-ours5-theirs5-None-add-add] PASSED [ 62%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base6-ours6-theirs6-None-mode] PASSED [ 62%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base7-ours7-theirs7-None-binary] PASSED [ 63%]
   tools/public_sync/tests/test_merge.py::test_disjoint_utf8_text_edits_merge_cleanly PASSED [ 64%]
   tools/public_sync/tests/test_merge.py::test_clean_merge_keeps_rst_section_underlines PASSED [ 64%]
   tools/public_sync/tests/test_merge.py::test_same_line_edit_is_content_conflict PASSED [ 65%]
   tools/public_sync/tests/test_merge.py::test_fake_merge_file_returncode_2_is_content_conflict_without_markers PASSED [ 66%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_parent_workflow_is_a_private_superset PASSED [ 66%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_gitleaks_installer_and_parent_ci_share_approved_pin PASSED [ 67%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_ci_status_exit_mapping[synchronized-0] PASSED [ 68%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_ci_status_exit_mapping[export-required-0] PASSED [ 68%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_ci_status_exit_mapping[import-required-2] PASSED [ 69%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_ci_status_exit_mapping[unsafe-3] PASSED [ 70%]
   tools/public_sync/tests/test_public_owned_bootstrap_files.py::test_public_gitignore_does_not_ignore_product_roots PASSED [ 70%]
   tools/public_sync/tests/test_public_owned_bootstrap_files.py::test_public_workflow_permissions_are_contents_read_only PASSED [ 71%]
   tools/public_sync/tests/test_repository_contract.py::test_both_submodule_contracts_are_recorded PASSED [ 72%]
   tools/public_sync/tests/test_repository_contract.py::test_public_checkout_is_detached_at_parent_gitlink PASSED [ 72%]
   tools/public_sync/tests/test_safety.py::test_scan_uses_redacted_directory_mode_with_pinned_config PASSED [ 73%]
   tools/public_sync/tests/test_safety.py::test_scan_passes_config_flag_so_the_scanned_tree_cannot_supply_one PASSED [ 74%]
   tools/public_sync/tests/test_safety.py::test_scan_drops_gitleaks_config_from_the_child_environment PASSED [ 75%]
   tools/public_sync/tests/test_safety.py::test_scanner_environment_removes_only_the_config_override PASSED [ 75%]
   tools/public_sync/tests/test_safety.py::test_config_path_points_at_the_parent_owned_file PASSED [ 76%]
   tools/public_sync/tests/test_safety.py::test_scan_missing_config_fails_closed PASSED [ 77%]
   tools/public_sync/tests/test_safety.py::test_scan_rejects_a_secret_result PASSED [ 77%]
   tools/public_sync/tests/test_safety.py::test_scan_missing_executable_raises_unavailable PASSED [ 78%]
   tools/public_sync/tests/test_safety.py::test_scan_unexpected_exit_raises_unavailable PASSED [ 79%]
   tools/public_sync/tests/test_safety.py::test_scan_detects_a_secret_despite_a_permissive_config_in_the_tree PASSED [ 79%]
   tools/public_sync/tests/test_shared_quality_entrypoint.py::test_shared_quality_entrypoint_is_public_safe PASSED [ 80%]
   tools/public_sync/tests/test_shared_quality_entrypoint.py::test_shared_readmes_do_not_disclose_private_environment PASSED [ 81%]
   tools/public_sync/tests/test_shared_quality_entrypoint.py::test_shared_quality_entrypoint_is_cwd_independent PASSED [ 81%]
   tools/public_sync/tests/test_shared_quality_entrypoint.py::test_tracked_shared_text_is_public_safe PASSED [ 82%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_replaces_only_shared_roots PASSED [ 83%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_rejects_a_tracked_symlink PASSED [ 83%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_uses_only_tracked_files PASSED [ 84%]
   tools/public_sync/tests/test_snapshot.py::test_file_root_round_trip_preserves_executable_mode PASSED [ 85%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_deletes_missing_file_root_only PASSED [ 85%]
   tools/public_sync/tests/test_snapshot.py::test_regular_file_round_trip_preserves_bytes PASSED [ 86%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_rejects_missing_worktree_file PASSED [ 87%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_rejects_gitlink_entry PASSED [ 87%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_rejects_fifo_worktree_entry PASSED [ 88%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_commit_reads_blob_from_object_store PASSED [ 89%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_digest_distinguishes_entry_boundaries PASSED [ 89%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_digest_is_stable_for_same_content PASSED [ 90%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_rejects_unsafe_blob_mode PASSED [ 91%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_refuses_to_write_through_a_symlinked_ancestor PASSED [ 91%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_refuses_to_remove_through_a_symlinked_ancestor PASSED [ 92%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_still_removes_a_symlinked_root_itself PASSED [ 93%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_entries_are_immutable PASSED [ 93%]
   tools/public_sync/tests/test_state.py::test_unclassified_parent_paths_lists_only_unknown PASSED [ 94%]
   tools/public_sync/tests/test_state.py::test_synchronized_when_gitlink_and_shared_match PASSED [ 95%]
   tools/public_sync/tests/test_state.py::test_parent_shared_edit_requires_export PASSED [ 95%]
   tools/public_sync/tests/test_state.py::test_public_shared_fast_forward_requires_import PASSED [ 96%]
   tools/public_sync/tests/test_state.py::test_public_shared_to_public_owned_rename_requires_import PASSED [ 97%]
   tools/public_sync/tests/test_state.py::test_public_only_fast_forward_requires_ack PASSED [ 97%]
   tools/public_sync/tests/test_state.py::test_public_rewritten_history_is_unsafe PASSED [ 98%]
   tools/public_sync/tests/test_state.py::test_unclassified_parent_path_is_unsafe PASSED [ 99%]
   tools/public_sync/tests/test_state.py::test_unclassified_path_in_public_diff_is_unsafe PASSED [100%]

   ============================= 148 passed in 32.23s =============================

標準エラー出力::

   (出力なし)

**コマンド 7** （UTC 2026-08-12T10:21:15Z、終了コード 0）

実行コマンド::

   uv run pytest tools/public_sync/tests/test_import.py tools/public_sync/tests/test_export.py tools/public_sync/tests/test_ack.py -v

標準出力::

   ============================= test session starts ==============================
   platform linux -- Python 3.14.4, pytest-9.1.1, pluggy-1.6.0 -- /tmp/maatlog-phase4-session1.t691QS/repo/.venv/bin/python
   cachedir: .pytest_cache
   rootdir: /tmp/maatlog-phase4-session1.t691QS/repo
   configfile: pyproject.toml
   collecting ... collected 29 items

   tools/public_sync/tests/test_import.py::test_import_prepares_only_a_local_parent_worktree PASSED [  3%]
   tools/public_sync/tests/test_import.py::test_import_conflict_creates_no_branch_or_worktree PASSED [  6%]
   tools/public_sync/tests/test_import.py::test_import_public_only_changes_require_ack PASSED [ 10%]
   tools/public_sync/tests/test_import.py::test_import_rejects_dirty_parent PASSED [ 13%]
   tools/public_sync/tests/test_import.py::test_import_rejects_dirty_public_checkout PASSED [ 17%]
   tools/public_sync/tests/test_import.py::test_import_rejects_unclassified_parent_paths_before_remote PASSED [ 20%]
   tools/public_sync/tests/test_import.py::test_import_uses_origin_main_for_parent_snapshot_and_worktree PASSED [ 24%]
   tools/public_sync/tests/test_import.py::test_import_rejects_non_fast_forward_as_unsafe PASSED [ 27%]
   tools/public_sync/tests/test_import.py::test_import_rejects_shared_file_ignored_by_parent PASSED [ 31%]
   tools/public_sync/tests/test_import.py::test_import_reports_non_ascii_staged_paths PASSED [ 34%]
   tools/public_sync/tests/test_export.py::test_export_preserves_public_owned_files_and_remote PASSED [ 37%]
   tools/public_sync/tests/test_export.py::test_export_stages_shared_file_deletion PASSED [ 41%]
   tools/public_sync/tests/test_export.py::test_export_reports_non_ascii_staged_paths PASSED [ 44%]
   tools/public_sync/tests/test_export.py::test_export_parity_failure_names_the_dropped_path PASSED [ 48%]
   tools/public_sync/tests/test_export.py::test_export_refuses_when_public_advanced PASSED [ 51%]
   tools/public_sync/tests/test_export.py::test_export_rejects_dirty_parent PASSED [ 55%]
   tools/public_sync/tests/test_export.py::test_export_rejects_dirty_public_checkout PASSED [ 58%]
   tools/public_sync/tests/test_export.py::test_export_rejects_unclassified_parent_paths PASSED [ 62%]
   tools/public_sync/tests/test_export.py::test_export_existing_worktree_path_names_public_owner PASSED [ 65%]
   tools/public_sync/tests/test_export.py::test_export_leaves_worktree_when_post_create_step_fails PASSED [ 68%]
   tools/public_sync/tests/test_ack.py::test_ack_stages_only_the_new_public_gitlink PASSED [ 72%]
   tools/public_sync/tests/test_ack.py::test_ack_when_parent_shared_matches_public_p1 PASSED [ 75%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_unimported_shared_differences PASSED [ 79%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_shared_to_public_owned_rename PASSED [ 82%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_dirty_parent PASSED [ 86%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_dirty_public_checkout PASSED [ 89%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_non_fast_forward PASSED [ 93%]
   tools/public_sync/tests/test_ack.py::test_ack_nothing_when_p0_equals_p1 PASSED [ 96%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_unclassified_parent_paths PASSED [100%]

   ============================= 29 passed in 13.29s ==============================

標準エラー出力::

   (出力なし)

**コマンド 8** （UTC 2026-08-12T10:22:04Z、終了コード 0）

実行コマンド::

   uv run python -m tools.public_sync status --ci

標準出力::

   {"state": "export-required", "gitlink": "3a4be51b9459f1796ffc322b915174111cbd021f", "public_head": "3a4be51b9459f1796ffc322b915174111cbd021f", "reason": "parent shared content differs from public at matched gitlink", "next_action": "export"}

標準エラー出力::

   (出力なし)

**コマンド 9** （UTC 2026-08-12T10:22:10Z、終了コード 0）

実行コマンド::

   bash .devcontainer/test-herdr-migration.bash

標準出力::

   PASS: herdr Dev Container migration

標準エラー出力::

   (出力なし)

**コマンド 10** （UTC 2026-08-12T10:22:18Z、終了コード 0）

実行コマンド::

   bash .devcontainer/test-herdr-status.bash

標準出力::

   OK test-herdr-status (task1+2+3+4+shorten)

標準エラー出力::

   (出力なし)

**コマンド 11 — Phase 3 public-candidate ジョブ実行の突き合わせ** （UTC 2026-08-12T10:22:32Z、終了コード 0）

実行コマンド::

   gh run view 31572711188 --repo usaturn/maatlog-poc --json headSha,status,conclusion,jobs

実際の標準出力は 1 行の JSON（raw: ``raw/partB2-cmd11-gh-run-view.stdout.txt``）である。docutils の行長制限のため、本書では値を一切変更せず ``indent=2`` で整形して掲載する（キー・値・順序はすべて元の 1 行 JSON と同一）。

標準出力（JSON、可読性のため整形。内容は raw ファイルと同一）::

   {
     "conclusion": "success",
     "headSha": "f4f47d377f2ae5ed682e0d9d92c248f06488d711",
     "jobs": [
       {
         "completedAt": "2026-08-12T07:08:34Z",
         "conclusion": "success",
         "databaseId": 94037950686,
         "name": "private-contract",
         "startedAt": "2026-08-12T07:08:02Z",
         "status": "completed",
         "steps": [
           {
             "completedAt": "2026-08-12T07:08:04Z",
             "conclusion": "success",
             "name": "Set up job",
             "number": 1,
             "startedAt": "2026-08-12T07:08:02Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:08:06Z",
             "conclusion": "success",
             "name": "Run actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1",
             "number": 2,
             "startedAt": "2026-08-12T07:08:04Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:08:09Z",
             "conclusion": "success",
             "name": "Run astral-sh/setup-uv@c771a70e6277c0a99b617c7a806ffedaca235ff9",
             "number": 3,
             "startedAt": "2026-08-12T07:08:06Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:08:09Z",
             "conclusion": "success",
             "name": "Run git submodule update --init public",
             "number": 4,
             "startedAt": "2026-08-12T07:08:09Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:08:10Z",
             "conclusion": "success",
             "name": "Install Gitleaks",
             "number": 5,
             "startedAt": "2026-08-12T07:08:09Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:08:11Z",
             "conclusion": "success",
             "name": "Run uv sync --locked --all-groups",
             "number": 6,
             "startedAt": "2026-08-12T07:08:10Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:08:31Z",
             "conclusion": "success",
             "name": "Run uv run --no-sync pytest tools/devenv_migration/tests tools/public_sync/tests -v",
             "number": 7,
             "startedAt": "2026-08-12T07:08:11Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:08:31Z",
             "conclusion": "success",
             "name": "Post Run astral-sh/setup-uv@c771a70e6277c0a99b617c7a806ffedaca235ff9",
             "number": 13,
             "startedAt": "2026-08-12T07:08:31Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:08:32Z",
             "conclusion": "success",
             "name": "Post Run actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1",
             "number": 14,
             "startedAt": "2026-08-12T07:08:31Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:08:32Z",
             "conclusion": "success",
             "name": "Complete job",
             "number": 15,
             "startedAt": "2026-08-12T07:08:32Z",
             "status": "completed"
           }
         ],
         "url": "https://github.com/usaturn/maatlog-poc/actions/runs/31572711188/job/94037950686"
       },
       {
         "completedAt": "2026-08-12T07:09:09Z",
         "conclusion": "success",
         "databaseId": 94037950759,
         "name": "public-candidate",
         "startedAt": "2026-08-12T07:08:02Z",
         "status": "completed",
         "steps": [
           {
             "completedAt": "2026-08-12T07:08:04Z",
             "conclusion": "success",
             "name": "Set up job",
             "number": 1,
             "startedAt": "2026-08-12T07:08:03Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:08:06Z",
             "conclusion": "success",
             "name": "Run actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1",
             "number": 2,
             "startedAt": "2026-08-12T07:08:04Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:08:10Z",
             "conclusion": "success",
             "name": "Run astral-sh/setup-uv@c771a70e6277c0a99b617c7a806ffedaca235ff9",
             "number": 3,
             "startedAt": "2026-08-12T07:08:06Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:08:11Z",
             "conclusion": "success",
             "name": "Run git submodule update --init public",
             "number": 4,
             "startedAt": "2026-08-12T07:08:10Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:08:11Z",
             "conclusion": "success",
             "name": "Install Gitleaks",
             "number": 5,
             "startedAt": "2026-08-12T07:08:11Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:08:13Z",
             "conclusion": "success",
             "name": "Run uv sync --locked --all-groups",
             "number": 6,
             "startedAt": "2026-08-12T07:08:11Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:08:14Z",
             "conclusion": "success",
             "name": "Run uv run python -m tools.public_sync status --ci",
             "number": 7,
             "startedAt": "2026-08-12T07:08:13Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:08:16Z",
             "conclusion": "success",
             "name": "Run result=\"$(uv run python -m tools.public_sync export)\"",
             "number": 8,
             "startedAt": "2026-08-12T07:08:14Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:09:06Z",
             "conclusion": "success",
             "name": "Run ./scripts/ci/verify.sh full",
             "number": 9,
             "startedAt": "2026-08-12T07:08:16Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:09:06Z",
             "conclusion": "success",
             "name": "Post Run astral-sh/setup-uv@c771a70e6277c0a99b617c7a806ffedaca235ff9",
             "number": 17,
             "startedAt": "2026-08-12T07:09:06Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:09:06Z",
             "conclusion": "success",
             "name": "Post Run actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1",
             "number": 18,
             "startedAt": "2026-08-12T07:09:06Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:09:06Z",
             "conclusion": "success",
             "name": "Complete job",
             "number": 19,
             "startedAt": "2026-08-12T07:09:06Z",
             "status": "completed"
           }
         ],
         "url": "https://github.com/usaturn/maatlog-poc/actions/runs/31572711188/job/94037950759"
       },
       {
         "completedAt": "2026-08-12T07:09:11Z",
         "conclusion": "success",
         "databaseId": 94037950767,
         "name": "quality (latest)",
         "startedAt": "2026-08-12T07:08:02Z",
         "status": "completed",
         "steps": [
           {
             "completedAt": "2026-08-12T07:08:05Z",
             "conclusion": "success",
             "name": "Set up job",
             "number": 1,
             "startedAt": "2026-08-12T07:08:03Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:08:06Z",
             "conclusion": "success",
             "name": "Run actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1",
             "number": 2,
             "startedAt": "2026-08-12T07:08:05Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:08:07Z",
             "conclusion": "success",
             "name": "Run git submodule update --init public",
             "number": 3,
             "startedAt": "2026-08-12T07:08:06Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:08:08Z",
             "conclusion": "success",
             "name": "Run astral-sh/setup-uv@c771a70e6277c0a99b617c7a806ffedaca235ff9",
             "number": 4,
             "startedAt": "2026-08-12T07:08:07Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:08:09Z",
             "conclusion": "success",
             "name": "Install Gitleaks",
             "number": 5,
             "startedAt": "2026-08-12T07:08:08Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:09:06Z",
             "conclusion": "success",
             "name": "Run ./scripts/ci/verify.sh \"latest\"",
             "number": 6,
             "startedAt": "2026-08-12T07:08:09Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:09:08Z",
             "conclusion": "success",
             "name": "Post Run astral-sh/setup-uv@c771a70e6277c0a99b617c7a806ffedaca235ff9",
             "number": 11,
             "startedAt": "2026-08-12T07:09:06Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:09:08Z",
             "conclusion": "success",
             "name": "Post Run actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1",
             "number": 12,
             "startedAt": "2026-08-12T07:09:08Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:09:08Z",
             "conclusion": "success",
             "name": "Complete job",
             "number": 13,
             "startedAt": "2026-08-12T07:09:08Z",
             "status": "completed"
           }
         ],
         "url": "https://github.com/usaturn/maatlog-poc/actions/runs/31572711188/job/94037950767"
       },
       {
         "completedAt": "2026-08-12T07:09:40Z",
         "conclusion": "success",
         "databaseId": 94037950778,
         "name": "quality (full)",
         "startedAt": "2026-08-12T07:08:11Z",
         "status": "completed",
         "steps": [
           {
             "completedAt": "2026-08-12T07:08:15Z",
             "conclusion": "success",
             "name": "Set up job",
             "number": 1,
             "startedAt": "2026-08-12T07:08:13Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:08:17Z",
             "conclusion": "success",
             "name": "Run actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1",
             "number": 2,
             "startedAt": "2026-08-12T07:08:15Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:08:17Z",
             "conclusion": "success",
             "name": "Run git submodule update --init public",
             "number": 3,
             "startedAt": "2026-08-12T07:08:17Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:08:19Z",
             "conclusion": "success",
             "name": "Run astral-sh/setup-uv@c771a70e6277c0a99b617c7a806ffedaca235ff9",
             "number": 4,
             "startedAt": "2026-08-12T07:08:17Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:08:19Z",
             "conclusion": "success",
             "name": "Install Gitleaks",
             "number": 5,
             "startedAt": "2026-08-12T07:08:19Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:09:36Z",
             "conclusion": "success",
             "name": "Run ./scripts/ci/verify.sh \"full\"",
             "number": 6,
             "startedAt": "2026-08-12T07:08:19Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:09:37Z",
             "conclusion": "success",
             "name": "Post Run astral-sh/setup-uv@c771a70e6277c0a99b617c7a806ffedaca235ff9",
             "number": 11,
             "startedAt": "2026-08-12T07:09:36Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:09:38Z",
             "conclusion": "success",
             "name": "Post Run actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1",
             "number": 12,
             "startedAt": "2026-08-12T07:09:37Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:09:38Z",
             "conclusion": "success",
             "name": "Complete job",
             "number": 13,
             "startedAt": "2026-08-12T07:09:38Z",
             "status": "completed"
           }
         ],
         "url": "https://github.com/usaturn/maatlog-poc/actions/runs/31572711188/job/94037950778"
       },
       {
         "completedAt": "2026-08-12T07:09:07Z",
         "conclusion": "success",
         "databaseId": 94037950839,
         "name": "quality (minimum)",
         "startedAt": "2026-08-12T07:08:01Z",
         "status": "completed",
         "steps": [
           {
             "completedAt": "2026-08-12T07:08:04Z",
             "conclusion": "success",
             "name": "Set up job",
             "number": 1,
             "startedAt": "2026-08-12T07:08:03Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:08:05Z",
             "conclusion": "success",
             "name": "Run actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1",
             "number": 2,
             "startedAt": "2026-08-12T07:08:04Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:08:05Z",
             "conclusion": "success",
             "name": "Run git submodule update --init public",
             "number": 3,
             "startedAt": "2026-08-12T07:08:05Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:08:07Z",
             "conclusion": "success",
             "name": "Run astral-sh/setup-uv@c771a70e6277c0a99b617c7a806ffedaca235ff9",
             "number": 4,
             "startedAt": "2026-08-12T07:08:05Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:08:07Z",
             "conclusion": "success",
             "name": "Install Gitleaks",
             "number": 5,
             "startedAt": "2026-08-12T07:08:07Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:09:02Z",
             "conclusion": "success",
             "name": "Run ./scripts/ci/verify.sh \"minimum\"",
             "number": 6,
             "startedAt": "2026-08-12T07:08:07Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:09:04Z",
             "conclusion": "success",
             "name": "Post Run astral-sh/setup-uv@c771a70e6277c0a99b617c7a806ffedaca235ff9",
             "number": 11,
             "startedAt": "2026-08-12T07:09:02Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:09:05Z",
             "conclusion": "success",
             "name": "Post Run actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1",
             "number": 12,
             "startedAt": "2026-08-12T07:09:04Z",
             "status": "completed"
           },
           {
             "completedAt": "2026-08-12T07:09:05Z",
             "conclusion": "success",
             "name": "Complete job",
             "number": 13,
             "startedAt": "2026-08-12T07:09:05Z",
             "status": "completed"
           }
         ],
         "url": "https://github.com/usaturn/maatlog-poc/actions/runs/31572711188/job/94037950839"
       }
     ],
     "status": "completed"
   }

対象ラン `<https://github.com/usaturn/maatlog-poc/actions/runs/31572711188>`_ は ``status=completed`` / ``conclusion=success`` であり、ジョブ ``public-candidate`` も ``conclusion=success`` である（ステップに ``git submodule update --init public``、``uv run python -m tools.public_sync status --ci``、``uv run python -m tools.public_sync export``、``./scripts/ci/verify.sh full`` を含み、いずれも成功）。

ただし、このランの ``headSha`` は ``f4f47d377f2ae5ed682e0d9d92c248f06488d711`` （PR #15 のスクワッシュ前 PR head）であり、``ad7989adf6a2389d3078517e30a67710bba55122`` そのものではない。これはスクワッシュマージの一般的な挙動として想定内であり（GitHub は PR ブランチ先端に対して CI を実行し、スクワッシュマージ後の新規コミットに対しては再実行しない）、``f4f47d3`` がローカルオブジェクトストアに存在し到達可能であることも確認済みである（``git cat-file -t f4f47d377f2ae5ed682e0d9d92c248f06488d711`` → ``commit``）。本書はこのランが ``ad7989a`` に対して実行されたとは主張せず、``ad7989a`` へスクワッシュされた内容に対して実行されたことのみを記録する。

**Session 1 の結果: PASS** （コマンド 1〜10 すべて終了コード 0、コマンド 11 の ``gh`` 突き合わせも終了コード 0）。使い捨て clone ``/tmp/maatlog-phase4-session1.t691QS`` は証跡として保持されている。

Session 1 — フォーカス import/export/ack テストが使用したローカルベアリモート
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

raw/partB2-local-bare-remotes-evidence.txt 全文::

   === conftest.py repo_pair fixture excerpt (tools/public_sync/tests/conftest.py) ===
   public_remote = tmp_path / "public.git" ; git init --bare --initial-branch=main
   parent_remote = tmp_path / "parent.git" ; git init --bare --initial-branch=main

   === pytest tmp base dir for this run ===
   /tmp/pytest-of-vscode/pytest-209

   === sample per-test bare remote directories under that base ===
   total 240
   drwx------ 31 vscode vscode 4096 Aug 12 19:21 .
   drwx------  6 vscode vscode 4096 Aug 12 19:21 ..
   drwx------  6 vscode vscode 4096 Aug 12 19:21 test_ack_nothing_when_p0_equal0
   lrwxrwxrwx  1 vscode vscode   64 Aug 12 19:21 test_ack_nothing_when_p0_equalcurrent -> /tmp/pytest-of-vscode/pytest-209/test_ack_nothing_when_p0_equal0
   drwx------  6 vscode vscode 4096 Aug 12 19:21 test_ack_rejects_dirty_parent0
   lrwxrwxrwx  1 vscode vscode   63 Aug 12 19:21 test_ack_rejects_dirty_parentcurrent -> /tmp/pytest-of-vscode/pytest-209/test_ack_rejects_dirty_parent0
   drwx------  6 vscode vscode 4096 Aug 12 19:21 test_ack_rejects_dirty_public_0
   lrwxrwxrwx  1 vscode vscode   64 Aug 12 19:21 test_ack_rejects_dirty_public_current -> /tmp/pytest-of-vscode/pytest-209/test_ack_rejects_dirty_public_0
   drwx------  6 vscode vscode 4096 Aug 12 19:21 test_ack_rejects_non_fast_forw0
   lrwxrwxrwx  1 vscode vscode   64 Aug 12 19:21 test_ack_rejects_non_fast_forwcurrent -> /tmp/pytest-of-vscode/pytest-209/test_ack_rejects_non_fast_forw0
   drwx------  6 vscode vscode 4096 Aug 12 19:21 test_ack_rejects_shared_to_pub0
   lrwxrwxrwx  1 vscode vscode   64 Aug 12 19:21 test_ack_rejects_shared_to_pubcurrent -> /tmp/pytest-of-vscode/pytest-209/test_ack_rejects_shared_to_pub0
   drwx------  6 vscode vscode 4096 Aug 12 19:21 test_ack_rejects_unclassified_0
   lrwxrwxrwx  1 vscode vscode   64 Aug 12 19:21 test_ack_rejects_unclassified_current -> /tmp/pytest-of-vscode/pytest-209/test_ack_rejects_unclassified_0
   drwx------  6 vscode vscode 4096 Aug 12 19:21 test_ack_rejects_unimported_sh0
   lrwxrwxrwx  1 vscode vscode   64 Aug 12 19:21 test_ack_rejects_unimported_shcurrent -> /tmp/pytest-of-vscode/pytest-209/test_ack_rejects_unimported_sh0
   drwx------  6 vscode vscode 4096 Aug 12 19:21 test_ack_stages_only_the_new_p0
   lrwxrwxrwx  1 vscode vscode   64 Aug 12 19:21 test_ack_stages_only_the_new_pcurrent -> /tmp/pytest-of-vscode/pytest-209/test_ack_stages_only_the_new_p0
   drwx------  6 vscode vscode 4096 Aug 12 19:21 test_ack_when_parent_shared_ma0
   lrwxrwxrwx  1 vscode vscode   64 Aug 12 19:21 test_ack_when_parent_shared_macurrent -> /tmp/pytest-of-vscode/pytest-209/test_ack_when_parent_shared_ma0
   drwx------  6 vscode vscode 4096 Aug 12 19:21 test_export_existing_worktree_0
   lrwxrwxrwx  1 vscode vscode   64 Aug 12 19:21 test_export_existing_worktree_current -> /tmp/pytest-of-vscode/pytest-209/test_export_existing_worktree_0
   drwx------  6 vscode vscode 4096 Aug 12 19:21 test_export_leaves_worktree_wh0
   lrwxrwxrwx  1 vscode vscode   64 Aug 12 19:21 test_export_leaves_worktree_whcurrent -> /tmp/pytest-of-vscode/pytest-209/test_export_leaves_worktree_wh0
   drwx------  6 vscode vscode 4096 Aug 12 19:21 test_export_parity_failure_nam0
   lrwxrwxrwx  1 vscode vscode   64 Aug 12 19:21 test_export_parity_failure_namcurrent -> /tmp/pytest-of-vscode/pytest-209/test_export_parity_failure_nam0
   drwx------  6 vscode vscode 4096 Aug 12 19:21 test_export_preserves_public_o0
   lrwxrwxrwx  1 vscode vscode   64 Aug 12 19:21 test_export_preserves_public_ocurrent -> /tmp/pytest-of-vscode/pytest-209/test_export_preserves_public_o0
   drwx------  6 vscode vscode 4096 Aug 12 19:21 test_export_refuses_when_publi0
   lrwxrwxrwx  1 vscode vscode   64 Aug 12 19:21 test_export_refuses_when_publicurrent -> /tmp/pytest-of-vscode/pytest-209/test_export_refuses_when_publi0
   drwx------  6 vscode vscode 4096 Aug 12 19:21 test_export_rejects_dirty_pare0
   lrwxrwxrwx  1 vscode vscode   64 Aug 12 19:21 test_export_rejects_dirty_parecurrent -> /tmp/pytest-of-vscode/pytest-209/test_export_rejects_dirty_pare0
   drwx------  6 vscode vscode 4096 Aug 12 19:21 test_export_rejects_dirty_publ0
   lrwxrwxrwx  1 vscode vscode   64 Aug 12 19:21 test_export_rejects_dirty_publcurrent -> /tmp/pytest-of-vscode/pytest-209/test_export_rejects_dirty_publ0
   drwx------  6 vscode vscode 4096 Aug 12 19:21 test_export_rejects_unclassifi0
   lrwxrwxrwx  1 vscode vscode   64 Aug 12 19:21 test_export_rejects_unclassificurrent -> /tmp/pytest-of-vscode/pytest-209/test_export_rejects_unclassifi0
   drwx------  6 vscode vscode 4096 Aug 12 19:21 test_export_reports_non_ascii_0
   lrwxrwxrwx  1 vscode vscode   64 Aug 12 19:21 test_export_reports_non_ascii_current -> /tmp/pytest-of-vscode/pytest-209/test_export_reports_non_ascii_0
   drwx------  6 vscode vscode 4096 Aug 12 19:21 test_export_stages_shared_file0

   === confirmed bare repo (is-bare-repository) for one sample test dir ===
   test_ack_stages_only_the_new_p0/public.git -> true

``tools/public_sync/tests/conftest.py`` の ``repo_pair`` フィクスチャが pytest のテストごとの一時ディレクトリ（この実行では ``/tmp/pytest-of-vscode/pytest-209/``）配下に ``public.git`` / ``parent.git`` を``git init --bare --initial-branch=main`` で作成し、それらをローカルリモートとして使用した。実行後も実際の ``public`` サブモジュールの gitlink は ``3a4be51b9459f1796ffc322b915174111cbd021f`` のまま変化しておらず、実リモートへの書き込みは発生していない。

Session 2 of 3
--------------

使い捨て clone パス: ``/tmp/maatlog-phase4-session2.wNEVwA``。Session 1 Attempt 2 と同じ手順（実リモートから clone し、``rev-parse HEAD`` が ``ad7989a`` と一致することを確認してから本編コマンドを実行）で再実施した。

**コマンド 1** （UTC 2026-08-12T12:48:25Z、終了コード 0）

実行コマンド::

   git clone --no-recurse-submodules https://github.com/usaturn/maatlog-poc.git /tmp/maatlog-phase4-session2.wNEVwA/repo

標準出力::

   (出力なし)

標準エラー出力::

   Cloning into '/tmp/maatlog-phase4-session2.wNEVwA/repo'...

**コマンド 2** （UTC 2026-08-12T12:48:32Z、終了コード 0）

実行コマンド::

   git -C /tmp/maatlog-phase4-session2.wNEVwA/repo checkout --detach origin/main

標準出力::

   (出力なし)

標準エラー出力::

   HEAD is now at ad7989a feat: bootstrap public MaatLog repository and parent superset CI (#15)

**コマンド 3** （UTC 2026-08-12T12:48:32Z）

実行コマンド::

   git -C /tmp/maatlog-phase4-session2.wNEVwA/repo rev-parse HEAD

標準出力::

   ad7989adf6a2389d3078517e30a67710bba55122

結果は ``ad7989adf6a2389d3078517e30a67710bba55122`` であり、要求される親コミット OID と一致する（precondition 充足を確認したうえで以降のコマンドを実行した）。

**コマンド 4** （UTC 2026-08-12T12:48:37Z、終了コード 0）

実行コマンド::

   git -C /tmp/maatlog-phase4-session2.wNEVwA/repo submodule update --init public

標準出力::

   Submodule path 'public': checked out '3a4be51b9459f1796ffc322b915174111cbd021f'

標準エラー出力::

   Submodule 'public' (https://github.com/usaturn/maatlog.git) registered for path 'public'
   Cloning into '/tmp/maatlog-phase4-session2.wNEVwA/repo/public'...

**コマンド 5** （UTC 2026-08-12T12:48:41Z、終了コード 0）

実行コマンド::

   ./scripts/ci/verify.sh full

標準出力::

   ============================= test session starts ==============================
   platform linux -- Python 3.14.4, pytest-9.1.1, pluggy-1.6.0 -- /tmp/maatlog-phase4-session2.wNEVwA/repo/.venv/bin/python
   cachedir: .pytest_cache
   rootdir: /tmp/maatlog-phase4-session2.wNEVwA/repo
   configfile: pyproject.toml
   testpaths: tests, tools/public_sync/tests
   collecting ... collected 489 items

   tests/acceptance/test_distribution.py::test_public_interfaces_are_documented PASSED [  0%]
   tests/acceptance/test_distribution.py::test_authoring_documents_myst_yaml_string_quoting PASSED [  0%]
   tests/acceptance/test_distribution.py::test_readme_covers_install_and_quickstart PASSED [  0%]
   tests/acceptance/test_distribution.py::test_wheel_contains_themes_and_package_data PASSED [  0%]
   tests/acceptance/test_distribution.py::test_sdist_exists_alongside_wheel PASSED [  1%]
   tests/acceptance/test_distribution.py::test_distribution_gate_rejects_parent_only_tooling[maatlog-0.1.0/sync/gitleaks.toml] PASSED [  1%]
   tests/acceptance/test_distribution.py::test_distribution_gate_rejects_parent_only_tooling[maatlog-0.1.0/tools/devenv_migration/tests/test_root_contract.py] PASSED [  1%]
   tests/acceptance/test_distribution.py::test_wheel_has_license_and_no_private_paths PASSED [  1%]
   tests/acceptance/test_distribution.py::test_sdist_has_license_and_no_private_paths PASSED [  1%]
   tests/acceptance/test_distribution.py::test_wheel_builds_acceptance_site PASSED [  2%]
   tests/acceptance/test_distribution.py::test_sdist_builds_acceptance_site PASSED [  2%]
   tests/acceptance/test_distribution.py::test_setup_metadata_declares_parallel_write_safe PASSED [  2%]
   tests/acceptance/test_distribution.py::test_extension_and_atom_share_distribution_version PASSED [  2%]
   tests/acceptance/test_mvp.py::test_a01_parser_parity PASSED              [  2%]
   tests/acceptance/test_mvp.py::test_a02_documents_coexist PASSED          [  3%]
   tests/acceptance/test_mvp.py::test_a03_unpublished_posts_are_excluded PASSED [  3%]
   tests/acceptance/test_mvp.py::test_a04_invalid_metadata_is_actionable PASSED [  3%]
   tests/acceptance/test_mvp.py::test_a05_four_taxonomies_are_navigable PASSED [  3%]
   tests/acceptance/test_mvp.py::test_a06_global_and_taxonomy_atom PASSED   [  3%]
   tests/acceptance/test_mvp.py::test_a07_cross_reference_integration PASSED [  4%]
   tests/acceptance/test_mvp.py::test_a08_html_and_dirhtml[html] PASSED     [  4%]
   tests/acceptance/test_mvp.py::test_a08_html_and_dirhtml[dirhtml] PASSED  [  4%]
   tests/acceptance/test_mvp.py::test_a09_default_theme PASSED              [  4%]
   tests/acceptance/test_mvp.py::test_a10_third_party_theme PASSED          [  4%]
   tests/acceptance/test_mvp.py::test_a11_theme_contract_errors PASSED      [  5%]
   tests/acceptance/test_mvp.py::test_a12_non_html_builders[text] PASSED    [  5%]
   tests/acceptance/test_mvp.py::test_a12_non_html_builders[latex] PASSED   [  5%]
   tests/integration/test_archives.py::test_archive_uses_builder_uri[html-blog/tag/sphinx.html-blog/tag/sphinx/page/2.html-sphinx/page/2.html-../../sphinx.html-../../one.html-../../../../two.html] PASSED [  5%]
   tests/integration/test_archives.py::test_archive_uses_builder_uri[dirhtml-blog/tag/sphinx/index.html-blog/tag/sphinx/page/2/index.html-page/2/-../../-../../../one/-../../../../../two/] PASSED [  5%]
   tests/integration/test_archives.py::test_all_posts_archive_paginates[html-blog.html-blog/page/2.html-blog/page/2.html-../../blog.html-blog/page/2.html-card_hrefs_page10-../../three.html] PASSED [  6%]
   tests/integration/test_archives.py::test_all_posts_archive_paginates[dirhtml-blog/index.html-blog/page/2/index.html-page/2/-../../-page/2/-card_hrefs_page11-../../../three/] PASSED [  6%]
   tests/integration/test_archives.py::test_empty_all_posts_archive_is_generated PASSED [  6%]
   tests/integration/test_archives.py::test_archive_root_collision_with_source_doc_fails PASSED [  6%]
   tests/integration/test_archives.py::test_source_page_survives_generated_docname_conflict PASSED [  6%]
   tests/integration/test_atom.py::test_global_and_taxonomy_feeds[html-https://example.com/docs/hello.html] PASSED [  7%]
   tests/integration/test_atom.py::test_global_and_taxonomy_feeds[dirhtml-https://example.com/docs/hello/] PASSED [  7%]
   tests/integration/test_atom.py::test_feed_limit_truncates_entries PASSED [  7%]
   tests/integration/test_atom.py::test_taxonomy_feed_preserves_global_published_order PASSED [  7%]
   tests/integration/test_atom.py::test_disabled_feeds_write_nothing PASSED [  7%]
   tests/integration/test_atom.py::test_empty_global_feed_when_no_published_posts PASSED [  8%]
   tests/integration/test_atom.py::test_parallel_atom_bytes_match_serial PASSED [  8%]
   tests/integration/test_authoring.py::test_rst_and_myst_produce_equal_posts PASSED [  8%]
   tests/integration/test_authoring.py::test_normal_documents_coexist_without_becoming_posts PASSED [  8%]
   tests/integration/test_authoring.py::test_rst_accepts_docinfo_immediately_after_document_title PASSED [  8%]
   tests/integration/test_authoring.py::test_rst_schema_diagnostics_keep_source_and_line[:maatlog-post: true\n:maatlog-slug: valid\n:maatlog-typo: value\n\nTitle\n=====\n-codes0-lines0] PASSED [  9%]
   tests/integration/test_authoring.py::test_rst_schema_diagnostics_keep_source_and_line[:maatlog-slug: orphan\n\nTitle\n=====\n-codes1-lines1] PASSED [  9%]
   tests/integration/test_authoring.py::test_rst_schema_diagnostics_keep_source_and_line[:maatlog-post: true\n\nBody without title.\n-codes2-lines2] PASSED [  9%]
   tests/integration/test_authoring.py::test_myst_sequences_reject_numbers_instead_of_stringifying_them PASSED [  9%]
   tests/integration/test_authoring.py::test_myst_rejects_a_quoted_text_post_marker PASSED [ 10%]
   tests/integration/test_authoring.py::test_myst_uses_final_source_after_later_source_read_listener PASSED [ 10%]
   tests/integration/test_authoring.py::test_myst_quoted_key_diagnostic_uses_parser_key_line PASSED [ 10%]
   tests/integration/test_authoring.py::test_myst_duplicate_key_diagnostic_uses_effective_value_line PASSED [ 10%]
   tests/integration/test_authoring.py::test_descendant_title_does_not_replace_missing_document_title PASSED [ 10%]
   tests/integration/test_authoring.py::test_url_excerpt_and_external_rules[maatlog-canonical-url: /relative-expected_codes0] PASSED [ 11%]
   tests/integration/test_authoring.py::test_url_excerpt_and_external_rules[maatlog-external-url: https://example.com/article-expected_codes1] PASSED [ 11%]
   tests/integration/test_authoring.py::test_url_excerpt_and_external_rules[maatlog-excerpt: '   '-expected_codes2] PASSED [ 11%]
   tests/integration/test_authoring.py::test_build_replaces_existing_domain_entry_by_docname PASSED [ 11%]
   tests/integration/test_builders.py::test_builder_capability[html-full-html] PASSED [ 11%]
   tests/integration/test_builders.py::test_builder_capability[dirhtml-full-html] PASSED [ 12%]
   tests/integration/test_builders.py::test_builder_capability[text-document-only] PASSED [ 12%]
   tests/integration/test_builders.py::test_builder_capability[singlehtml-partial-html] PASSED [ 12%]
   tests/integration/test_builders.py::test_document_only_builds_without_html_feature_failures[text] PASSED [ 12%]
   tests/integration/test_builders.py::test_document_only_builds_without_html_feature_failures[latex] PASSED [ 12%]
   tests/integration/test_builders.py::test_partial_html_warns_once_and_disables_html_features PASSED [ 13%]
   tests/integration/test_builders.py::test_partial_html_warning_sets_status_under_warningiserror PASSED [ 13%]
   tests/integration/test_builders.py::test_full_html_still_emits_archives_and_feeds PASSED [ 13%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[archive-filter-undefined] PASSED [ 13%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[archive-option-invalid] PASSED [ 13%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[bad-baseurl] PASSED [ 14%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[bad-theme] PASSED [ 14%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[config-invalid] PASSED [ 14%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[datetime-invalid] PASSED [ 14%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[datetime-order] PASSED [ 14%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[duplicate] PASSED [ 15%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[external-without-excerpt] PASSED [ 15%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[generated-docname-conflict] PASSED [ 15%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[invalid-image] PASSED [ 15%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[invalid-slug] PASSED [ 15%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[invalid-url] PASSED [ 16%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[metadata-type] PASSED [ 16%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[metadata-value] PASSED [ 16%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[missing-image] PASSED [ 16%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[required-slug] PASSED [ 16%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[source-date-epoch-invalid] PASSED [ 17%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[taxonomy-id-invalid] PASSED [ 17%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[theme-base-not-inherited] PASSED [ 17%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[theme-block-missing] PASSED [ 17%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[theme-manifest-missing] PASSED [ 17%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[theme-template-missing] PASSED [ 18%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[undefined-tag] PASSED [ 18%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[unknown-key] PASSED [ 18%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[without-post] PASSED [ 18%]
   tests/integration/test_diagnostics.py::test_unit_fatal_raise_satisfies_format_diagnostic_contract[maatlog.domain.merge-conflict-docname-merge] PASSED [ 19%]
   tests/integration/test_diagnostics.py::test_unit_fatal_raise_satisfies_format_diagnostic_contract[maatlog.theme.manifest-invalid-api-manifest] PASSED [ 19%]
   tests/integration/test_diagnostics.py::test_unit_fatal_raise_satisfies_format_diagnostic_contract[maatlog.theme.stylesheet-missing-stylesheet-stylesheet] PASSED [ 19%]
   tests/integration/test_diagnostics.py::test_unit_fatal_raise_satisfies_format_diagnostic_contract[maatlog.archive.output-unsafe-path-archive-unsafe] PASSED [ 19%]
   tests/integration/test_diagnostics.py::test_unit_fatal_raise_satisfies_format_diagnostic_contract[maatlog.feed.output-unsafe-path-feed-unsafe] PASSED [ 19%]
   tests/integration/test_diagnostics.py::test_unit_fatal_raise_satisfies_format_diagnostic_contract[maatlog.feed.xml-invalid-path-feed-xml] PASSED [ 20%]
   tests/integration/test_diagnostics.py::test_unit_fatal_raise_satisfies_format_diagnostic_contract[maatlog.feed.render-failed-feeds-feed-render] PASSED [ 20%]
   tests/integration/test_diagnostics.py::test_fatal_code_inventory_is_covered PASSED [ 20%]
   tests/integration/test_diagnostics.py::test_fatal_inventory_covers_production_codes PASSED [ 20%]
   tests/integration/test_diagnostics.py::test_multi_error_order_is_deterministic PASSED [ 20%]
   tests/integration/test_diagnostics.py::test_userinfo_is_redacted_in_url_diagnostic PASSED [ 21%]
   tests/integration/test_diagnostics.py::test_userinfo_is_redacted_for_invalid_baseurl PASSED [ 21%]
   tests/integration/test_diagnostics.py::test_long_diagnostic_value_is_truncated_in_format PASSED [ 21%]
   tests/integration/test_diagnostics.py::test_fatal_failure_does_not_require_warning_as_error PASSED [ 21%]
   tests/integration/test_diagnostics.py::test_valid_project_builds_clean PASSED [ 21%]
   tests/integration/test_domain.py::test_domain_published_posts_returns_rebuilt_snapshot PASSED [ 22%]
   tests/integration/test_domain.py::test_domain_index_matches_direct_build PASSED [ 22%]
   tests/integration/test_domain.py::test_rebuild_index_includes_all_slugs_including_drafts PASSED [ 22%]
   tests/integration/test_domain.py::test_clear_doc_removes_post_before_reindex PASSED [ 22%]
   tests/integration/test_domain.py::test_purge_removes_post_before_reindex PASSED [ 22%]
   tests/integration/test_domain.py::test_merge_rejects_different_values_for_same_docname PASSED [ 23%]
   tests/integration/test_domain.py::test_merge_identical_values_is_idempotent PASSED [ 23%]
   tests/integration/test_domain.py::test_merge_imports_worker_only_docnames PASSED [ 23%]
   tests/integration/test_domain.py::test_finalize_builds_published_snapshot PASSED [ 23%]
   tests/integration/test_domain.py::test_note_post_and_clear_doc_invalidate_stored_index PASSED [ 23%]
   tests/integration/test_domain.py::test_finalize_recomputes_publication_status_with_build_time PASSED [ 24%]
   tests/integration/test_domain.py::test_finalize_rejects_generated_docname_conflict PASSED [ 24%]
   tests/integration/test_domain.py::test_finalize_runs_during_sphinx_build PASSED [ 24%]
   tests/integration/test_html_metadata.py::test_internal_post_head PASSED  [ 24%]
   tests/integration/test_html_metadata.py::test_external_post_only_renders_summary PASSED [ 24%]
   tests/integration/test_html_metadata.py::test_explicit_canonical_url PASSED [ 25%]
   tests/integration/test_html_metadata.py::test_feeds_disabled_omits_atom_discovery PASSED [ 25%]
   tests/integration/test_html_metadata.py::test_missing_baseurl_fails_when_feeds_enabled PASSED [ 25%]
   tests/integration/test_html_metadata.py::test_archive_head_includes_site_feed PASSED [ 25%]
   tests/integration/test_html_metadata.py::test_feed_bodies_are_complete_on_unchanged_incremental_rebuild PASSED [ 25%]
   tests/integration/test_html_metadata.py::test_missing_internal_body_record_is_fatal PASSED [ 26%]
   tests/integration/test_images.py::test_image_is_validated_and_registered PASSED [ 26%]
   tests/integration/test_images.py::test_representative_image_enters_sphinx_pipeline PASSED [ 26%]
   tests/integration/test_images.py::test_invalid_image_fails[missing.png-maatlog.image.missing] PASSED [ 26%]
   tests/integration/test_images.py::test_invalid_image_fails[https://example.com/cover.png-maatlog.image.invalid] PASSED [ 26%]
   tests/integration/test_images.py::test_invalid_image_fails[https://[-maatlog.image.invalid] PASSED [ 27%]
   tests/integration/test_images.py::test_invalid_image_fails[bad%00.png-maatlog.image.invalid] PASSED [ 27%]
   tests/integration/test_images.py::test_invalid_image_fails[images/cover.png?size=large-maatlog.image.invalid] PASSED [ 27%]
   tests/integration/test_images.py::test_invalid_image_fails[images/cover.png#hero-maatlog.image.invalid] PASSED [ 27%]
   tests/integration/test_images.py::test_invalid_image_fails[/absolute.png-maatlog.image.invalid] PASSED [ 28%]
   tests/integration/test_images.py::test_invalid_image_fails[../../outside.png-maatlog.image.invalid] PASSED [ 28%]
   tests/integration/test_images.py::test_invalid_image_fails[images-maatlog.image.missing] PASSED [ 28%]
   tests/integration/test_images.py::test_image_symlink_cannot_escape_source_root PASSED [ 28%]
   tests/integration/test_images.py::test_internal_image_symlink_is_rejected[file] PASSED [ 28%]
   tests/integration/test_images.py::test_internal_image_symlink_is_rejected[directory] PASSED [ 29%]
   tests/integration/test_images.py::test_unpublished_representative_image_is_copied_in_parallel[1] PASSED [ 29%]
   tests/integration/test_images.py::test_unpublished_representative_image_is_copied_in_parallel[4] PASSED [ 29%]
   tests/integration/test_images.py::test_official_post_cards_render_decorative_image PASSED [ 29%]
   tests/integration/test_incremental.py::test_incremental_delete_matches_clean_build PASSED [ 29%]
   tests/integration/test_incremental.py::test_incremental_change_matches_clean_build PASSED [ 30%]
   tests/integration/test_incremental.py::test_incremental_add_matches_clean_build PASSED [ 30%]
   tests/integration/test_incremental.py::test_publication_status_recomputed_at_finalize_without_source_change PASSED [ 30%]
   tests/integration/test_parallel.py::test_parallel_read_matches_serial PASSED [ 30%]
   tests/integration/test_parallel.py::test_parallel_read_matches_serial_j2 PASSED [ 30%]
   tests/integration/test_parallel.py::test_parallel_duplicate_slug_fails PASSED [ 31%]
   tests/integration/test_parallel.py::test_parallel_archive_cards_match_serial PASSED [ 31%]
   tests/integration/test_post_list.py::test_post_list_filters_and_limits PASSED [ 31%]
   tests/integration/test_post_list.py::test_post_list_empty_renders_empty_component PASSED [ 31%]
   tests/integration/test_post_list.py::test_post_list_non_html_bullet_list PASSED [ 31%]
   tests/integration/test_post_list.py::test_post_list_non_html_internal_titles_are_references PASSED [ 32%]
   tests/integration/test_post_list.py::test_post_list_unknown_option_fails PASSED [ 32%]
   tests/integration/test_post_list.py::test_post_list_invalid_options[:tags:\n-maatlog.archive.option-invalid-tags] PASSED [ 32%]
   tests/integration/test_post_list.py::test_post_list_invalid_options[:tags: Not_Valid\n-maatlog.archive.option-invalid-tags] PASSED [ 32%]
   tests/integration/test_post_list.py::test_post_list_invalid_options[:month: 2026-13\n-maatlog.archive.option-invalid-month] PASSED [ 32%]
   tests/integration/test_post_list.py::test_post_list_invalid_options[:limit: 0\n-maatlog.archive.option-invalid-limit] PASSED [ 33%]
   tests/integration/test_post_list.py::test_post_list_invalid_options[:limit: no\n-maatlog.archive.option-invalid-limit] PASSED [ 33%]
   tests/integration/test_post_list.py::test_post_list_undefined_allowlist_id PASSED [ 33%]
   tests/integration/test_post_list.py::test_post_list_undefined_category_message_uses_singular PASSED [ 33%]
   tests/integration/test_post_list.py::test_post_page_has_neighbors_and_sidebar PASSED [ 33%]
   tests/integration/test_post_list.py::test_archive_sidebar_has_taxonomies PASSED [ 34%]
   tests/integration/test_references.py::test_archive_docname_matches_plan04_scheme PASSED [ 34%]
   tests/integration/test_references.py::test_post_and_taxonomy_roles_resolve PASSED [ 34%]
   tests/integration/test_references.py::test_non_html_taxonomy_role_becomes_label PASSED [ 34%]
   tests/integration/test_references.py::test_unpublished_post_resolves_but_stays_out_of_inventory PASSED [ 34%]
   tests/integration/test_references.py::test_python_domain_interop PASSED  [ 35%]
   tests/integration/test_references.py::test_get_objects_covers_five_types PASSED [ 35%]
   tests/integration/test_references.py::test_missing_reference_returns_none PASSED [ 35%]
   tests/integration/test_stale_outputs.py::test_stale_owned_page_is_removed_after_success PASSED [ 35%]
   tests/integration/test_stale_outputs.py::test_unowned_file_is_never_removed PASSED [ 35%]
   tests/integration/test_stale_outputs.py::test_safe_owned_path_rejects_absolute_and_parent PASSED [ 36%]
   tests/integration/test_stale_outputs.py::test_safe_owned_path_rejects_symlink PASSED [ 36%]
   tests/integration/test_stale_outputs.py::test_commit_rejects_intermediate_directory_symlink[False] PASSED [ 36%]
   tests/integration/test_stale_outputs.py::test_commit_rejects_intermediate_directory_symlink[True] PASSED [ 36%]
   tests/integration/test_stale_outputs.py::test_commit_does_not_remove_unowned_or_outside PASSED [ 37%]
   tests/integration/test_stale_outputs.py::test_stale_owned_feed_is_removed_after_success PASSED [ 37%]
   tests/integration/test_stale_outputs.py::test_disabling_feeds_removes_previous_owned_feeds PASSED [ 37%]
   tests/integration/test_stale_outputs.py::test_feed_cleanup_never_removes_page_outputs PASSED [ 37%]
   tests/integration/test_themes.py::test_base_theme_contract PASSED        [ 37%]
   tests/integration/test_themes.py::test_base_theme_external_post_shows_excerpt_not_body PASSED [ 38%]
   tests/integration/test_themes.py::test_validate_selected_theme_accepts_maatlog_base PASSED [ 38%]
   tests/integration/test_themes.py::test_base_theme_package_data_on_disk PASSED [ 38%]
   tests/integration/test_themes.py::test_default_theme_is_usable_without_options PASSED [ 38%]
   tests/integration/test_themes.py::test_default_theme_package_data_on_disk PASSED [ 38%]
   tests/integration/test_themes.py::test_inherits_base_third_party_theme_is_accepted PASSED [ 39%]
   tests/integration/test_themes.py::test_standalone_third_party_theme_is_accepted PASSED [ 39%]
   tests/integration/test_themes.py::test_invalid_third_party_theme_fails[missing-manifest-maatlog.theme.manifest-missing] PASSED [ 39%]
   tests/integration/test_themes.py::test_invalid_third_party_theme_fails[incompatible-maatlog.theme.api-incompatible] PASSED [ 39%]
   tests/integration/test_themes.py::test_invalid_third_party_theme_fails[missing-block-maatlog.theme.block-missing] PASSED [ 39%]
   tests/integration/test_themes.py::test_invalid_third_party_theme_fails[base-not-inherited-maatlog.theme.base-not-inherited] PASSED [ 40%]
   tests/integration/test_themes.py::test_invalid_third_party_theme_fails[missing-templates-maatlog.theme.template-missing] PASSED [ 40%]
   tests/test_extension.py::test_setup_registers_domain_and_myst PASSED     [ 40%]
   tests/test_extension.py::test_setup_registers_config_values_and_validation_handler PASSED [ 40%]
   tests/test_extension.py::test_initialize_build_time_keeps_one_build_local_value PASSED [ 40%]
   tests/test_extension.py::test_inject_sets_empty_maatlog_when_missing_for_non_post PASSED [ 41%]
   tests/test_extension.py::test_inject_preserves_preseeded_maatlog_archive_context_for_non_post PASSED [ 41%]
   tests/unit/test_archives.py::test_archive_docnames PASSED                [ 41%]
   tests/unit/test_archives.py::test_filters_or_within_axis_and_across_axes PASSED [ 41%]
   tests/unit/test_archives.py::test_filter_empty_means_no_constraint PASSED [ 41%]
   tests/unit/test_archives.py::test_filter_month_exact_uses_timezone PASSED [ 42%]
   tests/unit/test_archives.py::test_page_one_has_no_alias PASSED           [ 42%]
   tests/unit/test_archives.py::test_paginate_empty_yields_single_empty_page PASSED [ 42%]
   tests/unit/test_archives.py::test_project_archives_all_posts_even_when_empty PASSED [ 42%]
   tests/unit/test_archives.py::test_project_archives_skips_empty_taxonomy_and_paginates PASSED [ 42%]
   tests/unit/test_archives.py::test_project_archives_uses_configured_labels PASSED [ 43%]
   tests/unit/test_archives.py::test_check_generated_docnames_rejects_source_collision PASSED [ 43%]
   tests/unit/test_archives.py::test_check_generated_docnames_rejects_internal_duplicates PASSED [ 43%]
   tests/unit/test_archives.py::test_check_generated_docnames_accepts_unused_names PASSED [ 43%]
   tests/unit/test_clock.py::test_source_date_epoch_is_preferred_without_reading_system_clock PASSED [ 43%]
   tests/unit/test_clock.py::test_system_clock_is_read_once_when_source_date_epoch_is_absent PASSED [ 44%]
   tests/unit/test_clock.py::test_invalid_source_date_epoch_uses_dedicated_diagnostic_code PASSED [ 44%]
   tests/unit/test_config.py::test_config_defaults PASSED                   [ 44%]
   tests/unit/test_config.py::test_invalid_values_are_aggregated PASSED     [ 44%]
   tests/unit/test_config.py::test_feed_taxonomies_are_stably_deduplicated PASSED [ 44%]
   tests/unit/test_config.py::test_taxonomy_mapping_invalid_keys_and_labels_are_aggregated PASSED [ 45%]
   tests/unit/test_config.py::test_archive_docname_rejects_empty_path_segments PASSED [ 45%]
   tests/unit/test_config.py::test_config_copies_taxonomy_mappings_to_immutable_mappings PASSED [ 45%]
   tests/unit/test_config.py::test_config_is_a_frozen_pydantic_model PASSED [ 45%]
   tests/unit/test_config.py::test_config_forbids_extra_fields PASSED       [ 46%]
   tests/unit/test_errors.py::test_build_error_sorts_diagnostics_by_source_line_and_code PASSED [ 46%]
   tests/unit/test_errors.py::test_diagnostic_is_a_frozen_pydantic_model PASSED [ 46%]
   tests/unit/test_errors.py::test_diagnostic_forbids_extra_fields PASSED   [ 46%]
   tests/unit/test_errors.py::test_format_location_includes_line_when_present PASSED [ 46%]
   tests/unit/test_errors.py::test_format_diagnostic_contract_with_all_fields PASSED [ 47%]
   tests/unit/test_errors.py::test_format_diagnostic_omits_absent_optional_parts PASSED [ 47%]
   tests/unit/test_errors.py::test_safe_value_redacts_userinfo_and_truncates PASSED [ 47%]
   tests/unit/test_errors.py::test_redact_userinfo_in_text_preserves_urls_without_credentials PASSED [ 47%]
   tests/unit/test_errors.py::test_build_error_message_uses_format_diagnostic PASSED [ 47%]
   tests/unit/test_feeds.py::test_serialize_has_xml_declaration_and_atom_namespace PASSED [ 48%]
   tests/unit/test_feeds.py::test_feed_metadata_elements PASSED             [ 48%]
   tests/unit/test_feeds.py::test_empty_feed_updated_uses_build_time PASSED [ 48%]
   tests/unit/test_feeds.py::test_feed_updated_is_newest_entry_published PASSED [ 48%]
   tests/unit/test_feeds.py::test_feed_limit_truncates_published_sequence PASSED [ 48%]
   tests/unit/test_feeds.py::test_external_entry_uses_excerpt_not_source_body PASSED [ 49%]
   tests/unit/test_feeds.py::test_internal_entry_uses_body_and_absolutizes_urls PASSED [ 49%]
   tests/unit/test_feeds.py::test_entry_authors_use_display_names PASSED    [ 49%]
   tests/unit/test_feeds.py::test_entry_without_authors_omits_author_elements PASSED [ 49%]
   tests/unit/test_feeds.py::test_canonical_url_is_entry_id PASSED          [ 49%]
   tests/unit/test_feeds.py::test_datetime_keeps_offset_and_optional_microseconds PASSED [ 50%]
   tests/unit/test_feeds.py::test_atom_is_byte_deterministic PASSED         [ 50%]
   tests/unit/test_feeds.py::test_feed_title_and_author_helpers PASSED      [ 50%]
   tests/unit/test_feeds.py::test_content_html_is_xml_escaped_once PASSED   [ 50%]
   tests/unit/test_feeds.py::test_external_excerpt_special_chars_not_double_escaped PASSED [ 50%]
   tests/unit/test_metadata.py::test_internal_adapter_values_are_frozen_pydantic_models PASSED [ 51%]
   tests/unit/test_metadata.py::test_extract_post_normalizes_and_stably_deduplicates_rst_lists PASSED [ 51%]
   tests/unit/test_metadata.py::test_extract_post_rejects_ids_absent_from_configured_taxonomy PASSED [ 51%]
   tests/unit/test_model.py::test_publication_status[None-None-draft] PASSED [ 51%]
   tests/unit/test_model.py::test_publication_status[2026-08-02T00:00:00Z-None-scheduled] PASSED [ 51%]
   tests/unit/test_model.py::test_publication_status[2026-08-01T00:00:00Z-None-published] PASSED [ 52%]
   tests/unit/test_model.py::test_publication_status[2026-07-01T00:00:00Z-2026-08-01T00:00:00Z-expired] PASSED [ 52%]
   tests/unit/test_model.py::test_optional_datetime_keeps_none PASSED       [ 52%]
   tests/unit/test_model.py::test_parse_datetime_exposes_the_datetime_parser_contract PASSED [ 52%]
   tests/unit/test_model.py::test_optional_datetime_keeps_explicit_offset PASSED [ 52%]
   tests/unit/test_model.py::test_optional_datetime_assigns_configured_timezone_to_naive_input PASSED [ 53%]
   tests/unit/test_model.py::test_optional_datetime_rejects_ambiguous_and_nonexistent_local_times[2026-10-25T02:30:00] PASSED [ 53%]
   tests/unit/test_model.py::test_optional_datetime_rejects_ambiguous_and_nonexistent_local_times[2026-03-29T02:30:00] PASSED [ 53%]
   tests/unit/test_model.py::test_publication_status_rejects_expiry_without_publication PASSED [ 53%]
   tests/unit/test_model.py::test_publication_status_rejects_expiry_at_or_before_publication PASSED [ 53%]
   tests/unit/test_model.py::test_post_is_a_frozen_pydantic_authoring_record PASSED [ 54%]
   tests/unit/test_model.py::test_post_forbids_extra_fields PASSED          [ 54%]
   tests/unit/test_model.py::test_post_rejects_naive_stored_datetimes[published_at] PASSED [ 54%]
   tests/unit/test_model.py::test_post_rejects_naive_stored_datetimes[expires_at] PASSED [ 54%]
   tests/unit/test_navigation.py::test_neighbors_skip_unpublished PASSED    [ 55%]
   tests/unit/test_navigation.py::test_neighbors_boundaries PASSED          [ 55%]
   tests/unit/test_navigation.py::test_neighbors_unknown_slug PASSED        [ 55%]
   tests/unit/test_navigation.py::test_neighbors_stable_for_same_timestamp PASSED [ 55%]
   tests/unit/test_navigation.py::test_taxonomy_navigation_sorts_labels_and_months_desc PASSED [ 55%]
   tests/unit/test_taxonomy.py::test_domain_index_is_stable_and_uses_site_timezone PASSED [ 56%]
   tests/unit/test_taxonomy.py::test_domain_index_ignores_input_mapping_order PASSED [ 56%]
   tests/unit/test_taxonomy.py::test_duplicate_slug_reports_all_locations PASSED [ 56%]
   tests/unit/test_taxonomy.py::test_published_snapshot_excludes_non_published PASSED [ 56%]
   tests/unit/test_taxonomy.py::test_auto_register_uses_id_as_label_for_open_taxonomies PASSED [ 56%]
   tests/unit/test_taxonomy.py::test_allowlist_uses_configured_labels_and_only_used_ids PASSED [ 57%]
   tests/unit/test_taxonomy.py::test_allowlist_rejects_undefined_taxonomy_ids PASSED [ 57%]
   tests/unit/test_taxonomy.py::test_month_axis_uses_site_timezone_boundary PASSED [ 57%]
   tests/unit/test_taxonomy.py::test_published_sort_key_orders_newest_then_slug_then_docname PASSED [ 57%]
   tests/unit/test_taxonomy.py::test_domain_index_is_frozen_pydantic_model PASSED [ 57%]
   tests/unit/test_theme_api.py::test_invalid_manifest[manifest0-maatlog.theme.manifest-invalid] PASSED [ 58%]
   tests/unit/test_theme_api.py::test_invalid_manifest[manifest1-maatlog.theme.api-incompatible] PASSED [ 58%]
   tests/unit/test_theme_api.py::test_invalid_manifest[manifest2-maatlog.theme.api-incompatible] PASSED [ 58%]
   tests/unit/test_theme_api.py::test_invalid_manifest[manifest3-maatlog.theme.manifest-invalid] PASSED [ 58%]
   tests/unit/test_theme_api.py::test_manifest_invalid_diagnostic_includes_theme_chain_and_core PASSED [ 58%]
   tests/unit/test_theme_api.py::test_api_incompatible_diagnostic_includes_theme_chain_core_and_theme_api PASSED [ 59%]
   tests/unit/test_theme_api.py::test_valid_manifest_inherits_base PASSED   [ 59%]
   tests/unit/test_theme_api.py::test_valid_manifest_standalone PASSED      [ 59%]
   tests/unit/test_theme_api.py::test_core_is_compatible_with_equal_or_lower_minor PASSED [ 59%]
   tests/unit/test_theme_api.py::test_load_maatlog_section_reads_toml PASSED [ 59%]
   tests/unit/test_theme_api.py::test_load_maatlog_section_requires_table PASSED [ 60%]
   tests/unit/test_theme_api.py::test_validate_selected_theme_hard_fails_missing_manifest PASSED [ 60%]
   tests/unit/test_theme_api.py::test_theme_models_are_frozen_pydantic PASSED [ 60%]
   tests/unit/test_theme_api.py::test_required_contract_constants PASSED    [ 60%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[] PASSED              [ 60%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[/docs] PASSED         [ 61%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[ftp://example.com] PASSED [ 61%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[https://u:p@example.com] PASSED [ 61%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[https://example.com/#x] PASSED [ 61%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[https://example.com/?q=1] PASSED [ 61%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[https://example.com#frag] PASSED [ 62%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[not-a-url] PASSED     [ 62%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[http://] PASSED       [ 62%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[None] PASSED          [ 62%]
   tests/unit/test_urls.py::test_invalid_baseurl_redacts_userinfo_in_diagnostic PASSED [ 62%]
   tests/unit/test_urls.py::test_invalid_baseurl_redacts_userinfo_with_invalid_port PASSED [ 63%]
   tests/unit/test_urls.py::test_validate_baseurl_normalizes_trailing_slash[https://example.com-https://example.com/] PASSED [ 63%]
   tests/unit/test_urls.py::test_validate_baseurl_normalizes_trailing_slash[https://example.com/-https://example.com/] PASSED [ 63%]
   tests/unit/test_urls.py::test_validate_baseurl_normalizes_trailing_slash[https://example.com/docs-https://example.com/docs/] PASSED [ 63%]
   tests/unit/test_urls.py::test_validate_baseurl_normalizes_trailing_slash[https://example.com/docs/-https://example.com/docs/] PASSED [ 64%]
   tests/unit/test_urls.py::test_validate_baseurl_normalizes_trailing_slash[http://example.com:8080/blog-http://example.com:8080/blog/] PASSED [ 64%]
   tests/unit/test_urls.py::test_post_url_roles PASSED                      [ 64%]
   tests/unit/test_urls.py::test_post_url_roles_prefer_explicit_canonical PASSED [ 64%]
   tests/unit/test_urls.py::test_absolute_page_url_joins_with_urllib_not_os_path PASSED [ 64%]
   tests/unit/test_urls.py::test_absolute_page_url_accepts_base_without_trailing_slash PASSED [ 65%]
   tests/unit/test_urls.py::test_absolutize_url_roles[#section-https://example.com/blog/post/-https://example.com/blog/post/#section] PASSED [ 65%]
   tests/unit/test_urls.py::test_absolutize_url_roles[images/cover.png-https://example.com/blog/post/-https://example.com/blog/post/images/cover.png] PASSED [ 65%]
   tests/unit/test_urls.py::test_absolutize_url_roles[../other.html-https://example.com/blog/post/-https://example.com/blog/other.html] PASSED [ 65%]
   tests/unit/test_urls.py::test_absolutize_url_roles[https://cdn.example/a.png-https://example.com/blog/post/-https://cdn.example/a.png] PASSED [ 65%]
   tests/unit/test_urls.py::test_absolutize_url_roles[mailto:author@example.com-https://example.com/blog/post/-mailto:author@example.com] PASSED [ 66%]
   tests/unit/test_urls.py::test_absolutize_url_roles[tel:+1-555-0100-https://example.com/blog/post/-tel:+1-555-0100] PASSED [ 66%]
   tests/unit/test_urls.py::test_absolutize_url_roles[data:text/plain;base64,SGVsbG8=-https://example.com/blog/post/-data:text/plain;base64,SGVsbG8=] PASSED [ 66%]
   tests/unit/test_urls.py::test_absolutize_fragment_urls_rewrites_href_and_src_only PASSED [ 66%]
   tests/unit/test_urls.py::test_absolutize_fragment_urls_preserves_text_and_comments PASSED [ 66%]
   tests/unit/test_urls.py::test_redact_url_strips_userinfo PASSED          [ 67%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_accepts_existing_regular_file PASSED [ 67%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[missing.png-maatlog.image.missing] PASSED [ 67%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[https://example.com/cover.png-maatlog.image.invalid] PASSED [ 67%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[https://[-maatlog.image.invalid] PASSED [ 67%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[bad%00.png-maatlog.image.invalid] PASSED [ 68%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[images/cover.png?size=large-maatlog.image.invalid] PASSED [ 68%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[images/cover.png#hero-maatlog.image.invalid] PASSED [ 68%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[/absolute.png-maatlog.image.invalid] PASSED [ 68%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[../../outside.png-maatlog.image.invalid] PASSED [ 68%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[images-maatlog.image.missing] PASSED [ 69%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[-maatlog.image.invalid] PASSED [ 69%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_escape_symlink PASSED [ 69%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_internal_symlinks[file] PASSED [ 69%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_internal_symlinks[directory] PASSED [ 69%]
   tests/unit/test_views.py::test_empty_context_has_all_public_keys PASSED  [ 70%]
   tests/unit/test_views.py::test_empty_context_defaults PASSED             [ 70%]
   tests/unit/test_views.py::test_external_post_does_not_expose_body_html PASSED [ 70%]
   tests/unit/test_views.py::test_internal_post_keeps_body_html PASSED      [ 70%]
   tests/unit/test_views.py::test_build_post_context_sets_page_kind PASSED  [ 70%]
   tests/unit/test_views.py::test_as_template_mapping_preserves_public_key_order PASSED [ 71%]
   tools/public_sync/tests/test_ack.py::test_ack_stages_only_the_new_public_gitlink PASSED [ 71%]
   tools/public_sync/tests/test_ack.py::test_ack_when_parent_shared_matches_public_p1 PASSED [ 71%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_unimported_shared_differences PASSED [ 71%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_shared_to_public_owned_rename PASSED [ 71%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_dirty_parent PASSED [ 72%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_dirty_public_checkout PASSED [ 72%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_non_fast_forward PASSED [ 72%]
   tools/public_sync/tests/test_ack.py::test_ack_nothing_when_p0_equals_p1 PASSED [ 72%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_unclassified_parent_paths PASSED [ 73%]
   tools/public_sync/tests/test_bootstrap_export.py::test_unborn_public_fixture_is_unborn PASSED [ 73%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_stages_shared_files_without_committing PASSED [ 73%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_does_not_invent_optional_public_files PASSED [ 73%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_cli_prints_contract PASSED [ 73%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_destination_with_commit PASSED [ 74%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_dirty_destination_untracked PASSED [ 74%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_wrong_remote PASSED [ 74%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_non_absolute_destination PASSED [ 74%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_destination_inside_parent PASSED [ 74%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_non_git_directory PASSED [ 75%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_reports_modified_destination_after_scanner_failure PASSED [ 75%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_cli_maps_parent_head_failure_to_environment PASSED [ 75%]
   tools/public_sync/tests/test_cli.py::test_status_synchronized_prints_json_and_exits_zero PASSED [ 75%]
   tools/public_sync/tests/test_cli.py::test_status_export_required_exits_two PASSED [ 75%]
   tools/public_sync/tests/test_cli.py::test_status_ci_export_required_exits_zero PASSED [ 76%]
   tools/public_sync/tests/test_cli.py::test_status_ci_import_required_exits_two PASSED [ 76%]
   tools/public_sync/tests/test_cli.py::test_status_import_required_exits_two PASSED [ 76%]
   tools/public_sync/tests/test_cli.py::test_status_public_only_next_action_is_ack PASSED [ 76%]
   tools/public_sync/tests/test_cli.py::test_status_unclassified_before_remote_has_null_refs PASSED [ 76%]
   tools/public_sync/tests/test_cli.py::test_status_environment_error_exits_four_without_traceback PASSED [ 77%]
   tools/public_sync/tests/test_cli.py::test_import_unsafe_sync_error_exits_three PASSED [ 77%]
   tools/public_sync/tests/test_cli.py::test_import_ack_required_exits_two PASSED [ 77%]
   tools/public_sync/tests/test_cli.py::test_import_merge_conflict_exits_three PASSED [ 77%]
   tools/public_sync/tests/test_cli.py::test_successful_operation_prints_one_json_object[import] PASSED [ 77%]
   tools/public_sync/tests/test_cli.py::test_successful_operation_prints_one_json_object[export] PASSED [ 78%]
   tools/public_sync/tests/test_cli.py::test_successful_operation_prints_one_json_object[ack] PASSED [ 78%]
   tools/public_sync/tests/test_cli.py::test_export_cli_no_remote_mutation_and_cleanup_hint PASSED [ 78%]
   tools/public_sync/tests/test_cli.py::test_ack_cli_no_remote_mutation PASSED [ 78%]
   tools/public_sync/tests/test_cli.py::test_export_existing_worktree_cli_stderr_names_owner PASSED [ 78%]
   tools/public_sync/tests/test_cli.py::test_export_cli_post_create_failure_leaves_worktree_and_cleanup_on_stderr PASSED [ 79%]
   tools/public_sync/tests/test_export.py::test_export_preserves_public_owned_files_and_remote PASSED [ 79%]
   tools/public_sync/tests/test_export.py::test_export_stages_shared_file_deletion PASSED [ 79%]
   tools/public_sync/tests/test_export.py::test_export_reports_non_ascii_staged_paths PASSED [ 79%]
   tools/public_sync/tests/test_export.py::test_export_parity_failure_names_the_dropped_path PASSED [ 79%]
   tools/public_sync/tests/test_export.py::test_export_refuses_when_public_advanced PASSED [ 80%]
   tools/public_sync/tests/test_export.py::test_export_rejects_dirty_parent PASSED [ 80%]
   tools/public_sync/tests/test_export.py::test_export_rejects_dirty_public_checkout PASSED [ 80%]
   tools/public_sync/tests/test_export.py::test_export_rejects_unclassified_parent_paths PASSED [ 80%]
   tools/public_sync/tests/test_export.py::test_export_existing_worktree_path_names_public_owner PASSED [ 80%]
   tools/public_sync/tests/test_export.py::test_export_leaves_worktree_when_post_create_step_fails PASSED [ 81%]
   tools/public_sync/tests/test_git.py::test_reads_matching_gitlink_checkout_and_remote PASSED [ 81%]
   tools/public_sync/tests/test_git.py::test_rejects_wrong_remote PASSED    [ 81%]
   tools/public_sync/tests/test_git.py::test_rejects_dirty_public_checkout PASSED [ 81%]
   tools/public_sync/tests/test_git.py::test_rejects_attached_public_head PASSED [ 82%]
   tools/public_sync/tests/test_git.py::test_gitlink_oid_parses_submodule_entry PASSED [ 82%]
   tools/public_sync/tests/test_git.py::test_gitlink_oid_parses_a_path_containing_a_space PASSED [ 82%]
   tools/public_sync/tests/test_git.py::test_gitlink_oid_rejects_regular_tree_entry PASSED [ 82%]
   tools/public_sync/tests/test_git.py::test_read_public_refs_fetches_advanced_main PASSED [ 82%]
   tools/public_sync/tests/test_git.py::test_is_ancestor_detects_fast_forward PASSED [ 83%]
   tools/public_sync/tests/test_git.py::test_symbolic_ref_detached_returns_one PASSED [ 83%]
   tools/public_sync/tests/test_git.py::test_symbolic_ref_on_branch_returns_zero PASSED [ 83%]
   tools/public_sync/tests/test_git.py::test_symbolic_ref_invalid_repo_returns_128 PASSED [ 83%]
   tools/public_sync/tests/test_git.py::test_ensure_clean_rejects_dirty_parent PASSED [ 83%]
   tools/public_sync/tests/test_git.py::test_add_worktree_and_stage_gitlink PASSED [ 84%]
   tools/public_sync/tests/test_import.py::test_import_prepares_only_a_local_parent_worktree PASSED [ 84%]
   tools/public_sync/tests/test_import.py::test_import_conflict_creates_no_branch_or_worktree PASSED [ 84%]
   tools/public_sync/tests/test_import.py::test_import_public_only_changes_require_ack PASSED [ 84%]
   tools/public_sync/tests/test_import.py::test_import_rejects_dirty_parent PASSED [ 84%]
   tools/public_sync/tests/test_import.py::test_import_rejects_dirty_public_checkout PASSED [ 85%]
   tools/public_sync/tests/test_import.py::test_import_rejects_unclassified_parent_paths_before_remote PASSED [ 85%]
   tools/public_sync/tests/test_import.py::test_import_uses_origin_main_for_parent_snapshot_and_worktree PASSED [ 85%]
   tools/public_sync/tests/test_import.py::test_import_rejects_non_fast_forward_as_unsafe PASSED [ 85%]
   tools/public_sync/tests/test_import.py::test_import_rejects_shared_file_ignored_by_parent PASSED [ 85%]
   tools/public_sync/tests/test_import.py::test_import_reports_non_ascii_staged_paths PASSED [ 86%]
   tools/public_sync/tests/test_manifest.py::test_repository_manifest_classifies_exact_paths PASSED [ 86%]
   tools/public_sync/tests/test_manifest.py::test_rejects_unsafe_path[../secret] PASSED [ 86%]
   tools/public_sync/tests/test_manifest.py::test_rejects_unsafe_path[/absolute] PASSED [ 86%]
   tools/public_sync/tests/test_manifest.py::test_rejects_unsafe_path[src/../secret] PASSED [ 86%]
   tools/public_sync/tests/test_manifest.py::test_rejects_unsafe_path[.] PASSED [ 87%]
   tools/public_sync/tests/test_manifest.py::test_rejects_cross_ownership_overlap PASSED [ 87%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base0-ours0-theirs0-expected0-None] PASSED [ 87%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base1-ours1-theirs1-expected1-None] PASSED [ 87%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base2-ours2-theirs2-expected2-None] PASSED [ 87%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base3-None-theirs3-None-delete-modify] PASSED [ 88%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[None-ours4-theirs4-expected4-None] PASSED [ 88%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[None-ours5-theirs5-None-add-add] PASSED [ 88%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base6-ours6-theirs6-None-mode] PASSED [ 88%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base7-ours7-theirs7-None-binary] PASSED [ 88%]
   tools/public_sync/tests/test_merge.py::test_disjoint_utf8_text_edits_merge_cleanly PASSED [ 89%]
   tools/public_sync/tests/test_merge.py::test_clean_merge_keeps_rst_section_underlines PASSED [ 89%]
   tools/public_sync/tests/test_merge.py::test_same_line_edit_is_content_conflict PASSED [ 89%]
   tools/public_sync/tests/test_merge.py::test_fake_merge_file_returncode_2_is_content_conflict_without_markers PASSED [ 89%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_parent_workflow_is_a_private_superset PASSED [ 89%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_gitleaks_installer_and_parent_ci_share_approved_pin PASSED [ 90%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_ci_status_exit_mapping[synchronized-0] PASSED [ 90%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_ci_status_exit_mapping[export-required-0] PASSED [ 90%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_ci_status_exit_mapping[import-required-2] PASSED [ 90%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_ci_status_exit_mapping[unsafe-3] PASSED [ 91%]
   tools/public_sync/tests/test_public_owned_bootstrap_files.py::test_public_gitignore_does_not_ignore_product_roots PASSED [ 91%]
   tools/public_sync/tests/test_public_owned_bootstrap_files.py::test_public_workflow_permissions_are_contents_read_only PASSED [ 91%]
   tools/public_sync/tests/test_repository_contract.py::test_both_submodule_contracts_are_recorded PASSED [ 91%]
   tools/public_sync/tests/test_repository_contract.py::test_public_checkout_is_detached_at_parent_gitlink PASSED [ 91%]
   tools/public_sync/tests/test_safety.py::test_scan_uses_redacted_directory_mode_with_pinned_config PASSED [ 92%]
   tools/public_sync/tests/test_safety.py::test_scan_passes_config_flag_so_the_scanned_tree_cannot_supply_one PASSED [ 92%]
   tools/public_sync/tests/test_safety.py::test_scan_drops_gitleaks_config_from_the_child_environment PASSED [ 92%]
   tools/public_sync/tests/test_safety.py::test_scanner_environment_removes_only_the_config_override PASSED [ 92%]
   tools/public_sync/tests/test_safety.py::test_config_path_points_at_the_parent_owned_file PASSED [ 92%]
   tools/public_sync/tests/test_safety.py::test_scan_missing_config_fails_closed PASSED [ 93%]
   tools/public_sync/tests/test_safety.py::test_scan_rejects_a_secret_result PASSED [ 93%]
   tools/public_sync/tests/test_safety.py::test_scan_missing_executable_raises_unavailable PASSED [ 93%]
   tools/public_sync/tests/test_safety.py::test_scan_unexpected_exit_raises_unavailable PASSED [ 93%]
   tools/public_sync/tests/test_safety.py::test_scan_detects_a_secret_despite_a_permissive_config_in_the_tree PASSED [ 93%]
   tools/public_sync/tests/test_shared_quality_entrypoint.py::test_shared_quality_entrypoint_is_public_safe PASSED [ 94%]
   tools/public_sync/tests/test_shared_quality_entrypoint.py::test_shared_readmes_do_not_disclose_private_environment PASSED [ 94%]
   tools/public_sync/tests/test_shared_quality_entrypoint.py::test_shared_quality_entrypoint_is_cwd_independent PASSED [ 94%]
   tools/public_sync/tests/test_shared_quality_entrypoint.py::test_tracked_shared_text_is_public_safe PASSED [ 94%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_replaces_only_shared_roots PASSED [ 94%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_rejects_a_tracked_symlink PASSED [ 95%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_uses_only_tracked_files PASSED [ 95%]
   tools/public_sync/tests/test_snapshot.py::test_file_root_round_trip_preserves_executable_mode PASSED [ 95%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_deletes_missing_file_root_only PASSED [ 95%]
   tools/public_sync/tests/test_snapshot.py::test_regular_file_round_trip_preserves_bytes PASSED [ 95%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_rejects_missing_worktree_file PASSED [ 96%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_rejects_gitlink_entry PASSED [ 96%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_rejects_fifo_worktree_entry PASSED [ 96%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_commit_reads_blob_from_object_store PASSED [ 96%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_digest_distinguishes_entry_boundaries PASSED [ 96%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_digest_is_stable_for_same_content PASSED [ 97%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_rejects_unsafe_blob_mode PASSED [ 97%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_refuses_to_write_through_a_symlinked_ancestor PASSED [ 97%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_refuses_to_remove_through_a_symlinked_ancestor PASSED [ 97%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_still_removes_a_symlinked_root_itself PASSED [ 97%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_entries_are_immutable PASSED [ 98%]
   tools/public_sync/tests/test_state.py::test_unclassified_parent_paths_lists_only_unknown PASSED [ 98%]
   tools/public_sync/tests/test_state.py::test_synchronized_when_gitlink_and_shared_match PASSED [ 98%]
   tools/public_sync/tests/test_state.py::test_parent_shared_edit_requires_export PASSED [ 98%]
   tools/public_sync/tests/test_state.py::test_public_shared_fast_forward_requires_import PASSED [ 98%]
   tools/public_sync/tests/test_state.py::test_public_shared_to_public_owned_rename_requires_import PASSED [ 99%]
   tools/public_sync/tests/test_state.py::test_public_only_fast_forward_requires_ack PASSED [ 99%]
   tools/public_sync/tests/test_state.py::test_public_rewritten_history_is_unsafe PASSED [ 99%]
   tools/public_sync/tests/test_state.py::test_unclassified_parent_path_is_unsafe PASSED [ 99%]
   tools/public_sync/tests/test_state.py::test_unclassified_path_in_public_diff_is_unsafe PASSED [100%]

   ======================== 489 passed in 73.54s (0:01:13) ========================
   89 files already formatted
   All checks passed!
   0 errors, 0 warnings, 0 informations
   ============================= test session starts ==============================
   platform linux -- Python 3.14.4, pytest-9.1.1, pluggy-1.6.0 -- /tmp/maatlog-phase4-session2.wNEVwA/repo/.venv/bin/python
   cachedir: .pytest_cache
   rootdir: /tmp/maatlog-phase4-session2.wNEVwA/repo
   configfile: pyproject.toml
   collecting ... collected 13 items

   tests/acceptance/test_distribution.py::test_public_interfaces_are_documented PASSED [  7%]
   tests/acceptance/test_distribution.py::test_authoring_documents_myst_yaml_string_quoting PASSED [ 15%]
   tests/acceptance/test_distribution.py::test_readme_covers_install_and_quickstart PASSED [ 23%]
   tests/acceptance/test_distribution.py::test_wheel_contains_themes_and_package_data PASSED [ 30%]
   tests/acceptance/test_distribution.py::test_sdist_exists_alongside_wheel PASSED [ 38%]
   tests/acceptance/test_distribution.py::test_distribution_gate_rejects_parent_only_tooling[maatlog-0.1.0/sync/gitleaks.toml] PASSED [ 46%]
   tests/acceptance/test_distribution.py::test_distribution_gate_rejects_parent_only_tooling[maatlog-0.1.0/tools/devenv_migration/tests/test_root_contract.py] PASSED [ 53%]
   tests/acceptance/test_distribution.py::test_wheel_has_license_and_no_private_paths PASSED [ 61%]
   tests/acceptance/test_distribution.py::test_sdist_has_license_and_no_private_paths PASSED [ 69%]
   tests/acceptance/test_distribution.py::test_wheel_builds_acceptance_site PASSED [ 76%]
   tests/acceptance/test_distribution.py::test_sdist_builds_acceptance_site PASSED [ 84%]
   tests/acceptance/test_distribution.py::test_setup_metadata_declares_parallel_write_safe PASSED [ 92%]
   tests/acceptance/test_distribution.py::test_extension_and_atom_share_distribution_version PASSED [100%]

   ============================= 13 passed in 18.34s ==============================

標準エラー出力::

   Using CPython 3.14.4 interpreter at: /usr/bin/python3
   Resolved 40 packages in 3ms
   Using CPython 3.14.4 interpreter at: /usr/bin/python3
   Creating virtual environment at: .venv
   Resolved 40 packages in 0.97ms
      Building maatlog @ file:///tmp/maatlog-phase4-session2.wNEVwA/repo
         Built maatlog @ file:///tmp/maatlog-phase4-session2.wNEVwA/repo
   Prepared 1 package in 19ms
   Installed 39 packages in 2.95s
    + alabaster==1.0.0
    + annotated-types==0.8.0
    + babel==2.18.0
    + certifi==2026.7.22
    + charset-normalizer==3.4.9
    + docutils==0.22.4
    + idna==3.18
    + imagesize==2.0.0
    + iniconfig==2.3.0
    + jinja2==3.1.6
    + maatlog==0.1.0 (from file:///tmp/maatlog-phase4-session2.wNEVwA/repo)
    + markdown-it-py==4.2.0
    + markupsafe==3.0.3
    + mdit-py-plugins==0.6.1
    + mdurl==0.1.2
    + myst-parser==5.1.0
    + nodeenv==1.10.0
    + packaging==26.3
    + pluggy==1.6.0
    + pydantic==2.13.4
    + pydantic-core==2.46.4
    + pygments==2.20.0
    + pyright==1.1.411
    + pytest==9.1.1
    + pyyaml==6.0.3
    + requests==2.34.2
    + roman-numerals==4.1.0
    + ruff==0.16.2
    + snowballstemmer==3.1.1
    + sphinx==9.1.0
    + sphinxcontrib-applehelp==2.0.0
    + sphinxcontrib-devhelp==2.0.0
    + sphinxcontrib-htmlhelp==2.1.0
    + sphinxcontrib-jsmath==1.0.1
    + sphinxcontrib-qthelp==2.0.0
    + sphinxcontrib-serializinghtml==2.0.0
    + typing-extensions==4.16.0
    + typing-inspection==0.4.3
    + urllib3==2.7.0
   Building source distribution...
   Building wheel from source distribution...
   Successfully built dist/maatlog-0.1.0.tar.gz
   Successfully built dist/maatlog-0.1.0-py3-none-any.whl

**コマンド 6** （UTC 2026-08-12T12:50:36Z、終了コード 0）

実行コマンド::

   uv run pytest tools/devenv_migration/tests tools/public_sync/tests -v

標準出力::

   ============================= test session starts ==============================
   platform linux -- Python 3.14.4, pytest-9.1.1, pluggy-1.6.0 -- /tmp/maatlog-phase4-session2.wNEVwA/repo/.venv/bin/python
   cachedir: .pytest_cache
   rootdir: /tmp/maatlog-phase4-session2.wNEVwA/repo
   configfile: pyproject.toml
   collecting ... collected 148 items

   tools/devenv_migration/tests/test_root_contract.py::test_root_entries_are_tracked_real_files PASSED [  0%]
   tools/devenv_migration/tests/test_root_contract.py::test_devenv_submodule_remains_pinned PASSED [  1%]
   tools/devenv_migration/tests/test_root_contract.py::test_old_devenv_drift_hook_is_absent PASSED [  2%]
   tools/devenv_migration/tests/test_root_contract.py::test_restructure_backup_is_ignored_by_tracked_rules PASSED [  2%]
   tools/devenv_migration/tests/test_root_contract.py::test_operational_config_has_no_legacy_devenv_path PASSED [  3%]
   tools/devenv_migration/tests/test_root_contract.py::test_lock_and_license_are_tracked PASSED [  4%]
   tools/devenv_migration/tests/test_root_contract.py::test_license_is_approved_mit_text PASSED [  4%]
   tools/public_sync/tests/test_ack.py::test_ack_stages_only_the_new_public_gitlink PASSED [  5%]
   tools/public_sync/tests/test_ack.py::test_ack_when_parent_shared_matches_public_p1 PASSED [  6%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_unimported_shared_differences PASSED [  6%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_shared_to_public_owned_rename PASSED [  7%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_dirty_parent PASSED [  8%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_dirty_public_checkout PASSED [  8%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_non_fast_forward PASSED [  9%]
   tools/public_sync/tests/test_ack.py::test_ack_nothing_when_p0_equals_p1 PASSED [ 10%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_unclassified_parent_paths PASSED [ 10%]
   tools/public_sync/tests/test_bootstrap_export.py::test_unborn_public_fixture_is_unborn PASSED [ 11%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_stages_shared_files_without_committing PASSED [ 12%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_does_not_invent_optional_public_files PASSED [ 12%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_cli_prints_contract PASSED [ 13%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_destination_with_commit PASSED [ 14%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_dirty_destination_untracked PASSED [ 14%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_wrong_remote PASSED [ 15%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_non_absolute_destination PASSED [ 16%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_destination_inside_parent PASSED [ 16%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_non_git_directory PASSED [ 17%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_reports_modified_destination_after_scanner_failure PASSED [ 18%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_cli_maps_parent_head_failure_to_environment PASSED [ 18%]
   tools/public_sync/tests/test_cli.py::test_status_synchronized_prints_json_and_exits_zero PASSED [ 19%]
   tools/public_sync/tests/test_cli.py::test_status_export_required_exits_two PASSED [ 20%]
   tools/public_sync/tests/test_cli.py::test_status_ci_export_required_exits_zero PASSED [ 20%]
   tools/public_sync/tests/test_cli.py::test_status_ci_import_required_exits_two PASSED [ 21%]
   tools/public_sync/tests/test_cli.py::test_status_import_required_exits_two PASSED [ 22%]
   tools/public_sync/tests/test_cli.py::test_status_public_only_next_action_is_ack PASSED [ 22%]
   tools/public_sync/tests/test_cli.py::test_status_unclassified_before_remote_has_null_refs PASSED [ 23%]
   tools/public_sync/tests/test_cli.py::test_status_environment_error_exits_four_without_traceback PASSED [ 24%]
   tools/public_sync/tests/test_cli.py::test_import_unsafe_sync_error_exits_three PASSED [ 25%]
   tools/public_sync/tests/test_cli.py::test_import_ack_required_exits_two PASSED [ 25%]
   tools/public_sync/tests/test_cli.py::test_import_merge_conflict_exits_three PASSED [ 26%]
   tools/public_sync/tests/test_cli.py::test_successful_operation_prints_one_json_object[import] PASSED [ 27%]
   tools/public_sync/tests/test_cli.py::test_successful_operation_prints_one_json_object[export] PASSED [ 27%]
   tools/public_sync/tests/test_cli.py::test_successful_operation_prints_one_json_object[ack] PASSED [ 28%]
   tools/public_sync/tests/test_cli.py::test_export_cli_no_remote_mutation_and_cleanup_hint PASSED [ 29%]
   tools/public_sync/tests/test_cli.py::test_ack_cli_no_remote_mutation PASSED [ 29%]
   tools/public_sync/tests/test_cli.py::test_export_existing_worktree_cli_stderr_names_owner PASSED [ 30%]
   tools/public_sync/tests/test_cli.py::test_export_cli_post_create_failure_leaves_worktree_and_cleanup_on_stderr PASSED [ 31%]
   tools/public_sync/tests/test_export.py::test_export_preserves_public_owned_files_and_remote PASSED [ 31%]
   tools/public_sync/tests/test_export.py::test_export_stages_shared_file_deletion PASSED [ 32%]
   tools/public_sync/tests/test_export.py::test_export_reports_non_ascii_staged_paths PASSED [ 33%]
   tools/public_sync/tests/test_export.py::test_export_parity_failure_names_the_dropped_path PASSED [ 33%]
   tools/public_sync/tests/test_export.py::test_export_refuses_when_public_advanced PASSED [ 34%]
   tools/public_sync/tests/test_export.py::test_export_rejects_dirty_parent PASSED [ 35%]
   tools/public_sync/tests/test_export.py::test_export_rejects_dirty_public_checkout PASSED [ 35%]
   tools/public_sync/tests/test_export.py::test_export_rejects_unclassified_parent_paths PASSED [ 36%]
   tools/public_sync/tests/test_export.py::test_export_existing_worktree_path_names_public_owner PASSED [ 37%]
   tools/public_sync/tests/test_export.py::test_export_leaves_worktree_when_post_create_step_fails PASSED [ 37%]
   tools/public_sync/tests/test_git.py::test_reads_matching_gitlink_checkout_and_remote PASSED [ 38%]
   tools/public_sync/tests/test_git.py::test_rejects_wrong_remote PASSED    [ 39%]
   tools/public_sync/tests/test_git.py::test_rejects_dirty_public_checkout PASSED [ 39%]
   tools/public_sync/tests/test_git.py::test_rejects_attached_public_head PASSED [ 40%]
   tools/public_sync/tests/test_git.py::test_gitlink_oid_parses_submodule_entry PASSED [ 41%]
   tools/public_sync/tests/test_git.py::test_gitlink_oid_parses_a_path_containing_a_space PASSED [ 41%]
   tools/public_sync/tests/test_git.py::test_gitlink_oid_rejects_regular_tree_entry PASSED [ 42%]
   tools/public_sync/tests/test_git.py::test_read_public_refs_fetches_advanced_main PASSED [ 43%]
   tools/public_sync/tests/test_git.py::test_is_ancestor_detects_fast_forward PASSED [ 43%]
   tools/public_sync/tests/test_git.py::test_symbolic_ref_detached_returns_one PASSED [ 44%]
   tools/public_sync/tests/test_git.py::test_symbolic_ref_on_branch_returns_zero PASSED [ 45%]
   tools/public_sync/tests/test_git.py::test_symbolic_ref_invalid_repo_returns_128 PASSED [ 45%]
   tools/public_sync/tests/test_git.py::test_ensure_clean_rejects_dirty_parent PASSED [ 46%]
   tools/public_sync/tests/test_git.py::test_add_worktree_and_stage_gitlink PASSED [ 47%]
   tools/public_sync/tests/test_import.py::test_import_prepares_only_a_local_parent_worktree PASSED [ 47%]
   tools/public_sync/tests/test_import.py::test_import_conflict_creates_no_branch_or_worktree PASSED [ 48%]
   tools/public_sync/tests/test_import.py::test_import_public_only_changes_require_ack PASSED [ 49%]
   tools/public_sync/tests/test_import.py::test_import_rejects_dirty_parent PASSED [ 50%]
   tools/public_sync/tests/test_import.py::test_import_rejects_dirty_public_checkout PASSED [ 50%]
   tools/public_sync/tests/test_import.py::test_import_rejects_unclassified_parent_paths_before_remote PASSED [ 51%]
   tools/public_sync/tests/test_import.py::test_import_uses_origin_main_for_parent_snapshot_and_worktree PASSED [ 52%]
   tools/public_sync/tests/test_import.py::test_import_rejects_non_fast_forward_as_unsafe PASSED [ 52%]
   tools/public_sync/tests/test_import.py::test_import_rejects_shared_file_ignored_by_parent PASSED [ 53%]
   tools/public_sync/tests/test_import.py::test_import_reports_non_ascii_staged_paths PASSED [ 54%]
   tools/public_sync/tests/test_manifest.py::test_repository_manifest_classifies_exact_paths PASSED [ 54%]
   tools/public_sync/tests/test_manifest.py::test_rejects_unsafe_path[../secret] PASSED [ 55%]
   tools/public_sync/tests/test_manifest.py::test_rejects_unsafe_path[/absolute] PASSED [ 56%]
   tools/public_sync/tests/test_manifest.py::test_rejects_unsafe_path[src/../secret] PASSED [ 56%]
   tools/public_sync/tests/test_manifest.py::test_rejects_unsafe_path[.] PASSED [ 57%]
   tools/public_sync/tests/test_manifest.py::test_rejects_cross_ownership_overlap PASSED [ 58%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base0-ours0-theirs0-expected0-None] PASSED [ 58%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base1-ours1-theirs1-expected1-None] PASSED [ 59%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base2-ours2-theirs2-expected2-None] PASSED [ 60%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base3-None-theirs3-None-delete-modify] PASSED [ 60%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[None-ours4-theirs4-expected4-None] PASSED [ 61%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[None-ours5-theirs5-None-add-add] PASSED [ 62%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base6-ours6-theirs6-None-mode] PASSED [ 62%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base7-ours7-theirs7-None-binary] PASSED [ 63%]
   tools/public_sync/tests/test_merge.py::test_disjoint_utf8_text_edits_merge_cleanly PASSED [ 64%]
   tools/public_sync/tests/test_merge.py::test_clean_merge_keeps_rst_section_underlines PASSED [ 64%]
   tools/public_sync/tests/test_merge.py::test_same_line_edit_is_content_conflict PASSED [ 65%]
   tools/public_sync/tests/test_merge.py::test_fake_merge_file_returncode_2_is_content_conflict_without_markers PASSED [ 66%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_parent_workflow_is_a_private_superset PASSED [ 66%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_gitleaks_installer_and_parent_ci_share_approved_pin PASSED [ 67%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_ci_status_exit_mapping[synchronized-0] PASSED [ 68%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_ci_status_exit_mapping[export-required-0] PASSED [ 68%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_ci_status_exit_mapping[import-required-2] PASSED [ 69%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_ci_status_exit_mapping[unsafe-3] PASSED [ 70%]
   tools/public_sync/tests/test_public_owned_bootstrap_files.py::test_public_gitignore_does_not_ignore_product_roots PASSED [ 70%]
   tools/public_sync/tests/test_public_owned_bootstrap_files.py::test_public_workflow_permissions_are_contents_read_only PASSED [ 71%]
   tools/public_sync/tests/test_repository_contract.py::test_both_submodule_contracts_are_recorded PASSED [ 72%]
   tools/public_sync/tests/test_repository_contract.py::test_public_checkout_is_detached_at_parent_gitlink PASSED [ 72%]
   tools/public_sync/tests/test_safety.py::test_scan_uses_redacted_directory_mode_with_pinned_config PASSED [ 73%]
   tools/public_sync/tests/test_safety.py::test_scan_passes_config_flag_so_the_scanned_tree_cannot_supply_one PASSED [ 74%]
   tools/public_sync/tests/test_safety.py::test_scan_drops_gitleaks_config_from_the_child_environment PASSED [ 75%]
   tools/public_sync/tests/test_safety.py::test_scanner_environment_removes_only_the_config_override PASSED [ 75%]
   tools/public_sync/tests/test_safety.py::test_config_path_points_at_the_parent_owned_file PASSED [ 76%]
   tools/public_sync/tests/test_safety.py::test_scan_missing_config_fails_closed PASSED [ 77%]
   tools/public_sync/tests/test_safety.py::test_scan_rejects_a_secret_result PASSED [ 77%]
   tools/public_sync/tests/test_safety.py::test_scan_missing_executable_raises_unavailable PASSED [ 78%]
   tools/public_sync/tests/test_safety.py::test_scan_unexpected_exit_raises_unavailable PASSED [ 79%]
   tools/public_sync/tests/test_safety.py::test_scan_detects_a_secret_despite_a_permissive_config_in_the_tree PASSED [ 79%]
   tools/public_sync/tests/test_shared_quality_entrypoint.py::test_shared_quality_entrypoint_is_public_safe PASSED [ 80%]
   tools/public_sync/tests/test_shared_quality_entrypoint.py::test_shared_readmes_do_not_disclose_private_environment PASSED [ 81%]
   tools/public_sync/tests/test_shared_quality_entrypoint.py::test_shared_quality_entrypoint_is_cwd_independent PASSED [ 81%]
   tools/public_sync/tests/test_shared_quality_entrypoint.py::test_tracked_shared_text_is_public_safe PASSED [ 82%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_replaces_only_shared_roots PASSED [ 83%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_rejects_a_tracked_symlink PASSED [ 83%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_uses_only_tracked_files PASSED [ 84%]
   tools/public_sync/tests/test_snapshot.py::test_file_root_round_trip_preserves_executable_mode PASSED [ 85%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_deletes_missing_file_root_only PASSED [ 85%]
   tools/public_sync/tests/test_snapshot.py::test_regular_file_round_trip_preserves_bytes PASSED [ 86%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_rejects_missing_worktree_file PASSED [ 87%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_rejects_gitlink_entry PASSED [ 87%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_rejects_fifo_worktree_entry PASSED [ 88%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_commit_reads_blob_from_object_store PASSED [ 89%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_digest_distinguishes_entry_boundaries PASSED [ 89%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_digest_is_stable_for_same_content PASSED [ 90%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_rejects_unsafe_blob_mode PASSED [ 91%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_refuses_to_write_through_a_symlinked_ancestor PASSED [ 91%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_refuses_to_remove_through_a_symlinked_ancestor PASSED [ 92%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_still_removes_a_symlinked_root_itself PASSED [ 93%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_entries_are_immutable PASSED [ 93%]
   tools/public_sync/tests/test_state.py::test_unclassified_parent_paths_lists_only_unknown PASSED [ 94%]
   tools/public_sync/tests/test_state.py::test_synchronized_when_gitlink_and_shared_match PASSED [ 95%]
   tools/public_sync/tests/test_state.py::test_parent_shared_edit_requires_export PASSED [ 95%]
   tools/public_sync/tests/test_state.py::test_public_shared_fast_forward_requires_import PASSED [ 96%]
   tools/public_sync/tests/test_state.py::test_public_shared_to_public_owned_rename_requires_import PASSED [ 97%]
   tools/public_sync/tests/test_state.py::test_public_only_fast_forward_requires_ack PASSED [ 97%]
   tools/public_sync/tests/test_state.py::test_public_rewritten_history_is_unsafe PASSED [ 98%]
   tools/public_sync/tests/test_state.py::test_unclassified_parent_path_is_unsafe PASSED [ 99%]
   tools/public_sync/tests/test_state.py::test_unclassified_path_in_public_diff_is_unsafe PASSED [100%]

   ============================= 148 passed in 38.06s =============================

標準エラー出力::

   (出力なし)

**コマンド 7** （UTC 2026-08-12T12:51:19Z、終了コード 0）

実行コマンド::

   uv run pytest tools/public_sync/tests/test_import.py tools/public_sync/tests/test_export.py tools/public_sync/tests/test_ack.py -v

標準出力::

   ============================= test session starts ==============================
   platform linux -- Python 3.14.4, pytest-9.1.1, pluggy-1.6.0 -- /tmp/maatlog-phase4-session2.wNEVwA/repo/.venv/bin/python
   cachedir: .pytest_cache
   rootdir: /tmp/maatlog-phase4-session2.wNEVwA/repo
   configfile: pyproject.toml
   collecting ... collected 29 items

   tools/public_sync/tests/test_import.py::test_import_prepares_only_a_local_parent_worktree PASSED [  3%]
   tools/public_sync/tests/test_import.py::test_import_conflict_creates_no_branch_or_worktree PASSED [  6%]
   tools/public_sync/tests/test_import.py::test_import_public_only_changes_require_ack PASSED [ 10%]
   tools/public_sync/tests/test_import.py::test_import_rejects_dirty_parent PASSED [ 13%]
   tools/public_sync/tests/test_import.py::test_import_rejects_dirty_public_checkout PASSED [ 17%]
   tools/public_sync/tests/test_import.py::test_import_rejects_unclassified_parent_paths_before_remote PASSED [ 20%]
   tools/public_sync/tests/test_import.py::test_import_uses_origin_main_for_parent_snapshot_and_worktree PASSED [ 24%]
   tools/public_sync/tests/test_import.py::test_import_rejects_non_fast_forward_as_unsafe PASSED [ 27%]
   tools/public_sync/tests/test_import.py::test_import_rejects_shared_file_ignored_by_parent PASSED [ 31%]
   tools/public_sync/tests/test_import.py::test_import_reports_non_ascii_staged_paths PASSED [ 34%]
   tools/public_sync/tests/test_export.py::test_export_preserves_public_owned_files_and_remote PASSED [ 37%]
   tools/public_sync/tests/test_export.py::test_export_stages_shared_file_deletion PASSED [ 41%]
   tools/public_sync/tests/test_export.py::test_export_reports_non_ascii_staged_paths PASSED [ 44%]
   tools/public_sync/tests/test_export.py::test_export_parity_failure_names_the_dropped_path PASSED [ 48%]
   tools/public_sync/tests/test_export.py::test_export_refuses_when_public_advanced PASSED [ 51%]
   tools/public_sync/tests/test_export.py::test_export_rejects_dirty_parent PASSED [ 55%]
   tools/public_sync/tests/test_export.py::test_export_rejects_dirty_public_checkout PASSED [ 58%]
   tools/public_sync/tests/test_export.py::test_export_rejects_unclassified_parent_paths PASSED [ 62%]
   tools/public_sync/tests/test_export.py::test_export_existing_worktree_path_names_public_owner PASSED [ 65%]
   tools/public_sync/tests/test_export.py::test_export_leaves_worktree_when_post_create_step_fails PASSED [ 68%]
   tools/public_sync/tests/test_ack.py::test_ack_stages_only_the_new_public_gitlink PASSED [ 72%]
   tools/public_sync/tests/test_ack.py::test_ack_when_parent_shared_matches_public_p1 PASSED [ 75%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_unimported_shared_differences PASSED [ 79%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_shared_to_public_owned_rename PASSED [ 82%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_dirty_parent PASSED [ 86%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_dirty_public_checkout PASSED [ 89%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_non_fast_forward PASSED [ 93%]
   tools/public_sync/tests/test_ack.py::test_ack_nothing_when_p0_equals_p1 PASSED [ 96%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_unclassified_parent_paths PASSED [100%]

   ============================= 29 passed in 16.11s ==============================

標準エラー出力::

   (出力なし)

**コマンド 8** （UTC 2026-08-12T12:51:49Z、終了コード 0）

実行コマンド::

   uv run python -m tools.public_sync status --ci

標準出力::

   {"state": "export-required", "gitlink": "3a4be51b9459f1796ffc322b915174111cbd021f", "public_head": "3a4be51b9459f1796ffc322b915174111cbd021f", "reason": "parent shared content differs from public at matched gitlink", "next_action": "export"}

標準エラー出力::

   (出力なし)

**コマンド 9** （UTC 2026-08-12T12:51:50Z、終了コード 0）

実行コマンド::

   bash .devcontainer/test-herdr-migration.bash

標準出力::

   PASS: herdr Dev Container migration

標準エラー出力::

   (出力なし)

**コマンド 10** （UTC 2026-08-12T12:51:54Z、終了コード 0）

実行コマンド::

   bash .devcontainer/test-herdr-status.bash

標準出力::

   OK test-herdr-status (task1+2+3+4+shorten)

標準エラー出力::

   (出力なし)

ローカルベアリモート: 同じ ``repo_pair`` フィクスチャ（``tools/public_sync/tests/conftest.py``）が``git init --bare --initial-branch=main`` で ``tmp_path/public.git`` と ``tmp_path/parent.git`` を作成し、これらをテストのローカルリモートとして使用した。この実行の pytest 一時ディレクトリ基点は``/tmp/pytest-of-vscode/pytest-213/`` （``pytest-current`` シンボリックリンクで確認）であり、サンプルとして ``test_ack_nothing_when_p0_equal0/public.git`` を ``git rev-parse --is-bare-repository`` で検査し ``true`` を確認した。実行後も実際の ``public`` サブモジュールの gitlink は``3a4be51b9459f1796ffc322b915174111cbd021f`` のまま変化していない。

**Session 2 の結果: PASS** （コマンド 1〜10 すべて終了コード 0）。使い捨て clone ``/tmp/maatlog-phase4-session2.wNEVwA`` は証跡として保持されている。

Session 3 of 3
--------------

使い捨て clone パス: ``/tmp/maatlog-phase4-session3.MsKH1Z``。Session 1 Attempt 2・Session 2 と同じ手順で再実施した。

**コマンド 1** （UTC 2026-08-12T12:52:05Z、終了コード 0）

実行コマンド::

   git clone --no-recurse-submodules https://github.com/usaturn/maatlog-poc.git /tmp/maatlog-phase4-session3.MsKH1Z/repo

標準出力::

   (出力なし)

標準エラー出力::

   Cloning into '/tmp/maatlog-phase4-session3.MsKH1Z/repo'...

**コマンド 2** （UTC 2026-08-12T12:52:10Z、終了コード 0）

実行コマンド::

   git -C /tmp/maatlog-phase4-session3.MsKH1Z/repo checkout --detach origin/main

標準出力::

   (出力なし)

標準エラー出力::

   HEAD is now at ad7989a feat: bootstrap public MaatLog repository and parent superset CI (#15)

**コマンド 3** （UTC 2026-08-12T12:52:10Z）

実行コマンド::

   git -C /tmp/maatlog-phase4-session3.MsKH1Z/repo rev-parse HEAD

標準出力::

   ad7989adf6a2389d3078517e30a67710bba55122

結果は ``ad7989adf6a2389d3078517e30a67710bba55122`` であり、要求される親コミット OID と一致する（precondition 充足を確認したうえで以降のコマンドを実行した）。

**コマンド 4** （UTC 2026-08-12T12:52:14Z、終了コード 0）

実行コマンド::

   git -C /tmp/maatlog-phase4-session3.MsKH1Z/repo submodule update --init public

標準出力::

   Submodule path 'public': checked out '3a4be51b9459f1796ffc322b915174111cbd021f'

標準エラー出力::

   Submodule 'public' (https://github.com/usaturn/maatlog.git) registered for path 'public'
   Cloning into '/tmp/maatlog-phase4-session3.MsKH1Z/repo/public'...

**コマンド 5** （UTC 2026-08-12T12:52:18Z、終了コード 0）

実行コマンド::

   ./scripts/ci/verify.sh full

標準出力::

   ============================= test session starts ==============================
   platform linux -- Python 3.14.4, pytest-9.1.1, pluggy-1.6.0 -- /tmp/maatlog-phase4-session3.MsKH1Z/repo/.venv/bin/python
   cachedir: .pytest_cache
   rootdir: /tmp/maatlog-phase4-session3.MsKH1Z/repo
   configfile: pyproject.toml
   testpaths: tests, tools/public_sync/tests
   collecting ... collected 489 items

   tests/acceptance/test_distribution.py::test_public_interfaces_are_documented PASSED [  0%]
   tests/acceptance/test_distribution.py::test_authoring_documents_myst_yaml_string_quoting PASSED [  0%]
   tests/acceptance/test_distribution.py::test_readme_covers_install_and_quickstart PASSED [  0%]
   tests/acceptance/test_distribution.py::test_wheel_contains_themes_and_package_data PASSED [  0%]
   tests/acceptance/test_distribution.py::test_sdist_exists_alongside_wheel PASSED [  1%]
   tests/acceptance/test_distribution.py::test_distribution_gate_rejects_parent_only_tooling[maatlog-0.1.0/sync/gitleaks.toml] PASSED [  1%]
   tests/acceptance/test_distribution.py::test_distribution_gate_rejects_parent_only_tooling[maatlog-0.1.0/tools/devenv_migration/tests/test_root_contract.py] PASSED [  1%]
   tests/acceptance/test_distribution.py::test_wheel_has_license_and_no_private_paths PASSED [  1%]
   tests/acceptance/test_distribution.py::test_sdist_has_license_and_no_private_paths PASSED [  1%]
   tests/acceptance/test_distribution.py::test_wheel_builds_acceptance_site PASSED [  2%]
   tests/acceptance/test_distribution.py::test_sdist_builds_acceptance_site PASSED [  2%]
   tests/acceptance/test_distribution.py::test_setup_metadata_declares_parallel_write_safe PASSED [  2%]
   tests/acceptance/test_distribution.py::test_extension_and_atom_share_distribution_version PASSED [  2%]
   tests/acceptance/test_mvp.py::test_a01_parser_parity PASSED              [  2%]
   tests/acceptance/test_mvp.py::test_a02_documents_coexist PASSED          [  3%]
   tests/acceptance/test_mvp.py::test_a03_unpublished_posts_are_excluded PASSED [  3%]
   tests/acceptance/test_mvp.py::test_a04_invalid_metadata_is_actionable PASSED [  3%]
   tests/acceptance/test_mvp.py::test_a05_four_taxonomies_are_navigable PASSED [  3%]
   tests/acceptance/test_mvp.py::test_a06_global_and_taxonomy_atom PASSED   [  3%]
   tests/acceptance/test_mvp.py::test_a07_cross_reference_integration PASSED [  4%]
   tests/acceptance/test_mvp.py::test_a08_html_and_dirhtml[html] PASSED     [  4%]
   tests/acceptance/test_mvp.py::test_a08_html_and_dirhtml[dirhtml] PASSED  [  4%]
   tests/acceptance/test_mvp.py::test_a09_default_theme PASSED              [  4%]
   tests/acceptance/test_mvp.py::test_a10_third_party_theme PASSED          [  4%]
   tests/acceptance/test_mvp.py::test_a11_theme_contract_errors PASSED      [  5%]
   tests/acceptance/test_mvp.py::test_a12_non_html_builders[text] PASSED    [  5%]
   tests/acceptance/test_mvp.py::test_a12_non_html_builders[latex] PASSED   [  5%]
   tests/integration/test_archives.py::test_archive_uses_builder_uri[html-blog/tag/sphinx.html-blog/tag/sphinx/page/2.html-sphinx/page/2.html-../../sphinx.html-../../one.html-../../../../two.html] PASSED [  5%]
   tests/integration/test_archives.py::test_archive_uses_builder_uri[dirhtml-blog/tag/sphinx/index.html-blog/tag/sphinx/page/2/index.html-page/2/-../../-../../../one/-../../../../../two/] PASSED [  5%]
   tests/integration/test_archives.py::test_all_posts_archive_paginates[html-blog.html-blog/page/2.html-blog/page/2.html-../../blog.html-blog/page/2.html-card_hrefs_page10-../../three.html] PASSED [  6%]
   tests/integration/test_archives.py::test_all_posts_archive_paginates[dirhtml-blog/index.html-blog/page/2/index.html-page/2/-../../-page/2/-card_hrefs_page11-../../../three/] PASSED [  6%]
   tests/integration/test_archives.py::test_empty_all_posts_archive_is_generated PASSED [  6%]
   tests/integration/test_archives.py::test_archive_root_collision_with_source_doc_fails PASSED [  6%]
   tests/integration/test_archives.py::test_source_page_survives_generated_docname_conflict PASSED [  6%]
   tests/integration/test_atom.py::test_global_and_taxonomy_feeds[html-https://example.com/docs/hello.html] PASSED [  7%]
   tests/integration/test_atom.py::test_global_and_taxonomy_feeds[dirhtml-https://example.com/docs/hello/] PASSED [  7%]
   tests/integration/test_atom.py::test_feed_limit_truncates_entries PASSED [  7%]
   tests/integration/test_atom.py::test_taxonomy_feed_preserves_global_published_order PASSED [  7%]
   tests/integration/test_atom.py::test_disabled_feeds_write_nothing PASSED [  7%]
   tests/integration/test_atom.py::test_empty_global_feed_when_no_published_posts PASSED [  8%]
   tests/integration/test_atom.py::test_parallel_atom_bytes_match_serial PASSED [  8%]
   tests/integration/test_authoring.py::test_rst_and_myst_produce_equal_posts PASSED [  8%]
   tests/integration/test_authoring.py::test_normal_documents_coexist_without_becoming_posts PASSED [  8%]
   tests/integration/test_authoring.py::test_rst_accepts_docinfo_immediately_after_document_title PASSED [  8%]
   tests/integration/test_authoring.py::test_rst_schema_diagnostics_keep_source_and_line[:maatlog-post: true\n:maatlog-slug: valid\n:maatlog-typo: value\n\nTitle\n=====\n-codes0-lines0] PASSED [  9%]
   tests/integration/test_authoring.py::test_rst_schema_diagnostics_keep_source_and_line[:maatlog-slug: orphan\n\nTitle\n=====\n-codes1-lines1] PASSED [  9%]
   tests/integration/test_authoring.py::test_rst_schema_diagnostics_keep_source_and_line[:maatlog-post: true\n\nBody without title.\n-codes2-lines2] PASSED [  9%]
   tests/integration/test_authoring.py::test_myst_sequences_reject_numbers_instead_of_stringifying_them PASSED [  9%]
   tests/integration/test_authoring.py::test_myst_rejects_a_quoted_text_post_marker PASSED [ 10%]
   tests/integration/test_authoring.py::test_myst_uses_final_source_after_later_source_read_listener PASSED [ 10%]
   tests/integration/test_authoring.py::test_myst_quoted_key_diagnostic_uses_parser_key_line PASSED [ 10%]
   tests/integration/test_authoring.py::test_myst_duplicate_key_diagnostic_uses_effective_value_line PASSED [ 10%]
   tests/integration/test_authoring.py::test_descendant_title_does_not_replace_missing_document_title PASSED [ 10%]
   tests/integration/test_authoring.py::test_url_excerpt_and_external_rules[maatlog-canonical-url: /relative-expected_codes0] PASSED [ 11%]
   tests/integration/test_authoring.py::test_url_excerpt_and_external_rules[maatlog-external-url: https://example.com/article-expected_codes1] PASSED [ 11%]
   tests/integration/test_authoring.py::test_url_excerpt_and_external_rules[maatlog-excerpt: '   '-expected_codes2] PASSED [ 11%]
   tests/integration/test_authoring.py::test_build_replaces_existing_domain_entry_by_docname PASSED [ 11%]
   tests/integration/test_builders.py::test_builder_capability[html-full-html] PASSED [ 11%]
   tests/integration/test_builders.py::test_builder_capability[dirhtml-full-html] PASSED [ 12%]
   tests/integration/test_builders.py::test_builder_capability[text-document-only] PASSED [ 12%]
   tests/integration/test_builders.py::test_builder_capability[singlehtml-partial-html] PASSED [ 12%]
   tests/integration/test_builders.py::test_document_only_builds_without_html_feature_failures[text] PASSED [ 12%]
   tests/integration/test_builders.py::test_document_only_builds_without_html_feature_failures[latex] PASSED [ 12%]
   tests/integration/test_builders.py::test_partial_html_warns_once_and_disables_html_features PASSED [ 13%]
   tests/integration/test_builders.py::test_partial_html_warning_sets_status_under_warningiserror PASSED [ 13%]
   tests/integration/test_builders.py::test_full_html_still_emits_archives_and_feeds PASSED [ 13%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[archive-filter-undefined] PASSED [ 13%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[archive-option-invalid] PASSED [ 13%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[bad-baseurl] PASSED [ 14%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[bad-theme] PASSED [ 14%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[config-invalid] PASSED [ 14%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[datetime-invalid] PASSED [ 14%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[datetime-order] PASSED [ 14%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[duplicate] PASSED [ 15%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[external-without-excerpt] PASSED [ 15%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[generated-docname-conflict] PASSED [ 15%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[invalid-image] PASSED [ 15%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[invalid-slug] PASSED [ 15%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[invalid-url] PASSED [ 16%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[metadata-type] PASSED [ 16%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[metadata-value] PASSED [ 16%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[missing-image] PASSED [ 16%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[required-slug] PASSED [ 16%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[source-date-epoch-invalid] PASSED [ 17%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[taxonomy-id-invalid] PASSED [ 17%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[theme-base-not-inherited] PASSED [ 17%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[theme-block-missing] PASSED [ 17%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[theme-manifest-missing] PASSED [ 17%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[theme-template-missing] PASSED [ 18%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[undefined-tag] PASSED [ 18%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[unknown-key] PASSED [ 18%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[without-post] PASSED [ 18%]
   tests/integration/test_diagnostics.py::test_unit_fatal_raise_satisfies_format_diagnostic_contract[maatlog.domain.merge-conflict-docname-merge] PASSED [ 19%]
   tests/integration/test_diagnostics.py::test_unit_fatal_raise_satisfies_format_diagnostic_contract[maatlog.theme.manifest-invalid-api-manifest] PASSED [ 19%]
   tests/integration/test_diagnostics.py::test_unit_fatal_raise_satisfies_format_diagnostic_contract[maatlog.theme.stylesheet-missing-stylesheet-stylesheet] PASSED [ 19%]
   tests/integration/test_diagnostics.py::test_unit_fatal_raise_satisfies_format_diagnostic_contract[maatlog.archive.output-unsafe-path-archive-unsafe] PASSED [ 19%]
   tests/integration/test_diagnostics.py::test_unit_fatal_raise_satisfies_format_diagnostic_contract[maatlog.feed.output-unsafe-path-feed-unsafe] PASSED [ 19%]
   tests/integration/test_diagnostics.py::test_unit_fatal_raise_satisfies_format_diagnostic_contract[maatlog.feed.xml-invalid-path-feed-xml] PASSED [ 20%]
   tests/integration/test_diagnostics.py::test_unit_fatal_raise_satisfies_format_diagnostic_contract[maatlog.feed.render-failed-feeds-feed-render] PASSED [ 20%]
   tests/integration/test_diagnostics.py::test_fatal_code_inventory_is_covered PASSED [ 20%]
   tests/integration/test_diagnostics.py::test_fatal_inventory_covers_production_codes PASSED [ 20%]
   tests/integration/test_diagnostics.py::test_multi_error_order_is_deterministic PASSED [ 20%]
   tests/integration/test_diagnostics.py::test_userinfo_is_redacted_in_url_diagnostic PASSED [ 21%]
   tests/integration/test_diagnostics.py::test_userinfo_is_redacted_for_invalid_baseurl PASSED [ 21%]
   tests/integration/test_diagnostics.py::test_long_diagnostic_value_is_truncated_in_format PASSED [ 21%]
   tests/integration/test_diagnostics.py::test_fatal_failure_does_not_require_warning_as_error PASSED [ 21%]
   tests/integration/test_diagnostics.py::test_valid_project_builds_clean PASSED [ 21%]
   tests/integration/test_domain.py::test_domain_published_posts_returns_rebuilt_snapshot PASSED [ 22%]
   tests/integration/test_domain.py::test_domain_index_matches_direct_build PASSED [ 22%]
   tests/integration/test_domain.py::test_rebuild_index_includes_all_slugs_including_drafts PASSED [ 22%]
   tests/integration/test_domain.py::test_clear_doc_removes_post_before_reindex PASSED [ 22%]
   tests/integration/test_domain.py::test_purge_removes_post_before_reindex PASSED [ 22%]
   tests/integration/test_domain.py::test_merge_rejects_different_values_for_same_docname PASSED [ 23%]
   tests/integration/test_domain.py::test_merge_identical_values_is_idempotent PASSED [ 23%]
   tests/integration/test_domain.py::test_merge_imports_worker_only_docnames PASSED [ 23%]
   tests/integration/test_domain.py::test_finalize_builds_published_snapshot PASSED [ 23%]
   tests/integration/test_domain.py::test_note_post_and_clear_doc_invalidate_stored_index PASSED [ 23%]
   tests/integration/test_domain.py::test_finalize_recomputes_publication_status_with_build_time PASSED [ 24%]
   tests/integration/test_domain.py::test_finalize_rejects_generated_docname_conflict PASSED [ 24%]
   tests/integration/test_domain.py::test_finalize_runs_during_sphinx_build PASSED [ 24%]
   tests/integration/test_html_metadata.py::test_internal_post_head PASSED  [ 24%]
   tests/integration/test_html_metadata.py::test_external_post_only_renders_summary PASSED [ 24%]
   tests/integration/test_html_metadata.py::test_explicit_canonical_url PASSED [ 25%]
   tests/integration/test_html_metadata.py::test_feeds_disabled_omits_atom_discovery PASSED [ 25%]
   tests/integration/test_html_metadata.py::test_missing_baseurl_fails_when_feeds_enabled PASSED [ 25%]
   tests/integration/test_html_metadata.py::test_archive_head_includes_site_feed PASSED [ 25%]
   tests/integration/test_html_metadata.py::test_feed_bodies_are_complete_on_unchanged_incremental_rebuild PASSED [ 25%]
   tests/integration/test_html_metadata.py::test_missing_internal_body_record_is_fatal PASSED [ 26%]
   tests/integration/test_images.py::test_image_is_validated_and_registered PASSED [ 26%]
   tests/integration/test_images.py::test_representative_image_enters_sphinx_pipeline PASSED [ 26%]
   tests/integration/test_images.py::test_invalid_image_fails[missing.png-maatlog.image.missing] PASSED [ 26%]
   tests/integration/test_images.py::test_invalid_image_fails[https://example.com/cover.png-maatlog.image.invalid] PASSED [ 26%]
   tests/integration/test_images.py::test_invalid_image_fails[https://[-maatlog.image.invalid] PASSED [ 27%]
   tests/integration/test_images.py::test_invalid_image_fails[bad%00.png-maatlog.image.invalid] PASSED [ 27%]
   tests/integration/test_images.py::test_invalid_image_fails[images/cover.png?size=large-maatlog.image.invalid] PASSED [ 27%]
   tests/integration/test_images.py::test_invalid_image_fails[images/cover.png#hero-maatlog.image.invalid] PASSED [ 27%]
   tests/integration/test_images.py::test_invalid_image_fails[/absolute.png-maatlog.image.invalid] PASSED [ 28%]
   tests/integration/test_images.py::test_invalid_image_fails[../../outside.png-maatlog.image.invalid] PASSED [ 28%]
   tests/integration/test_images.py::test_invalid_image_fails[images-maatlog.image.missing] PASSED [ 28%]
   tests/integration/test_images.py::test_image_symlink_cannot_escape_source_root PASSED [ 28%]
   tests/integration/test_images.py::test_internal_image_symlink_is_rejected[file] PASSED [ 28%]
   tests/integration/test_images.py::test_internal_image_symlink_is_rejected[directory] PASSED [ 29%]
   tests/integration/test_images.py::test_unpublished_representative_image_is_copied_in_parallel[1] PASSED [ 29%]
   tests/integration/test_images.py::test_unpublished_representative_image_is_copied_in_parallel[4] PASSED [ 29%]
   tests/integration/test_images.py::test_official_post_cards_render_decorative_image PASSED [ 29%]
   tests/integration/test_incremental.py::test_incremental_delete_matches_clean_build PASSED [ 29%]
   tests/integration/test_incremental.py::test_incremental_change_matches_clean_build PASSED [ 30%]
   tests/integration/test_incremental.py::test_incremental_add_matches_clean_build PASSED [ 30%]
   tests/integration/test_incremental.py::test_publication_status_recomputed_at_finalize_without_source_change PASSED [ 30%]
   tests/integration/test_parallel.py::test_parallel_read_matches_serial PASSED [ 30%]
   tests/integration/test_parallel.py::test_parallel_read_matches_serial_j2 PASSED [ 30%]
   tests/integration/test_parallel.py::test_parallel_duplicate_slug_fails PASSED [ 31%]
   tests/integration/test_parallel.py::test_parallel_archive_cards_match_serial PASSED [ 31%]
   tests/integration/test_post_list.py::test_post_list_filters_and_limits PASSED [ 31%]
   tests/integration/test_post_list.py::test_post_list_empty_renders_empty_component PASSED [ 31%]
   tests/integration/test_post_list.py::test_post_list_non_html_bullet_list PASSED [ 31%]
   tests/integration/test_post_list.py::test_post_list_non_html_internal_titles_are_references PASSED [ 32%]
   tests/integration/test_post_list.py::test_post_list_unknown_option_fails PASSED [ 32%]
   tests/integration/test_post_list.py::test_post_list_invalid_options[:tags:\n-maatlog.archive.option-invalid-tags] PASSED [ 32%]
   tests/integration/test_post_list.py::test_post_list_invalid_options[:tags: Not_Valid\n-maatlog.archive.option-invalid-tags] PASSED [ 32%]
   tests/integration/test_post_list.py::test_post_list_invalid_options[:month: 2026-13\n-maatlog.archive.option-invalid-month] PASSED [ 32%]
   tests/integration/test_post_list.py::test_post_list_invalid_options[:limit: 0\n-maatlog.archive.option-invalid-limit] PASSED [ 33%]
   tests/integration/test_post_list.py::test_post_list_invalid_options[:limit: no\n-maatlog.archive.option-invalid-limit] PASSED [ 33%]
   tests/integration/test_post_list.py::test_post_list_undefined_allowlist_id PASSED [ 33%]
   tests/integration/test_post_list.py::test_post_list_undefined_category_message_uses_singular PASSED [ 33%]
   tests/integration/test_post_list.py::test_post_page_has_neighbors_and_sidebar PASSED [ 33%]
   tests/integration/test_post_list.py::test_archive_sidebar_has_taxonomies PASSED [ 34%]
   tests/integration/test_references.py::test_archive_docname_matches_plan04_scheme PASSED [ 34%]
   tests/integration/test_references.py::test_post_and_taxonomy_roles_resolve PASSED [ 34%]
   tests/integration/test_references.py::test_non_html_taxonomy_role_becomes_label PASSED [ 34%]
   tests/integration/test_references.py::test_unpublished_post_resolves_but_stays_out_of_inventory PASSED [ 34%]
   tests/integration/test_references.py::test_python_domain_interop PASSED  [ 35%]
   tests/integration/test_references.py::test_get_objects_covers_five_types PASSED [ 35%]
   tests/integration/test_references.py::test_missing_reference_returns_none PASSED [ 35%]
   tests/integration/test_stale_outputs.py::test_stale_owned_page_is_removed_after_success PASSED [ 35%]
   tests/integration/test_stale_outputs.py::test_unowned_file_is_never_removed PASSED [ 35%]
   tests/integration/test_stale_outputs.py::test_safe_owned_path_rejects_absolute_and_parent PASSED [ 36%]
   tests/integration/test_stale_outputs.py::test_safe_owned_path_rejects_symlink PASSED [ 36%]
   tests/integration/test_stale_outputs.py::test_commit_rejects_intermediate_directory_symlink[False] PASSED [ 36%]
   tests/integration/test_stale_outputs.py::test_commit_rejects_intermediate_directory_symlink[True] PASSED [ 36%]
   tests/integration/test_stale_outputs.py::test_commit_does_not_remove_unowned_or_outside PASSED [ 37%]
   tests/integration/test_stale_outputs.py::test_stale_owned_feed_is_removed_after_success PASSED [ 37%]
   tests/integration/test_stale_outputs.py::test_disabling_feeds_removes_previous_owned_feeds PASSED [ 37%]
   tests/integration/test_stale_outputs.py::test_feed_cleanup_never_removes_page_outputs PASSED [ 37%]
   tests/integration/test_themes.py::test_base_theme_contract PASSED        [ 37%]
   tests/integration/test_themes.py::test_base_theme_external_post_shows_excerpt_not_body PASSED [ 38%]
   tests/integration/test_themes.py::test_validate_selected_theme_accepts_maatlog_base PASSED [ 38%]
   tests/integration/test_themes.py::test_base_theme_package_data_on_disk PASSED [ 38%]
   tests/integration/test_themes.py::test_default_theme_is_usable_without_options PASSED [ 38%]
   tests/integration/test_themes.py::test_default_theme_package_data_on_disk PASSED [ 38%]
   tests/integration/test_themes.py::test_inherits_base_third_party_theme_is_accepted PASSED [ 39%]
   tests/integration/test_themes.py::test_standalone_third_party_theme_is_accepted PASSED [ 39%]
   tests/integration/test_themes.py::test_invalid_third_party_theme_fails[missing-manifest-maatlog.theme.manifest-missing] PASSED [ 39%]
   tests/integration/test_themes.py::test_invalid_third_party_theme_fails[incompatible-maatlog.theme.api-incompatible] PASSED [ 39%]
   tests/integration/test_themes.py::test_invalid_third_party_theme_fails[missing-block-maatlog.theme.block-missing] PASSED [ 39%]
   tests/integration/test_themes.py::test_invalid_third_party_theme_fails[base-not-inherited-maatlog.theme.base-not-inherited] PASSED [ 40%]
   tests/integration/test_themes.py::test_invalid_third_party_theme_fails[missing-templates-maatlog.theme.template-missing] PASSED [ 40%]
   tests/test_extension.py::test_setup_registers_domain_and_myst PASSED     [ 40%]
   tests/test_extension.py::test_setup_registers_config_values_and_validation_handler PASSED [ 40%]
   tests/test_extension.py::test_initialize_build_time_keeps_one_build_local_value PASSED [ 40%]
   tests/test_extension.py::test_inject_sets_empty_maatlog_when_missing_for_non_post PASSED [ 41%]
   tests/test_extension.py::test_inject_preserves_preseeded_maatlog_archive_context_for_non_post PASSED [ 41%]
   tests/unit/test_archives.py::test_archive_docnames PASSED                [ 41%]
   tests/unit/test_archives.py::test_filters_or_within_axis_and_across_axes PASSED [ 41%]
   tests/unit/test_archives.py::test_filter_empty_means_no_constraint PASSED [ 41%]
   tests/unit/test_archives.py::test_filter_month_exact_uses_timezone PASSED [ 42%]
   tests/unit/test_archives.py::test_page_one_has_no_alias PASSED           [ 42%]
   tests/unit/test_archives.py::test_paginate_empty_yields_single_empty_page PASSED [ 42%]
   tests/unit/test_archives.py::test_project_archives_all_posts_even_when_empty PASSED [ 42%]
   tests/unit/test_archives.py::test_project_archives_skips_empty_taxonomy_and_paginates PASSED [ 42%]
   tests/unit/test_archives.py::test_project_archives_uses_configured_labels PASSED [ 43%]
   tests/unit/test_archives.py::test_check_generated_docnames_rejects_source_collision PASSED [ 43%]
   tests/unit/test_archives.py::test_check_generated_docnames_rejects_internal_duplicates PASSED [ 43%]
   tests/unit/test_archives.py::test_check_generated_docnames_accepts_unused_names PASSED [ 43%]
   tests/unit/test_clock.py::test_source_date_epoch_is_preferred_without_reading_system_clock PASSED [ 43%]
   tests/unit/test_clock.py::test_system_clock_is_read_once_when_source_date_epoch_is_absent PASSED [ 44%]
   tests/unit/test_clock.py::test_invalid_source_date_epoch_uses_dedicated_diagnostic_code PASSED [ 44%]
   tests/unit/test_config.py::test_config_defaults PASSED                   [ 44%]
   tests/unit/test_config.py::test_invalid_values_are_aggregated PASSED     [ 44%]
   tests/unit/test_config.py::test_feed_taxonomies_are_stably_deduplicated PASSED [ 44%]
   tests/unit/test_config.py::test_taxonomy_mapping_invalid_keys_and_labels_are_aggregated PASSED [ 45%]
   tests/unit/test_config.py::test_archive_docname_rejects_empty_path_segments PASSED [ 45%]
   tests/unit/test_config.py::test_config_copies_taxonomy_mappings_to_immutable_mappings PASSED [ 45%]
   tests/unit/test_config.py::test_config_is_a_frozen_pydantic_model PASSED [ 45%]
   tests/unit/test_config.py::test_config_forbids_extra_fields PASSED       [ 46%]
   tests/unit/test_errors.py::test_build_error_sorts_diagnostics_by_source_line_and_code PASSED [ 46%]
   tests/unit/test_errors.py::test_diagnostic_is_a_frozen_pydantic_model PASSED [ 46%]
   tests/unit/test_errors.py::test_diagnostic_forbids_extra_fields PASSED   [ 46%]
   tests/unit/test_errors.py::test_format_location_includes_line_when_present PASSED [ 46%]
   tests/unit/test_errors.py::test_format_diagnostic_contract_with_all_fields PASSED [ 47%]
   tests/unit/test_errors.py::test_format_diagnostic_omits_absent_optional_parts PASSED [ 47%]
   tests/unit/test_errors.py::test_safe_value_redacts_userinfo_and_truncates PASSED [ 47%]
   tests/unit/test_errors.py::test_redact_userinfo_in_text_preserves_urls_without_credentials PASSED [ 47%]
   tests/unit/test_errors.py::test_build_error_message_uses_format_diagnostic PASSED [ 47%]
   tests/unit/test_feeds.py::test_serialize_has_xml_declaration_and_atom_namespace PASSED [ 48%]
   tests/unit/test_feeds.py::test_feed_metadata_elements PASSED             [ 48%]
   tests/unit/test_feeds.py::test_empty_feed_updated_uses_build_time PASSED [ 48%]
   tests/unit/test_feeds.py::test_feed_updated_is_newest_entry_published PASSED [ 48%]
   tests/unit/test_feeds.py::test_feed_limit_truncates_published_sequence PASSED [ 48%]
   tests/unit/test_feeds.py::test_external_entry_uses_excerpt_not_source_body PASSED [ 49%]
   tests/unit/test_feeds.py::test_internal_entry_uses_body_and_absolutizes_urls PASSED [ 49%]
   tests/unit/test_feeds.py::test_entry_authors_use_display_names PASSED    [ 49%]
   tests/unit/test_feeds.py::test_entry_without_authors_omits_author_elements PASSED [ 49%]
   tests/unit/test_feeds.py::test_canonical_url_is_entry_id PASSED          [ 49%]
   tests/unit/test_feeds.py::test_datetime_keeps_offset_and_optional_microseconds PASSED [ 50%]
   tests/unit/test_feeds.py::test_atom_is_byte_deterministic PASSED         [ 50%]
   tests/unit/test_feeds.py::test_feed_title_and_author_helpers PASSED      [ 50%]
   tests/unit/test_feeds.py::test_content_html_is_xml_escaped_once PASSED   [ 50%]
   tests/unit/test_feeds.py::test_external_excerpt_special_chars_not_double_escaped PASSED [ 50%]
   tests/unit/test_metadata.py::test_internal_adapter_values_are_frozen_pydantic_models PASSED [ 51%]
   tests/unit/test_metadata.py::test_extract_post_normalizes_and_stably_deduplicates_rst_lists PASSED [ 51%]
   tests/unit/test_metadata.py::test_extract_post_rejects_ids_absent_from_configured_taxonomy PASSED [ 51%]
   tests/unit/test_model.py::test_publication_status[None-None-draft] PASSED [ 51%]
   tests/unit/test_model.py::test_publication_status[2026-08-02T00:00:00Z-None-scheduled] PASSED [ 51%]
   tests/unit/test_model.py::test_publication_status[2026-08-01T00:00:00Z-None-published] PASSED [ 52%]
   tests/unit/test_model.py::test_publication_status[2026-07-01T00:00:00Z-2026-08-01T00:00:00Z-expired] PASSED [ 52%]
   tests/unit/test_model.py::test_optional_datetime_keeps_none PASSED       [ 52%]
   tests/unit/test_model.py::test_parse_datetime_exposes_the_datetime_parser_contract PASSED [ 52%]
   tests/unit/test_model.py::test_optional_datetime_keeps_explicit_offset PASSED [ 52%]
   tests/unit/test_model.py::test_optional_datetime_assigns_configured_timezone_to_naive_input PASSED [ 53%]
   tests/unit/test_model.py::test_optional_datetime_rejects_ambiguous_and_nonexistent_local_times[2026-10-25T02:30:00] PASSED [ 53%]
   tests/unit/test_model.py::test_optional_datetime_rejects_ambiguous_and_nonexistent_local_times[2026-03-29T02:30:00] PASSED [ 53%]
   tests/unit/test_model.py::test_publication_status_rejects_expiry_without_publication PASSED [ 53%]
   tests/unit/test_model.py::test_publication_status_rejects_expiry_at_or_before_publication PASSED [ 53%]
   tests/unit/test_model.py::test_post_is_a_frozen_pydantic_authoring_record PASSED [ 54%]
   tests/unit/test_model.py::test_post_forbids_extra_fields PASSED          [ 54%]
   tests/unit/test_model.py::test_post_rejects_naive_stored_datetimes[published_at] PASSED [ 54%]
   tests/unit/test_model.py::test_post_rejects_naive_stored_datetimes[expires_at] PASSED [ 54%]
   tests/unit/test_navigation.py::test_neighbors_skip_unpublished PASSED    [ 55%]
   tests/unit/test_navigation.py::test_neighbors_boundaries PASSED          [ 55%]
   tests/unit/test_navigation.py::test_neighbors_unknown_slug PASSED        [ 55%]
   tests/unit/test_navigation.py::test_neighbors_stable_for_same_timestamp PASSED [ 55%]
   tests/unit/test_navigation.py::test_taxonomy_navigation_sorts_labels_and_months_desc PASSED [ 55%]
   tests/unit/test_taxonomy.py::test_domain_index_is_stable_and_uses_site_timezone PASSED [ 56%]
   tests/unit/test_taxonomy.py::test_domain_index_ignores_input_mapping_order PASSED [ 56%]
   tests/unit/test_taxonomy.py::test_duplicate_slug_reports_all_locations PASSED [ 56%]
   tests/unit/test_taxonomy.py::test_published_snapshot_excludes_non_published PASSED [ 56%]
   tests/unit/test_taxonomy.py::test_auto_register_uses_id_as_label_for_open_taxonomies PASSED [ 56%]
   tests/unit/test_taxonomy.py::test_allowlist_uses_configured_labels_and_only_used_ids PASSED [ 57%]
   tests/unit/test_taxonomy.py::test_allowlist_rejects_undefined_taxonomy_ids PASSED [ 57%]
   tests/unit/test_taxonomy.py::test_month_axis_uses_site_timezone_boundary PASSED [ 57%]
   tests/unit/test_taxonomy.py::test_published_sort_key_orders_newest_then_slug_then_docname PASSED [ 57%]
   tests/unit/test_taxonomy.py::test_domain_index_is_frozen_pydantic_model PASSED [ 57%]
   tests/unit/test_theme_api.py::test_invalid_manifest[manifest0-maatlog.theme.manifest-invalid] PASSED [ 58%]
   tests/unit/test_theme_api.py::test_invalid_manifest[manifest1-maatlog.theme.api-incompatible] PASSED [ 58%]
   tests/unit/test_theme_api.py::test_invalid_manifest[manifest2-maatlog.theme.api-incompatible] PASSED [ 58%]
   tests/unit/test_theme_api.py::test_invalid_manifest[manifest3-maatlog.theme.manifest-invalid] PASSED [ 58%]
   tests/unit/test_theme_api.py::test_manifest_invalid_diagnostic_includes_theme_chain_and_core PASSED [ 58%]
   tests/unit/test_theme_api.py::test_api_incompatible_diagnostic_includes_theme_chain_core_and_theme_api PASSED [ 59%]
   tests/unit/test_theme_api.py::test_valid_manifest_inherits_base PASSED   [ 59%]
   tests/unit/test_theme_api.py::test_valid_manifest_standalone PASSED      [ 59%]
   tests/unit/test_theme_api.py::test_core_is_compatible_with_equal_or_lower_minor PASSED [ 59%]
   tests/unit/test_theme_api.py::test_load_maatlog_section_reads_toml PASSED [ 59%]
   tests/unit/test_theme_api.py::test_load_maatlog_section_requires_table PASSED [ 60%]
   tests/unit/test_theme_api.py::test_validate_selected_theme_hard_fails_missing_manifest PASSED [ 60%]
   tests/unit/test_theme_api.py::test_theme_models_are_frozen_pydantic PASSED [ 60%]
   tests/unit/test_theme_api.py::test_required_contract_constants PASSED    [ 60%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[] PASSED              [ 60%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[/docs] PASSED         [ 61%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[ftp://example.com] PASSED [ 61%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[https://u:p@example.com] PASSED [ 61%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[https://example.com/#x] PASSED [ 61%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[https://example.com/?q=1] PASSED [ 61%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[https://example.com#frag] PASSED [ 62%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[not-a-url] PASSED     [ 62%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[http://] PASSED       [ 62%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[None] PASSED          [ 62%]
   tests/unit/test_urls.py::test_invalid_baseurl_redacts_userinfo_in_diagnostic PASSED [ 62%]
   tests/unit/test_urls.py::test_invalid_baseurl_redacts_userinfo_with_invalid_port PASSED [ 63%]
   tests/unit/test_urls.py::test_validate_baseurl_normalizes_trailing_slash[https://example.com-https://example.com/] PASSED [ 63%]
   tests/unit/test_urls.py::test_validate_baseurl_normalizes_trailing_slash[https://example.com/-https://example.com/] PASSED [ 63%]
   tests/unit/test_urls.py::test_validate_baseurl_normalizes_trailing_slash[https://example.com/docs-https://example.com/docs/] PASSED [ 63%]
   tests/unit/test_urls.py::test_validate_baseurl_normalizes_trailing_slash[https://example.com/docs/-https://example.com/docs/] PASSED [ 64%]
   tests/unit/test_urls.py::test_validate_baseurl_normalizes_trailing_slash[http://example.com:8080/blog-http://example.com:8080/blog/] PASSED [ 64%]
   tests/unit/test_urls.py::test_post_url_roles PASSED                      [ 64%]
   tests/unit/test_urls.py::test_post_url_roles_prefer_explicit_canonical PASSED [ 64%]
   tests/unit/test_urls.py::test_absolute_page_url_joins_with_urllib_not_os_path PASSED [ 64%]
   tests/unit/test_urls.py::test_absolute_page_url_accepts_base_without_trailing_slash PASSED [ 65%]
   tests/unit/test_urls.py::test_absolutize_url_roles[#section-https://example.com/blog/post/-https://example.com/blog/post/#section] PASSED [ 65%]
   tests/unit/test_urls.py::test_absolutize_url_roles[images/cover.png-https://example.com/blog/post/-https://example.com/blog/post/images/cover.png] PASSED [ 65%]
   tests/unit/test_urls.py::test_absolutize_url_roles[../other.html-https://example.com/blog/post/-https://example.com/blog/other.html] PASSED [ 65%]
   tests/unit/test_urls.py::test_absolutize_url_roles[https://cdn.example/a.png-https://example.com/blog/post/-https://cdn.example/a.png] PASSED [ 65%]
   tests/unit/test_urls.py::test_absolutize_url_roles[mailto:author@example.com-https://example.com/blog/post/-mailto:author@example.com] PASSED [ 66%]
   tests/unit/test_urls.py::test_absolutize_url_roles[tel:+1-555-0100-https://example.com/blog/post/-tel:+1-555-0100] PASSED [ 66%]
   tests/unit/test_urls.py::test_absolutize_url_roles[data:text/plain;base64,SGVsbG8=-https://example.com/blog/post/-data:text/plain;base64,SGVsbG8=] PASSED [ 66%]
   tests/unit/test_urls.py::test_absolutize_fragment_urls_rewrites_href_and_src_only PASSED [ 66%]
   tests/unit/test_urls.py::test_absolutize_fragment_urls_preserves_text_and_comments PASSED [ 66%]
   tests/unit/test_urls.py::test_redact_url_strips_userinfo PASSED          [ 67%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_accepts_existing_regular_file PASSED [ 67%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[missing.png-maatlog.image.missing] PASSED [ 67%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[https://example.com/cover.png-maatlog.image.invalid] PASSED [ 67%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[https://[-maatlog.image.invalid] PASSED [ 67%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[bad%00.png-maatlog.image.invalid] PASSED [ 68%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[images/cover.png?size=large-maatlog.image.invalid] PASSED [ 68%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[images/cover.png#hero-maatlog.image.invalid] PASSED [ 68%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[/absolute.png-maatlog.image.invalid] PASSED [ 68%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[../../outside.png-maatlog.image.invalid] PASSED [ 68%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[images-maatlog.image.missing] PASSED [ 69%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[-maatlog.image.invalid] PASSED [ 69%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_escape_symlink PASSED [ 69%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_internal_symlinks[file] PASSED [ 69%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_internal_symlinks[directory] PASSED [ 69%]
   tests/unit/test_views.py::test_empty_context_has_all_public_keys PASSED  [ 70%]
   tests/unit/test_views.py::test_empty_context_defaults PASSED             [ 70%]
   tests/unit/test_views.py::test_external_post_does_not_expose_body_html PASSED [ 70%]
   tests/unit/test_views.py::test_internal_post_keeps_body_html PASSED      [ 70%]
   tests/unit/test_views.py::test_build_post_context_sets_page_kind PASSED  [ 70%]
   tests/unit/test_views.py::test_as_template_mapping_preserves_public_key_order PASSED [ 71%]
   tools/public_sync/tests/test_ack.py::test_ack_stages_only_the_new_public_gitlink PASSED [ 71%]
   tools/public_sync/tests/test_ack.py::test_ack_when_parent_shared_matches_public_p1 PASSED [ 71%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_unimported_shared_differences PASSED [ 71%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_shared_to_public_owned_rename PASSED [ 71%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_dirty_parent PASSED [ 72%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_dirty_public_checkout PASSED [ 72%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_non_fast_forward PASSED [ 72%]
   tools/public_sync/tests/test_ack.py::test_ack_nothing_when_p0_equals_p1 PASSED [ 72%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_unclassified_parent_paths PASSED [ 73%]
   tools/public_sync/tests/test_bootstrap_export.py::test_unborn_public_fixture_is_unborn PASSED [ 73%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_stages_shared_files_without_committing PASSED [ 73%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_does_not_invent_optional_public_files PASSED [ 73%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_cli_prints_contract PASSED [ 73%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_destination_with_commit PASSED [ 74%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_dirty_destination_untracked PASSED [ 74%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_wrong_remote PASSED [ 74%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_non_absolute_destination PASSED [ 74%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_destination_inside_parent PASSED [ 74%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_non_git_directory PASSED [ 75%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_reports_modified_destination_after_scanner_failure PASSED [ 75%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_cli_maps_parent_head_failure_to_environment PASSED [ 75%]
   tools/public_sync/tests/test_cli.py::test_status_synchronized_prints_json_and_exits_zero PASSED [ 75%]
   tools/public_sync/tests/test_cli.py::test_status_export_required_exits_two PASSED [ 75%]
   tools/public_sync/tests/test_cli.py::test_status_ci_export_required_exits_zero PASSED [ 76%]
   tools/public_sync/tests/test_cli.py::test_status_ci_import_required_exits_two PASSED [ 76%]
   tools/public_sync/tests/test_cli.py::test_status_import_required_exits_two PASSED [ 76%]
   tools/public_sync/tests/test_cli.py::test_status_public_only_next_action_is_ack PASSED [ 76%]
   tools/public_sync/tests/test_cli.py::test_status_unclassified_before_remote_has_null_refs PASSED [ 76%]
   tools/public_sync/tests/test_cli.py::test_status_environment_error_exits_four_without_traceback PASSED [ 77%]
   tools/public_sync/tests/test_cli.py::test_import_unsafe_sync_error_exits_three PASSED [ 77%]
   tools/public_sync/tests/test_cli.py::test_import_ack_required_exits_two PASSED [ 77%]
   tools/public_sync/tests/test_cli.py::test_import_merge_conflict_exits_three PASSED [ 77%]
   tools/public_sync/tests/test_cli.py::test_successful_operation_prints_one_json_object[import] PASSED [ 77%]
   tools/public_sync/tests/test_cli.py::test_successful_operation_prints_one_json_object[export] PASSED [ 78%]
   tools/public_sync/tests/test_cli.py::test_successful_operation_prints_one_json_object[ack] PASSED [ 78%]
   tools/public_sync/tests/test_cli.py::test_export_cli_no_remote_mutation_and_cleanup_hint PASSED [ 78%]
   tools/public_sync/tests/test_cli.py::test_ack_cli_no_remote_mutation PASSED [ 78%]
   tools/public_sync/tests/test_cli.py::test_export_existing_worktree_cli_stderr_names_owner PASSED [ 78%]
   tools/public_sync/tests/test_cli.py::test_export_cli_post_create_failure_leaves_worktree_and_cleanup_on_stderr PASSED [ 79%]
   tools/public_sync/tests/test_export.py::test_export_preserves_public_owned_files_and_remote PASSED [ 79%]
   tools/public_sync/tests/test_export.py::test_export_stages_shared_file_deletion PASSED [ 79%]
   tools/public_sync/tests/test_export.py::test_export_reports_non_ascii_staged_paths PASSED [ 79%]
   tools/public_sync/tests/test_export.py::test_export_parity_failure_names_the_dropped_path PASSED [ 79%]
   tools/public_sync/tests/test_export.py::test_export_refuses_when_public_advanced PASSED [ 80%]
   tools/public_sync/tests/test_export.py::test_export_rejects_dirty_parent PASSED [ 80%]
   tools/public_sync/tests/test_export.py::test_export_rejects_dirty_public_checkout PASSED [ 80%]
   tools/public_sync/tests/test_export.py::test_export_rejects_unclassified_parent_paths PASSED [ 80%]
   tools/public_sync/tests/test_export.py::test_export_existing_worktree_path_names_public_owner PASSED [ 80%]
   tools/public_sync/tests/test_export.py::test_export_leaves_worktree_when_post_create_step_fails PASSED [ 81%]
   tools/public_sync/tests/test_git.py::test_reads_matching_gitlink_checkout_and_remote PASSED [ 81%]
   tools/public_sync/tests/test_git.py::test_rejects_wrong_remote PASSED    [ 81%]
   tools/public_sync/tests/test_git.py::test_rejects_dirty_public_checkout PASSED [ 81%]
   tools/public_sync/tests/test_git.py::test_rejects_attached_public_head PASSED [ 82%]
   tools/public_sync/tests/test_git.py::test_gitlink_oid_parses_submodule_entry PASSED [ 82%]
   tools/public_sync/tests/test_git.py::test_gitlink_oid_parses_a_path_containing_a_space PASSED [ 82%]
   tools/public_sync/tests/test_git.py::test_gitlink_oid_rejects_regular_tree_entry PASSED [ 82%]
   tools/public_sync/tests/test_git.py::test_read_public_refs_fetches_advanced_main PASSED [ 82%]
   tools/public_sync/tests/test_git.py::test_is_ancestor_detects_fast_forward PASSED [ 83%]
   tools/public_sync/tests/test_git.py::test_symbolic_ref_detached_returns_one PASSED [ 83%]
   tools/public_sync/tests/test_git.py::test_symbolic_ref_on_branch_returns_zero PASSED [ 83%]
   tools/public_sync/tests/test_git.py::test_symbolic_ref_invalid_repo_returns_128 PASSED [ 83%]
   tools/public_sync/tests/test_git.py::test_ensure_clean_rejects_dirty_parent PASSED [ 83%]
   tools/public_sync/tests/test_git.py::test_add_worktree_and_stage_gitlink PASSED [ 84%]
   tools/public_sync/tests/test_import.py::test_import_prepares_only_a_local_parent_worktree PASSED [ 84%]
   tools/public_sync/tests/test_import.py::test_import_conflict_creates_no_branch_or_worktree PASSED [ 84%]
   tools/public_sync/tests/test_import.py::test_import_public_only_changes_require_ack PASSED [ 84%]
   tools/public_sync/tests/test_import.py::test_import_rejects_dirty_parent PASSED [ 84%]
   tools/public_sync/tests/test_import.py::test_import_rejects_dirty_public_checkout PASSED [ 85%]
   tools/public_sync/tests/test_import.py::test_import_rejects_unclassified_parent_paths_before_remote PASSED [ 85%]
   tools/public_sync/tests/test_import.py::test_import_uses_origin_main_for_parent_snapshot_and_worktree PASSED [ 85%]
   tools/public_sync/tests/test_import.py::test_import_rejects_non_fast_forward_as_unsafe PASSED [ 85%]
   tools/public_sync/tests/test_import.py::test_import_rejects_shared_file_ignored_by_parent PASSED [ 85%]
   tools/public_sync/tests/test_import.py::test_import_reports_non_ascii_staged_paths PASSED [ 86%]
   tools/public_sync/tests/test_manifest.py::test_repository_manifest_classifies_exact_paths PASSED [ 86%]
   tools/public_sync/tests/test_manifest.py::test_rejects_unsafe_path[../secret] PASSED [ 86%]
   tools/public_sync/tests/test_manifest.py::test_rejects_unsafe_path[/absolute] PASSED [ 86%]
   tools/public_sync/tests/test_manifest.py::test_rejects_unsafe_path[src/../secret] PASSED [ 86%]
   tools/public_sync/tests/test_manifest.py::test_rejects_unsafe_path[.] PASSED [ 87%]
   tools/public_sync/tests/test_manifest.py::test_rejects_cross_ownership_overlap PASSED [ 87%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base0-ours0-theirs0-expected0-None] PASSED [ 87%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base1-ours1-theirs1-expected1-None] PASSED [ 87%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base2-ours2-theirs2-expected2-None] PASSED [ 87%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base3-None-theirs3-None-delete-modify] PASSED [ 88%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[None-ours4-theirs4-expected4-None] PASSED [ 88%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[None-ours5-theirs5-None-add-add] PASSED [ 88%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base6-ours6-theirs6-None-mode] PASSED [ 88%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base7-ours7-theirs7-None-binary] PASSED [ 88%]
   tools/public_sync/tests/test_merge.py::test_disjoint_utf8_text_edits_merge_cleanly PASSED [ 89%]
   tools/public_sync/tests/test_merge.py::test_clean_merge_keeps_rst_section_underlines PASSED [ 89%]
   tools/public_sync/tests/test_merge.py::test_same_line_edit_is_content_conflict PASSED [ 89%]
   tools/public_sync/tests/test_merge.py::test_fake_merge_file_returncode_2_is_content_conflict_without_markers PASSED [ 89%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_parent_workflow_is_a_private_superset PASSED [ 89%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_gitleaks_installer_and_parent_ci_share_approved_pin PASSED [ 90%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_ci_status_exit_mapping[synchronized-0] PASSED [ 90%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_ci_status_exit_mapping[export-required-0] PASSED [ 90%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_ci_status_exit_mapping[import-required-2] PASSED [ 90%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_ci_status_exit_mapping[unsafe-3] PASSED [ 91%]
   tools/public_sync/tests/test_public_owned_bootstrap_files.py::test_public_gitignore_does_not_ignore_product_roots PASSED [ 91%]
   tools/public_sync/tests/test_public_owned_bootstrap_files.py::test_public_workflow_permissions_are_contents_read_only PASSED [ 91%]
   tools/public_sync/tests/test_repository_contract.py::test_both_submodule_contracts_are_recorded PASSED [ 91%]
   tools/public_sync/tests/test_repository_contract.py::test_public_checkout_is_detached_at_parent_gitlink PASSED [ 91%]
   tools/public_sync/tests/test_safety.py::test_scan_uses_redacted_directory_mode_with_pinned_config PASSED [ 92%]
   tools/public_sync/tests/test_safety.py::test_scan_passes_config_flag_so_the_scanned_tree_cannot_supply_one PASSED [ 92%]
   tools/public_sync/tests/test_safety.py::test_scan_drops_gitleaks_config_from_the_child_environment PASSED [ 92%]
   tools/public_sync/tests/test_safety.py::test_scanner_environment_removes_only_the_config_override PASSED [ 92%]
   tools/public_sync/tests/test_safety.py::test_config_path_points_at_the_parent_owned_file PASSED [ 92%]
   tools/public_sync/tests/test_safety.py::test_scan_missing_config_fails_closed PASSED [ 93%]
   tools/public_sync/tests/test_safety.py::test_scan_rejects_a_secret_result PASSED [ 93%]
   tools/public_sync/tests/test_safety.py::test_scan_missing_executable_raises_unavailable PASSED [ 93%]
   tools/public_sync/tests/test_safety.py::test_scan_unexpected_exit_raises_unavailable PASSED [ 93%]
   tools/public_sync/tests/test_safety.py::test_scan_detects_a_secret_despite_a_permissive_config_in_the_tree PASSED [ 93%]
   tools/public_sync/tests/test_shared_quality_entrypoint.py::test_shared_quality_entrypoint_is_public_safe PASSED [ 94%]
   tools/public_sync/tests/test_shared_quality_entrypoint.py::test_shared_readmes_do_not_disclose_private_environment PASSED [ 94%]
   tools/public_sync/tests/test_shared_quality_entrypoint.py::test_shared_quality_entrypoint_is_cwd_independent PASSED [ 94%]
   tools/public_sync/tests/test_shared_quality_entrypoint.py::test_tracked_shared_text_is_public_safe PASSED [ 94%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_replaces_only_shared_roots PASSED [ 94%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_rejects_a_tracked_symlink PASSED [ 95%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_uses_only_tracked_files PASSED [ 95%]
   tools/public_sync/tests/test_snapshot.py::test_file_root_round_trip_preserves_executable_mode PASSED [ 95%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_deletes_missing_file_root_only PASSED [ 95%]
   tools/public_sync/tests/test_snapshot.py::test_regular_file_round_trip_preserves_bytes PASSED [ 95%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_rejects_missing_worktree_file PASSED [ 96%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_rejects_gitlink_entry PASSED [ 96%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_rejects_fifo_worktree_entry PASSED [ 96%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_commit_reads_blob_from_object_store PASSED [ 96%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_digest_distinguishes_entry_boundaries PASSED [ 96%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_digest_is_stable_for_same_content PASSED [ 97%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_rejects_unsafe_blob_mode PASSED [ 97%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_refuses_to_write_through_a_symlinked_ancestor PASSED [ 97%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_refuses_to_remove_through_a_symlinked_ancestor PASSED [ 97%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_still_removes_a_symlinked_root_itself PASSED [ 97%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_entries_are_immutable PASSED [ 98%]
   tools/public_sync/tests/test_state.py::test_unclassified_parent_paths_lists_only_unknown PASSED [ 98%]
   tools/public_sync/tests/test_state.py::test_synchronized_when_gitlink_and_shared_match PASSED [ 98%]
   tools/public_sync/tests/test_state.py::test_parent_shared_edit_requires_export PASSED [ 98%]
   tools/public_sync/tests/test_state.py::test_public_shared_fast_forward_requires_import PASSED [ 98%]
   tools/public_sync/tests/test_state.py::test_public_shared_to_public_owned_rename_requires_import PASSED [ 99%]
   tools/public_sync/tests/test_state.py::test_public_only_fast_forward_requires_ack PASSED [ 99%]
   tools/public_sync/tests/test_state.py::test_public_rewritten_history_is_unsafe PASSED [ 99%]
   tools/public_sync/tests/test_state.py::test_unclassified_parent_path_is_unsafe PASSED [ 99%]
   tools/public_sync/tests/test_state.py::test_unclassified_path_in_public_diff_is_unsafe PASSED [100%]

   ======================== 489 passed in 83.21s (0:01:23) ========================
   89 files already formatted
   All checks passed!
   0 errors, 0 warnings, 0 informations
   ============================= test session starts ==============================
   platform linux -- Python 3.14.4, pytest-9.1.1, pluggy-1.6.0 -- /tmp/maatlog-phase4-session3.MsKH1Z/repo/.venv/bin/python
   cachedir: .pytest_cache
   rootdir: /tmp/maatlog-phase4-session3.MsKH1Z/repo
   configfile: pyproject.toml
   collecting ... collected 13 items

   tests/acceptance/test_distribution.py::test_public_interfaces_are_documented PASSED [  7%]
   tests/acceptance/test_distribution.py::test_authoring_documents_myst_yaml_string_quoting PASSED [ 15%]
   tests/acceptance/test_distribution.py::test_readme_covers_install_and_quickstart PASSED [ 23%]
   tests/acceptance/test_distribution.py::test_wheel_contains_themes_and_package_data PASSED [ 30%]
   tests/acceptance/test_distribution.py::test_sdist_exists_alongside_wheel PASSED [ 38%]
   tests/acceptance/test_distribution.py::test_distribution_gate_rejects_parent_only_tooling[maatlog-0.1.0/sync/gitleaks.toml] PASSED [ 46%]
   tests/acceptance/test_distribution.py::test_distribution_gate_rejects_parent_only_tooling[maatlog-0.1.0/tools/devenv_migration/tests/test_root_contract.py] PASSED [ 53%]
   tests/acceptance/test_distribution.py::test_wheel_has_license_and_no_private_paths PASSED [ 61%]
   tests/acceptance/test_distribution.py::test_sdist_has_license_and_no_private_paths PASSED [ 69%]
   tests/acceptance/test_distribution.py::test_wheel_builds_acceptance_site PASSED [ 76%]
   tests/acceptance/test_distribution.py::test_sdist_builds_acceptance_site PASSED [ 84%]
   tests/acceptance/test_distribution.py::test_setup_metadata_declares_parallel_write_safe PASSED [ 92%]
   tests/acceptance/test_distribution.py::test_extension_and_atom_share_distribution_version PASSED [100%]

   ============================== 13 passed in 8.49s ==============================

標準エラー出力::

   Using CPython 3.14.4 interpreter at: /usr/bin/python3
   Resolved 40 packages in 0.99ms
   Using CPython 3.14.4 interpreter at: /usr/bin/python3
   Creating virtual environment at: .venv
   Resolved 40 packages in 1ms
      Building maatlog @ file:///tmp/maatlog-phase4-session3.MsKH1Z/repo
         Built maatlog @ file:///tmp/maatlog-phase4-session3.MsKH1Z/repo
   Prepared 1 package in 8ms
   Installed 39 packages in 377ms
    + alabaster==1.0.0
    + annotated-types==0.8.0
    + babel==2.18.0
    + certifi==2026.7.22
    + charset-normalizer==3.4.9
    + docutils==0.22.4
    + idna==3.18
    + imagesize==2.0.0
    + iniconfig==2.3.0
    + jinja2==3.1.6
    + maatlog==0.1.0 (from file:///tmp/maatlog-phase4-session3.MsKH1Z/repo)
    + markdown-it-py==4.2.0
    + markupsafe==3.0.3
    + mdit-py-plugins==0.6.1
    + mdurl==0.1.2
    + myst-parser==5.1.0
    + nodeenv==1.10.0
    + packaging==26.3
    + pluggy==1.6.0
    + pydantic==2.13.4
    + pydantic-core==2.46.4
    + pygments==2.20.0
    + pyright==1.1.411
    + pytest==9.1.1
    + pyyaml==6.0.3
    + requests==2.34.2
    + roman-numerals==4.1.0
    + ruff==0.16.2
    + snowballstemmer==3.1.1
    + sphinx==9.1.0
    + sphinxcontrib-applehelp==2.0.0
    + sphinxcontrib-devhelp==2.0.0
    + sphinxcontrib-htmlhelp==2.1.0
    + sphinxcontrib-jsmath==1.0.1
    + sphinxcontrib-qthelp==2.0.0
    + sphinxcontrib-serializinghtml==2.0.0
    + typing-extensions==4.16.0
    + typing-inspection==0.4.3
    + urllib3==2.7.0
   Building source distribution...
   Building wheel from source distribution...
   Successfully built dist/maatlog-0.1.0.tar.gz
   Successfully built dist/maatlog-0.1.0-py3-none-any.whl

**コマンド 6** （UTC 2026-08-12T12:54:10Z、終了コード 0）

実行コマンド::

   uv run pytest tools/devenv_migration/tests tools/public_sync/tests -v

標準出力::

   ============================= test session starts ==============================
   platform linux -- Python 3.14.4, pytest-9.1.1, pluggy-1.6.0 -- /tmp/maatlog-phase4-session3.MsKH1Z/repo/.venv/bin/python
   cachedir: .pytest_cache
   rootdir: /tmp/maatlog-phase4-session3.MsKH1Z/repo
   configfile: pyproject.toml
   collecting ... collected 148 items

   tools/devenv_migration/tests/test_root_contract.py::test_root_entries_are_tracked_real_files PASSED [  0%]
   tools/devenv_migration/tests/test_root_contract.py::test_devenv_submodule_remains_pinned PASSED [  1%]
   tools/devenv_migration/tests/test_root_contract.py::test_old_devenv_drift_hook_is_absent PASSED [  2%]
   tools/devenv_migration/tests/test_root_contract.py::test_restructure_backup_is_ignored_by_tracked_rules PASSED [  2%]
   tools/devenv_migration/tests/test_root_contract.py::test_operational_config_has_no_legacy_devenv_path PASSED [  3%]
   tools/devenv_migration/tests/test_root_contract.py::test_lock_and_license_are_tracked PASSED [  4%]
   tools/devenv_migration/tests/test_root_contract.py::test_license_is_approved_mit_text PASSED [  4%]
   tools/public_sync/tests/test_ack.py::test_ack_stages_only_the_new_public_gitlink PASSED [  5%]
   tools/public_sync/tests/test_ack.py::test_ack_when_parent_shared_matches_public_p1 PASSED [  6%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_unimported_shared_differences PASSED [  6%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_shared_to_public_owned_rename PASSED [  7%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_dirty_parent PASSED [  8%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_dirty_public_checkout PASSED [  8%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_non_fast_forward PASSED [  9%]
   tools/public_sync/tests/test_ack.py::test_ack_nothing_when_p0_equals_p1 PASSED [ 10%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_unclassified_parent_paths PASSED [ 10%]
   tools/public_sync/tests/test_bootstrap_export.py::test_unborn_public_fixture_is_unborn PASSED [ 11%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_stages_shared_files_without_committing PASSED [ 12%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_does_not_invent_optional_public_files PASSED [ 12%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_cli_prints_contract PASSED [ 13%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_destination_with_commit PASSED [ 14%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_dirty_destination_untracked PASSED [ 14%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_wrong_remote PASSED [ 15%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_non_absolute_destination PASSED [ 16%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_destination_inside_parent PASSED [ 16%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_non_git_directory PASSED [ 17%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_reports_modified_destination_after_scanner_failure PASSED [ 18%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_cli_maps_parent_head_failure_to_environment PASSED [ 18%]
   tools/public_sync/tests/test_cli.py::test_status_synchronized_prints_json_and_exits_zero PASSED [ 19%]
   tools/public_sync/tests/test_cli.py::test_status_export_required_exits_two PASSED [ 20%]
   tools/public_sync/tests/test_cli.py::test_status_ci_export_required_exits_zero PASSED [ 20%]
   tools/public_sync/tests/test_cli.py::test_status_ci_import_required_exits_two PASSED [ 21%]
   tools/public_sync/tests/test_cli.py::test_status_import_required_exits_two PASSED [ 22%]
   tools/public_sync/tests/test_cli.py::test_status_public_only_next_action_is_ack PASSED [ 22%]
   tools/public_sync/tests/test_cli.py::test_status_unclassified_before_remote_has_null_refs PASSED [ 23%]
   tools/public_sync/tests/test_cli.py::test_status_environment_error_exits_four_without_traceback PASSED [ 24%]
   tools/public_sync/tests/test_cli.py::test_import_unsafe_sync_error_exits_three PASSED [ 25%]
   tools/public_sync/tests/test_cli.py::test_import_ack_required_exits_two PASSED [ 25%]
   tools/public_sync/tests/test_cli.py::test_import_merge_conflict_exits_three PASSED [ 26%]
   tools/public_sync/tests/test_cli.py::test_successful_operation_prints_one_json_object[import] PASSED [ 27%]
   tools/public_sync/tests/test_cli.py::test_successful_operation_prints_one_json_object[export] PASSED [ 27%]
   tools/public_sync/tests/test_cli.py::test_successful_operation_prints_one_json_object[ack] PASSED [ 28%]
   tools/public_sync/tests/test_cli.py::test_export_cli_no_remote_mutation_and_cleanup_hint PASSED [ 29%]
   tools/public_sync/tests/test_cli.py::test_ack_cli_no_remote_mutation PASSED [ 29%]
   tools/public_sync/tests/test_cli.py::test_export_existing_worktree_cli_stderr_names_owner PASSED [ 30%]
   tools/public_sync/tests/test_cli.py::test_export_cli_post_create_failure_leaves_worktree_and_cleanup_on_stderr PASSED [ 31%]
   tools/public_sync/tests/test_export.py::test_export_preserves_public_owned_files_and_remote PASSED [ 31%]
   tools/public_sync/tests/test_export.py::test_export_stages_shared_file_deletion PASSED [ 32%]
   tools/public_sync/tests/test_export.py::test_export_reports_non_ascii_staged_paths PASSED [ 33%]
   tools/public_sync/tests/test_export.py::test_export_parity_failure_names_the_dropped_path PASSED [ 33%]
   tools/public_sync/tests/test_export.py::test_export_refuses_when_public_advanced PASSED [ 34%]
   tools/public_sync/tests/test_export.py::test_export_rejects_dirty_parent PASSED [ 35%]
   tools/public_sync/tests/test_export.py::test_export_rejects_dirty_public_checkout PASSED [ 35%]
   tools/public_sync/tests/test_export.py::test_export_rejects_unclassified_parent_paths PASSED [ 36%]
   tools/public_sync/tests/test_export.py::test_export_existing_worktree_path_names_public_owner PASSED [ 37%]
   tools/public_sync/tests/test_export.py::test_export_leaves_worktree_when_post_create_step_fails PASSED [ 37%]
   tools/public_sync/tests/test_git.py::test_reads_matching_gitlink_checkout_and_remote PASSED [ 38%]
   tools/public_sync/tests/test_git.py::test_rejects_wrong_remote PASSED    [ 39%]
   tools/public_sync/tests/test_git.py::test_rejects_dirty_public_checkout PASSED [ 39%]
   tools/public_sync/tests/test_git.py::test_rejects_attached_public_head PASSED [ 40%]
   tools/public_sync/tests/test_git.py::test_gitlink_oid_parses_submodule_entry PASSED [ 41%]
   tools/public_sync/tests/test_git.py::test_gitlink_oid_parses_a_path_containing_a_space PASSED [ 41%]
   tools/public_sync/tests/test_git.py::test_gitlink_oid_rejects_regular_tree_entry PASSED [ 42%]
   tools/public_sync/tests/test_git.py::test_read_public_refs_fetches_advanced_main PASSED [ 43%]
   tools/public_sync/tests/test_git.py::test_is_ancestor_detects_fast_forward PASSED [ 43%]
   tools/public_sync/tests/test_git.py::test_symbolic_ref_detached_returns_one PASSED [ 44%]
   tools/public_sync/tests/test_git.py::test_symbolic_ref_on_branch_returns_zero PASSED [ 45%]
   tools/public_sync/tests/test_git.py::test_symbolic_ref_invalid_repo_returns_128 PASSED [ 45%]
   tools/public_sync/tests/test_git.py::test_ensure_clean_rejects_dirty_parent PASSED [ 46%]
   tools/public_sync/tests/test_git.py::test_add_worktree_and_stage_gitlink PASSED [ 47%]
   tools/public_sync/tests/test_import.py::test_import_prepares_only_a_local_parent_worktree PASSED [ 47%]
   tools/public_sync/tests/test_import.py::test_import_conflict_creates_no_branch_or_worktree PASSED [ 48%]
   tools/public_sync/tests/test_import.py::test_import_public_only_changes_require_ack PASSED [ 49%]
   tools/public_sync/tests/test_import.py::test_import_rejects_dirty_parent PASSED [ 50%]
   tools/public_sync/tests/test_import.py::test_import_rejects_dirty_public_checkout PASSED [ 50%]
   tools/public_sync/tests/test_import.py::test_import_rejects_unclassified_parent_paths_before_remote PASSED [ 51%]
   tools/public_sync/tests/test_import.py::test_import_uses_origin_main_for_parent_snapshot_and_worktree PASSED [ 52%]
   tools/public_sync/tests/test_import.py::test_import_rejects_non_fast_forward_as_unsafe PASSED [ 52%]
   tools/public_sync/tests/test_import.py::test_import_rejects_shared_file_ignored_by_parent PASSED [ 53%]
   tools/public_sync/tests/test_import.py::test_import_reports_non_ascii_staged_paths PASSED [ 54%]
   tools/public_sync/tests/test_manifest.py::test_repository_manifest_classifies_exact_paths PASSED [ 54%]
   tools/public_sync/tests/test_manifest.py::test_rejects_unsafe_path[../secret] PASSED [ 55%]
   tools/public_sync/tests/test_manifest.py::test_rejects_unsafe_path[/absolute] PASSED [ 56%]
   tools/public_sync/tests/test_manifest.py::test_rejects_unsafe_path[src/../secret] PASSED [ 56%]
   tools/public_sync/tests/test_manifest.py::test_rejects_unsafe_path[.] PASSED [ 57%]
   tools/public_sync/tests/test_manifest.py::test_rejects_cross_ownership_overlap PASSED [ 58%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base0-ours0-theirs0-expected0-None] PASSED [ 58%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base1-ours1-theirs1-expected1-None] PASSED [ 59%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base2-ours2-theirs2-expected2-None] PASSED [ 60%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base3-None-theirs3-None-delete-modify] PASSED [ 60%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[None-ours4-theirs4-expected4-None] PASSED [ 61%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[None-ours5-theirs5-None-add-add] PASSED [ 62%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base6-ours6-theirs6-None-mode] PASSED [ 62%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base7-ours7-theirs7-None-binary] PASSED [ 63%]
   tools/public_sync/tests/test_merge.py::test_disjoint_utf8_text_edits_merge_cleanly PASSED [ 64%]
   tools/public_sync/tests/test_merge.py::test_clean_merge_keeps_rst_section_underlines PASSED [ 64%]
   tools/public_sync/tests/test_merge.py::test_same_line_edit_is_content_conflict PASSED [ 65%]
   tools/public_sync/tests/test_merge.py::test_fake_merge_file_returncode_2_is_content_conflict_without_markers PASSED [ 66%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_parent_workflow_is_a_private_superset PASSED [ 66%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_gitleaks_installer_and_parent_ci_share_approved_pin PASSED [ 67%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_ci_status_exit_mapping[synchronized-0] PASSED [ 68%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_ci_status_exit_mapping[export-required-0] PASSED [ 68%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_ci_status_exit_mapping[import-required-2] PASSED [ 69%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_ci_status_exit_mapping[unsafe-3] PASSED [ 70%]
   tools/public_sync/tests/test_public_owned_bootstrap_files.py::test_public_gitignore_does_not_ignore_product_roots PASSED [ 70%]
   tools/public_sync/tests/test_public_owned_bootstrap_files.py::test_public_workflow_permissions_are_contents_read_only PASSED [ 71%]
   tools/public_sync/tests/test_repository_contract.py::test_both_submodule_contracts_are_recorded PASSED [ 72%]
   tools/public_sync/tests/test_repository_contract.py::test_public_checkout_is_detached_at_parent_gitlink PASSED [ 72%]
   tools/public_sync/tests/test_safety.py::test_scan_uses_redacted_directory_mode_with_pinned_config PASSED [ 73%]
   tools/public_sync/tests/test_safety.py::test_scan_passes_config_flag_so_the_scanned_tree_cannot_supply_one PASSED [ 74%]
   tools/public_sync/tests/test_safety.py::test_scan_drops_gitleaks_config_from_the_child_environment PASSED [ 75%]
   tools/public_sync/tests/test_safety.py::test_scanner_environment_removes_only_the_config_override PASSED [ 75%]
   tools/public_sync/tests/test_safety.py::test_config_path_points_at_the_parent_owned_file PASSED [ 76%]
   tools/public_sync/tests/test_safety.py::test_scan_missing_config_fails_closed PASSED [ 77%]
   tools/public_sync/tests/test_safety.py::test_scan_rejects_a_secret_result PASSED [ 77%]
   tools/public_sync/tests/test_safety.py::test_scan_missing_executable_raises_unavailable PASSED [ 78%]
   tools/public_sync/tests/test_safety.py::test_scan_unexpected_exit_raises_unavailable PASSED [ 79%]
   tools/public_sync/tests/test_safety.py::test_scan_detects_a_secret_despite_a_permissive_config_in_the_tree PASSED [ 79%]
   tools/public_sync/tests/test_shared_quality_entrypoint.py::test_shared_quality_entrypoint_is_public_safe PASSED [ 80%]
   tools/public_sync/tests/test_shared_quality_entrypoint.py::test_shared_readmes_do_not_disclose_private_environment PASSED [ 81%]
   tools/public_sync/tests/test_shared_quality_entrypoint.py::test_shared_quality_entrypoint_is_cwd_independent PASSED [ 81%]
   tools/public_sync/tests/test_shared_quality_entrypoint.py::test_tracked_shared_text_is_public_safe PASSED [ 82%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_replaces_only_shared_roots PASSED [ 83%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_rejects_a_tracked_symlink PASSED [ 83%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_uses_only_tracked_files PASSED [ 84%]
   tools/public_sync/tests/test_snapshot.py::test_file_root_round_trip_preserves_executable_mode PASSED [ 85%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_deletes_missing_file_root_only PASSED [ 85%]
   tools/public_sync/tests/test_snapshot.py::test_regular_file_round_trip_preserves_bytes PASSED [ 86%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_rejects_missing_worktree_file PASSED [ 87%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_rejects_gitlink_entry PASSED [ 87%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_rejects_fifo_worktree_entry PASSED [ 88%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_commit_reads_blob_from_object_store PASSED [ 89%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_digest_distinguishes_entry_boundaries PASSED [ 89%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_digest_is_stable_for_same_content PASSED [ 90%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_rejects_unsafe_blob_mode PASSED [ 91%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_refuses_to_write_through_a_symlinked_ancestor PASSED [ 91%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_refuses_to_remove_through_a_symlinked_ancestor PASSED [ 92%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_still_removes_a_symlinked_root_itself PASSED [ 93%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_entries_are_immutable PASSED [ 93%]
   tools/public_sync/tests/test_state.py::test_unclassified_parent_paths_lists_only_unknown PASSED [ 94%]
   tools/public_sync/tests/test_state.py::test_synchronized_when_gitlink_and_shared_match PASSED [ 95%]
   tools/public_sync/tests/test_state.py::test_parent_shared_edit_requires_export PASSED [ 95%]
   tools/public_sync/tests/test_state.py::test_public_shared_fast_forward_requires_import PASSED [ 96%]
   tools/public_sync/tests/test_state.py::test_public_shared_to_public_owned_rename_requires_import PASSED [ 97%]
   tools/public_sync/tests/test_state.py::test_public_only_fast_forward_requires_ack PASSED [ 97%]
   tools/public_sync/tests/test_state.py::test_public_rewritten_history_is_unsafe PASSED [ 98%]
   tools/public_sync/tests/test_state.py::test_unclassified_parent_path_is_unsafe PASSED [ 99%]
   tools/public_sync/tests/test_state.py::test_unclassified_path_in_public_diff_is_unsafe PASSED [100%]

   ============================= 148 passed in 36.44s =============================

標準エラー出力::

   (出力なし)

**コマンド 7** （UTC 2026-08-12T12:54:51Z、終了コード 0）

実行コマンド::

   uv run pytest tools/public_sync/tests/test_import.py tools/public_sync/tests/test_export.py tools/public_sync/tests/test_ack.py -v

標準出力::

   ============================= test session starts ==============================
   platform linux -- Python 3.14.4, pytest-9.1.1, pluggy-1.6.0 -- /tmp/maatlog-phase4-session3.MsKH1Z/repo/.venv/bin/python
   cachedir: .pytest_cache
   rootdir: /tmp/maatlog-phase4-session3.MsKH1Z/repo
   configfile: pyproject.toml
   collecting ... collected 29 items

   tools/public_sync/tests/test_import.py::test_import_prepares_only_a_local_parent_worktree PASSED [  3%]
   tools/public_sync/tests/test_import.py::test_import_conflict_creates_no_branch_or_worktree PASSED [  6%]
   tools/public_sync/tests/test_import.py::test_import_public_only_changes_require_ack PASSED [ 10%]
   tools/public_sync/tests/test_import.py::test_import_rejects_dirty_parent PASSED [ 13%]
   tools/public_sync/tests/test_import.py::test_import_rejects_dirty_public_checkout PASSED [ 17%]
   tools/public_sync/tests/test_import.py::test_import_rejects_unclassified_parent_paths_before_remote PASSED [ 20%]
   tools/public_sync/tests/test_import.py::test_import_uses_origin_main_for_parent_snapshot_and_worktree PASSED [ 24%]
   tools/public_sync/tests/test_import.py::test_import_rejects_non_fast_forward_as_unsafe PASSED [ 27%]
   tools/public_sync/tests/test_import.py::test_import_rejects_shared_file_ignored_by_parent PASSED [ 31%]
   tools/public_sync/tests/test_import.py::test_import_reports_non_ascii_staged_paths PASSED [ 34%]
   tools/public_sync/tests/test_export.py::test_export_preserves_public_owned_files_and_remote PASSED [ 37%]
   tools/public_sync/tests/test_export.py::test_export_stages_shared_file_deletion PASSED [ 41%]
   tools/public_sync/tests/test_export.py::test_export_reports_non_ascii_staged_paths PASSED [ 44%]
   tools/public_sync/tests/test_export.py::test_export_parity_failure_names_the_dropped_path PASSED [ 48%]
   tools/public_sync/tests/test_export.py::test_export_refuses_when_public_advanced PASSED [ 51%]
   tools/public_sync/tests/test_export.py::test_export_rejects_dirty_parent PASSED [ 55%]
   tools/public_sync/tests/test_export.py::test_export_rejects_dirty_public_checkout PASSED [ 58%]
   tools/public_sync/tests/test_export.py::test_export_rejects_unclassified_parent_paths PASSED [ 62%]
   tools/public_sync/tests/test_export.py::test_export_existing_worktree_path_names_public_owner PASSED [ 65%]
   tools/public_sync/tests/test_export.py::test_export_leaves_worktree_when_post_create_step_fails PASSED [ 68%]
   tools/public_sync/tests/test_ack.py::test_ack_stages_only_the_new_public_gitlink PASSED [ 72%]
   tools/public_sync/tests/test_ack.py::test_ack_when_parent_shared_matches_public_p1 PASSED [ 75%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_unimported_shared_differences PASSED [ 79%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_shared_to_public_owned_rename PASSED [ 82%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_dirty_parent PASSED [ 86%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_dirty_public_checkout PASSED [ 89%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_non_fast_forward PASSED [ 93%]
   tools/public_sync/tests/test_ack.py::test_ack_nothing_when_p0_equals_p1 PASSED [ 96%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_unclassified_parent_paths PASSED [100%]

   ============================= 29 passed in 14.49s ==============================

標準エラー出力::

   (出力なし)

**コマンド 8** （UTC 2026-08-12T12:55:18Z、終了コード 0）

実行コマンド::

   uv run python -m tools.public_sync status --ci

標準出力::

   {"state": "export-required", "gitlink": "3a4be51b9459f1796ffc322b915174111cbd021f", "public_head": "3a4be51b9459f1796ffc322b915174111cbd021f", "reason": "parent shared content differs from public at matched gitlink", "next_action": "export"}

標準エラー出力::

   (出力なし)

**コマンド 9** （UTC 2026-08-12T12:55:19Z、終了コード 0）

実行コマンド::

   bash .devcontainer/test-herdr-migration.bash

標準出力::

   PASS: herdr Dev Container migration

標準エラー出力::

   (出力なし)

**コマンド 10** （UTC 2026-08-12T12:55:23Z、終了コード 0）

実行コマンド::

   bash .devcontainer/test-herdr-status.bash

標準出力::

   OK test-herdr-status (task1+2+3+4+shorten)

標準エラー出力::

   (出力なし)

ローカルベアリモート: 同じ ``repo_pair`` フィクスチャを使用。この実行の pytest 一時ディレクトリ基点は``/tmp/pytest-of-vscode/pytest-217/`` （``pytest-current`` シンボリックリンクで確認）であり、サンプルとして ``test_ack_nothing_when_p0_equal0/public.git`` を ``git rev-parse --is-bare-repository`` で検査し ``true`` を確認した。実行後も実際の ``public`` サブモジュールの gitlink は``3a4be51b9459f1796ffc322b915174111cbd021f`` のまま変化していない。

**Session 3 の結果: PASS** （コマンド 1〜10 すべて終了コード 0）。使い捨て clone ``/tmp/maatlog-phase4-session3.MsKH1Z`` は証跡として保持されている。

devenv/ 非依存性の確認（3 セッション共通）
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

3 セッションいずれについても、各コマンドの標準出力・標準エラー出力全文を ``devenv/`` というパス文字列（ツール名としての ``tools/devenv_migration`` を除く）で検索し、一致は 0 件であった。各セッションの ``git submodule status`` はいずれも ``-29b376e...devenv`` （先頭の ``-`` は未チェックアウトを意味する）を示しており、6 コマンドセットの実行後も ``devenv`` は初期化されていない。

status --ci が返した export-required について
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

3 セッションすべてで ``uv run python -m tools.public_sync status --ci`` は次の JSON を返した（3 セッションで完全に同一）。

3 セッション共通の standard output::

   {"state": "export-required", "gitlink": "3a4be51b9459f1796ffc322b915174111cbd021f", "public_head": "3a4be51b9459f1796ffc322b915174111cbd021f", "reason": "parent shared content differs from public at matched gitlink", "next_action": "export"}

これはゲート失敗ではなく、実測された状態としてそのまま記録するものである（Fact 7）。原因は PR #15 のレビュー修正コミット ``2cc5b39`` が ``tests/acceptance/test_distribution.py`` （マニフェスト上 shared に分類される）を変更したため、親の shared コンテンツが ``public`` gitlink の内容より進んでいる状態になっていることによる。``public`` サブモジュールの gitlink と ``public`` チェックアウト自身の HEAD は一致している（いずれも ``3a4be51b...``）が、親の shared コンテンツと比較すると``export-required`` となる。3 セッションを通じて ``export`` コマンドは一度も実行していない（``export`` は人間による明示的な操作であり、Phase 4 の計測範囲外）。

======================
Dev Container Rebuilds
======================

Phase 4 計画 Task 1 Step 3 が要求する、Dev Container の 2 回の独立した *Rebuild Container* のエビデンスである。エージェント自身は自分が動作しているコンテナをリビルドできないため、この Step は人間オペレータが実行し、``step3-clone.sh`` / ``step3-collect.sh`` （本ディレクトリ配下）を用いて計測した。

Rebuild 1
---------

- コンテナ ID: ``76c8bef338e67e9c095c24c79378023180b710d05bbb0d9b594f8f292c5e2387``
- 作成タイムスタンプ（postCreateCommandMarker, UTC）: ``2026-08-12T11:57:42.845862717Z``
- ワークスペースフォルダ（ホスト側）: ``/home/usaturn/work/maatlog-rebuild-1``

clone した HEAD: ``ad7989adf6a2389d3078517e30a67710bba55122`` （要求される ``ad7989adf6a2389d3078517e30a67710bba55122`` と一致）。

**コマンド 1** （終了コード 0、raw: ``step3-evidence/step3-rebuild1-cmd1-devenv-absent.txt``）

::

   ## command:   test ! -e devenv/.git
   ## started:   2026-08-12T12:32:32Z
   ## cwd:       /workspaces/maatlog-rebuild-1
   ## ----- output below is unabridged -----
   ## ----- end of output -----
   ## finished:  2026-08-12T12:32:32Z
   ## exit:      0

**コマンド 2** （終了コード 0、raw: ``step3-evidence/step3-rebuild1-cmd2-submodule.txt``）

::

   ## command:   git submodule update --init public
   ## started:   2026-08-12T12:32:32Z
   ## cwd:       /workspaces/maatlog-rebuild-1
   ## ----- output below is unabridged -----
   Submodule 'public' (https://github.com/usaturn/maatlog.git) registered for path 'public'
   Cloning into '/workspaces/maatlog-rebuild-1/public'...
   Submodule path 'public': checked out '3a4be51b9459f1796ffc322b915174111cbd021f'
   ## ----- end of output -----
   ## finished:  2026-08-12T12:32:33Z
   ## exit:      0

**コマンド 3** （終了コード 0、raw: ``step3-evidence/step3-rebuild1-cmd3-verify.txt``）

::

   ## command:   ./scripts/ci/verify.sh full
   ## started:   2026-08-12T12:32:33Z
   ## cwd:       /workspaces/maatlog-rebuild-1
   ## ----- output below is unabridged -----
   Using CPython 3.14.4 interpreter at: /usr/bin/python3
   Resolved 40 packages in 0.99ms
   Using CPython 3.14.4 interpreter at: /usr/bin/python3
   Creating virtual environment at: .venv
   Resolved 40 packages in 1ms
      Building maatlog @ file:///workspaces/maatlog-rebuild-1
         Built maatlog @ file:///workspaces/maatlog-rebuild-1
   Downloading ruff (10.9MiB)
   Downloading babel (9.7MiB)
   Downloading sphinx (3.7MiB)
   Downloading pygments (1.2MiB)
   Downloading pyright (5.9MiB)
   Downloading pydantic-core (2.0MiB)
    Downloaded pygments
    Downloaded pydantic-core
    Downloaded sphinx
    Downloaded pyright
    Downloaded babel
    Downloaded ruff
   Prepared 39 packages in 3.61s
   warning: Failed to hardlink files; falling back to full copy. This may lead to degraded performance.
            If the cache and target directories are on different filesystems, hardlinking may not be supported.
            If this is intentional, set `export UV_LINK_MODE=copy` or use `--link-mode=copy` to suppress this warning.
   Installed 39 packages in 2.45s
    + alabaster==1.0.0
    + annotated-types==0.8.0
    + babel==2.18.0
    + certifi==2026.7.22
    + charset-normalizer==3.4.9
    + docutils==0.22.4
    + idna==3.18
    + imagesize==2.0.0
    + iniconfig==2.3.0
    + jinja2==3.1.6
    + maatlog==0.1.0 (from file:///workspaces/maatlog-rebuild-1)
    + markdown-it-py==4.2.0
    + markupsafe==3.0.3
    + mdit-py-plugins==0.6.1
    + mdurl==0.1.2
    + myst-parser==5.1.0
    + nodeenv==1.10.0
    + packaging==26.3
    + pluggy==1.6.0
    + pydantic==2.13.4
    + pydantic-core==2.46.4
    + pygments==2.20.0
    + pyright==1.1.411
    + pytest==9.1.1
    + pyyaml==6.0.3
    + requests==2.34.2
    + roman-numerals==4.1.0
    + ruff==0.16.2
    + snowballstemmer==3.1.1
    + sphinx==9.1.0
    + sphinxcontrib-applehelp==2.0.0
    + sphinxcontrib-devhelp==2.0.0
    + sphinxcontrib-htmlhelp==2.1.0
    + sphinxcontrib-jsmath==1.0.1
    + sphinxcontrib-qthelp==2.0.0
    + sphinxcontrib-serializinghtml==2.0.0
    + typing-extensions==4.16.0
    + typing-inspection==0.4.3
    + urllib3==2.7.0
   ============================= test session starts ==============================
   platform linux -- Python 3.14.4, pytest-9.1.1, pluggy-1.6.0 -- /workspaces/maatlog-rebuild-1/.venv/bin/python
   cachedir: .pytest_cache
   rootdir: /workspaces/maatlog-rebuild-1
   configfile: pyproject.toml
   testpaths: tests, tools/public_sync/tests
   collecting ... collected 489 items

   tests/acceptance/test_distribution.py::test_public_interfaces_are_documented PASSED [  0%]
   tests/acceptance/test_distribution.py::test_authoring_documents_myst_yaml_string_quoting PASSED [  0%]
   tests/acceptance/test_distribution.py::test_readme_covers_install_and_quickstart PASSED [  0%]
   tests/acceptance/test_distribution.py::test_wheel_contains_themes_and_package_data PASSED [  0%]
   tests/acceptance/test_distribution.py::test_sdist_exists_alongside_wheel PASSED [  1%]
   tests/acceptance/test_distribution.py::test_distribution_gate_rejects_parent_only_tooling[maatlog-0.1.0/sync/gitleaks.toml] PASSED [  1%]
   tests/acceptance/test_distribution.py::test_distribution_gate_rejects_parent_only_tooling[maatlog-0.1.0/tools/devenv_migration/tests/test_root_contract.py] PASSED [  1%]
   tests/acceptance/test_distribution.py::test_wheel_has_license_and_no_private_paths PASSED [  1%]
   tests/acceptance/test_distribution.py::test_sdist_has_license_and_no_private_paths PASSED [  1%]
   tests/acceptance/test_distribution.py::test_wheel_builds_acceptance_site PASSED [  2%]
   tests/acceptance/test_distribution.py::test_sdist_builds_acceptance_site PASSED [  2%]
   tests/acceptance/test_distribution.py::test_setup_metadata_declares_parallel_write_safe PASSED [  2%]
   tests/acceptance/test_distribution.py::test_extension_and_atom_share_distribution_version PASSED [  2%]
   tests/acceptance/test_mvp.py::test_a01_parser_parity PASSED              [  2%]
   tests/acceptance/test_mvp.py::test_a02_documents_coexist PASSED          [  3%]
   tests/acceptance/test_mvp.py::test_a03_unpublished_posts_are_excluded PASSED [  3%]
   tests/acceptance/test_mvp.py::test_a04_invalid_metadata_is_actionable PASSED [  3%]
   tests/acceptance/test_mvp.py::test_a05_four_taxonomies_are_navigable PASSED [  3%]
   tests/acceptance/test_mvp.py::test_a06_global_and_taxonomy_atom PASSED   [  3%]
   tests/acceptance/test_mvp.py::test_a07_cross_reference_integration PASSED [  4%]
   tests/acceptance/test_mvp.py::test_a08_html_and_dirhtml[html] PASSED     [  4%]
   tests/acceptance/test_mvp.py::test_a08_html_and_dirhtml[dirhtml] PASSED  [  4%]
   tests/acceptance/test_mvp.py::test_a09_default_theme PASSED              [  4%]
   tests/acceptance/test_mvp.py::test_a10_third_party_theme PASSED          [  4%]
   tests/acceptance/test_mvp.py::test_a11_theme_contract_errors PASSED      [  5%]
   tests/acceptance/test_mvp.py::test_a12_non_html_builders[text] PASSED    [  5%]
   tests/acceptance/test_mvp.py::test_a12_non_html_builders[latex] PASSED   [  5%]
   tests/integration/test_archives.py::test_archive_uses_builder_uri[html-blog/tag/sphinx.html-blog/tag/sphinx/page/2.html-sphinx/page/2.html-../../sphinx.html-../../one.html-../../../../two.html] PASSED [  5%]
   tests/integration/test_archives.py::test_archive_uses_builder_uri[dirhtml-blog/tag/sphinx/index.html-blog/tag/sphinx/page/2/index.html-page/2/-../../-../../../one/-../../../../../two/] PASSED [  5%]
   tests/integration/test_archives.py::test_all_posts_archive_paginates[html-blog.html-blog/page/2.html-blog/page/2.html-../../blog.html-blog/page/2.html-card_hrefs_page10-../../three.html] PASSED [  6%]
   tests/integration/test_archives.py::test_all_posts_archive_paginates[dirhtml-blog/index.html-blog/page/2/index.html-page/2/-../../-page/2/-card_hrefs_page11-../../../three/] PASSED [  6%]
   tests/integration/test_archives.py::test_empty_all_posts_archive_is_generated PASSED [  6%]
   tests/integration/test_archives.py::test_archive_root_collision_with_source_doc_fails PASSED [  6%]
   tests/integration/test_archives.py::test_source_page_survives_generated_docname_conflict PASSED [  6%]
   tests/integration/test_atom.py::test_global_and_taxonomy_feeds[html-https://example.com/docs/hello.html] PASSED [  7%]
   tests/integration/test_atom.py::test_global_and_taxonomy_feeds[dirhtml-https://example.com/docs/hello/] PASSED [  7%]
   tests/integration/test_atom.py::test_feed_limit_truncates_entries PASSED [  7%]
   tests/integration/test_atom.py::test_taxonomy_feed_preserves_global_published_order PASSED [  7%]
   tests/integration/test_atom.py::test_disabled_feeds_write_nothing PASSED [  7%]
   tests/integration/test_atom.py::test_empty_global_feed_when_no_published_posts PASSED [  8%]
   tests/integration/test_atom.py::test_parallel_atom_bytes_match_serial PASSED [  8%]
   tests/integration/test_authoring.py::test_rst_and_myst_produce_equal_posts PASSED [  8%]
   tests/integration/test_authoring.py::test_normal_documents_coexist_without_becoming_posts PASSED [  8%]
   tests/integration/test_authoring.py::test_rst_accepts_docinfo_immediately_after_document_title PASSED [  8%]
   tests/integration/test_authoring.py::test_rst_schema_diagnostics_keep_source_and_line[:maatlog-post: true\n:maatlog-slug: valid\n:maatlog-typo: value\n\nTitle\n=====\n-codes0-lines0] PASSED [  9%]
   tests/integration/test_authoring.py::test_rst_schema_diagnostics_keep_source_and_line[:maatlog-slug: orphan\n\nTitle\n=====\n-codes1-lines1] PASSED [  9%]
   tests/integration/test_authoring.py::test_rst_schema_diagnostics_keep_source_and_line[:maatlog-post: true\n\nBody without title.\n-codes2-lines2] PASSED [  9%]
   tests/integration/test_authoring.py::test_myst_sequences_reject_numbers_instead_of_stringifying_them PASSED [  9%]
   tests/integration/test_authoring.py::test_myst_rejects_a_quoted_text_post_marker PASSED [ 10%]
   tests/integration/test_authoring.py::test_myst_uses_final_source_after_later_source_read_listener PASSED [ 10%]
   tests/integration/test_authoring.py::test_myst_quoted_key_diagnostic_uses_parser_key_line PASSED [ 10%]
   tests/integration/test_authoring.py::test_myst_duplicate_key_diagnostic_uses_effective_value_line PASSED [ 10%]
   tests/integration/test_authoring.py::test_descendant_title_does_not_replace_missing_document_title PASSED [ 10%]
   tests/integration/test_authoring.py::test_url_excerpt_and_external_rules[maatlog-canonical-url: /relative-expected_codes0] PASSED [ 11%]
   tests/integration/test_authoring.py::test_url_excerpt_and_external_rules[maatlog-external-url: https://example.com/article-expected_codes1] PASSED [ 11%]
   tests/integration/test_authoring.py::test_url_excerpt_and_external_rules[maatlog-excerpt: '   '-expected_codes2] PASSED [ 11%]
   tests/integration/test_authoring.py::test_build_replaces_existing_domain_entry_by_docname PASSED [ 11%]
   tests/integration/test_builders.py::test_builder_capability[html-full-html] PASSED [ 11%]
   tests/integration/test_builders.py::test_builder_capability[dirhtml-full-html] PASSED [ 12%]
   tests/integration/test_builders.py::test_builder_capability[text-document-only] PASSED [ 12%]
   tests/integration/test_builders.py::test_builder_capability[singlehtml-partial-html] PASSED [ 12%]
   tests/integration/test_builders.py::test_document_only_builds_without_html_feature_failures[text] PASSED [ 12%]
   tests/integration/test_builders.py::test_document_only_builds_without_html_feature_failures[latex] PASSED [ 12%]
   tests/integration/test_builders.py::test_partial_html_warns_once_and_disables_html_features PASSED [ 13%]
   tests/integration/test_builders.py::test_partial_html_warning_sets_status_under_warningiserror PASSED [ 13%]
   tests/integration/test_builders.py::test_full_html_still_emits_archives_and_feeds PASSED [ 13%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[archive-filter-undefined] PASSED [ 13%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[archive-option-invalid] PASSED [ 13%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[bad-baseurl] PASSED [ 14%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[bad-theme] PASSED [ 14%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[config-invalid] PASSED [ 14%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[datetime-invalid] PASSED [ 14%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[datetime-order] PASSED [ 14%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[duplicate] PASSED [ 15%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[external-without-excerpt] PASSED [ 15%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[generated-docname-conflict] PASSED [ 15%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[invalid-image] PASSED [ 15%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[invalid-slug] PASSED [ 15%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[invalid-url] PASSED [ 16%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[metadata-type] PASSED [ 16%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[metadata-value] PASSED [ 16%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[missing-image] PASSED [ 16%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[required-slug] PASSED [ 16%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[source-date-epoch-invalid] PASSED [ 17%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[taxonomy-id-invalid] PASSED [ 17%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[theme-base-not-inherited] PASSED [ 17%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[theme-block-missing] PASSED [ 17%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[theme-manifest-missing] PASSED [ 17%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[theme-template-missing] PASSED [ 18%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[undefined-tag] PASSED [ 18%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[unknown-key] PASSED [ 18%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[without-post] PASSED [ 18%]
   tests/integration/test_diagnostics.py::test_unit_fatal_raise_satisfies_format_diagnostic_contract[maatlog.domain.merge-conflict-docname-merge] PASSED [ 19%]
   tests/integration/test_diagnostics.py::test_unit_fatal_raise_satisfies_format_diagnostic_contract[maatlog.theme.manifest-invalid-api-manifest] PASSED [ 19%]
   tests/integration/test_diagnostics.py::test_unit_fatal_raise_satisfies_format_diagnostic_contract[maatlog.theme.stylesheet-missing-stylesheet-stylesheet] PASSED [ 19%]
   tests/integration/test_diagnostics.py::test_unit_fatal_raise_satisfies_format_diagnostic_contract[maatlog.archive.output-unsafe-path-archive-unsafe] PASSED [ 19%]
   tests/integration/test_diagnostics.py::test_unit_fatal_raise_satisfies_format_diagnostic_contract[maatlog.feed.output-unsafe-path-feed-unsafe] PASSED [ 19%]
   tests/integration/test_diagnostics.py::test_unit_fatal_raise_satisfies_format_diagnostic_contract[maatlog.feed.xml-invalid-path-feed-xml] PASSED [ 20%]
   tests/integration/test_diagnostics.py::test_unit_fatal_raise_satisfies_format_diagnostic_contract[maatlog.feed.render-failed-feeds-feed-render] PASSED [ 20%]
   tests/integration/test_diagnostics.py::test_fatal_code_inventory_is_covered PASSED [ 20%]
   tests/integration/test_diagnostics.py::test_fatal_inventory_covers_production_codes PASSED [ 20%]
   tests/integration/test_diagnostics.py::test_multi_error_order_is_deterministic PASSED [ 20%]
   tests/integration/test_diagnostics.py::test_userinfo_is_redacted_in_url_diagnostic PASSED [ 21%]
   tests/integration/test_diagnostics.py::test_userinfo_is_redacted_for_invalid_baseurl PASSED [ 21%]
   tests/integration/test_diagnostics.py::test_long_diagnostic_value_is_truncated_in_format PASSED [ 21%]
   tests/integration/test_diagnostics.py::test_fatal_failure_does_not_require_warning_as_error PASSED [ 21%]
   tests/integration/test_diagnostics.py::test_valid_project_builds_clean PASSED [ 21%]
   tests/integration/test_domain.py::test_domain_published_posts_returns_rebuilt_snapshot PASSED [ 22%]
   tests/integration/test_domain.py::test_domain_index_matches_direct_build PASSED [ 22%]
   tests/integration/test_domain.py::test_rebuild_index_includes_all_slugs_including_drafts PASSED [ 22%]
   tests/integration/test_domain.py::test_clear_doc_removes_post_before_reindex PASSED [ 22%]
   tests/integration/test_domain.py::test_purge_removes_post_before_reindex PASSED [ 22%]
   tests/integration/test_domain.py::test_merge_rejects_different_values_for_same_docname PASSED [ 23%]
   tests/integration/test_domain.py::test_merge_identical_values_is_idempotent PASSED [ 23%]
   tests/integration/test_domain.py::test_merge_imports_worker_only_docnames PASSED [ 23%]
   tests/integration/test_domain.py::test_finalize_builds_published_snapshot PASSED [ 23%]
   tests/integration/test_domain.py::test_note_post_and_clear_doc_invalidate_stored_index PASSED [ 23%]
   tests/integration/test_domain.py::test_finalize_recomputes_publication_status_with_build_time PASSED [ 24%]
   tests/integration/test_domain.py::test_finalize_rejects_generated_docname_conflict PASSED [ 24%]
   tests/integration/test_domain.py::test_finalize_runs_during_sphinx_build PASSED [ 24%]
   tests/integration/test_html_metadata.py::test_internal_post_head PASSED  [ 24%]
   tests/integration/test_html_metadata.py::test_external_post_only_renders_summary PASSED [ 24%]
   tests/integration/test_html_metadata.py::test_explicit_canonical_url PASSED [ 25%]
   tests/integration/test_html_metadata.py::test_feeds_disabled_omits_atom_discovery PASSED [ 25%]
   tests/integration/test_html_metadata.py::test_missing_baseurl_fails_when_feeds_enabled PASSED [ 25%]
   tests/integration/test_html_metadata.py::test_archive_head_includes_site_feed PASSED [ 25%]
   tests/integration/test_html_metadata.py::test_feed_bodies_are_complete_on_unchanged_incremental_rebuild PASSED [ 25%]
   tests/integration/test_html_metadata.py::test_missing_internal_body_record_is_fatal PASSED [ 26%]
   tests/integration/test_images.py::test_image_is_validated_and_registered PASSED [ 26%]
   tests/integration/test_images.py::test_representative_image_enters_sphinx_pipeline PASSED [ 26%]
   tests/integration/test_images.py::test_invalid_image_fails[missing.png-maatlog.image.missing] PASSED [ 26%]
   tests/integration/test_images.py::test_invalid_image_fails[https://example.com/cover.png-maatlog.image.invalid] PASSED [ 26%]
   tests/integration/test_images.py::test_invalid_image_fails[https://[-maatlog.image.invalid] PASSED [ 27%]
   tests/integration/test_images.py::test_invalid_image_fails[bad%00.png-maatlog.image.invalid] PASSED [ 27%]
   tests/integration/test_images.py::test_invalid_image_fails[images/cover.png?size=large-maatlog.image.invalid] PASSED [ 27%]
   tests/integration/test_images.py::test_invalid_image_fails[images/cover.png#hero-maatlog.image.invalid] PASSED [ 27%]
   tests/integration/test_images.py::test_invalid_image_fails[/absolute.png-maatlog.image.invalid] PASSED [ 28%]
   tests/integration/test_images.py::test_invalid_image_fails[../../outside.png-maatlog.image.invalid] PASSED [ 28%]
   tests/integration/test_images.py::test_invalid_image_fails[images-maatlog.image.missing] PASSED [ 28%]
   tests/integration/test_images.py::test_image_symlink_cannot_escape_source_root PASSED [ 28%]
   tests/integration/test_images.py::test_internal_image_symlink_is_rejected[file] PASSED [ 28%]
   tests/integration/test_images.py::test_internal_image_symlink_is_rejected[directory] PASSED [ 29%]
   tests/integration/test_images.py::test_unpublished_representative_image_is_copied_in_parallel[1] PASSED [ 29%]
   tests/integration/test_images.py::test_unpublished_representative_image_is_copied_in_parallel[4] PASSED [ 29%]
   tests/integration/test_images.py::test_official_post_cards_render_decorative_image PASSED [ 29%]
   tests/integration/test_incremental.py::test_incremental_delete_matches_clean_build PASSED [ 29%]
   tests/integration/test_incremental.py::test_incremental_change_matches_clean_build PASSED [ 30%]
   tests/integration/test_incremental.py::test_incremental_add_matches_clean_build PASSED [ 30%]
   tests/integration/test_incremental.py::test_publication_status_recomputed_at_finalize_without_source_change PASSED [ 30%]
   tests/integration/test_parallel.py::test_parallel_read_matches_serial PASSED [ 30%]
   tests/integration/test_parallel.py::test_parallel_read_matches_serial_j2 PASSED [ 30%]
   tests/integration/test_parallel.py::test_parallel_duplicate_slug_fails PASSED [ 31%]
   tests/integration/test_parallel.py::test_parallel_archive_cards_match_serial PASSED [ 31%]
   tests/integration/test_post_list.py::test_post_list_filters_and_limits PASSED [ 31%]
   tests/integration/test_post_list.py::test_post_list_empty_renders_empty_component PASSED [ 31%]
   tests/integration/test_post_list.py::test_post_list_non_html_bullet_list PASSED [ 31%]
   tests/integration/test_post_list.py::test_post_list_non_html_internal_titles_are_references PASSED [ 32%]
   tests/integration/test_post_list.py::test_post_list_unknown_option_fails PASSED [ 32%]
   tests/integration/test_post_list.py::test_post_list_invalid_options[:tags:\n-maatlog.archive.option-invalid-tags] PASSED [ 32%]
   tests/integration/test_post_list.py::test_post_list_invalid_options[:tags: Not_Valid\n-maatlog.archive.option-invalid-tags] PASSED [ 32%]
   tests/integration/test_post_list.py::test_post_list_invalid_options[:month: 2026-13\n-maatlog.archive.option-invalid-month] PASSED [ 32%]
   tests/integration/test_post_list.py::test_post_list_invalid_options[:limit: 0\n-maatlog.archive.option-invalid-limit] PASSED [ 33%]
   tests/integration/test_post_list.py::test_post_list_invalid_options[:limit: no\n-maatlog.archive.option-invalid-limit] PASSED [ 33%]
   tests/integration/test_post_list.py::test_post_list_undefined_allowlist_id PASSED [ 33%]
   tests/integration/test_post_list.py::test_post_list_undefined_category_message_uses_singular PASSED [ 33%]
   tests/integration/test_post_list.py::test_post_page_has_neighbors_and_sidebar PASSED [ 33%]
   tests/integration/test_post_list.py::test_archive_sidebar_has_taxonomies PASSED [ 34%]
   tests/integration/test_references.py::test_archive_docname_matches_plan04_scheme PASSED [ 34%]
   tests/integration/test_references.py::test_post_and_taxonomy_roles_resolve PASSED [ 34%]
   tests/integration/test_references.py::test_non_html_taxonomy_role_becomes_label PASSED [ 34%]
   tests/integration/test_references.py::test_unpublished_post_resolves_but_stays_out_of_inventory PASSED [ 34%]
   tests/integration/test_references.py::test_python_domain_interop PASSED  [ 35%]
   tests/integration/test_references.py::test_get_objects_covers_five_types PASSED [ 35%]
   tests/integration/test_references.py::test_missing_reference_returns_none PASSED [ 35%]
   tests/integration/test_stale_outputs.py::test_stale_owned_page_is_removed_after_success PASSED [ 35%]
   tests/integration/test_stale_outputs.py::test_unowned_file_is_never_removed PASSED [ 35%]
   tests/integration/test_stale_outputs.py::test_safe_owned_path_rejects_absolute_and_parent PASSED [ 36%]
   tests/integration/test_stale_outputs.py::test_safe_owned_path_rejects_symlink PASSED [ 36%]
   tests/integration/test_stale_outputs.py::test_commit_rejects_intermediate_directory_symlink[False] PASSED [ 36%]
   tests/integration/test_stale_outputs.py::test_commit_rejects_intermediate_directory_symlink[True] PASSED [ 36%]
   tests/integration/test_stale_outputs.py::test_commit_does_not_remove_unowned_or_outside PASSED [ 37%]
   tests/integration/test_stale_outputs.py::test_stale_owned_feed_is_removed_after_success PASSED [ 37%]
   tests/integration/test_stale_outputs.py::test_disabling_feeds_removes_previous_owned_feeds PASSED [ 37%]
   tests/integration/test_stale_outputs.py::test_feed_cleanup_never_removes_page_outputs PASSED [ 37%]
   tests/integration/test_themes.py::test_base_theme_contract PASSED        [ 37%]
   tests/integration/test_themes.py::test_base_theme_external_post_shows_excerpt_not_body PASSED [ 38%]
   tests/integration/test_themes.py::test_validate_selected_theme_accepts_maatlog_base PASSED [ 38%]
   tests/integration/test_themes.py::test_base_theme_package_data_on_disk PASSED [ 38%]
   tests/integration/test_themes.py::test_default_theme_is_usable_without_options PASSED [ 38%]
   tests/integration/test_themes.py::test_default_theme_package_data_on_disk PASSED [ 38%]
   tests/integration/test_themes.py::test_inherits_base_third_party_theme_is_accepted PASSED [ 39%]
   tests/integration/test_themes.py::test_standalone_third_party_theme_is_accepted PASSED [ 39%]
   tests/integration/test_themes.py::test_invalid_third_party_theme_fails[missing-manifest-maatlog.theme.manifest-missing] PASSED [ 39%]
   tests/integration/test_themes.py::test_invalid_third_party_theme_fails[incompatible-maatlog.theme.api-incompatible] PASSED [ 39%]
   tests/integration/test_themes.py::test_invalid_third_party_theme_fails[missing-block-maatlog.theme.block-missing] PASSED [ 39%]
   tests/integration/test_themes.py::test_invalid_third_party_theme_fails[base-not-inherited-maatlog.theme.base-not-inherited] PASSED [ 40%]
   tests/integration/test_themes.py::test_invalid_third_party_theme_fails[missing-templates-maatlog.theme.template-missing] PASSED [ 40%]
   tests/test_extension.py::test_setup_registers_domain_and_myst PASSED     [ 40%]
   tests/test_extension.py::test_setup_registers_config_values_and_validation_handler PASSED [ 40%]
   tests/test_extension.py::test_initialize_build_time_keeps_one_build_local_value PASSED [ 40%]
   tests/test_extension.py::test_inject_sets_empty_maatlog_when_missing_for_non_post PASSED [ 41%]
   tests/test_extension.py::test_inject_preserves_preseeded_maatlog_archive_context_for_non_post PASSED [ 41%]
   tests/unit/test_archives.py::test_archive_docnames PASSED                [ 41%]
   tests/unit/test_archives.py::test_filters_or_within_axis_and_across_axes PASSED [ 41%]
   tests/unit/test_archives.py::test_filter_empty_means_no_constraint PASSED [ 41%]
   tests/unit/test_archives.py::test_filter_month_exact_uses_timezone PASSED [ 42%]
   tests/unit/test_archives.py::test_page_one_has_no_alias PASSED           [ 42%]
   tests/unit/test_archives.py::test_paginate_empty_yields_single_empty_page PASSED [ 42%]
   tests/unit/test_archives.py::test_project_archives_all_posts_even_when_empty PASSED [ 42%]
   tests/unit/test_archives.py::test_project_archives_skips_empty_taxonomy_and_paginates PASSED [ 42%]
   tests/unit/test_archives.py::test_project_archives_uses_configured_labels PASSED [ 43%]
   tests/unit/test_archives.py::test_check_generated_docnames_rejects_source_collision PASSED [ 43%]
   tests/unit/test_archives.py::test_check_generated_docnames_rejects_internal_duplicates PASSED [ 43%]
   tests/unit/test_archives.py::test_check_generated_docnames_accepts_unused_names PASSED [ 43%]
   tests/unit/test_clock.py::test_source_date_epoch_is_preferred_without_reading_system_clock PASSED [ 43%]
   tests/unit/test_clock.py::test_system_clock_is_read_once_when_source_date_epoch_is_absent PASSED [ 44%]
   tests/unit/test_clock.py::test_invalid_source_date_epoch_uses_dedicated_diagnostic_code PASSED [ 44%]
   tests/unit/test_config.py::test_config_defaults PASSED                   [ 44%]
   tests/unit/test_config.py::test_invalid_values_are_aggregated PASSED     [ 44%]
   tests/unit/test_config.py::test_feed_taxonomies_are_stably_deduplicated PASSED [ 44%]
   tests/unit/test_config.py::test_taxonomy_mapping_invalid_keys_and_labels_are_aggregated PASSED [ 45%]
   tests/unit/test_config.py::test_archive_docname_rejects_empty_path_segments PASSED [ 45%]
   tests/unit/test_config.py::test_config_copies_taxonomy_mappings_to_immutable_mappings PASSED [ 45%]
   tests/unit/test_config.py::test_config_is_a_frozen_pydantic_model PASSED [ 45%]
   tests/unit/test_config.py::test_config_forbids_extra_fields PASSED       [ 46%]
   tests/unit/test_errors.py::test_build_error_sorts_diagnostics_by_source_line_and_code PASSED [ 46%]
   tests/unit/test_errors.py::test_diagnostic_is_a_frozen_pydantic_model PASSED [ 46%]
   tests/unit/test_errors.py::test_diagnostic_forbids_extra_fields PASSED   [ 46%]
   tests/unit/test_errors.py::test_format_location_includes_line_when_present PASSED [ 46%]
   tests/unit/test_errors.py::test_format_diagnostic_contract_with_all_fields PASSED [ 47%]
   tests/unit/test_errors.py::test_format_diagnostic_omits_absent_optional_parts PASSED [ 47%]
   tests/unit/test_errors.py::test_safe_value_redacts_userinfo_and_truncates PASSED [ 47%]
   tests/unit/test_errors.py::test_redact_userinfo_in_text_preserves_urls_without_credentials PASSED [ 47%]
   tests/unit/test_errors.py::test_build_error_message_uses_format_diagnostic PASSED [ 47%]
   tests/unit/test_feeds.py::test_serialize_has_xml_declaration_and_atom_namespace PASSED [ 48%]
   tests/unit/test_feeds.py::test_feed_metadata_elements PASSED             [ 48%]
   tests/unit/test_feeds.py::test_empty_feed_updated_uses_build_time PASSED [ 48%]
   tests/unit/test_feeds.py::test_feed_updated_is_newest_entry_published PASSED [ 48%]
   tests/unit/test_feeds.py::test_feed_limit_truncates_published_sequence PASSED [ 48%]
   tests/unit/test_feeds.py::test_external_entry_uses_excerpt_not_source_body PASSED [ 49%]
   tests/unit/test_feeds.py::test_internal_entry_uses_body_and_absolutizes_urls PASSED [ 49%]
   tests/unit/test_feeds.py::test_entry_authors_use_display_names PASSED    [ 49%]
   tests/unit/test_feeds.py::test_entry_without_authors_omits_author_elements PASSED [ 49%]
   tests/unit/test_feeds.py::test_canonical_url_is_entry_id PASSED          [ 49%]
   tests/unit/test_feeds.py::test_datetime_keeps_offset_and_optional_microseconds PASSED [ 50%]
   tests/unit/test_feeds.py::test_atom_is_byte_deterministic PASSED         [ 50%]
   tests/unit/test_feeds.py::test_feed_title_and_author_helpers PASSED      [ 50%]
   tests/unit/test_feeds.py::test_content_html_is_xml_escaped_once PASSED   [ 50%]
   tests/unit/test_feeds.py::test_external_excerpt_special_chars_not_double_escaped PASSED [ 50%]
   tests/unit/test_metadata.py::test_internal_adapter_values_are_frozen_pydantic_models PASSED [ 51%]
   tests/unit/test_metadata.py::test_extract_post_normalizes_and_stably_deduplicates_rst_lists PASSED [ 51%]
   tests/unit/test_metadata.py::test_extract_post_rejects_ids_absent_from_configured_taxonomy PASSED [ 51%]
   tests/unit/test_model.py::test_publication_status[None-None-draft] PASSED [ 51%]
   tests/unit/test_model.py::test_publication_status[2026-08-02T00:00:00Z-None-scheduled] PASSED [ 51%]
   tests/unit/test_model.py::test_publication_status[2026-08-01T00:00:00Z-None-published] PASSED [ 52%]
   tests/unit/test_model.py::test_publication_status[2026-07-01T00:00:00Z-2026-08-01T00:00:00Z-expired] PASSED [ 52%]
   tests/unit/test_model.py::test_optional_datetime_keeps_none PASSED       [ 52%]
   tests/unit/test_model.py::test_parse_datetime_exposes_the_datetime_parser_contract PASSED [ 52%]
   tests/unit/test_model.py::test_optional_datetime_keeps_explicit_offset PASSED [ 52%]
   tests/unit/test_model.py::test_optional_datetime_assigns_configured_timezone_to_naive_input PASSED [ 53%]
   tests/unit/test_model.py::test_optional_datetime_rejects_ambiguous_and_nonexistent_local_times[2026-10-25T02:30:00] PASSED [ 53%]
   tests/unit/test_model.py::test_optional_datetime_rejects_ambiguous_and_nonexistent_local_times[2026-03-29T02:30:00] PASSED [ 53%]
   tests/unit/test_model.py::test_publication_status_rejects_expiry_without_publication PASSED [ 53%]
   tests/unit/test_model.py::test_publication_status_rejects_expiry_at_or_before_publication PASSED [ 53%]
   tests/unit/test_model.py::test_post_is_a_frozen_pydantic_authoring_record PASSED [ 54%]
   tests/unit/test_model.py::test_post_forbids_extra_fields PASSED          [ 54%]
   tests/unit/test_model.py::test_post_rejects_naive_stored_datetimes[published_at] PASSED [ 54%]
   tests/unit/test_model.py::test_post_rejects_naive_stored_datetimes[expires_at] PASSED [ 54%]
   tests/unit/test_navigation.py::test_neighbors_skip_unpublished PASSED    [ 55%]
   tests/unit/test_navigation.py::test_neighbors_boundaries PASSED          [ 55%]
   tests/unit/test_navigation.py::test_neighbors_unknown_slug PASSED        [ 55%]
   tests/unit/test_navigation.py::test_neighbors_stable_for_same_timestamp PASSED [ 55%]
   tests/unit/test_navigation.py::test_taxonomy_navigation_sorts_labels_and_months_desc PASSED [ 55%]
   tests/unit/test_taxonomy.py::test_domain_index_is_stable_and_uses_site_timezone PASSED [ 56%]
   tests/unit/test_taxonomy.py::test_domain_index_ignores_input_mapping_order PASSED [ 56%]
   tests/unit/test_taxonomy.py::test_duplicate_slug_reports_all_locations PASSED [ 56%]
   tests/unit/test_taxonomy.py::test_published_snapshot_excludes_non_published PASSED [ 56%]
   tests/unit/test_taxonomy.py::test_auto_register_uses_id_as_label_for_open_taxonomies PASSED [ 56%]
   tests/unit/test_taxonomy.py::test_allowlist_uses_configured_labels_and_only_used_ids PASSED [ 57%]
   tests/unit/test_taxonomy.py::test_allowlist_rejects_undefined_taxonomy_ids PASSED [ 57%]
   tests/unit/test_taxonomy.py::test_month_axis_uses_site_timezone_boundary PASSED [ 57%]
   tests/unit/test_taxonomy.py::test_published_sort_key_orders_newest_then_slug_then_docname PASSED [ 57%]
   tests/unit/test_taxonomy.py::test_domain_index_is_frozen_pydantic_model PASSED [ 57%]
   tests/unit/test_theme_api.py::test_invalid_manifest[manifest0-maatlog.theme.manifest-invalid] PASSED [ 58%]
   tests/unit/test_theme_api.py::test_invalid_manifest[manifest1-maatlog.theme.api-incompatible] PASSED [ 58%]
   tests/unit/test_theme_api.py::test_invalid_manifest[manifest2-maatlog.theme.api-incompatible] PASSED [ 58%]
   tests/unit/test_theme_api.py::test_invalid_manifest[manifest3-maatlog.theme.manifest-invalid] PASSED [ 58%]
   tests/unit/test_theme_api.py::test_manifest_invalid_diagnostic_includes_theme_chain_and_core PASSED [ 58%]
   tests/unit/test_theme_api.py::test_api_incompatible_diagnostic_includes_theme_chain_core_and_theme_api PASSED [ 59%]
   tests/unit/test_theme_api.py::test_valid_manifest_inherits_base PASSED   [ 59%]
   tests/unit/test_theme_api.py::test_valid_manifest_standalone PASSED      [ 59%]
   tests/unit/test_theme_api.py::test_core_is_compatible_with_equal_or_lower_minor PASSED [ 59%]
   tests/unit/test_theme_api.py::test_load_maatlog_section_reads_toml PASSED [ 59%]
   tests/unit/test_theme_api.py::test_load_maatlog_section_requires_table PASSED [ 60%]
   tests/unit/test_theme_api.py::test_validate_selected_theme_hard_fails_missing_manifest PASSED [ 60%]
   tests/unit/test_theme_api.py::test_theme_models_are_frozen_pydantic PASSED [ 60%]
   tests/unit/test_theme_api.py::test_required_contract_constants PASSED    [ 60%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[] PASSED              [ 60%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[/docs] PASSED         [ 61%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[ftp://example.com] PASSED [ 61%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[https://u:p@example.com] PASSED [ 61%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[https://example.com/#x] PASSED [ 61%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[https://example.com/?q=1] PASSED [ 61%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[https://example.com#frag] PASSED [ 62%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[not-a-url] PASSED     [ 62%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[http://] PASSED       [ 62%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[None] PASSED          [ 62%]
   tests/unit/test_urls.py::test_invalid_baseurl_redacts_userinfo_in_diagnostic PASSED [ 62%]
   tests/unit/test_urls.py::test_invalid_baseurl_redacts_userinfo_with_invalid_port PASSED [ 63%]
   tests/unit/test_urls.py::test_validate_baseurl_normalizes_trailing_slash[https://example.com-https://example.com/] PASSED [ 63%]
   tests/unit/test_urls.py::test_validate_baseurl_normalizes_trailing_slash[https://example.com/-https://example.com/] PASSED [ 63%]
   tests/unit/test_urls.py::test_validate_baseurl_normalizes_trailing_slash[https://example.com/docs-https://example.com/docs/] PASSED [ 63%]
   tests/unit/test_urls.py::test_validate_baseurl_normalizes_trailing_slash[https://example.com/docs/-https://example.com/docs/] PASSED [ 64%]
   tests/unit/test_urls.py::test_validate_baseurl_normalizes_trailing_slash[http://example.com:8080/blog-http://example.com:8080/blog/] PASSED [ 64%]
   tests/unit/test_urls.py::test_post_url_roles PASSED                      [ 64%]
   tests/unit/test_urls.py::test_post_url_roles_prefer_explicit_canonical PASSED [ 64%]
   tests/unit/test_urls.py::test_absolute_page_url_joins_with_urllib_not_os_path PASSED [ 64%]
   tests/unit/test_urls.py::test_absolute_page_url_accepts_base_without_trailing_slash PASSED [ 65%]
   tests/unit/test_urls.py::test_absolutize_url_roles[#section-https://example.com/blog/post/-https://example.com/blog/post/#section] PASSED [ 65%]
   tests/unit/test_urls.py::test_absolutize_url_roles[images/cover.png-https://example.com/blog/post/-https://example.com/blog/post/images/cover.png] PASSED [ 65%]
   tests/unit/test_urls.py::test_absolutize_url_roles[../other.html-https://example.com/blog/post/-https://example.com/blog/other.html] PASSED [ 65%]
   tests/unit/test_urls.py::test_absolutize_url_roles[https://cdn.example/a.png-https://example.com/blog/post/-https://cdn.example/a.png] PASSED [ 65%]
   tests/unit/test_urls.py::test_absolutize_url_roles[mailto:author@example.com-https://example.com/blog/post/-mailto:author@example.com] PASSED [ 66%]
   tests/unit/test_urls.py::test_absolutize_url_roles[tel:+1-555-0100-https://example.com/blog/post/-tel:+1-555-0100] PASSED [ 66%]
   tests/unit/test_urls.py::test_absolutize_url_roles[data:text/plain;base64,SGVsbG8=-https://example.com/blog/post/-data:text/plain;base64,SGVsbG8=] PASSED [ 66%]
   tests/unit/test_urls.py::test_absolutize_fragment_urls_rewrites_href_and_src_only PASSED [ 66%]
   tests/unit/test_urls.py::test_absolutize_fragment_urls_preserves_text_and_comments PASSED [ 66%]
   tests/unit/test_urls.py::test_redact_url_strips_userinfo PASSED          [ 67%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_accepts_existing_regular_file PASSED [ 67%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[missing.png-maatlog.image.missing] PASSED [ 67%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[https://example.com/cover.png-maatlog.image.invalid] PASSED [ 67%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[https://[-maatlog.image.invalid] PASSED [ 67%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[bad%00.png-maatlog.image.invalid] PASSED [ 68%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[images/cover.png?size=large-maatlog.image.invalid] PASSED [ 68%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[images/cover.png#hero-maatlog.image.invalid] PASSED [ 68%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[/absolute.png-maatlog.image.invalid] PASSED [ 68%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[../../outside.png-maatlog.image.invalid] PASSED [ 68%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[images-maatlog.image.missing] PASSED [ 69%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[-maatlog.image.invalid] PASSED [ 69%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_escape_symlink PASSED [ 69%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_internal_symlinks[file] PASSED [ 69%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_internal_symlinks[directory] PASSED [ 69%]
   tests/unit/test_views.py::test_empty_context_has_all_public_keys PASSED  [ 70%]
   tests/unit/test_views.py::test_empty_context_defaults PASSED             [ 70%]
   tests/unit/test_views.py::test_external_post_does_not_expose_body_html PASSED [ 70%]
   tests/unit/test_views.py::test_internal_post_keeps_body_html PASSED      [ 70%]
   tests/unit/test_views.py::test_build_post_context_sets_page_kind PASSED  [ 70%]
   tests/unit/test_views.py::test_as_template_mapping_preserves_public_key_order PASSED [ 71%]
   tools/public_sync/tests/test_ack.py::test_ack_stages_only_the_new_public_gitlink PASSED [ 71%]
   tools/public_sync/tests/test_ack.py::test_ack_when_parent_shared_matches_public_p1 PASSED [ 71%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_unimported_shared_differences PASSED [ 71%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_shared_to_public_owned_rename PASSED [ 71%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_dirty_parent PASSED [ 72%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_dirty_public_checkout PASSED [ 72%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_non_fast_forward PASSED [ 72%]
   tools/public_sync/tests/test_ack.py::test_ack_nothing_when_p0_equals_p1 PASSED [ 72%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_unclassified_parent_paths PASSED [ 73%]
   tools/public_sync/tests/test_bootstrap_export.py::test_unborn_public_fixture_is_unborn PASSED [ 73%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_stages_shared_files_without_committing PASSED [ 73%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_does_not_invent_optional_public_files PASSED [ 73%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_cli_prints_contract PASSED [ 73%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_destination_with_commit PASSED [ 74%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_dirty_destination_untracked PASSED [ 74%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_wrong_remote PASSED [ 74%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_non_absolute_destination PASSED [ 74%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_destination_inside_parent PASSED [ 74%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_non_git_directory PASSED [ 75%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_reports_modified_destination_after_scanner_failure PASSED [ 75%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_cli_maps_parent_head_failure_to_environment PASSED [ 75%]
   tools/public_sync/tests/test_cli.py::test_status_synchronized_prints_json_and_exits_zero PASSED [ 75%]
   tools/public_sync/tests/test_cli.py::test_status_export_required_exits_two PASSED [ 75%]
   tools/public_sync/tests/test_cli.py::test_status_ci_export_required_exits_zero PASSED [ 76%]
   tools/public_sync/tests/test_cli.py::test_status_ci_import_required_exits_two PASSED [ 76%]
   tools/public_sync/tests/test_cli.py::test_status_import_required_exits_two PASSED [ 76%]
   tools/public_sync/tests/test_cli.py::test_status_public_only_next_action_is_ack PASSED [ 76%]
   tools/public_sync/tests/test_cli.py::test_status_unclassified_before_remote_has_null_refs PASSED [ 76%]
   tools/public_sync/tests/test_cli.py::test_status_environment_error_exits_four_without_traceback PASSED [ 77%]
   tools/public_sync/tests/test_cli.py::test_import_unsafe_sync_error_exits_three PASSED [ 77%]
   tools/public_sync/tests/test_cli.py::test_import_ack_required_exits_two PASSED [ 77%]
   tools/public_sync/tests/test_cli.py::test_import_merge_conflict_exits_three PASSED [ 77%]
   tools/public_sync/tests/test_cli.py::test_successful_operation_prints_one_json_object[import] PASSED [ 77%]
   tools/public_sync/tests/test_cli.py::test_successful_operation_prints_one_json_object[export] PASSED [ 78%]
   tools/public_sync/tests/test_cli.py::test_successful_operation_prints_one_json_object[ack] PASSED [ 78%]
   tools/public_sync/tests/test_cli.py::test_export_cli_no_remote_mutation_and_cleanup_hint PASSED [ 78%]
   tools/public_sync/tests/test_cli.py::test_ack_cli_no_remote_mutation PASSED [ 78%]
   tools/public_sync/tests/test_cli.py::test_export_existing_worktree_cli_stderr_names_owner PASSED [ 78%]
   tools/public_sync/tests/test_cli.py::test_export_cli_post_create_failure_leaves_worktree_and_cleanup_on_stderr PASSED [ 79%]
   tools/public_sync/tests/test_export.py::test_export_preserves_public_owned_files_and_remote PASSED [ 79%]
   tools/public_sync/tests/test_export.py::test_export_stages_shared_file_deletion PASSED [ 79%]
   tools/public_sync/tests/test_export.py::test_export_reports_non_ascii_staged_paths PASSED [ 79%]
   tools/public_sync/tests/test_export.py::test_export_parity_failure_names_the_dropped_path PASSED [ 79%]
   tools/public_sync/tests/test_export.py::test_export_refuses_when_public_advanced PASSED [ 80%]
   tools/public_sync/tests/test_export.py::test_export_rejects_dirty_parent PASSED [ 80%]
   tools/public_sync/tests/test_export.py::test_export_rejects_dirty_public_checkout PASSED [ 80%]
   tools/public_sync/tests/test_export.py::test_export_rejects_unclassified_parent_paths PASSED [ 80%]
   tools/public_sync/tests/test_export.py::test_export_existing_worktree_path_names_public_owner PASSED [ 80%]
   tools/public_sync/tests/test_export.py::test_export_leaves_worktree_when_post_create_step_fails PASSED [ 81%]
   tools/public_sync/tests/test_git.py::test_reads_matching_gitlink_checkout_and_remote PASSED [ 81%]
   tools/public_sync/tests/test_git.py::test_rejects_wrong_remote PASSED    [ 81%]
   tools/public_sync/tests/test_git.py::test_rejects_dirty_public_checkout PASSED [ 81%]
   tools/public_sync/tests/test_git.py::test_rejects_attached_public_head PASSED [ 82%]
   tools/public_sync/tests/test_git.py::test_gitlink_oid_parses_submodule_entry PASSED [ 82%]
   tools/public_sync/tests/test_git.py::test_gitlink_oid_parses_a_path_containing_a_space PASSED [ 82%]
   tools/public_sync/tests/test_git.py::test_gitlink_oid_rejects_regular_tree_entry PASSED [ 82%]
   tools/public_sync/tests/test_git.py::test_read_public_refs_fetches_advanced_main PASSED [ 82%]
   tools/public_sync/tests/test_git.py::test_is_ancestor_detects_fast_forward PASSED [ 83%]
   tools/public_sync/tests/test_git.py::test_symbolic_ref_detached_returns_one PASSED [ 83%]
   tools/public_sync/tests/test_git.py::test_symbolic_ref_on_branch_returns_zero PASSED [ 83%]
   tools/public_sync/tests/test_git.py::test_symbolic_ref_invalid_repo_returns_128 PASSED [ 83%]
   tools/public_sync/tests/test_git.py::test_ensure_clean_rejects_dirty_parent PASSED [ 83%]
   tools/public_sync/tests/test_git.py::test_add_worktree_and_stage_gitlink PASSED [ 84%]
   tools/public_sync/tests/test_import.py::test_import_prepares_only_a_local_parent_worktree PASSED [ 84%]
   tools/public_sync/tests/test_import.py::test_import_conflict_creates_no_branch_or_worktree PASSED [ 84%]
   tools/public_sync/tests/test_import.py::test_import_public_only_changes_require_ack PASSED [ 84%]
   tools/public_sync/tests/test_import.py::test_import_rejects_dirty_parent PASSED [ 84%]
   tools/public_sync/tests/test_import.py::test_import_rejects_dirty_public_checkout PASSED [ 85%]
   tools/public_sync/tests/test_import.py::test_import_rejects_unclassified_parent_paths_before_remote PASSED [ 85%]
   tools/public_sync/tests/test_import.py::test_import_uses_origin_main_for_parent_snapshot_and_worktree PASSED [ 85%]
   tools/public_sync/tests/test_import.py::test_import_rejects_non_fast_forward_as_unsafe PASSED [ 85%]
   tools/public_sync/tests/test_import.py::test_import_rejects_shared_file_ignored_by_parent PASSED [ 85%]
   tools/public_sync/tests/test_import.py::test_import_reports_non_ascii_staged_paths PASSED [ 86%]
   tools/public_sync/tests/test_manifest.py::test_repository_manifest_classifies_exact_paths PASSED [ 86%]
   tools/public_sync/tests/test_manifest.py::test_rejects_unsafe_path[../secret] PASSED [ 86%]
   tools/public_sync/tests/test_manifest.py::test_rejects_unsafe_path[/absolute] PASSED [ 86%]
   tools/public_sync/tests/test_manifest.py::test_rejects_unsafe_path[src/../secret] PASSED [ 86%]
   tools/public_sync/tests/test_manifest.py::test_rejects_unsafe_path[.] PASSED [ 87%]
   tools/public_sync/tests/test_manifest.py::test_rejects_cross_ownership_overlap PASSED [ 87%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base0-ours0-theirs0-expected0-None] PASSED [ 87%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base1-ours1-theirs1-expected1-None] PASSED [ 87%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base2-ours2-theirs2-expected2-None] PASSED [ 87%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base3-None-theirs3-None-delete-modify] PASSED [ 88%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[None-ours4-theirs4-expected4-None] PASSED [ 88%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[None-ours5-theirs5-None-add-add] PASSED [ 88%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base6-ours6-theirs6-None-mode] PASSED [ 88%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base7-ours7-theirs7-None-binary] PASSED [ 88%]
   tools/public_sync/tests/test_merge.py::test_disjoint_utf8_text_edits_merge_cleanly PASSED [ 89%]
   tools/public_sync/tests/test_merge.py::test_clean_merge_keeps_rst_section_underlines PASSED [ 89%]
   tools/public_sync/tests/test_merge.py::test_same_line_edit_is_content_conflict PASSED [ 89%]
   tools/public_sync/tests/test_merge.py::test_fake_merge_file_returncode_2_is_content_conflict_without_markers PASSED [ 89%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_parent_workflow_is_a_private_superset PASSED [ 89%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_gitleaks_installer_and_parent_ci_share_approved_pin PASSED [ 90%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_ci_status_exit_mapping[synchronized-0] PASSED [ 90%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_ci_status_exit_mapping[export-required-0] PASSED [ 90%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_ci_status_exit_mapping[import-required-2] PASSED [ 90%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_ci_status_exit_mapping[unsafe-3] PASSED [ 91%]
   tools/public_sync/tests/test_public_owned_bootstrap_files.py::test_public_gitignore_does_not_ignore_product_roots PASSED [ 91%]
   tools/public_sync/tests/test_public_owned_bootstrap_files.py::test_public_workflow_permissions_are_contents_read_only PASSED [ 91%]
   tools/public_sync/tests/test_repository_contract.py::test_both_submodule_contracts_are_recorded PASSED [ 91%]
   tools/public_sync/tests/test_repository_contract.py::test_public_checkout_is_detached_at_parent_gitlink PASSED [ 91%]
   tools/public_sync/tests/test_safety.py::test_scan_uses_redacted_directory_mode_with_pinned_config PASSED [ 92%]
   tools/public_sync/tests/test_safety.py::test_scan_passes_config_flag_so_the_scanned_tree_cannot_supply_one PASSED [ 92%]
   tools/public_sync/tests/test_safety.py::test_scan_drops_gitleaks_config_from_the_child_environment PASSED [ 92%]
   tools/public_sync/tests/test_safety.py::test_scanner_environment_removes_only_the_config_override PASSED [ 92%]
   tools/public_sync/tests/test_safety.py::test_config_path_points_at_the_parent_owned_file PASSED [ 92%]
   tools/public_sync/tests/test_safety.py::test_scan_missing_config_fails_closed PASSED [ 93%]
   tools/public_sync/tests/test_safety.py::test_scan_rejects_a_secret_result PASSED [ 93%]
   tools/public_sync/tests/test_safety.py::test_scan_missing_executable_raises_unavailable PASSED [ 93%]
   tools/public_sync/tests/test_safety.py::test_scan_unexpected_exit_raises_unavailable PASSED [ 93%]
   tools/public_sync/tests/test_safety.py::test_scan_detects_a_secret_despite_a_permissive_config_in_the_tree PASSED [ 93%]
   tools/public_sync/tests/test_shared_quality_entrypoint.py::test_shared_quality_entrypoint_is_public_safe PASSED [ 94%]
   tools/public_sync/tests/test_shared_quality_entrypoint.py::test_shared_readmes_do_not_disclose_private_environment PASSED [ 94%]
   tools/public_sync/tests/test_shared_quality_entrypoint.py::test_shared_quality_entrypoint_is_cwd_independent PASSED [ 94%]
   tools/public_sync/tests/test_shared_quality_entrypoint.py::test_tracked_shared_text_is_public_safe PASSED [ 94%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_replaces_only_shared_roots PASSED [ 94%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_rejects_a_tracked_symlink PASSED [ 95%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_uses_only_tracked_files PASSED [ 95%]
   tools/public_sync/tests/test_snapshot.py::test_file_root_round_trip_preserves_executable_mode PASSED [ 95%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_deletes_missing_file_root_only PASSED [ 95%]
   tools/public_sync/tests/test_snapshot.py::test_regular_file_round_trip_preserves_bytes PASSED [ 95%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_rejects_missing_worktree_file PASSED [ 96%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_rejects_gitlink_entry PASSED [ 96%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_rejects_fifo_worktree_entry PASSED [ 96%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_commit_reads_blob_from_object_store PASSED [ 96%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_digest_distinguishes_entry_boundaries PASSED [ 96%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_digest_is_stable_for_same_content PASSED [ 97%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_rejects_unsafe_blob_mode PASSED [ 97%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_refuses_to_write_through_a_symlinked_ancestor PASSED [ 97%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_refuses_to_remove_through_a_symlinked_ancestor PASSED [ 97%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_still_removes_a_symlinked_root_itself PASSED [ 97%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_entries_are_immutable PASSED [ 98%]
   tools/public_sync/tests/test_state.py::test_unclassified_parent_paths_lists_only_unknown PASSED [ 98%]
   tools/public_sync/tests/test_state.py::test_synchronized_when_gitlink_and_shared_match PASSED [ 98%]
   tools/public_sync/tests/test_state.py::test_parent_shared_edit_requires_export PASSED [ 98%]
   tools/public_sync/tests/test_state.py::test_public_shared_fast_forward_requires_import PASSED [ 98%]
   tools/public_sync/tests/test_state.py::test_public_shared_to_public_owned_rename_requires_import PASSED [ 99%]
   tools/public_sync/tests/test_state.py::test_public_only_fast_forward_requires_ack PASSED [ 99%]
   tools/public_sync/tests/test_state.py::test_public_rewritten_history_is_unsafe PASSED [ 99%]
   tools/public_sync/tests/test_state.py::test_unclassified_parent_path_is_unsafe PASSED [ 99%]
   tools/public_sync/tests/test_state.py::test_unclassified_path_in_public_diff_is_unsafe PASSED [100%]

   ======================== 489 passed in 84.33s (0:01:24) ========================
   89 files already formatted
   All checks passed!
   0 errors, 0 warnings, 0 informations
   Building source distribution...
   Building wheel from source distribution...
   Successfully built dist/maatlog-0.1.0.tar.gz
   Successfully built dist/maatlog-0.1.0-py3-none-any.whl
   ============================= test session starts ==============================
   platform linux -- Python 3.14.4, pytest-9.1.1, pluggy-1.6.0 -- /workspaces/maatlog-rebuild-1/.venv/bin/python
   cachedir: .pytest_cache
   rootdir: /workspaces/maatlog-rebuild-1
   configfile: pyproject.toml
   collecting ... collected 13 items

   tests/acceptance/test_distribution.py::test_public_interfaces_are_documented PASSED [  7%]
   tests/acceptance/test_distribution.py::test_authoring_documents_myst_yaml_string_quoting PASSED [ 15%]
   tests/acceptance/test_distribution.py::test_readme_covers_install_and_quickstart PASSED [ 23%]
   tests/acceptance/test_distribution.py::test_wheel_contains_themes_and_package_data PASSED [ 30%]
   tests/acceptance/test_distribution.py::test_sdist_exists_alongside_wheel PASSED [ 38%]
   tests/acceptance/test_distribution.py::test_distribution_gate_rejects_parent_only_tooling[maatlog-0.1.0/sync/gitleaks.toml] PASSED [ 46%]
   tests/acceptance/test_distribution.py::test_distribution_gate_rejects_parent_only_tooling[maatlog-0.1.0/tools/devenv_migration/tests/test_root_contract.py] PASSED [ 53%]
   tests/acceptance/test_distribution.py::test_wheel_has_license_and_no_private_paths PASSED [ 61%]
   tests/acceptance/test_distribution.py::test_sdist_has_license_and_no_private_paths PASSED [ 69%]
   tests/acceptance/test_distribution.py::test_wheel_builds_acceptance_site PASSED [ 76%]
   tests/acceptance/test_distribution.py::test_sdist_builds_acceptance_site PASSED [ 84%]
   tests/acceptance/test_distribution.py::test_setup_metadata_declares_parallel_write_safe PASSED [ 92%]
   tests/acceptance/test_distribution.py::test_extension_and_atom_share_distribution_version PASSED [100%]

   ============================== 13 passed in 7.03s ==============================
   ## ----- end of output -----
   ## finished:  2026-08-12T12:34:22Z
   ## exit:      0

**コマンド 4** （終了コード 4、raw: ``step3-evidence/step3-rebuild1-cmd4-status.txt``）

::

   ## command:   uv run python -m tools.public_sync status
   ## started:   2026-08-12T12:34:22Z
   ## cwd:       /workspaces/maatlog-rebuild-1
   ## ----- output below is unabridged -----
   error: dirty worktree at /workspaces/maatlog-rebuild-1:
   ?? step3-evidence/
   ## ----- end of output -----
   ## finished:  2026-08-12T12:34:22Z
   ## exit:      4

raw: ``step3-evidence/step3-rebuild1-ctx-git-status.txt``::

   ## command:   git status --short --branch
   ## started:   2026-08-12T12:34:22Z
   ## cwd:       /workspaces/maatlog-rebuild-1
   ## ----- output below is unabridged -----
   ## HEAD (no branch)
   ?? step3-evidence/
   ## ----- end of output -----
   ## finished:  2026-08-12T12:34:22Z
   ## exit:      0

raw: ``step3-evidence/step3-rebuild1-ctx-submodule-status.txt``::

   ## command:   git submodule status
   ## started:   2026-08-12T12:34:22Z
   ## cwd:       /workspaces/maatlog-rebuild-1
   ## ----- output below is unabridged -----
   -29b376ed0de52e6ca31110287d795db18bd649fd devenv
    3a4be51b9459f1796ffc322b915174111cbd021f public (heads/main)
   ## ----- end of output -----
   ## finished:  2026-08-12T12:34:22Z
   ## exit:      0

raw/step3-rebuild1-summary.txt 全文（ゲート集計）::

   Phase 4 Task 1 Step 3 — Dev Container rebuild 1
   collected: 2026-08-12T12:32:32Z
   clone:     /workspaces/maatlog-rebuild-1

   PASS  head  ad7989adf6a2389d3078517e30a67710bba55122
   PASS  cmd1-devenv-absent  exit=0  (/workspaces/maatlog-rebuild-1/step3-evidence/step3-rebuild1-cmd1-devenv-absent.txt)
   PASS  cmd2-submodule  exit=0  (/workspaces/maatlog-rebuild-1/step3-evidence/step3-rebuild1-cmd2-submodule.txt)
   PASS  cmd3-verify  exit=0  (/workspaces/maatlog-rebuild-1/step3-evidence/step3-rebuild1-cmd3-verify.txt)
   FAIL  cmd4-status  exit=4  (/workspaces/maatlog-rebuild-1/step3-evidence/step3-rebuild1-cmd4-status.txt)
   PASS  ctx-submodule-status  exit=0  (/workspaces/maatlog-rebuild-1/step3-evidence/step3-rebuild1-ctx-submodule-status.txt)
   PASS  ctx-git-status  exit=0  (/workspaces/maatlog-rebuild-1/step3-evidence/step3-rebuild1-ctx-git-status.txt)
   PASS  devenv-isolation  devenv/.git still absent

   gates failed: 1

   STILL REQUIRED, manually:
     Command Palette -> Dev Containers: Show Container Log
     Save the full log as: /workspaces/maatlog-rebuild-1/step3-evidence/step3-rebuild1-creation.log

   Then copy the whole of /workspaces/maatlog-rebuild-1/step3-evidence to the coordinating workspace at:
     /workspaces/maatlog/.superpowers/sdd/2026-08-11-devenv-retirement.rst/raw/

Rebuild 2
---------

- コンテナ ID: ``7aec6d5910a8690aec0a8f73f2c965233eb4bc6a99e3e28665d04f395d50d4af``
- 作成タイムスタンプ（postCreateCommandMarker, UTC）: ``2026-08-12T12:14:11.413611867Z``
- ワークスペースフォルダ（ホスト側）: ``/home/usaturn/work/maatlog-rebuild-2``

clone した HEAD: ``ad7989adf6a2389d3078517e30a67710bba55122`` （要求される ``ad7989adf6a2389d3078517e30a67710bba55122`` と一致）。

**コマンド 1** （終了コード 0、raw: ``step3-evidence/step3-rebuild2-cmd1-devenv-absent.txt``）

::

   ## command:   test ! -e devenv/.git
   ## started:   2026-08-12T12:30:48Z
   ## cwd:       /workspaces/maatlog-rebuild-2
   ## ----- output below is unabridged -----
   ## ----- end of output -----
   ## finished:  2026-08-12T12:30:48Z
   ## exit:      0

**コマンド 2** （終了コード 0、raw: ``step3-evidence/step3-rebuild2-cmd2-submodule.txt``）

::

   ## command:   git submodule update --init public
   ## started:   2026-08-12T12:30:48Z
   ## cwd:       /workspaces/maatlog-rebuild-2
   ## ----- output below is unabridged -----
   Submodule 'public' (https://github.com/usaturn/maatlog.git) registered for path 'public'
   Cloning into '/workspaces/maatlog-rebuild-2/public'...
   Submodule path 'public': checked out '3a4be51b9459f1796ffc322b915174111cbd021f'
   ## ----- end of output -----
   ## finished:  2026-08-12T12:30:49Z
   ## exit:      0

**コマンド 3** （終了コード 0、raw: ``step3-evidence/step3-rebuild2-cmd3-verify.txt``）

::

   ## command:   ./scripts/ci/verify.sh full
   ## started:   2026-08-12T12:30:49Z
   ## cwd:       /workspaces/maatlog-rebuild-2
   ## ----- output below is unabridged -----
   Using CPython 3.14.4 interpreter at: /usr/bin/python3
   Resolved 40 packages in 1ms
   Using CPython 3.14.4 interpreter at: /usr/bin/python3
   Creating virtual environment at: .venv
   Resolved 40 packages in 1ms
      Building maatlog @ file:///workspaces/maatlog-rebuild-2
         Built maatlog @ file:///workspaces/maatlog-rebuild-2
   Downloading sphinx (3.7MiB)
   Downloading babel (9.7MiB)
   Downloading pygments (1.2MiB)
   Downloading pyright (5.9MiB)
   Downloading pydantic-core (2.0MiB)
   Downloading ruff (10.9MiB)
    Downloaded pygments
    Downloaded pydantic-core
    Downloaded sphinx
    Downloaded pyright
    Downloaded babel
    Downloaded ruff
   Prepared 39 packages in 3.55s
   warning: Failed to hardlink files; falling back to full copy. This may lead to degraded performance.
            If the cache and target directories are on different filesystems, hardlinking may not be supported.
            If this is intentional, set `export UV_LINK_MODE=copy` or use `--link-mode=copy` to suppress this warning.
   Installed 39 packages in 2.24s
    + alabaster==1.0.0
    + annotated-types==0.8.0
    + babel==2.18.0
    + certifi==2026.7.22
    + charset-normalizer==3.4.9
    + docutils==0.22.4
    + idna==3.18
    + imagesize==2.0.0
    + iniconfig==2.3.0
    + jinja2==3.1.6
    + maatlog==0.1.0 (from file:///workspaces/maatlog-rebuild-2)
    + markdown-it-py==4.2.0
    + markupsafe==3.0.3
    + mdit-py-plugins==0.6.1
    + mdurl==0.1.2
    + myst-parser==5.1.0
    + nodeenv==1.10.0
    + packaging==26.3
    + pluggy==1.6.0
    + pydantic==2.13.4
    + pydantic-core==2.46.4
    + pygments==2.20.0
    + pyright==1.1.411
    + pytest==9.1.1
    + pyyaml==6.0.3
    + requests==2.34.2
    + roman-numerals==4.1.0
    + ruff==0.16.2
    + snowballstemmer==3.1.1
    + sphinx==9.1.0
    + sphinxcontrib-applehelp==2.0.0
    + sphinxcontrib-devhelp==2.0.0
    + sphinxcontrib-htmlhelp==2.1.0
    + sphinxcontrib-jsmath==1.0.1
    + sphinxcontrib-qthelp==2.0.0
    + sphinxcontrib-serializinghtml==2.0.0
    + typing-extensions==4.16.0
    + typing-inspection==0.4.3
    + urllib3==2.7.0
   ============================= test session starts ==============================
   platform linux -- Python 3.14.4, pytest-9.1.1, pluggy-1.6.0 -- /workspaces/maatlog-rebuild-2/.venv/bin/python
   cachedir: .pytest_cache
   rootdir: /workspaces/maatlog-rebuild-2
   configfile: pyproject.toml
   testpaths: tests, tools/public_sync/tests
   collecting ... collected 489 items

   tests/acceptance/test_distribution.py::test_public_interfaces_are_documented PASSED [  0%]
   tests/acceptance/test_distribution.py::test_authoring_documents_myst_yaml_string_quoting PASSED [  0%]
   tests/acceptance/test_distribution.py::test_readme_covers_install_and_quickstart PASSED [  0%]
   tests/acceptance/test_distribution.py::test_wheel_contains_themes_and_package_data PASSED [  0%]
   tests/acceptance/test_distribution.py::test_sdist_exists_alongside_wheel PASSED [  1%]
   tests/acceptance/test_distribution.py::test_distribution_gate_rejects_parent_only_tooling[maatlog-0.1.0/sync/gitleaks.toml] PASSED [  1%]
   tests/acceptance/test_distribution.py::test_distribution_gate_rejects_parent_only_tooling[maatlog-0.1.0/tools/devenv_migration/tests/test_root_contract.py] PASSED [  1%]
   tests/acceptance/test_distribution.py::test_wheel_has_license_and_no_private_paths PASSED [  1%]
   tests/acceptance/test_distribution.py::test_sdist_has_license_and_no_private_paths PASSED [  1%]
   tests/acceptance/test_distribution.py::test_wheel_builds_acceptance_site PASSED [  2%]
   tests/acceptance/test_distribution.py::test_sdist_builds_acceptance_site PASSED [  2%]
   tests/acceptance/test_distribution.py::test_setup_metadata_declares_parallel_write_safe PASSED [  2%]
   tests/acceptance/test_distribution.py::test_extension_and_atom_share_distribution_version PASSED [  2%]
   tests/acceptance/test_mvp.py::test_a01_parser_parity PASSED              [  2%]
   tests/acceptance/test_mvp.py::test_a02_documents_coexist PASSED          [  3%]
   tests/acceptance/test_mvp.py::test_a03_unpublished_posts_are_excluded PASSED [  3%]
   tests/acceptance/test_mvp.py::test_a04_invalid_metadata_is_actionable PASSED [  3%]
   tests/acceptance/test_mvp.py::test_a05_four_taxonomies_are_navigable PASSED [  3%]
   tests/acceptance/test_mvp.py::test_a06_global_and_taxonomy_atom PASSED   [  3%]
   tests/acceptance/test_mvp.py::test_a07_cross_reference_integration PASSED [  4%]
   tests/acceptance/test_mvp.py::test_a08_html_and_dirhtml[html] PASSED     [  4%]
   tests/acceptance/test_mvp.py::test_a08_html_and_dirhtml[dirhtml] PASSED  [  4%]
   tests/acceptance/test_mvp.py::test_a09_default_theme PASSED              [  4%]
   tests/acceptance/test_mvp.py::test_a10_third_party_theme PASSED          [  4%]
   tests/acceptance/test_mvp.py::test_a11_theme_contract_errors PASSED      [  5%]
   tests/acceptance/test_mvp.py::test_a12_non_html_builders[text] PASSED    [  5%]
   tests/acceptance/test_mvp.py::test_a12_non_html_builders[latex] PASSED   [  5%]
   tests/integration/test_archives.py::test_archive_uses_builder_uri[html-blog/tag/sphinx.html-blog/tag/sphinx/page/2.html-sphinx/page/2.html-../../sphinx.html-../../one.html-../../../../two.html] PASSED [  5%]
   tests/integration/test_archives.py::test_archive_uses_builder_uri[dirhtml-blog/tag/sphinx/index.html-blog/tag/sphinx/page/2/index.html-page/2/-../../-../../../one/-../../../../../two/] PASSED [  5%]
   tests/integration/test_archives.py::test_all_posts_archive_paginates[html-blog.html-blog/page/2.html-blog/page/2.html-../../blog.html-blog/page/2.html-card_hrefs_page10-../../three.html] PASSED [  6%]
   tests/integration/test_archives.py::test_all_posts_archive_paginates[dirhtml-blog/index.html-blog/page/2/index.html-page/2/-../../-page/2/-card_hrefs_page11-../../../three/] PASSED [  6%]
   tests/integration/test_archives.py::test_empty_all_posts_archive_is_generated PASSED [  6%]
   tests/integration/test_archives.py::test_archive_root_collision_with_source_doc_fails PASSED [  6%]
   tests/integration/test_archives.py::test_source_page_survives_generated_docname_conflict PASSED [  6%]
   tests/integration/test_atom.py::test_global_and_taxonomy_feeds[html-https://example.com/docs/hello.html] PASSED [  7%]
   tests/integration/test_atom.py::test_global_and_taxonomy_feeds[dirhtml-https://example.com/docs/hello/] PASSED [  7%]
   tests/integration/test_atom.py::test_feed_limit_truncates_entries PASSED [  7%]
   tests/integration/test_atom.py::test_taxonomy_feed_preserves_global_published_order PASSED [  7%]
   tests/integration/test_atom.py::test_disabled_feeds_write_nothing PASSED [  7%]
   tests/integration/test_atom.py::test_empty_global_feed_when_no_published_posts PASSED [  8%]
   tests/integration/test_atom.py::test_parallel_atom_bytes_match_serial PASSED [  8%]
   tests/integration/test_authoring.py::test_rst_and_myst_produce_equal_posts PASSED [  8%]
   tests/integration/test_authoring.py::test_normal_documents_coexist_without_becoming_posts PASSED [  8%]
   tests/integration/test_authoring.py::test_rst_accepts_docinfo_immediately_after_document_title PASSED [  8%]
   tests/integration/test_authoring.py::test_rst_schema_diagnostics_keep_source_and_line[:maatlog-post: true\n:maatlog-slug: valid\n:maatlog-typo: value\n\nTitle\n=====\n-codes0-lines0] PASSED [  9%]
   tests/integration/test_authoring.py::test_rst_schema_diagnostics_keep_source_and_line[:maatlog-slug: orphan\n\nTitle\n=====\n-codes1-lines1] PASSED [  9%]
   tests/integration/test_authoring.py::test_rst_schema_diagnostics_keep_source_and_line[:maatlog-post: true\n\nBody without title.\n-codes2-lines2] PASSED [  9%]
   tests/integration/test_authoring.py::test_myst_sequences_reject_numbers_instead_of_stringifying_them PASSED [  9%]
   tests/integration/test_authoring.py::test_myst_rejects_a_quoted_text_post_marker PASSED [ 10%]
   tests/integration/test_authoring.py::test_myst_uses_final_source_after_later_source_read_listener PASSED [ 10%]
   tests/integration/test_authoring.py::test_myst_quoted_key_diagnostic_uses_parser_key_line PASSED [ 10%]
   tests/integration/test_authoring.py::test_myst_duplicate_key_diagnostic_uses_effective_value_line PASSED [ 10%]
   tests/integration/test_authoring.py::test_descendant_title_does_not_replace_missing_document_title PASSED [ 10%]
   tests/integration/test_authoring.py::test_url_excerpt_and_external_rules[maatlog-canonical-url: /relative-expected_codes0] PASSED [ 11%]
   tests/integration/test_authoring.py::test_url_excerpt_and_external_rules[maatlog-external-url: https://example.com/article-expected_codes1] PASSED [ 11%]
   tests/integration/test_authoring.py::test_url_excerpt_and_external_rules[maatlog-excerpt: '   '-expected_codes2] PASSED [ 11%]
   tests/integration/test_authoring.py::test_build_replaces_existing_domain_entry_by_docname PASSED [ 11%]
   tests/integration/test_builders.py::test_builder_capability[html-full-html] PASSED [ 11%]
   tests/integration/test_builders.py::test_builder_capability[dirhtml-full-html] PASSED [ 12%]
   tests/integration/test_builders.py::test_builder_capability[text-document-only] PASSED [ 12%]
   tests/integration/test_builders.py::test_builder_capability[singlehtml-partial-html] PASSED [ 12%]
   tests/integration/test_builders.py::test_document_only_builds_without_html_feature_failures[text] PASSED [ 12%]
   tests/integration/test_builders.py::test_document_only_builds_without_html_feature_failures[latex] PASSED [ 12%]
   tests/integration/test_builders.py::test_partial_html_warns_once_and_disables_html_features PASSED [ 13%]
   tests/integration/test_builders.py::test_partial_html_warning_sets_status_under_warningiserror PASSED [ 13%]
   tests/integration/test_builders.py::test_full_html_still_emits_archives_and_feeds PASSED [ 13%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[archive-filter-undefined] PASSED [ 13%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[archive-option-invalid] PASSED [ 13%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[bad-baseurl] PASSED [ 14%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[bad-theme] PASSED [ 14%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[config-invalid] PASSED [ 14%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[datetime-invalid] PASSED [ 14%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[datetime-order] PASSED [ 14%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[duplicate] PASSED [ 15%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[external-without-excerpt] PASSED [ 15%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[generated-docname-conflict] PASSED [ 15%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[invalid-image] PASSED [ 15%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[invalid-slug] PASSED [ 15%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[invalid-url] PASSED [ 16%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[metadata-type] PASSED [ 16%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[metadata-value] PASSED [ 16%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[missing-image] PASSED [ 16%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[required-slug] PASSED [ 16%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[source-date-epoch-invalid] PASSED [ 17%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[taxonomy-id-invalid] PASSED [ 17%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[theme-base-not-inherited] PASSED [ 17%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[theme-block-missing] PASSED [ 17%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[theme-manifest-missing] PASSED [ 17%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[theme-template-missing] PASSED [ 18%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[undefined-tag] PASSED [ 18%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[unknown-key] PASSED [ 18%]
   tests/integration/test_diagnostics.py::test_fatal_diagnostic_has_location_field_and_expected[without-post] PASSED [ 18%]
   tests/integration/test_diagnostics.py::test_unit_fatal_raise_satisfies_format_diagnostic_contract[maatlog.domain.merge-conflict-docname-merge] PASSED [ 19%]
   tests/integration/test_diagnostics.py::test_unit_fatal_raise_satisfies_format_diagnostic_contract[maatlog.theme.manifest-invalid-api-manifest] PASSED [ 19%]
   tests/integration/test_diagnostics.py::test_unit_fatal_raise_satisfies_format_diagnostic_contract[maatlog.theme.stylesheet-missing-stylesheet-stylesheet] PASSED [ 19%]
   tests/integration/test_diagnostics.py::test_unit_fatal_raise_satisfies_format_diagnostic_contract[maatlog.archive.output-unsafe-path-archive-unsafe] PASSED [ 19%]
   tests/integration/test_diagnostics.py::test_unit_fatal_raise_satisfies_format_diagnostic_contract[maatlog.feed.output-unsafe-path-feed-unsafe] PASSED [ 19%]
   tests/integration/test_diagnostics.py::test_unit_fatal_raise_satisfies_format_diagnostic_contract[maatlog.feed.xml-invalid-path-feed-xml] PASSED [ 20%]
   tests/integration/test_diagnostics.py::test_unit_fatal_raise_satisfies_format_diagnostic_contract[maatlog.feed.render-failed-feeds-feed-render] PASSED [ 20%]
   tests/integration/test_diagnostics.py::test_fatal_code_inventory_is_covered PASSED [ 20%]
   tests/integration/test_diagnostics.py::test_fatal_inventory_covers_production_codes PASSED [ 20%]
   tests/integration/test_diagnostics.py::test_multi_error_order_is_deterministic PASSED [ 20%]
   tests/integration/test_diagnostics.py::test_userinfo_is_redacted_in_url_diagnostic PASSED [ 21%]
   tests/integration/test_diagnostics.py::test_userinfo_is_redacted_for_invalid_baseurl PASSED [ 21%]
   tests/integration/test_diagnostics.py::test_long_diagnostic_value_is_truncated_in_format PASSED [ 21%]
   tests/integration/test_diagnostics.py::test_fatal_failure_does_not_require_warning_as_error PASSED [ 21%]
   tests/integration/test_diagnostics.py::test_valid_project_builds_clean PASSED [ 21%]
   tests/integration/test_domain.py::test_domain_published_posts_returns_rebuilt_snapshot PASSED [ 22%]
   tests/integration/test_domain.py::test_domain_index_matches_direct_build PASSED [ 22%]
   tests/integration/test_domain.py::test_rebuild_index_includes_all_slugs_including_drafts PASSED [ 22%]
   tests/integration/test_domain.py::test_clear_doc_removes_post_before_reindex PASSED [ 22%]
   tests/integration/test_domain.py::test_purge_removes_post_before_reindex PASSED [ 22%]
   tests/integration/test_domain.py::test_merge_rejects_different_values_for_same_docname PASSED [ 23%]
   tests/integration/test_domain.py::test_merge_identical_values_is_idempotent PASSED [ 23%]
   tests/integration/test_domain.py::test_merge_imports_worker_only_docnames PASSED [ 23%]
   tests/integration/test_domain.py::test_finalize_builds_published_snapshot PASSED [ 23%]
   tests/integration/test_domain.py::test_note_post_and_clear_doc_invalidate_stored_index PASSED [ 23%]
   tests/integration/test_domain.py::test_finalize_recomputes_publication_status_with_build_time PASSED [ 24%]
   tests/integration/test_domain.py::test_finalize_rejects_generated_docname_conflict PASSED [ 24%]
   tests/integration/test_domain.py::test_finalize_runs_during_sphinx_build PASSED [ 24%]
   tests/integration/test_html_metadata.py::test_internal_post_head PASSED  [ 24%]
   tests/integration/test_html_metadata.py::test_external_post_only_renders_summary PASSED [ 24%]
   tests/integration/test_html_metadata.py::test_explicit_canonical_url PASSED [ 25%]
   tests/integration/test_html_metadata.py::test_feeds_disabled_omits_atom_discovery PASSED [ 25%]
   tests/integration/test_html_metadata.py::test_missing_baseurl_fails_when_feeds_enabled PASSED [ 25%]
   tests/integration/test_html_metadata.py::test_archive_head_includes_site_feed PASSED [ 25%]
   tests/integration/test_html_metadata.py::test_feed_bodies_are_complete_on_unchanged_incremental_rebuild PASSED [ 25%]
   tests/integration/test_html_metadata.py::test_missing_internal_body_record_is_fatal PASSED [ 26%]
   tests/integration/test_images.py::test_image_is_validated_and_registered PASSED [ 26%]
   tests/integration/test_images.py::test_representative_image_enters_sphinx_pipeline PASSED [ 26%]
   tests/integration/test_images.py::test_invalid_image_fails[missing.png-maatlog.image.missing] PASSED [ 26%]
   tests/integration/test_images.py::test_invalid_image_fails[https://example.com/cover.png-maatlog.image.invalid] PASSED [ 26%]
   tests/integration/test_images.py::test_invalid_image_fails[https://[-maatlog.image.invalid] PASSED [ 27%]
   tests/integration/test_images.py::test_invalid_image_fails[bad%00.png-maatlog.image.invalid] PASSED [ 27%]
   tests/integration/test_images.py::test_invalid_image_fails[images/cover.png?size=large-maatlog.image.invalid] PASSED [ 27%]
   tests/integration/test_images.py::test_invalid_image_fails[images/cover.png#hero-maatlog.image.invalid] PASSED [ 27%]
   tests/integration/test_images.py::test_invalid_image_fails[/absolute.png-maatlog.image.invalid] PASSED [ 28%]
   tests/integration/test_images.py::test_invalid_image_fails[../../outside.png-maatlog.image.invalid] PASSED [ 28%]
   tests/integration/test_images.py::test_invalid_image_fails[images-maatlog.image.missing] PASSED [ 28%]
   tests/integration/test_images.py::test_image_symlink_cannot_escape_source_root PASSED [ 28%]
   tests/integration/test_images.py::test_internal_image_symlink_is_rejected[file] PASSED [ 28%]
   tests/integration/test_images.py::test_internal_image_symlink_is_rejected[directory] PASSED [ 29%]
   tests/integration/test_images.py::test_unpublished_representative_image_is_copied_in_parallel[1] PASSED [ 29%]
   tests/integration/test_images.py::test_unpublished_representative_image_is_copied_in_parallel[4] PASSED [ 29%]
   tests/integration/test_images.py::test_official_post_cards_render_decorative_image PASSED [ 29%]
   tests/integration/test_incremental.py::test_incremental_delete_matches_clean_build PASSED [ 29%]
   tests/integration/test_incremental.py::test_incremental_change_matches_clean_build PASSED [ 30%]
   tests/integration/test_incremental.py::test_incremental_add_matches_clean_build PASSED [ 30%]
   tests/integration/test_incremental.py::test_publication_status_recomputed_at_finalize_without_source_change PASSED [ 30%]
   tests/integration/test_parallel.py::test_parallel_read_matches_serial PASSED [ 30%]
   tests/integration/test_parallel.py::test_parallel_read_matches_serial_j2 PASSED [ 30%]
   tests/integration/test_parallel.py::test_parallel_duplicate_slug_fails PASSED [ 31%]
   tests/integration/test_parallel.py::test_parallel_archive_cards_match_serial PASSED [ 31%]
   tests/integration/test_post_list.py::test_post_list_filters_and_limits PASSED [ 31%]
   tests/integration/test_post_list.py::test_post_list_empty_renders_empty_component PASSED [ 31%]
   tests/integration/test_post_list.py::test_post_list_non_html_bullet_list PASSED [ 31%]
   tests/integration/test_post_list.py::test_post_list_non_html_internal_titles_are_references PASSED [ 32%]
   tests/integration/test_post_list.py::test_post_list_unknown_option_fails PASSED [ 32%]
   tests/integration/test_post_list.py::test_post_list_invalid_options[:tags:\n-maatlog.archive.option-invalid-tags] PASSED [ 32%]
   tests/integration/test_post_list.py::test_post_list_invalid_options[:tags: Not_Valid\n-maatlog.archive.option-invalid-tags] PASSED [ 32%]
   tests/integration/test_post_list.py::test_post_list_invalid_options[:month: 2026-13\n-maatlog.archive.option-invalid-month] PASSED [ 32%]
   tests/integration/test_post_list.py::test_post_list_invalid_options[:limit: 0\n-maatlog.archive.option-invalid-limit] PASSED [ 33%]
   tests/integration/test_post_list.py::test_post_list_invalid_options[:limit: no\n-maatlog.archive.option-invalid-limit] PASSED [ 33%]
   tests/integration/test_post_list.py::test_post_list_undefined_allowlist_id PASSED [ 33%]
   tests/integration/test_post_list.py::test_post_list_undefined_category_message_uses_singular PASSED [ 33%]
   tests/integration/test_post_list.py::test_post_page_has_neighbors_and_sidebar PASSED [ 33%]
   tests/integration/test_post_list.py::test_archive_sidebar_has_taxonomies PASSED [ 34%]
   tests/integration/test_references.py::test_archive_docname_matches_plan04_scheme PASSED [ 34%]
   tests/integration/test_references.py::test_post_and_taxonomy_roles_resolve PASSED [ 34%]
   tests/integration/test_references.py::test_non_html_taxonomy_role_becomes_label PASSED [ 34%]
   tests/integration/test_references.py::test_unpublished_post_resolves_but_stays_out_of_inventory PASSED [ 34%]
   tests/integration/test_references.py::test_python_domain_interop PASSED  [ 35%]
   tests/integration/test_references.py::test_get_objects_covers_five_types PASSED [ 35%]
   tests/integration/test_references.py::test_missing_reference_returns_none PASSED [ 35%]
   tests/integration/test_stale_outputs.py::test_stale_owned_page_is_removed_after_success PASSED [ 35%]
   tests/integration/test_stale_outputs.py::test_unowned_file_is_never_removed PASSED [ 35%]
   tests/integration/test_stale_outputs.py::test_safe_owned_path_rejects_absolute_and_parent PASSED [ 36%]
   tests/integration/test_stale_outputs.py::test_safe_owned_path_rejects_symlink PASSED [ 36%]
   tests/integration/test_stale_outputs.py::test_commit_rejects_intermediate_directory_symlink[False] PASSED [ 36%]
   tests/integration/test_stale_outputs.py::test_commit_rejects_intermediate_directory_symlink[True] PASSED [ 36%]
   tests/integration/test_stale_outputs.py::test_commit_does_not_remove_unowned_or_outside PASSED [ 37%]
   tests/integration/test_stale_outputs.py::test_stale_owned_feed_is_removed_after_success PASSED [ 37%]
   tests/integration/test_stale_outputs.py::test_disabling_feeds_removes_previous_owned_feeds PASSED [ 37%]
   tests/integration/test_stale_outputs.py::test_feed_cleanup_never_removes_page_outputs PASSED [ 37%]
   tests/integration/test_themes.py::test_base_theme_contract PASSED        [ 37%]
   tests/integration/test_themes.py::test_base_theme_external_post_shows_excerpt_not_body PASSED [ 38%]
   tests/integration/test_themes.py::test_validate_selected_theme_accepts_maatlog_base PASSED [ 38%]
   tests/integration/test_themes.py::test_base_theme_package_data_on_disk PASSED [ 38%]
   tests/integration/test_themes.py::test_default_theme_is_usable_without_options PASSED [ 38%]
   tests/integration/test_themes.py::test_default_theme_package_data_on_disk PASSED [ 38%]
   tests/integration/test_themes.py::test_inherits_base_third_party_theme_is_accepted PASSED [ 39%]
   tests/integration/test_themes.py::test_standalone_third_party_theme_is_accepted PASSED [ 39%]
   tests/integration/test_themes.py::test_invalid_third_party_theme_fails[missing-manifest-maatlog.theme.manifest-missing] PASSED [ 39%]
   tests/integration/test_themes.py::test_invalid_third_party_theme_fails[incompatible-maatlog.theme.api-incompatible] PASSED [ 39%]
   tests/integration/test_themes.py::test_invalid_third_party_theme_fails[missing-block-maatlog.theme.block-missing] PASSED [ 39%]
   tests/integration/test_themes.py::test_invalid_third_party_theme_fails[base-not-inherited-maatlog.theme.base-not-inherited] PASSED [ 40%]
   tests/integration/test_themes.py::test_invalid_third_party_theme_fails[missing-templates-maatlog.theme.template-missing] PASSED [ 40%]
   tests/test_extension.py::test_setup_registers_domain_and_myst PASSED     [ 40%]
   tests/test_extension.py::test_setup_registers_config_values_and_validation_handler PASSED [ 40%]
   tests/test_extension.py::test_initialize_build_time_keeps_one_build_local_value PASSED [ 40%]
   tests/test_extension.py::test_inject_sets_empty_maatlog_when_missing_for_non_post PASSED [ 41%]
   tests/test_extension.py::test_inject_preserves_preseeded_maatlog_archive_context_for_non_post PASSED [ 41%]
   tests/unit/test_archives.py::test_archive_docnames PASSED                [ 41%]
   tests/unit/test_archives.py::test_filters_or_within_axis_and_across_axes PASSED [ 41%]
   tests/unit/test_archives.py::test_filter_empty_means_no_constraint PASSED [ 41%]
   tests/unit/test_archives.py::test_filter_month_exact_uses_timezone PASSED [ 42%]
   tests/unit/test_archives.py::test_page_one_has_no_alias PASSED           [ 42%]
   tests/unit/test_archives.py::test_paginate_empty_yields_single_empty_page PASSED [ 42%]
   tests/unit/test_archives.py::test_project_archives_all_posts_even_when_empty PASSED [ 42%]
   tests/unit/test_archives.py::test_project_archives_skips_empty_taxonomy_and_paginates PASSED [ 42%]
   tests/unit/test_archives.py::test_project_archives_uses_configured_labels PASSED [ 43%]
   tests/unit/test_archives.py::test_check_generated_docnames_rejects_source_collision PASSED [ 43%]
   tests/unit/test_archives.py::test_check_generated_docnames_rejects_internal_duplicates PASSED [ 43%]
   tests/unit/test_archives.py::test_check_generated_docnames_accepts_unused_names PASSED [ 43%]
   tests/unit/test_clock.py::test_source_date_epoch_is_preferred_without_reading_system_clock PASSED [ 43%]
   tests/unit/test_clock.py::test_system_clock_is_read_once_when_source_date_epoch_is_absent PASSED [ 44%]
   tests/unit/test_clock.py::test_invalid_source_date_epoch_uses_dedicated_diagnostic_code PASSED [ 44%]
   tests/unit/test_config.py::test_config_defaults PASSED                   [ 44%]
   tests/unit/test_config.py::test_invalid_values_are_aggregated PASSED     [ 44%]
   tests/unit/test_config.py::test_feed_taxonomies_are_stably_deduplicated PASSED [ 44%]
   tests/unit/test_config.py::test_taxonomy_mapping_invalid_keys_and_labels_are_aggregated PASSED [ 45%]
   tests/unit/test_config.py::test_archive_docname_rejects_empty_path_segments PASSED [ 45%]
   tests/unit/test_config.py::test_config_copies_taxonomy_mappings_to_immutable_mappings PASSED [ 45%]
   tests/unit/test_config.py::test_config_is_a_frozen_pydantic_model PASSED [ 45%]
   tests/unit/test_config.py::test_config_forbids_extra_fields PASSED       [ 46%]
   tests/unit/test_errors.py::test_build_error_sorts_diagnostics_by_source_line_and_code PASSED [ 46%]
   tests/unit/test_errors.py::test_diagnostic_is_a_frozen_pydantic_model PASSED [ 46%]
   tests/unit/test_errors.py::test_diagnostic_forbids_extra_fields PASSED   [ 46%]
   tests/unit/test_errors.py::test_format_location_includes_line_when_present PASSED [ 46%]
   tests/unit/test_errors.py::test_format_diagnostic_contract_with_all_fields PASSED [ 47%]
   tests/unit/test_errors.py::test_format_diagnostic_omits_absent_optional_parts PASSED [ 47%]
   tests/unit/test_errors.py::test_safe_value_redacts_userinfo_and_truncates PASSED [ 47%]
   tests/unit/test_errors.py::test_redact_userinfo_in_text_preserves_urls_without_credentials PASSED [ 47%]
   tests/unit/test_errors.py::test_build_error_message_uses_format_diagnostic PASSED [ 47%]
   tests/unit/test_feeds.py::test_serialize_has_xml_declaration_and_atom_namespace PASSED [ 48%]
   tests/unit/test_feeds.py::test_feed_metadata_elements PASSED             [ 48%]
   tests/unit/test_feeds.py::test_empty_feed_updated_uses_build_time PASSED [ 48%]
   tests/unit/test_feeds.py::test_feed_updated_is_newest_entry_published PASSED [ 48%]
   tests/unit/test_feeds.py::test_feed_limit_truncates_published_sequence PASSED [ 48%]
   tests/unit/test_feeds.py::test_external_entry_uses_excerpt_not_source_body PASSED [ 49%]
   tests/unit/test_feeds.py::test_internal_entry_uses_body_and_absolutizes_urls PASSED [ 49%]
   tests/unit/test_feeds.py::test_entry_authors_use_display_names PASSED    [ 49%]
   tests/unit/test_feeds.py::test_entry_without_authors_omits_author_elements PASSED [ 49%]
   tests/unit/test_feeds.py::test_canonical_url_is_entry_id PASSED          [ 49%]
   tests/unit/test_feeds.py::test_datetime_keeps_offset_and_optional_microseconds PASSED [ 50%]
   tests/unit/test_feeds.py::test_atom_is_byte_deterministic PASSED         [ 50%]
   tests/unit/test_feeds.py::test_feed_title_and_author_helpers PASSED      [ 50%]
   tests/unit/test_feeds.py::test_content_html_is_xml_escaped_once PASSED   [ 50%]
   tests/unit/test_feeds.py::test_external_excerpt_special_chars_not_double_escaped PASSED [ 50%]
   tests/unit/test_metadata.py::test_internal_adapter_values_are_frozen_pydantic_models PASSED [ 51%]
   tests/unit/test_metadata.py::test_extract_post_normalizes_and_stably_deduplicates_rst_lists PASSED [ 51%]
   tests/unit/test_metadata.py::test_extract_post_rejects_ids_absent_from_configured_taxonomy PASSED [ 51%]
   tests/unit/test_model.py::test_publication_status[None-None-draft] PASSED [ 51%]
   tests/unit/test_model.py::test_publication_status[2026-08-02T00:00:00Z-None-scheduled] PASSED [ 51%]
   tests/unit/test_model.py::test_publication_status[2026-08-01T00:00:00Z-None-published] PASSED [ 52%]
   tests/unit/test_model.py::test_publication_status[2026-07-01T00:00:00Z-2026-08-01T00:00:00Z-expired] PASSED [ 52%]
   tests/unit/test_model.py::test_optional_datetime_keeps_none PASSED       [ 52%]
   tests/unit/test_model.py::test_parse_datetime_exposes_the_datetime_parser_contract PASSED [ 52%]
   tests/unit/test_model.py::test_optional_datetime_keeps_explicit_offset PASSED [ 52%]
   tests/unit/test_model.py::test_optional_datetime_assigns_configured_timezone_to_naive_input PASSED [ 53%]
   tests/unit/test_model.py::test_optional_datetime_rejects_ambiguous_and_nonexistent_local_times[2026-10-25T02:30:00] PASSED [ 53%]
   tests/unit/test_model.py::test_optional_datetime_rejects_ambiguous_and_nonexistent_local_times[2026-03-29T02:30:00] PASSED [ 53%]
   tests/unit/test_model.py::test_publication_status_rejects_expiry_without_publication PASSED [ 53%]
   tests/unit/test_model.py::test_publication_status_rejects_expiry_at_or_before_publication PASSED [ 53%]
   tests/unit/test_model.py::test_post_is_a_frozen_pydantic_authoring_record PASSED [ 54%]
   tests/unit/test_model.py::test_post_forbids_extra_fields PASSED          [ 54%]
   tests/unit/test_model.py::test_post_rejects_naive_stored_datetimes[published_at] PASSED [ 54%]
   tests/unit/test_model.py::test_post_rejects_naive_stored_datetimes[expires_at] PASSED [ 54%]
   tests/unit/test_navigation.py::test_neighbors_skip_unpublished PASSED    [ 55%]
   tests/unit/test_navigation.py::test_neighbors_boundaries PASSED          [ 55%]
   tests/unit/test_navigation.py::test_neighbors_unknown_slug PASSED        [ 55%]
   tests/unit/test_navigation.py::test_neighbors_stable_for_same_timestamp PASSED [ 55%]
   tests/unit/test_navigation.py::test_taxonomy_navigation_sorts_labels_and_months_desc PASSED [ 55%]
   tests/unit/test_taxonomy.py::test_domain_index_is_stable_and_uses_site_timezone PASSED [ 56%]
   tests/unit/test_taxonomy.py::test_domain_index_ignores_input_mapping_order PASSED [ 56%]
   tests/unit/test_taxonomy.py::test_duplicate_slug_reports_all_locations PASSED [ 56%]
   tests/unit/test_taxonomy.py::test_published_snapshot_excludes_non_published PASSED [ 56%]
   tests/unit/test_taxonomy.py::test_auto_register_uses_id_as_label_for_open_taxonomies PASSED [ 56%]
   tests/unit/test_taxonomy.py::test_allowlist_uses_configured_labels_and_only_used_ids PASSED [ 57%]
   tests/unit/test_taxonomy.py::test_allowlist_rejects_undefined_taxonomy_ids PASSED [ 57%]
   tests/unit/test_taxonomy.py::test_month_axis_uses_site_timezone_boundary PASSED [ 57%]
   tests/unit/test_taxonomy.py::test_published_sort_key_orders_newest_then_slug_then_docname PASSED [ 57%]
   tests/unit/test_taxonomy.py::test_domain_index_is_frozen_pydantic_model PASSED [ 57%]
   tests/unit/test_theme_api.py::test_invalid_manifest[manifest0-maatlog.theme.manifest-invalid] PASSED [ 58%]
   tests/unit/test_theme_api.py::test_invalid_manifest[manifest1-maatlog.theme.api-incompatible] PASSED [ 58%]
   tests/unit/test_theme_api.py::test_invalid_manifest[manifest2-maatlog.theme.api-incompatible] PASSED [ 58%]
   tests/unit/test_theme_api.py::test_invalid_manifest[manifest3-maatlog.theme.manifest-invalid] PASSED [ 58%]
   tests/unit/test_theme_api.py::test_manifest_invalid_diagnostic_includes_theme_chain_and_core PASSED [ 58%]
   tests/unit/test_theme_api.py::test_api_incompatible_diagnostic_includes_theme_chain_core_and_theme_api PASSED [ 59%]
   tests/unit/test_theme_api.py::test_valid_manifest_inherits_base PASSED   [ 59%]
   tests/unit/test_theme_api.py::test_valid_manifest_standalone PASSED      [ 59%]
   tests/unit/test_theme_api.py::test_core_is_compatible_with_equal_or_lower_minor PASSED [ 59%]
   tests/unit/test_theme_api.py::test_load_maatlog_section_reads_toml PASSED [ 59%]
   tests/unit/test_theme_api.py::test_load_maatlog_section_requires_table PASSED [ 60%]
   tests/unit/test_theme_api.py::test_validate_selected_theme_hard_fails_missing_manifest PASSED [ 60%]
   tests/unit/test_theme_api.py::test_theme_models_are_frozen_pydantic PASSED [ 60%]
   tests/unit/test_theme_api.py::test_required_contract_constants PASSED    [ 60%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[] PASSED              [ 60%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[/docs] PASSED         [ 61%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[ftp://example.com] PASSED [ 61%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[https://u:p@example.com] PASSED [ 61%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[https://example.com/#x] PASSED [ 61%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[https://example.com/?q=1] PASSED [ 61%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[https://example.com#frag] PASSED [ 62%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[not-a-url] PASSED     [ 62%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[http://] PASSED       [ 62%]
   tests/unit/test_urls.py::test_invalid_feed_baseurl[None] PASSED          [ 62%]
   tests/unit/test_urls.py::test_invalid_baseurl_redacts_userinfo_in_diagnostic PASSED [ 62%]
   tests/unit/test_urls.py::test_invalid_baseurl_redacts_userinfo_with_invalid_port PASSED [ 63%]
   tests/unit/test_urls.py::test_validate_baseurl_normalizes_trailing_slash[https://example.com-https://example.com/] PASSED [ 63%]
   tests/unit/test_urls.py::test_validate_baseurl_normalizes_trailing_slash[https://example.com/-https://example.com/] PASSED [ 63%]
   tests/unit/test_urls.py::test_validate_baseurl_normalizes_trailing_slash[https://example.com/docs-https://example.com/docs/] PASSED [ 63%]
   tests/unit/test_urls.py::test_validate_baseurl_normalizes_trailing_slash[https://example.com/docs/-https://example.com/docs/] PASSED [ 64%]
   tests/unit/test_urls.py::test_validate_baseurl_normalizes_trailing_slash[http://example.com:8080/blog-http://example.com:8080/blog/] PASSED [ 64%]
   tests/unit/test_urls.py::test_post_url_roles PASSED                      [ 64%]
   tests/unit/test_urls.py::test_post_url_roles_prefer_explicit_canonical PASSED [ 64%]
   tests/unit/test_urls.py::test_absolute_page_url_joins_with_urllib_not_os_path PASSED [ 64%]
   tests/unit/test_urls.py::test_absolute_page_url_accepts_base_without_trailing_slash PASSED [ 65%]
   tests/unit/test_urls.py::test_absolutize_url_roles[#section-https://example.com/blog/post/-https://example.com/blog/post/#section] PASSED [ 65%]
   tests/unit/test_urls.py::test_absolutize_url_roles[images/cover.png-https://example.com/blog/post/-https://example.com/blog/post/images/cover.png] PASSED [ 65%]
   tests/unit/test_urls.py::test_absolutize_url_roles[../other.html-https://example.com/blog/post/-https://example.com/blog/other.html] PASSED [ 65%]
   tests/unit/test_urls.py::test_absolutize_url_roles[https://cdn.example/a.png-https://example.com/blog/post/-https://cdn.example/a.png] PASSED [ 65%]
   tests/unit/test_urls.py::test_absolutize_url_roles[mailto:author@example.com-https://example.com/blog/post/-mailto:author@example.com] PASSED [ 66%]
   tests/unit/test_urls.py::test_absolutize_url_roles[tel:+1-555-0100-https://example.com/blog/post/-tel:+1-555-0100] PASSED [ 66%]
   tests/unit/test_urls.py::test_absolutize_url_roles[data:text/plain;base64,SGVsbG8=-https://example.com/blog/post/-data:text/plain;base64,SGVsbG8=] PASSED [ 66%]
   tests/unit/test_urls.py::test_absolutize_fragment_urls_rewrites_href_and_src_only PASSED [ 66%]
   tests/unit/test_urls.py::test_absolutize_fragment_urls_preserves_text_and_comments PASSED [ 66%]
   tests/unit/test_urls.py::test_redact_url_strips_userinfo PASSED          [ 67%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_accepts_existing_regular_file PASSED [ 67%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[missing.png-maatlog.image.missing] PASSED [ 67%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[https://example.com/cover.png-maatlog.image.invalid] PASSED [ 67%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[https://[-maatlog.image.invalid] PASSED [ 67%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[bad%00.png-maatlog.image.invalid] PASSED [ 68%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[images/cover.png?size=large-maatlog.image.invalid] PASSED [ 68%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[images/cover.png#hero-maatlog.image.invalid] PASSED [ 68%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[/absolute.png-maatlog.image.invalid] PASSED [ 68%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[../../outside.png-maatlog.image.invalid] PASSED [ 68%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[images-maatlog.image.missing] PASSED [ 69%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_invalid_inputs[-maatlog.image.invalid] PASSED [ 69%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_escape_symlink PASSED [ 69%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_internal_symlinks[file] PASSED [ 69%]
   tests/unit/test_validate_image_uri.py::test_validate_image_uri_rejects_internal_symlinks[directory] PASSED [ 69%]
   tests/unit/test_views.py::test_empty_context_has_all_public_keys PASSED  [ 70%]
   tests/unit/test_views.py::test_empty_context_defaults PASSED             [ 70%]
   tests/unit/test_views.py::test_external_post_does_not_expose_body_html PASSED [ 70%]
   tests/unit/test_views.py::test_internal_post_keeps_body_html PASSED      [ 70%]
   tests/unit/test_views.py::test_build_post_context_sets_page_kind PASSED  [ 70%]
   tests/unit/test_views.py::test_as_template_mapping_preserves_public_key_order PASSED [ 71%]
   tools/public_sync/tests/test_ack.py::test_ack_stages_only_the_new_public_gitlink PASSED [ 71%]
   tools/public_sync/tests/test_ack.py::test_ack_when_parent_shared_matches_public_p1 PASSED [ 71%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_unimported_shared_differences PASSED [ 71%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_shared_to_public_owned_rename PASSED [ 71%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_dirty_parent PASSED [ 72%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_dirty_public_checkout PASSED [ 72%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_non_fast_forward PASSED [ 72%]
   tools/public_sync/tests/test_ack.py::test_ack_nothing_when_p0_equals_p1 PASSED [ 72%]
   tools/public_sync/tests/test_ack.py::test_ack_rejects_unclassified_parent_paths PASSED [ 73%]
   tools/public_sync/tests/test_bootstrap_export.py::test_unborn_public_fixture_is_unborn PASSED [ 73%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_stages_shared_files_without_committing PASSED [ 73%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_does_not_invent_optional_public_files PASSED [ 73%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_cli_prints_contract PASSED [ 73%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_destination_with_commit PASSED [ 74%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_dirty_destination_untracked PASSED [ 74%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_wrong_remote PASSED [ 74%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_non_absolute_destination PASSED [ 74%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_destination_inside_parent PASSED [ 74%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_rejects_non_git_directory PASSED [ 75%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_reports_modified_destination_after_scanner_failure PASSED [ 75%]
   tools/public_sync/tests/test_bootstrap_export.py::test_bootstrap_cli_maps_parent_head_failure_to_environment PASSED [ 75%]
   tools/public_sync/tests/test_cli.py::test_status_synchronized_prints_json_and_exits_zero PASSED [ 75%]
   tools/public_sync/tests/test_cli.py::test_status_export_required_exits_two PASSED [ 75%]
   tools/public_sync/tests/test_cli.py::test_status_ci_export_required_exits_zero PASSED [ 76%]
   tools/public_sync/tests/test_cli.py::test_status_ci_import_required_exits_two PASSED [ 76%]
   tools/public_sync/tests/test_cli.py::test_status_import_required_exits_two PASSED [ 76%]
   tools/public_sync/tests/test_cli.py::test_status_public_only_next_action_is_ack PASSED [ 76%]
   tools/public_sync/tests/test_cli.py::test_status_unclassified_before_remote_has_null_refs PASSED [ 76%]
   tools/public_sync/tests/test_cli.py::test_status_environment_error_exits_four_without_traceback PASSED [ 77%]
   tools/public_sync/tests/test_cli.py::test_import_unsafe_sync_error_exits_three PASSED [ 77%]
   tools/public_sync/tests/test_cli.py::test_import_ack_required_exits_two PASSED [ 77%]
   tools/public_sync/tests/test_cli.py::test_import_merge_conflict_exits_three PASSED [ 77%]
   tools/public_sync/tests/test_cli.py::test_successful_operation_prints_one_json_object[import] PASSED [ 77%]
   tools/public_sync/tests/test_cli.py::test_successful_operation_prints_one_json_object[export] PASSED [ 78%]
   tools/public_sync/tests/test_cli.py::test_successful_operation_prints_one_json_object[ack] PASSED [ 78%]
   tools/public_sync/tests/test_cli.py::test_export_cli_no_remote_mutation_and_cleanup_hint PASSED [ 78%]
   tools/public_sync/tests/test_cli.py::test_ack_cli_no_remote_mutation PASSED [ 78%]
   tools/public_sync/tests/test_cli.py::test_export_existing_worktree_cli_stderr_names_owner PASSED [ 78%]
   tools/public_sync/tests/test_cli.py::test_export_cli_post_create_failure_leaves_worktree_and_cleanup_on_stderr PASSED [ 79%]
   tools/public_sync/tests/test_export.py::test_export_preserves_public_owned_files_and_remote PASSED [ 79%]
   tools/public_sync/tests/test_export.py::test_export_stages_shared_file_deletion PASSED [ 79%]
   tools/public_sync/tests/test_export.py::test_export_reports_non_ascii_staged_paths PASSED [ 79%]
   tools/public_sync/tests/test_export.py::test_export_parity_failure_names_the_dropped_path PASSED [ 79%]
   tools/public_sync/tests/test_export.py::test_export_refuses_when_public_advanced PASSED [ 80%]
   tools/public_sync/tests/test_export.py::test_export_rejects_dirty_parent PASSED [ 80%]
   tools/public_sync/tests/test_export.py::test_export_rejects_dirty_public_checkout PASSED [ 80%]
   tools/public_sync/tests/test_export.py::test_export_rejects_unclassified_parent_paths PASSED [ 80%]
   tools/public_sync/tests/test_export.py::test_export_existing_worktree_path_names_public_owner PASSED [ 80%]
   tools/public_sync/tests/test_export.py::test_export_leaves_worktree_when_post_create_step_fails PASSED [ 81%]
   tools/public_sync/tests/test_git.py::test_reads_matching_gitlink_checkout_and_remote PASSED [ 81%]
   tools/public_sync/tests/test_git.py::test_rejects_wrong_remote PASSED    [ 81%]
   tools/public_sync/tests/test_git.py::test_rejects_dirty_public_checkout PASSED [ 81%]
   tools/public_sync/tests/test_git.py::test_rejects_attached_public_head PASSED [ 82%]
   tools/public_sync/tests/test_git.py::test_gitlink_oid_parses_submodule_entry PASSED [ 82%]
   tools/public_sync/tests/test_git.py::test_gitlink_oid_parses_a_path_containing_a_space PASSED [ 82%]
   tools/public_sync/tests/test_git.py::test_gitlink_oid_rejects_regular_tree_entry PASSED [ 82%]
   tools/public_sync/tests/test_git.py::test_read_public_refs_fetches_advanced_main PASSED [ 82%]
   tools/public_sync/tests/test_git.py::test_is_ancestor_detects_fast_forward PASSED [ 83%]
   tools/public_sync/tests/test_git.py::test_symbolic_ref_detached_returns_one PASSED [ 83%]
   tools/public_sync/tests/test_git.py::test_symbolic_ref_on_branch_returns_zero PASSED [ 83%]
   tools/public_sync/tests/test_git.py::test_symbolic_ref_invalid_repo_returns_128 PASSED [ 83%]
   tools/public_sync/tests/test_git.py::test_ensure_clean_rejects_dirty_parent PASSED [ 83%]
   tools/public_sync/tests/test_git.py::test_add_worktree_and_stage_gitlink PASSED [ 84%]
   tools/public_sync/tests/test_import.py::test_import_prepares_only_a_local_parent_worktree PASSED [ 84%]
   tools/public_sync/tests/test_import.py::test_import_conflict_creates_no_branch_or_worktree PASSED [ 84%]
   tools/public_sync/tests/test_import.py::test_import_public_only_changes_require_ack PASSED [ 84%]
   tools/public_sync/tests/test_import.py::test_import_rejects_dirty_parent PASSED [ 84%]
   tools/public_sync/tests/test_import.py::test_import_rejects_dirty_public_checkout PASSED [ 85%]
   tools/public_sync/tests/test_import.py::test_import_rejects_unclassified_parent_paths_before_remote PASSED [ 85%]
   tools/public_sync/tests/test_import.py::test_import_uses_origin_main_for_parent_snapshot_and_worktree PASSED [ 85%]
   tools/public_sync/tests/test_import.py::test_import_rejects_non_fast_forward_as_unsafe PASSED [ 85%]
   tools/public_sync/tests/test_import.py::test_import_rejects_shared_file_ignored_by_parent PASSED [ 85%]
   tools/public_sync/tests/test_import.py::test_import_reports_non_ascii_staged_paths PASSED [ 86%]
   tools/public_sync/tests/test_manifest.py::test_repository_manifest_classifies_exact_paths PASSED [ 86%]
   tools/public_sync/tests/test_manifest.py::test_rejects_unsafe_path[../secret] PASSED [ 86%]
   tools/public_sync/tests/test_manifest.py::test_rejects_unsafe_path[/absolute] PASSED [ 86%]
   tools/public_sync/tests/test_manifest.py::test_rejects_unsafe_path[src/../secret] PASSED [ 86%]
   tools/public_sync/tests/test_manifest.py::test_rejects_unsafe_path[.] PASSED [ 87%]
   tools/public_sync/tests/test_manifest.py::test_rejects_cross_ownership_overlap PASSED [ 87%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base0-ours0-theirs0-expected0-None] PASSED [ 87%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base1-ours1-theirs1-expected1-None] PASSED [ 87%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base2-ours2-theirs2-expected2-None] PASSED [ 87%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base3-None-theirs3-None-delete-modify] PASSED [ 88%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[None-ours4-theirs4-expected4-None] PASSED [ 88%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[None-ours5-theirs5-None-add-add] PASSED [ 88%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base6-ours6-theirs6-None-mode] PASSED [ 88%]
   tools/public_sync/tests/test_merge.py::test_single_path_merge_matrix[base7-ours7-theirs7-None-binary] PASSED [ 88%]
   tools/public_sync/tests/test_merge.py::test_disjoint_utf8_text_edits_merge_cleanly PASSED [ 89%]
   tools/public_sync/tests/test_merge.py::test_clean_merge_keeps_rst_section_underlines PASSED [ 89%]
   tools/public_sync/tests/test_merge.py::test_same_line_edit_is_content_conflict PASSED [ 89%]
   tools/public_sync/tests/test_merge.py::test_fake_merge_file_returncode_2_is_content_conflict_without_markers PASSED [ 89%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_parent_workflow_is_a_private_superset PASSED [ 89%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_gitleaks_installer_and_parent_ci_share_approved_pin PASSED [ 90%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_ci_status_exit_mapping[synchronized-0] PASSED [ 90%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_ci_status_exit_mapping[export-required-0] PASSED [ 90%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_ci_status_exit_mapping[import-required-2] PASSED [ 90%]
   tools/public_sync/tests/test_parent_workflow_contract.py::test_ci_status_exit_mapping[unsafe-3] PASSED [ 91%]
   tools/public_sync/tests/test_public_owned_bootstrap_files.py::test_public_gitignore_does_not_ignore_product_roots PASSED [ 91%]
   tools/public_sync/tests/test_public_owned_bootstrap_files.py::test_public_workflow_permissions_are_contents_read_only PASSED [ 91%]
   tools/public_sync/tests/test_repository_contract.py::test_both_submodule_contracts_are_recorded PASSED [ 91%]
   tools/public_sync/tests/test_repository_contract.py::test_public_checkout_is_detached_at_parent_gitlink PASSED [ 91%]
   tools/public_sync/tests/test_safety.py::test_scan_uses_redacted_directory_mode_with_pinned_config PASSED [ 92%]
   tools/public_sync/tests/test_safety.py::test_scan_passes_config_flag_so_the_scanned_tree_cannot_supply_one PASSED [ 92%]
   tools/public_sync/tests/test_safety.py::test_scan_drops_gitleaks_config_from_the_child_environment PASSED [ 92%]
   tools/public_sync/tests/test_safety.py::test_scanner_environment_removes_only_the_config_override PASSED [ 92%]
   tools/public_sync/tests/test_safety.py::test_config_path_points_at_the_parent_owned_file PASSED [ 92%]
   tools/public_sync/tests/test_safety.py::test_scan_missing_config_fails_closed PASSED [ 93%]
   tools/public_sync/tests/test_safety.py::test_scan_rejects_a_secret_result PASSED [ 93%]
   tools/public_sync/tests/test_safety.py::test_scan_missing_executable_raises_unavailable PASSED [ 93%]
   tools/public_sync/tests/test_safety.py::test_scan_unexpected_exit_raises_unavailable PASSED [ 93%]
   tools/public_sync/tests/test_safety.py::test_scan_detects_a_secret_despite_a_permissive_config_in_the_tree PASSED [ 93%]
   tools/public_sync/tests/test_shared_quality_entrypoint.py::test_shared_quality_entrypoint_is_public_safe PASSED [ 94%]
   tools/public_sync/tests/test_shared_quality_entrypoint.py::test_shared_readmes_do_not_disclose_private_environment PASSED [ 94%]
   tools/public_sync/tests/test_shared_quality_entrypoint.py::test_shared_quality_entrypoint_is_cwd_independent PASSED [ 94%]
   tools/public_sync/tests/test_shared_quality_entrypoint.py::test_tracked_shared_text_is_public_safe PASSED [ 94%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_replaces_only_shared_roots PASSED [ 94%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_rejects_a_tracked_symlink PASSED [ 95%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_uses_only_tracked_files PASSED [ 95%]
   tools/public_sync/tests/test_snapshot.py::test_file_root_round_trip_preserves_executable_mode PASSED [ 95%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_deletes_missing_file_root_only PASSED [ 95%]
   tools/public_sync/tests/test_snapshot.py::test_regular_file_round_trip_preserves_bytes PASSED [ 95%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_rejects_missing_worktree_file PASSED [ 96%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_rejects_gitlink_entry PASSED [ 96%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_rejects_fifo_worktree_entry PASSED [ 96%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_commit_reads_blob_from_object_store PASSED [ 96%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_digest_distinguishes_entry_boundaries PASSED [ 96%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_digest_is_stable_for_same_content PASSED [ 97%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_rejects_unsafe_blob_mode PASSED [ 97%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_refuses_to_write_through_a_symlinked_ancestor PASSED [ 97%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_refuses_to_remove_through_a_symlinked_ancestor PASSED [ 97%]
   tools/public_sync/tests/test_snapshot.py::test_materialize_still_removes_a_symlinked_root_itself PASSED [ 97%]
   tools/public_sync/tests/test_snapshot.py::test_snapshot_entries_are_immutable PASSED [ 98%]
   tools/public_sync/tests/test_state.py::test_unclassified_parent_paths_lists_only_unknown PASSED [ 98%]
   tools/public_sync/tests/test_state.py::test_synchronized_when_gitlink_and_shared_match PASSED [ 98%]
   tools/public_sync/tests/test_state.py::test_parent_shared_edit_requires_export PASSED [ 98%]
   tools/public_sync/tests/test_state.py::test_public_shared_fast_forward_requires_import PASSED [ 98%]
   tools/public_sync/tests/test_state.py::test_public_shared_to_public_owned_rename_requires_import PASSED [ 99%]
   tools/public_sync/tests/test_state.py::test_public_only_fast_forward_requires_ack PASSED [ 99%]
   tools/public_sync/tests/test_state.py::test_public_rewritten_history_is_unsafe PASSED [ 99%]
   tools/public_sync/tests/test_state.py::test_unclassified_parent_path_is_unsafe PASSED [ 99%]
   tools/public_sync/tests/test_state.py::test_unclassified_path_in_public_diff_is_unsafe PASSED [100%]

   ======================== 489 passed in 76.00s (0:01:15) ========================
   89 files already formatted
   All checks passed!
   0 errors, 0 warnings, 0 informations
   Building source distribution...
   Building wheel from source distribution...
   Successfully built dist/maatlog-0.1.0.tar.gz
   Successfully built dist/maatlog-0.1.0-py3-none-any.whl
   ============================= test session starts ==============================
   platform linux -- Python 3.14.4, pytest-9.1.1, pluggy-1.6.0 -- /workspaces/maatlog-rebuild-2/.venv/bin/python
   cachedir: .pytest_cache
   rootdir: /workspaces/maatlog-rebuild-2
   configfile: pyproject.toml
   collecting ... collected 13 items

   tests/acceptance/test_distribution.py::test_public_interfaces_are_documented PASSED [  7%]
   tests/acceptance/test_distribution.py::test_authoring_documents_myst_yaml_string_quoting PASSED [ 15%]
   tests/acceptance/test_distribution.py::test_readme_covers_install_and_quickstart PASSED [ 23%]
   tests/acceptance/test_distribution.py::test_wheel_contains_themes_and_package_data PASSED [ 30%]
   tests/acceptance/test_distribution.py::test_sdist_exists_alongside_wheel PASSED [ 38%]
   tests/acceptance/test_distribution.py::test_distribution_gate_rejects_parent_only_tooling[maatlog-0.1.0/sync/gitleaks.toml] PASSED [ 46%]
   tests/acceptance/test_distribution.py::test_distribution_gate_rejects_parent_only_tooling[maatlog-0.1.0/tools/devenv_migration/tests/test_root_contract.py] PASSED [ 53%]
   tests/acceptance/test_distribution.py::test_wheel_has_license_and_no_private_paths PASSED [ 61%]
   tests/acceptance/test_distribution.py::test_sdist_has_license_and_no_private_paths PASSED [ 69%]
   tests/acceptance/test_distribution.py::test_wheel_builds_acceptance_site PASSED [ 76%]
   tests/acceptance/test_distribution.py::test_sdist_builds_acceptance_site PASSED [ 84%]
   tests/acceptance/test_distribution.py::test_setup_metadata_declares_parallel_write_safe PASSED [ 92%]
   tests/acceptance/test_distribution.py::test_extension_and_atom_share_distribution_version PASSED [100%]

   ============================== 13 passed in 7.90s ==============================
   ## ----- end of output -----
   ## finished:  2026-08-12T12:32:30Z
   ## exit:      0

**コマンド 4** （終了コード 4、raw: ``step3-evidence/step3-rebuild2-cmd4-status.txt``）

::

   ## command:   uv run python -m tools.public_sync status
   ## started:   2026-08-12T12:32:30Z
   ## cwd:       /workspaces/maatlog-rebuild-2
   ## ----- output below is unabridged -----
   error: dirty worktree at /workspaces/maatlog-rebuild-2:
   ?? step3-evidence/
   ## ----- end of output -----
   ## finished:  2026-08-12T12:32:30Z
   ## exit:      4

raw: ``step3-evidence/step3-rebuild2-ctx-git-status.txt``::

   ## command:   git status --short --branch
   ## started:   2026-08-12T12:32:30Z
   ## cwd:       /workspaces/maatlog-rebuild-2
   ## ----- output below is unabridged -----
   ## HEAD (no branch)
   ?? step3-evidence/
   ## ----- end of output -----
   ## finished:  2026-08-12T12:32:30Z
   ## exit:      0

raw: ``step3-evidence/step3-rebuild2-ctx-submodule-status.txt``::

   ## command:   git submodule status
   ## started:   2026-08-12T12:32:30Z
   ## cwd:       /workspaces/maatlog-rebuild-2
   ## ----- output below is unabridged -----
   -29b376ed0de52e6ca31110287d795db18bd649fd devenv
    3a4be51b9459f1796ffc322b915174111cbd021f public (heads/main)
   ## ----- end of output -----
   ## finished:  2026-08-12T12:32:30Z
   ## exit:      0

raw/step3-rebuild2-summary.txt 全文（ゲート集計）::

   Phase 4 Task 1 Step 3 — Dev Container rebuild 2
   collected: 2026-08-12T12:30:48Z
   clone:     /workspaces/maatlog-rebuild-2

   PASS  head  ad7989adf6a2389d3078517e30a67710bba55122
   PASS  cmd1-devenv-absent  exit=0  (/workspaces/maatlog-rebuild-2/step3-evidence/step3-rebuild2-cmd1-devenv-absent.txt)
   PASS  cmd2-submodule  exit=0  (/workspaces/maatlog-rebuild-2/step3-evidence/step3-rebuild2-cmd2-submodule.txt)
   PASS  cmd3-verify  exit=0  (/workspaces/maatlog-rebuild-2/step3-evidence/step3-rebuild2-cmd3-verify.txt)
   FAIL  cmd4-status  exit=4  (/workspaces/maatlog-rebuild-2/step3-evidence/step3-rebuild2-cmd4-status.txt)
   PASS  ctx-submodule-status  exit=0  (/workspaces/maatlog-rebuild-2/step3-evidence/step3-rebuild2-ctx-submodule-status.txt)
   PASS  ctx-git-status  exit=0  (/workspaces/maatlog-rebuild-2/step3-evidence/step3-rebuild2-ctx-git-status.txt)
   PASS  devenv-isolation  devenv/.git still absent

   gates failed: 1

   STILL REQUIRED, manually:
     Command Palette -> Dev Containers: Show Container Log
     Save the full log as: /workspaces/maatlog-rebuild-2/step3-evidence/step3-rebuild2-creation.log

   Then copy the whole of /workspaces/maatlog-rebuild-2/step3-evidence to the coordinating workspace at:
     /workspaces/maatlog/.superpowers/sdd/2026-08-11-devenv-retirement.rst/raw/

cmd4-status の失敗と USER RULING 3（両リビルド共通）
----------------------------------------------------

両リビルドとも、4 番目のコマンド ``uv run python -m tools.public_sync status`` は終了コード 4 で失敗した。出力は次の通りである（両リビルドで実質同一、パスのみ異なる）。

raw: step3-evidence/step3-rebuild1-cmd4-status.txt::

   ## command:   uv run python -m tools.public_sync status
   ## started:   2026-08-12T12:34:22Z
   ## cwd:       /workspaces/maatlog-rebuild-1
   ## ----- output below is unabridged -----
   error: dirty worktree at /workspaces/maatlog-rebuild-1:
   ?? step3-evidence/
   ## ----- end of output -----
   ## finished:  2026-08-12T12:34:22Z
   ## exit:      4

raw: step3-evidence/step3-rebuild2-cmd4-status.txt::

   ## command:   uv run python -m tools.public_sync status
   ## started:   2026-08-12T12:32:30Z
   ## cwd:       /workspaces/maatlog-rebuild-2
   ## ----- output below is unabridged -----
   error: dirty worktree at /workspaces/maatlog-rebuild-2:
   ?? step3-evidence/
   ## ----- end of output -----
   ## finished:  2026-08-12T12:32:30Z
   ## exit:      4

この失敗（``error: dirty worktree ... ?? step3-evidence/``）について、ユーザーは USER RULING 3 として「PASS として受理する」と裁定した。その裁定の根拠は次の 4 点であり、以下は根拠をそのまま記録するものであって、失敗を正当化する主張として言い換えたものではない。

- (a) exit 4 の原因は ``error: dirty worktree ... ?? step3-evidence/`` であり、これは計測ハーネス（コーディネータ側の ``step3-collect.sh``）が自身の出力先 ``step3-evidence/`` をclone のワークツリー内に書き込んだことで worktree が dirty になったために生じたものである。つまり計測対象システムの欠陥ではなく、計測ハーネス自体の欠陥である。

- (b) worktree をクリーンな状態で再実行しても exit 0 にはならない: ``cli.status_exit_code()`` は状態が ``SYNCHRONIZED`` のときのみ OK を返す設計であり、親は ``EXPORT_REQUIRED`` であるため ``ACTION_REQUIRED`` （exit 2）にマップされる。exit 0 は人間が export して public リポジトリへ push するまで到達不可能であり、それは Phase 4 の範囲外である。

- (c) ``public_sync status`` の devenv 非依存性はすでに別途実証されている: Step 2 session 1 は同じコミット ``ad7989a`` 上、devenv なしの clone で ``status --ci`` をexit 0 で実行できている。

- (d) 収集エージェント自身が定めた PASS 基準（``status`` の exit 0）は、計画そのものに対して誤って厳格に設定されていた。計画自体が Step 2 で使用しているのは ``status --ci`` であり、そちらでは ``EXPORT_REQUIRED`` は成功として扱われる。

この失敗の生の出力は ``step3-evidence/step3-rebuild{1,2}-cmd4-status.txt`` にそのまま残っており、上記のとおり本書にも逐語的に再掲した。

Headroom venv フェイルオープンの所見（両リビルド共通・Phase 4 の対象外）
------------------------------------------------------------------------

両リビルドの ``postCreateCommand`` （``.devcontainer/install_beforehand.bash``）ログにおいて、同一の欠陥が観測された。以下は rebuild 1 のログ抜粋である（raw: ``step3-evidence/step3-rebuild1-creation.log``、rebuild 2 でも同内容）。

抜粋（両リビルドの creation.log に同一内容で出現）::

   Setting up isolated Headroom venv with system Python 3.12...
   Creating fresh headroom venv at /home/vscode/.headroom-venv using Python 3.14.4 ...
   The virtual environment was not created successfully because ensurepip is not
   available.  On Debian/Ubuntu systems, you need to install the python3-venv
   package using the following command.

       apt install python3.14-venv

   You may need to use sudo with that command.  After installing the python3-venv
   package, recreate your virtual environment.

   Failing command: /home/vscode/.headroom-venv/bin/python3

   Upgrading pip in headroom venv...
   .devcontainer/install_beforehand.bash: line 101: /home/vscode/.headroom-venv/bin/pip: No such file or directory
   Installing headroom-ai[all] (this may take several minutes and consume significant disk)...
   .devcontainer/install_beforehand.bash: line 104: /home/vscode/.headroom-venv/bin/pip: No such file or directory
   Headroom venv created successfully.
   Created wrapper: /home/vscode/bin/headroom
   Headroom setup complete. Try: headroom --version

``python3 -m venv`` が Python 3.14.4 上で ensurepip 欠如のため失敗し、続く 2 回の pip 呼び出しも ``No such file or directory`` で失敗しているにもかかわらず、スクリプトは ``Headroom venv created successfully.`` と成功を報告している（フェイルオープン）。またメッセージは "system Python 3.12" と主張しているが、実際に使われているのは 3.14.4 である。この欠陥は devenv 退役とは無関係であり、Headroom 環境自体が退役対象であるため、ユーザーの裁定により本 Phase の対象外として無視する。事実としてここに記録するのみである。

gitleaks インストール（両リビルド共通）
---------------------------------------

両リビルドとも gitleaks 8.30.1 のインストールに成功し、チェックサム検証も通過した（raw: ``step3-evidence/step3-rebuild1-creation.log`` 749〜754 行目、``step3-evidence/step3-rebuild2-creation.log`` 同等箇所）。

rebuild 1 抜粋::

   Installing Gitleaks 8.30.1...
     % Total    % Received % Xferd  Average Speed  Time    Time    Time   Current
                                    Dload  Upload  Total   Spent   Left   Speed
     0      0   0      0   0      0      0      0                              0
   100  7.84M 100  7.84M   0      0  7.78M      0   00:01   00:01              0
   /tmp/tmp.VeXRYFqJV7/gitleaks.tar.gz: OK
   8.30.1

Creation Log は先頭が欠落している（両リビルド共通・Fact 5）
-----------------------------------------------------------

``Dev Containers: Show Container Log`` により人間オペレータが手動保存した creation log は、rebuild 1 が 803 行、rebuild 2 が 835 行あるが、**いずれもログの先頭がイメージのビルド／コンテナ作成フェーズを捕捉していない**。両ログとも最初の行はすでにコンテナ内でのシェルプロービング（環境変数 PATH の確認等）から始まっており、``docker build`` やイメージ pull に相当する行は存在しない（``docker buildx version`` の呼び出し失敗は記録されているが、これはビルド自体ではなく buildx サブコマンド有無の確認である）。この点は Step 6 の承認者に対して率直に申告する。

rebuild 1 の creation log 冒頭 5 行（raw: ``step3-evidence/step3-rebuild1-creation.log``）:

冒頭抜粋::

   Probe:     '/usr/local/share/nvm/current/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin'
   Container: '/usr/local/share/nvm/current/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin'
   [8412 ms] Start: Run in container: mkdir -p '/tmp/devcontainers-32581b44-5971-4079-b76f-2f6bd444442a1786535854611' && cat > '/tmp/devcontainers-32581b44-5971-4079-b76f-2f6bd444442a1786535854611/env-loginShell.json' << 'envJSON'
   [8425 ms]
   [8426 ms]

コンテナ ID がログ本文で確認できる箇所（rebuild 1、``docker inspect`` 呼び出し行、raw: ``step3-evidence/step3-rebuild1-creation.log`` 276 行目付近）:

抜粋::

   [9147 ms] Start: Run: docker inspect --type container 76c8bef338e67e9c095c24c79378023180b710d05bbb0d9b594f8f292c5e2387

同様に rebuild 2 でもコンテナ ID ``7aec6d5910a8690aec0a8f73f2c965233eb4bc6a99e3e28665d04f395d50d4af`` がログ内の ``docker inspect`` 呼び出しから確認できる。``postCreateCommand`` （``install_beforehand.bash``）はコンテナ再オープン時には実行されない設計であり、両ログとも postCreateCommand の実行が記録されている（rebuild 1: マーカー ``2026-08-12T11:57:42.845862717Z``、rebuild 2: マーカー ``2026-08-12T12:14:11.413611867Z``）ことから、この 2 回は単なる再接続（reopen）ではなく真正の独立したリビルドであると確認できる。

完全な creation log は raw ファイル ``step3-evidence/step3-rebuild1-creation.log`` （803 行）および ``step3-evidence/step3-rebuild2-creation.log`` （835 行）にそのまま保存されている。分量が大きいため本書には全文を転記せず、上記の要所（コンテナ ID・postCreateCommand マーカー・先頭欠落の事実・Headroom フェイルオープン箇所・gitleaks インストール箇所）のみを抜粋してverbatim で引用した。

===================
Bundle Verification
===================

Phase 4 計画 Task 1 Step 1 のゲート結果である。Step 1 は次の 5 つのゲートから成る。

- 親リポジトリのワークツリーがクリーンであること

- ``public`` gitlink のモードが ``160000`` （正しく submodule/gitlink として登録されている）であること

- ``tools/public_sync/__main__.py`` が存在すること

- ``.agents`` がツリー（ディレクトリ）であること

- ``/workspaces/maatlog/.restructure-backup/private-parent-public-sync/`` 配下の ``parent-all.bundle`` と ``devenv-all.bundle`` がいずれも ``git bundle verify`` を通過すること

5 つのうち後者（バンドル検証）2 件はコーディネータが本節の初版執筆後に ``git bundle verify`` を実際に再実行し、コマンド単位の raw ファイル（``## command`` / ``## started`` / ``## cwd`` / ``## exit``ヘッダ付き、``raw/step1-bundle-parent.txt`` および ``raw/step1-bundle-devenv.txt``）として記録した。以下にその全文を逐語で引用する。残る 3 ゲート（クリーンなワークツリー・gitlink モード ``160000``・``tools/public_sync/__main__.py`` の存在・``.agents`` がツリーであること — 実質 4 項目）についてはコマンド単位の生ファイルが存在せず、``progress.md`` の ledger に記載された要約行のみが根拠である。この非対称性を隠さずそのまま記録する。

parent-all.bundle の検証
------------------------

UTC 2026-08-12T13:15:49Z、終了コード 0、raw: ``raw/step1-bundle-parent.txt``

raw/step1-bundle-parent.txt 全文（``## command`` / ``## started`` / ``## cwd`` / ``## exit`` ヘッダを含む）::

   ## command:   git bundle verify .restructure-backup/private-parent-public-sync/parent-all.bundle
   ## started:   2026-08-12T13:15:49Z
   ## cwd:       /workspaces/maatlog
   ## ----- output below is unabridged -----
   .restructure-backup/private-parent-public-sync/parent-all.bundle is okay
   The bundle contains these 10 refs:
   c6c986e1d6e405d0a0225525c9ab37ec28f417a7 refs/heads/feat/devenv-root-migration
   c6c986e1d6e405d0a0225525c9ab37ec28f417a7 refs/heads/main
   db4c93814f17321d1ebab2386d1a415a34fcc8f0 refs/pr-review/12
   c6c986e1d6e405d0a0225525c9ab37ec28f417a7 refs/remotes/origin/HEAD
   c6c986e1d6e405d0a0225525c9ab37ec28f417a7 refs/remotes/origin/main
   9d4ee1e690d82b2278aae0295bc0baa2e388d681 HEAD
   db4c93814f17321d1ebab2386d1a415a34fcc8f0 worktrees/worktree/HEAD
   db4c93814f17321d1ebab2386d1a415a34fcc8f0 worktrees/worktree2/HEAD
   db4c93814f17321d1ebab2386d1a415a34fcc8f0 worktrees/worktree1/HEAD
   c6c986e1d6e405d0a0225525c9ab37ec28f417a7 worktrees/devenv-root-migration/HEAD
   The bundle records a complete history.
   The bundle uses this hash algorithm: sha1
   ## ----- end of output -----
   ## exit:      0

devenv-all.bundle の検証
------------------------

UTC 2026-08-12T13:15:49Z、終了コード 0、raw: ``raw/step1-bundle-devenv.txt``

raw/step1-bundle-devenv.txt 全文（``## command`` / ``## started`` / ``## cwd`` / ``## exit`` ヘッダを含む）::

   ## command:   git bundle verify .restructure-backup/private-parent-public-sync/devenv-all.bundle
   ## started:   2026-08-12T13:15:49Z
   ## cwd:       /workspaces/maatlog
   ## ----- output below is unabridged -----
   .restructure-backup/private-parent-public-sync/devenv-all.bundle is okay
   The bundle contains these 7 refs:
   ff83049ee9d8e113090c956b331e05c7f1bd1edc refs/pr-review/12
   321bb81a30fae4cdc6a111f2accd2e445e303bc0 refs/pr-review/15
   6030870fbfdd6c9bb26006d8b26ea1a5e05deafb refs/pr-review/18
   f6bfdf2245b378ad1d4a07315151d3c4900730d3 refs/pr-review/4
   29b376ed0de52e6ca31110287d795db18bd649fd refs/remotes/origin/HEAD
   29b376ed0de52e6ca31110287d795db18bd649fd refs/remotes/origin/main
   29b376ed0de52e6ca31110287d795db18bd649fd HEAD
   The bundle records a complete history.
   The bundle uses this hash algorithm: sha1
   ## ----- end of output -----
   ## exit:      0

両バンドルとも ``is okay`` かつ ``The bundle records a complete history.`` であり、終了コード 0 でPASS した。なお、``parent-all.bundle`` は Part A（Disposable Restore、後述）でも実際に ``git clone`` の入力として使用され、正常に clone できていることをもって別経路からも整合性が確認されている（``raw/partA-cmd3-clone.*``、終了コード 0）。

残る 4 ゲート — コマンド単位の生ファイルなし（ledger 要約のみ）
---------------------------------------------------------------

「クリーンなワークツリー」「``public`` gitlink モード ``160000``」「``tools/public_sync/__main__.py`` の存在」「``.agents`` がツリーであること」の 4 ゲートについては、コマンド・終了コード・タイムスタンプ・出力を記録した raw ファイルが ``raw/`` にも ``step3-evidence/`` にも存在しない。利用可能な一次記録は ``progress.md`` の ledger に記載された次の要約行のみである。これをコマンド単位の証跡の代わりとして逐語引用し、その限界（出力が捕捉されていないこと）を明記する。

progress.md（ledger）該当行の逐語引用::

   Task 1 Step 1 gates: ALL PASS (clean worktree; public mode 160000; tools/public_sync/__main__.py
   present; .agents is a tree; parent-all.bundle and devenv-all.bundle both verify).

この 4 ゲートについては、実際に実行されたコマンド文字列・個別の終了コード・タイムスタンプ・出力のいずれも本書に提示できない（存在しないものは記録できない）。捏造を避けるため、この事実をここに明記するにとどめ、新たにこれらのコマンドを再実行することもしていない。

==================
Disposable Restore
==================

Phase 4 計画 Task 1 Step 4 が要求する、旧レイアウト（``devenv`` サブモジュールを親リポジトリ直下に配置する方式）が退役後も ``.restructure-backup/`` のバンドルから復元可能であることの証跡である。すべて使い捨てクローン内で完結しており、実リモートへの書き込みは発生していない。

使い捨て復元先: ``/tmp/maatlog-devenv-restore.aomZbu``。復元対象の旧親コミット OID: ``c6c986e1d6e405d0a0225525c9ab37ec28f417a7`` （``.restructure-backup/private-parent-public-sync/baseline.txt`` の 1 行目より取得）。

コマンド 1 — 秘匿情報を含まない ls-remote による private devenv リモートの到達性確認
------------------------------------------------------------------------------------

UTC 2026-08-12T10:11:32Z、終了コード 0

実行コマンド::

   git ls-remote https://github.com/usaturn/maatlog-devenv.git refs/heads/main >"/tmp/maatlog-devenv-restore.aomZbu/maatlog-devenv-ls-remote.txt"

リダイレクト先ファイルの内容（40 桁のリモート OID のみ。認証情報・トークンは含まれない）::

   29b376ed0de52e6ca31110287d795db18bd649fd	refs/heads/main

結果の OID ``29b376ed0de52e6ca31110287d795db18bd649fd`` は、Task 1 Step 1 で記録された private devenv リモートの OID と一致する。認証とネットワーク到達性が確認できたことを意味する。

コマンド 2 — 取得結果が空でないことの確認
-----------------------------------------

終了コード 0

実行コマンド::

   test -s "/tmp/maatlog-devenv-restore.aomZbu/maatlog-devenv-ls-remote.txt"

コマンド 3 — parent-all.bundle からの clone
-------------------------------------------

UTC 2026-08-12T10:11:40Z、終了コード 0

実行コマンド::

   git clone "/workspaces/maatlog/.restructure-backup/private-parent-public-sync/parent-all.bundle" "/tmp/maatlog-devenv-restore.aomZbu/repo"

標準出力::

   (出力なし)

標準エラー出力::

   Cloning into '/tmp/maatlog-devenv-restore.aomZbu/repo'...
   Note: switching to '9d4ee1e690d82b2278aae0295bc0baa2e388d681'.

   You are in 'detached HEAD' state. You can look around, make experimental
   changes and commit them, and you can discard any commits you make in this
   state without impacting any branches by switching back to a branch.

   If you want to create a new branch to retain commits you create, you may
   do so (now or later) by using -c with the switch command. Example:

     git switch -c <new-branch-name>

   Or undo this operation with:

     git switch -

   Turn off this advice by setting config variable advice.detachedHead to false

コマンド 4 — 旧親コミット ``c6c986e1d6e405d0a0225525c9ab37ec28f417a7`` へのチェックアウト
-----------------------------------------------------------------------------------------

UTC 2026-08-12T10:11:44Z、終了コード 0

実行コマンド::

   git -C "/tmp/maatlog-devenv-restore.aomZbu/repo" checkout --detach c6c986e1d6e405d0a0225525c9ab37ec28f417a7

標準出力::

   (出力なし)

標準エラー出力::

   Previous HEAD position was 9d4ee1e chore: devenv の gitlink を origin/main へバンプする (#11)
   HEAD is now at c6c986e docs: private parent と public リポジトリ同期の設計・実装計画 (#12)

コマンド 5 — devenv サブモジュールの初期化
------------------------------------------

UTC 2026-08-12T10:11:48Z、終了コード 0

実行コマンド::

   git -C "/tmp/maatlog-devenv-restore.aomZbu/repo" submodule update --init devenv

標準出力::

   Submodule path 'devenv': checked out '29b376ed0de52e6ca31110287d795db18bd649fd'

標準エラー出力::

   Submodule 'devenv' (https://github.com/usaturn/maatlog-devenv.git) registered for path 'devenv'
   Cloning into '/tmp/maatlog-devenv-restore.aomZbu/repo/devenv'...

``devenv`` は ``29b376ed0de52e6ca31110287d795db18bd649fd`` でチェックアウトされ、``baseline.txt`` に記録された devenv OID と一致した。

コマンド 6 — devenv/setup.sh の実行
-----------------------------------

UTC 2026-08-12T10:11:57Z、終了コード 0

実行コマンド::

   "/tmp/maatlog-devenv-restore.aomZbu/repo/devenv/setup.sh"

標準出力::

   linked: .agents -> devenv/.agents
   linked: .claude -> devenv/.claude
   linked: .codex -> devenv/.codex
   linked: .devcontainer -> devenv/.devcontainer
   linked: .mcp.json -> devenv/.mcp.json
   linked: CLAUDE.md -> devenv/CLAUDE.md
   linked: opencode.json -> devenv/opencode.json
   setup.sh 完了

標準エラー出力::

   (出力なし)

コマンド 7 — 7 個のシンボリックリンクの個別検証
-----------------------------------------------

UTC 2026-08-12T10:12:01Z。各エントリについて ``test -L`` を個別に実行し、``readlink`` でリンク先も記録した。

raw/partA-cmd7-symlinkchecks.txt 全文（エントリ・終了コード・リンク先）::

   .agents exit:0 target:devenv/.agents
   .claude exit:0 target:devenv/.claude
   .codex exit:0 target:devenv/.codex
   .devcontainer exit:0 target:devenv/.devcontainer
   .mcp.json exit:0 target:devenv/.mcp.json
   CLAUDE.md exit:0 target:devenv/CLAUDE.md
   opencode.json exit:0 target:devenv/opencode.json

7 個すべてが ``exit:0`` で、リンク先はいずれも ``devenv/`` 配下の対応するパスであった。オフライン復元用の特別なロジックは追加しておらず、``.gitmodules`` 内のバンドル URL の書き換えも行っていない。

**Part A（Disposable Restore）の結果: PASS** — コマンド 1〜7 すべて終了コード 0、ls-remote は実在する 40 桁 OID を返し、7 個のシンボリックリンク検証がすべて個別に PASS した。使い捨て復元先 ``/tmp/maatlog-devenv-restore.aomZbu`` は証跡として保持されている。

===================
Rulings and Caveats
===================

本節は Step 6 の承認者がこのエビデンスをもとに判断するために必要な、ユーザーの裁定（USER RULING）および率直に申告すべき制約事項をまとめたものである。ここには承認・却下の判断そのもの、および承認や本コミット自身の OID は一切含まれない（それらは Step 6 以降で別途記録される）。

USER RULING 1 — Step 5 参照ゲートの絞り込み
-------------------------------------------

計画の Step 5 参照ゲート（ゲート 1・2）は当初のクエリのまま実行すると ``.agents/skills/pr-review/tests/test_pr_review_skill_contract.py`` の 216 行目・267 行目にマッチする。しかしこれらは *「これらの文字列を使ってはならない」という否定のアサーション自体* へのマッチであり、レガシー ``devenv`` への実運用上の参照ではない。

ユーザーの裁定: ゲートを ``.agents/skills/pr-review/tests/`` を除外する形に絞り込む。計画の意図（レガシーな運用上の参照が残っていないこと）は保たれており、上記のマッチは偽陽性であるとの判断による。

絞り込み後に実際に実行したゲートと結果は以下の通り（Normal Sessions の Session 1 で使用した clone に対して実行）。

**ゲート 1** （検索文字列 ``$TOPLEVEL/devenv``、UTC 2026-08-12T10:22:48Z）

実行コマンド（ゲートは ! rg、すなわち「マッチしないこと」で PASS）::

   ! rg -n -F '$TOPLEVEL/devenv' .agents .claude .codex .devcontainer .mcp.json CLAUDE.md opencode.json -g '!.agents/skills/pr-review/tests/**'

``rg`` 自体の終了コード: 1（1 = マッチなし）。ゲート（``! rg``）としての終了コード: 0（0 = PASS）。

マッチ内容（rgmatches.txt。空 = マッチ 0 件）::

   (出力なし)

**ゲート 2** （検索文字列 ``submodule status -- devenv``、UTC 2026-08-12T10:22:54Z）

実行コマンド（ゲートは ! rg、すなわち「マッチしないこと」で PASS）::

   ! rg -n -F 'submodule status -- devenv' .agents .claude .codex .devcontainer .mcp.json CLAUDE.md opencode.json -g '!.agents/skills/pr-review/tests/**'

``rg`` 自体の終了コード: 1（1 = マッチなし）。ゲート（``! rg``）としての終了コード: 0（0 = PASS）。

マッチ内容（rgmatches.txt。空 = マッチ 0 件）::

   (出力なし)

**ゲート 3** （検索文字列 ``/workspaces/maatlog/devenv/``、UTC 2026-08-12T10:22:54Z）

実行コマンド（ゲートは ! rg、すなわち「マッチしないこと」で PASS）::

   ! rg -n -F '/workspaces/maatlog/devenv/' .agents .claude .codex .devcontainer .mcp.json CLAUDE.md opencode.json

``rg`` 自体の終了コード: 1（1 = マッチなし）。ゲート（``! rg``）としての終了コード: 0（0 = PASS）。

マッチ内容（rgmatches.txt。空 = マッチ 0 件）::

   (出力なし)

3 ゲートすべて PASS（マッチ 0 件）であった。

なお、絞り込みは ``devenv`` という単語そのものの全面禁止を意味しない。``.devcontainer/README.md`` などに残る「旧 ``devenv`` を使わないように」という説明的な記述は許容される。

USER RULING 2 — 「3 つの異なる親コミット OID」要件の緩和
--------------------------------------------------------

計画の Step 2 は本来「3 つの異なる親コミット OID」に対する検証を想定していたが、origin/main には Phase 3 マージ以降のコミットが ``ad7989adf6a2389d3078517e30a67710bba55122`` の1 つしか存在せず、構造的に異なる OID を用意することができない。

ユーザーの裁定: 同一の親コミット OID に対して、異なるタイムスタンプを持つ 3 セッションで実施することをもって要件を満たすものとする。

USER RULING 3 — Step 3 cmd4-status の失敗を PASS として受理
-----------------------------------------------------------

Dev Container Rebuilds 節に記載の通り、両リビルドの ``uv run python -m tools.public_sync status``は ``error: dirty worktree ... ?? step3-evidence/`` により終了コード 4 で失敗した。

ユーザーの裁定: PASS として受理する。根拠は Dev Container Rebuilds 節に記載した (a)〜(d) の 4 点である（計測ハーネス自身が worktree を dirty にしたことが原因であり対象システムの欠陥ではないこと、``status`` の exit 0 は EXPORT_REQUIRED である限り到達不可能でありそれは Phase 4 の範囲外であること、``public_sync status`` の devenv 非依存性は Step 2 セッションですでに実証済みであること、収集エージェント自身の PASS 基準が計画の実際の Step 2 での使用方法（``status --ci``）と整合していなかったこと）。この裁定はこの失敗を成功に読み替えるものではなく、失敗の生の記録を残したうえでなお受理するという裁定として記録するものである。

3 セッションの独立性について（率直な申告・議論はしない）
--------------------------------------------------------

Normal Sessions の 3 セッションはいずれも同一のコーディネート会話の中で、同じ暦日（2026-08-12）に、同じ親コミット OID（``ad7989a``）に対して収集された。3 セッション間で異なるのはウォールクロックのタイムスタンプと使い捨て clone ディレクトリのみであり、別会話・コンテナ再起動・別のオペレータ操作といった独立した開発セッション境界は存在しない。USER RULING 2 は「異なる親コミット OID」要件を緩和したものであり、この「セッション境界」の妥当性については判断していない。本書はこの事実を率直に記録するにとどめ、妥当性の評価は Step 6 の承認者に委ねる。

Step 2 session 1 が 2 回の試行を要したこと
------------------------------------------

Normal Sessions の Session 1 は 2 回試行された。Attempt 1 は clone 元を親リポジトリのローカルパス``/workspaces/maatlog`` としたため、想定コミット ``ad7989a`` ではなく古いローカルブランチ ``main`` （``c185eba``、PR #13 時点）に着地した。これは ``git clone`` がデフォルトのリフスペック（``+refs/heads/*:refs/remotes/origin/*``）で clone 元の ``refs/heads/*`` のみを取得し、clone 元自身の ``refs/remotes/origin/*`` （正しく ``ad7989a`` を指している）を取得しないためである。根本原因を診断したうえで、clone 元を実リモート ``https://github.com/usaturn/maatlog-poc.git`` に修正した Attempt 2 を実施し、これを Step 2 session 1 of 3 の採用エビデンスとした。両試行の詳細は Normal Sessions 節 Session 1 of 3 に記録済みである。

Creation Log の先頭欠落（再掲）
-------------------------------

Dev Container Rebuilds 節に記載の通り、両リビルドの creation log はいずれも先頭がイメージのビルド／コンテナ作成フェーズを捕捉しておらず、ログはすでにコンテナ内シェルプロービングの段階から始まっている。この点は Dev Container Rebuilds 節で示した通りであり、ここに重複して記録しておく。

status --ci が全セッションで export-required を返したこと（再掲）
-----------------------------------------------------------------

Normal Sessions の 3 セッションすべてで ``uv run python -m tools.public_sync status --ci`` は ``export-required`` を返した。原因は PR #15 のレビュー修正コミット ``2cc5b39`` が``tests/acceptance/test_distribution.py`` （shared に分類）を変更し、親の shared コンテンツが``public`` gitlink より進んでいるためである。これはゲート失敗ではなく記録された状態であり、export は実行していない（export は人間による明示的操作であり Phase 4 の範囲外）。

git diff --check がこの本コミットに対して exit 2 を返すこと（裁定済み）
-----------------------------------------------------------------------

本コミットの内容を、その親コミット ``ad7989adf6a2389d3078517e30a67710bba55122`` に対する差分として``git diff --check`` に通すと（＝本ファイルを新規追加としてステージした直後に ``git diff --cached --check`` を実行した場合と等価。具体的には ``git diff ad7989adf6a2389d3078517e30a67710bba55122..HEAD --check`` あるいは ``git show --check HEAD`` に相当する）、**終了コード 2** で次の 4 件の警告を報告する。これはゲートが通過したという記録ではなく、通過しなかったが人間パートナーの裁定により受理されたという記録である。

``git diff --check`` の標準出力（逐語引用）::

   tools/devenv_migration/evidence/devenv-retirement.rst:213: space before tab in indent.
   +	path = devenv
   tools/devenv_migration/evidence/devenv-retirement.rst:214: space before tab in indent.
   +	url = https://github.com/usaturn/maatlog-devenv.git
   tools/devenv_migration/evidence/devenv-retirement.rst:215: space before tab in indent.
   +	branch = main
   tools/devenv_migration/evidence/devenv-retirement.rst:216: space before tab in indent.
   +	ignore = all

原因: 本書 Normal Sessions 節 Session 1 of 3・Attempt 1 に、診断コマンドが取得した実際の ``.gitmodules`` ファイル内容を逐語引用している箇所がある。その ``.gitmodules`` は Git の設定ファイルとしての慣習に従いタブ文字でインデントされており、その行が本書の RST リテラルブロックのインデント（半角スペース 3 個）の直後に続くため、``git diff`` の空白チェックが「インデント中のスペースの後にタブがある」と警告する。これは引用元ファイルの本物のバイト列であり、本書の生成過程で混入した偶発的な空白破損ではない。

人間パートナーの裁定: 受理し、そのまま進める。``git diff --check`` は偶発的な空白破損を検出するためのチェックであり、本件はそれに該当しない。引用したバイト列（タブ文字を含む）をスペースに書き換えてチェックを黙らせることはしない。この裁定を得るにあたり、人間パートナー自身が終了コードが 0 ではなく 2 であることを確認済みである。

注記: ``git commit --amend`` で本コミットを作り直す際、直前の ``git add`` 直後に実行する ``git diff --cached --check`` は amend 対象の直前バージョン（既にこの引用箇所を含む）との差分のみを検査するため、この 4 行が変更されていなければ警告は再表示されず終了コード 0 になりうる。これは checkが検査する差分の範囲による見かけ上の違いであり、上記の「親コミット ad7989a に対する本コミット全体の差分」としての exit 2 という事実自体を否定するものではない。
