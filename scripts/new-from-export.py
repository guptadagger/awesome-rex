#!/usr/bin/env python3
"""List GitHub repositories mentioned in a Discord channel export that aren't in README.md yet.

Point it at a DiscordChatExporter JSON file, or a directory of them (threads included):

    scripts/new-from-export.py path/to/export/

Each candidate prints with its earliest mention: date, author, message link, and text.
Use --format dom for an offline recorder events.jsonl file or directory. DOM
input is restricted to Rex #showcase; content is the best observed fragment,
not a claim of complete message history. Use --json for machine-readable results.
"""
import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = re.compile(r"https://github\.com/([\w.-]+/[\w.-]+)")
# GitHub paths that aren't repositories.
SKIP_OWNERS = {"user-attachments", "orgs", "settings", "features", "sponsors"}
SKIP_REPOS = {"beejmaxx/awesome-rex"}  # Announcements of this list aren't additions.
SHOWCASE_SERVER = "1546797889009881158"
SHOWCASE_CHANNEL = "1562386678499250246"


def repositories(text):
    for repo in REPO.findall(text):
        repo = repo.rstrip(".").removesuffix(".git")
        if repo.split("/")[0].lower() not in SKIP_OWNERS:
            yield repo


def messages(path):
    if not path.exists():
        raise ValueError(f"Export path does not exist: {path}")
    files = sorted(path.rglob("*.json")) if path.is_dir() else [path]
    exports = 0
    for f in files:
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise ValueError(f"Cannot read {f}: {error}") from error
        # Ignore manifests and other JSON stored alongside channel exports.
        if not isinstance(data, dict) or not isinstance(data.get("channel"), dict):
            continue
        if not isinstance(data.get("messages"), list):
            raise ValueError(f"Missing message array in export: {f}")
        exports += 1
        for message in data["messages"]:
            if not isinstance(message, dict):
                raise ValueError(f"Invalid message in export: {f}")
            yield message, data, f
    if not exports:
        raise ValueError(f"No DiscordChatExporter channel JSON files found in {path}")


def showcase_context(context):
    return (
        isinstance(context, dict)
        and context.get("kind", "server_channel") == "server_channel"
        and isinstance(context.get("server"), dict)
        and context["server"].get("id") == SHOWCASE_SERVER
        and isinstance(context.get("channel"), dict)
        and context["channel"].get("id") == SHOWCASE_CHANNEL
    )


def incomplete_json(line, error):
    """Recognize truncation, rather than hiding malformed final records."""
    tail = line[error.pos:].rstrip()
    if not tail or error.msg.startswith("Unterminated string"):
        return True
    if error.msg == "Expecting value":
        return tail == "-" or any(literal.startswith(tail) for literal in ("true", "false", "null"))
    if error.msg == "Expecting ',' delimiter":
        return bool(re.fullmatch(r"\.|[eE][+-]?", tail))
    return False


def dom_events(path):
    if not path.exists():
        raise ValueError(f"Recording path does not exist: {path}")
    files = sorted(path.rglob("*.jsonl")) if path.is_dir() else [path]
    if not files:
        raise ValueError(f"No DOM recorder JSONL files found in {path}")
    for source in files:
        try:
            with source.open(encoding="utf-8") as stream:
                for number, line in enumerate(stream, 1):
                    try:
                        event = json.loads(line)
                    except json.JSONDecodeError as error:
                        # The recorder may still be writing the last line.
                        if not line.endswith("\n") and incomplete_json(line, error):
                            break
                        raise ValueError(f"Malformed JSONL in {source}:{number}: {error}") from error
                    if not isinstance(event, dict):
                        raise ValueError(f"Invalid DOM event in {source}:{number}")
                    yield event, source
        except (OSError, UnicodeError) as error:
            raise ValueError(f"Cannot read {source}: {error}") from error


def dom_messages(path):
    """Merge observations, keeping the longest observed body, not a complete message."""
    observed = {}
    for event, source in dom_events(path):
        if event.get("type") != "view":
            continue
        data = event.get("data")
        if not isinstance(data, dict) or not showcase_context(data.get("context")):
            continue
        rows = data.get("messages", [])
        if not isinstance(rows, list):
            raise ValueError(f"Invalid DOM message array in {source}")
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError(f"Invalid DOM message in {source}")
            if "context" in row and not showcase_context(row["context"]):
                continue
            mid = row.get("message_id") or row.get("id")
            if isinstance(mid, str):
                mid = mid.removeprefix(f"chat-messages-{SHOWCASE_CHANNEL}-")
            # Without an ID, observations cannot safely be joined across views.
            key = mid or object()
            content = row.get("content") or row.get("text") or ""
            if not isinstance(content, str):
                raise ValueError(f"Invalid DOM message text in {source}")
            sender = row.get("sender") or {}
            if not isinstance(sender, dict):
                raise ValueError(f"Invalid DOM sender in {source}")
            message = {
                "id": mid,
                "content": content,
                "timestamp": row.get("timestamp") or "",
                "author": {"name": sender.get("display_name")},
            }
            urls = {content}
            if isinstance(row.get("text"), str):
                urls.add(row["text"])
            for link in row.get("links") or []:
                if isinstance(link, dict) and isinstance(link.get("url"), str):
                    urls.add(link["url"])
            urls.update(url for url in row.get("urls") or [] if isinstance(url, str))
            if key not in observed:
                observed[key] = message, urls, source
                continue
            previous, previous_urls, previous_source = observed[key]
            previous_urls.update(urls)
            if len(content) > len(previous["content"]):
                previous["content"] = content
                previous_source = source
            if not previous["timestamp"]:
                previous["timestamp"] = message["timestamp"]
            if not previous["author"]["name"]:
                previous["author"] = message["author"]
            observed[key] = previous, previous_urls, previous_source
    export = {"guild": {"id": SHOWCASE_SERVER}, "channel": {"id": SHOWCASE_CHANNEL}}
    for message, urls, source in observed.values():
        message["embeds"] = [{"url": url} for url in sorted(urls)]
        yield message, export, source


def mention_order(candidate):
    stamp = candidate["timestamp"]
    try:
        date = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        if date.tzinfo is None:
            date = date.replace(tzinfo=timezone.utc)
    except ValueError:
        date = datetime.max.replace(tzinfo=timezone.utc)
    return date, candidate["url"]


def find_candidates(path, readme, format="export"):
    existing = {repo.lower() for repo in repositories(readme)}
    seen = {}
    reader = {"export": messages, "dom": dom_messages}[format]
    for message, export, source in reader(path):
        content = message.get("content") or ""
        text = content + " " + " ".join(
            embed.get("url") or "" for embed in message.get("embeds", [])
        )
        for repo in repositories(text):
            key = repo.lower()
            if key in existing or key in SKIP_REPOS:
                continue
            author = message.get("author") or {}
            guild = export.get("guild", {}).get("id")
            channel = export["channel"].get("id")
            mid = message.get("id")
            message_url = (
                f"https://discord.com/channels/{guild}/{channel}/{mid}"
                if guild and channel and mid else None
            )
            candidate = {
                "repository": repo,
                "url": f"https://github.com/{repo}",
                "timestamp": message.get("timestamp") or "",
                "author": author.get("nickname") or author.get("name") or author.get("username") or "?",
                "content": content,
                "messageUrl": message_url,
                "sourceFile": str(source),
            }
            if key not in seen or mention_order(candidate) < mention_order(seen[key]):
                seen[key] = candidate
    return sorted(seen.values(), key=mention_order)


def format_candidates(candidates):
    if not candidates:
        return "Nothing new.\n"
    blocks = []
    for candidate in candidates:
        lines = [
            candidate["url"],
            f"  {candidate['timestamp'][:10]}  {candidate['author']}",
        ]
        if candidate["messageUrl"]:
            lines.append("  " + candidate["messageUrl"])
        lines.append("  " + " ".join(candidate["content"].split())[:200])
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", type=Path)
    parser.add_argument("--readme", type=Path, default=Path(__file__).resolve().parent.parent / "README.md")
    parser.add_argument("--json", action="store_true", help="Print candidates as JSON")
    parser.add_argument("--format", choices=("export", "dom"), default="export",
                        help="Input format: channel export JSON (default) or offline DOM recorder JSONL")
    args = parser.parse_args()
    try:
        candidates = find_candidates(args.export, args.readme.read_text(encoding="utf-8"), args.format)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Error: {error}\n")
    if args.json:
        print(json.dumps(candidates, ensure_ascii=False, indent=2))
    else:
        sys.stdout.write(format_candidates(candidates))


if __name__ == "__main__":
    main()
