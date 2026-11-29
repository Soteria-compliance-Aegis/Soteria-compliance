# Soteria site

A single marketing page for Soteria, the operational readiness studio behind the Aegis
diagnostic engine. Static HTML, CSS and one small script. No build step, no dependencies,
no framework.

## Open it

Double-click `index.html`. Everything works from the file system except the web fonts, which
need a network connection; without it the page falls back to Georgia and system sans.

To serve it locally instead:

```bash
# from this folder
python -m http.server 8080
# then open http://127.0.0.1:8080
```

## Files

```
index.html     all markup and copy
styles.css     design tokens, layout, components, motion
app.js         mobile menu, sample tabs, form validation
```

Keep the three files together at the same level.

## Change these first

| What | Where |
| --- | --- |
| Contact address | `app.js`, `CONTACT_EMAIL` near the bottom. It is the only hard-coded address. |
| Headline and body copy | `index.html`, all prose is plain text in the markup. |
| Sample run data | `index.html`, sections `#sample`. Every row is a `<details>` block, the diff panel is an ordered list. |
| Colours | `styles.css`, `:root`. The page is driven by roughly 20 tokens. |
| Typefaces | `:root` plus the Google Fonts link in `index.html` head. |

## Design system in one screen

Tokens are the product's own dark values, so the site and the app read as one brand.

- Background `#080b0a`, recessed band `#0a0f0e`
- Surfaces `#0e1412`, `#141d1a`, `#1c2622`
- Text `#f3f7f3`, soft `#d2dbd5`, muted `#97a59e`, faint `#7c8a83`
- Verdigris `#4fae97` / `#86d6c0` (primary buttons, links, selected tab, pass)
- Brass `#c08a2e` / `#e8c17d` (milestone dot, docket numbers, fix labels, warning)
- Coral `#e38678` for failure and form errors only
- Highlight `#2a1f08` behind `#f2ddb2` (marks the contradicted phrase, and nothing else)
- Type: Archivo throughout, Spectral only for quoted policy and claim text.

Every verdict carries a label and a square mark as well as colour, so nothing depends on hue
alone. Body and muted text clear WCAG AA on the page background; the faint token is used for
labels and metadata only.

## Motion

One page-load sequence on the hero scorecard: rows resolve with a 70ms stagger, the tally bar
grows, then the scope stamp lands. Everything else is 150ms feedback on hover, focus, tab
changes and the caret. All of it is inside `prefers-reduced-motion: no-preference`, and the
reduce block at the end of `styles.css` switches it off.

## Behaviour notes

- The mobile menu is a `grid-template-rows: 0fr / 1fr` transition, closes on Escape and on
  link click, and is removed at 920px and up.
- The sample tabs are a real tablist: click, arrow keys, Home and End. The underline travels.
- The intake form validates three fields inline, moves focus to the first problem, then opens
  the visitor's mail client. Nothing is sent to a server, so there is no analytics or storage
  to clear.

## Known gaps

- `hello@soteria.studio` is a placeholder. Replace it before the page goes anywhere public.
- The form depends on a `mailto:` handoff. If you want a real intake endpoint, point the submit
  handler at your own API and keep the status line.
- Sample output is fictional and labelled as such in the page. Do not present it as a client
  result.
