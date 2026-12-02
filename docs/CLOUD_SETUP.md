# Running this build on Claude Code (web / cloud)

## 1. Create the repository (5 min)
1. On GitHub, create a new **private** repository named `Technical-Analysis`. GitHub doesn't allow spaces in names. Tick "Add a README".
2. Unzip the starter kit. In the repo, choose **Add file → Upload files**, drag in **all** contents of the unzipped folder, and commit to `main`.
   - The upload must keep the hidden items: `.claude/settings.json`, `.gitignore` and `.env.example`. If your file browser hides dot-files, enable "show hidden files" first, or create those three files with **Add file → Create new file** and paste their contents.
   - Final layout: `CLAUDE.md`, `README.md`, `.gitignore`, `.env.example`, `.claude/settings.json`, `scripts/session_start.sh`, `docs/SPEC.md`, `docs/CLOUD_SETUP.md`.

## 2. Connect Claude Code (one time)
1. Open **claude.ai/code** and connect GitHub.
2. Install the **Claude GitHub App** on `Technical-Analysis`. This lets cloud sessions push branches and open PRs, and turns on auto-fix for CI failures.

## 3. Create a cloud environment named `technical-analysis`
In claude.ai/code, open the environment selector, then **Add environment**:

**Network access: Limited**, with **Allow package managers** ticked. Add these under **Allowed domains**, one per line:

```
*.yahoo.com
query1.finance.yahoo.com
query2.finance.yahoo.com
fc.yahoo.com
api.upstox.com
assets.upstox.com
api.kite.trade
www.alphavantage.co
api.twelvedata.com
www.nseindia.com
nsearchives.nseindia.com
archives.nseindia.com
```

The default allowlist covers PyPI, npm and GitHub, but not market-data hosts. Without the list above, Claude can still build everything but can't record real data fixtures. The alternative is **Full** access, which is simpler but less contained.

**Environment variables:** none needed. The build uses recorded data and no API keys. Don't put API keys here, because anyone using the environment can read them. Keys go in your local `.env` or in Codespaces secrets when you run the app.

**Setup script:** leave empty. The repo's SessionStart hook installs dependencies.

## 4. Start the build
New session, then select repo `Technical-Analysis`, environment `technical-analysis`, and in the mode dropdown the most autonomous mode offered (Bypass permissions or Auto). Paste:

```
Read CLAUDE.md, docs/SPEC.md and (if present) PLAN.md and DECISIONS.md. Build the project autonomously following the spec, starting at the first unchecked milestone. Don't ask me questions: choose the recommended option and log it in DECISIONS.md. Commit as you go, push after each milestone, keep PLAN.md current, and when you've completed this session's milestones (or context is getting long) open or update a PR to main with a summary, test results and next steps.
```

## 5. Continue across sessions
Sessions pause when idle and the build spans about 6 sessions. When a session finishes:
1. Review the PR (the **Changes** card shows the diff), then merge it into `main`.
2. Start a **new** session on the same repo and environment, and paste:

```
Continue the build. Read CLAUDE.md, docs/SPEC.md, PLAN.md and DECISIONS.md, resume at the first unchecked milestone, and follow the same rules. Open or update a PR to main when this session's milestones are done.
```

Optional: turn on **Auto-fix** on each PR so Claude fixes CI failures itself. To send a follow-up from your terminal: `claude -p "Continue the build" --cloud <session-id>`.

## 6. Run the app (after milestone 10+)
The cloud VM can't serve the app to your browser. Run it in one of these:

- **GitHub Codespaces (fully online):** in the repo, **Code → Codespaces → Create codespace on main**. The devcontainer runs `make setup`. Then run `cp .env.example .env`, add your keys (or set them as Codespaces secrets), run `make dev`, and open the forwarded port **5173**. Set `UPSTOX_REDIRECT_URI` to your Codespace's port-8000 URL plus `/auth/upstox/callback`, and register that same URL in your Upstox developer app.
- **Local:** `git clone`, then `cp .env.example .env`, then `make setup && make dev`, then open http://localhost:5173.

## 7. Use it from Claude
After milestone 11, the repo's `.mcp.json` registers the MCP server. Open the repo in local Claude Code (or a Codespace terminal with Claude Code installed) and ask, for example, "analyze RELIANCE.NS for a positional trade with ₹10L capital".
