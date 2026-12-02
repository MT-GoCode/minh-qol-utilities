#!/bin/bash
# Rebuilds the committed vendor.js and vendor.css from the pinned versions in package.json.
# Run only to change a library version. The build of a bite reads the committed files.
set -euo pipefail
cd "$(dirname "$0")"
npm install --no-audit --no-fund --no-save
npx esbuild entry.js --bundle --minify --format=iife --legal-comments=none --outfile=vendor.js
# KaTeX lists woff2, woff and ttf for each face. Every target engine reads woff2, so the others become empty.
npx esbuild entry.css --bundle --minify --loader:.woff2=dataurl --loader:.woff=empty --loader:.ttf=empty --outfile=vendor.css
rm -rf node_modules package-lock.json
ls -l vendor.js vendor.css
