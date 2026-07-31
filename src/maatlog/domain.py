from typing import cast

from sphinx.domains import Domain

from .model import Post


class MaatlogDomain(Domain):
    name = "maatlog"
    label = "MaatLog"
    initial_data = {"posts_by_docname": {}}

    def clear_doc(self, docname: str) -> None:
        posts = cast(dict[str, Post], self.data["posts_by_docname"])
        posts.pop(docname, None)
