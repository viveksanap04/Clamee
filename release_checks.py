"""Clamee V1 release checks: no Firebase writes, no Git changes, no deletion."""
import argparse
import hashlib
import importlib.metadata as metadata
import json
from pathlib import Path
import re
import sqlite3
from contextlib import closing
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parent
DIRECT = "numpy pandas scikit-learn matplotlib joblib tensorflow keras firebase-admin python-dotenv django ipykernel jupyter requests".split()


def cadence_result(timestamps, expected, now):
    stamps = sorted(set(int(t) for t in timestamps))[-5:]
    gaps = [(b-a)/1000 for a,b in zip(stamps, stamps[1:])]
    age = (now-stamps[-1])/1000 if stamps else None
    passed = len(gaps) == 4 and all(abs(g-expected) <= .35 for g in gaps) and 0 <= age <= 2*expected+5
    return {"expected_seconds": expected, "gaps_seconds": gaps, "age_seconds": age, "pass": passed}


def cadence(expected):
    from data_bridge import fetch_recent
    df = fetch_recent(12)
    valid = df[df["status"].eq(True) & df["timestamp"].notna() & df["temperature"].notna() & df["humidity"].notna()]
    # Check the newest rows only: avoid skipping failures and disguising gaps.
    if len(valid) != len(df):
        print("FAIL: invalid sensor reading in recent window; wait for valid readings.")
        return False
    result = cadence_result(valid["timestamp"], expected, int(time.time()*1000))
    print(json.dumps(result, indent=2))
    return result["pass"]


def fingerprint(conn):
    if conn.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise ValueError("SQLite integrity check failed")
    if not conn.execute("SELECT value FROM metadata WHERE name='source'").fetchone():
        raise ValueError("Missing archive source binding")
    count = conn.execute("SELECT COUNT(*) FROM records").fetchone()[0]
    if not count:
        raise ValueError("Empty archive")
    digest = hashlib.sha256()
    for query in ("SELECT record_id,payload,archived_utc FROM records ORDER BY record_id",
                  "SELECT name,value FROM metadata ORDER BY name"):
        for row in conn.execute(query):
            digest.update((json.dumps(row, ensure_ascii=False)+"\n").encode("utf-8"))
    return count, digest.hexdigest()


def restore(backup, destination):
    backup = Path(backup).resolve(strict=True)
    destination = Path(destination).resolve()
    if backup == destination or destination == (ROOT/"dataset/archive/sensor_history.sqlite3").resolve():
        raise ValueError("Restore must use a separate new test file")
    if not backup.is_file():
        raise ValueError("Backup must be an existing file")
    with closing(sqlite3.connect(backup.as_uri()+"?mode=ro", uri=True, timeout=30)) as source:
        source.execute("PRAGMA query_only=ON")
        original = fingerprint(source)
        # Exclusive creation: never overwrite an existing file.
        with destination.open("xb"):
            pass
        with closing(sqlite3.connect(destination)) as target:
            source.backup(target)
            result = fingerprint(target)
    if result != original:
        raise ValueError("Restored contents differ from backup")
    print(json.dumps({"status":"PASS", "records":result[0], "content_sha256":result[1],
                      "note":"Restore matches backup; not proof of complete Firebase history."},indent=2))
    return True


def inventory():
    subprocess.run([sys.executable,"-m","pip","check"],check=True)
    lines = [f"{name}=={metadata.version(name)}" for name in DIRECT]
    snapshot = subprocess.check_output([sys.executable,"-m","pip","freeze","--all"],text=True)
    # No private URLs, editable packages, file paths, or commands in release snapshot.
    pins = [x.strip() for x in snapshot.splitlines() if x.strip()]
    if not all(re.fullmatch(r"[A-Za-z0-9_.-]+==[A-Za-z0-9_.!+*-]+", x) for x in pins):
        raise ValueError("Nonstandard package reference found; inspect pip freeze privately before exporting")
    out = ROOT/"outputs"/"release"
    out.mkdir(parents=True,exist_ok=True)
    for name, content in [("requirements-v1-direct.txt","\n".join(lines)+"\n"),
                          ("environment-v1-snapshot.txt","\n".join(pins)+"\n"),
                          ("python-version.txt",sys.version+"\n")]:
        with (out/name).open("w",encoding="utf-8") as f:
            f.write(content)
    print("PASS: dependency inventory saved to outputs/release. Fresh environment validation still required.")
    return True


def private_path(name):
    p = Path(name)
    parts = [x.lower() for x in p.parts]
    base = p.name.lower()
    return (base in {".env","secrets.h","serviceaccountkey.json"} or
            (base.startswith(".env.") and base != ".env.example") or
            "secrets" in parts or "reference" in parts or
            ("archive" in parts and "dataset" in parts) or
            base.endswith((".sqlite3",".sqlite3-wal",".sqlite3-shm",".pem",".key",".p12",".pfx",".keras",".joblib",".pkl")) or
            (parts[0] in {"outputs","models","backups"} and base != ".gitkeep") or
            (parts[0]=="dataset" and base.endswith(".csv")))


def git_check():
    names = subprocess.check_output(["git","ls-files","-z"],cwd=ROOT).decode("utf-8",errors="replace").split("\0")
    issues = []
    suspicious = re.compile(rb'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|"private_key"\s*:\s*"[^"]+|"type"\s*:\s*"service_account"')
    define = re.compile(rb'^\s*#define\s+(?:WIFI_PASSWORD|DATABASE_SECRET)\s+"([^"]+)"',re.M)
    # Inspect the index, not only the working tree.
    for name in filter(None,names):
        if private_path(name):
            issues.append((name,"private/generated path"))
            continue
        if Path(name).suffix.lower() not in {".py",".ino",".h",".env",".json",".ipynb",".md",".txt",".yml",".yaml",".js",".html"}:
            continue
        data = subprocess.check_output(["git","show",":"+name],cwd=ROOT)
        if suspicious.search(data) or any(x.strip().upper() not in {b"YOUR_WIFI_PASSWORD",b"YOUR_DATABASE_SECRET",b"REPLACE_ME",b"YOUR_NEW_WIFI_PASSWORD",b"YOUR_NEW_DATABASE_SECRET",b"YOUR_WIFI_PASS",b"YOUR_FIREBASE_SECRET"} and not re.fullmatch(rb'(?:YOUR_|NEW_|REPLACE_|ENTER_)[A-Z0-9_]+',x.strip().upper()) for x in define.findall(data)):
            issues.append((name,"possible credential; inspect privately"))
    for name,reason in issues:
        print(f"CHECK: {name} | {reason}")
    print("FAIL: review paths above" if issues else "PASS: basic index scan; not a full secret/history scan")
    return not issues


def main():
    p=argparse.ArgumentParser(description=__doc__)
    s=p.add_subparsers(dest="mode",required=True)
    c=s.add_parser("cadence"); c.add_argument("--interval",type=int,choices=(2,4,8),required=True)
    r=s.add_parser("restore"); r.add_argument("--backup",required=True); r.add_argument("--destination",required=True)
    s.add_parser("inventory"); s.add_parser("git-check")
    a=p.parse_args()
    try:
        ok={"cadence":lambda:cadence(a.interval),"restore":lambda:restore(a.backup,a.destination),
            "inventory":inventory,"git-check":git_check}[a.mode]()
    except Exception as e:
        print("FAILED:",type(e).__name__,"— inspect paths/configuration privately.")
        return 1
    return 0 if ok else 1


if __name__=="__main__":
    raise SystemExit(main())
