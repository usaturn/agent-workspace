from sphinx.domains import Domain


class MaatlogDomain(Domain):
    name = "maatlog"
    label = "MaatLog"
    initial_data = {"posts_by_docname": {}}
