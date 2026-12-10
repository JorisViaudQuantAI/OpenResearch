import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import time
import uuid


REQUIRED_VERSION = "2.2.5"
ARTIFACT = "orx-probe.json"
MARKER = "ORX_KAGGLE_PROBE"


def write_json(path, data):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def source(nonce):
    return f'''import json
from pathlib import Path

x = list(range(-10, 11))
y = [3 * value - 2 for value in x]
x_mean = sum(x) / len(x)
y_mean = sum(y) / len(y)
slope = sum((a - x_mean) * (b - y_mean) for a, b in zip(x, y)) / sum((a - x_mean) ** 2 for a in x)
intercept = y_mean - slope * x_mean
mse = sum((slope * a + intercept - b) ** 2 for a, b in zip(x, y)) / len(x)
result = {{"run_id": {nonce!r}, "slope": slope, "intercept": intercept, "mse": mse}}
print({MARKER!r}, json.dumps(result), flush=True)
Path({ARTIFACT!r}).write_text(json.dumps(result), encoding="utf-8")
'''


def metadata(state):
    return {
        "id": state["ref"], "title": state["ref"].split("/", 1)[1],
        "code_file": "train.py", "language": "python", "kernel_type": "script",
        "is_private": True, "enable_gpu": False, "enable_tpu": False,
        "enable_internet": False, "dataset_sources": [], "competition_sources": [],
        "kernel_sources": [], "model_sources": [],
    }


def prepare(folder, owner):
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", owner):
        raise ValueError("Enter your Kaggle username slug in lowercase")
    folder.mkdir(mode=0o700, parents=False, exist_ok=False)
    nonce = uuid.uuid4().hex
    state = {"run_id": nonce, "ref": f"{owner}/orx-probe-{nonce[:16]}"}
    script = source(nonce)
    state["source_sha256"] = hashlib.sha256(script.encode()).hexdigest()
    (folder / "train.py").write_text(script, encoding="utf-8")
    write_json(folder / "kernel-metadata.json", metadata(state))
    write_json(folder / "state.json", state)
    print(f"Prepared private CPU experiment {state['ref']}; nothing uploaded")


def connect():
    from importlib.metadata import version
    if version("kaggle") != REQUIRED_VERSION:
        raise RuntimeError(f"Install kaggle=={REQUIRED_VERSION} in a virtual environment")
    from kaggle.api.kaggle_api_extended import KaggleApi
    api = KaggleApi()
    api.authenticate()
    return api


def load(folder):
    state = read_json(folder / "state.json")
    if not re.fullmatch(r"[0-9a-f]{32}", state["run_id"]):
        raise ValueError("Invalid run ID")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*/orx-probe-" + state["run_id"][:16], state["ref"]):
        raise ValueError("Invalid probe reference")
    return state


def submit(folder):
    state = load(folder)
    if read_json(folder / "kernel-metadata.json") != metadata(state):
        raise ValueError("Metadata changed; refusing to upload")
    script = source(state["run_id"])
    if (folder / "train.py").read_text(encoding="utf-8") != script or hashlib.sha256(script.encode()).hexdigest() != state["source_sha256"]:
        raise ValueError("Source changed; refusing to upload")
    if "version" in state or (folder / "submission-attempted").exists():
        raise RuntimeError("Submission already attempted; inspect the notebook and use collect, not submit")
    api = connect()
    (folder / "submission-attempted").touch(exist_ok=False)
    print(f"Submitting one private CPU job: https://www.kaggle.com/code/{state['ref']}", flush=True)
    result = api.kernels_push(str(folder), timeout="600")
    if result is None or result.error or not isinstance(result.versionNumber, int) or result.versionNumber < 1:
        raise RuntimeError("Kaggle did not confirm a version; inspect the notebook before recovering")
    state["version"] = result.versionNumber
    write_json(folder / "state.json", state)
    print(f"Confirmed notebook version: {state['ref']}/{state['version']}")


def verify_result(state, artifact, log):
    expected = {"run_id": state["run_id"], "slope": 3.0, "intercept": -2.0, "mse": 0.0}
    if artifact != expected or not any(line.startswith(MARKER + " ") and json.loads(line[len(MARKER) + 1:]) == expected for line in log.splitlines() if line.startswith(MARKER + " ")):
        raise RuntimeError("The result or log does not match this experiment")


def collect(folder, recover_version, wait_seconds):
    state = load(folder)
    if recover_version is not None:
        if not (folder / "submission-attempted").exists() or recover_version < 1 or state.get("version", recover_version) != recover_version:
            raise ValueError("Recovery requires an attempted submission and the confirmed version of that notebook")
        state["version"] = recover_version
        write_json(folder / "state.json", state)
    if not isinstance(state.get("version"), int) or state["version"] < 1:
        raise RuntimeError("No confirmed notebook version; inspect the notebook, then use --recover-version if needed")
    ref = f"{state['ref']}/{state['version']}"
    api = connect()
    deadline = time.monotonic() + wait_seconds
    while True:
        response = api.kernels_status(ref)
        status = getattr(response.status, "name", str(response.status)).upper().rsplit(".", 1)[-1]
        print(f"{ref}: {status}", flush=True)
        if status in {"COMPLETE", "COMPLETED"}:
            break
        if status not in {"QUEUED", "RUNNING", "INITIALIZING", "PENDING"}:
            raise RuntimeError(f"Run is not confirmed complete ({status}); inspect https://www.kaggle.com/code/{state['ref']}")
        if time.monotonic() >= deadline:
            raise RuntimeError("Local polling limit reached; the remote run was not cancelled. Use collect again")
        time.sleep(min(15, max(0, deadline - time.monotonic())))
    output = folder / "output"
    api.kernels_output(ref, str(output), file_pattern=r"^orx-probe\.json$", force=True)
    artifact = read_json(output / ARTIFACT)
    log = api.kernels_logs(ref)
    verify_result(state, artifact, log)
    (folder / "verified.log").write_text(log, encoding="utf-8")
    print(f"Verified exact version, artifact and log: {ref}")


def main():
    parser = argparse.ArgumentParser(description="Explicit, private Kaggle CPU lifecycle probe; no deletion or automatic resubmission")
    sub = parser.add_subparsers(dest="action", required=True)
    prep = sub.add_parser("prepare")
    prep.add_argument("--owner", required=True)
    prep.add_argument("--directory", type=Path, required=True)
    launch = sub.add_parser("submit")
    launch.add_argument("--directory", type=Path, required=True)
    read = sub.add_parser("collect")
    read.add_argument("--directory", type=Path, required=True)
    read.add_argument("--recover-version", type=int)
    read.add_argument("--wait-seconds", type=int, default=900, choices=range(1, 1801), metavar="1..1800")
    args = parser.parse_args()
    try:
        if args.action == "prepare":
            prepare(args.directory, args.owner)
        elif args.action == "submit":
            submit(args.directory)
        else:
            collect(args.directory, args.recover_version, args.wait_seconds)
    except (ValueError, RuntimeError) as error:
        print(str(error), file=sys.stderr)
        return 1
    except Exception as error:
        status = getattr(getattr(error, "response", None), "status_code", None)
        print(f"Probe failed ({type(error).__name__}, HTTP status {status}); inspect the notebook or local configuration. No automatic resubmission.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
