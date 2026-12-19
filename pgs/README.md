# PGS Digital

German demo only. All people, operational records and prices are fictional. Source for the Guard service descriptions: https://www.pgs-sbk.de/dienstleistungen1 . PGS retains rights to its logo.

## Local verification

Use Node 24, npm ci, npm run build, then copy node_modules/@fontsource-variable/inter/files/inter-latin-wght-normal.woff2 to public/i.woff2. Run LOCAL=1 node server.mjs and visit http://127.0.0.1:8080. For the targeted smoke test install Python Playwright and its Chromium, then run python qa.py. Set URL for a hosted environment or CHROMIUM to override the browser path.

## Hosting

Production serves public/ through nginx. Only /api forwards to the Node process on loopback. SQLite lives on a separate persistent mount. This is a per-browser fictional sandbox, not multi-user authorization. The signed-in role is simulated. Anyone with the URL can use a separate sandbox. The session expires after 24 hours. Offline support covers previously loaded screens and local drafts during the session. Avoid concurrent edits across tabs. No real data. The server caps each JSON snapshot at 8 MB and SQLite at 512 MiB. No external messages are sent.

The branch deployment action packages the frontend and Node service. Review changes in isolation. Never merge deployment actions into the shared controller workflow. Do not copy secrets into this folder.
