"""Resume the frozen field disclosure matrix with independent case workers."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import fcntl
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time


def command(pid):
    result = subprocess.run(['ps', '-p', str(pid), '-o', 'state=,command='],
                            capture_output=True, text=True)
    return result.stdout.strip()


def completed(path):
    return any(json.loads(p.read_text())['status'] == 'completed'
               for p in path.glob('*/*.result.json'))


def wait_for_existing(pid, path):
    while str(path) in command(pid) and not completed(path):
        time.sleep(5)


def migrate(root, script):
    pid = int((root / 'queue.pid').read_text())
    cmd = command(pid)
    if not cmd.endswith(f'{script} {root}'):
        raise ValueError('Old queue PID does not match the expected coordinator')
    os.kill(pid, signal.SIGSTOP)
    try:
        children = subprocess.run(['pgrep', '-P', str(pid)], capture_output=True, text=True)
        existing = {}
        for n in children.stdout.split():
            cmd = command(int(n))
            if f'{script} ' in cmd and ' --cell ' in cmd:
                folder = Path(cmd.split(f'{script} ', 1)[1].split(' --cell ', 1)[0])
                if folder.is_relative_to(root):
                    existing[str(folder.parent)] = int(n)
        (root / 'adopted.json').write_text(json.dumps(existing, indent=2))
        os.kill(pid, signal.SIGTERM)  # Only retire the coordinator, keep its children.
    finally:
        os.kill(pid, signal.SIGCONT)
    return existing


def run_cell(root, script, env, existing, cell):
    repeat, case, arm = cell
    base = root / f'r{repeat}' / case / arm
    if str(base) in existing:
        wait_for_existing(existing[str(base)], base)
    if completed(base):
        return True
    for attempt in (1, 2, 3):
        directory = base / f'attempt-{attempt}'
        try:
            directory.mkdir(parents=True)
        except FileExistsError:
            continue
        with (directory / 'run.log').open('w') as log:
            proc = subprocess.Popen([sys.executable, str(script), str(directory), '--cell', case, arm],
                                    env=env, stdout=log, stderr=subprocess.STDOUT)
            (directory / 'worker.pid').write_text(str(proc.pid))
            proc.wait()
        if completed(base):
            return True
    return False


def main():
    p = argparse.ArgumentParser()
    p.add_argument('root', type=Path)
    p.add_argument('--workers', type=int, required=True)
    p.add_argument('--environment', required=True)
    p.add_argument('--takeover', action='store_true')
    args = p.parse_args()
    root = args.root.resolve()
    script = root / 'source/scripts/field_cross.py'
    with (root / 'queue.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        existing = migrate(root, script) if args.takeover else json.loads((root / 'adopted.json').read_text())
        for file in root.glob('r*/*/*/attempt-*/worker.pid'):
            existing[str(file.parent.parent)] = int(file.read_text())
        (root / 'queue.pid').write_text(str(os.getpid()))
        env = dict(os.environ, MCP_EXPERIMENT_ENV=args.environment)
        cells = json.loads((root / 'matrix.json').read_text())
        cells.sort(key=lambda cell: (cell[0], cell[2] not in {'projected', 'all_full'}))
        active = [cell for cell in cells if str(root / f'r{cell[0]}' / cell[1] / cell[2]) in existing]
        pending = [cell for cell in cells if cell not in active]
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures = {pool.submit(run_cell, root, script, env, existing, c): c for c in active + pending}
            for future in as_completed(futures):
                print(datetime.now().isoformat(timespec='seconds'), futures[future], future.result(), flush=True)


if __name__ == '__main__':
    main()
