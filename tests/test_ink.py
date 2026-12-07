#!/usr/bin/env python3
"""Offline tests for kobo_ink (no Kobo needed): python3 tests/test_ink.py"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sys.path.insert(0, ROOT)

from kobo_ink import bridge, cli, font, geometry, render, svg  # noqa: E402

PAGE = (4, 4, 1399, 1867)


def convert(source, target=(100, 100, 800, 800), **options):
    return svg.to_strokes(svg.parse(source), target, PAGE, **options)


class GeometryTests(unittest.TestCase):
    def test_resample_keeps_ends_and_spacing(self):
        points = geometry.resample([(0, 0), (30, 0)], 3)
        self.assertEqual(points[0], (0, 0))
        self.assertEqual(points[-1], (30, 0))
        self.assertTrue(all(b[0] - a[0] <= 3.0001 for a, b in zip(points, points[1:])))

    def test_clip_splits_a_line_that_leaves_and_returns(self):
        pieces = geometry.clip_to_rect([(5, 5), (5, -10), (15, -10), (15, 5)], (0, 0, 20, 20))
        self.assertEqual(len(pieces), 2)
        for piece in pieces:
            self.assertTrue(all(0 <= x <= 20 and 0 <= y <= 20 for x, y in piece))

    def test_clip_drops_a_line_outside(self):
        self.assertEqual(geometry.clip_to_rect([(-5, -5), (-1, -9)], (0, 0, 20, 20)), [])

    def test_region_contains_and_hole(self):
        outer = [(0, 0), (10, 0), (10, 10), (0, 10)]
        hole = [(3, 3), (7, 3), (7, 7), (3, 7)]
        self.assertTrue(geometry.Region([outer]).contains(5, 5))
        self.assertFalse(geometry.Region([outer, hole], evenodd=True).contains(5, 5))
        self.assertTrue(geometry.Region([outer, hole], evenodd=True).contains(1, 1))

    def test_hatch_stays_inside(self):
        region = geometry.Region([[(0, 0), (100, 0), (100, 60), (0, 60)]])
        lines = region.hatch(8, 45)
        self.assertGreater(len(lines), 0)
        for line in lines:
            for x, y in line:
                self.assertTrue(-0.01 <= x <= 100.01 and -0.01 <= y <= 60.01)

    def test_arc_ends_exactly(self):
        points = geometry.arc((0, 0), 10, 10, 0, False, True, (20, 0))
        self.assertEqual(points[-1], (20, 0))


class SvgTests(unittest.TestCase):
    def test_path_commands(self):
        subpaths = svg.parse_path("M10 10 h20 v20 H10 Z m50 0 l10 10 q5 -5 10 0 t10 0 c1 1 2 2 3 3 s4 4 5 5 a5 5 0 0 1 10 0")
        self.assertEqual(len(subpaths), 2)
        self.assertTrue(subpaths[0][1])
        self.assertEqual(subpaths[0][0][0], (10.0, 10.0))

    def test_malformed_path_does_not_hang(self):
        self.assertIsInstance(svg.parse_path("M0 0 L10 10 Z 5 5 5 L"), list)

    def test_fit_preserves_aspect_and_stays_in_box(self):
        inks, stats = convert('<svg viewBox="0 0 200 100" xmlns="http://www.w3.org/2000/svg">'
                              '<rect x="0" y="0" width="200" height="100" fill="none" stroke="black"/></svg>')
        box = geometry.bbox([p for ink in inks for p in ink.points])
        self.assertAlmostEqual(stats["scale"], 4.0)
        self.assertGreaterEqual(box[0], 100)
        self.assertLessEqual(box[2], 900)
        self.assertAlmostEqual((box[2] - box[0]) / (box[3] - box[1]), 2.0, delta=0.02)

    def test_white_fill_hides_earlier_lines(self):
        source = ('<svg viewBox="0 0 100 100" xmlns="http://www.w3.org/2000/svg">'
                  '<line x1="0" y1="50" x2="100" y2="50" stroke="black"/>'
                  '<rect x="40" y="40" width="20" height="20" fill="white" stroke="none"/></svg>')
        hidden, _ = convert(source)
        shown, _ = convert(source, occlude=False)
        self.assertEqual(len(shown), 1)
        self.assertEqual(len(hidden), 2)
        for ink in hidden:
            for x, y in ink.points:
                self.assertFalse(420 < x < 580 and 420 < y < 580)

    def test_darker_fill_hatches_denser(self):
        def count(fill):
            inks, _ = convert(f'<svg viewBox="0 0 100 100" xmlns="http://www.w3.org/2000/svg">'
                              f'<rect x="10" y="10" width="80" height="80" fill="{fill}" stroke="none"/></svg>')
            return sum(geometry.length(i.points) for i in inks)
        self.assertGreater(count("#444"), count("#aaa"))
        self.assertGreater(count("#aaa"), count("#eee") if count("#eee") else 0)

    def test_fill_none_option_and_background(self):
        source = ('<svg viewBox="0 0 100 100" xmlns="http://www.w3.org/2000/svg">'
                  '<rect width="100" height="100" fill="white"/>'
                  '<circle cx="50" cy="50" r="30" fill="gray"/></svg>')
        inks, stats = convert(source, fill="none")
        self.assertEqual(inks, [])
        inks, stats = convert(source)
        self.assertEqual(stats["hidden_background"], 1)
        self.assertGreater(len(inks), 1)

    def test_nothing_leaves_the_viewbox_or_page(self):
        inks, _ = svg.to_strokes(
            svg.parse('<svg viewBox="0 0 100 100" xmlns="http://www.w3.org/2000/svg">'
                      '<circle cx="0" cy="0" r="80" fill="none" stroke="black"/></svg>'),
            (1000, 1500, 600, 600), PAGE)
        self.assertTrue(inks)
        for ink in inks:
            for x, y in ink.points:
                self.assertTrue(1000 <= x <= PAGE[2] and 1500 <= y <= PAGE[3])

    def test_transforms_use_and_style(self):
        source = ('<svg viewBox="0 0 100 100" xmlns="http://www.w3.org/2000/svg">'
                  '<style>.thin { stroke: black; fill: none; stroke-width: 2 }</style>'
                  '<defs><line id="l" x1="0" y1="0" x2="10" y2="0" class="thin"/></defs>'
                  '<g transform="translate(50 50) rotate(90)"><use href="#l"/></g></svg>')
        inks, _ = convert(source)
        self.assertEqual(len(inks), 1)
        (x0, y0), (x1, y1) = inks[0].points[0], inks[0].points[-1]
        self.assertEqual((x0, y0), (500, 500))
        self.assertEqual((x1, y1), (500, 580))
        self.assertAlmostEqual(inks[0].width, 16.0)

    def test_text_becomes_strokes(self):
        inks, _ = convert('<svg viewBox="0 0 200 100" xmlns="http://www.w3.org/2000/svg">'
                          '<text x="100" y="50" text-anchor="middle" font-size="20">Hi</text></svg>')
        self.assertGreaterEqual(len(inks), 3)
        self.assertTrue(all(ink.kind == "text" for ink in inks))

    def test_colors(self):
        self.assertEqual(svg.luminance("none"), None)
        self.assertAlmostEqual(svg.luminance("#fff"), 1.0)
        self.assertAlmostEqual(svg.luminance("rgb(0,0,0)"), 0.0)
        self.assertEqual(svg.luminance("rgba(0,0,0,0)"), None)


class FontTests(unittest.TestCase):
    def test_every_font_loads_printable_ascii(self):
        for name in font.FONTS:
            self.assertGreaterEqual(len(font.load(name)), 95, name)

    def test_wrap_and_height(self):
        lines, box = font.layout("one two three four five six", 100, 200, 40, width=300)
        self.assertGreater(box[3] - box[1], 80)
        self.assertLessEqual(box[2], 100 + 300 + 1)
        tops = [min(p[1] for p in line) for line in lines]
        self.assertGreaterEqual(min(tops), 200 - 1)

    def test_measure_scales(self):
        self.assertAlmostEqual(font.measure("abc", 40), 2 * font.measure("abc", 20))


class RenderTests(unittest.TestCase):
    def test_png_round_trip_and_difference(self):
        canvas = render.Canvas(64, 48)
        canvas.polyline([(5, 5), (50, 40)], 3, 0)
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "a.png")
            canvas.save(path)
            loaded = render.load(path)
        self.assertEqual(bytes(loaded.pixels), bytes(canvas.pixels))
        self.assertEqual(render.difference(canvas, loaded), 0.0)
        self.assertGreater(render.difference(canvas, render.Canvas(64, 48)), 0.0)
        self.assertGreater(canvas.ink_fraction((0, 0, 64, 48)), 0.0)


class BridgeEncodingTests(unittest.TestCase):
    def test_strokes_are_one_per_line_and_valid_json(self):
        request = {"op": "strokes", "tool": 4, "strokes": [[1, 2, 3, 4], [5, 6, 7, 8]]}
        text = bridge._encode(request)
        self.assertEqual(json.loads(text), request)
        self.assertEqual(text.count("\n"), 3)


class CliTests(unittest.TestCase):
    def run_cli(self, *args, stdin=None):
        result = subprocess.run([sys.executable, os.path.join(ROOT, "kobo-touch"), "ink", *args],
                                input=stdin, capture_output=True, text=True)
        return result.returncode, json.loads(result.stdout)

    def test_offline_draw_previews_without_committing(self):
        with tempfile.TemporaryDirectory() as directory:
            out = os.path.join(directory, "p.png")
            code, result = self.run_cli("draw", os.path.join(ROOT, "examples", "mountain-lake.svg"),
                                        "--offline", "--preview", out)
            self.assertEqual(code, 0)
            self.assertFalse(result["committed"])
            self.assertTrue(result["inside_page"])
            self.assertGreater(result["strokes"], 100)
            width, height, _ = render.read_png(out)
            self.assertEqual((width, height), (1404, 1872))

    def test_offline_write_reports_next_line(self):
        with tempfile.TemporaryDirectory() as directory:
            code, result = self.run_cli("write", "Hello\\nworld", "--at", "100,300", "--height", "5mm",
                                        "--offline", "--preview", os.path.join(directory, "w.png"))
        self.assertEqual(code, 0)
        self.assertGreater(result["next_line_y"], 300)

    def test_commit_is_refused_offline_and_bad_options_are_usage_errors(self):
        code, result = self.run_cli("write", "x", "--offline", "--commit")
        self.assertEqual(code, 2)
        self.assertEqual(result["error"], "usage")
        code, result = self.run_cli("draw", "a.svg", "--bogus")
        self.assertEqual((code, result["error"]), (2, "usage"))
        code, result = self.run_cli("tool", "crayon")
        self.assertEqual((code, result["error"]), (2, "usage"))

    def test_strokes_clip_to_page(self):
        with tempfile.TemporaryDirectory() as directory:
            code, result = self.run_cli("strokes", "-", "--offline", "--preview", os.path.join(directory, "s.png"),
                                        stdin="[[[-50,100],[300,100]],[[5000,5000],[6000,6000]]]")
        self.assertEqual(code, 0)
        self.assertEqual(result["strokes"], 1)
        self.assertTrue(result["inside_page"])

    def test_units_and_size_buckets(self):
        self.assertAlmostEqual(cli.length("25.4mm"), 227.0)
        self.assertAlmostEqual(cli.length("1in"), 227.0)
        self.assertEqual(cli.length("12"), 12.0)
        self.assertEqual([cli.size_bucket(w) for w in (0.5, 2.1, 3.0, 4.4, 9.0)], [0, 1, 2, 3, 4])

    def test_group_jobs_merges_by_size(self):
        inks = [svg.Ink([(0, 0), (1, 1)], w, 0.0, "line") for w in (1, 3, 1, 3)]
        jobs = cli.group_jobs(inks, "ballpoint", "auto", None)
        self.assertEqual([(j[0]["size_index"], len(j[1])) for j in jobs], [(0, 2), (2, 2)])

class FakeBridge:
    """Stands in for the Kobo: counts strokes, and can lose some on purpose."""

    def __init__(self, lose=0, idle_after=0):
        self.ink = 0
        self.lose = lose
        self.busy_polls = idle_after
        self.requests = []

    def status(self):
        idle = self.busy_polls <= 0
        self.busy_polls -= 1
        return {"notebook": True, "page": dict(cli.DEFAULT_PAGE), "ink_strokes": self.ink, "engine_idle": idle,
                "can": {"ink_count": True}, "active_tool": 4, "pen": {"tool": 4, "size_index": 1, "color_index": 0}}

    def call(self, request, timeout=30.0):
        self.requests.append(request)
        if request["op"] == "strokes":
            before = self.ink
            lost = min(self.lose, len(request["strokes"]))
            self.lose -= lost
            self.ink += len(request["strokes"]) - lost
            return {"ok": True, "strokes_sent": len(request["strokes"]), "ink_before": before,
                    "ink_counts": [self.ink], "status": self.status()}
        return {"ok": True, "status": self.status()}


class CountedSendTests(unittest.TestCase):
    def setUp(self):
        self.saved = (bridge.call, bridge.status)

    def tearDown(self):
        bridge.call, bridge.status = self.saved

    def install(self, fake):
        bridge.call, bridge.status = fake.call, fake.status
        return fake

    def test_count_confirms_every_stroke_without_a_screenshot(self):
        fake = self.install(FakeBridge())
        session = cli.Session(screenshot=lambda path: self.fail("no screenshot is needed"))
        strokes = [[(10 + i, 10), (40 + i, 10)] for i in range(950)]
        progress = {"resent": 0}
        done = cli.send_verified(session, 4, strokes, progress)
        self.assertEqual((len(done), fake.ink, progress["resent"]), (950, 950, 0))
        sent = [len(r["strokes"]) for r in fake.requests if r["op"] == "strokes"]
        self.assertEqual(sent, [400, 400, 150])
        self.assertTrue(all(r["count"] for r in fake.requests if r["op"] == "strokes"))

    def test_short_count_without_a_screenshot_is_reported_not_hidden(self):
        self.install(FakeBridge(lose=3))
        session = cli.Session(screenshot=None)
        with self.assertRaises(bridge.BridgeError) as caught:
            cli.send_verified(session, 4, [[(10, 10 + i), (40, 10 + i)] for i in range(20)], {"resent": 0})
        self.assertEqual(caught.exception.error, "strokes-dropped")

    def test_wait_idle_polls_until_the_engine_settles(self):
        fake = self.install(FakeBridge(idle_after=2))
        saved_sleep, cli.time.sleep = cli.time.sleep, lambda seconds: None
        try:
            self.assertTrue(cli.wait_idle(timeout=5)["engine_idle"])
        finally:
            cli.time.sleep = saved_sleep
        self.assertLess(fake.busy_polls, 0)

    def test_page_must_be_the_known_size(self):
        fake = self.install(FakeBridge())
        fake_status = fake.status()
        fake_status["page"] = {"x": 0, "y": 172, "w": 1404, "h": 1700}
        bridge.status = lambda: fake_status
        with self.assertRaises(bridge.BridgeError) as caught:
            cli.Session(screenshot=None).page_rect()
        self.assertEqual(caught.exception.error, "unexpected-page-size")

    def test_add_image_composites_over_background_and_defaults_to_current_page_only(self):
        fake = self.install(FakeBridge())
        stored, uploads, seen = set(), [], []
        state = {"background": "DotNarrow", "notebook_template": "DotNarrow", "base_template": "DotNarrow"}

        def status():
            base = fake.status()
            base.update(state)
            return base

        def call(request, timeout=30.0):
            seen.append(request)
            if request["op"] == "add_image":
                if request.get("action") == "clear":
                    prev = state["background"]
                    state["background"] = state["base_template"]
                    return {"ok": True, "previous": prev, "background": state["background"],
                            "notebook_template": state["notebook_template"], "propagated": False,
                            "status": status()}
                if request.get("action") == "list":
                    return {"ok": True, "images": sorted(stored), "status": status()}
                if request.get("image"):
                    stored.add(request["id"])
                elif request["id"] not in stored:
                    raise bridge.BridgeError("unknown-image", request["id"])
                prev = state["background"]
                base = state["base_template"] if request.get("replace") else prev
                state["background"] = request["id"]
                if request.get("propagate"):
                    state["notebook_template"] = request["id"]
                return {"ok": True, "previous": prev, "base": base, "background": request["id"],
                        "notebook_template": state["notebook_template"],
                        "propagated": bool(request.get("propagate")), "status": status()}
            return fake.call(request, timeout)

        saved_upload, saved_sleep = bridge.upload, cli.time.sleep
        bridge.status, bridge.call, bridge.upload = status, call, lambda path, name: uploads.append(name)
        cli.time.sleep = lambda seconds: None
        try:
            with tempfile.TemporaryDirectory() as directory:
                picture = os.path.join(directory, "p.png")
                with open(picture, "wb") as handle:
                    handle.write(b"\x89PNG fake picture bytes")
                first = cli.cmd_add_image(cli.Session(screenshot=None), [picture])
                # Put page back on DotNarrow and repeat -> cache hit, no upload.
                cleared = cli.cmd_add_image(cli.Session(screenshot=None), ["--clear"])
                second = cli.cmd_add_image(cli.Session(screenshot=None), [picture])
                # Different fit/box/blend -> new cache id and upload; still not propagated.
                boxed = cli.cmd_add_image(cli.Session(screenshot=None),
                                          [picture, "--box", "safe", "--blend", "multiply", "--replace"])
                # Explicit --apply-to-new-pages propagates to notebook_template.
                propagated = cli.cmd_add_image(cli.Session(screenshot=None),
                                               [picture, "--fit", "cover", "--replace", "--apply-to-new-pages"])
                listed = cli.cmd_add_image(cli.Session(screenshot=None), ["list"])
        finally:
            bridge.upload, cli.time.sleep = saved_upload, saved_sleep

        self.assertRegex(first["background"], r"^Agent_[0-9a-f]{12}$")
        self.assertEqual(first["base"], "DotNarrow")
        self.assertEqual(first["notebook_template"], "DotNarrow")
        self.assertFalse(first["apply_to_new_pages"])
        self.assertEqual(cleared["background"], "DotNarrow")
        self.assertEqual((first["uploaded"], second["uploaded"], boxed["uploaded"], propagated["uploaded"]),
                         (True, False, True, True))
        self.assertEqual(first["background"], second["background"])
        self.assertNotEqual(first["background"], boxed["background"])
        self.assertEqual(boxed["box"], {"x": 54, "y": 100, "width": 1296, "height": 1670})
        self.assertEqual(boxed["blend"], "multiply")
        self.assertFalse(boxed["apply_to_new_pages"])
        self.assertEqual(boxed["notebook_template"], "DotNarrow")
        self.assertTrue(propagated["apply_to_new_pages"])
        self.assertEqual(propagated["notebook_template"], propagated["background"])
        self.assertEqual(len(uploads), 3)
        self.assertEqual(len(listed["images"]), 3)
        self.assertEqual(first["undo"], "kobo-touch notebook add-image --clear")

    def test_background_is_templates_only_and_propagates_by_default(self):
        fake = self.install(FakeBridge())
        seen = []

        def call(request, timeout=30.0):
            seen.append(request)
            if request["op"] == "background":
                return {"ok": True, "previous": "DotNarrow", "background": request["id"],
                        "notebook_template": request["id"] if request.get("propagate", True) else "DotNarrow",
                        "propagated": request.get("propagate", True), "status": fake.status()}
            return fake.call(request, timeout)

        saved_sleep = cli.time.sleep
        bridge.call, cli.time.sleep = call, lambda seconds: None
        try:
            res = cli.cmd_background(cli.Session(screenshot=None), ["Ruled"])
            page_only_res = cli.cmd_background(cli.Session(screenshot=None), ["Grid", "--this-page-only"])
            with tempfile.TemporaryDirectory() as directory:
                picture = os.path.join(directory, "photo.jpg")
                with open(picture, "wb") as handle:
                    handle.write(b"\xff\xd8\xff")
                with self.assertRaises(cli.UsageError) as caught:
                    cli.cmd_background(cli.Session(screenshot=None), [picture])
            with self.assertRaises(cli.UsageError):
                cli.cmd_background(cli.Session(screenshot=None), ["Agent_0123456789ab"])
        finally:
            cli.time.sleep = saved_sleep

        self.assertTrue(res["apply_to_new_pages"])
        self.assertEqual(res["notebook_template"], "Ruled")
        self.assertFalse(page_only_res["apply_to_new_pages"])
        self.assertEqual(page_only_res["notebook_template"], "DotNarrow")
        self.assertIn("add-image", str(caught.exception))

    def test_default_box_is_the_safe_box_and_time_grows_with_page_load(self):
        session = cli.Session(screenshot=None, offline=True)
        self.assertEqual(cli.default_box(session, cli.Options([], (), ("--box", "--margin"))), cli.SAFE_BOX)
        self.assertEqual(cli.default_box(session, cli.Options(["--margin", "100"], (), ("--box", "--margin")))[:2],
                         (104, 104))
        empty = cli.estimate_seconds(400, 6000, 0)
        full = cli.estimate_seconds(400, 6000, 3800)
        self.assertGreater(full, 3 * empty - 20)
        self.assertGreater(full, empty)


class SelectionCliTests(unittest.TestCase):
    def setUp(self):
        self.saved = (bridge.call, bridge.status)
        self.seen = []
        self.fake = FakeBridge()

        def fake_call(request, timeout=30.0):
            self.seen.append(request)
            if request["op"] == "selection":
                action = request["action"]
                out = {"ok": True, "action": action, "empty": False, "stroke_count": 12,
                       "box": {"x": 100.0, "y": 200.0, "width": 300.0, "height": 150.0},
                       "ink_before": 20, "ink_after": 20, "status": self.fake.status()}
                if action == "move" and getattr(self, "partial", False):
                    raise bridge.BridgeError("partial-group", "12 selected, 40 in the ink group; moved back", out)
                if action in ("move", "resize", "transform"):
                    out["box_before"] = out["box"]
                    out["box_after"] = {"x": 200.0, "y": 250.0, "width": 300.0, "height": 150.0}
                    out["method"] = "editor"
                elif action == "delete":
                    out["deleted"] = True
                    out["ink_after"] = 8
                elif action == "copy":
                    out["copied"] = True
                elif action == "paste":
                    out["pasted"] = True
                    out["at"] = request["at"]
                    out["ink_after"] = 32
                    out["pasted_strokes"] = 12
                elif action == "duplicate":
                    out["duplicated"] = True
                    out["pasted_strokes"] = 12
                    out["ink_after"] = 32
                elif action == "restyle":
                    out["restyled"] = True
                    out["style"] = request["style"]
                elif action == "convert":
                    out["converted"] = True
                    out["state"] = request["state"]
                elif action == "clear":
                    out["cleared"] = True
                return out
            return self.fake.call(request, timeout)

        bridge.call = fake_call
        bridge.status = self.fake.status

    def tearDown(self):
        bridge.call, bridge.status = self.saved

    def test_select_inspect_show_clear_and_selectors(self):
        session = cli.Session(screenshot=None)
        r_box = cli.cmd_select(session, ["--box", "100,200,300,150"])
        r_poly = cli.cmd_select(session, ["--polygon", "10,10,200,10,200,200", "--layer", "2", "--no-adjust"])
        r_circ = cli.cmd_select(session, ["--circle", "500,600,100", "--show"])
        r_all = cli.cmd_select(session, ["--all"])
        r_cur = cli.cmd_select(session, ["--current"])
        r_clr = cli.cmd_select(session, ["--clear"])

        self.assertTrue(r_box["ok"] and r_box["stroke_count"] == 12)
        self.assertEqual(self.seen[0], {"op": "selection", "action": "select", "box": [100.0, 200.0, 300.0, 150.0]})
        self.assertEqual(self.seen[1]["polygon"], [[10.0, 10.0], [200.0, 10.0], [200.0, 200.0]])
        self.assertEqual(self.seen[1]["layer"], 2)
        self.assertFalse(self.seen[1]["adjust_strokes"])
        self.assertEqual(self.seen[2]["circle"], [500.0, 600.0, 100.0])
        self.assertTrue(self.seen[2]["show"])
        self.assertTrue(self.seen[3]["all"])
        self.assertTrue(self.seen[4]["current"])
        self.assertTrue(r_clr["cleared"])
        self.assertEqual(self.seen[5], {"op": "selection", "action": "clear"})

    def test_move_resize_delete_copy_paste_duplicate_restyle_convert(self):
        session = cli.Session(screenshot=None)
        cli.cmd_move(session, ["--box", "safe", "--dx", "1in", "--dy", "-50"])
        cli.cmd_move(session, ["--layer", "2", "--to", "200,300"])
        cli.cmd_resize(session, ["--box", "100,100,200,200", "--scale", "1.5", "--rotate", "45", "--anchor", "top-left"])
        cli.cmd_resize(session, ["--all", "--to-box", "50,100,600,400", "--stretch"])
        dry = cli.cmd_delete(session, ["--layer", "2"])
        self.assertFalse(dry["committed"])
        self.assertNotIn("deleted", dry)
        self.assertEqual(self.seen.pop()["action"], "select")
        d = cli.cmd_delete(session, ["--layer", "2"] + ["--commit"])
        cli.cmd_copy(session, ["--box", "100,100,200,200"])
        p = cli.cmd_paste(session, ["--at", "700,900"])
        p2 = cli.cmd_paste(session, ["700", "900"])
        dup = cli.cmd_duplicate(session, ["--box", "100,100,200,200", "--dx", "300", "--dy", "0"])
        sty = cli.cmd_restyle(session, ["--all", "--shade", "2", "--width-mm", "0.8"])
        conv = cli.cmd_convert(session, ["--box", "100,100,500,300", "--state", "digital-edit"])

        self.assertAlmostEqual(self.seen[0]["dx"], 227.0)
        self.assertEqual(self.seen[0]["dy"], -50.0)
        self.assertEqual(self.seen[0]["box"], list(cli.SAFE_BOX))
        self.assertEqual(self.seen[1]["to"], [200.0, 300.0])
        self.assertEqual(self.seen[2]["scale"], 1.5)
        self.assertEqual(self.seen[2]["rotate"], 45.0)
        self.assertEqual(self.seen[2]["anchor"], "top-left")
        self.assertEqual(self.seen[3]["to_box"], [50.0, 100.0, 600.0, 400.0])
        self.assertFalse(self.seen[3]["keep_aspect"])
        self.assertTrue(d["deleted"])
        self.assertEqual(d["ink_after"], 8)
        self.assertEqual(self.seen[5]["action"], "copy")
        self.assertTrue(p["pasted"] and p["at"] == [700.0, 900.0])
        self.assertEqual(p2["at"], [700.0, 900.0])
        self.assertTrue(dup["verified"] and dup["pasted_strokes"] == 12 and dup["method"] == "clipboard")
        calls = [r for r in self.seen if r["op"] == "selection"]
        at = [i for i, r in enumerate(calls) if r.get("at") == [550.0, 275.0]]
        self.assertEqual(len(at), 1)
        self.assertEqual([r["action"] for r in calls[at[0] - 2:at[0] + 1]], ["select", "copy", "paste"])
        self.assertIn("color: #6e6e6e;", sty["style"])
        self.assertIn("-myscript-pen-width: 0.8;", sty["style"])
        self.assertTrue(conv["converted"] and conv["state"] == "digital-edit")

    def test_move_of_part_of_a_group_goes_through_the_clipboard(self):
        self.partial = True
        session = cli.Session(screenshot=None)
        moved = cli.cmd_move(session, ["--box", "100,200,300,150", "--dy", "400"])
        actions = [r["action"] for r in self.seen if r["op"] == "selection"]
        self.assertEqual(actions, ["move", "select", "copy", "delete", "paste", "clear"])
        self.assertEqual(self.seen[-2]["at"], [250.0, 675.0])
        self.assertEqual((moved["method"], moved["deleted_strokes"], moved["pasted_strokes"], moved["verified"]),
                         ("clipboard", 12, 12, True))
        with self.assertRaises(cli.UsageError):
            cli.cmd_move(session, ["--box", "100,200,300,150", "--dy", "4000"])

    def test_selection_usage_validation(self):
        session = cli.Session(screenshot=None)
        for fn, args in (
            (cli.cmd_select, []),
            (cli.cmd_select, ["--box", "10,10,100,100", "--all"]),
            (cli.cmd_select, ["--current", "--layer", "1"]),
            (cli.cmd_move, ["--box", "10,10,100,100"]),
            (cli.cmd_resize, ["--all"]),
            (cli.cmd_paste, []),
            (cli.cmd_restyle, ["--all"]),
            (cli.cmd_convert, ["--all", "--state", "bogus"]),
        ):
            with self.assertRaises(cli.UsageError, msg=f"{fn.__name__} {args}"):
                fn(session, args)



class NotebookCommandTests(unittest.TestCase):
    """page clear/delete/insert, read, menu, close and save against a fake bridge."""

    def setUp(self):
        self.saved = (bridge.call, bridge.status, cli.time.sleep)
        cli.time.sleep = lambda seconds: None
        test = self

        class Fake(FakeBridge):
            def __init__(self):
                super().__init__()
                self.page, self.pages, self.open = 2, 5, True
                self.ink_by_page = {1: 4, 2: 7, 3: 0, 4: 2, 5: 0}

            def status(self):
                out = super().status()
                out.update({"notebook": self.open, "page_number": self.page, "page_count": self.pages,
                            "ink_strokes": self.ink_by_page.get(self.page, 0), "file": "created-empty"})
                return out

            def call(self, request, timeout=30.0):
                self.requests.append(request)
                op, action = request["op"], request.get("action")
                reply = {"ok": True}
                if op == "page" and action in ("clear", "delete"):
                    test.assertIs(request.get("confirm"), True)
                    reply.update({"from": self.page, "ink_before": self.ink_by_page[self.page],
                                  "backup": "/mnt/onboard/.kobo/backup.nebo"})
                    self.ink_by_page[self.page] = 0
                elif op == "page" and action == "move":
                    reply.update({"from": self.page, "to": request["to"]})
                    self.page = request["to"]
                elif op == "page":
                    reply.update({"from": self.page, "to": request["to"]})
                    self.page = request["to"]
                elif op == "read" and request["what"] == "strokes":
                    reply.update({"stroke_total": 7, "points_format": "x0,y0,...",
                                  "strokes": [{"index": 0, "samples": 9, "box": [10, 20, 30, 40],
                                               "points": [10, 20, 40, 60]}]})
                elif op == "read":
                    reply["content"] = '{"type":"Raw Content"}' if request["what"] == "jiix" else "hello"
                elif op == "close":
                    self.open = False
                reply["status"] = self.status()
                return reply

        self.fake = Fake()
        bridge.call, bridge.status = self.fake.call, self.fake.status

    def tearDown(self):
        bridge.call, bridge.status, cli.time.sleep = self.saved

    def test_clear_and_delete_are_dry_runs_without_commit(self):
        session = cli.Session(screenshot=None)
        for action in ("clear", "delete"):
            result = cli.cmd_page(session, [action])
            self.assertFalse(result["committed"])
        self.assertFalse([r for r in self.fake.requests if r["op"] == "page"])
        done = cli.cmd_page(session, ["clear", "--commit"])
        self.assertTrue(done["committed"])
        self.assertEqual((done["page"], done["strokes_before"]), (2, 7))
        self.assertTrue(done["backup"])
        with self.assertRaises(cli.UsageError):
            cli.cmd_page(session, ["delete", "3", "--commit"])

    def test_insert_moves_the_blank_last_page(self):
        session = cli.Session(screenshot=None)
        result = cli.cmd_page(session, ["insert", "2"])
        self.assertEqual(result["page"], 2)
        pages = [r for r in self.fake.requests if r["op"] == "page"]
        self.assertEqual(pages, [{"op": "page", "to": 5}, {"op": "page", "action": "move", "to": 2}])

    def test_insert_refuses_when_the_last_page_has_ink(self):
        self.fake.ink_by_page[5] = 3
        with self.assertRaises(bridge.BridgeError) as caught:
            cli.cmd_page(cli.Session(screenshot=None), ["insert", "2"])
        self.assertEqual(caught.exception.error, "last-page-not-blank")
        self.assertFalse([r for r in self.fake.requests if r.get("action") == "move"])

    def test_read_strokes_text_and_jiix(self):
        session = cli.Session(screenshot=None)
        strokes = cli.cmd_read(session, ["strokes", "--detail", "2", "--box", "0,0,100,100"])
        self.assertEqual(self.fake.requests[-1],
                         {"op": "read", "what": "strokes", "detail": 2, "box": [0, 0, 100, 100]})
        self.assertEqual((strokes["stroke_total"], len(strokes["strokes"])), (7, 1))
        self.assertEqual(cli.cmd_read(session, ["text"])["content"], "hello")
        self.assertEqual(cli.cmd_read(session, ["jiix", "--with-strokes"])["content"], {"type": "Raw Content"})
        self.assertIs(self.fake.requests[-1]["strokes"], True)
        with self.assertRaises(cli.UsageError):
            cli.cmd_read(session, ["pdf"])

    def test_menu_and_close(self):
        session = cli.Session(screenshot=None)
        cli.cmd_menu(session, ["hide"])
        self.assertEqual(self.fake.requests[-1], {"op": "menu", "show": False})
        with self.assertRaises(cli.UsageError):
            cli.cmd_menu(session, ["toggle"])
        closed = cli.cmd_close(session, [])
        self.assertTrue(closed["closed"])
        self.assertEqual(closed["file"], "created-empty")


if __name__ == "__main__":
    unittest.main()
