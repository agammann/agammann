# Project demos

The [directory](https://project-demos.alx21.chatgpt.site/) reads [demos.json](https://raw.githubusercontent.com/agammann/agammann/main/demos.json) from the profile's main branch. The workflow never builds or deploys a project.

## Add a demo

1. Publish an original public repository under `agammann`. Host a working HTTPS app that a signed-out visitor can use immediately.
2. Put a link like this in the root `README.md` or `readme.md` on the default branch. The hidden one-line JSON comment is optional.

   ```markdown
   [Live demo](https://example.org/studio/#mix)
   <!-- demo {"name":"Studio","task":"Mix two tracks","category":"Media & design"} -->
   ```

3. Check the **Sync demos** run under Actions. It runs at 00:23, 06:23, 12:23 and 18:23 UTC, on changes to its scripts or workflow on main, or manually on main. New projects need no profile edits. Fix a broken link or app in the project and the next run retries it.

The sync tries inline Markdown links labeled **Demo**, **Open demo**, **Live demo** or **Try …** in order, then the About website, then the standard project URL if GitHub Pages is enabled. Use a direct, public URL with no credentials. A signed-out visitor should see meaningful controls with working event handlers. Avoid landing pages, documentation, downloads and login prompts.

Use a unique display name and a short action for the task. Keep both free of surrounding spaces, angle brackets, control characters and bidirectional formatting. If a name collides regardless of case, the sync tries the slug, then a numbered variant. A slug must contain a letter or digit. Choose **Work & teams**, **Accessibility**, **Media & design**, **AI & learning**, **Data & files**, **Code & testing** or **Community & play**. Missing or invalid fields fall back to the repository slug, “Try *slug* in your browser” and **Code & testing**.

## What gets updated

The UTF-8 version 1 feed contains an ordered `demos` array. Each row has a positive numeric GitHub `id`, case-preserved `repo`, absolute HTTPS `url`, `name`, `task` and `category`. The first 68 rows came from the signed-out index with SHA-256 `ebcfb99bd3fb4828e246ca8a398ac74e613a24f6878829fd3a49b6ebbeb507fb`.

Each run checks every page against the public owner count and pagination. Rate limits, malformed data or gaps stop the sync. Only public originals qualify. The profile, forks and the six excluded projects are filtered before discovery by name, aliases and stable IDs. A removal requires two matching snapshots. Renames update the slug by ID. Existing order, display text and URLs stay curated. To change an already listed demo, edit its row in `demos.json`. New entries append in listing order. Keep both README marker lines and the enclosed paragraph intact. Only the number changes.

## Monthly checklist

- Confirm **Neon** (repository ID `1373791852`) remains visible and included in recurring checks while public and otherwise eligible. The same eligibility rules apply to every project.
- Review `demo-health.json` and match issue IDs to `demos.json`. Open flagged URLs signed out before changing any links. A failed probe never removes a demo.
- The report checks public HTML availability for curated links, including apps with canvas, iframe or custom controls. Each probe reads up to 64 KiB of the response. It repeats each UTC month and when IDs, slugs or URLs change. The report uses a digest of the targets and records issues by ID to avoid carrying old repository names forward.

## Verification and limits

Every new candidate must pass the interactive check in a fresh browser context. The checker validates public HTTPS destinations and redirects, pins DNS results and supplies bounded GET responses to sandboxed Chrome. It checks rendered HTML and enabled controls without clicking or submitting forms. It cannot prove every interaction works. Consent walls, large assets, slow sites, canvas-only interfaces, iframes, WebSockets and apps requiring cookies or writes may fail. Generic app controls can also produce false positives.

Run `python3 scripts/test_sync_demos.py` offline with Python 3.12, Playwright 1.62.0 and installed Chrome or Chromium. Run `python3 scripts/sync_demos.py` for a public refresh. Add `--monthly` to include the monthly check. Neither command pushes.

CI uses its read-only Actions token only for the fixed public owner and repository list API requests. Redirects are disabled. The sync removes the token from its environment before discovery. Local runs work without a token. When an HTTPS proxy is configured, curated checks for hosted ChatGPT sites and the owner's GitHub Pages can use it after public address validation.

The separate publishing job uses the ephemeral Actions token for a normal fast-forward push of changed outputs. A competing change or branch rule can reject the push. Review the run and retry from current main. GitHub can pause schedules after 60 days of inactivity in public repositories.
