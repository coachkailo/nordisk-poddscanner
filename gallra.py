#!/usr/bin/env python3
"""Rank timestamped passages with explicit valuation or event signals."""
import argparse
import re
from pathlib import Path

TIMED = re.compile(r"^\[(\d\d:\d\d:\d\d)\] (.+)$")
THESIS = re.compile(
    r"värder|diskonter|uppsida|riktkurs|blankar|kassaflöde|"
    r"gånger (?:ebit|vinst)|vinstmultipel|produktionsguid|"
    r"værdiansætt|kursmål|pengestrøm|opside|"
    r"arvostu|arvostet|tavoitehin|kassavirt|nousuvara", re.I
)
EVENT = re.compile(r"emission|guidning|förvärv|vinstvarning|marginal|orderingång|rapport|"
    r"opkøb|nedjuster|ordreindgang|"
    r"tulosvaroit|ohjeistu|yritysosto|marginaal|tilauskertym|osavuosikatsau", re.I)
NUMBER = re.compile(r"\b\d+(?:[.,]\d+)?\s*(?:%|procent|kronor|gånger|miljoner|miljarder|gange|millioner|milliarder|"
    r"prosentti\w*|kertaa|miljoona\w*|miljardi\w*|euro\w*)", re.I)
AD = re.compile(r"tack till|sponsor|rabattkod|besök vår|shoppa|tak til|rabatkode|besøg vores|kaupallinen yhteistyö|alennuskoodi", re.I)


def passages(path):
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or not any(line.startswith("Källa: ") for line in lines[:7]):
        return []
    timed = [match.groups() for line in lines if (match := TIMED.match(line))]
    candidates = []
    for index in range(0, len(timed), 8):
        batch = timed[max(0, index - 3):index + 17]
        excerpt = " ".join(line for _, line in batch)
        thesis = len(set(match.lower() for match in THESIS.findall(excerpt)))
        event = len(set(match.lower() for match in EVENT.findall(excerpt)))
        numbers = len(set(NUMBER.findall(excerpt)))
        if not AD.search(excerpt) and thesis and (event or numbers):
            score = 2 * thesis + min(numbers, 3) + min(event, 2)
            candidates.append((score, batch[0][0], excerpt))
    return sorted(candidates, reverse=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    best = []
    covered = []
    missing_timing = []
    for path in sorted(args.directory.glob("*.txt")):
        lines = path.read_text(encoding="utf-8").splitlines()
        if not lines or not any(line.startswith("Källa: ") for line in lines[:7]):
            continue
        episode = lines[0]
        covered.append(episode)
        if not any(TIMED.match(line) for line in lines):
            missing_timing.append(episode)
        options = passages(path)
        if options:
            score, stamp, excerpt = options[0]
            best.append((score, episode, stamp, lines[3], excerpt))
    output = ["# Nordisk poddscanner", "", f"Genomgångna avsnitt: {len(covered)}.", ""]
    output += [f"- {episode}" for episode in covered]
    output += ["", "## Passager att granska", ""]
    if not best:
        output += ["Inga passager matchade urvalet.", ""]
    for _, episode, stamp, source, excerpt in sorted(best, reverse=True)[:3]:
        output += [f"### {episode} · {stamp}", "", source, "", excerpt, ""]
    if missing_timing:
        output += ["Avsnitt utan tidsstämplad text kunde inte rangordnas.", ""]
        output += [f"- {episode}" for episode in missing_timing]
    output += ["", "Urvalet bygger på signalord och siffror i transkriptet. "
               "Kontrollera sammanhang, bolagsnamn och uppgifter mot ljudet eller en primärkälla.", ""]
    args.report.write_text("\n".join(output), encoding="utf-8")


if __name__ == "__main__":
    main()
