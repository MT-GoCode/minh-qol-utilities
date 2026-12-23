#!/bin/bash
# Rebuilds the committed dist/ from the pinned versions in package.json: base.js for every page, one file for each
# library a page may leave out, and vendor.css. Run only to change a library version. The build of a bite reads dist/.
set -euo pipefail
cd "$(dirname "$0")"
npm ci --no-audit --no-fund
npx esbuild base.js d3.js three.js p5.js --bundle --minify --format=iife --legal-comments=none --outdir=dist
# KaTeX lists woff2, woff and ttf for each face. Every target engine reads woff2, so the others become empty.
npx esbuild entry.css --bundle --minify --loader:.woff2=dataurl --loader:.woff=empty --loader:.ttf=empty --outfile=dist/vendor.css
rm -rf node_modules
ls -l dist
