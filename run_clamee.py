"""Start Clamee locally with safe defaults and supervised child processes."""
import argparse
from contextlib import contextmanager
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parent
LOGS = ROOT / 'outputs' / 'launcher_logs'


def services(args):
    forecast = ['run_cached_worker.py', 'adaptive_forecasting', '--poll', '5']
    if args.compare_lstm:
        forecast.append('--compare-lstm')
    controller = ['run_cached_worker.py', 'sampling_controller', '--loop']
    if args.apply_sampling:
        controller.append('--apply')
    result = {'ingestion': ['firebase_ingestion.py', '--poll', '5'],
              'forecasting': forecast, 'controller': controller,
              'dashboard': ['weather_station_gui/manage.py', 'runserver', f'127.0.0.1:{args.port}', '--settings=enhanced_settings', '--noreload'],
              'archiver': ['data_archiver.py', '--loop', '--poll', '60', '--max-batches', '20'],
              'retraining': ['auto_retrain.py', '--loop', '--poll', '3600']}
    if args.no_archive:
        result.pop('archiver')
    if args.no_retrain:
        result.pop('retraining')
    return result


@contextmanager
def launcher_lock():
    LOGS.mkdir(parents=True, exist_ok=True)
    with (LOGS / 'launcher.lock').open('a+b') as file:
        file.seek(0, 2)
        if file.tell() == 0:
            file.write(b'0'); file.flush()
        file.seek(0)
        if os.name == 'nt':
            import msvcrt
            try:
                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise RuntimeError('Another Clamee launcher is running') from exc
        else:
            import fcntl
            try:
                fcntl.flock(file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise RuntimeError('Another Clamee launcher is running') from exc
        yield  # closing the file releases the OS lock


def start(name, command):
    with (LOGS / f'{name}.log').open('a', encoding='utf-8') as log:
        log.write(f'\n--- Starting {name} {time.strftime("%Y-%m-%d %H:%M:%S")} ---\n'); log.flush()
        env = os.environ.copy()
        env['FIREBASE_WRITE_FORECASTS'] = 'false'
        env['PYTHONUNBUFFERED'] = '1'
        options = {'creationflags': subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == 'nt' else {'start_new_session': True}
        return subprocess.Popen([sys.executable, '-u', *command], cwd=ROOT, env=env,
                                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, **options)


def stop_all(processes):
    for proc in processes.values():
        if proc.poll() is None:
            try:
                if os.name == 'nt':
                    proc.send_signal(signal.CTRL_BREAK_EVENT)
                else:
                    os.killpg(proc.pid, signal.SIGTERM)
            except OSError:
                proc.terminate()
    deadline = time.monotonic() + 8
    for proc in processes.values():
        try:
            proc.wait(timeout=max(0, deadline-time.monotonic()))
        except subprocess.TimeoutExpired:
            proc.kill(); proc.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply-sampling', action='store_true', help='Enable controller writes after hardware testing')
    parser.add_argument('--compare-lstm', action='store_true', help='Load LSTMs for live comparison')
    parser.add_argument('--no-archive', action='store_true')
    parser.add_argument('--no-retrain', action='store_true')
    parser.add_argument('--port', type=int, default=8000)
    parser.add_argument('--dry-run', action='store_true', help='Print commands without running anything')
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error('Invalid port')
    commands = services(args)
    if args.dry_run:
        for name, cmd in commands.items():
            print(name, ':', sys.executable, *cmd)
        return 0
    required = [ROOT / cmd[0] for cmd in commands.values()]
    required += [ROOT / p for p in ['adaptive_forecasting.py', 'sampling_controller.py', 'data_bridge.py', 'outputs/sampling_policy.json', 'outputs/model_selection/selection_policy.json', 'weather_station_gui/enhanced_settings.py', '.env']]
    missing = [str(p.relative_to(ROOT)) for p in required if not p.is_file()]
    if missing:
        parser.error('Missing required files: ' + ', '.join(missing))
    from dotenv import load_dotenv
    load_dotenv(ROOT / '.env')
    if args.apply_sampling and os.getenv('FIREBASE_ENABLE_SAMPLING_CONTROL', '').lower() != 'true':
        parser.error('Set FIREBASE_ENABLE_SAMPLING_CONTROL=true first')
    processes = {}
    try:
        with launcher_lock():
            try:
                for name, command in commands.items():
                    processes[name] = start(name, command)
                    print(f'Started {name} (PID {processes[name].pid})', flush=True)
                print(f'Dashboard: http://127.0.0.1:{args.port}/adaptive/\nLogs: {LOGS}\nCtrl+C to stop. History deletion disabled.', flush=True)
                retry = {}
                failures = {name: 0 for name in commands}
                while True:
                    for name, proc in list(processes.items()):
                        if proc.poll() is not None:
                            if name not in retry:
                                failures[name] += 1
                                retry[name] = time.monotonic() + min(300, 15 * 2**min(failures[name]-1, 5))
                                print(f'{name} exited ({proc.returncode}); inspect {name}.log; restart scheduled.', flush=True)
                            if time.monotonic() >= retry[name]:
                                processes[name] = start(name, commands[name]); retry.pop(name)
                    time.sleep(1)
            finally:
                stop_all(processes)
    except KeyboardInterrupt:
        print('Clamee stopped. Any active sampling command expires automatically.')
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr); return 1
    return 0

if __name__ == '__main__':
    raise SystemExit(main())
