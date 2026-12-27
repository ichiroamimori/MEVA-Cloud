"""Download only the official G1 directory; never overwrite existing files.

Run from the repository: .venv/Scripts/python.exe -B docs/robot_integration/download_g1.py
"""
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path, PurePosixPath
import hashlib
import json
import time
import urllib.request

REPOSITORY = "unitreerobotics/unitree_ros"
COMMIT = "42af0795621533717003885bdcbe1c88266a1ce4"
PREFIX = "robots/g1_description/"
ROOT = Path(__file__).resolve().parents[2]
DESTINATION = ROOT / "G1"


def fetch(url):
    for attempt in range(3):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "MEVA-G1-download"})
            with urllib.request.urlopen(request, timeout=60) as response:
                return response.read()
        except OSError:
            if attempt == 2:
                raise
            time.sleep(1 + attempt)


def blob_hash(data):
    return hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()


def target(entry):
    relative = PurePosixPath(entry["path"][len(PREFIX):])
    if relative.is_absolute() or ".." in relative.parts or entry["mode"] not in {"100644", "100755"}:
        raise ValueError(f"Unsupported path/mode: {entry['path']}")
    path = DESTINATION.joinpath(*relative.parts)
    if DESTINATION.resolve() not in path.resolve().parents:
        raise ValueError(f"Path escapes destination: {path}")
    return path


def download(entry):
    path = target(entry)
    if path.exists():
        data = path.read_bytes()
        if blob_hash(data) != entry["sha"]:
            raise ValueError(f"Existing file differs; not overwritten: {path}")
        status = "already_verified"
    else:
        data = fetch(f"https://raw.githubusercontent.com/{REPOSITORY}/{COMMIT}/{entry['path']}")
        if len(data) != entry["size"] or blob_hash(data) != entry["sha"]:
            raise ValueError(f"Downloaded content mismatch: {path}")
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(data)
        status = "downloaded"
    return {"path": path.relative_to(DESTINATION).as_posix(), "bytes": len(data),
            "git_blob_sha1": entry["sha"], "sha256": hashlib.sha256(data).hexdigest(), "status": status}


def main():
    tree = json.loads(fetch(f"https://api.github.com/repos/{REPOSITORY}/git/trees/{COMMIT}?recursive=1"))
    if tree.get("truncated"):
        raise ValueError("GitHub returned an incomplete file list")
    entries = [e for e in tree["tree"] if e["type"] == "blob" and e["path"].startswith(PREFIX)]
    if not entries:
        raise ValueError("G1 directory not found")
    # Preflight existing files before creating anything.
    for entry in entries:
        path = target(entry)
        if path.exists() and blob_hash(path.read_bytes()) != entry["sha"]:
            raise ValueError(f"Existing file differs; not overwritten: {path}")
    print(f"G1: {len(entries)} files, {sum(e['size'] for e in entries):,} bytes", flush=True)
    results = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        for future in as_completed([pool.submit(download, e) for e in entries]):
            results.append(future.result())
            if len(results) % 25 == 0:
                print(f"Verified {len(results)}/{len(entries)}", flush=True)
    for item in results:
        if hashlib.sha256((DESTINATION / item["path"]).read_bytes()).hexdigest() != item["sha256"]:
            raise ValueError(f"Saved content mismatch: {item['path']}")
    receipt = {"repository": REPOSITORY, "commit": COMMIT, "prefix": PREFIX,
               "destination": str(DESTINATION), "files": sorted(results, key=lambda x: x["path"])}
    receipt_path = Path(__file__).with_name(f"G1_download_receipt_{time.time_ns()}.json")
    with receipt_path.open("x", encoding="utf-8") as stream:
        json.dump(receipt, stream, ensure_ascii=False, indent=2)
    print(f"Complete: {len(results)} verified files. Receipt: {receipt_path}", flush=True)


if __name__ == "__main__":
    main()
