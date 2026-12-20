"""Opt-in adapter for existing service modules; no replacement of their files."""
import importlib
import sys
from src.live_cache import read_recent


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ('adaptive_forecasting', 'sampling_controller'):
        raise SystemExit('Specify adaptive_forecasting or sampling_controller')
    name = sys.argv.pop(1)
    worker = importlib.import_module(name)
    # Both supplied modules import fetch_recent into their module namespace.
    # Keep their selection, freshness checks and explicit write guard unchanged.
    if not callable(getattr(worker, 'fetch_recent', None)):
        raise RuntimeError('Worker does not expose the expected fetch_recent function')
    worker.fetch_recent = read_recent
    worker.main()

if __name__ == '__main__':
    main()
