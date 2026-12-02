#!/bin/bash
# Rebuilds the committed vendor.js and vendor.css from the pinned versions in package.json.
# Run only to change a library version. The build of a bite reads the committed files.
set -euo pipefail
cd "$(dirname "$0")"
npm ci --no-audit --no-fund
npx esbuild entry.js --bundle --minify --format=iife --legal-comments=none --outfile=vendor.js
npx esbuild ../site.js --bundle --minify --format=iife --legal-comments=none --outfile=site.js
# KaTeX lists woff2, woff and ttf for each face. Every target engine reads woff2, so the others become empty.
npx esbuild entry.css --bundle --minify --loader:.woff2=dataurl --loader:.woff=empty --loader:.ttf=empty --outfile=vendor.css
rm -rf node_modules
ls -l vendor.js vendor.css site.js
