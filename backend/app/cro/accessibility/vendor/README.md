# Vendored: axe-core 4.14.1

`axe.min.js` is the unmodified axe-core 4.14.1 build (Deque Systems, MPL-2.0; see `LICENSE.axe-core`).
It is injected into pages by `app/cro/conversion_lab.py` to run automated WCAG 2.x A/AA rules in Playwright.

Integrity (from axe-core's `sri-history.json`):
`sha256-KTSJmUUM3yhJqOcLeRL8LahahJ2jnA0NU5T1HUqe2Vw=`

The loader verifies this hash before injecting the file. To upgrade, replace the file and update
`AXE_VERSION` and `AXE_SHA256` in `conversion_lab.py`.
