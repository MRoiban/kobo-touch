#!/usr/bin/env bash
# Install kobo-touch on this computer, and optionally its touch helper on the Kobo.
#
#   ./install.sh              link `kobo-touch` into ~/.local/bin
#   ./install.sh --device     also copy the kobo-input helper to the Kobo over SSH
#   ./install.sh --uninstall  remove the link (the Kobo is left as it is)
#
# One line, without a checkout (clones into ~/.local/share/kobo-touch):
#   curl -fsSL https://raw.githubusercontent.com/MRoiban/kobo-touch/main/install.sh | bash
#
# Environment:
#   KOBO_TOUCH_HOME  where the one-line install puts the checkout (default ~/.local/share/kobo-touch)
#   KOBO_TOUCH_REPO  repository to clone (default https://github.com/MRoiban/kobo-touch)
#   PREFIX     where the link goes (default ~/.local; the link is $PREFIX/bin/kobo-touch)
#   KOBO_SSH   ssh destination of the Kobo (default "kobo", from ~/.ssh/config)
#
# Nothing is copied: the link points at this folder, so `git pull` updates the
# command. The script writes nothing on the Kobo unless --device is given.
set -euo pipefail

repo=${KOBO_TOUCH_REPO:-https://github.com/MRoiban/kobo-touch}
src=${BASH_SOURCE[0]:-}
if [ -n "$src" ] && [ -f "$(dirname "$src")/kobo-touch" ]; then
  here=$(cd "$(dirname "$src")" && pwd)
else
  # Piped from curl: fetch the repository, then run its own copy of this script.
  command -v git >/dev/null 2>&1 || { echo "install.sh: git is required" >&2; exit 1; }
  dest=${KOBO_TOUCH_HOME:-$HOME/.local/share/kobo-touch}
  if [ -d "$dest/.git" ]; then
    git -C "$dest" pull --ff-only --quiet
    echo "updated $dest"
  elif [ -e "$dest" ]; then
    echo "install.sh: $dest exists and is not a kobo-touch checkout; move it away first" >&2
    exit 1
  else
    mkdir -p "$(dirname "$dest")"
    git clone --quiet "$repo" "$dest"
    echo "cloned $repo into $dest"
  fi
  exec bash "$dest/install.sh" "$@"
fi
prefix=${PREFIX:-$HOME/.local}
bin=$prefix/bin
link=$bin/kobo-touch
device=0
uninstall=0

for arg in "$@"; do
  case $arg in
    --device) device=1 ;;
    --uninstall) uninstall=1 ;;
    -h|--help) sed -n '2,18p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "install.sh: unknown option $arg (try --help)" >&2; exit 2 ;;
  esac
done

if [ "$uninstall" = 1 ]; then
  if [ -L "$link" ] && [ "$(readlink "$link")" = "$here/kobo-touch" ]; then
    rm "$link"
    echo "removed $link"
  else
    echo "nothing to remove: $link is not a link to this folder"
  fi
  exit 0
fi

missing=0
for tool in python3 ssh; do
  if ! command -v "$tool" >/dev/null 2>&1; then
    echo "install.sh: $tool is required and was not found" >&2
    missing=1
  fi
done
[ "$missing" = 0 ] || exit 1
if ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 8))'; then
  echo "install.sh: python3 3.8 or newer is required" >&2
  exit 1
fi

if [ -e "$link" ] && [ ! -L "$link" ]; then
  echo "install.sh: $link exists and is not a link; move it away first" >&2
  exit 1
fi
mkdir -p "$bin"
ln -sfn "$here/kobo-touch" "$link"
echo "linked $link -> $here/kobo-touch"
case ":$PATH:" in
  *":$bin:"*) ;;
  *) echo "note: $bin is not on your PATH; add it, for example:"
     echo "  echo 'export PATH=\"$bin:\$PATH\"' >> ~/.bashrc" ;;
esac

helper=$here/kobo-input/kobo-input
if [ "$device" = 0 ]; then
  echo "next: ./install.sh --device   (copies the touch helper to the Kobo over SSH)"
  exit 0
fi

if [ ! -f "$helper" ]; then
  # A git checkout has no built helper: take the one from the latest release,
  # or build it with Docker when the download is not possible.
  url=$repo/releases/latest/download
  tmp=$(mktemp -d)
  trap 'rm -rf "$tmp"' EXIT
  if command -v curl >/dev/null 2>&1 \
      && curl -fsSL "$url/kobo-input" -o "$tmp/kobo-input" \
      && curl -fsSL "$url/kobo-input.sha256" -o "$tmp/kobo-input.sha256"; then
    want=$(cut -d" " -f1 "$tmp/kobo-input.sha256")
    got=$( (sha256sum "$tmp/kobo-input" 2>/dev/null || shasum -a 256 "$tmp/kobo-input") | cut -d" " -f1)
    if [ -z "$want" ] || [ "$want" != "$got" ]; then
      echo "install.sh: the downloaded helper does not match its checksum" >&2
      exit 1
    fi
    install -m 755 "$tmp/kobo-input" "$helper"
    echo "downloaded the kobo-input helper from the latest release"
  elif command -v docker >/dev/null 2>&1; then
    echo "building the kobo-input helper with NickelTC (docker)"
    docker run --rm -v "$here:/w" -w /w ghcr.io/pgaskin/nickeltc:1 make -C kobo-input
  else
    echo "install.sh: kobo-input/kobo-input is missing; it could not be downloaded and docker is not available to build it." >&2
    exit 1
  fi
fi

host=${KOBO_SSH:-kobo}
if ! echo 'echo ok' | ssh -o BatchMode=yes -o ConnectTimeout=8 "$host" sh -s 2>/dev/null | grep -q '^ok$'; then
  echo "install.sh: cannot reach the Kobo as \"$host\" over SSH." >&2
  echo "Wake it, check Wi-Fi, and see README.md (Setup, step 1). Set KOBO_SSH if the host has another name." >&2
  exit 1
fi
"$here/kobo-touch" install
"$here/kobo-touch" info
echo "done: try  kobo-touch screen page.png"
