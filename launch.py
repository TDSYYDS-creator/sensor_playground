"""Start and supervise the platform API, dashboard, and configured telemetry receiver."""
import argparse
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import time
from urllib.request import Request,urlopen
from sensor_platform.platform_config import DEFAULT_CONFIG,ROOT,load_settings

def resolve_node():
    """Find Node from ordinary terminals as well as the development app's PATH."""
    remembered=ROOT/"runtime"/"node_path.txt"
    candidates=[os.environ.get("PLAYGROUND_NODE"),str(ROOT/".tools"/"node"/"node.exe"),shutil.which("node")]
    if remembered.is_file():
        candidates.append(remembered.read_text(encoding="utf-8").strip())
    if os.name=="nt":
        for folder in (os.environ.get("ProgramFiles"),os.environ.get("ProgramFiles(x86)")):
            if folder:candidates.append(str(Path(folder)/"nodejs"/"node.exe"))
        local=os.environ.get("LOCALAPPDATA")
        if local:candidates.append(str(Path(local)/"Programs"/"nodejs"/"node.exe"))
    flags=subprocess.CREATE_NO_WINDOW if os.name=="nt" else 0
    for candidate in dict.fromkeys(candidates):
        if not candidate or not Path(candidate).is_file():continue
        try:
            result=subprocess.run([candidate,"--version"],capture_output=True,text=True,timeout=5,creationflags=flags)
            if result.returncode or int(result.stdout.strip().lstrip("v").split(".")[0])<20:continue
        except (OSError,ValueError,subprocess.TimeoutExpired):continue
        remembered.parent.mkdir(parents=True,exist_ok=True)
        remembered.write_text(str(Path(candidate).resolve()),encoding="utf-8")
        return str(Path(candidate).resolve())
    raise SystemExit("Node.js >=20 not found. Set PLAYGROUND_NODE to node.exe, or install Node.js >=20 and reopen PowerShell.")

class ChildJob:
    """Windows Job Object: kill child processes if this launcher exits unexpectedly.

    A normal Ctrl+C runs the finally block below. If the launcher is killed or its
    terminal is closed, Windows still closes the job handle and terminates the
    Python service and Node dashboard with it, so port 3000 cannot stay orphaned.
    The class is deliberately best-effort: unsupported platforms and assignment
    failures fall back to the existing explicit shutdown path.
    """

    def __init__(self):
        self.handle=None
        self._kernel32=None
        if os.name!="nt":return
        try:
            import ctypes
            from ctypes import wintypes

            class BasicLimit(ctypes.Structure):
                _fields_=[("PerProcessUserTimeLimit",wintypes.LARGE_INTEGER),
                          ("PerJobUserTimeLimit",wintypes.LARGE_INTEGER),
                          ("LimitFlags",wintypes.DWORD),
                          ("MinimumWorkingSetSize",ctypes.c_size_t),
                          ("MaximumWorkingSetSize",ctypes.c_size_t),
                          ("ActiveProcessLimit",wintypes.DWORD),
                          ("Affinity",ctypes.c_size_t),
                          ("PriorityClass",wintypes.DWORD),
                          ("SchedulingClass",wintypes.DWORD)]

            class IoCounters(ctypes.Structure):
                _fields_=[("ReadOperationCount",ctypes.c_ulonglong),
                          ("WriteOperationCount",ctypes.c_ulonglong),
                          ("OtherOperationCount",ctypes.c_ulonglong),
                          ("ReadTransferCount",ctypes.c_ulonglong),
                          ("WriteTransferCount",ctypes.c_ulonglong),
                          ("OtherTransferCount",ctypes.c_ulonglong)]

            class ExtendedLimit(ctypes.Structure):
                _fields_=[("BasicLimitInformation",BasicLimit),
                          ("IoInfo",IoCounters),
                          ("ProcessMemoryLimit",ctypes.c_size_t),
                          ("JobMemoryLimit",ctypes.c_size_t),
                          ("PeakProcessMemoryUsed",ctypes.c_size_t),
                          ("PeakJobMemoryUsed",ctypes.c_size_t)]

            kernel32=ctypes.WinDLL("kernel32",use_last_error=True)
            kernel32.CreateJobObjectW.restype=wintypes.HANDLE
            kernel32.SetInformationJobObject.argtypes=[wintypes.HANDLE,ctypes.c_int,ctypes.c_void_p,wintypes.DWORD]
            kernel32.SetInformationJobObject.restype=wintypes.BOOL
            kernel32.AssignProcessToJobObject.argtypes=[wintypes.HANDLE,wintypes.HANDLE]
            kernel32.AssignProcessToJobObject.restype=wintypes.BOOL
            kernel32.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD]
            kernel32.OpenProcess.restype=wintypes.HANDLE
            kernel32.CloseHandle.argtypes=[wintypes.HANDLE]
            kernel32.CloseHandle.restype=wintypes.BOOL

            handle=kernel32.CreateJobObjectW(None,None)
            if not handle:return
            info=ExtendedLimit()
            info.BasicLimitInformation.LimitFlags=0x00002000  # KILL_ON_JOB_CLOSE
            if not kernel32.SetInformationJobObject(handle,9,ctypes.byref(info),ctypes.sizeof(info)):
                kernel32.CloseHandle(handle)
                return
            self._kernel32=kernel32
            self.handle=handle
        except (ImportError,OSError,AttributeError):
            self.handle=None
            self._kernel32=None

    def assign(self,process):
        if not self.handle or not self._kernel32:return False
        handle=self._kernel32.OpenProcess(0x0100|0x0001,False,process.pid)  # SET_QUOTA | TERMINATE
        if not handle:return False
        try:
            return bool(self._kernel32.AssignProcessToJobObject(self.handle,handle))
        finally:
            self._kernel32.CloseHandle(handle)

    def close(self):
        if self.handle and self._kernel32:
            self._kernel32.CloseHandle(self.handle)
            self.handle=None


def acquire_launcher_lock(path):
    """Let the OS release ownership on exit, including crashes and reboots.

    Keep the file itself: deleting it after unlocking can race another launcher.
    An old, empty lock file from earlier versions is safe to reuse.
    """
    lock=path.open("a+b")
    try:
        if os.name=="nt":
            import msvcrt
            # Windows may release a terminated process's file locks just after
            # its process handle signals exit. Allow that short cleanup window.
            for attempt in range(6):
                try:
                    lock.seek(0)
                    msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
                    break
                except OSError:
                    if attempt==5:raise
                    time.sleep(.1)
        else:
            import fcntl
            fcntl.flock(lock.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
    except OSError:
        lock.close()
        raise SystemExit("The platform is already running. Use its existing window or stop.ps1 before starting again.") from None
    try:
        lock.seek(0)
        lock.truncate()
        lock.write((str(os.getpid())+"\n").encode("ascii"))
        lock.flush()
    except BaseException:
        lock.close()
        raise
    return lock

def check_web_port(host, port):
    """Fail before startup instead of accepting a response from an old dashboard."""
    family=socket.AF_INET6 if ':' in host else socket.AF_INET
    with socket.socket(family,socket.SOCK_STREAM) as probe:
        if os.name=='nt': probe.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        try: probe.bind((host,port))
        except OSError as exc:
            raise RuntimeError(f'Dashboard port {host}:{port} is unavailable. Stop the previous platform or change web.port. ({exc})') from exc

def start_server_receiver(cfg, log, job, env):
    receiver = cfg["server_receiver"]
    command = [
        sys.executable, "-m", "Servers.receiver",
        "--bind", receiver["bind"], "--port", str(receiver["port"]),
        "--allow-source", receiver["allowed_source"],
        "--max-age", str(cfg["safety"]["stale_seconds"]),
    ]
    child = subprocess.Popen(command, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
    job.assign(child)
    return child


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--config",default=DEFAULT_CONFIG)
    p.add_argument("--duration",type=float,help="Optional bounded experiment duration in seconds")
    args=p.parse_args()
    cfg=load_settings(args.config)
    user_store=ROOT/os.environ.get("PLAYGROUND_USER_STORE",cfg["web"].get("user_store","data/auth/users.json"))
    user_store=user_store.resolve()
    if not user_store.is_relative_to(ROOT):raise SystemExit("User database must remain inside project")
    node=resolve_node()
    runtime=ROOT/"runtime"; runtime.mkdir(exist_ok=True)
    lock_path=runtime/"launcher.lock"
    lock=acquire_launcher_lock(lock_path)
    token=secrets.token_urlsafe(32)
    instance=secrets.token_hex(12)  # Public process identity, separate from authentication secrets.
    env=os.environ.copy(); env.update(PLAYGROUND_API_TOKEN=token,PLAYGROUND_CONFIG=args.config,PLAYGROUND_INSTANCE_ID=instance,PYTHONUNBUFFERED="1")
    children=[]
    job=ChildJob()
    session=runtime/"session.json"
    web_log=None
    receiver_log = None
    receiver = None
    receiver_retry_at = 0
    web_log_path=ROOT/'logs'/'dashboard.log'
    try:
        check_web_port(cfg['web']['host'],cfg['web']['port'])
        service=subprocess.Popen([sys.executable,"-m","sensor_platform.platform_service","--config",args.config],cwd=ROOT,env=env)
        children.append(service)
        job.assign(service)
        ready=False
        for _ in range(100):
            if service.poll() is not None: raise RuntimeError("Python service exited during startup")
            try:
                with urlopen(Request(f'http://{cfg["api"]["host"]}:{cfg["api"]["port"]}/status',headers={"Authorization":"Bearer "+token}),timeout=.3): ready=True
                break
            except OSError: time.sleep(.1)
        if not ready: raise RuntimeError("Python service readiness timed out")
        flags=subprocess.CREATE_NO_WINDOW if os.name=="nt" else 0
        web_log_path.parent.mkdir(exist_ok=True)
        web_log=web_log_path.open('wb')
        web=subprocess.Popen([node,str(ROOT/"web"/"server.js")],cwd=ROOT,env=env,creationflags=flags,stdout=web_log,stderr=subprocess.STDOUT)
        children.append(web)
        job.assign(web)
        web_host_for_check="127.0.0.1" if cfg["web"]["host"] in ("0.0.0.0","::") else cfg["web"]["host"]
        web_ready=False
        for _ in range(150):
            if web.poll() is not None:raise RuntimeError(f"Dashboard exited with code {web.returncode}; see {web_log_path}")
            try:
                with urlopen(f'http://{web_host_for_check}:{cfg["web"]["port"]}/',timeout=.3) as response:
                    web_ready=response.headers.get('X-Playground-Instance')==instance
                if web_ready: break
                time.sleep(.1)
            except OSError:time.sleep(.1)
        if not web_ready:raise RuntimeError("Dashboard readiness timed out")
        if cfg.get("server_receiver"):
            receiver_log = (ROOT / "logs" / "server-receiver.log").open("ab", buffering=0)
        session.write_text(json.dumps({"api_port":cfg["api"]["port"],"api_host":cfg["api"]["host"],"token":token,"launcher_pid":os.getpid()}),encoding="utf-8")
        web_host=cfg["web"]["host"]
        display_host="127.0.0.1" if web_host in ("0.0.0.0","::") else web_host
        print(f'\nDashboard: http://{display_host}:{cfg["web"]["port"]}',flush=True)
        print('9 named members can sign in; initial passwords are repeated name initials.\nCtrl+C or stop.ps1 to stop the entire platform.\n',flush=True)
        if web_host in ("0.0.0.0","::"):
            print(f'LAN access enabled: use this computer\'s campus IPv4 address with port {cfg["web"]["port"]}.',flush=True)
        start=time.monotonic()
        while all(c.poll() is None for c in children):
            if args.duration and time.monotonic()-start>=args.duration: break
            if receiver_log is not None:
                if receiver is not None and receiver.poll() is not None:
                    print(f"Server receiver exited ({receiver.returncode}); retrying in 5 seconds.", file=sys.stderr)
                    receiver = None
                    receiver_retry_at = time.monotonic() + 5
                if receiver is None and time.monotonic() >= receiver_retry_at:
                    try:
                        receiver = start_server_receiver(cfg, receiver_log, job, env)
                    except OSError as exc:
                        print(f"Could not start server receiver: {exc}", file=sys.stderr)
                        receiver_retry_at = time.monotonic() + 5
            time.sleep(.25)
        for name,child in [('Python service',service),('Dashboard',web)]:
            if child.poll() is not None and child.returncode != 0:
                raise RuntimeError(f'{name} exited with code {child.returncode}; see {web_log_path if name=="Dashboard" else ROOT/"logs"/"platform.log"}')
    except KeyboardInterrupt: pass
    finally:
        if receiver is not None and receiver.poll() is None:
            receiver.terminate()
            try:
                receiver.wait(timeout=3)
            except subprocess.TimeoutExpired:
                receiver.kill()
        if receiver_log is not None:
            receiver_log.close()
        if children:
            try:
                request=Request(f'http://{cfg["api"]["host"]}:{cfg["api"]["port"]}/shutdown',data=b'{}',headers={"Authorization":"Bearer "+token,"Content-Type":"application/json"})
                with urlopen(request,timeout=2): pass
            except OSError: pass
        for child in children:
            try: child.wait(timeout=8 if child is children[0] else 1)
            except subprocess.TimeoutExpired:
                child.terminate()
                try: child.wait(timeout=3)
                except subprocess.TimeoutExpired: child.kill(); child.wait()
        session.unlink(missing_ok=True)
        if web_log is not None: web_log.close()
        lock.close()
        job.close()
        print("Platform stopped.",flush=True)

if __name__=="__main__": main()
