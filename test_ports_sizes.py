import json
import os
import tempfile
import unittest
import urllib.error

import ports_sizes

BASE = "https://api.github.com/repos/someone/port/releases"
LATEST = BASE + "/latest"
LIST = BASE + "?per_page=100"


def release(*assets, published="2026-01-01T00:00:00Z", prerelease=False, draft=False):
    return {"published_at": published, "prerelease": prerelease, "draft": draft, "assets": [{"name": name, "size": size} for name, size in assets]}


class FakeGitHub(ports_sizes.GitHub):
    def __init__(self, answers):
        super().__init__()
        self.replies = answers
        self.asked = []

    def fetch(self, url):
        self.asked.append(url)
        answer = self.replies.get(url, urllib.error.HTTPError(url, 404, "Not Found", {}, None))
        if isinstance(answer, Exception):
            raise answer
        return answer


def write_port(root, port_id, pattern="app-*.apk", variants=(), source="github-release"):
    folder = os.path.join(root, "ports", port_id)
    os.makedirs(folder, exist_ok=True)
    apk = {"source": {"type": source, "repo": "someone/port"}, "assetPattern": pattern, "variants": [{"assetPattern": p} for p in variants]}
    with open(os.path.join(folder, "port.json"), "w", encoding="utf-8") as file:
        json.dump({"id": port_id, "apk": apk}, file)


class SelectionTest(unittest.TestCase):
    def test_the_pattern_is_the_whole_name_without_regard_to_case(self):
        self.assertTrue(ports_sizes.matches("App-1.2.APK", "app-*.apk"))
        self.assertFalse(ports_sizes.matches("app-1.2.apk.sha256", "app-*.apk"))
        self.assertFalse(ports_sizes.matches("my-app-1.apk", "app-*.apk"))
        self.assertFalse(ports_sizes.matches("appX1.apk", "app.1.apk"))

    def test_two_matching_assets_are_a_guess_and_give_nothing(self):
        self.assertIsNone(ports_sizes.asset_size(release(("app-1.apk", 1), ("app-2.apk", 2)), "app-*.apk"))

    def test_a_full_release_wins_over_a_newer_pre_release_and_drafts_are_ignored(self):
        releases = [
            release(("app-3.apk", 3), published="2026-03-01T00:00:00Z", draft=True),
            release(("app-2.apk", 2), published="2026-02-01T00:00:00Z", prerelease=True),
            release(("app-1.apk", 1), published="2026-01-01T00:00:00Z"),
            release(("app-0.apk", 10), published="2025-01-01T00:00:00Z"),
        ]
        self.assertEqual(1, ports_sizes.size_in_list(releases, "app-*.apk"))

    def test_the_latest_release_is_tried_first_and_the_list_is_not_asked(self):
        github = FakeGitHub({LATEST: release(("app-1.apk", 11))})
        self.assertEqual(11, ports_sizes.find_size(github, "someone/port", "app-*.apk"))
        self.assertEqual([LATEST], github.asked)

    def test_the_list_is_read_when_the_latest_release_lacks_the_file_or_does_not_exist(self):
        listed = [release(("app-1.apk", 5), prerelease=True)]
        for latest in ({LATEST: release(("notes.txt", 1))}, {}):
            github = FakeGitHub({**latest, LIST: listed})
            self.assertEqual(5, ports_sizes.find_size(github, "someone/port", "app-*.apk"))


class UpdateTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = folder.name
        self.path = os.path.join(self.root, "index.json")

    def sizes(self):
        with open(self.path, encoding="utf-8") as file:
            return {port["id"]: port["sizes"] for port in json.load(file)["ports"] if "sizes" in port}

    def test_each_pattern_gets_its_size_and_a_repository_is_asked_once(self):
        write_port(self.root, "a", variants=["pico-*.apk"])
        write_port(self.root, "b")
        write_port(self.root, "c", source="other")
        github = FakeGitHub({LATEST: release(("app-1.apk", 11), ("pico-1.apk", 12))})
        self.assertTrue(ports_sizes.update(github, self.root))
        self.assertEqual({"a": {"app-*.apk": 11, "pico-*.apk": 12}, "b": {"app-*.apk": 11}}, self.sizes())
        self.assertEqual([LATEST], github.asked)

    def test_an_error_or_a_missing_file_keeps_the_previous_value(self):
        write_port(self.root, "a")
        ports_sizes.update(FakeGitHub({LATEST: release(("app-1.apk", 11))}), self.root)
        for answers in ({LATEST: urllib.error.URLError("down")}, {LATEST: urllib.error.HTTPError(LATEST, 403, "limit", {}, None)}, {LIST: []}):
            self.assertFalse(ports_sizes.update(FakeGitHub(answers), self.root))
            self.assertEqual({"a": {"app-*.apk": 11}}, self.sizes())

    def test_a_port_or_a_pattern_that_is_gone_is_removed(self):
        write_port(self.root, "a", variants=["pico-*.apk"])
        write_port(self.root, "b")
        ports_sizes.update(FakeGitHub({LATEST: release(("app-1.apk", 11), ("pico-1.apk", 12))}), self.root)
        write_port(self.root, "a")
        os.remove(os.path.join(self.root, "ports", "b", "port.json"))
        ports_sizes.update(FakeGitHub({LATEST: urllib.error.URLError("down")}), self.root)
        self.assertEqual({"a": {"app-*.apk": 11}}, self.sizes())

    def test_writing_the_index_again_keeps_the_sizes_of_the_patterns_still_named(self):
        write_port(self.root, "a", variants=["pico-*.apk"])
        ports_sizes.update(FakeGitHub({LATEST: release(("app-1.apk", 11), ("pico-1.apk", 12))}), self.root)
        self.assertEqual({"app-*.apk": 11, "pico-*.apk": 12}, ports_sizes.ports_index.build(self.root)["ports"][0]["sizes"])
        write_port(self.root, "a")
        self.assertEqual({"app-*.apk": 11}, ports_sizes.ports_index.build(self.root)["ports"][0]["sizes"])


if __name__ == "__main__":
    unittest.main()
