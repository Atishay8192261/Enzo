"""What installing Enzo's packages downloads on each supported computer, held under a limit.

Reads server/uv.lock, so it needs no install and says so on the pull request that adds the weight.
It also stops a package that has no ready-made file for one of the computers: install.sh builds
nothing itself, so such a package would break the install there (it did on Intel Macs in 0.4.1).

A change that needs more: raise the limit here, and say in the pull request what it buys.
Usage (from server/): uv run python ../.github/release/check_sizes.py
"""

import subprocess
import sys
import tomllib
from itertools import chain
from pathlib import Path

from packaging.requirements import Requirement
from packaging.tags import Tag, compatible_tags, cpython_tags, mac_platforms
from packaging.utils import parse_wheel_filename

#: Megabytes (1,000,000 bytes) for each computer: what it was on 2026-12-22, and about 2% more.
LIMITS = {"macOS 14, Apple silicon": 166, "Linux x64": 212, "Linux arm64": 203}


def glibc(machine: str) -> list[str]:
    """The Linux files that run on glibc 2.28, newest first, with the names older ones go by."""
    return [
        *(f"manylinux_2_{n}_{machine}" for n in range(28, 4, -1)),
        *(f"{name}_{machine}" for name in ("manylinux2014", "manylinux2010", "manylinux1")),
    ]


#: The oldest systems install.sh takes: macOS 14, and glibc 2.28 on Linux.
SYSTEMS = {
    "macOS 14, Apple silicon": ("darwin", "arm64", list(mac_platforms((14, 0), "arm64"))),
    "Linux x64": ("linux", "x86_64", glibc("x86_64")),
    "Linux arm64": ("linux", "aarch64", glibc("aarch64")),
}
SERVER = Path(__file__).resolve().parents[2] / "server"


def packages(system: str, machine: str) -> list[tuple[str, str]]:
    """The name and version of everything installed there."""
    argv = ["uv", "export", "--frozen", "--no-dev", "--no-emit-project", "--no-hashes"]
    argv += ["--no-header", "--no-annotate"]
    done = subprocess.run(argv, cwd=SERVER, capture_output=True, text=True, check=True)
    here = {"sys_platform": system, "platform_machine": machine, "python_full_version": "3.13.0"}
    here |= {"python_version": "3.13", "platform_python_implementation": "CPython"}
    here |= {"implementation_name": "cpython", "os_name": "posix"}
    here |= {"platform_system": "Darwin" if system == "darwin" else "Linux"}
    found = [Requirement(line) for line in done.stdout.splitlines() if line.strip()]
    return [
        (r.name, str(r.specifier).removeprefix("=="))
        for r in found
        if r.marker is None or r.marker.evaluate(here)
    ]


def main() -> None:
    lock = tomllib.loads((SERVER / "uv.lock").read_text(encoding="utf-8"))
    files = {(p["name"], p["version"]): p.get("wheels", []) for p in lock["package"]}
    problems = []
    for computer, (system, machine, platforms) in SYSTEMS.items():
        tags = chain(
            cpython_tags((3, 13), platforms=platforms),
            compatible_tags((3, 13), "cp313", platforms),
        )
        rank: dict[Tag, int] = {tag: n for n, tag in enumerate(tags)}
        sizes = []
        for name, version in packages(system, machine):
            fits = [
                (min(rank[tag] for tag in found if tag in rank), wheel["size"])
                for wheel in files[name, version]
                if (found := parse_wheel_filename(wheel["url"].rsplit("/", 1)[1])[3]) & rank.keys()
            ]
            if fits:
                sizes.append((min(fits)[1], name))
            else:
                problems.append(f"{name} {version} has no ready-made file for {computer}")
        total, limit = sum(size for size, _ in sizes) / 1e6, LIMITS[computer]
        top = ", ".join(f"{name} {size / 1e6:.1f}" for size, name in sorted(sizes)[:-9:-1])
        print(f"{computer}: {len(sizes)} packages, {total:.1f} MB (limit {limit})\n  {top}")
        if total > limit:
            problems.append(f"{computer}: {total:.1f} MB is over the limit of {limit} MB")
    if problems:
        sys.exit("\n".join(["", *problems, "See .github/release/check_sizes.py."]))


if __name__ == "__main__":
    main()
