"""Transfer bounded Java source in memory, then join javac locations to the review anchors."""
from base64 import b64encode
from collections import defaultdict
import json
from pathlib import Path
import subprocess
import sys


def analyze(data, java):
    paths = list(data["files"])
    anchors = defaultdict(list)
    for r in data["ranges"]:
        anchors[r["file"]].append(r)
    # Filenames and source can contain tabs and newlines. The Java side only sees basenames.
    payload = b"".join(b64encode(Path(p).name.encode()) + b"\t" +
                       b64encode(data["files"][p].encode()) + b"\n" for p in paths)
    helper = Path(__file__).with_name("JavaCalls.java")
    raw = subprocess.check_output([java, "-Xmx384m", "-Dfile.encoding=UTF-8", "--source", "17", str(helper)],
                                  input=payload, timeout=75)
    invalid, *entries = raw.decode().splitlines()
    calls = []
    for entry in entries:
        source, line, start, end, caller, target, first, last, callee = entry.split("\t")
        line, start, end, first, last = map(int, (line, start, end, first, last))
        if not (0 < start <= line <= end and 0 < first <= last):
            continue
        ids = {r["change"] for r in anchors[paths[int(target)]] if r["start"] <= last and r["end"] >= first}
        for key in sorted(ids):
            calls.append(dict(file=paths[int(source)], line=line, start=start, end=end, caller=caller,
                              callee=callee, change=key, confidence="inferred"))
    return dict(invalid=int(invalid), calls=calls)


if __name__ == "__main__":
    json.dump(analyze(json.load(sys.stdin), sys.argv[1]), sys.stdout)
