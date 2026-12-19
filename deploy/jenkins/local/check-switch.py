"""Check release identity, HTML references and retained assets across a switch."""
import os
import subprocess
import sys
import threading
import time
from collections import Counter
from urllib.request import urlopen

base = "http://127.0.0.1:18081"
previous, target = sys.argv[1:]
assets = ("index.css", "j-index.js")


def asset_path(release, asset):
    return f"/static/releases/{release}/posts/{asset}"


def check_assets(release):
    for asset in assets:
        with urlopen(base + asset_path(release, asset), timeout=4) as response:
            assert f"/* rehearsal {release} */".encode() in response.read(), (release, asset)


def sample():
    with urlopen(base + "/__release_probe__/", timeout=4) as response:
        release = response.headers["X-Agro-Core-Release"]
        body = response.read().decode()
    assert release in (previous, target), release
    for asset in assets:
        assert asset_path(release, asset) in body, (release, asset)
    check_assets(release)
    return release


assert sample() == previous
check_assets(target)
counts = Counter()
errors = []
stop = threading.Event()


def traffic():
    while not stop.is_set():
        try:
            counts[sample()] += 1
        except Exception as exc:
            errors.append(repr(exc))
        stop.wait(0.1)


thread = threading.Thread(target=traffic)
thread.start()
try:
    time.sleep(1)
    subprocess.run(
        ["bash", "deploy/jenkins/pipeline.sh", "switch"],
        env={**os.environ, "RELEASE": target},
        check=True,
    )
    time.sleep(1)
finally:
    stop.set()
    thread.join()

assert sample() == target
check_assets(previous)
assert not errors, errors
assert counts[previous] and counts[target], counts
print(f"HTTP 200 with matching HTML/CSS/JS: {dict(counts)}. Both asset sets retained.")
