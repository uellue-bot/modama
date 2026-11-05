"""Run the patch tests for several Nextcloud versions and variants and print one table.

    python -m nctest.matrix --versions 23.0.3,35.0.2 --variants stock,patched,parts --jobs 4

Variants: stock, patched, and "parts", which stands for one run per patch part with
only that part applied and only that part's tests. Every job gets a slot of its own,
so the jobs run side by side. Anything after `--` goes to pytest.

The cells of the table are the observed outcome of a test (pass or fail). A mark
shows where the result differs from the expectation: "!" is a REGRESSION (expected
to pass, failed), "?" is NOT REPRODUCED (expected to fail, passed: the patch part may
not be needed here) and "+" is a test without an expectation yet, "E" a harness error (an exception that is not a failed assertion in a test that was expected to fail: not a reproduction). "skip" is a test that
could not tell: it checks that the situation it is about came about (for example that
the back-end was asked something) and skips if not.
"""

import argparse
import json
import queue
import subprocess
import sys
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .variants import all_parts

TESTS_DIR = Path(__file__).resolve().parents[1]
MARK = {
    "ok": "",
    "REGRESSION": "!",
    "NOT REPRODUCED": "?",
    "NEW": "+",
    "n/a": "",
    "HARNESS ERROR": "E",
}


def parts_with_tests(version):
    """The patch parts of this version that have tests (an expectations file)."""
    names = {
        tomllib.loads(p.read_text())["part"]
        for p in (TESTS_DIR / "expectations").glob("*.toml")
    }
    stems = {p.split("-", 1)[-1] for p in all_parts(version)}
    return sorted(names & stems)


def make_jobs(versions, variants):
    jobs = []
    for version in versions:
        for variant in variants:
            if variant == "parts":
                jobs += [
                    (version, f"parts:{part}", part)
                    for part in parts_with_tests(version)
                ]
            else:
                jobs.append((version, variant, None))
    return jobs


def run_job(job, slot, out, extra):
    version, variant, only = job
    name = f"{version}-{variant.replace(':', '-')}"
    report = out / f"{name}.json"
    report.unlink(missing_ok=True)
    cmd = [
        sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
        "--nc-version", version, "--variant", variant, "--slot", str(slot),
        "--nctest-report", str(report),
    ]  # fmt: skip
    if only:
        cmd += ["--only-part", only]
    cmd += extra
    started = time.time()
    with open(out / f"{name}.log", "w") as log:
        try:
            code = subprocess.run(
                cmd, cwd=TESTS_DIR, stdout=log, stderr=subprocess.STDOUT, timeout=3600
            ).returncode
        except subprocess.TimeoutExpired:
            code = -1
    results = json.loads(report.read_text())["results"] if report.exists() else []
    return {
        "job": job,
        "name": name,
        "code": code,
        "seconds": round(time.time() - started),
        "results": results,
    }


def table(finished):
    columns = [
        f"{f['job'][0]} {f['job'][1].replace('parts:', 'only:')}" for f in finished
    ]
    rows = {}
    for col, f in enumerate(finished):
        for r in f["results"]:
            key = (r["part"], r["test"].split("::", 1)[-1])
            rows.setdefault(key, {})[col] = r["observed"] + MARK.get(r["verdict"], "")
    lines = []
    width = max([len(t) for _, t in rows] + [10])
    header = f"{'part':<16} {'test':<{width}}  " + "  ".join(
        f"{c:<14}" for c in columns
    )
    lines.append(header)
    for (part, test), cells in sorted(rows.items()):
        lines.append(
            f"{part:<16} {test:<{width}}  "
            + "  ".join(f"{cells.get(i, '-'):<14}" for i in range(len(columns)))
        )
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--versions", default="23.0.3")
    parser.add_argument("--variants", default="stock,patched,parts")
    parser.add_argument("--jobs", type=int, default=4, help="runs at the same time")
    parser.add_argument("--slot-base", type=int, default=20, help="first slot to use")
    parser.add_argument(
        "--out", default="matrix-out", help="folder for logs and reports"
    )
    args, extra = parser.parse_known_args(argv)
    extra = [a for a in extra if a != "--"]
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    jobs = make_jobs(args.versions.split(","), args.variants.split(","))
    slots = queue.Queue()
    for i in range(args.jobs):
        slots.put(args.slot_base + i)

    def work(job):
        slot = slots.get()
        try:
            print(f"start {job[0]} {job[1]} (slot {slot})", flush=True)
            result = run_job(job, slot, out, extra)
            print(
                f"done  {job[0]} {job[1]}: exit {result['code']}, {result['seconds']} s",
                flush=True,
            )
            return result
        finally:
            slots.put(slot)

    with ThreadPoolExecutor(args.jobs) as pool:
        finished = list(pool.map(work, jobs))
    text = table(finished)
    (out / "matrix.txt").write_text(text + "\n")
    lines = []
    for f in finished:
        for r in f["results"]:
            if r["observed"] == "fail":
                lines.append(
                    f"{f['name']}  {r['test'].split('::', 1)[-1]}\n    {r.get('message', '')}"
                )
    (out / "failures.txt").write_text("\n".join(lines) + "\n")
    (out / "matrix.json").write_text(json.dumps(finished, indent=2))
    print("\n" + text)
    bad = [
        r
        for f in finished
        for r in f["results"]
        if r["verdict"] in ("REGRESSION", "HARNESS ERROR")
    ]
    broken = [f["name"] for f in finished if not f["results"]]
    if broken:
        print(
            f"\nno results (harness or image problem, see the logs in {out}): {broken}"
        )
    return 1 if bad or broken else 0


if __name__ == "__main__":
    sys.exit(main())
