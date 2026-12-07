"""kobo-touch ink: draw and write on the open Kobo notebook page.

    kobo-touch ink look [OUT.png]          screenshot + page/tool state (start here)
    kobo-touch ink draw FILE.svg           preview an SVG on the page   (add --commit to ink it)
    kobo-touch ink write "TEXT"            preview handwriting-style text (add --commit)
    kobo-touch ink strokes FILE.json       preview raw polylines        (add --commit)
    kobo-touch ink tool NAME               switch the notebook tool (pen types, erasers, lasso)
    kobo-touch ink page [next|prev|N]      show or turn the page (no swiping)
    kobo-touch ink layer [list|add|select N]   the page's layers; new ink goes to the active one
    kobo-touch ink select [SELECTOR]       inspect strokes/bbox programmatically (--show / --clear)
    kobo-touch ink move [SELECTOR] --dx DX --dy DY | --to X,Y | --center-to X,Y
                                           (part of a page's ink is moved through the clipboard: exact, styles kept)
    kobo-touch ink resize [SELECTOR] --scale S | --sx SX --sy SY | --to-box X,Y,W,H [--rotate DEG]
    kobo-touch ink delete [SELECTOR]       instant delete of box/polygon/circle/layer/--all
    kobo-touch ink copy [SELECTOR]         copy selection to clipboard (persists across pages)
    kobo-touch ink paste --at X,Y          paste clipboard at screen pixels (X,Y)
    kobo-touch ink duplicate [SELECTOR]    same-size copy on this page (--dx/--dy, --to or --center-to)
    kobo-touch ink restyle [SELECTOR]      change stroke shade/color/width (--shade/--color/--width-mm/--style)
    kobo-touch ink convert [SELECTOR]      convert selected ink (--state digital-edit|digital-publish|handwriting)
    kobo-touch notebook add-image IMAGE    composite an image over the current page's background
                                           (keeps template; current page only unless --apply-to-new-pages)
    kobo-touch notebook background ID|list change the notebook template (this page + new pages)
                                           (also: notebook page, notebook layer)
    kobo-touch notebook read strokes       every stroke: box + points (--detail N, --box, --out FILE)
    kobo-touch notebook read text|jiix|html|svg   recognised text / structured content, as the page type allows
    kobo-touch notebook page duplicate | move N | insert N | clear | delete   (clear/delete need --commit)
    kobo-touch notebook save | close       write the file now / save and leave the notebook
    kobo-touch notebook menu show|hide     the toolbar, without a tap
    kobo-touch notebook list               notebook files on the Kobo
    kobo-touch ink undo --last             remove the last committed drawing (verified)
    kobo-touch ink undo [N]                N plain history steps (also undoes the user's own strokes)
    kobo-touch ink redo [N]
    kobo-touch ink status                  page/tool state as JSON
    kobo-touch ink cancel                  stop a drawing that is running
    kobo-touch ink bench --commit          measure on a blank scratch page: strokes landed, strokes per second

Placement (draw/write/strokes), in screen pixels - the same pixels as screenshots and taps:
    --box X,Y,W,H     area to fit the drawing into (default: the safe box 54,100,1296,1670
                      of the 1404x1872 page, clear of the title line and the page counter)
    --margin PX       use the whole page minus this margin instead
    --at X,Y          (write) top-left corner of the text
Pen:
    --pen NAME        ballpoint (default) | fountain | calligraphy | brush | highlighter
    --size 0..4|auto  pen size; auto (default for draw) follows each SVG stroke-width
    --shade 0..4      pen shade: 0 black (default) .. 4 lightest gray
SVG fills (draw):
    --fill hatch|outline|none    hatch = shade filled shapes by darkness (default)
    --no-occlude      keep lines that a later filled shape would cover
Text (write):
    --height PX|mm    capital-letter height (default 5mm)   --width PX  wrap width
    --font sans|script|cursive|serif|bold                  --align left|center|right
Raw strokes:
    --tool NAME       any pen, or eraser-object | eraser-brush | lasso
Programmatic selection (select/move/resize/delete/copy/duplicate/restyle/convert; no UI lasso):
    --box X,Y,W,H|safe   select strokes in rectangle (screen pixels or mm/cm/in)
    --polygon X0,Y0,...  select strokes in polygon (flat pairs or JSON [[x,y],...])
    --circle CX,CY,R     select strokes in circle
    --layer N            select whole layer N, or intersect with --box/--polygon/--circle
    --all                select every stroke on the showing page
    --current            use the notebook's current UI selection
    --no-adjust          do not expand partial strokes to whole stroke boundaries
Output:
    --preview FILE    where to save the preview / result image
    --commit          actually ink it (without this nothing touches the Kobo's page)
    --keep-tool       leave the pen used selected instead of restoring the user's tool
    --offline         preview on a blank page without contacting the Kobo

Lengths accept a unit suffix: 12mm, 1.5cm, 0.5in (the Elipsa 2E is 227 px per inch).
Every command prints one JSON object. See docs/INK.md for the agent guide.
"""
import hashlib
import json
import os
import subprocess
import sys
import time

from . import bridge, font, render, svg
from . import geometry as geo

PPI = 227.0
TOOLS = {"eraser-object": 1, "eraser-brush": 2, "highlighter": 3, "ballpoint": 4, "fountain": 5,
         "calligraphy": 6, "brush": 7, "lasso": 8}
TOOL_NAMES = {v: k for k, v in TOOLS.items()}
ALIASES = {"pen": "ballpoint", "eraser": "eraser-object", "select": "lasso", "pencil": "ballpoint"}
PENS = ("ballpoint", "fountain", "calligraphy", "brush", "highlighter")
STATE_DIR = os.path.expanduser("~/.cache/kobo-ink")
# The notebook page on the Elipsa 2E. It never changes: the page fills the
# screen with the toolbar open or closed (measured on two notebooks), and
# Session.page_rect refuses to go on if the Kobo ever reports otherwise.
PAGE_W, PAGE_H = 1404, 1872
DEFAULT_PAGE = {"x": 0, "y": 0, "w": PAGE_W, "h": PAGE_H}
# Where drawings go by default (x, y, width, height): clear of the template's
# title line and the toolbar arrow at the top, and of Kobo's page counter at
# the bottom. Ink outside it is allowed; it just may sit under those.
SAFE_BOX = (54, 100, 1296, 1670)
# Rendered line width in pixels of each ballpoint size index (measured on the device).
SIZE_PX = [1.2, 2.0, 3.0, 4.0, 5.0]


class UsageError(Exception):
    pass


def length(text):
    text = str(text).strip().lower()
    for suffix, factor in (("mm", PPI / 25.4), ("cm", PPI / 2.54), ("in", PPI), ("px", 1.0)):
        if text.endswith(suffix):
            return float(text[:-len(suffix)]) * factor
    return float(text)


def tool_id(name):
    name = ALIASES.get(name, name)
    if name not in TOOLS:
        raise UsageError(f"unknown tool '{name}' (have: {', '.join(sorted(TOOLS))})")
    return TOOLS[name]


def describe(status):
    """Bridge status with names an agent can act on."""
    out = {"notebook_open": bool(status.get("notebook"))}
    if not status.get("notebook"):
        out["reason"] = status.get("reason", "unknown")
        out["hint"] = "Open a notebook page on the Kobo first (My Notebooks, then tap a notebook)."
        return out
    page = status["page"]
    pen = status.get("pen", {})
    out.update({
        "page": {"x": page["x"], "y": page["y"], "width": page["w"], "height": page["h"],
                 "width_mm": round(page["w"] / PPI * 25.4, 1), "height_mm": round(page["h"] / PPI * 25.4, 1),
                 "px_per_mm": round(PPI / 25.4, 3)},
        "safe_box": {"x": SAFE_BOX[0], "y": SAFE_BOX[1], "width": SAFE_BOX[2], "height": SAFE_BOX[3]},
        "page_number": status.get("page_number") or status.get("page_label", ""),
        "page_count": status.get("page_count"),
        "strokes_on_page": status.get("ink_strokes"),
        "notebook_file_present": status.get("file_present"),
        "background": status.get("background"),
        "notebook_template": status.get("notebook_template"),
        "notebook_file": status.get("file", ""),
        "active_tool": TOOL_NAMES.get(status.get("active_tool"), str(status.get("active_tool"))),
        "pen": {"type": TOOL_NAMES.get(pen.get("tool"), str(pen.get("tool"))),
                "size": pen.get("size_index"), "shade": pen.get("color_index")},
        "highlighter": {"size": status.get("highlighter", {}).get("size_index"),
                        "shade": status.get("highlighter", {}).get("color_index")},
        "eraser_type": TOOL_NAMES.get(status.get("eraser_tool"), str(status.get("eraser_tool"))),
        "lasso_available": bool(status.get("lasso_available")),
        "programmatic_selection": bool((status.get("can") or {}).get("selection")),
        "menu_open": bool(status.get("menu_open")),
        "busy": bool(status.get("busy")),
    })
    if status.get("stylus_tool") != status.get("last_stylus_tool"):
        out["warning"] = ("The physical pen was last used with a different end than the notebook saw. "
                          "Drawing is refused until the user touches the pen tip to the page once.")
    if out["menu_open"]:
        out["hint"] = "A menu or dialog is open on the Kobo; close it (tap an empty area) before drawing."
    return out


class Options:
    def __init__(self, argv, flags, values):
        self.positional = []
        self.flags = set()
        self.values = {}
        i = 0
        while i < len(argv):
            arg = argv[i]
            if arg in flags:
                self.flags.add(arg)
            elif arg in values:
                if i + 1 >= len(argv):
                    raise UsageError(f"{arg} needs a value")
                self.values[arg] = argv[i + 1]
                i += 1
            elif arg.startswith("--"):
                raise UsageError(f"unknown option {arg}")
            else:
                self.positional.append(arg)
            i += 1

    def get(self, name, default=None):
        return self.values.get(name, default)


def read_source(path):
    if path == "-":
        return sys.stdin.read()
    with open(path, encoding="utf-8") as f:
        return f.read()


def parse_box(text, what="--box"):
    parts = [p for p in str(text).replace("x", ",").split(",") if p.strip()]
    if len(parts) != 4:
        raise UsageError(f"{what} wants X,Y,W,H")
    return tuple(length(p) for p in parts)


class Session:
    """One CLI invocation: lazily fetched device state plus the screenshot hook."""

    def __init__(self, screenshot, offline=False):
        self.screenshot = screenshot
        self.offline = offline
        self._status = None

    def status(self, refresh=False):
        if self.offline:
            return {"notebook": True, "page": dict(DEFAULT_PAGE), "active_tool": 4, "offline": True,
                    "pen": {"tool": 4, "size_index": 2, "color_index": 0}}
        if self._status is None or refresh:
            self._status = bridge.status()
        return self._status

    def page_rect(self):
        status = self.status()
        if not status.get("notebook"):
            raise bridge.BridgeError("no-open-notebook",
                                     "open a notebook page on the Kobo first", {"status": status})
        p = status["page"]
        if not status.get("offline") and (p["x"], p["y"], p["w"], p["h"]) != (0, 0, PAGE_W, PAGE_H):
            raise bridge.BridgeError(
                "unexpected-page-size",
                f"the page is {p['w']}x{p['h']} at {p['x']},{p['y']}, not {PAGE_W}x{PAGE_H} at 0,0", {"status": status})
        # 4 px inside the page: the bridge rejects any point outside it.
        return (p["x"] + 4, p["y"] + 4, p["x"] + p["w"] - 5, p["y"] + p["h"] - 5)

    def capture(self, path):
        if self.offline or not self.screenshot:
            return None
        self.screenshot(path)
        return path


def default_path(name):
    os.makedirs(STATE_DIR, exist_ok=True)
    return os.path.join(STATE_DIR, name)


def estimate_seconds(strokes, points, on_page=0):
    """Drawing time, from measurements on the Elipsa 2E.

    A stroke costs about 21 ms on an empty page and 0.024 ms more for every
    stroke already on it (47 strokes/s empty, 9 strokes/s at 3,800 strokes);
    a point costs about 1.2 ms.
    """
    average_on_page = on_page + strokes / 2.0
    return strokes * (0.021 + 0.000024 * average_on_page) + points * 0.0012


def plan_summary(inks, page, on_page=0):
    points = sum(len(i.points) for i in inks)
    box = geo.bbox([p for i in inks for p in i.points]) if inks else (0, 0, 0, 0)
    return {
        "strokes": len(inks),
        "points": points,
        "bbox": {"x": box[0], "y": box[1], "width": box[2] - box[0], "height": box[3] - box[1]},
        "inside_page": all(page[0] <= p[0] <= page[2] and page[1] <= p[1] <= page[3]
                           for i in inks for p in i.points),
        "estimated_seconds": round(estimate_seconds(len(inks), points, on_page) + 3, 1),
    }


def preview(session, inks, target, path):
    """Screenshot (or blank page) with the planned ink drawn over it."""
    base = default_path("before.png")
    canvas = None
    existing = None
    if session.capture(base):
        try:
            w, h, pixels = render.read_png(base)
            canvas = render.Canvas(w, h, pixels)
            if inks:
                existing = canvas.ink_fraction(geo.bbox([p for i in inks for p in i.points]))
        except (ValueError, OSError):
            canvas = None
    if canvas is None:
        canvas = render.Canvas(DEFAULT_PAGE["w"], DEFAULT_PAGE["h"])
    for ink in inks:
        tone = 0 if ink.kind != "erase" else 170
        canvas.polyline(ink.points, max(1, int(round(ink.width))), tone)
    if target:
        canvas.rect(target[0], target[1], target[0] + target[2], target[1] + target[3])
    canvas.save(path)
    return existing


def size_bucket(width):
    best = 0
    for index, px in enumerate(SIZE_PX):
        if abs(px - width) < abs(SIZE_PX[best] - width):
            best = index
    return best


def group_jobs(inks, pen, size, shade):
    """[(tool request, [point lists])] in drawing order, one group per pen size."""
    jobs = []
    for ink in inks:
        index = size_bucket(ink.width) if size == "auto" else int(size)
        # Black unless asked otherwise, whatever shade the owner last used.
        request = {"op": "tool", "tool": TOOLS[pen], "size_index": index,
                   "color_index": int(shade) if shade is not None else 0}
        if jobs and jobs[-1][0] == request:
            jobs[-1][1].append(ink.points)
        else:
            jobs.append((request, [ink.points]))
    # Fewer tool switches: merge groups of the same size, keeping first-seen order.
    merged = {}
    order = []
    for request, strokes in jobs:
        key = json.dumps(request, sort_keys=True)
        if key not in merged:
            merged[key] = (request, [])
            order.append(key)
        merged[key][1].extend(strokes)
    return [merged[key] for key in order]


def restore_tool(before):
    tool = before.get("active_tool")
    if tool is None or before.get("offline"):
        return
    request = {"op": "tool", "tool": tool}
    if 4 <= tool <= 7:
        request.update(size_index=before["pen"]["size_index"], color_index=before["pen"]["color_index"])
    try:
        bridge.call(request)
    except bridge.BridgeError:
        pass


UNDO_BATCH = 50          # undo steps between two stroke-count checks in 'undo --last'
ERASE_SWEEP_LIMIT = 150  # most leftover strokes 'undo --last' will clean up with the eraser
SEND_CHUNK = 400         # strokes per request: bounds each request's time and gives a count check


def send_strokes(tool, strokes, on_page=0, counted=None):
    """Send polylines in chunks; returns strokes sent. Raises BridgeError.

    `counted`, when given, collects one (sent, landed) pair per chunk, where
    landed is how far the notebook's own stroke count rose (None when the
    bridge cannot count).
    """
    sent = 0
    chunk, points = [], 0
    chunks = []
    for stroke in strokes:
        flat = [v for p in stroke for v in p]
        if chunk and (points + len(stroke) > 60000 or len(chunk) >= SEND_CHUNK):
            chunks.append(chunk)
            chunk, points = [], 0
        chunk.append(flat)
        points += len(stroke)
    if chunk:
        chunks.append(chunk)
    for chunk in chunks:
        count = sum(len(s) for s in chunk) // 2
        request = {"op": "strokes", "tool": tool, "strokes": chunk, "count": counted is not None}
        try:
            reply = bridge.call(request, timeout=60 + 3 * estimate_seconds(len(chunk), count, on_page + sent))
        except bridge.BridgeError as error:
            if error.error in ("timeout", "ssh-timeout"):
                # The request was given up on, but the Kobo may still be
                # drawing it. Stop that, so nothing draws behind our back.
                try:
                    bridge.call({"op": "cancel"}, timeout=15)
                except bridge.BridgeError:
                    pass
            error.strokes_sent = sent + error.reply.get("strokes_sent", 0)
            raise
        done = reply.get("strokes_sent", len(chunk))
        if counted is not None:
            counts = reply.get("ink_counts") or []
            before = reply.get("ink_before", -1)
            landed = counts[-1] - before if counts and before >= 0 and counts[-1] >= 0 else None
            counted.append((done, landed))
        sent += done
    return sent


VERIFY_CHUNK = 90        # strokes between two on-screen checks, when the notebook cannot count
VERIFY_TRIES = 4


def send_verified(session, tool, strokes, progress):
    """Send pen strokes and confirm that every one of them is on the page.

    The notebook's own stroke count is the check: after each request of up to
    400 strokes the count must have risen by exactly that many. Across 13,000
    counted test strokes on two scratch notebooks none was lost, so this
    normally costs nothing. If a
    count ever comes up short, a screenshot shows which strokes of that
    request are missing and only those are sent again.

    With a plugin that cannot count, every batch of 90 is checked on a
    screenshot instead (slower, and blind to marks under 3 px).
    Returns the strokes confirmed on the page.
    """
    status = session.status(refresh=True)
    if (status.get("can") or {}).get("ink_count") and status.get("ink_strokes") is not None:
        return send_counted(session, tool, strokes, progress, status["ink_strokes"])
    confirmed = []
    shot = default_path("verify.png")
    for start in range(0, len(strokes), VERIFY_CHUNK):
        pending = strokes[start:start + VERIFY_CHUNK]
        for attempt in range(VERIFY_TRIES):
            try:
                send_strokes(tool, pending)
            except bridge.BridgeError as error:
                error.confirmed = confirmed
                raise
            time.sleep(0.5 + attempt * 2.0)
            if not session.capture(shot):
                confirmed.extend(pending)      # no screenshot available: cannot verify
                pending = []
                break
            canvas = render.load(shot)
            missing = [stroke for stroke in pending if not stroke_visible(canvas, stroke)]
            confirmed.extend(stroke for stroke in pending if stroke_visible(canvas, stroke))
            progress["resent"] += len(missing) if attempt + 1 < VERIFY_TRIES else 0
            pending = missing
            if not pending:
                break
        if pending:
            error = bridge.BridgeError(
                "strokes-dropped",
                f"{len(pending)} strokes did not appear on the page after {VERIFY_TRIES} tries")
            error.confirmed = confirmed
            raise error
    return confirmed


def send_counted(session, tool, strokes, progress, on_page):
    confirmed = []
    shot = default_path("verify.png")
    for start in range(0, len(strokes), SEND_CHUNK):
        pending = strokes[start:start + SEND_CHUNK]
        for attempt in range(VERIFY_TRIES):
            counted = []
            try:
                send_strokes(tool, pending, on_page + len(confirmed), counted)
            except bridge.BridgeError as error:
                error.confirmed = confirmed
                raise
            landed = sum(n for _, n in counted) if all(n is not None for _, n in counted) else None
            if landed is None or landed == len(pending):
                confirmed.extend(pending)
                pending = []
                break
            # The count is short (or long: someone else wrote). Find out which
            # strokes are missing by looking, and send only those again.
            time.sleep(0.5 + attempt * 2.0)
            if not session.capture(shot):
                break
            canvas = render.load(shot)
            missing = [stroke for stroke in pending if not stroke_visible(canvas, stroke)]
            confirmed.extend(stroke for stroke in pending if stroke_visible(canvas, stroke))
            progress["resent"] += len(missing)
            pending = missing
            if not pending:
                break
        if pending:
            error = bridge.BridgeError(
                "strokes-dropped",
                f"the notebook's stroke count came up short by {len(pending)} or fewer strokes "
                f"after {VERIFY_TRIES} tries")
            error.confirmed = confirmed
            raise error
    return confirmed


def commit(session, jobs, result, keep_tool, out_path, rollback=True):
    before = session.status(refresh=True)
    if not before.get("notebook"):
        raise bridge.BridgeError("no-open-notebook", "open a notebook page on the Kobo first")
    for name in ("last.json", "last-before.png", "last-after.png"):
        if os.path.exists(default_path(name)):
            os.remove(default_path(name))
    session.capture(default_path("last-before.png"))
    sent = 0
    drawn = []
    progress = {"resent": 0}
    started = time.time()
    failure = None
    try:
        for request, strokes in jobs:
            if request is not None:
                bridge.call(request)
                tool = request["tool"]
            else:
                tool = before["active_tool"]
            try:
                if rollback:
                    done = send_verified(session, tool, strokes, progress)
                    sent += len(done)
                    drawn.extend(done)
                else:
                    sent += send_strokes(tool, strokes)
                    drawn.extend(strokes)
            except bridge.BridgeError as error:
                if hasattr(error, "confirmed"):
                    sent += len(error.confirmed)
                    drawn.extend(error.confirmed)
                else:
                    partial = getattr(error, "strokes_sent", 0)
                    sent += partial
                    drawn.extend(strokes[:partial + 1])
                raise
    except bridge.BridgeError as error:
        failure = error
    finally:
        if not keep_tool and not session.status(refresh=True).get("menu_open"):
            restore_tool(before)
    result["committed"] = failure is None
    result["strokes_drawn"] = sent
    if rollback:
        after = session.status(refresh=True)
        counted = before.get("ink_strokes") is not None and after.get("ink_strokes") is not None
        if counted:
            result["strokes_on_page"] = {"before": before["ink_strokes"], "after": after["ink_strokes"]}
            result["verified"] = failure is None and after["ink_strokes"] - before["ink_strokes"] == sent
            result["verified_by"] = "notebook stroke count"
        else:
            result["verified"] = failure is None
            result["verified_by"] = "screenshot"
        result["strokes_resent"] = progress["resent"]
    result["seconds"] = round(time.time() - started, 1)
    time.sleep(0.8)
    if session.capture(out_path):
        result["screenshot"] = out_path
        if sent and rollback:
            session.capture(default_path("last-after.png"))
    # Only pen ink has a rollback record: an eraser or lasso stroke is not a
    # history step of its own, so "undo --last" must never be offered for it.
    if sent and rollback:
        with open(default_path("last.json"), "w") as f:
            after = session.status()
            json.dump({"count": sent, "time": time.time(), "strokes": drawn,
                       "ink_before": before.get("ink_strokes"), "ink_after": after.get("ink_strokes"),
                       "page": before.get("page_label", ""), "file": before.get("file", "")}, f)
        result["undo"] = "kobo-touch ink undo --last   (removes exactly this drawing)"
    if failure is not None:
        result["error"] = failure.error
        result["detail"] = failure.detail
        result["hint"] = HINTS.get(failure.error, "")
        result["state"] = describe(failure.reply.get("status", session.status(refresh=True)))
    return result


HINTS = {
    "no-bridge": "The KoboNotebookPlus plugin with the agent bridge is not running on the Kobo.",
    "no-open-notebook": "Open a notebook page on the Kobo first.",
    "not-usable": "A menu or dialog is open, or no notebook page is showing. Take a screenshot and close it.",
    "tool-guard": "The notebook's tool is not what was requested (the user may have used the pen). "
                  "Run 'kobo-touch ink look' and retry.",
    "strokes-dropped": "The notebook stopped accepting strokes, so drawing stopped. What is confirmed on the "
                       "page stays; 'ink undo --last' removes it. Try again with a simpler drawing.",
    "interrupted": "Drawing stopped early: someone touched the Kobo, or 'ink cancel' was run. What was "
                   "drawn so far stays; 'ink undo --last' removes it.",
    "busy": "Another drawing is still running; wait or run 'kobo-touch ink cancel'.",
    "point-outside-page": "A point fell outside the page; use a --box inside the page.",
    "timeout": "The Kobo did not reply in time; it may be asleep.",
    "no-such-page": "That page does not exist; 'ink page' shows the page count.",
    "no-such-layer": "That layer does not exist; 'ink layer list' shows the page's layers.",
    "layer-failed": "The notebook refused the layer change; the detail says why.",
    "unavailable": "The plugin on the Kobo does not offer this (older build, or unsupported firmware).",
    "unexpected-page-size": "The page is not where this tool expects it; nothing was drawn.",
    "unknown-background": "No template with that id is registered; 'notebook background list' shows them.",
    "background-failed": "The Kobo could not set that template; the detail says why.",
    "bad-background": "Use 'notebook background' for templates only, and 'notebook add-image' for images.",
    "unknown-image": "No stored page image with that id; pass the image file path to 'notebook add-image'.",
    "image-failed": "The Kobo could not composite or apply that image; the detail says why.",
    "bad-image": "Check the image file, --box (inside 1404x1872), --fit and --blend options.",
    "upload-failed": "The image did not reach the Kobo intact; try again.",
    "confirm-required": "This removes content; repeat with --commit.",
    "last-page": "A notebook keeps at least one page; clear it instead.",
    "last-page-not-blank": "The notebook's last page is not blank, so there is no spare page to insert.",
    "page-failed": "The notebook refused the page change; the detail says why.",
    "read-failed": "The notebook engine could not export this page; the detail says why.",
    "too-large": "The export is larger than 1 MiB; read strokes with --box, or jiix without --with-strokes.",
    "storage-unmounted": "The Kobo's storage is connected to a computer; eject it first.",
    "nothing-pasted": "Nothing was added to the page: the clipboard was empty, or the copy took nothing.",
    "transform-noop": "The notebook accepted the request but nothing moved.",
    "partial-group": "The notebook moves whole ink groups (ink drawn together). The selection covers only "
                     "part of a group, so the move was undone. Select the whole group ('notebook read jiix' "
                     "lists groups), or delete and redraw the part.",
    "save-failed": "The notebook could not be saved. If 'notebook_file_present' is false the file was left "
                   "as NAME.nebo~: stop, leave the notebook, and rename it back over SSH.",
    "engine-busy": "The notebook is still processing earlier ink. Wait a few seconds and run the command again.",
    "no-lasso": "This notebook has no lasso tool (older notebook format).",
    "empty-selection": "No strokes matched that box/polygon/circle/layer. Check coordinates with 'ink select'.",
    "bad-selector": "Specify --box X,Y,W,H, --polygon ..., --circle CX,CY,R, --layer N, --all, or --current.",
    "bad-transform": "Check --dx/--dy, --to, --center-to, --scale/--sx/--sy, --to-box, --rotate, and --anchor.",
    "transform-failed": "The notebook backend refused the transform; check coordinates and scale.",
    "erase-failed": "The notebook could not erase that selection.",
    "copy-failed": "The notebook could not copy that selection.",
    "paste-failed": "Clipboard is empty, or this notebook backend does not support paste (use 'ink duplicate' on the same page).",
    "duplicate-failed": "The notebook could not duplicate that selection.",
    "style-failed": "The notebook could not apply that style CSS to the selection.",
    "convert-failed": "The notebook could not convert that selection (nothing convertible or unsupported part type).",
}


def finish_plan(session, opts, inks, target, result, jobs_builder, rollback=True):
    page = session.page_rect()
    result.update(plan_summary(inks, page, session.status().get("ink_strokes") or 0))
    if not inks:
        result["error"] = "nothing-to-draw"
        result["hint"] = "The input produced no visible strokes inside the page."
        return result
    out_path = opts.get("--preview") or default_path(
        "after.png" if "--commit" in opts.flags else "preview.png")
    if "--commit" not in opts.flags:
        existing = preview(session, inks, target, out_path)
        result["committed"] = False
        result["preview"] = out_path
        if existing is not None:
            result["existing_ink_in_bbox"] = round(existing, 4)
            if existing > 0.01:
                result["warning"] = ("There is already ink where this would be drawn. "
                                     "Look at the preview and move it with --box if they collide.")
        result["next"] = "Look at the preview image. If it is right, run the same command with --commit."
        return result
    if session.offline:
        raise UsageError("--commit cannot be combined with --offline")
    return commit(session, jobs_builder(), result, "--keep-tool" in opts.flags, out_path, rollback)


PLACE_VALUES = ("--box", "--margin", "--pen", "--size", "--shade", "--preview", "--step")
PLACE_FLAGS = ("--commit", "--keep-tool", "--offline")


def default_box(session, opts):
    page = session.page_rect()
    if opts.get("--box"):
        return parse_box(opts.get("--box"))
    if opts.get("--margin"):
        margin = length(opts.get("--margin"))
        return (page[0] + margin, page[1] + margin, page[2] - page[0] - 2 * margin, page[3] - page[1] - 2 * margin)
    return SAFE_BOX


def pen_options(opts, default_size):
    pen = ALIASES.get(opts.get("--pen", "ballpoint"), opts.get("--pen", "ballpoint"))
    if pen not in PENS:
        raise UsageError(f"--pen must be one of {', '.join(PENS)}")
    size = opts.get("--size", default_size)
    if size != "auto" and not (size.isdigit() and 0 <= int(size) <= 4):
        raise UsageError("--size must be 0..4 or auto")
    shade = opts.get("--shade")
    if shade is not None and not (shade.isdigit() and 0 <= int(shade) <= 4):
        raise UsageError("--shade must be 0..4")
    return pen, size, shade


def cmd_draw(session, argv):
    opts = Options(argv, PLACE_FLAGS + ("--no-occlude",), PLACE_VALUES + ("--fill",))
    if len(opts.positional) != 1:
        raise UsageError("draw wants one SVG file (or - for stdin)")
    fill = opts.get("--fill", "hatch")
    if fill not in ("hatch", "outline", "none"):
        raise UsageError("--fill must be hatch, outline or none")
    pen, size, shade = pen_options(opts, "auto")
    document = svg.parse(read_source(opts.positional[0]))
    target = default_box(session, opts)
    inks, stats = svg.to_strokes(document, target, session.page_rect(), step=length(opts.get("--step", "3")),
                                 fill=fill, occlude="--no-occlude" not in opts.flags)
    result = {"command": "draw", "svg_shapes": stats["shapes"], "hatched_fills": stats["hatched"],
              "scale": round(stats["scale"], 3), "pen": pen}
    if document.warnings:
        result["svg_warnings"] = sorted(set(document.warnings))
    return finish_plan(session, opts, inks, target, result, lambda: group_jobs(inks, pen, size, shade))


def cmd_write(session, argv):
    opts = Options(argv, PLACE_FLAGS, PLACE_VALUES + ("--at", "--height", "--width", "--font", "--align",
                                                      "--line-spacing"))
    if len(opts.positional) != 1:
        raise UsageError('write wants one quoted text argument (or - for stdin)')
    text = sys.stdin.read() if opts.positional[0] == "-" else opts.positional[0]
    text = text.replace("\\n", "\n").strip("\n")
    pen, size, shade = pen_options(opts, "1")
    page = session.page_rect()
    cap = length(opts.get("--height", "5mm"))
    align = opts.get("--align", "left")
    if opts.get("--box"):
        bx, by, bw, bh = parse_box(opts.get("--box"))
        x, y, width = bx, by, bw
    else:
        at = opts.get("--at")
        if at:
            parts = at.split(",")
            if len(parts) != 2:
                raise UsageError("--at wants X,Y")
            x, y = length(parts[0]), length(parts[1])
        else:
            x, y = page[0] + 90.0, page[1] + 220.0
        width = length(opts.get("--width")) if opts.get("--width") else page[2] - 90.0 - x
    lines, box = font.layout(text, x, y, cap, opts.get("--font", "sans"), width=width, align=align,
                             line_spacing=float(opts.get("--line-spacing", "1.0")))
    step = length(opts.get("--step", "3"))
    inks = []
    clipped = False
    pen_width = SIZE_PX[int(size)] if size != "auto" else 2.0
    for line in lines:
        pieces = geo.clip_to_rect(geo.resample(line, step), page)
        if len(pieces) != 1 or len(pieces[0]) != len(geo.resample(line, step)):
            clipped = clipped or geo.bbox(line)[3] > page[3] or geo.bbox(line)[2] > page[2]
        for piece in pieces:
            pixels = geo.visible_mark(piece)
            if len(pixels) > 1:
                inks.append(svg.Ink(pixels, pen_width, 0.0, "text"))
    result = {"command": "write", "pen": pen, "font": opts.get("--font", "sans"),
              "text_box": {"x": round(box[0]), "y": round(box[1]), "width": round(box[2] - box[0]),
                           "height": round(box[3] - box[1])},
              "next_line_y": round(box[3] + cap * 0.6)}
    if clipped:
        result["warning"] = "The text does not fit on the page and was cut off; use a smaller --height or less text."
    target = (box[0], box[1], box[2] - box[0], box[3] - box[1])
    return finish_plan(session, opts, inks, target, result,
                       lambda: group_jobs(inks, pen, "1" if size == "auto" else size, shade))


def cmd_strokes(session, argv):
    opts = Options(argv, PLACE_FLAGS, PLACE_VALUES + ("--tool",))
    if len(opts.positional) != 1:
        raise UsageError("strokes wants one JSON file (or - for stdin)")
    data = json.loads(read_source(opts.positional[0]))
    if isinstance(data, dict):
        data = data.get("strokes", [])
    page = session.page_rect()
    tool_name = ALIASES.get(opts.get("--tool") or opts.get("--pen", "ballpoint"),
                            opts.get("--tool") or opts.get("--pen", "ballpoint"))
    tool = tool_id(tool_name)
    step = length(opts.get("--step", "3"))
    inks = []
    kind = "erase" if tool in (1, 2, 8) else "line"
    size = opts.get("--size", "2")
    for stroke in data:
        if stroke and not isinstance(stroke[0], (list, tuple)):
            stroke = list(zip(stroke[0::2], stroke[1::2]))
        points = [(float(p[0]), float(p[1])) for p in stroke]
        if len(points) == 1:
            points = points * 2
        for piece in geo.clip_to_rect(geo.resample(points, step), page):
            pixels = geo.to_pixels(piece)
            if pixels:
                inks.append(svg.Ink(pixels if len(pixels) > 1 else pixels * 2,
                                    SIZE_PX[int(size)] if size != "auto" else 2.0, 0.0, kind))
    result = {"command": "strokes", "tool": tool_name}

    def jobs():
        if tool_name in PENS:
            _, size_opt, shade = pen_options(opts, "2")
            return group_jobs(inks, tool_name, size_opt, shade)
        return [({"op": "tool", "tool": tool}, [i.points for i in inks])]

    if tool == TOOLS["lasso"]:
        opts.flags.add("--keep-tool")     # the selection only lives while the lasso is active
    return finish_plan(session, opts, inks, None, result, jobs, rollback=tool_name in PENS)


def cmd_tool(session, argv):
    opts = Options(argv, (), ("--size", "--shade"))
    if len(opts.positional) != 1:
        raise UsageError(f"tool wants a name: {', '.join(sorted(TOOLS))}")
    request = {"op": "tool", "tool": tool_id(opts.positional[0])}
    if opts.get("--size") is not None:
        request["size_index"] = int(opts.get("--size"))
    if opts.get("--shade") is not None:
        request["color_index"] = int(opts.get("--shade"))
    reply = bridge.call(request)
    return {"command": "tool", "ok": True, "state": describe(reply["status"])}


def wait_idle(timeout=90.0):
    """Wait until the notebook engine has finished its pending work.

    Page turns, layer changes and history steps are only sent to an idle
    engine: on 2026-12-01 the Kobo rebooted during a page turn sent while the
    engine was still digesting 1,963 undo steps and 1,963 eraser strokes.
    Raises `engine-busy` if it does not settle in time.
    """
    deadline = time.time() + timeout
    while True:
        status = bridge.status()
        if status.get("engine_idle", True) and not status.get("busy"):
            return status
        if time.time() > deadline:
            raise bridge.BridgeError("engine-busy", "the notebook is still working; nothing was changed",
                                     {"status": status})
        time.sleep(0.5)


def history_steps(op, count):
    done = 0
    while done < count:
        batch = min(200, count - done)
        wait_idle()
        bridge.call({"op": op, "count": batch}, timeout=60 + batch)
        done += batch
    wait_idle()
    return done


def stroke_visible(canvas, stroke):
    """True when most sample points of the stroke are dark on the screenshot."""
    samples = stroke[::max(1, len(stroke) // 12)]
    dark = 0
    for x, y in samples:
        found = False
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                xx, yy = int(x) + dx, int(y) + dy
                if 0 <= xx < canvas.width and 0 <= yy < canvas.height \
                        and canvas.pixels[yy * canvas.width + xx] < 150:
                    found = True
        dark += found
    return dark >= 0.6 * len(samples)


def clear_spot(canvas, x, y, radius=16):
    """True when the screenshot has no ink within `radius` of (x, y).

    Ink is near black. Paper templates (dot grids, rulings) are printed in
    gray, 140 and lighter in screenshots, and do not count.
    """
    x0, y0 = max(0, int(x) - radius), max(0, int(y) - radius)
    x1, y1 = min(canvas.width, int(x) + radius), min(canvas.height, int(y) + radius)
    for yy in range(y0, y1):
        if min(canvas.pixels[yy * canvas.width + x0:yy * canvas.width + x1]) < 120:
            return False
    return True


def page_only(canvas):
    """A copy with Nickel's own page counter and progress bar blanked.

    They sit on top of the page and change by themselves (Kobo appends a page
    when the last one gets ink), so they must not count as page content.
    """
    copy = render.Canvas(canvas.width, canvas.height, bytearray(canvas.pixels))
    w, h = canvas.width, canvas.height
    for x0, y0, x1, y1 in ((w * 0.36, h - 100, w * 0.64, h - 16), (0, h - 24, w, h)):
        for y in range(int(y0), int(y1)):
            copy.pixels[y * w + int(x0):y * w + int(x1)] = b"\xff" * (int(x1) - int(x0))
    return copy


def undo_last(session, opts):
    """Remove the last committed drawing, and prove it by comparing screenshots."""
    last_file = default_path("last.json")
    before_file, after_file = default_path("last-before.png"), default_path("last-after.png")
    if not os.path.exists(last_file):
        raise UsageError("no committed drawing is recorded; use 'ink undo N' for N history steps")
    with open(last_file) as handle:
        record = json.load(handle)
    strokes = [[tuple(p) for p in stroke] for stroke in record["strokes"]]
    count = record["count"]
    result = {"command": "undo", "strokes": count}
    status = session.status(refresh=True)
    if not status.get("notebook") or status.get("menu_open"):
        raise bridge.BridgeError("not-usable", "the notebook page is not showing", {"status": status})
    ink_before, ink_after, ink_now = record.get("ink_before"), record.get("ink_after"), status.get("ink_strokes")
    counted = None not in (ink_before, ink_after, ink_now)
    if counted and ink_now != ink_after and "--force" not in opts.flags:
        result.update(ok=False, error="page-changed",
                      hint=f"The page held {ink_after} strokes right after the drawing and holds {ink_now} now "
                           "(someone wrote or erased, or another page is showing). Undo would remove the wrong "
                           "strokes. Check with 'ink look'; add --force only if you are sure.")
        return result
    have_images = os.path.exists(before_file) and os.path.exists(after_file)
    now_file = default_path("now.png")
    if have_images and session.capture(now_file) and "--force" not in opts.flags:
        changed = render.difference(page_only(render.load(now_file)), page_only(render.load(after_file)))
        if changed > 0.0005:
            result.update(ok=False, error="page-changed",
                          hint="The page no longer looks as it did right after the drawing (someone wrote on "
                               "it, a menu is open, or another page is showing). Undo would remove the wrong "
                               "strokes. Check with 'ink look'; add --force only if you are sure.")
            return result
    if counted:
        # Undo in small batches and stop as soon as a batch removes nothing:
        # the notebook's history does not reach back through a big drawing,
        # and steps past its end only load the engine.
        remaining, at = count, ink_now
        while remaining > 0 and at > ink_before:
            batch = min(UNDO_BATCH, remaining, at - ink_before)
            history_steps("undo", batch)
            now = bridge.status().get("ink_strokes")
            if now is None or now >= at:
                break
            remaining -= at - now
            at = now
        result["undo_steps_that_removed_a_stroke"] = count - remaining
    else:
        history_steps("undo", count)
    time.sleep(0.8)
    out = opts.get("--preview") or default_path("after.png")
    session.capture(out)
    result["screenshot"] = out
    if not have_images:
        result["verified"] = False
        os.remove(last_file)
        return result
    # The whole page must match, not just the drawing's area: an undo that
    # went one step too far would show up somewhere else.
    before, current = page_only(render.load(before_file)), page_only(render.load(out))
    residue = render.difference(before, current)
    left_after_undo = None
    if counted:
        left_after_undo = (session.status(refresh=True).get("ink_strokes") or 0) - ink_before
        result["strokes_left_after_undo"] = left_after_undo
    if left_after_undo is not None and left_after_undo > ERASE_SWEEP_LIMIT:
        # Too much is left for an eraser sweep (a sweep of 1,963 taps removed
        # under a quarter of them and was followed by a device reboot).
        result.update(ok=False, verified=False, error="not-fully-removed", strokes_left=left_after_undo,
                      hint=f"The notebook's undo history did not reach back far enough: {left_after_undo} of "
                           f"{count} strokes are still on the page. Nothing else was tried. Ask the owner "
                           "whether to erase the rest by hand or with the lasso (select all, Delete).")
        return result
    if residue > 0.00005:
        # The notebook's undo history was shorter than the drawing (Kobo trims
        # it when it autosaves). Remove what is left with the object eraser,
        # touching only strokes of this drawing, at spots that were blank before.
        taps = []
        for stroke in strokes:
            if not stroke_visible(current, stroke):
                continue
            spot = next((p for p in stroke[len(stroke) // 2:] + stroke[:len(stroke) // 2]
                         if clear_spot(before, p[0], p[1])), None)
            if spot is not None:
                taps.append([spot, (spot[0] + 1, spot[1])])
        if taps:
            saved = dict(status)
            bridge.call({"op": "tool", "tool": TOOLS["eraser-object"]})
            try:
                send_strokes(TOOLS["eraser-object"], taps)
            finally:
                restore_tool(saved)
            wait_idle()
            session.capture(out)
            current = page_only(render.load(out))
            residue = render.difference(before, current)
            result["erased_leftovers"] = len(taps)
    result["verified"] = residue <= 0.00005
    if counted:
        left = (session.status(refresh=True).get("ink_strokes") or 0) - ink_before
        result["strokes_left"] = left
        result["verified"] = result["verified"] and left == 0
    if result["verified"]:
        os.remove(last_file)
    else:
        result["ok"] = False
        result["error"] = "not-fully-removed"
        result["hint"] = ("The page does not match the screenshot taken before the drawing: part of the drawing "
                          "is still there (where it overlaps older ink the eraser is not used), or something "
                          "else changed. Compare the screenshot with " + before_file + ".")
    return result


def cmd_history(session, argv, undo):
    opts = Options(argv, ("--last", "--force"), ("--preview",))
    if "--last" in opts.flags:
        if not undo:
            raise UsageError("--last only applies to undo")
        return undo_last(session, opts)
    count = int(opts.positional[0]) if opts.positional else 1
    if not 1 <= count <= 5000:
        raise UsageError("give a number of history steps between 1 and 5000")
    done = history_steps("undo" if undo else "redo", count)
    result = {"command": "undo" if undo else "redo", "ok": True, "steps": done,
              "note": "History steps cover the user's own strokes too; prefer 'undo --last' for agent drawings."}
    time.sleep(0.8)
    out = opts.get("--preview") or default_path("after.png")
    if session.capture(out):
        result["screenshot"] = out
    return result


def cmd_page(session, argv):
    """ink page [next|prev|N | duplicate | move N | insert N | clear | delete]: the showing page."""
    opts = Options(argv, ("--commit",), ("--preview",))
    if not opts.positional:
        return {"command": "page", "state": describe(session.status())}
    if opts.positional[0] in ("clear", "delete"):
        return page_destroy(session, opts)
    if opts.positional[0] == "insert":
        return page_insert(session, opts)
    if opts.positional[0] in ("duplicate", "move"):
        action = opts.positional[0]
        request = {"op": "page", "action": action}
        if action == "move":
            if len(opts.positional) != 2 or not opts.positional[1].isdigit() or int(opts.positional[1]) < 1:
                raise UsageError("page move wants the new page number, e.g. 'page move 3'")
            request["to"] = int(opts.positional[1])
        elif len(opts.positional) != 1:
            raise UsageError("page duplicate takes no argument")
        wait_idle()
        reply = bridge.call(request, timeout=180)
        result = {"command": "page", "ok": True, "action": action, "from": reply.get("from"),
                  "to": reply.get("to"), "state": describe(reply["status"]),
                  "backup": "The plugin saved a backup of the notebook before changing it."}
        time.sleep(0.8)
        out = opts.get("--preview") or default_path("page.png")
        if session.capture(out):
            result["screenshot"] = out
        return result
    if len(opts.positional) != 1:
        raise UsageError("page wants next, prev or a page number")
    word = opts.positional[0]
    if word in ("next", "prev"):
        to = word
    elif word.isdigit() and int(word) >= 1:
        to = int(word)
    else:
        raise UsageError("page wants next, prev or a page number")
    wait_idle()
    reply = bridge.call({"op": "page", "to": to})
    result = {"command": "page", "ok": True, "from": reply.get("from"), "to": reply.get("to"),
              "state": describe(reply["status"])}
    time.sleep(0.6)
    out = opts.get("--preview") or default_path("page.png")
    if session.capture(out):
        result["screenshot"] = out
    return result


def page_destroy(session, opts):
    """page clear | page delete: dry run unless --commit; the plugin backs the notebook up first."""
    action = opts.positional[0]
    if len(opts.positional) != 1:
        raise UsageError(f"page {action} takes no argument; it acts on the showing page")
    wait_idle()
    if "--commit" not in opts.flags:
        state = describe(session.status(refresh=True))
        what = ("removes this page and everything on it" if action == "delete"
                else "erases everything on this page (all layers)")
        return {"command": "page", "ok": True, "action": action, "committed": False, "state": state,
                "note": f"Nothing was changed. 'page {action}' {what}. Repeat with --commit to do it."}
    reply = bridge.call({"op": "page", "action": action, "confirm": True}, timeout=180)
    if action == "clear":
        # The plugin does not save right after a clear; save once the engine has settled.
        wait_idle()
        reply["status"] = bridge.call({"op": "save"}, timeout=120)["status"]
    result = {"command": "page", "ok": True, "action": action, "committed": True,
              "page": reply.get("from"), "strokes_before": reply.get("ink_before"),
              "backup": reply.get("backup"), "state": describe(reply["status"])}
    time.sleep(0.8)
    out = opts.get("--preview") or default_path("page.png")
    if session.capture(out):
        result["screenshot"] = out
    return result


def page_insert(session, opts):
    """page insert N: move the notebook's blank last page to position N.

    The Kobo keeps one blank page at the end and adds another when it is used,
    so a new page is that blank one moved into place."""
    if len(opts.positional) != 2 or not opts.positional[1].isdigit() or int(opts.positional[1]) < 1:
        raise UsageError("page insert wants the position of the new page, e.g. 'page insert 3'")
    target = int(opts.positional[1])
    wait_idle()
    status = session.status(refresh=True)
    count = status.get("page_count")
    if not count or target > count:
        raise bridge.BridgeError("no-such-page", f"{target} of {count}")
    reply = bridge.call({"op": "page", "to": count})
    wait_idle()
    last = reply["status"]
    if last.get("ink_strokes") != 0:
        raise bridge.BridgeError("last-page-not-blank",
                                 f"page {count} has {last.get('ink_strokes')} strokes", reply)
    if target != count:
        reply = bridge.call({"op": "page", "action": "move", "to": target}, timeout=180)
    result = {"command": "page", "ok": True, "action": "insert", "page": target,
              "state": describe(reply["status"])}
    time.sleep(0.8)
    out = opts.get("--preview") or default_path("page.png")
    if session.capture(out):
        result["screenshot"] = out
    return result


def cmd_read(session, argv):
    """notebook read [strokes|text|jiix]: the showing page's content, straight from the engine."""
    opts = Options(argv, ("--with-strokes",), ("--detail", "--box", "--out"))
    what = opts.positional[0] if opts.positional else "strokes"
    if what not in ("strokes", "text", "jiix", "html", "svg") or len(opts.positional) > 1:
        raise UsageError("read wants strokes, text, jiix, html or svg")
    request = {"op": "read", "what": what}
    if what == "strokes":
        if opts.get("--detail") is not None:
            if not opts.get("--detail").isdigit() or int(opts.get("--detail")) > 256:
                raise UsageError("--detail wants 0..256 points per stroke")
            request["detail"] = int(opts.get("--detail"))
        if opts.get("--box"):
            request["box"] = list(parse_box(opts.get("--box")))
    elif "--with-strokes" in opts.flags:
        if what != "jiix":
            raise UsageError("--with-strokes applies to 'read jiix'")
        request["strokes"] = True
    wait_idle()
    reply = bridge.call(request, timeout=180)
    result = {"command": "read", "ok": True, "what": what,
              "page": reply["status"].get("page_number")}
    if what == "strokes":
        payload = {"stroke_total": reply.get("stroke_total"), "strokes": reply.get("strokes", []),
                   "points_format": reply.get("points_format")}
        for key in ("strokes_truncated", "points_truncated", "strokes_unreadable"):
            if reply.get(key):
                payload[key] = reply[key]
        text = json.dumps(payload)
    else:
        text = reply.get("content", "")
    out = opts.get("--out")
    if out:
        with open(out, "w", encoding="utf-8") as f:
            f.write(text)
        result["file"] = out
        result["bytes"] = len(text.encode("utf-8"))
        if what == "strokes":
            result["stroke_total"] = reply.get("stroke_total")
            result["returned"] = len(reply.get("strokes", []))
    elif what == "strokes":
        result.update(payload)
    elif what == "jiix":
        try:
            result["content"] = json.loads(text) if text else None
        except ValueError:
            result["content"] = text
    else:
        result["content"] = text
    return result


def cmd_menu(session, argv):
    """notebook menu show|hide: the notebook's toolbar and page scrubber, without a tap."""
    opts = Options(argv, (), ())
    if len(opts.positional) != 1 or opts.positional[0] not in ("show", "hide"):
        raise UsageError("menu wants show or hide")
    reply = bridge.call({"op": "menu", "show": opts.positional[0] == "show"})
    return {"command": "menu", "ok": True, "menu": opts.positional[0], "state": describe(reply["status"])}


def cmd_close(session, argv):
    """notebook close: save the open notebook and leave it, as its Back button does."""
    Options(argv, (), ())
    wait_idle()
    reply = bridge.call({"op": "close"}, timeout=120)
    name = reply["status"].get("file")
    deadline = time.time() + 15
    state = reply["status"]
    while time.time() < deadline:
        time.sleep(0.5)
        state = bridge.status()
        if not state.get("notebook"):
            return {"command": "close", "ok": True, "closed": True, "file": name}
    return {"command": "close", "ok": False, "error": "still-open", "file": name,
            "hint": "The notebook is still showing; take a screenshot to see why."}


NOTEBOOK_ROOTS = ("/mnt/onboard/My Notebooks", "/mnt/onboard/.kobo/bench-src")


def cmd_list(session, argv):
    """notebook list: the notebook files on the Kobo (read-only; opens nothing)."""
    Options(argv, (), ())
    script = "grep -q ' /mnt/onboard ' /proc/mounts || { echo UNMOUNTED; exit 0; }\n"
    for root in NOTEBOOK_ROOTS:
        script += f"[ -d '{root}' ] && find '{root}' -name '*.nebo' -exec ls -ln {{}} \\;\n"
    script += "true\n"
    done = subprocess.run(bridge.ssh_command(), input=script.encode(), capture_output=True, timeout=60)
    if done.returncode:
        raise bridge.BridgeError("ssh-failed", done.stderr.decode(errors="replace").strip())
    text = done.stdout.decode(errors="replace")
    if "UNMOUNTED" in text:
        raise bridge.BridgeError("storage-unmounted", "the Kobo is in USB-drive mode")
    notebooks = []
    for line in text.splitlines():
        parts = line.split(None, 8)
        if len(parts) == 9 and parts[8].endswith(".nebo"):
            path = parts[8]
            notebooks.append({"name": os.path.basename(path)[:-5], "path": path, "bytes": int(parts[4]),
                              "modified": " ".join(parts[5:8])})
    notebooks.sort(key=lambda entry: entry["path"])
    result = {"command": "list", "ok": True, "notebooks": notebooks}
    try:
        result["open"] = bridge.status().get("file") or None
    except bridge.BridgeError:
        pass
    return result


def cmd_layer(session, argv):
    """ink layer [list|add|select N|rename N NAME|delete N --commit]: the showing page's layers."""
    opts = Options(argv, ("--commit",), ())
    action = opts.positional[0] if opts.positional else "list"
    request = {"op": "layer", "action": action}
    if action == "rename":
        if len(opts.positional) < 3 or not opts.positional[1].isdigit():
            raise UsageError("layer rename wants a layer number and a name")
        request["layer"] = int(opts.positional[1])
        request["name"] = " ".join(opts.positional[2:])
    elif action == "delete":
        if len(opts.positional) != 2 or not opts.positional[1].isdigit():
            raise UsageError("layer delete wants the number of the active layer")
        number = int(opts.positional[1])
        if "--commit" not in opts.flags:
            wait_idle()
            reply = bridge.call({"op": "layer", "action": "list"}, timeout=120)
            count = None
            try:
                count = bridge.call({"op": "selection", "action": "select", "layer": number},
                                    timeout=60).get("stroke_count")
            except bridge.BridgeError:
                pass
            return {"command": "layer", "ok": True, "action": "delete", "committed": False,
                    "layer": number, "active": reply.get("active"), "strokes_on_layer": count,
                    "note": "Nothing was deleted. Deleting removes the layer and all ink on it; "
                            "select the layer, then repeat with --commit."}
        request["layer"] = number
        request["confirm"] = True
    elif action == "select":
        if len(opts.positional) != 2 or not opts.positional[1].isdigit():
            raise UsageError("layer select wants a layer number (1 is the bottom layer)")
        request["layer"] = int(opts.positional[1])
    elif action not in ("list", "add") or len(opts.positional) > 1:
        raise UsageError("layer wants list, add, select N, rename N NAME or delete N")
    wait_idle()
    reply = bridge.call(request, timeout=120)
    result = {"command": "layer", "ok": True, "action": action,
              "layers": [{"number": entry["number"], "name": entry["name"], "active": entry["active"]}
                         for entry in reply.get("layers", [])],
              "active": reply.get("active"),
              "note": "New ink (yours and the owner's) goes to the active layer. Layers belong to one page."}
    if action in ("add", "delete"):
        result["backup"] = "The plugin saved a backup of the notebook before changing the layers."
    if action == "delete":
        result["committed"] = True
    return result


def cmd_save(session, argv):
    """notebook save: write the open notebook to its file now."""
    Options(argv, (), ())
    wait_idle()
    reply = bridge.call({"op": "save"}, timeout=120)
    return {"command": "save", "ok": True, "file": reply["status"].get("file")}


FITS = ("contain", "cover", "stretch")
BLENDS = ("over", "multiply")


def cmd_background(session, argv):
    """background [PAPER_ID|list] [--this-page-only]

    Changes the template background (built-in or custom paper, e.g. Ruled,
    DotNarrow, None). By default this updates the notebook's defined template
    so newly created pages use it too; pass --this-page-only to keep the
    notebook's defined template unchanged.

    To add a picture on top of the current template without replacing the
    notebook's template, use 'notebook add-image'.
    """
    opts = Options(argv, ("--this-page-only",), ("--preview",))
    if not opts.positional:
        return {"command": "background", "state": describe(session.status())}
    if len(opts.positional) != 1:
        raise UsageError("background wants one template id (e.g. Ruled, DotNarrow, None) or 'list'")
    target = opts.positional[0]
    if target == "list":
        reply = bridge.call({"op": "background", "action": "list"})
        papers = reply.get("templates")
        if papers is None:
            papers = [p for p in reply.get("papers", [])
                      if not p.startswith("Agent_") and not p.startswith("Custom_Cover_")]
        return {"command": "background", "ok": True,
                "templates": papers,
                "note": "Pass any template id (or 'None' for blank) to 'notebook background'. "
                        "Use 'notebook add-image' to add a picture over the current background."}
    if os.path.isfile(target) or os.sep in target or "." in target or target.startswith("Agent_"):
        raise UsageError(
            "background is for notebook templates only (e.g. Ruled, DotNarrow, None). "
            f"To add an image over the current background, use: kobo-touch notebook add-image {target}")
    wait_idle()
    propagate = "--this-page-only" not in opts.flags
    reply = bridge.call({"op": "background", "id": target, "propagate": propagate}, timeout=120)
    defined = reply.get("notebook_template") or reply["status"].get("notebook_template")
    note = (f"Template changed to {target} for this page and future new pages."
            if propagate else
            f"Template changed to {target} on this page only. New pages will keep {defined or 'the notebook template'}.")
    result = {"command": "background", "ok": True,
              "background": reply.get("background"),
              "previous": reply.get("previous"),
              "notebook_template": defined,
              "apply_to_new_pages": bool(reply.get("propagated", propagate)),
              "page": reply["status"].get("page_number"),
              "undo": f"kobo-touch notebook background {reply.get('previous')}",
              "note": note}
    time.sleep(1.0)
    out = opts.get("--preview") or default_path("page.png")
    if session.capture(out):
        result["screenshot"] = out
    return result


def parse_image_box(text):
    if not text:
        return (0, 0, PAGE_W, PAGE_H)
    if str(text).strip().lower() == "safe":
        return SAFE_BOX
    x, y, w, h = (int(round(v)) for v in parse_box(text, "--box"))
    if w < 1 or h < 1 or x < 0 or y < 0 or x + w > PAGE_W or y + h > PAGE_H:
        raise UsageError(f"--box {x},{y},{w},{h} must lie inside the {PAGE_W}x{PAGE_H} page")
    return (x, y, w, h)


def cmd_add_image(session, argv):
    """add-image IMAGE [--fit contain|cover|stretch] [--box X,Y,W,H|safe]
                       [--blend over|multiply] [--replace] [--apply-to-new-pages]
       add-image --clear | list

    Composites an image (PNG or JPEG) over the showing page's background while
    preserving the underlying template. By default this affects only the
    showing page and does NOT change the notebook's template for newly created
    pages; pass --apply-to-new-pages to make future new pages inherit it too.
    """
    opts = Options(argv, ("--apply-to-new-pages", "--replace", "--clear"),
                   ("--fit", "--box", "--blend", "--preview"))
    fit = opts.get("--fit", "contain")
    if fit not in FITS:
        raise UsageError("--fit must be contain, cover or stretch")
    blend = opts.get("--blend", "over")
    if blend not in BLENDS:
        raise UsageError("--blend must be over or multiply")
    if "--clear" in opts.flags:
        if opts.positional:
            raise UsageError("--clear does not take an image argument")
        wait_idle()
        reply = bridge.call({"op": "add_image", "action": "clear"}, timeout=120)
        defined = reply.get("notebook_template") or reply["status"].get("notebook_template")
        result = {"command": "add-image", "action": "clear", "ok": True,
                  "background": reply.get("background"),
                  "previous": reply.get("previous"),
                  "notebook_template": defined,
                  "page": reply["status"].get("page_number"),
                  "note": f"Cleared page image and restored {reply.get('background')} on this page."}
        time.sleep(1.0)
        out = opts.get("--preview") or default_path("page.png")
        if session.capture(out):
            result["screenshot"] = out
        return result
    if not opts.positional:
        raise UsageError("add-image wants an image file, 'list', or '--clear'")
    if len(opts.positional) != 1:
        raise UsageError("add-image wants one image file, 'list', or '--clear'")
    target = opts.positional[0]
    if target == "list":
        reply = bridge.call({"op": "add_image", "action": "list"})
        return {"command": "add-image", "ok": True,
                "images": reply.get("images", [])}
    if not os.path.isfile(target):
        raise UsageError(f"no such image file: {target}")
    box = parse_image_box(opts.get("--box"))
    with open(target, "rb") as handle:
        data = handle.read()
    if len(data) > 24 * 1024 * 1024:
        raise UsageError("the image is larger than 24 MB")
    propagate = "--apply-to-new-pages" in opts.flags
    replace = "--replace" in opts.flags
    status = wait_idle()
    base = (status.get("base_template") or status.get("notebook_template") or "None") if replace \
        else (status.get("background") or "None")
    key = f"|{base}|{fit}|{box[0]},{box[1]},{box[2]},{box[3]}|{blend}".encode()
    image_id = "Agent_" + hashlib.sha1(data + key).hexdigest()[:12]
    uploaded = False
    try:
        reply = bridge.call({"op": "add_image", "id": image_id, "propagate": propagate}, timeout=120)
    except bridge.BridgeError as error:
        if error.error != "unknown-image":
            raise
        bridge.upload(target, image_id)
        reply = bridge.call({
            "op": "add_image",
            "id": image_id,
            "image": image_id,
            "fit": fit,
            "box": list(box),
            "blend": blend,
            "replace": replace,
            "propagate": propagate,
        }, timeout=180)
        uploaded = True
    defined = reply.get("notebook_template") or reply["status"].get("notebook_template")
    used_base = reply.get("base") or base
    note = (f"Image added over {used_base} on this page and set for future new pages."
            if propagate else
            f"Image added over {used_base} on this page only. New pages will keep {defined or used_base}.")
    result = {"command": "add-image", "ok": True,
              "background": reply.get("background"),
              "base": used_base,
              "previous": reply.get("previous"),
              "notebook_template": defined,
              "apply_to_new_pages": bool(reply.get("propagated", propagate)),
              "box": {"x": box[0], "y": box[1], "width": box[2], "height": box[3]},
              "fit": fit,
              "blend": blend,
              "uploaded": uploaded,
              "page": reply["status"].get("page_number"),
              "undo": "kobo-touch notebook add-image --clear",
              "note": note}
    time.sleep(1.0)
    out = opts.get("--preview") or default_path("page.png")
    if session.capture(out):
        result["screenshot"] = out
    return result


def parse_point(text, what):
    parts = [p for p in str(text).split(",") if p.strip()]
    if len(parts) != 2:
        raise UsageError(f"{what} wants X,Y")
    return [round(length(parts[0]), 2), round(length(parts[1]), 2)]


def parse_polygon(text):
    raw = str(text).strip()
    if raw.startswith("[") or raw == "-" or os.path.isfile(raw):
        data = json.loads(read_source(raw) if not raw.startswith("[") else raw)
        if isinstance(data, list) and data and isinstance(data[0], (list, tuple)):
            pts = [[round(length(p[0]), 2), round(length(p[1]), 2)] for p in data]
        elif isinstance(data, list) and len(data) >= 6 and len(data) % 2 == 0:
            pts = [[round(length(data[i]), 2), round(length(data[i + 1]), 2)]
                   for i in range(0, len(data), 2)]
        else:
            raise UsageError("--polygon JSON wants [[x,y], ...] with at least 3 vertices")
    else:
        tokens = [t for t in raw.replace(";", ",").replace(" ", ",").split(",") if t.strip()]
        if len(tokens) < 6 or len(tokens) % 2 != 0:
            raise UsageError("--polygon wants at least 3 X,Y pairs (e.g. 100,100,400,100,400,400)")
        pts = [[round(length(tokens[i]), 2), round(length(tokens[i + 1]), 2)]
               for i in range(0, len(tokens), 2)]
    if len(pts) < 3:
        raise UsageError("--polygon needs at least 3 vertices")
    return pts


def parse_circle(text):
    parts = [p for p in str(text).split(",") if p.strip()]
    if len(parts) != 3:
        raise UsageError("--circle wants CX,CY,R")
    cx, cy, r = (round(length(p), 2) for p in parts)
    if r <= 0:
        raise UsageError("--circle radius must be positive")
    return [cx, cy, r]


SELECTOR_FLAGS = ("--all", "--current", "--no-adjust")
SELECTOR_VALUES = ("--box", "--polygon", "--circle", "--layer", "--adjust-threshold", "--preview")
SHADE_HEX = ("#000000", "#3a3a3a", "#6e6e6e", "#9a9a9a", "#c4c4c4")
ANCHOR_NAMES = ("center", "top-left", "top-right", "bottom-left", "bottom-right")


def add_selector(request, opts):
    if "--current" in opts.flags:
        request["current"] = True
    if "--all" in opts.flags:
        request["all"] = True
    if opts.get("--box"):
        raw = opts.get("--box").strip()
        box = SAFE_BOX if raw.lower() == "safe" else parse_box(raw, "--box")
        if box[2] <= 0 or box[3] <= 0:
            raise UsageError("--box width and height must be positive")
        request["box"] = [round(v, 2) for v in box]
    if opts.get("--polygon"):
        request["polygon"] = parse_polygon(opts.get("--polygon"))
    if opts.get("--circle"):
        request["circle"] = parse_circle(opts.get("--circle"))
    if opts.get("--layer"):
        raw = opts.get("--layer").strip()
        if not raw.isdigit() or int(raw) < 1:
            raise UsageError("--layer wants a 1-based layer number")
        request["layer"] = int(raw)
    if "--no-adjust" in opts.flags:
        request["adjust_strokes"] = False
    if opts.get("--adjust-threshold") is not None:
        t = float(opts.get("--adjust-threshold"))
        if not 0.0 <= t <= 1.0:
            raise UsageError("--adjust-threshold must be between 0 and 1")
        request["adjust_threshold"] = t

    has_current = bool(request.get("current"))
    geom = sum(1 for k in ("box", "polygon", "circle", "all") if k in request)
    if has_current and (geom > 0 or "layer" in request):
        raise UsageError("--current cannot be combined with --box, --polygon, --circle, --layer, or --all")
    if geom > 1:
        raise UsageError("give at most one of --box, --polygon, --circle, or --all")
    if not has_current and geom == 0 and "layer" not in request:
        raise UsageError("specify --box, --polygon, --circle, --layer, --all, or --current")


def add_transform_options(request, opts, require_any=True, allow_scale=True):
    added = False
    if opts.get("--to") and opts.get("--center-to"):
        raise UsageError("give at most one of --to or --center-to")
    if opts.get("--to"):
        request["to"] = parse_point(opts.get("--to"), "--to")
        added = True
    elif opts.get("--center-to"):
        request["center_to"] = parse_point(opts.get("--center-to"), "--center-to")
        added = True
    else:
        if opts.get("--dx") is not None:
            request["dx"] = round(length(opts.get("--dx")), 2)
            added = True
        if opts.get("--dy") is not None:
            request["dy"] = round(length(opts.get("--dy")), 2)
            added = True

    if allow_scale:
        if opts.get("--to-box"):
            box = parse_box(opts.get("--to-box"), "--to-box")
            if box[2] <= 0 or box[3] <= 0:
                raise UsageError("--to-box width and height must be positive")
            request["to_box"] = [round(v, 2) for v in box]
            request["keep_aspect"] = "--stretch" not in opts.flags
            added = True
        if opts.get("--scale") is not None:
            request["scale"] = float(opts.get("--scale"))
            added = True
        if opts.get("--sx") is not None:
            request["sx"] = float(opts.get("--sx"))
            added = True
        if opts.get("--sy") is not None:
            request["sy"] = float(opts.get("--sy"))
            added = True
        if opts.get("--rotate") is not None:
            request["rotate"] = float(opts.get("--rotate"))
            added = True
        if opts.get("--anchor") is not None:
            raw = opts.get("--anchor").strip().lower()
            if raw in ANCHOR_NAMES:
                request["anchor"] = raw
            else:
                request["anchor"] = parse_point(raw, "--anchor")
    if require_any and not added:
        raise UsageError("specify transform parameters (--dx/--dy, --to, --center-to, --scale, --sx/--sy, --to-box, or --rotate)")


def run_selection_op(session, command, request, opts):
    wait_idle()
    reply = bridge.call(request, timeout=60)
    result = {"command": command, "ok": True}
    for key in ("action", "empty", "stroke_count", "box", "box_before", "box_after",
                "shown", "cleared", "deleted", "copied", "pasted", "duplicated",
                "pasted_strokes", "restyled", "style", "converted", "state",
                "at", "method", "ink_before", "ink_after"):
        if key in reply:
            result[key] = reply[key]
    out = opts.get("--preview")
    if out:
        time.sleep(0.4)
        if session.capture(out):
            result["screenshot"] = out
    return result


def cmd_select(session, argv):
    opts = Options(argv, SELECTOR_FLAGS + ("--show", "--clear"), SELECTOR_VALUES)
    if opts.positional:
        raise UsageError(f"unexpected argument '{opts.positional[0]}'")
    if "--clear" in opts.flags:
        return run_selection_op(session, "select", {"op": "selection", "action": "clear"}, opts)
    request = {"op": "selection", "action": "select"}
    add_selector(request, opts)
    if "--show" in opts.flags:
        request["show"] = True
    return run_selection_op(session, "select", request, opts)


def relocate(session, opts, command, keep_original):
    """Copy the selected strokes, optionally delete the originals, and paste at the new place.

    The notebook moves ink only as whole groups (on a Basic page, all of the page's ink), so a
    move or copy of some strokes goes through its clipboard instead: exact strokes, styles kept."""
    selector = {"op": "selection"}
    add_selector(selector, opts)
    wait_idle()
    found = bridge.call(dict(selector, action="select"), timeout=60)
    count = found.get("stroke_count") or 0
    if found.get("empty") or count < 1:
        raise bridge.BridgeError("empty-selection", "", found)
    box = found.get("box") or {}
    if not box or abs(box.get("width", 0)) > 20000 or abs(box.get("height", 0)) > 20000:
        # "--all" has no finite box; take it from the strokes themselves.
        strokes = bridge.call({"op": "read", "what": "strokes", "detail": 0}, timeout=180).get("strokes", [])
        if not strokes:
            raise bridge.BridgeError("empty-selection", "", found)
        x0 = min(e["box"][0] for e in strokes)
        y0 = min(e["box"][1] for e in strokes)
        x1 = max(e["box"][0] + e["box"][2] for e in strokes)
        y1 = max(e["box"][1] + e["box"][3] for e in strokes)
        box = {"x": x0, "y": y0, "width": x1 - x0, "height": y1 - y0}
    cx, cy = box["x"] + box["width"] / 2.0, box["y"] + box["height"] / 2.0
    if opts.get("--to") and opts.get("--center-to"):
        raise UsageError("give at most one of --to or --center-to")
    if opts.get("--to"):
        tx, ty = parse_point(opts.get("--to"), "--to")
        tx, ty = tx + box["width"] / 2.0, ty + box["height"] / 2.0
    elif opts.get("--center-to"):
        tx, ty = parse_point(opts.get("--center-to"), "--center-to")
    elif opts.get("--dx") is not None or opts.get("--dy") is not None:
        tx = cx + (length(opts.get("--dx")) if opts.get("--dx") is not None else 0.0)
        ty = cy + (length(opts.get("--dy")) if opts.get("--dy") is not None else 0.0)
    else:
        raise UsageError(f"{command} wants --dx/--dy, --to X,Y or --center-to X,Y")
    page = session.page_rect()
    left, top = tx - box["width"] / 2.0, ty - box["height"] / 2.0
    if (left < page[0] or top < page[1] or left + box["width"] > page[2]
            or top + box["height"] > page[3]):
        raise UsageError(f"the {command} would put ink outside the page")
    bridge.call(dict(selector, action="copy"), timeout=60)
    result = {"command": command, "ok": True, "method": "clipboard", "stroke_count": count,
              "box_before": {k: round(box[k], 1) for k in ("x", "y", "width", "height")}}
    if not keep_original:
        gone = bridge.call(dict(selector, action="delete"), timeout=60)
        result["deleted_strokes"] = (gone.get("ink_before") or 0) - (gone.get("ink_after") or 0)
    pasted = bridge.call({"op": "selection", "action": "paste", "at": [round(tx, 2), round(ty, 2)]}, timeout=60)
    result["pasted_strokes"] = pasted.get("pasted_strokes")
    try:
        # The notebook leaves pasted ink selected; drop the selection frame.
        bridge.call({"op": "selection", "action": "clear"}, timeout=30)
    except bridge.BridgeError:
        pass
    result["box_after"] = {"x": round(left, 1), "y": round(top, 1), "width": round(box["width"], 1),
                           "height": round(box["height"], 1)}
    result["verified"] = (result["pasted_strokes"] == count
                          and (keep_original or result.get("deleted_strokes") == count))
    result["ink_after"] = pasted.get("ink_after")
    if not result["verified"]:
        result["ok"] = False
        result["error"] = "count-mismatch"
        result["hint"] = ("The strokes copied, deleted and pasted do not match the selection; "
                          "look at the page before doing more.")
    out = opts.get("--preview")
    if out:
        time.sleep(0.4)
        if session.capture(out):
            result["screenshot"] = out
    return result


def cmd_move(session, argv):
    opts = Options(argv, SELECTOR_FLAGS, SELECTOR_VALUES + ("--dx", "--dy", "--to", "--center-to"))
    if opts.positional:
        raise UsageError(f"unexpected argument '{opts.positional[0]}'")
    request = {"op": "selection", "action": "move"}
    add_selector(request, opts)
    add_transform_options(request, opts, require_any=True, allow_scale=False)
    try:
        return run_selection_op(session, "move", request, opts)
    except bridge.BridgeError as error:
        # Only part of an ink group was selected (the plugin put the group back).
        if error.error != "partial-group" or "NOT moved back" in str(error.detail) or request.get("current"):
            raise
    return relocate(session, opts, "move", keep_original=False)


def cmd_resize(session, argv, command="resize"):
    opts = Options(argv, SELECTOR_FLAGS + ("--stretch",),
                   SELECTOR_VALUES + ("--scale", "--sx", "--sy", "--to-box", "--rotate",
                                      "--anchor", "--dx", "--dy", "--to", "--center-to"))
    if opts.positional:
        raise UsageError(f"unexpected argument '{opts.positional[0]}'")
    request = {"op": "selection", "action": command}
    add_selector(request, opts)
    add_transform_options(request, opts, require_any=True, allow_scale=True)
    return run_selection_op(session, command, request, opts)


def cmd_delete(session, argv):
    opts = Options(argv, SELECTOR_FLAGS + ("--commit",), SELECTOR_VALUES)
    if opts.positional:
        raise UsageError(f"unexpected argument '{opts.positional[0]}'")
    request = {"op": "selection", "action": "delete"}
    add_selector(request, opts)
    if "--commit" not in opts.flags:
        # Preview first: report what would go, delete nothing.
        request["action"] = "select"
        result = run_selection_op(session, "delete", request, opts)
        result["committed"] = False
        result["note"] = "Nothing was deleted. Repeat with --commit to delete these strokes."
        return result
    result = run_selection_op(session, "delete", request, opts)
    result["committed"] = True
    return result


def cmd_copy(session, argv):
    opts = Options(argv, SELECTOR_FLAGS, SELECTOR_VALUES)
    if opts.positional:
        raise UsageError(f"unexpected argument '{opts.positional[0]}'")
    request = {"op": "selection", "action": "copy"}
    add_selector(request, opts)
    return run_selection_op(session, "copy", request, opts)


def cmd_paste(session, argv):
    opts = Options(argv, (), ("--at", "--preview"))
    if opts.get("--at"):
        if opts.positional:
            raise UsageError("give either --at X,Y or positional coordinates, not both")
        at = parse_point(opts.get("--at"), "--at")
    elif len(opts.positional) == 1:
        at = parse_point(opts.positional[0], "paste")
    elif len(opts.positional) == 2:
        at = [round(length(opts.positional[0]), 2), round(length(opts.positional[1]), 2)]
    else:
        raise UsageError("paste wants --at X,Y (or positional X Y)")
    request = {"op": "selection", "action": "paste", "at": at}
    return run_selection_op(session, "paste", request, opts)


def cmd_duplicate(session, argv):
    """ink duplicate SELECTOR --dx/--dy | --to | --center-to: a copy of the selected strokes, same size."""
    opts = Options(argv, SELECTOR_FLAGS, SELECTOR_VALUES + ("--dx", "--dy", "--to", "--center-to"))
    if opts.positional:
        raise UsageError(f"unexpected argument '{opts.positional[0]}'")
    return relocate(session, opts, "duplicate", keep_original=True)


def cmd_restyle(session, argv):
    opts = Options(argv, SELECTOR_FLAGS, SELECTOR_VALUES + ("--style", "--color", "--shade", "--width-mm"))
    if opts.positional:
        raise UsageError(f"unexpected argument '{opts.positional[0]}'")
    request = {"op": "selection", "action": "restyle"}
    add_selector(request, opts)
    parts = []
    if opts.get("--style"):
        parts.append(opts.get("--style").strip())
    if opts.get("--shade") is not None:
        raw = opts.get("--shade").strip()
        if not raw.isdigit() or not 0 <= int(raw) <= 4:
            raise UsageError("--shade must be 0..4 (0 black .. 4 lightest gray)")
        parts.append(f"color: {SHADE_HEX[int(raw)]};")
    if opts.get("--color"):
        parts.append(f"color: {opts.get('--color').strip()};")
    if opts.get("--width-mm") is not None:
        w = float(opts.get("--width-mm"))
        if w <= 0 or w > 25:
            raise UsageError("--width-mm must be between 0 and 25")
        parts.append(f"-myscript-pen-width: {w:.3g};")
    if not parts:
        raise UsageError("restyle requires --style CSS, --shade 0..4, --color #RRGGBB, or --width-mm MM")
    request["style"] = " ".join(parts)
    return run_selection_op(session, "restyle", request, opts)


def cmd_convert(session, argv):
    opts = Options(argv, SELECTOR_FLAGS, SELECTOR_VALUES + ("--state",))
    if opts.positional:
        raise UsageError(f"unexpected argument '{opts.positional[0]}'")
    state = opts.get("--state", "digital-edit")
    if state not in ("digital-edit", "digital-publish", "handwriting"):
        raise UsageError("--state must be digital-edit, digital-publish, or handwriting")
    request = {"op": "selection", "action": "convert", "state": state}
    add_selector(request, opts)
    return run_selection_op(session, "convert", request, opts)


def cmd_bench(session, argv):
    """ink bench: draw a test pattern and measure how much lands, and how fast."""
    opts = Options(argv, ("--commit", "--force"), ("--strokes",))
    total = int(opts.get("--strokes", "400"))
    if not 10 <= total <= 4000:
        raise UsageError("--strokes must be between 10 and 4000")
    status = session.status(refresh=True)
    if not status.get("notebook"):
        raise bridge.BridgeError("no-open-notebook", "open a notebook page on the Kobo first", {"status": status})
    session.page_rect()
    on_page = status.get("ink_strokes")
    if on_page is None:
        raise bridge.BridgeError("unavailable", "this plugin cannot count strokes; update KoboNotebookPlus")
    result = {"command": "bench", "strokes": total, "strokes_on_page_before": on_page}
    if "--commit" not in opts.flags:
        result.update(committed=False, next="This fills the showing page with test lines. Run it on a blank "
                                            "scratch page, with --commit.")
        return result
    if on_page and "--force" not in opts.flags:
        raise UsageError(f"the showing page already holds {on_page} strokes; bench wants a blank scratch page "
                         "(--force to draw anyway)")
    columns = 10
    rows = (total + columns - 1) // columns
    pitch = max(4.0, min(14.0, SAFE_BOX[3] / float(rows)))
    strokes = []
    for index in range(total):
        row, column = divmod(index, columns)
        x, y = SAFE_BOX[0] + 20 + column * 125, SAFE_BOX[1] + row * pitch
        strokes.append([(int(x + k * 6), int(y)) for k in range(11)])
    bridge.call({"op": "tool", "tool": TOOLS["ballpoint"], "size_index": 0, "color_index": 0})
    counted, rounds = [], []
    started = time.time()
    try:
        for start in range(0, total, 200):
            part, mark, clock = strokes[start:start + 200], len(counted), time.time()
            send_strokes(TOOLS["ballpoint"], part, on_page + start, counted)
            sent = sum(n for n, _ in counted[mark:])
            landed = sum(n or 0 for _, n in counted[mark:])
            rounds.append({"on_page": on_page + start, "sent": sent, "landed": landed,
                           "strokes_per_second": round(sent / max(0.001, time.time() - clock), 1)})
    finally:
        restore_tool(status)
    seconds = time.time() - started
    after = session.status(refresh=True).get("ink_strokes")
    result.update(committed=True, sent=sum(r["sent"] for r in rounds), landed=after - on_page,
                  lost=sum(r["sent"] for r in rounds) - (after - on_page), seconds=round(seconds, 1),
                  strokes_per_second=round(total / seconds, 1), rounds=rounds)
    return result


def cmd_look(session, argv):
    opts = Options(argv, (), ())
    out = opts.positional[0] if opts.positional else default_path("page.png")
    result = {"command": "look", "state": describe(session.status())}
    if session.capture(out):
        result["screenshot"] = out
    result["coordinates"] = "Screen pixels, origin top-left, x right, y down - identical to the screenshot."
    return result


def run(argv, screenshot=None):
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__)
        return 0
    command, rest = argv[0], argv[1:]
    offline = "--offline" in rest
    session = Session(screenshot, offline)
    try:
        if command == "draw":
            result = cmd_draw(session, rest)
        elif command == "write":
            result = cmd_write(session, rest)
        elif command == "strokes":
            result = cmd_strokes(session, rest)
        elif command == "tool":
            result = cmd_tool(session, rest)
        elif command == "undo":
            result = cmd_history(session, rest, True)
        elif command == "redo":
            result = cmd_history(session, rest, False)
        elif command == "look":
            result = cmd_look(session, rest)
        elif command == "page":
            result = cmd_page(session, rest)
        elif command == "layer":
            result = cmd_layer(session, rest)
        elif command == "select":
            result = cmd_select(session, rest)
        elif command == "move":
            result = cmd_move(session, rest)
        elif command in ("resize", "transform"):
            result = cmd_resize(session, rest, command)
        elif command in ("delete", "erase"):
            result = cmd_delete(session, rest)
        elif command == "copy":
            result = cmd_copy(session, rest)
        elif command == "paste":
            result = cmd_paste(session, rest)
        elif command == "duplicate":
            result = cmd_duplicate(session, rest)
        elif command == "restyle":
            result = cmd_restyle(session, rest)
        elif command == "convert":
            result = cmd_convert(session, rest)
        elif command == "save":
            result = cmd_save(session, rest)
        elif command == "read":
            result = cmd_read(session, rest)
        elif command == "menu":
            result = cmd_menu(session, rest)
        elif command == "close":
            result = cmd_close(session, rest)
        elif command == "list":
            result = cmd_list(session, rest)
        elif command == "bench":
            result = cmd_bench(session, rest)
        elif command == "background":
            result = cmd_background(session, rest)
        elif command == "add-image":
            result = cmd_add_image(session, rest)
        elif command == "status":
            result = {"command": "status", "state": describe(session.status())}
        elif command == "cancel":
            bridge.call({"op": "cancel"})
            result = {"command": "cancel", "ok": True}
        else:
            raise UsageError(f"unknown ink command '{command}'")
    except UsageError as error:
        print(json.dumps({"ok": False, "error": "usage", "detail": str(error),
                          "help": "kobo-touch ink --help"}, indent=1))
        return 2
    except bridge.BridgeError as error:
        payload = {"ok": False, "error": error.error, "detail": error.detail,
                   "hint": HINTS.get(error.error, "")}
        if error.reply.get("status"):
            payload["state"] = describe(error.reply["status"])
        print(json.dumps(payload, indent=1))
        return 1
    except (ValueError, OSError) as error:
        print(json.dumps({"ok": False, "error": "input", "detail": str(error)}, indent=1))
        return 2
    if "ok" not in result:
        result["ok"] = "error" not in result
    print(json.dumps(result, indent=1))
    return 0 if result["ok"] else 1
