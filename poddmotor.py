#!/usr/bin/env python3
"""Hämta öppna poddtranskript eller transkribera RSS-ljud lokalt."""
import argparse
import datetime as dt
import fcntl
import hashlib
import html
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
STOCKHOLM = ZoneInfo("Europe/Stockholm")
NS = (
    "{https://podcastindex.org/namespace/1.0}",
    "{https://github.com/Podcastindex-org/podcast-namespace/blob/main/docs/1.0.md}",
)
TIME = re.compile(r"((?:\d+:)?\d+:\d+[.,]\d+)\s+-->\s+\S+")


def fetch(url, limit, destination=None):
    if urlsplit(url).scheme not in {"https", "http"}:
        raise ValueError(f"Ogiltig webbadress: {url}")
    request = Request(url, headers={"User-Agent": "PODDMOTOR/1.0 (RSS podcast reader)"})
    with urlopen(request, timeout=60) as response:
        if destination is None:
            data = response.read(limit + 1)
            if len(data) > limit:
                raise ValueError("Källfilen överskrider storleksgränsen")
            return data, response.geturl()
        with destination.open("wb") as file:
            remaining = limit
            while chunk := response.read(1024 * 1024):
                remaining -= len(chunk)
                if remaining < 0:
                    raise ValueError("Ljudet överskrider storleksgränsen")
                file.write(chunk)
            expected = response.headers.get("Content-Length")
            if expected and file.tell() != int(expected):
                raise ValueError("Ofullständig ljudfil")


def episodes(data, base, show):
    channel = ET.fromstring(data).find("channel")
    if channel is None:
        raise ValueError("Flödet saknar RSS-kanal")
    for item in channel.findall("item"):
        try:
            published = parsedate_to_datetime(item.findtext("pubDate", ""))
        except (ValueError, TypeError):
            print(f"{show['id']}: avsnitt utan läsbart pubDate", file=sys.stderr)
            continue
        if published.tzinfo is None:
            published = published.replace(tzinfo=dt.timezone.utc)
        title = item.findtext("title", "").strip()
        guid = item.findtext("guid", "").strip()
        link = item.findtext("link", "").strip()
        audio = next(
            (urljoin(base, e.attrib["url"]) for e in item.findall("enclosure")
             if e.get("url") and e.get("type", "audio/").startswith(("audio/", "application/octet-stream"))),
            "",
        )
        alternatives = [
            (urljoin(base, tag.attrib["url"]), tag.get("type", "").split(";")[0].lower())
            for tag in item
            if tag.tag in {namespace + "transcript" for namespace in NS}
            and tag.get("url")
            and tag.get("language", show["language"]).split("-")[0].lower() == show["language"]
        ]
        identity = guid or link or f"{published.isoformat()} {title}"
        key = hashlib.sha256(identity.encode()).hexdigest()[:24]
        yield {
            "date": published.astimezone(STOCKHOLM).date().isoformat(),
            "id": f"{show['id']}-{key}", "title": title, "guid": guid,
            "audio": audio, "link": urljoin(base, link) if link else "",
            "transcripts": alternatives, "podcast": show["name"],
            "language": show["language"], "feed": show["rss"],
        }


def timestamp(seconds):
    whole = int(float(seconds))
    return f"{whole // 3600:02}:{whole // 60 % 60:02}:{whole % 60:02}"


def segment_lines(segments, key="text", start="start"):
    return [
        f"[{timestamp(s[start])}] {s.get('speaker', '') + ': ' if s.get('speaker') else ''}{s[key].strip()}"
        for s in segments if s.get(key, "").strip()
    ]


def transcript_lines(data, mime, url):
    suffix = Path(urlsplit(url).path).suffix.lower()
    text = data.decode("utf-8-sig").strip()
    if mime in {"text/vtt", "application/x-subrip"} or suffix in {".vtt", ".srt"}:
        lines = []
        for cue in re.split(r"\n[ \t]*\n", text.replace("\r\n", "\n")):
            cue_lines = cue.splitlines()
            if cue_lines[0].startswith(("NOTE", "STYLE", "REGION")):
                continue
            for index, line in enumerate(cue_lines):
                match = TIME.match(line)
                if match:
                    spoken = " ".join(cue_lines[index + 1:])
                    spoken = re.sub(r"<v ([^>]+)>", r"\1: ", spoken)
                    spoken = html.unescape(re.sub(r"<[^>]*>", "", spoken)).strip()
                    clock = match[1].replace(",", ".").split(".")[0]
                    if spoken:
                        lines.append(f"[{clock if clock.count(':') == 2 else '00:' + clock}] {spoken}")
                    break
        return lines
    if mime == "application/json" or suffix == ".json":
        return segment_lines(json.loads(text)["segments"], "body", "startTime")
    if mime == "text/plain" or suffix == ".txt":
        if not text.startswith("<"):
            return text.splitlines()
    raise ValueError(f"Transkriptformatet stöds ej: {mime or suffix}")


def local_transcript(audio, language, args, folder):
    if not shutil.which("ffmpeg"):
        raise RuntimeError("FFmpeg saknas. Se README.md.")
    wav = folder / "audio.wav"
    command = ["ffmpeg", "-nostdin", "-loglevel", "error", "-i", str(audio)]
    if args.preview:
        command += ["-t", str(args.preview)]
    subprocess.run(command + ["-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", str(wav)], check=True)
    backend = args.backend
    if backend == "auto":
        backend = "mlx" if platform.machine() == "arm64" else "cpp"
    if backend == "mlx":
        import mlx_whisper
        model = args.model or "mlx-community/whisper-turbo"
        data = mlx_whisper.transcribe(
            str(wav), path_or_hf_repo=model, language=language,
            verbose=False if sys.stderr.isatty() else None,
        )
        return segment_lines(data["segments"]), f"MLX Whisper / {model}"
    model = args.model or str(ROOT / "models" / "ggml-small.bin")
    if not Path(model).is_file():
        raise RuntimeError(f"whisper.cpp-modellen saknas: {model}")
    out = folder / "whisper"
    subprocess.run(["whisper-cli", "-m", model, "-f", str(wav), "-l", language,
                    "-osrt", "-of", str(out), "-np"], check=True)
    return transcript_lines(out.with_suffix(".srt").read_bytes(), "application/x-subrip", ""), f"whisper.cpp / {model}"


def process(episode, args, output):
    name = episode["id"]
    target = output / f"{name}.txt"
    if target.is_file() and target.stat().st_size:
        return "redan sparat"
    lines, source = [], ""
    if not args.preview:
        for url, mime in episode["transcripts"]:
            try:
                data, resolved = fetch(url, 20 * 1024 * 1024)
                lines = transcript_lines(data, mime, resolved)
                if any(line.strip() for line in lines):
                    source = f"RSS-transkript / {resolved}"
                    break
                print(f"{name}: tomt RSS-transkript", file=sys.stderr)
            except (OSError, ValueError, TypeError, KeyError) as error:
                print(f"{name}: RSS-transkript {url}: {error}", file=sys.stderr)
    with tempfile.TemporaryDirectory(dir=output) as temp:
        folder = Path(temp)
        if not source:
            if args.rss_only:
                return "inget läsbart RSS-transkript"
            if not episode["audio"]:
                raise ValueError("Avsnittet saknar ljudlänk")
            media = folder / "audio"
            fetch(episode["audio"], 1024**3, media)
            lines, source = local_transcript(media, episode["language"], args, folder)
            if not any(line.strip() for line in lines):
                raise ValueError("Whisper gav ingen text")
        header = [
            f"{episode['podcast']} — {episode['title']}",
            f"Publicerat: {episode['date']}", f"Källa: {source}",
            f"Avsnitt: {episode['link'] or episode['audio']}", f"RSS: {episode['feed']}",
            f"Avsnitts-ID: {name}",
        ]
        if args.preview:
            header.append(f"Provutdrag: första {args.preview} sekunderna")
        draft = folder / "transcript.txt"
        draft.write_text("\n".join(header + [""] + lines) + "\n", encoding="utf-8")
        draft.replace(target)
    return f"sparat {target} ({len(lines)} textrader)"


def run(args, output):
    shows = json.loads(args.config.read_text(encoding="utf-8"))
    unknown = set(args.show or ()) - {show["id"] for show in shows}
    if unknown:
        print(f"Okänt podd-ID: {', '.join(sorted(unknown))}", file=sys.stderr)
        return True
    seen = set()
    seen_audio = set()
    errors = 0
    for show in shows:
        if args.show and show["id"] not in args.show:
            continue
        if not re.fullmatch(r"[a-z0-9_-]+", show["id"]):
            raise ValueError("Ogiltigt podd-ID")
        try:
            data, base = fetch(show["rss"], 25 * 1024 * 1024)
            items = list(episodes(data, base, show))
        except (OSError, ValueError, ET.ParseError) as error:
            print(f"{show['name']}: RSS-fel: {error}", file=sys.stderr)
            errors += 1
            continue
        selected = sorted((e for e in items if args.start <= e["date"] <= args.end),
                          key=lambda e: e["date"], reverse=True)
        if args.nearest and not selected and items:
            nearest = min(items, key=lambda e: min(
                abs((dt.date.fromisoformat(e["date"]) - dt.date.fromisoformat(day)).days)
                for day in (args.start, args.end)))
            print(f"{show['name']}: närmaste avsnitt ligger utanför perioden")
            selected = [nearest]
        if not selected:
            print(f"{show['name']}: inga avsnitt i perioden")
        for episode in selected:
            label = f"{episode['date']} {episode['podcast']} — {episode['title']}"
            audio_key = (show["id"], episode["audio"])
            if episode["id"] in seen or (episode["audio"] and audio_key in seen_audio):
                print(f"{label}: dubblett")
                continue
            if args.list:
                status = f"{len(episode['transcripts'])} transkriptlänkar, ljud {'ja' if episode['audio'] else 'nej'}"
            else:
                try:
                    status = process(episode, args, output)
                except (OSError, ValueError, RuntimeError, ImportError, subprocess.SubprocessError) as error:
                    print(f"{label}: FEL: {error}", file=sys.stderr)
                    errors += 1
                    continue
                if status.startswith("inget"):
                    errors += 1
                    print(f"{label}: {status}")
                    continue
            seen.add(episode["id"])
            if episode["audio"]:
                seen_audio.add(audio_key)
            print(f"{label}: {status}", flush=True)
    return bool(errors)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    today = dt.datetime.now(STOCKHOLM).date()
    parser.add_argument("--from", dest="start", default=str(today - dt.timedelta(days=1)))
    parser.add_argument("--to", dest="end", default=str(today))
    parser.add_argument("--show", action="append")
    parser.add_argument("--config", type=Path, default=ROOT / "poddar.json")
    parser.add_argument("--output", type=Path, default=ROOT / "research")
    parser.add_argument("--backend", choices=["auto", "mlx", "cpp"], default="auto")
    parser.add_argument("--model")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--list", action="store_true")
    mode.add_argument("--rss-only", action="store_true")
    mode.add_argument("--preview", type=int, metavar="SEKUNDER")
    parser.add_argument("--nearest", action="store_true")
    args = parser.parse_args()
    try:
        args.start = dt.date.fromisoformat(args.start).isoformat()
        args.end = dt.date.fromisoformat(args.end).isoformat()
    except ValueError:
        parser.error("Ange datum som ÅÅÅÅ-MM-DD")
    if args.start > args.end or (args.preview is not None and args.preview <= 0):
        parser.error("Ogiltigt datumintervall eller antal sekunder")
    if args.list:
        return run(args, args.output)
    output = args.output / f"prov-{args.preview}s" if args.preview else args.output
    output.mkdir(parents=True, exist_ok=True)
    with (output / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return run(args, output)


if __name__ == "__main__":
    sys.exit(main())
