# Contributing to bharatlas

Thank you for helping. There are two ways in: data and code.

## Data

You do not need GitHub for data. Drop a file on [bharatlas.com/preview](https://bharatlas.com/preview) and submit it under an open licence, or gather it with [collect](https://collect.bharatlas.com). Submissions wait in a queue and appear once the owner approves them. Keep the token you get: it proves you made the submission.

To suggest a layer you do not have yourself, use [Request a layer](https://bharatlas.com/take-part).

Please do not send data in a pull request. Layers are built by scripts from their published source, so a layer needs:

- an explicit open licence (for example GODL-India, CC-BY, CC0, ODbL), and
- files anyone can download today, with no login or captcha.

Personal data is never published.

## Code

1. **Fork** [urbanmorph/geodata](https://github.com/urbanmorph/geodata) on GitHub and clone your fork.
2. Branch off `main`: `git checkout -b feat/short-name`.
3. Write a test first when you add logic. Pure functions are tested with vitest in `web/tests/` and `collect/tests/`; pipeline scripts with pytest in `scripts/`.
4. Run the checks for what you touched:
   - `web/`: `npm ci && npm test && npm run build`
   - `collect/`: `npm ci && npm test && npm run build`
   - `scripts/`: `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -m pytest scripts/ -q` and `flake8 scripts/`
5. Push to your fork and open a pull request against `main`. Say what changed, why, and how you checked it (a screenshot helps for anything visible).
6. On a first pull request, CI waits until the maintainer approves the run. The maintainer reviews and merges; a merge to `main` deploys bharatlas.com.

Commit messages: a short subject; the body explains why, not what. See `git log` for examples.

### Plugins for AI tools

`plugins/claude-code/` holds the plugin for Claude Code (`.claude-plugin/`) and Google Antigravity (`.antigravity-plugin/`, with `mcp_config.json`), sharing the skill in `skills/bharatlas/SKILL.md`. A plugin for another tool should sit in the same folder with that tool's own manifest, reuse the shared skill, and pin the same `bharatlas-mcp` version as `plugins/claude-code/.claude-plugin/plugin.json`. Please include the tool's validation output in the pull request.

Changes under `mcp/` (the MCP server itself) ship in a batched npm release, so they may wait a while after merging.

Listings in plugin marketplaces and directories are made by the maintainer, pointing at this repository.

## Licence

By contributing code you agree that it is released under the [MIT licence](./LICENSE).

## Security

Report vulnerabilities by email to sathya@urbanmorph.com, not in a public issue.
