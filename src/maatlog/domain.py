from typing import cast

from sphinx.domains import Domain

from .config import MaatlogConfig
from .model import Post
from .taxonomy import DomainIndex, build_domain_index


class MaatlogDomain(Domain):
    name = "maatlog"
    label = "MaatLog"
    initial_data = {
        "posts_by_docname": {},
        "index": None,
    }

    def clear_doc(self, docname: str) -> None:
        posts = cast(dict[str, Post], self.data["posts_by_docname"])
        posts.pop(docname, None)

    def rebuild_index(self, config: MaatlogConfig) -> DomainIndex:
        posts = cast(dict[str, Post], self.data["posts_by_docname"])
        index = build_domain_index(posts, config)
        self.data["index"] = index
        return index

    def published_posts(self) -> tuple[Post, ...]:
        index = cast(DomainIndex | None, self.data.get("index"))
        if index is None:
            return ()
        return index.published
