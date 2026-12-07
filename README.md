# kobo-touch

See and drive a Kobo e-reader's screen from your computer over SSH: take
screenshots, then tap, swipe and long-press anywhere, as if your finger were
on the glass.

```sh
./kobo-touch screen now.png                       # what the Kobo shows right now
./kobo-touch tap 702 1819 --shot after.png        # tap "My Notebooks", screenshot the result
./kobo-touch swipe 1150 1000 250 1000             # turn the page in a book or notebook
./kobo-touch hold 600 900 1200                    # long-press (context menus, selection)
```

It needs no firmware patch and no plugin. A 10 KB helper (`kobo-input`) writes
standard Linux input events into the touchscreen device, and Nickel, Kobo's
reading app, handles them exactly like real touches. Screenshots come straight
from the framebuffer.

## What it's good for

- **Remote control:** flip pages, open books and notebooks, or change settings
  while the Kobo sits across the room or on a stand.
- **Automation and scripts:** repeatable sequences, such as "open notebook X,
  go to the last page, screenshot it", or batch page captures.
- **Testing Kobo mods:** drive the UI while developing NickelHook plugins, with
  a screenshot after every step as evidence (it was built while developing
  [kobo-screen](https://github.com/MRoiban/kobo-screen)).
- **AI agents:** a simple see–act loop (screenshot, decide, tap) that lets an
  assistant operate the device for you.
- **Accessibility:** operate the device from a keyboard or a bigger screen.

## Setup

1. **Enable SSH on the Kobo.** Stock firmware includes OpenSSH. On the Kobo
   drive, rename `.kobo/ssh-disabled` to `.kobo/ssh-enabled`, then reboot.
   The first `ssh root@<kobo-ip>` asks you to set a root password. Add your
   key to `/root/.ssh/authorized_keys` and an entry to `~/.ssh/config`:
   ```
   Host kobo
     HostName 192.168.1.50
     User root
     IdentityFile ~/.ssh/kobo_ed25519
   ```
   Stock sshd forces every login into a shell reading stdin; `kobo-touch` sends
   its commands that way. `scp` doesn't work, so files are copied with
   `scripts/push-over-ssh.sh`, base64-encoded and checksum-verified.
2. **Install the command and the helper.** One line installs the command on
   your computer (it clones this repository into `~/.local/share/kobo-touch`
   and writes nothing on the Kobo):
   ```sh
   curl -fsSL https://raw.githubusercontent.com/MRoiban/kobo-touch/main/install.sh | bash
   ```
   Then, or from your own checkout, copy the helper to the Kobo:
   ```sh
   ~/.local/share/kobo-touch/install.sh --device     # or ./install.sh --device
   ```
   This links `kobo-touch` into `~/.local/bin` and copies the small touch
   helper to the Kobo (`/mnt/onboard/.adds/kobo-ui/kobo-input`), then prints
   the touch device it found. Without `--device` it only makes the link.
   A release archive includes the helper already built; in a git checkout
   the script downloads it from the latest release and checks its SHA-256,
   or builds it with Docker
   (`docker run --rm -v "$PWD:/w" -w /w ghcr.io/pgaskin/nickeltc:1 make -C kobo-input`).
   `./install.sh --uninstall` removes the link.
3. **Check the calibration.** Touch panels are often rotated relative to the
   screen. The defaults fit the **Kobo Elipsa 2E** (`KI_SWAP=1 KI_FLIPX=1`:
   touch X runs along the screen's Y axis, flipped), and follow it when it is
   held the other way up (framebuffer `rotate=3`). For another model, run
   `./kobo-touch record 20`, tap the top-left corner and then the bottom-right
   corner, and set `KI_SWAP`, `KI_FLIPX`, `KI_FLIPY`, `KI_W` and `KI_H` to match.

## Drawing on notebook pages (`kobo-touch ink`)

With the [KoboNotebookPlus](https://github.com/MRoiban/KoboNotebookPlus) plugin
installed (a build with agent bridge protocol 3), `kobo-touch ink` puts real ink on the notebook page that is open:
SVG drawings, single-stroke text, or raw polylines, drawn with the Kobo's own
pens. It can also select the eraser and the lasso and use them.

```sh
./kobo-touch ink look page.png                          # the page and its state, as JSON
./kobo-touch ink draw examples/mountain-lake.svg        # preview only: nothing is drawn yet
./kobo-touch ink draw examples/mountain-lake.svg --commit
./kobo-touch ink write "Remember the milk" --at 120,300 --height 6mm --font script --commit
./kobo-touch ink undo --last                            # removes the last drawing
./kobo-touch ink page next                              # turn the page (or: prev, a page number)
./kobo-touch ink layer add                              # new layer on top, made active
./kobo-touch notebook add-image photo.jpg               # composite an image over the current page's template
./kobo-touch notebook background Ruled                  # change the notebook's template (this page + new pages)
```

Every command prints JSON, previews by default, and can be undone.
[`docs/INK.md`](docs/INK.md) is the full guide, written for AI agents.
`python3 tests/test_ink.py` runs the offline tests.

## Faster screenshots and widget names (optional)

If the [kobo-screen](https://github.com/MRoiban/kobo-screen) plugin is
installed with `debug=true`, set `KOBO_HOST=<kobo-ip>` and put its token in
`~/.config/kobo-screen/token`. Screenshots then take about 0.3 s instead of
about 3 s, and `./kobo-touch tree` lists Nickel's on-screen widgets with exact
positions (for example `MainNavButton#notebooksButton [562,1767 280x105]`), so
you can tap buttons by geometry instead of guessing from pixels.

## Commands

| Command | |
|---|---|
| `screen [out.png]` | Screenshot (8-bit grayscale PNG) |
| `tap X Y` | Tap at screen pixels (portrait) |
| `hold X Y [MS]` | Long-press, 800 ms by default |
| `swipe X1 Y1 X2 Y2 [MS]` | Swipe, 300 ms by default |
| `info` | Touch device and axis ranges |
| `record [SECONDS]` | Print real touches, for calibration |
| `install` | Copy the helper to the Kobo |
| `find` | Locate the Kobo on the LAN (kobo-screen discovery, then an SSH sweep) |
| `tree` | Widget tree (needs the kobo-screen plugin) |
| `ink …` | Draw and write on the open notebook page ([docs/INK.md](docs/INK.md)) |

Add `--shot FILE` to any touch command to take a screenshot 1.2 s afterwards.

## For AI agents

`AGENTS.md` (also loaded through `CLAUDE.md`) contains a complete loop for
developing on the device with no human in the loop: reach it, back up,
build, deploy, reboot and wait, verify the plugin loaded, drive the UI and check
it, then a storage health check. It also lists the few cases that need a person
(a sleeping Kobo, a crash loop, anything physical or destructive).

## Safety

`kobo-touch` only writes touch events to the touchscreen device
(`/dev/input/event2` by default; `KI_DEV` overrides it). It changes no firmware,
kernel settings, or storage, apart from copying the helper once. The real risk is
tapping the wrong thing, so:

- Take a screenshot before acting, and after.
- Don't script taps through factory reset, sign-out, "Connect" (USB drive),
  storage settings, or delete dialogs without a human confirming.
- Never inject the power key.

Tested on a Kobo Elipsa 2E (firmware 4.38.23852).

## Credits

Text is drawn with the Hershey fonts (`kobo_ink/fonts/*.jhf`), digitised by
Dr. A. V. Hershey at the U.S. National Bureau of Standards and distributed in
this format by James Hurt (Cognition, Inc.). They may be used freely provided
this acknowledgement is kept.

## License

This project does not yet have a license. All rights reserved: public
visibility does not grant permission to redistribute or reuse the source.
The Hershey font data in `kobo_ink/fonts`
is covered by its own terms in `kobo_ink/fonts/README`.
