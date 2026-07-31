from collections.abc import Collection, Mapping, Set
from typing import Any, cast

from sphinx.domains import Domain

from .config import MaatlogConfig
from .errors import Diagnostic, MaatlogBuildError
from .model import Post
from .taxonomy import DomainIndex, build_domain_index


class MaatlogDomain(Domain):
    name = "maatlog"
    label = "MaatLog"
    initial_data = {
        "posts_by_docname": {},
        "index": None,
    }

    def note_post(self, post: Post) -> None:
        posts = cast(dict[str, Post], self.data["posts_by_docname"])
        posts[post.docname] = post
        self._invalidate_index()

    def clear_doc(self, docname: str) -> None:
        posts = cast(dict[str, Post], self.data["posts_by_docname"])
        posts.pop(docname, None)
        self._invalidate_index()

    def merge(self, other_data: Mapping[str, Any], docnames: Collection[str]) -> None:
        posts = cast(dict[str, Post], self.data["posts_by_docname"])
        other_posts = cast(dict[str, Post], other_data.get("posts_by_docname", {}))
        diagnostics: list[Diagnostic] = []

        for docname in sorted(docnames):
            if docname not in other_posts:
                continue
            incoming = other_posts[docname]
            existing = posts.get(docname)
            if existing is not None and existing != incoming:
                diagnostics.append(
                    Diagnostic(
                        code="maatlog.domain.merge-conflict",
                        message=f"Conflicting post data for docname {docname!r}",
                        source=incoming.source_path,
                        field="docname",
                        value=repr(docname),
                        expected="identical Post values across workers for the same docname",
                    )
                )
                continue
            posts[docname] = incoming

        if diagnostics:
            raise MaatlogBuildError(diagnostics)
        self._invalidate_index()

    def merge_domaindata(self, docnames: Set[str], otherdata: dict[str, Any]) -> None:
        self.merge(otherdata, docnames)

    def rebuild_index(self, config: MaatlogConfig) -> DomainIndex:
        posts = cast(dict[str, Post], self.data["posts_by_docname"])
        index = build_domain_index(posts, config)
        self.data["index"] = index
        return index

    def finalize(self, config: MaatlogConfig) -> DomainIndex:
        return self.rebuild_index(config)

    def published_posts(self) -> tuple[Post, ...]:
        index = cast(DomainIndex | None, self.data.get("index"))
        if index is None:
            return ()
        return index.published

    def _invalidate_index(self) -> None:
        self.data["index"] = None
