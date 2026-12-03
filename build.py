#!/usr/bin/env python3
"""
build.py — pravi sajt sa RSS feedovima (rss.offluencer.com).

Šta radi, korak po korak:
  1. Pokrene svaku .py skriptu iz newsraft/scripts (u dotfiles repou) i
     njen izlaz sačuva kao <ime-skripte>.xml.
  2. Pročita newsraft "feeds" fajl (spisak svih feedova po grupama).
  3. Napravi feeds.opml (za uvoz u aplikaciju na telefonu) i index.html.

Sve ide u folder "public", koji GitHub Pages objavi.

Pokretanje lokalno:   python3 build.py
Pa pogledaj rezultat:  xdg-open public/index.html
"""

import argparse
import datetime
import html
import re
import subprocess
import sys
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.sax.saxutils import quoteattr

BASE_URL = "https://rss.offluencer.com"
REPO_URL = "https://github.com/offluencer-com/rssfeed"
TIMEZONE_NOTE = "Europe/Sarajevo"


# ---------- 1. Pokretanje skripti ----------

def is_valid_xml(data):
    """Provjeri da je izlaz skripte ispravan XML (da ne objavimo smeće)."""
    try:
        ET.fromstring(data)
        return True
    except ET.ParseError:
        return False


def previous_version(name):
    """Ako skripta padne, uzmi verziju koja je trenutno objavljena na sajtu,
    da feed ne nestane samo zato što je izvorna stranica bila nedostupna."""
    try:
        req = urllib.request.Request(f"{BASE_URL}/{name}.xml",
                                     headers={"User-Agent": "rssfeed-build"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = resp.read()
        return data if is_valid_xml(data) else None
    except Exception:
        return None


def run_scripts(scripts_dir, out_dir):
    """Pokreni sve skripte. Vraća broj skripti koje nisu uspjele."""
    failures = 0
    for script in sorted(scripts_dir.glob("*.py")):
        name = script.stem
        print(f"→ {script.name}", file=sys.stderr)
        try:
            result = subprocess.run([sys.executable, str(script)],
                                    capture_output=True, timeout=120)
            data = result.stdout
            ok = result.returncode == 0 and is_valid_xml(data)
            if not ok:
                print(result.stderr.decode("utf-8", "replace"), file=sys.stderr)
        except subprocess.TimeoutExpired:
            ok = False

        if not ok:
            failures += 1
            print(f"  ✗ {script.name} nije uspjela", file=sys.stderr)
            data = previous_version(name)
            if data is None:
                print("  ✗ nema ni stare verzije, feed se preskače", file=sys.stderr)
                continue
            print("  ↺ koristi se prethodno objavljena verzija", file=sys.stderr)

        (out_dir / f"{name}.xml").write_bytes(data)
    return failures


# ---------- 2. Čitanje newsraft "feeds" fajla ----------

# Nerd Font ikone (npr. ) žive u "Private Use" dijelu Unicode-a: terminal
# ih prikaže, ali telefon ne (vidi se prazan kvadrat). Zato ih uklanjamo.
PRIVATE_USE = re.compile("[-\U000f0000-\U0010ffff]")


def clean_name(text):
    return PRIVATE_USE.sub("", text).strip()


def read_feeds(feeds_file):
    """Vrati listu grupa: [(ime_grupe, [(url, naslov, je_li_nasa_skripta), ...])].

    Linije u newsraft fajlu izgledaju ovako:
        @ Ime grupe
        https://primjer.com/feed "Naslov"
        $(~/.config/newsraft/scripts/ime.py) "Naslov"
    """
    sections = [("", [])]
    for line in feeds_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("@"):
            sections.append((clean_name(line[1:]), []))
            continue

        m = re.search(r'"([^"]*)"', line)
        title = clean_name(m.group(1)) if m else ""

        script = re.match(r"\$\(.*?/scripts/([\w.-]+)\.py\)", line)
        if script:
            # Komanda za lokalnu skriptu → njen objavljeni URL na sajtu.
            url = f"{BASE_URL}/{script.group(1)}.xml"
        elif line.startswith("$("):
            print(f"preskočeno (nepoznata komanda): {line}", file=sys.stderr)
            continue
        else:
            url = line.split()[0]

        ours = url.startswith(BASE_URL + "/")
        sections[-1][1].append((url, title or url, ours))
    return [s for s in sections if s[1]]


# ---------- 3. OPML i index.html ----------

def make_opml(sections):
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<opml version="2.0">',
           '<head><title>rss.offluencer.com</title></head>',
           '<body>']
    for name, feeds in sections:
        items = [f'<outline type="rss" text={quoteattr(t)} title={quoteattr(t)} '
                 f'xmlUrl={quoteattr(u)}/>' for u, t, _ in feeds]
        if name:
            out.append(f'<outline text={quoteattr(name)} title={quoteattr(name)}>')
            out += ["  " + i for i in items]
            out.append("</outline>")
        else:
            out += items
    out.append("</body></opml>")
    return "\n".join(out) + "\n"


def make_index(sections, template_file):
    e = html.escape
    parts = []
    for name, feeds in sections:
        if name:
            parts.append(f"<h2>{e(name)}</h2>")
        parts.append("<ul>")
        for url, title, ours in feeds:
            badge = ' <span class="badge">skripta</span>' if ours else ""
            parts.append(
                f'<li><span class="title">{e(title)}</span>{badge}'
                f'<br><a href="{e(url)}">{e(url)}</a></li>')
        parts.append("</ul>")

    now = datetime.datetime.now().strftime("%d.%m.%Y. %H:%M")
    page = template_file.read_text(encoding="utf-8")
    return (page.replace("{{FEEDS}}", "\n".join(parts))
                .replace("{{UPDATED}}", e(f"{now} ({TIMEZONE_NOTE})"))
                .replace("{{BASE_URL}}", e(BASE_URL))
                .replace("{{REPO_URL}}", e(REPO_URL)))


# ---------- Glavni dio ----------

def main():
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description="Pravi rss.offluencer.com sajt.")
    parser.add_argument("--newsraft", type=Path,
                        default=Path.home() / "dotfiles/home/.config/newsraft",
                        help="folder sa newsraft 'feeds' fajlom i 'scripts' folderom")
    parser.add_argument("--out", type=Path, default=here / "public",
                        help="gdje se pravi sajt (podrazumijevano: public)")
    args = parser.parse_args()

    args.out.mkdir(parents=True, exist_ok=True)

    failures = run_scripts(args.newsraft / "scripts", args.out)
    sections = read_feeds(args.newsraft / "feeds")

    (args.out / "feeds.opml").write_text(make_opml(sections), encoding="utf-8")
    (args.out / "index.html").write_text(
        make_index(sections, here / "site/index.html"), encoding="utf-8")

    total = sum(len(f) for _, f in sections)
    print(f"✓ gotovo: {total} feedova, {failures} skripti nije uspjelo",
          file=sys.stderr)


if __name__ == "__main__":
    main()
