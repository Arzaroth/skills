---
name: render-plan-html
description: Render a Claude plan (markdown in ~/.claude/plans/) for reading - as GFM straight in the reply when the environment renders markdown, otherwise as a styled page (an Artifact when the Artifact tool exists, else a local HTML file opened in the browser). Use when the user asks to view, render, preview, "make it pretty", or display a plan - and by default after writing or finalizing a plan.
---

# Render a plan

One plan source, three outputs. Pick the output first, then run the bundled script in the matching mode:

```
bash ~/.claude/skills/render-plan-html/render.sh --mode gfm|artifact|html [--out PATH] [--name "Page name"] [PLAN.md] ["subtitle"] ["eyebrow"]
```

With no `PLAN.md` it picks the most recently modified plan in `~/.claude/plans/`. Requires `pandoc`.

## 1. Choose the output

Go down this list and stop at the first match.

1. **The user asked for a page** (HTML, browser, artifact, a link, something to share or send, "make it pretty") -> HTML output, step 3.
2. **The environment renders GitHub-flavored markdown** -> GFM output, step 2.
   Decide from what the harness tells you about your own output, not from guesses. It renders GFM when the
   system prompt says your text is displayed as (GitHub-flavored) markdown: Claude Code in a terminal, the
   desktop app, claude.ai/code, IDE extensions. It does not when the output is consumed raw: headless
   `claude -p` piped into another program, an SDK host that states plain text, voice, or a harness that says
   markdown is not rendered.
3. **Otherwise** -> HTML output, step 3.

## 2. GFM output

```
bash ~/.claude/skills/render-plan-html/render.sh --mode gfm [PLAN.md]
```

Prints the plan on stdout as plain GFM: badges become inline code with a status glyph (`✓ done`, `◐ partial`,
`✗ missing`, `↺ superseded`), callouts become blockquotes with a glyph-prefixed bold title, stat grids become a
Stat / Measure / Note table, `::: wide` and other divs are unwrapped.

Paste that output into your reply **verbatim**, outside any code fence, so the client renders it. Do not
summarize or re-word it. Add at most one line after it naming the source path. If the plan is very long
(several hundred lines), say so in one line and offer the HTML page instead of dumping it.

## 3. HTML output

### 3a. Artifact (preferred)

Use this when the Artifact tool is available: listed among your tools, or listed as a deferred tool (load it
with ToolSearch first).

1. Load the `artifact-design` skill if it is not already loaded this session. The Artifact tool requires it.
   The plan page is a utilitarian document: polished, no editorial redesign. `style.html` already applies the
   organization's default design system (below), so it wins over generic choices from that skill. Do not
   restyle per plan.
2. Pick a page name: two to four words that identify this plan among many (the plan's H1 if it already reads
   as a name, otherwise a shortened version that keeps the identifying part). No dash-and-explanation.
3. Render the fragment into the scratchpad directory:
   ```
   bash ~/.claude/skills/render-plan-html/render.sh --mode artifact --name "<Page name>" --out <scratchpad>/<plan-name>.html [PLAN.md]
   ```
   The output has no doctype/html/head/body (the Artifact tool adds the skeleton), and already carries the
   `<title>`, the `claude:viewport-fit-sides` meta, Google Fonts, theme tokens and the side gutter.
4. Publish with the Artifact tool: `file_path` = that file, `icon: "list"` on the first publish,
   `description` = one sentence on what the plan sets out to do. Do not run a quickstart for it: the page
   comes from this skill, not from an Artifact type.
5. Re-renders of the same plan update the same artifact. In the same session, republish the same `file_path`.
   Across sessions, store the URL in `~/.claude/plans/.<plan-name>.artifact` after the first publish; next
   time, read that artifact (`action: "read"`) and publish with its `url`.
6. Give the user the link.

### 3b. Local HTML (fallback)

Use this only when the Artifact tool is not available at all, or a publish was refused for a reason a retry
will not fix.

```
bash ~/.claude/skills/render-plan-html/render.sh --mode html [--out PATH] [PLAN.md] ["subtitle"] ["eyebrow"]
```

Writes a standalone page (default `/tmp/<plan-name>.html`) and opens it with `xdg-open` / `wslview` / `open`.
It is the same fragment as 3a wrapped in a minimal document, so it already follows the artifact page contract
summarized below. Tell the user the path.

## Design system

The page follows the organization's default design system for artifacts: the row marked default in the
design system list an Artifact `quickstart` returns, read through its `project/README.md` and
`project/tokens.json`. What `style.html` takes from it:

- A white sheet (`bg-1`) on the `blue-0` page, 1px `blue-100` border, 4px radius, 800px measure.
- Poppins for the title, headings, eyebrow and stat numbers; Open Sans for everything else; system mono for code.
- Type scale 32 / 24 / 18 / 16, letter-spacing -0.02em on headings; 12px uppercase eyebrow in `fg-3`, the
  only uppercase text.
- 1px `blue-200` borders, 2px radius on badges, code and inputs, 4px on panels. No left-border accent bars,
  no gradients, no shadows.
- Yellow `#F4B51A` is the single accent, used only as a mark (the eyebrow square, checked boxes, TOC hover
  underline), never as text.
- Badges and callouts use the status pairs (`-dark` ink on `-light` ground). Where the source's ink fails
  4.5:1 as text (success, warning), the ink is darkened to pass.

The design system ships light only. The dark palette is derived from its own blue scale (page `#0E1116`,
sheet `#161C24`, borders `blue-800`, text `blue-100` to `blue-300`), with status inks lightened on dark
grounds. If the design system changes, re-read those two files and update the tokens at the top of
`style.html`.

## Page contract the templates follow

These are the artifact design rules the templates bake in. Keep them true when you edit `style.html`,
`page.html` or `standalone.html`, so the local fallback looks and behaves like a published artifact.

- **Title**: `<title>` is a two-to-four-word name (`--name`), not the plan's full heading plus an explanation.
- **Theme**: every color is a token on bare `:root` (light values); the dark palette is redefined under
  `@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) }` and again under
  `:root[data-theme="dark"]`, each with `color-scheme: dark`. Components only use tokens; `body` sets an
  explicit token background.
- **Fonts**: only from Google Fonts, each family with a real fallback stack (`--display`, `--body`, `--mono`).
- **External resources**: nothing else is loaded. No scripts, no remote images, no other stylesheets.
- **Layout**: side gutter on `body` as `padding-left/right: max(16px, env(safe-area-inset-*, 0px))` with
  `padding-block` for the vertical, paired with the `claude:viewport-fit-sides` meta. Text measure about
  51rem. Works at 400px wide with no horizontal page scroll: tables sit in `.table-scroll`
  (`overflow-x: auto`, added by `html.lua`), code blocks and the stat grid scroll on their own.
- **Type**: headings get `text-wrap: balance`, uppercase labels get letter-spacing, digits are tabular.
- **Interaction**: links have a visible `:focus-visible` state. No print button (the artifact frame blocks
  `window.print()`); print styles stay for the local file.

## Authoring constructs

`render.sh` enables `gfm+attributes+bracketed_spans+fenced_divs+definition_lists+task_lists`, so plans can use
these on top of plain GFM. They render styled in HTML, down-convert in `--mode gfm`, and stay readable as raw text.

**Badges** - inline status chips, usable anywhere including table cells:

```
[done]{.ok}  [partial]{.warn}  [missing]{.bad}  [superseded]{.info}  [n/a]{.mute}
```

**Callout boxes** - a bold-only first paragraph becomes the box title:

```
::: warn
**The pilot was never rolled out**

The plan called for a pilot on one controller, then a full run.
:::
```

`.note` info blue, `.warn` warning yellow, `.bad` error red, `.ok` success green. A plain `>` blockquote
renders as a neutral panel.

**Stat grid** - one definition-list entry per stat: term = number, first definition = label, second = note.

```
::: stats
[**53**]{.bad}/232
: Routes documented
: 4 of 98 controllers were ever annotated

[**0**]{.ok}
: Auth attributes removed
: Role and ownership checks all intact
:::
```

Colour the number with `.bad` / `.warn` / `.ok` / `.info` (purple); the default is primary text.
The grid flows in columns and scrolls sideways, so keep it to about six stats.

**Wide tables** - wrap a table in `::: wide` to let it use the sheet's padding as extra width.

Badge colours: `.ok` success green, `.warn` warning yellow, `.bad` error red, `.info` purple, `.mute` grey.

## Files

- `render.sh` - entry point, all three modes.
- `style.html` - the CSS built on the default design system, shared by the artifact and local outputs. Edit it there, never inline CSS per render.
- `page.html` - pandoc template for the artifact fragment (title, metas, fonts, hero, TOC, body).
- `standalone.html` - wraps `page.html` in a document for the local fallback.
- `html.lua` - wraps tables in a scroll container.
- `gfm.lua` - down-converts badges, callouts and stat grids for `--mode gfm`.
