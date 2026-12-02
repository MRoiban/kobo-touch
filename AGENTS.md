# Agent Instructions

- Only write touch events to the touchscreen device (`/dev/input/event2` on the
  Elipsa 2E). Never inject events on the power key or other input devices.
- Take a screenshot before and after every action, and stop at the first
  unexpected result.
- Never tap through factory reset, sign-out, USB "Connect", storage or firmware
  settings, or delete dialogs without asking the user first.
- Don't copy files onto a Kobo from macOS 27 (Finder or `cp` onto the mounted
  drive). Its FSKit FAT driver writes duplicate 8.3 short names; the Kobo
  deletes those files at boot and can end up factory-resetting. Copy over SSH
  instead (`scripts/push-over-ssh.sh`).

## Drawing on notebook pages (`kobo-touch ink`)

To put ink on the open notebook page (drawings, text, erasing, selecting), use
`kobo-touch ink`, never taps or swipes: fingers do not draw. Read
[`docs/INK.md`](docs/INK.md) first. The short version:

1. `kobo-touch ink look page.png` and read the screenshot and the JSON.
2. Run `ink draw FILE.svg` / `ink write "TEXT"` **without** `--commit`, and
   look at the preview image it saves.
3. Run the same command with `--commit`, and look at the result image.
4. `kobo-touch ink undo --last` removes that drawing, if it is small (see the
   guide: the notebook's undo does not reach back through a large drawing).

Turn pages with `ink page next|prev|N` and manage layers with
`ink layer list|add|select N`, not with swipes and menu taps. For photos,
scans or shaded art, do not draw strokes: put the image behind the page with
`kobo-touch notebook background IMAGE` (only on pages the owner asked for).

Coordinates are screenshot pixels. The page is always 1404 × 1872; drawings
go into the safe box 54,100,1296,1670 unless you pass `--box`. Draw only where the preview shows free
space; never over the owner's notes unless asked. Ask before using an eraser
on anything you did not draw, and before tapping **Delete** in a menu.

## Autonomous on-device development (kobo-touch)

Agents can build, install, run and check changes on the Kobo **without a human**,
using SSH plus [kobo-touch](https://github.com/MRoiban/kobo-touch), which takes
screenshots and injects taps and swipes. Follow this loop, and stop to ask the user
only in the cases listed under "Needs a human".

### Tools (on the dev machine)

- `ssh kobo`: a root shell on the Kobo (alias in `~/.ssh/config`). Stock sshd
  forces every login into a shell that reads **stdin**, so send commands as
  `echo '…' | ssh kobo sh -s`; arguments after `ssh kobo` are ignored, and
  `scp`/`sftp` do not work.
- Copy files with `push-over-ssh.sh <local> <remote> kobo` (from kobo-touch's
  `scripts/`). It writes a temp file, checks SHA-256, then renames it into place.
- `kobo-touch` (T3 project `kobo-touch`, `/home/jarvis/.t3/projects/kobo-touch/kobo-touch`):
  `screen FILE`, `tap X Y`, `swipe X1 Y1 X2 Y2 [MS]`, `hold X Y [MS]`, `tree`,
  `find`, and `--shot FILE` after any touch. Screen pixels are portrait
  1404×1872 on the Elipsa 2E. Taps follow the screen's rotation (it can be
  held either way up), so screenshot pixels are always the right coordinates.
  After a reboot or any navigation, take a screenshot before the next tap:
  the screen may not be where you expect.
- Faster screenshots and the widget tree need the kobo-screen plugin with
  `debug=true` and `export KOBO_HOST=$(kobo-touch find | head -1)`.

### The loop

1. **Reachable?** Run `nc -z -w3 "$KOBO_HOST" 22`, and if that fails,
   `kobo-touch find`. If nothing answers, the Kobo is asleep or off Wi-Fi:
   stop and ask the user to wake it.
2. **Back up before changing the device:**
   `echo 'cd /mnt/onboard && tar cf - .kobo "My Notebooks" .adds' | ssh kobo sh -s > backup-$(date +%s).tar`
3. **Build** with NickelTC (`docker run --rm -v "$PWD:/work" -w /work ghcr.io/pgaskin/nickeltc:1 make …`).
4. **Deploy** the plugin with `push-over-ssh.sh <lib>.so /usr/local/Kobo/imageformats/<lib>.so kobo`.
5. **Restart Nickel by rebooting:** `echo 'sync; (sleep 2; reboot) >/dev/null 2>&1 &' | ssh kobo sh -s`,
   then wait about 60 s with `until nc -z -w3 "$KOBO_HOST" 22; do sleep 5; done`.
6. **Did it load?** Run `echo 'logread | grep -i "<plugin name>" | tail -40; ls /usr/local/Kobo/imageformats' | ssh kobo sh -s`.
   A `<lib>.so.failsafe` name means NickelHook's failsafe is still armed (first
   30 s), or that init crashed and the plugin was disabled.
7. **Exercise the feature** with kobo-touch: screenshot, then `tree` to find
   widgets, then tap by widget geometry, then screenshot again. Read the
   screenshots, and treat them as the evidence of what happened.
8. **Before the next reboot**, check the storage read-only:
   `echo 'dosfsck -n /dev/mmcblk0p12' | ssh kobo sh -s`. A dirty bit is normal
   while mounted; duplicate entries or cross-linked clusters mean stop.

Useful coordinates (Elipsa 2E). Bottom bar: Home (140,1819), My Books
(421,1819), My Notebooks (702,1819), Discover (982,1819), More (1263,1819).
Inside a notebook: next page `swipe 1150 1000 250 1000`, previous page
`swipe 250 1000 1150 1000`. Prefer `tree` geometry over hard-coded coordinates.

### Recovery an agent can do alone

- **Plugin misbehaves:** `echo 'rm /usr/local/Kobo/imageformats/<lib>.so*; sync; reboot' | ssh kobo sh -s`.
- **Nickel frozen but SSH alive:** reboot over SSH (step 5).
- **IP changed:** use `kobo-touch find`.

### Needs a human (stop and ask)

- **The Kobo is asleep, or Wi-Fi is off.** Only the power button wakes it; never
  inject the power key.
- **Nickel crash-loops.** Nickel starts Wi-Fi, so SSH is gone too. The user has
  to recover it over USB.
- **Anything physical:** plugging or unplugging USB, Nickel's Connect prompt.
- **Destructive or account UI:** factory reset, sign out, deleting books or
  notebooks, firmware updates, storage settings.
- **Writing to the mounted Kobo drive from macOS 27:** never do this (see the
  device safety rules above).

To keep the device available: `[DeveloperSettings] ForceWifiOn=true` is set in
`/mnt/onboard/.kobo/Kobo/Kobo eReader.conf` (since 2026-11-02; a backup of the
previous file is on jarvis in `~/Backups/kobo/`), so Wi-Fi stays up while the
Kobo is awake. It still sleeps after `[PowerOptions] AutoSleepMinutes=60` of
inactivity. Injected taps probably reset that timer (not yet verified). Keep it on the charger.
