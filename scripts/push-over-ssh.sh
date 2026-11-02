#!/bin/sh
# Usage: push-over-ssh.sh <local file> <remote path> [ssh host, default: kobo]
# Copies a file to the Kobo through the stock firmware's forced-command SSH
# login (which only gives a shell on stdin): base64 in a here-doc, written to a
# temp file, SHA-256 checked, then renamed into place.
set -eu
src=$1; dst=$2; host=${3:-kobo}
sum=$( (shasum -a 256 "$src" 2>/dev/null || sha256sum "$src") | cut -d" " -f1)
{
  echo "set -e; tmp=\"$dst.ks-tmp\"; base64 -d > \"\$tmp\" <<\"KSB64EOF\""
  base64 < "$src" | fold -w 76
  echo "KSB64EOF"
  echo "got=\$(sha256sum \"\$tmp\" | cut -d\" \" -f1); if [ \"\$got\" != \"$sum\" ]; then rm -f \"\$tmp\"; echo CHECKSUM-MISMATCH; exit 1; fi"
  echo "chmod 755 \"\$tmp\"; mv \"\$tmp\" \"$dst\"; sync; echo \"pushed $dst \$got\""
} | ssh -o BatchMode=yes "$host" sh -s
