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
