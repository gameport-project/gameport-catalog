"""Writes the sizes of the apps of the VR ports into their index, read from the releases of their projects on GitHub. Nothing is downloaded.

    v1/vr-ports/index.json: {"id": "<portId>", ..., "sizes": {"<assetPattern>": <bytes>}}

Only the ports whose `apk.source.type` is `github-release`, with one size for `apk.assetPattern` and for each `apk.variants[].assetPattern`. The asset is the one the app
would pick: the latest release when it has exactly one file matching the pattern, else the newest release that has exactly one among the last 100, a full release
before a pre-release, drafts ignored. A size that cannot be read keeps its previous value; a port or a pattern that is gone loses it.

    GITHUB_TOKEN=... python3 ports_sizes.py
"""
import argparse
import http.client
import json
import os
import re
import sys
import urllib.error
import urllib.request

import ports_index

ROOT = ports_index.ROOT
API = "https://api.github.com/repos"
RELEASES_READ = 100


def matches(name, pattern):
    """A file name pattern with `*` for any run of characters, on the whole name, without regard to case."""
    regex = ".*".join(re.escape(part) for part in pattern.split("*"))
    return re.fullmatch(regex, name, re.IGNORECASE) is not None


def asset_size(release, pattern):
    """The size of the one asset of the release the pattern names, or None when there is none or more than one."""
    if release.get("draft"):
        return None
    found = [asset for asset in release.get("assets", []) if matches(asset["name"], pattern)]
    if len(found) != 1 or "/" in found[0]["name"] or "\\" in found[0]["name"]:
        return None
    return found[0].get("size") or None


def size_in_list(releases, pattern):
    """The size from the newest release that has the file, the full releases before the pre-releases."""
    ordered = sorted(releases, key=lambda release: release.get("published_at") or "", reverse=True)
    ordered.sort(key=lambda release: bool(release.get("prerelease")))
    return next((size for size in (asset_size(release, pattern) for release in ordered) if size), None)


class GitHub:
    """The answers of the API, each address asked once a run, a failure included."""

    def __init__(self, token=None):
        self.token = token
        self.answers = {}
        self.read = 0
        self.failed = 0

    def get(self, url):
        if url not in self.answers:
            try:
                self.answers[url] = self.fetch(url)
                self.read += 1
            except (OSError, ValueError, http.client.HTTPException) as error:
                if not (isinstance(error, urllib.error.HTTPError) and error.code == 404):
                    self.failed += 1
                    print(f"::warning::{url}: {error}")
                self.answers[url] = error
        answer = self.answers[url]
        if isinstance(answer, Exception):
            raise answer
        return answer

    def fetch(self, url):
        headers = {"Accept": "application/vnd.github+json", "User-Agent": "gameport-catalog", "X-GitHub-Api-Version": "2022-11-28"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as response:
            return json.load(response)


def find_size(github, repo, pattern):
    """The size of the file the pattern names in the releases of the repository, or None when it cannot be told."""
    base = f"{API}/{repo}/releases"
    try:
        try:
            size = asset_size(github.get(f"{base}/latest"), pattern)
        except urllib.error.HTTPError as error:
            if error.code != 404:
                raise
            size = None
        return size or size_in_list(github.get(f"{base}?per_page={RELEASES_READ}"), pattern)
    except (OSError, ValueError, http.client.HTTPException):
        return None


def source_of(root, entry):
    """The repository of the port when its app comes from a GitHub release, else None."""
    with open(os.path.join(root, entry["path"]), encoding="utf-8") as file:
        manifest = json.load(file)
    source = (manifest.get("apk") or {}).get("source") or {}
    if source.get("type") != "github-release":
        return None, []
    return source["repo"], ports_index.patterns_of(manifest)


def build(github, root=ROOT):
    """The index with the sizes read from the releases; one that cannot be read stays as the index had it."""
    index = ports_index.build(root)
    for entry in index["ports"]:
        repo, patterns = source_of(root, entry)
        previous = entry.pop("sizes", {})
        sizes = {}
        for pattern in sorted(patterns):
            size = find_size(github, repo, pattern) or previous.get(pattern)
            if size:
                sizes[pattern] = size
            else:
                print(f"::warning::{entry['id']}: no size for '{pattern}' in {repo}")
        if sizes:
            entry["sizes"] = sizes
    return index


def update(github, root=ROOT):
    """Writes the index when it changed, and says whether it did."""
    path = os.path.join(root, "index.json")
    current = None
    if os.path.exists(path):
        with open(path, encoding="utf-8") as file:
            current = file.read()
    text = ports_index.render(build(github, root))
    if text == current:
        return False
    with open(path, "w", encoding="utf-8") as file:
        file.write(text)
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=ROOT)
    args = parser.parse_args()
    github = GitHub(os.environ.get("GITHUB_TOKEN"))
    print("sizes written" if update(github, args.root) else "sizes already up to date")
    if github.failed and not github.read:
        sys.exit("GitHub could not be read at all")


if __name__ == "__main__":
    main()
