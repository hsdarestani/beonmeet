"""Run under the shared deploy lock. Stage on the host and fail closed on drift."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

from deploy_recording_reliability import (ROOT, SERVICE, TIMER, atomic_copy, ensure_idle,
                                          get, run, stage, wait_for_health)
from patch_meet_lifecycle import patch, BASE

CURRENT = "029e66dc541d08c1924c59059d2c236b7f01bdd6"
OVERLAY = ROOT / ".five-slot-pilot-backup-20261119T084038/GoogleMeetBot.overlay.js"
WORKERS = {9126: "beonmeet-worker-five", **{9130+i: f"beonmeet-isolated-worker-{i}" for i in range(2, 6)}}
FILES = ("app/main.py", "scripts/worker_auth_monitor.py", "scripts/probe_recorder_auth.js")
AUTH = ROOT / "data/worker-auth-readiness.json"
TARGET = "/usr/src/app/dist/bots/GoogleMeetBot.js"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def restart_workers(expected):
    run("docker", "restart", "-t", "20", *WORKERS.values(), timeout=135)
    for port, name in WORKERS.items():
        for _ in range(25):
            try:
                if int(get(port, "capacity")["runningJobs"]) == 0:
                    break
            except OSError:
                pass
            time.sleep(1)
        else:
            raise RuntimeError(f"worker {port} did not return idle")
        if run("docker", "exec", name, "sha256sum", TARGET).decode().split()[0] != expected:
            raise RuntimeError(f"worker {port} revision mismatch")
        print("VERIFIED_RECORDER", port, expected, flush=True)


def deploy(release, apply):
    if run("git", "rev-parse", release).decode().strip() != release:
        raise ValueError("unresolved release")
    directory = Path(tempfile.mkdtemp(prefix=".meet-guard-", dir=ROOT))
    stage(release, directory, FILES, CURRENT)
    assert digest(ROOT/"app/main.py") == "cb89c50281b2ec5b5a6259757591511353dda6b72e8da4aabd34d8dddc1428e1"
    for filename in FILES[1:]:
        assert (ROOT/filename).read_bytes() == run("git", "show", f"{CURRENT}:{filename}")
    for port, worker in WORKERS.items():
        assert run("docker", "exec", worker, "sha256sum", TARGET).decode().split()[0] == BASE
    overlay = directory / OVERLAY.name
    shutil.copy2(OVERLAY, directory / (OVERLAY.name + ".before"))
    overlay.write_bytes(patch(OVERLAY.read_bytes()))
    shutil.copystat(OVERLAY, overlay)
    os.chown(overlay, OVERLAY.stat().st_uid, OVERLAY.stat().st_gid)
    result = subprocess.run(["docker", "exec", "-i", WORKERS[9126], "node", "--check"],
                            input=overlay.read_bytes(), capture_output=True, timeout=15)
    if result.returncode:
        print(result.stderr.decode()[:400])
        raise ValueError("invalid generated recorder")
    print("STAGED_OVERLAY", digest(overlay), flush=True)
    if not apply:
        shutil.rmtree(directory)
        return
    ensure_idle()
    assert AUTH.is_file()
    run("systemctl", "stop", TIMER)
    changed = False
    try:
        hold = directory/"hold"
        shutil.copy2(AUTH, hold)
        hold.write_text('{"workers":{}}')
        os.chown(hold, AUTH.stat().st_uid, AUTH.stat().st_gid)
        atomic_copy(hold, AUTH)
        time.sleep(34)
        ensure_idle()
        assert not get(8109, "health")["authenticated_free_workers"]
        changed = True
        for filename in FILES:
            atomic_copy(directory/Path(filename).name, ROOT/filename)
        atomic_copy(overlay, OVERLAY)
        restart_workers(digest(overlay))
        run("systemctl", "restart", SERVICE)
        wait_for_health()
        for filename in FILES:
            assert digest(ROOT/filename) == digest(directory/Path(filename).name)
            print("VERIFIED", release, filename, digest(ROOT/filename), flush=True)
        assert get(8109, "health")["auth_guard_enabled"]
    except Exception:
        if changed:
            for live in [ROOT/f for f in FILES] + [OVERLAY]:
                backup = directory/(live.name+".before")
                os.chown(backup, live.stat().st_uid, live.stat().st_gid)
                atomic_copy(backup, live)
            restart_workers(BASE)
            run("systemctl", "restart", SERVICE)
            wait_for_health()
        raise
    finally:
        # Demand fresh proof. Do not revive pre-restart readiness.
        run("systemctl", "start", TIMER)
        run("systemctl", "start", "--no-block", "beonmeet-auth-watch.service")


if __name__ == "__main__":
    deploy(sys.argv[1], sys.argv[2:] == ["--apply"])
