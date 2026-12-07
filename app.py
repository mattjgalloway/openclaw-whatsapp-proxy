"""Single-container lifecycle and operator commands; never exposes a shell over HTTP."""
import os
from pathlib import Path
import secrets
import signal
import subprocess
import sys
import time
from statuslog import emit

DATA = Path('/data')

def initialize(root=DATA):
    os.umask(0o077)
    for path in (root, root/'session', root/'state'):
        path.mkdir(parents=True, exist_ok=True)
        path.chmod(0o700)
        if os.geteuid() == 0:
            os.chown(path,10001,10001)
    for name in ('api_token','webhook_key'):
        path = root/name
        if not path.exists():
            with path.open('x') as stream:
                stream.write(secrets.token_hex(32)+'\n')
        path.chmod(0o600)
        if os.geteuid() == 0:
            os.chown(path,10001,10001)
    if os.geteuid() == 0:
        os.setgroups([])
        os.setgid(10001)
        os.setuid(10001)


def stop(child):
    if child and child.poll() is None:
        os.killpg(child.pid, signal.SIGTERM)
        try:
            child.wait(timeout=10)
        except subprocess.TimeoutExpired:
            os.killpg(child.pid,signal.SIGKILL)
            child.wait()


def serve():
    emit("service_start")
    children = []
    quitting = False
    def shutdown(*_):
        nonlocal quitting
        quitting = True
    signal.signal(signal.SIGTERM,shutdown)
    signal.signal(signal.SIGINT,shutdown)
    def start(script, quiet=False):
        child = subprocess.Popen([sys.executable,'/app/'+script],start_new_session=True,
                                 stdout=subprocess.DEVNULL if quiet else None,
                                 stderr=subprocess.DEVNULL if quiet else None)
        emit("process_start", component={"service.py":"api","bridge.py":"bridge","sync.py":"sync"}[script])
        children.append(child)
        return child
    api = start('service.py')
    bridge = start('bridge.py') if os.environ.get('OPENCLAW_HOOK_URL') else None
    if bridge is None:
        emit('push_disabled')
    sync, retry = None, 0
    try:
        while not quitting:
            if api.poll() is not None or (bridge and bridge.poll() is not None):
                for component, child in (("api",api),("bridge",bridge)):
                    if child and child.poll() is not None:
                        emit("process_exit",component=component,exit_code=child.returncode)
                raise RuntimeError('API/bridge stopped; container must restart')
            if sync and sync.poll() is not None:
                emit("process_exit",component="sync",exit_code=sync.returncode)
                children.remove(sync)
                sync = None
                retry = time.monotonic()+10
            if sync is None and (DATA/'session/session.db').exists() and time.monotonic() >= retry:
                sync = start('sync.py',quiet=True)
            time.sleep(0.25)
    finally:
        emit("service_stop")
        for child in reversed(children):
            stop(child)


def main():
    initialize()
    command = sys.argv[1] if len(sys.argv)>1 else 'serve'
    if command == 'serve':
        serve()
    elif command == 'pair':
        os.execv('/usr/local/bin/wacli',['wacli','--store','/data/session','auth',*sys.argv[2:]])
    elif command == 'chats':
        os.execv('/usr/local/bin/wacli',['wacli','--store','/data/session','--read-only','--json','chats','list'])
    elif command == 'token':
        print((DATA/'api_token').read_text().strip())
    elif command == 'smoke':
        os.execv(sys.executable,[sys.executable,'/app/smoke.py'])
    elif command == 'check':
        os.execv(sys.executable,[sys.executable,'/app/check.py','http://127.0.0.1:8080'])
    else:
        raise SystemExit('Use: serve | pair [auth flags] | chats | token | smoke | check')

if __name__ == '__main__':
    main()
