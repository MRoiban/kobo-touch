# Drawing and writing on a Kobo notebook page (`kobo-touch ink`)

`kobo-touch ink` puts **real ink** on the notebook page that is open on the
Kobo: strokes the owner can erase, lasso, move, undo and export like their
own. It is built for AI agents: every command prints one JSON object, nothing
is drawn until you add `--commit`, and every commit can be taken back.

It needs the [KoboNotebookPlus](https://github.com/MRoiban/KoboNotebookPlus)
plugin (its "agent bridge") running on the Kobo, and a notebook page open.

## The loop

```sh
kobo-touch ink look page.png                 # 1. see the page and its state
kobo-touch ink draw sketch.svg --box 120,300,1160,900 --preview plan.png
                                             # 2. plan: nothing is drawn yet
#    ... look at plan.png: your ink is drawn over the current page ...
kobo-touch ink draw sketch.svg --box 120,300,1160,900 --commit --preview done.png
                                             # 3. ink it, then look at done.png
kobo-touch ink undo --last                   # 4. changed your mind? removes that drawing (small ones)
```

Always look at the preview before committing, and at the result after.
A drawing that reads well as SVG can still be wrong on the page (too small,
on top of existing notes, cut off).

## Coordinates

- **Screen pixels**, origin top-left, x to the right, y down. They are the
  same pixels as `kobo-touch screen` screenshots and `kobo-touch tap`.
- The page is always **1404 × 1872 px at 0,0 = 157 × 210 mm** (227 px per
  inch, 8.94 px per mm): the same with the toolbar open or closed, on every
  notebook. The tool refuses to draw (`unexpected-page-size`) if the Kobo
  ever reports anything else.
- Drawings go into the **safe box `54,100,1296,1670`** (x, y, width, height)
  unless you pass `--box`. It clears the template's title line and the
  toolbar arrow at the top, and Kobo's page counter at the bottom.
- Lengths accept units: `--height 5mm`, `--box 2cm,3cm,10cm,8cm`.
- The top 172 px are covered by the toolbar while the owner has it open.

## Commands

| Command | What it does |
|---|---|
| `ink look [OUT.png]` | Screenshot plus state: page number and count, how many strokes the page holds, safe box, notebook file, active tool, pen type/size/shade, whether a menu is open. |
| `ink draw FILE.svg` | Convert an SVG to pen strokes, fitted into `--box X,Y,W,H` (default: the safe box), keeping its aspect ratio. `-` reads stdin. |
| `ink write "TEXT"` | Single-stroke text at `--at X,Y` (top-left of the first line's capitals) with `--height` capital height and `--width` wrap width, or inside `--box`. `\n` starts a new line. Fonts: `sans` (default), `script`, `cursive`, `serif`, `bold`. |
| `ink strokes FILE.json` | Raw polylines `[[[x,y],[x,y],...],...]` in screen pixels, for generated geometry (plots, diagrams) and for the eraser and lasso (`--tool`). |
| `ink tool NAME` | Select a notebook tool: `ballpoint`, `fountain`, `calligraphy`, `brush`, `highlighter`, `eraser-object`, `eraser-brush`, `lasso`; pens take `--size 0..4` and `--shade 0..4`. |
| `notebook add-image IMAGE` | Composite a PNG or JPEG over the showing page's current background (keeps the template; current page only unless `--apply-to-new-pages`). `--clear` removes the image; `list` shows stored images. |
| `notebook background [ID\|list]` | Change the notebook template (`Ruled`, `DotNarrow`, `None`, custom templates) for this page and future new pages (`--this-page-only` to leave new pages unchanged). |
| `ink page [next\|prev\|N]` | Turn to the next, previous or N-th page (from 1). Without an argument, show where you are. |
| `ink layer [list\|add\|select N]` | The showing page's layers, numbered from the bottom (1 is the page's own layer). `add` puts a new layer on top and makes it active; `select N` makes layer N active. New ink goes to the active layer. |
| `ink select [SELECTOR]` | Programmatically inspect strokes and bounding box in a region/layer (`--show` highlights on screen; `--clear` clears selection). No lasso stroke or popup UI. |
| `ink move [SELECTOR]` | Move selected strokes directly via MyScript transform (`--dx`/`--dy`, `--to X,Y`, or `--center-to X,Y`). Undoable. |
| `ink resize [SELECTOR]` | Scale, fit, or rotate selected strokes directly (`--scale S`, `--sx`/`--sy`, `--to-box X,Y,W,H [--stretch]`, `--rotate DEG`, `--anchor`). Alias: `ink transform`. |
| `ink delete [SELECTOR]` | Instantly erase strokes matching `--box`, `--polygon`, `--circle`, `--layer N`, `--all`, or `--current`. Alias: `ink erase`. |
| `ink copy [SELECTOR]` / `ink paste --at X,Y` | Copy selection to MyScript clipboard (persists across `ink page` turns) and paste at screen pixels `(X, Y)`. |
| `ink duplicate [SELECTOR]` | Clone selection on the current page in one undoable transaction (supports `--dx`/`--dy`/`--to`/`--scale`/`--rotate`; never overwrites clipboard). |
| `ink restyle [SELECTOR]` | Recolor or change stroke width in place (`--shade 0..4`, `--color #RRGGBB`, `--width-mm MM`, or `--style CSS`). |
| `ink convert [SELECTOR]` | Convert selected handwriting/shapes programmatically (`--state digital-edit\|digital-publish\|handwriting`). |
| `ink undo --last` | Remove the last committed drawing, and verify it by the page's stroke count and the screenshot taken before it. |
| `ink undo [N]` / `ink redo [N]` | Plain notebook history steps. These also undo the owner's own strokes; prefer `--last`. |
| `ink status` | State only (no screenshot). |
| `ink cancel` | Stop a drawing that is running. |
| `ink bench --commit` | On a blank scratch page: draw `--strokes N` test lines (default 400) and report how many landed and the strokes per second. |

Shared options for `draw`, `write` and `strokes`: `--pen NAME`, `--size`,
`--shade`, `--preview FILE`, `--commit`, `--keep-tool`, `--offline`
(preview on a blank page without a Kobo).

After a commit the owner's tool (pen type, size, shade) is restored, unless
you pass `--keep-tool`.

## Making good drawings

**Write a small script that emits SVG**, rather than typing path data by
hand. A generator can compute positions, repeat elements and keep
proportions; `examples/mountain_lake.py` is a complete one.

SVG support: `path` (all commands), `line`, `polyline`, `polygon`, `rect`,
`circle`, `ellipse`, `text`, `g`, `use`, transforms, `viewBox`, presentation
attributes, inline `style`, and simple `<style>` rules. Images, gradients as
gradients, masks, clip paths and filters are not drawn.

A pen has no fill and one colour, so the converter translates:

- **`stroke-width` picks the pen size.** After scaling to the page, about
  1 px → size 0, 2 → 1, 3 → 2, 4 → 3, 5+ → 4. Use two or three widths on
  purpose: thin for detail and hatching, thick for outlines. `--size N`
  forces one size.
- **A filled shape hides what was drawn before it**, as on screen. Draw
  back to front and give foreground shapes `fill="white"`: you get clean
  overlaps without computing intersections. `--no-occlude` turns this off.
- **A non-white fill becomes hatching**, denser for darker fills: pale gray
  → wide single hatch, mid gray → tight hatch, dark → cross-hatch, black →
  solid. Use fills for tone and shadow. `--fill outline` ignores tone,
  `--fill none` ignores fills entirely.
- Stroke colour is ignored: everything is drawn in black unless you pass
  `--shade 0..4` (black to lightest gray). Near-white strokes are skipped.
- `<text>` is drawn with a single-stroke font; `font-family` containing
  `cursive`, `script` or `hand` selects the script font.
- Everything outside the `viewBox` is clipped, and everything outside the
  page is clipped again.

Things that go wrong, and what to do:

- **Too small.** A 400 px-wide viewBox scaled into a 300 px box loses detail:
  features under about 6 px vanish. Give drawings room (`--box`).
- **Too many strokes.** In tests nothing was lost (3,820 strokes on one
  scratch page all landed), but every stroke gets slower as the page fills: 47 strokes a
  second on an empty page, 14 at 1,800 strokes, 9 at 3,400. And a big drawing
  cannot be taken back with `undo --last`. Keep a page under about 2,000
  strokes. Do not trace images: redraw them as shapes and text. Dashed lines
  cost one stroke per dash, so use long dashes, and join the strokes of a
  letter where one starts on the other.
- **Too dense.** Solid black areas are slow and look heavy on e-ink. Prefer
  outline plus light hatching.
- **Symmetric and diagram-like.** That is the default look of generated SVG.
  Vary sizes, overlap things, leave empty space.
- **Text in drawings.** Keep labels at 3 mm capital height or more; for
  paragraphs use `ink write`, which wraps and reports `next_line_y`.

## Programmatic selection & editing (fast — no lasso UI)

Prefer these commands over drawing simulated lasso strokes (`ink strokes --tool lasso`) and tapping popup menus:

```sh
# Inspect what is inside a region (or on a layer) without touching the UI:
kobo-touch ink select --box 100,200,500,400
kobo-touch ink select --box 100,200,500,400 --layer 2      # box intersected with layer 2

# Move, resize, fit-to-box, or rotate directly (one undoable transaction, milliseconds):
kobo-touch ink move --box 100,200,500,400 --dx 200 --dy -50
kobo-touch ink move --layer 2 --to 80,150
kobo-touch ink resize --box 100,200,500,400 --scale 1.4 --rotate 15
kobo-touch ink resize --box 100,200,500,400 --to-box 54,100,600,500

# Duplicate on the same page, or copy & paste across pages:
kobo-touch ink duplicate --box 100,200,300,300 --dx 350 --dy 0
kobo-touch ink copy --box 100,200,300,300
kobo-touch ink page next
kobo-touch ink paste --at 400,500

# Instant delete (box, polygon, circle, whole layer, or whole page):
kobo-touch ink delete --box 100,200,300,300
kobo-touch ink delete --layer 2
kobo-touch ink delete --all

# Restyle or convert in place:
kobo-touch ink restyle --layer 2 --shade 2 --width-mm 0.8
kobo-touch ink convert --box 100,200,800,300
```

Pass `--preview out.png` to any selection command if you want a screenshot afterwards (omitted by default so chained edits stay fast).

## Using the owner's tools

`ink tool` and `ink strokes --tool` drive the same tools the owner has, in
the same way a pen would:

```sh
# Erase: an object-eraser stroke removes every stroke it touches.
echo '[[[400,1010],[400,1100]]]' | kobo-touch ink strokes - --tool eraser-object --commit

# Select: draw a closed loop around something with the lasso...
echo '[[[900,650],[1100,650],[1100,820],[900,820],[900,650]]]' | kobo-touch ink strokes - --tool lasso --commit
# ...the Kobo then shows its selection menu (Convert / Copy / Delete / Resize).
kobo-touch tap 600 1500                      # tap an empty area to close the menu, selection stays
# ...and a lasso stroke that starts inside the selection drags it.
echo '[[[1000,730],[800,1300]]]' | kobo-touch ink strokes - --tool lasso --commit
```

Notes:

- Pen sizes are `0..4`. Shades are `0` (black) to `4` (lightest gray).
- The brush eraser (`eraser-brush`) cuts strokes where it passes; the
  notebook then redraws the cut pieces and can change their thickness. For
  removing your own work use `undo --last`; for removing whole strokes use
  `eraser-object`.
- Things with no programmatic route (the selection menu's Copy/Resize, the
  page's background, deleting a layer) can be done with `kobo-touch tap`,
  with a screenshot before and after. Ask the owner before tapping
  **Delete**.

## Adding images and changing templates

Adding an image and changing a notebook template are separate operations:

```sh
# Add an image on top of the current page's template (current page only by default):
kobo-touch notebook add-image photo.jpg                        # fit inside page over current background
kobo-touch notebook add-image chart.png --box 54,100,1296,800  # place inside a box; template fills the rest
kobo-touch notebook add-image diagram.png --box safe           # fit inside the safe box (54,100,1296,1670)
kobo-touch notebook add-image sketch.png --blend multiply      # let template lines show through white areas
kobo-touch notebook add-image photo.jpg --replace              # composite over the clean template, discarding earlier images
kobo-touch notebook add-image form.png --apply-to-new-pages    # opt-in: also inherit on future new pages
kobo-touch notebook add-image --clear                          # remove added image(s) from this page
kobo-touch notebook add-image list                             # stored page images

# Change the notebook's template (updates this page AND future new pages):
kobo-touch notebook background list                            # built-in and custom templates
kobo-touch notebook background Ruled                           # change template for this page + new pages
kobo-touch notebook background None                            # blank template
kobo-touch notebook background Grid --this-page-only           # change only this page
```

- **Images preserve your template and never hijack new pages.** `add-image`
  composites the uploaded PNG or JPEG (up to 24 MB and 16 megapixels) onto the
  page's current background (`--blend over` by default: transparent PNG pixels
  and margins outside the image/box keep the template; `--blend multiply` also
  lets template lines/dots show through opaque white). Even on the last page of
  a notebook, adding an image does **not** change the notebook's defined
  template: newly appended pages still inherit the template set in Kobo's
  "Change page background" menu or `notebook background`. Pass
  `--apply-to-new-pages` only when you explicitly want future new pages to
  inherit the image.
- **Templates update the notebook's defined template.** Changing the template
  via Kobo's "Change page background" menu or `kobo-touch notebook background`
  updates the notebook's defined template so newly created pages use it.
- Ink stays on top of added images, and each composite is cached by content,
  base background, fit, box and blend (`Agent_` + 12 hex digits), so reusing
  the same image on another page with the same template skips the upload.
- Images live on the Kobo under `.kobo/iink/custom-notebook-templates/backgrounds/`,
  not inside the `.nebo` file, so a notebook synced to another device is not
  expected to show them there. Up to 200 images are kept.

## Pages and layers

```sh
kobo-touch ink page 12          # go to page 12; `next` and `prev` also work
kobo-touch ink layer list       # [{"number":1,"name":"Layer 1","active":true}, ...]
kobo-touch ink layer add        # new empty layer on top, now active
kobo-touch ink layer select 1   # back to the bottom layer
```

- To leave the owner on a clean layer above your drawing: draw, then
  `ink layer add`. To draw underneath what they will write: `ink layer
  select 1`, draw, then select their layer again.
- Layers belong to one page; each page has its own list and its own active
  layer. `layer add` saves a backup of the notebook first (the plugin's own
  rule), so do not call it in a loop.
- Kobo adds a new blank page when the last page of a notebook gets ink.
  Any other "next" page may hold the owner's notes: check `strokes_on_page`
  and the screenshot before drawing.
- These commands wait until the notebook has finished processing earlier
  ink, and fail with `engine-busy` if it has not settled after 90 s.

## What the selection commands really do (measured on the Kobo, 2026-12-07)

- `select`, `restyle`, `delete`, `copy` and `paste` act on exactly the
  strokes the selector touches. `paste --at X,Y` puts the centre of the
  copied strokes' box at X,Y.
- The notebook itself only moves ink as whole groups, and on a Basic
  notebook page all the ink is one group. So `move` of part of a page, and
  every `duplicate`, go through the clipboard: copy, (delete the originals,)
  paste at the new place. The result reports `method: clipboard` and
  `verified`. Styles are kept. The ink is re-added, so it ends up on the
  active layer and last in the stroke order.
- `move --all` and `resize --all` use the notebook's own transform. `resize`
  of part of a page is refused with `partial-group`; nothing is changed.
- `duplicate` keeps the size (no `--scale` or `--rotate`).
- A move or copy that would leave the page is refused before anything
  changes.
- `convert` runs without error but its effect on a Basic page was not
  checked.

## Reading the page, and the notebook as a whole

These need the plugin with bridge protocol 5 (all run on a Kobo on
2026-12-07). `read text` is refused on Basic notebooks: the engine offers no
plain-text export there. After any save the plugin refuses page and layer
edits for 20 s (`save-settling`); the commands wait for you.

```sh
kobo-touch notebook read strokes --detail 8      # every stroke: box, sample count, 8 points
kobo-touch notebook read strokes --box 100,200,600,400 --out strokes.json
kobo-touch notebook read text                    # recognised text, when the page type has it
kobo-touch notebook read jiix --out page.json    # structured content (--with-strokes adds ink)
kobo-touch notebook page duplicate               # copy of the showing page, placed after it
kobo-touch notebook page move 3                  # the showing page becomes page 3
kobo-touch notebook page insert 3                # a blank page 3 (the spare last page, moved)
kobo-touch notebook page clear --commit          # erase everything on the showing page
kobo-touch notebook page delete --commit         # remove the showing page
kobo-touch notebook layer rename 2 "Agent"       # added layers only
kobo-touch notebook layer delete 2 --commit      # the active layer and its ink
kobo-touch notebook menu hide                    # toolbar off, no tap
kobo-touch notebook save                         # write the file now
kobo-touch notebook close                        # save and leave, like Back
kobo-touch notebook list                         # notebook files on the Kobo
```

- Stroke points are screen pixels, the same as everywhere else. Strokes of
  all layers come back together; the notebook does not say which layer a
  stroke is on (use `ink select --layer N` for that).
- `page clear`, `page delete` and `layer delete` only describe what they
  would do unless `--commit` is given. The plugin backs the notebook up
  first and the reply names the backup. Never use them on the owner's pages
  unless asked.
- Opening a notebook still needs taps: `notebook list`, then tap it in
  My Notebooks.

## Safety behaviour you can rely on

- **Nothing is drawn without `--commit`.**
- **A real touch stops the drawing.** If the owner touches the screen, the
  bridge lifts its pen and reports `interrupted`.
  What was drawn stays; `undo --last` removes it.
- **The wrong tool is never used.** Every stroke request names the tool it
  expects; if the notebook's tool is different (for example the owner just
  flipped the pen to its eraser end) the request is refused with
  `tool-guard`.
- **Only the open notebook page is touched**, and only inside it. Requests
  are refused when no notebook is showing or a menu or dialog is open.
- **A commit is checked against the notebook's own stroke count.** Pen
  strokes go out up to 400 at a time, and after each request the page's
  count must have risen by exactly that many. `"verified": true` with
  `"verified_by": "notebook stroke count"` means every stroke is in the
  notebook. If a count ever comes up short, a screenshot shows which strokes
  are missing and only those are sent again; if they still will not take,
  the drawing stops with `strokes-dropped`. (With an older plugin that cannot
  count, every 90 strokes are checked on a screenshot instead.)
- **`undo --last` checks before and after.** It refuses if the page's stroke
  count or its look changed since the drawing (`page-changed`), and it
  confirms the result by count and against the screenshot taken before the
  drawing. **It only works for small drawings**: the notebook's undo history
  is short and not a fixed length (of a 400-stroke drawing, 52 strokes could
  be undone; after a 1,963-stroke sheet, 1,570 were still there). It undoes
  in steps of 50 and stops as soon as a step removes nothing. Up to 150 leftover strokes are removed with the
  object eraser, only at spots that were blank before. Beyond that it stops
  with `not-fully-removed` and says how many strokes are left; ask the owner
  how to clear them (lasso, select all, Delete).

## Errors

Commands print `{"ok": false, "error": ..., "hint": ...}` and exit non-zero.

| `error` | Meaning |
|---|---|
| `no-bridge` | The plugin is not running (not installed, or Nickel is restarting). |
| `ssh-failed`, `ssh-timeout`, `timeout` | The Kobo is asleep or off Wi-Fi. Only the owner can wake it. |
| `no-open-notebook`, `not-usable` | No notebook page is showing, or a menu or dialog covers it. |
| `tool-guard` | The notebook's tool is not the one requested, or the physical pen state changed. Run `ink look` and retry. |
| `interrupted` | The owner touched the Kobo; drawing stopped. |
| `busy` | Another drawing is running. |
| `strokes-dropped` | The notebook stopped accepting strokes (too busy a page). What is confirmed stays on the page. |
| `page-changed`, `not-fully-removed` | From `undo --last`; see above. |
| `engine-busy` | The notebook is still processing earlier ink. Wait a few seconds and repeat the command. |
| `no-such-page`, `no-such-layer` | That page or layer number does not exist; `ink page` and `ink layer list` show what does. |
| `unexpected-page-size` | The Kobo reports a page that is not 1404 × 1872 at 0,0. Nothing was drawn. |
| `unavailable` | The plugin on the Kobo is too old for this command, or the firmware is unsupported. |
| `unknown-background` | No template with that id; `notebook background list` shows them. |
| `background-failed` | The Kobo could not set that template; the detail says why. |
| `unknown-image`, `image-failed`, `bad-image` | The Kobo could not composite or apply that image; check the file, `--box` (inside 1404 × 1872), `--fit` and `--blend`. |
| `upload-failed` | The image did not reach the Kobo intact. |

## Limits

- One page at a time: the page that is showing. Turn pages with `ink page`.
- Speed (measured): a 423-stroke diagram takes 20 to 30 s and a full
  1,963-stroke sheet 2 minutes, verification included. `estimated_seconds` in
  every preview accounts for how full the page already is.
- Never turn pages, change layers or undo while the notebook is still busy:
  the Kobo once rebooted during a page turn sent straight after 1,963 undo
  steps and eraser strokes. The commands above wait for you; a raw
  `kobo-touch swipe` does not.
- A mark shorter than about 3 px is drawn as a tiny loop, because the
  notebook turns such a stroke into a speck that can hardly be seen or erased.
- Text is drawn as strokes, not inserted as typed text.
- Kobo adds a new blank page when the last page of a notebook gets ink.
