"""Initialize pinned reference submodules without expanding sparse archives.

Preview by default. Use --execute to fetch missing repositories. Existing
checkouts are verified without switching revisions or changing sparse scope.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[2]


def git(directory: Path, *args: str, check: bool = True):
    env = dict(os.environ, GIT_LFS_SKIP_SMUDGE="1", GIT_TERMINAL_PROMPT="0")
    result = subprocess.run(
        ["git", "-c", "safe.directory=" + directory.as_posix(), "-C", str(directory), *args],
        env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        encoding="utf-8", errors="replace",
    )
    if check and result.returncode:
        raise RuntimeError(result.stderr.strip())
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true", help="fetch missing repositories and check out pinned commits")
    parser.add_argument("--path", action="append", help="select a repository-relative submodule path; repeat to select several")
    args = parser.parse_args()
    lock = json.loads((ROOT / "references/submodules.lock.json").read_text(encoding="utf-8"))
    repos = lock["repositories"]
    known = {repo["path"] for repo in repos}
    if args.path and set(args.path) - known:
        parser.error("unknown path: " + ", ".join(sorted(set(args.path) - known)))
    for repo in repos:
        relative = repo["path"]
        if args.path and relative not in args.path:
            continue
        path = (ROOT / relative).resolve()
        if ROOT not in path.parents or not relative.startswith("references/"):
            raise ValueError("submodule path escapes references: " + relative)
        entry = git(ROOT, "ls-files", "--stage", "--", relative).stdout.split()
        if len(entry) < 3 or entry[0] != "160000" or entry[1] != repo["commit"]:
            raise ValueError("index and lock disagree: " + relative)
        url = git(ROOT, "config", "-f", ".gitmodules", "--get", "submodule." + relative + ".url").stdout.strip()
        if url != repo["url"]:
            raise ValueError(".gitmodules and lock disagree: " + relative)
        exists = (path / ".git").exists()
        if exists:
            actual = git(path, "rev-parse", "HEAD").stdout.strip()
            if actual != repo["commit"]:
                raise ValueError("existing checkout has a different HEAD; left unchanged: " + relative)
            print("Verified " + relative + " @ " + actual[:12])
            continue
        scope = "sparse" if repo["sparse"] else "full"
        print(("Initialize " if args.execute else "Would initialize ") + relative + " @ " + repo["commit"][:12] + " (" + scope + ")")
        if not args.execute:
            continue
        if path.exists() and any(path.iterdir()):
            raise ValueError("nonempty directory has no Git metadata; left unchanged: " + relative)
        git(ROOT, "submodule", "init", "--", relative)
        git(ROOT, "clone", "--no-checkout", "--filter=blob:none", "--", repo["url"], str(path))
        if repo["sparse"]:
            patterns = repo["sparse_patterns"]
            if not patterns:
                raise ValueError("missing sparse patterns: " + relative)
            git(path, "config", "--local", "core.sparseCheckout", "true")
            git(path, "config", "--local", "core.sparseCheckoutCone", "false")
            sparse_file = Path(git(path, "rev-parse", "--git-path", "info/sparse-checkout").stdout.strip())
            if not sparse_file.is_absolute():
                sparse_file = path / sparse_file
            sparse_file.parent.mkdir(parents=True, exist_ok=True)
            with sparse_file.open("w", encoding="utf-8", newline="\n") as stream:
                stream.write(patterns)
        if git(path, "cat-file", "-e", repo["commit"] + "^{commit}", check=False).returncode:
            git(path, "fetch", "--filter=blob:none", "origin", repo["commit"])
        git(path, "checkout", "--detach", repo["commit"])
        if os.name == "nt":
            git(path, "config", "--local", "core.filemode", "false")
        print("Initialized " + relative)


if __name__ == "__main__":
    main()
