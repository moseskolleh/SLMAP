# Administrative boundaries

**Status:** BLOCKED — do not publish per-unit statistics on the current file.

## The problem

`pipeline/boundaries/fetch_admin.py` pulls geoBoundaries gbOpen SLE, and what
comes back is the **pre-2017 administrative structure**:

| Level | geoBoundaries returns | Sierra Leone actually has | Missing |
|---|---|---|---|
| ADM1 Province | 4 | 5 | North West Province |
| ADM2 District | 14 | 16 | Falaba, Karene |
| ADM3 Chiefdom | 165 | 190 | 25 chiefdoms |

Sierra Leone reorganised in 2017: **Falaba** was split from Koinadugu,
**Karene** from Bombali, and **North West Province** was created from part of
Northern Province. Chiefdom count rose from 149 to 190 across the same reform.

## Why this matters more than it looks

This is the join key for every statistic the project will ever publish. Get it
wrong and:

- **Falaba and Karene do not exist.** Two districts of real people report as
  part of their former parents. Any "district worst affected by flooding"
  ranking is wrong, and wrong in a way nobody can see from the map.
- **Population totals silently misallocate.** Exposure counts land in the wrong
  administrative unit — and that is the number most likely to be quoted.
- **It will not reconcile with government data.** Stats SL, NDMA and every
  ministry use the post-2017 structure. A dataset that cannot be joined to
  official figures is one a Sierra Leonean institution cannot use, which
  defeats the purpose.

A boundary error is quiet. Everything renders, every number computes, and the
map looks completely fine. That is what makes it dangerous.

## The fix

Use **OCHA Common Operational Datasets — Administrative Boundaries (COD-AB)**
for Sierra Leone, published on HDX. COD-AB is the humanitarian community's
reference boundary set, is maintained against the current structure, and is what
NDMA and the UN clusters already use — so the join to official data works by
construction.

Verify on arrival: assert 5 / 16 / 190 and fail the pipeline if the counts don't
match. `.github/workflows/ci.yml` should check this, not a human.

Keep geoBoundaries as the fallback only, and only with the vintage stated on the
face of the map.

## Do not

Do not hand-patch the missing units by splitting existing polygons. The
boundaries of Falaba and Karene are legally defined; approximating them would
produce a file that looks authoritative and isn't.
