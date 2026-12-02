# Reproduce the design catalog images

The catalog shows the first viewport of Liquid Dawn in Dawn mode and
Liquid Midnight in Night mode at six seconds. Both captures use Chromium
at 1440 × 900 and a device scale factor of one.

Run from the repository root with Node.js 22 or later. Use the same Playwright
version as the specimen test workflows.

```sh
design_browser_dir="$(mktemp -d)"
npm install --prefix "$design_browser_dir" playwright@1.62.0
"$design_browser_dir/node_modules/.bin/playwright" install chromium
DESIGN_PLAYWRIGHT_DIR="$design_browser_dir" node docs/design-specimens/capture.mjs "$design_browser_dir/renders"
```

The output directory contains the two JPEGs to inspect. To refresh the
catalog, copy the reviewed images into this directory.
