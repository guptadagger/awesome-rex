import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("dom_scanner", SCRIPTS / "new-from-export.py")
scanner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scanner)

SERVER = "1546797889009881158"
CHANNEL = "1562386678499250246"
CONTEXT = {"kind": "server_channel", "server": {"id": SERVER}, "channel": {"id": CHANNEL}}


def view(*messages, context=CONTEXT):
    return {"type": "view", "data": {"context": context, "messages": list(messages)}}


def message(content="", **extra):
    return {
        "message_id": "100", "content": content,
        "timestamp": "2026-11-01T12:00:00Z",
        "sender": {"display_name": "Fixture author"}, **extra,
    }


def write_events(path, *events):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(event) + "\n" for event in events), encoding="utf-8")


class DOMRecordingTests(unittest.TestCase):
    def test_scans_only_showcase_context_including_per_message_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "events.jsonl"
            other = {**CONTEXT, "channel": {"id": "thread-or-other-channel"}}
            other_server = {**CONTEXT, "server": {"id": "other-server"}}
            dm = {"kind": "direct_message", "server": None, "channel": {"id": CHANNEL}}
            write_events(path,
                {"type": "started"},
                {"type": "error", "data": view(message("https://github.com/ignore/error"))["data"]},
                view(message("https://github.com/ignore/thread"), context=other),
                view(message("https://github.com/ignore/server"), context=other_server),
                view(message("https://github.com/ignore/dm"), context=dm),
                view(message("https://github.com/ignore/missing"), context=None),
                view(message("https://github.com/ignore/row-thread", context=other)),
                view(message("https://github.com/owner/showcase", context=CONTEXT)),
            )
            found = scanner.find_candidates(path, "", format="dom")
            self.assertEqual([c["repository"] for c in found], ["owner/showcase"])
            self.assertEqual(found[0]["messageUrl"], f"https://discord.com/channels/{SERVER}/{CHANNEL}/100")

    def test_text_links_urls_and_readme_rules_match_export_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "events.jsonl"
            write_events(path, view(message(
                "https://github.com/Owner/Tool https://github.com/user-attachments/assets "
                "https://github.com/beejmaxx/awesome-rex https://github.com/other/known.git.",
                text="https://github.com/from/row-text",
                links=[{"url": "https://github.com/from/anchor"}],
                urls=["https://github.com/from/url-array"],
            )))
            found = scanner.find_candidates(path,
                "https://github.com/owner/tool-extra https://github.com/OTHER/KNOWN", "dom")
            self.assertEqual({c["repository"] for c in found}, {
                "Owner/Tool", "from/row-text", "from/anchor", "from/url-array",
            })
            self.assertTrue(all(c["sourceFile"] == str(path) for c in found))
            self.assertEqual(found[0]["author"], "Fixture author")

    def test_directory_merges_scrolled_fragments_without_discarding_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            first = root / "first" / "events.jsonl"
            best = root / "second" / "events.jsonl"
            write_events(first, view(message("Brief", timestamp=None, sender=None,
                links=[{"url": "https://github.com/owner/project"}])))
            write_events(best,
                view(message("A longer observed body fragment with useful installation details.")),
                view(message("short", urls=["https://github.com/owner/second"])),
            )
            (root / "state.json").write_text("not a JSONL recording")
            found = scanner.find_candidates(root, "", "dom")
            self.assertEqual({c["repository"] for c in found}, {"owner/project", "owner/second"})
            for candidate in found:
                self.assertEqual(candidate["content"], "A longer observed body fragment with useful installation details.")
                self.assertEqual(candidate["timestamp"], "2026-11-01T12:00:00Z")
                self.assertEqual(candidate["author"], "Fixture author")
                self.assertEqual(candidate["sourceFile"], str(best))

    def test_earliest_mention_across_ids_and_timezones(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "events.jsonl"
            write_events(path,
                view(message("https://github.com/owner/tool", message_id="101")),
                view(message("https://github.com/Owner/Tool earlier", message_id="102",
                    timestamp="2026-11-01T13:00:00+08:00", sender={"display_name": "Earlier"})),
            )
            found = scanner.find_candidates(path, "", "dom")
            self.assertEqual(len(found), 1)
            self.assertEqual(found[0]["author"], "Earlier")
            self.assertTrue(found[0]["messageUrl"].endswith("/102"))

    def test_dom_id_fallback_and_missing_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "events.jsonl"
            write_events(path, view(message(None, message_id=None,
                id=f"chat-messages-{CHANNEL}-123", text="https://github.com/owner/fallback",
                timestamp=None, sender=None)))
            candidate, = scanner.find_candidates(path, "", "dom")
            self.assertEqual(candidate["timestamp"], "")
            self.assertEqual(candidate["author"], "?")
            self.assertTrue(candidate["messageUrl"].endswith("/123"))

    def test_idless_rows_are_not_combined(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "events.jsonl"
            write_events(path,
                view(message("https://github.com/owner/one", message_id=None)),
                view(message("https://github.com/owner/two longer", message_id=None)),
            )
            found = scanner.find_candidates(path, "", "dom")
            self.assertEqual(len(found), 2)
            self.assertTrue(all(c["messageUrl"] is None for c in found))
            self.assertEqual(found[0]["content"], "https://github.com/owner/one")

    def test_only_trailing_incomplete_line_is_tolerated(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "events.jsonl"
            good = json.dumps(view(message("https://github.com/owner/valid"))) + "\n"
            for suffix in ('{"type": "vi', '{"data": ', '{"data": tru', '{"n": -', '{"n": 1.', '{"n": 1e+'):
                path.write_text(good + suffix)
                self.assertEqual(len(scanner.find_candidates(path, "", "dom")), 1)
            for suffix in ('{"broken":}\n', '{"type": "vi\n', '{"broken":}', 'garbage'):
                path.write_text(good + suffix)
                with self.assertRaisesRegex(ValueError, r"Malformed JSONL.*events.jsonl:2"):
                    scanner.find_candidates(path, "", "dom")
            path.write_text(good.rstrip("\n"))
            self.assertEqual(len(scanner.find_candidates(path, "", "dom")), 1)

    def test_empty_recordings_and_missing_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaisesRegex(ValueError, "No DOM recorder"):
                scanner.find_candidates(root, "", "dom")
            path = root / "events.jsonl"
            with self.assertRaisesRegex(ValueError, "does not exist"):
                scanner.find_candidates(path, "", "dom")
            write_events(path, {"type": "view_inactive"}, view())
            self.assertEqual(scanner.find_candidates(root, "", "dom"), [])

    def test_cli_offline_json_and_default_export_are_backward_compatible(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "events.jsonl"
            readme = root / "README.md"
            readme.write_text("")
            write_events(path, view(message("https://github.com/owner/project")))
            command = [sys.executable, str(SCRIPTS / "new-from-export.py"), str(path),
                "--readme", str(readme), "--format", "dom", "--json"]
            result = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)[0]["repository"], "owner/project")
            export = root / "export.json"
            export.write_text(json.dumps({"guild": {"id": "1"}, "channel": {"id": "2"},
                "messages": [{"id": "3", "content": "https://github.com/old/export"}]}))
            result = subprocess.run([sys.executable, str(SCRIPTS / "new-from-export.py"), str(export),
                "--readme", str(readme), "--json"], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)[0]["repository"], "old/export")


if __name__ == "__main__":
    unittest.main()
