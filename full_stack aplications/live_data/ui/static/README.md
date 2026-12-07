# Collector Center browser assets

These files are loaded by the operator UI templates. Flask serves them from `/static/`.

| File | What it does |
|---|---|
| [main.js](main.js) | Manages tile navigation, roster searching and selection counts, bulk approval preview, the feed spinner and verification progress, local timestamp formatting, single-unit editing and query interactions, deletion date selection, and storage summaries. Delegates network requests and inventory writes to Flask routes. |
| [style.css](style.css) | Defines the MUFO color palette, header and badge, tiles, panels, tables, forms, error messages, keyboard focus indicators, and layout adjustments for narrower displays. |

From the project root, `docker compose -f compose.yaml -f compose.dev.yaml up -d --no-deps ui` mounts these assets read-only and disables static caching for development. Refresh the browser to inspect styling or interactions.
