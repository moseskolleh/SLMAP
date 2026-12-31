# Methods

Every layer needs a page here before it ships. No exceptions, no "we'll write it
later." A journalist will not publish off a map they cannot source, and a grant
reviewer will not fund a dataset without provenance. This directory is the
credibility layer — it is the product, not documentation of the product.

Each page states, in this order:

1. **The question it answers**, in one sentence a non-specialist understands.
2. **Source data** — sensor, product, spatial and temporal resolution, licence.
3. **Processing** — every threshold and parameter, with the number written down.
4. **Validation** — what it was checked against, and how well it did.
5. **Known failure modes** — where it is wrong, stated plainly.
6. **Citation** — DOI of the exact version.

Section 5 is not optional and is not a liability. A layer with honest limits is
more usable than one that claims to be perfect, because the reader knows which
claims they can make.

Three pages are not about layers. Two are about what every layer is joined to
and found by: [`admin-boundaries.md`](admin-boundaries.md) and
[`places.md`](places.md). The third is about the points that lie over any
layer, the floods that reports name: [`reported-floods.md`](reported-floods.md).
They follow the same order.

On the site these pages are at `/methods`. The question becomes the line under
the title there, so it has to stand on its own.
