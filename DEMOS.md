# Project demos

The [GitHub profile](https://github.com/agammann) counts the same demos that the [directory](https://project-demos.alx21.chatgpt.site/) reads from [demos.json](./demos.json) on `main`. The [Sync demos workflow](https://github.com/agammann/agammann/actions/workflows/sync-demos.yml) checks for new projects every six hours. It updates the catalog and profile count together. Host each demo before linking it.

## Add a demo

1. Publish an original public repository under `agammann`. Host a working HTTPS app that a signed-out visitor can use immediately.
2. Put a link like this in the root `README.md` or `readme.md` on the default branch. The hidden one-line JSON comment is optional.

   ```markdown
   [Live demo](https://example.org/studio/#mix)
   <!-- demo {"name":"Studio","task":"Mix two tracks","category":"Media & design"} -->
   ```

3. Wait for the next sync or choose **Actions → Sync demos → Run workflow** on `main`. It is scheduled for 00:23, 06:23, 12:23 and 18:23 UTC and also runs on changes to its scripts or workflow on `main`. No profile edit is needed. If the demo fails validation, fix it in the project and the next run will retry it.

Keep demo links and metadata outside fenced code blocks. URLs can include balanced parentheses, as in `[Live demo](https://studio.example.org/view(v2)/)` or `[Live demo](<https://studio.example.org/view(v2)/>)`.

The sync tries inline Markdown links in README order. It recognizes **Demo**, **Open demo**, **Live demo**, **Interactive demo** and **Try …**. A link to `https://project-demos.alx21.chatgpt.site/<repo>/` can use any label when the path matches the repository name. The sync then tries the About website and the standard project URL if GitHub Pages is enabled.

Use a direct, public URL with no credentials. A signed-out visitor should see meaningful controls with working event handlers. Avoid landing pages, documentation, downloads and login prompts.

Use a unique display name and a short action for the task. Keep both free of surrounding spaces, angle brackets, control characters and bidirectional formatting. If a name collides regardless of case, the sync tries the slug, then a numbered variant. A slug must contain a letter or digit. Choose **Work & teams**, **Accessibility**, **Media & design**, **AI & learning**, **Data & files**, **Code & testing** or **Community & play**. Missing or invalid fields fall back to the repository slug, “Try *slug* in your browser” and **Code & testing**.

## What gets updated

The UTF-8 version 1 feed contains an ordered `demos` array. Each row has a positive numeric GitHub `id`, case-preserved `repo`, absolute HTTPS `url`, `name`, `task` and `category`. The directory loads this feed on each visit. If both GitHub endpoints are unavailable, it shows the static copy bundled with the site.

Each run checks every page against the public owner count and pagination. Rate limits, malformed data or gaps in the repository list stop the sync. Only original public projects qualify. The profile repository itself and forks are skipped. A removal requires two matching snapshots. Renames update the slug by ID.

Existing order, display text and URLs stay curated. To change an already listed demo, edit its row in `demos.json`. New entries append in listing order. Keep both README marker lines and the enclosed paragraph intact. Only the number changes.

## Monthly checklist

- Confirm **Neon** (repository ID `1373791852`) remains visible and included in recurring checks while public and otherwise eligible. The same eligibility rules apply to every project.
- Review `demo-health.json` and match issue IDs to `demos.json`. Open flagged URLs signed out before changing any links. A failed probe never removes a demo.
- The report checks public HTML availability for curated links, including apps with canvas, iframe or custom controls. Each probe reads up to 64 KiB of the response. It repeats each UTC month and when IDs, slugs or URLs change. The report uses a digest of the targets and records issues by ID to avoid carrying old repository names forward.

## Verification and limits

Every new candidate must pass the interactive check in a fresh browser context. The checker validates public HTTPS destinations and redirects, pins DNS results and supplies bounded GET responses to sandboxed Chrome. It checks rendered HTML and enabled controls without clicking or submitting forms. It cannot prove every interaction works. Consent walls, large assets, slow sites, canvas-only interfaces, iframes, WebSockets and apps requiring cookies or writes may fail. Generic app controls can also produce false positives.

Run `python3 scripts/test_sync_demos.py` offline with Python 3.12, Playwright 1.62.0 and installed Chrome or Chromium. Run `python3 scripts/sync_demos.py` for a public refresh. Add `--monthly` to include the monthly check. Neither command pushes.

CI uses its read-only Actions token only for the fixed public owner and repository list API requests. Redirects are disabled. The sync removes the token from its environment before discovery. Local runs work without a token. When an HTTPS proxy is configured, curated checks for hosted ChatGPT sites and the owner's GitHub Pages can use it after public address validation.

The separate publishing job uses the ephemeral Actions token for a normal fast-forward push of changed outputs. A competing change or branch rule can reject the push. Review the run and retry from current main. GitHub can pause schedules after 60 days of inactivity in public repositories.
