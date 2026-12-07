"""Transport to the KoboNotebookPlus agent bridge.

The plugin watches /tmp/knp-agent/in on the Kobo (tmpfs). A request is a JSON
file renamed into that folder; the reply appears in /tmp/knp-agent/out.
Everything travels over the same stdin-only SSH session kobo-touch uses.
"""
import base64
import hashlib
import json
import os
import subprocess
import time
import uuid

SSH = os.environ.get("KOBO_SSH", "kobo")
ROOT = "/tmp/knp-agent"


def ssh_command():
    """ssh argv that reuses one connection: 0.03 s per request instead of 0.8 s (measured)."""
    cache = os.path.expanduser("~/.cache/kobo-ink")
    os.makedirs(cache, mode=0o700, exist_ok=True)
    return ["ssh", "-o", "BatchMode=yes", "-o", "ControlMaster=auto", "-o", f"ControlPath={cache}/ssh-%C",
            "-o", "ControlPersist=120", SSH, "sh", "-s"]


class BridgeError(Exception):
    """The bridge refused a request, or could not be reached."""

    def __init__(self, error, detail="", reply=None):
        super().__init__(f"{error}: {detail}" if detail else error)
        self.error = error
        self.detail = detail
        self.reply = reply or {}


def _encode(request):
    """Compact JSON with one stroke per line, so no shell line gets huge."""
    strokes = request.get("strokes")
    if strokes is None:
        return json.dumps(request, separators=(",", ":"))
    head = {k: v for k, v in request.items() if k != "strokes"}
    text = json.dumps(head, separators=(",", ":"))[:-1] + ',"strokes":[\n'
    text += ",\n".join(json.dumps(s, separators=(",", ":")) for s in strokes)
    return text + "\n]}"


def call(request, timeout=30.0):
    """Send one request and return the reply dict. Raises BridgeError.

    The plugin refuses page and layer edits for a while after any save
    ("save-settling", detail = milliseconds left); wait that out here."""
    for _ in range(3):
        try:
            return _call_once(request, timeout)
        except BridgeError as error:
            if error.error != "save-settling" or not str(error.detail).isdigit():
                raise
            time.sleep(int(error.detail) / 1000.0 + 0.3)
    return _call_once(request, timeout)


def _call_once(request, timeout=30.0):
    rid = uuid.uuid4().hex[:16]
    body = _encode(request)
    if "KNP_EOF" in body:
        raise BridgeError("bad-request", "payload contains the heredoc marker")
    polls = max(1, int(timeout / 0.05))
    script = f"""d={ROOT}
[ -d $d/in ] || {{ echo '{{"ok":false,"error":"no-bridge"}}'; exit 0; }}
cat > $d/in/{rid}.tmp <<'KNP_EOF'
{body}
KNP_EOF
mv $d/in/{rid}.tmp $d/in/{rid}.json
i=0
while [ ! -e $d/out/{rid}.json ]; do
  usleep 50000; i=$((i+1))
  if [ $i -gt {polls} ]; then rm -f $d/in/{rid}.json; echo '{{"ok":false,"error":"timeout"}}'; exit 0; fi
done
cat $d/out/{rid}.json; rm -f $d/out/{rid}.json
"""
    try:
        result = subprocess.run(ssh_command(), input=script.encode(), capture_output=True, timeout=timeout + 30)
    except subprocess.TimeoutExpired:
        raise BridgeError("ssh-timeout", "the Kobo did not answer; is it awake and on Wi-Fi?")
    if result.returncode:
        raise BridgeError("ssh-failed", result.stderr.decode(errors="replace").strip())
    try:
        reply = json.loads(result.stdout.decode(errors="replace"))
    except ValueError:
        raise BridgeError("bad-reply", result.stdout.decode(errors="replace")[:200])
    if not reply.get("ok"):
        raise BridgeError(reply.get("error", "unknown"), reply.get("detail", ""), reply)
    return reply


def upload(path, name, timeout=300.0):
    """Copy a local file to /tmp/knp-agent/files/<name> on the Kobo (tmpfs), checksum-verified."""
    with open(path, "rb") as handle:
        data = handle.read()
    digest = hashlib.sha256(data).hexdigest()
    text = base64.encodebytes(data).decode()
    script = f"""d={ROOT}/files
[ -d $d ] || {{ echo no-bridge; exit 0; }}
base64 -d > $d/{name}.tmp <<'KNP_B64'
{text}KNP_B64
got=$(sha256sum $d/{name}.tmp | cut -d' ' -f1)
if [ "$got" != "{digest}" ]; then rm -f $d/{name}.tmp; echo checksum-mismatch; exit 0; fi
mv $d/{name}.tmp $d/{name}; echo uploaded
"""
    try:
        result = subprocess.run(ssh_command(), input=script.encode(), capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise BridgeError("ssh-timeout", "the Kobo did not answer; is it awake and on Wi-Fi?")
    answer = result.stdout.decode(errors="replace").strip()
    if result.returncode or answer != "uploaded":
        raise BridgeError("upload-failed" if answer != "no-bridge" else "unavailable",
                          answer or result.stderr.decode(errors="replace").strip())


def status():
    return call({"op": "status"})["status"]
