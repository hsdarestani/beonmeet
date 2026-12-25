#!/usr/bin/env python3
"""Refresh authentication evidence on idle persistent browser profiles."""
import fcntl
import threading
from concurrent.futures import ThreadPoolExecutor
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time
import urllib.request
ROOT=pathlib.Path('/opt/beonmeet')
PORTS=(9126,9132,9133,9134,9135)
RUNTIME=ROOT/'.five-isolated-runtime'
AUTH_LINKS=RUNTIME/'qa_meet_links.json'
PROBE=ROOT/'scripts/probe_recorder_auth.js'
REFRESH_AFTER = 120
RETRY_AFTER = 30
REAUTH_RECHECK_AFTER = 120

def config():
    data={}
    for s in (ROOT/'.env').read_text().splitlines():
        if '=' in s and not s.lstrip().startswith('#'):
            k,v=s.split('=',1)
            if k in ('WORKER_AUTH_STATE_FILE','BEONMEET_DATA_DIR'):data[k]=v
    return data

def capacity(port):
    with urllib.request.urlopen('http://127.0.0.1:%d/capacity'%port,timeout=6) as r:
        x=json.load(r)
    return x.get('data') or x

def atomic_write(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,filename=tempfile.mkstemp(prefix='.auth-status-',dir=path.parent)
    try:
        os.fchmod(fd,0o644)
        with os.fdopen(fd,'w') as f:
            json.dump(data,f,separators=(',',':'))
            f.flush();os.fsync(f.fileno())
        os.replace(filename,path)
    finally:
        if os.path.exists(filename):os.unlink(filename)

def run_node(code,input_ports):
    if not code.is_file() or not AUTH_LINKS.is_file():
        raise FileNotFoundError("Private auth probe or fixture configuration missing")
    fd,filename=tempfile.mkstemp(prefix='.auth-input-',dir=RUNTIME)
    name = f'beonmeet-auth-probe-{os.getpid()}-{time.time_ns()}'
    try:
        os.fchmod(fd,0o600)
        with os.fdopen(fd,'w') as f:json.dump({'ports':input_ports},f)
        mounts=[
            '-v',f'{code}:/auth-script.js:ro',
            '-v',f'{AUTH_LINKS}:/qa-links.json:ro',
            '-v',f'{filename}:/qa-input.json:ro'
        ]
        cmd=['docker','run','--rm','--name',name,'--user','0','--network','beonmeet-single',
             '--memory=620m','--cpus=.6','--pids-limit=185','-e',
             'NODE_PATH=/usr/src/app/node_modules',*mounts,
             '--entrypoint','node','beonmeet-worker-audiofix:latest','/auth-script.js']
        return subprocess.run(cmd,text=True,capture_output=True,timeout=60 if len(input_ports)==1 else 165)
    except subprocess.TimeoutExpired:
        # Remove only this watchdog-owned ephemeral container, not recorder lanes.
        try:
            subprocess.run(['docker','rm','-f',name], capture_output=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            pass
        raise
    finally:
        if os.path.exists(filename):os.unlink(filename)

def chrome_name(port):
    return "beonmeet-chrome-single" if port == 9126 else f"beonmeet-isolated-chrome-{PORTS.index(port)+1}"


def browser_resources(port):
    """Read the actual cgroup without consuming another Chrome PID."""
    pid = int(subprocess.check_output(
        ["docker", "inspect", "-f", "{{.State.Pid}}", chrome_name(port)],
        timeout=3, stderr=subprocess.DEVNULL))
    if pid <= 1:
        raise ValueError("no running browser")
    base = pathlib.Path(f"/proc/{pid}/root/sys/fs/cgroup")
    def value(key):
        return int((base / key).read_text().strip())
    return {"tasks": value("pids.current"), "limit": value("pids.max"),
            "ram_mb": value("memory.current") // 1048576,
            "max_mb": value("memory.max") // 1048576,
            "cpu_us": int((base / "cpu.stat").read_text().split()[1])}


def can_recover(row, now):
    resources = row.get("resources", {})
    pressure = resources.get("ram_mb", 0) > .8 * resources.get("max_mb", 1)
    rendering = row.get("reason") in {"qa_room_access_or_render_error", "google_account_check_unconfirmed"}
    browser = row.get("reason") in {"probe_timeout", "browser_connection_failed", "browser_context_missing"}
    return ((browser or (pressure and rendering))
            and row["running_jobs"] == 0 and row["failures"] >= 3
            and now - row["last_restart"] >= 1800 and row["restart_streak"] < 2)


def main(parallelism=2):
    values = config()
    status_path = pathlib.Path(values.get("WORKER_AUTH_STATE_FILE") or
                               (values.get("BEONMEET_DATA_DIR") or str(ROOT / "data")) + "/worker-auth-readiness.json")
    try:
        old = json.loads(status_path.read_text())
    except (OSError, ValueError):
        old = {}
    previous = old.get("workers") or {}
    workers = {key: dict(value) for key, value in previous.items() if isinstance(value, dict)}
    last_repair = int(old.get("last_repair_at") or 0)
    status_path.parent.mkdir(parents=True, exist_ok=True)
    due = []
    publish = threading.Lock()
    # Each lane gets its own bounded subprocess and lease. An invalid or hung
    # lane must not discard successful proof for four otherwise usable lanes.
    # Publish successful results immediately and release that lane's lock.
    def scan(port):
        key = f"http://127.0.0.1:{port}"
        previous_row = previous.get(key) or {}
        try:
            for field in ("checked_at","last_verified_at","verdict_since","failures","last_restart","restart_streak","restarts"):
                int(previous_row.get(field) or 0)
        except (ValueError,TypeError,AttributeError):
            previous_row = {}
        checked = int(previous_row.get("checked_at") or 0)
        verified = int(previous_row.get("last_verified_at") or (checked if previous_row.get("ready") is True else 0))
        verdict = str(previous_row.get("verdict") or ("verified" if previous_row.get("ready") is True else "inconclusive"))
        row = {
            "status": verdict, "verdict": verdict,
            "reason": str(previous_row.get("reason") or "no_current_proof"),
            "ready": verdict == "verified", "checked_at": checked,
            "last_verified_at": verified,
            "verdict_since": int(previous_row.get("verdict_since") or checked),
            "running_jobs": None,
            **{name: int(previous_row.get(name) or 0) for name in
               ("failures", "last_restart", "restart_streak", "restarts")},
        }
        def persist():
            with publish:
                workers[key] = row.copy()
                atomic_write(status_path, {"workers": workers, "last_repair_at": last_repair})

        filename = status_path.with_name(f"worker-auth-{port}.lock")
        with filename.open("ab") as descriptor:
            os.fchmod(descriptor.fileno(), 0o644)
            try:
                fcntl.flock(descriptor.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                row.update(status="busy", ready=False)
                persist()
                return
            try:
                cap = capacity(port)
                row["running_jobs"] = int(cap["runningJobs"])
                busy = row["running_jobs"] > 0 or int(cap["availableSlots"]) <= 0
            except (OSError, ValueError, KeyError, TypeError):
                row.update(status="unavailable", ready=False, reason="worker_capacity_unreachable")
                persist()
                return
            if status_path.is_relative_to(ROOT):
                try:
                    usage = browser_resources(port)
                    stamp = int(time.time())
                    old_usage = previous_row.get("resources") or {}
                    elapsed = stamp - old_usage.get("stamp", stamp)
                    if elapsed > 0 and "cpu_us" in old_usage:
                        usage["cpu_pct"] = max(0, round((usage["cpu_us"] - old_usage["cpu_us"]) / elapsed / 10000, 1))
                    row["resources"] = dict(usage, stamp=stamp)
                except (ValueError, OSError, subprocess.SubprocessError, IndexError):
                    row.update(status="unavailable", ready=False, reason="browser_metrics_unavailable")
                    persist()
                    return
                if not busy and (usage["limit"] - usage["tasks"] < 100 or usage["limit"] < 450):
                    row.update(status="unavailable", ready=False, reason="browser_task_pressure")
                    persist()
                    return
            if busy:
                row.update(status="busy", ready=False)
                persist()
                return
            age = int(time.time()) - checked
            interval = {"verified": REFRESH_AFTER, "reauthentication_required": REAUTH_RECHECK_AFTER}.get(verdict, RETRY_AFTER)
            if 0 <= age < interval:
                persist()
                return
            row.update(status="checking", ready=False)
            persist()
            due.append(port)
            failure_reason = "probe_no_valid_result"
            proof = {}
            try:
                result = run_node(PROBE, [port])
                if result.returncode == 0:
                    proof = (json.loads(result.stdout).get("workers") or {}).get(key) or {}
                else:
                    failure_reason = "probe_process_failed"
            except subprocess.TimeoutExpired:
                failure_reason = "probe_timeout"
            except (ValueError, OSError, TypeError, AttributeError):
                failure_reason = "probe_execution_failed"
            finished = int(time.time())
            try:
                checked = int(proof.get("checked_at") or 0)
                status = proof.get("status")
            except (ValueError, TypeError, AttributeError):
                checked, status = 0, None
            if status not in {"verified", "inconclusive", "unavailable", "reauthentication_required"} or not 0 <= finished - checked <= 60:
                status, checked = "inconclusive", finished
                proof = {"reason": failure_reason}
            if row["verdict"] != status:
                row["verdict_since"] = checked
            row.update(status=status, verdict=status, ready=status == "verified", checked_at=checked,
                       reason=proof.get("reason"))
            if status == "verified":
                row.update(last_verified_at=checked, failures=0, restart_streak=0)
            else:
                row["failures"] = row["failures"] + 1 if previous_row.get("reason") == row["reason"] else 1
                if can_recover(row, finished):
                    # Still holding the same lane and deploy locks. Never restart on
                    # authentication, network or room-specific evidence alone.
                    try:
                        if int(capacity(port)["runningJobs"]) == 0:
                            row.update(last_restart=finished, restarts=row["restarts"] + 1,
                                       restart_streak=row["restart_streak"] + 1, failures=0)
                            persist()
                            subprocess.run(["docker", "restart", "-t", "12", chrome_name(port)],
                                           check=True, timeout=22, capture_output=True)
                    except (OSError, KeyError, ValueError, TypeError, subprocess.SubprocessError):
                        row["reason"] = "browser_restart_failed"
            persist()

    with ThreadPoolExecutor(max_workers=parallelism) as pool:
        list(pool.map(scan, PORTS))

    totals = {status: sum(row["status"] == status for row in workers.values())
              for status in ("verified", "busy", "inconclusive", "unavailable", "reauthentication_required")}
    print("AUTH_WATCH_STATUS", json.dumps(totals, sort_keys=True), "probed", len(due), flush=True)

if __name__=='__main__':
    try:
        if os.environ.get('AUTH_WATCH_INSIDE_LOCKED_DEPLOY')=='1':
            # Deployment workflow already holds the exclusive VPS deploy lock.
            main()
        else:
            with pathlib.Path('/var/lock/pars-vds-bot-deploy.lock').open('a') as lock:
                try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                except BlockingIOError:
                    print('AUTH_WATCH_DEPLOY_LOCK_BUSY_SKIP',flush=True);sys.exit(0)
                main()
    except Exception as e:
        print('AUTH_WATCH_FATAL',type(e).__name__,flush=True)
        sys.exit(1)
