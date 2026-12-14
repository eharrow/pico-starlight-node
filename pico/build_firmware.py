#!/usr/bin/env python3
"""Generate an identifiable Pico main.py without changing the source."""

import argparse
import hashlib
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parent.parent
SOURCE = Path("pico/main.py")
STARTUP = b"if __name__ == '__main__':\n"


def git(*args, check=True):
    return subprocess.run(
        ["git", *args], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=check
    )


def build(output):
    source = (ROOT / SOURCE).read_bytes()
    commit = git("rev-parse", "--verify", "HEAD").stdout.decode("ascii").strip()
    in_head = bool(git("ls-tree", "--name-only", "HEAD", "--", str(SOURCE)).stdout)
    committed = git("show", f"{commit}:{SOURCE}").stdout if in_head else None
    staged = git("diff", "--cached", "--quiet", "HEAD", "--", str(SOURCE), check=False)
    if staged.returncode not in (0, 1):
        raise subprocess.CalledProcessError(
            staged.returncode, staged.args, output=staged.stdout, stderr=staged.stderr
        )
    dirty = source != committed or staged.returncode == 1
    checksum = hashlib.sha256(source).hexdigest()
    identifier = f"commit={commit} source_dirty={'yes' if dirty else 'no'} source_sha256={checksum}"

    if source.count(STARTUP) != 1:
        raise ValueError("firmware must contain exactly one supported main entry point")
    header = f"# Firmware build: {identifier}\n".encode("ascii")
    announcement = f"    print({('Firmware build: ' + identifier)!r})\n".encode("ascii")
    generated = header + source.replace(STARTUP, STARTUP + announcement, 1)
    compile(generated, str(output), "exec")
    if output.name != "main.py":
        raise ValueError("output must be named main.py")
    with output.open("xb") as file:
        file.write(generated)
    return identifier


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new output file, named main.py")
    args = parser.parse_args()
    try:
        identifier = build(args.output)
    except (OSError, ValueError, SyntaxError, subprocess.CalledProcessError) as error:
        if isinstance(error, subprocess.CalledProcessError) and error.stderr:
            print(error.stderr.decode(errors="replace").strip(), file=sys.stderr)
        print(f"Firmware build failed: {error}", file=sys.stderr)
        return 1
    print(f"Created {args.output}\nFirmware build: {identifier}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
