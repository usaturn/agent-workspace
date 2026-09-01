# Authoring guide

This normal MyST document coexists with posts and autodoc pages.

## Links into the site

- Index: {doc}`index`
- API: {doc}`api`
- Python function: {py:func}`api.greet`
- Post: {maatlog:post}`md-post`
- Tag archive: {maatlog:tag}`sphinx`
- Category archive: {maatlog:category}`engineering`
- Author archive: {maatlog:author}`alice`
- Month archive: {maatlog:month}`2026-08`

## Notes

Posts may be authored in reStructuredText or MyST with equivalent metadata.

## Code

Highlighted code is the one surface whose colours come from Pygments rather
than the theme tokens, so the acceptance site needs a block to render.

```python
def greet(name: str) -> str:
    return f"Hello, {name}"
```
