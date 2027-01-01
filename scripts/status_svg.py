#!/usr/bin/env python3
"""Generate the live status board for the profile README.

Two modes:
  --input metrics.json --out assets/status.svg
      render from a metrics file (used by tests and by the fallback path)
  --fetch --out assets/status.svg [--cache assets/status-metrics.json]
      collect metrics from the GitHub API (GITHUB_TOKEN optional) and the
      CTFtime API, render, and write the metrics JSON next to the SVG. Fields
      that cannot be fetched are taken from the cache file when it exists.

Metrics file format (all keys optional except where noted):
{
  "generated": "2027-01-01",
  "account_created": "2023-05-14" | null,
  "public_repos": 10,
  "pr_total": 5, "pr_merged": 1, "pr_open": 1,
  "ctf": {"team": "The Valkyries", "rating": 86.97, "place": null} | null,
  "last_commit": "2026-12-25",       # date of the most recent commit
  "fall_target": "2027-09-01",        # the date the Fall 2027 countdown points at
  "languages": [["TypeScript", 123456, "#3178c6"], ...]
}
"""
import argparse
import datetime as dt
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

USER = "emixor"
CTFTIME_TEAM = 409256
PANEL = "#0b1621"
PANEL_EDGE = "#1d3d4d"
TEXT = "#e8f4f8"
MUTED = "#9db6c2"
DIM = "#6f8f9d"
TURQUOISE = "#5cf0ff"
GOLD = "#f6c945"
FONT = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"
W = 860
H = 262
PAD = 30

# GitHub linguist colours for the languages that appear in these repositories.
LANG_COLORS = {
    "TypeScript": "#3178c6", "JavaScript": "#f1e05a", "Python": "#3572a5",
    "HTML": "#e34c26", "CSS": "#563d7c", "Shell": "#89e051", "TeX": "#3d6117",
    "Lua": "#000080", "Rust": "#dea584", "Go": "#00add8", "C++": "#f34b7d",
    "C": "#555555", "Dockerfile": "#384d54", "Jupyter Notebook": "#da5b0b",
    "Markdown": "#083fa1", "YAML": "#cb171e", "JSON": "#292929", "Vue": "#41b883",
    "SCSS": "#c6538c", "Prisma": "#2d3748", "Kotlin": "#a97bff", "Swift": "#f05138",
}


def http_json(url, headers=None, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": "emixor-status-board",
                                               "Accept": "application/vnd.github+json",
                                               **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def fetch_metrics(cache):
    m = dict(cache)
    m["generated"] = dt.date.today().isoformat()
    token = os.environ.get("GITHUB_TOKEN")
    headers = {"Authorization": "Bearer " + token} if token else {}

    def attempt(label, fn):
        try:
            value = fn()
            if value is not None:
                m.update(value)
        except (OSError, ValueError, KeyError) as e:   # network, HTTP, JSON and schema failures
            print("skip %s: %s" % (label, e), file=sys.stderr)

    def account():
        d = http_json("https://api.github.com/users/%s" % USER, headers)
        return {"account_created": d["created_at"][:10]}

    def repos():
        # Public repositories of his own: forks are left out, the way search does by default.
        d = http_json("https://api.github.com/users/%s/repos?per_page=100&type=public" % USER, headers)
        langs = {}
        for r in d:
            # Forks are left out, and so is the profile repository itself, which only holds this page.
            if r.get("fork") or r.get("name") == USER:
                continue
            lang = r.get("language") or "Other"
            langs[lang] = langs.get(lang, 0) + 1
        if not langs:
            raise KeyError("no public repositories in the response")
        rows = sorted(langs.items(), key=lambda kv: (-kv[1], kv[0]))
        return {"public_repos": sum(langs.values()),
                "languages": [[k, v, LANG_COLORS.get(k, "#5a7d8c")] for k, v in rows]}

    def pushed():
        # Date of his most recent commit in any repository except this profile one, whose only
        # commits by him are edits to this page. Falls back to the newest push to one of his own
        # public repositories, which skips the profile repository for the same reason.
        try:
            q = urllib.parse.quote("author:%s" % USER)
            d = http_json("https://api.github.com/search/commits?sort=committer-date&order=desc&per_page=10&q=" + q,
                          {**headers, "Accept": "application/vnd.github.cloak-preview+json"})
            for it in d.get("items", []):
                full = (it.get("repository") or {}).get("full_name", "")
                if full.lower() != "%s/%s" % (USER, USER):
                    return {"last_commit": it["commit"]["committer"]["date"][:10]}
            raise KeyError("no commit outside the profile repository")
        except (OSError, ValueError, KeyError, IndexError):
            d = http_json("https://api.github.com/users/%s/repos?per_page=100&sort=pushed&direction=desc"
                          % USER, headers)
            dates = [r["pushed_at"][:10] for r in d
                     if not r.get("fork") and r.get("name") != USER]
            return {"last_commit": max(dates)} if dates else None

    def prs():
        # Only pull requests opened in repositories he does not own count as "sent upstream".
        base = "https://api.github.com/search/issues?per_page=100&q=" + urllib.parse.quote("author:%s is:pr" % USER)
        data = http_json(base, headers)
        if "items" not in data:
            raise KeyError("no items in the search response")
        items = data["items"]
        mine = "/repos/%s/" % USER
        upstream = [it for it in items if mine not in it.get("repository_url", "")]
        return {"pr_total": len(upstream),
                "pr_merged": sum(1 for it in upstream if it.get("pull_request", {}).get("merged_at")),
                "pr_open": sum(1 for it in upstream if it.get("state") == "open")}

    def ctf():
        d = http_json("https://ctftime.org/api/v1/teams/%d/" % CTFTIME_TEAM)
        rating = d.get("rating") or {}
        points = float(rating.get("rating_points") or 0)
        if not points:
            # An answer without rating points keeps the cached rating instead of blanking the tile.
            raise KeyError("no rating points in the CTFtime response")
        return {"ctf": {"team": d.get("name", "The Valkyries"),
                        "rating": points,
                        "place": rating.get("rating_place")}}

    attempt("account", account)
    attempt("repos", repos)
    attempt("last commit", pushed)
    attempt("prs", prs)
    attempt("ctftime", ctf)
    return m


def days_since(day):
    """Whole days between a date string and today, or None."""
    if not day:
        return None
    y, mo, d = (int(x) for x in day[:10].split("-"))
    return (dt.date.today() - dt.date(y, mo, d)).days


def days_until(day):
    """Whole days from today to a date string, never below zero, or None."""
    if not day:
        return None
    y, mo, d = (int(x) for x in day[:10].split("-"))
    return max(0, (dt.date(y, mo, d) - dt.date.today()).days)


def days_on_github(m):
    created = m.get("account_created")
    if not created:
        return None
    y, mo, d = (int(x) for x in created.split("-"))
    return (dt.date.today() - dt.date(y, mo, d)).days


def percent_rows(m, limit=4):
    rows = m.get("languages") or []
    total = sum(r[1] for r in rows)
    if not total:
        return []
    kept = [list(r) for r in rows[:limit]]
    if len(rows) > limit:
        kept.append(["Other", sum(r[1] for r in rows[limit:]), "#5a7d8c"])
    shares = [int(100 * r[1] / total) for r in kept]
    for i in range(100 - sum(shares)):
        shares[i % len(kept)] += 1
    return [[k, p, c] for (k, _, c), p in zip(kept, shares)]


def esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


# Tool logos shown in the stack row: Simple Icons slugs with an optional colour override for
# brands whose own colour is too dark for the panel.
ICON_SPECS = [("typescript", None), ("nextdotjs", "#f4f7f9"), ("react", None), ("tailwindcss", None),
              ("prisma", "#9fd3e6"), ("sqlite", "#5fb4e0"), ("bun", "#f3e9d6"), ("python", None),
              ("docker", None)]


def fetch_icons():
    """Download the icon paths from cdn.simpleicons.org and write icons.json next to this file."""
    import re
    here = os.path.dirname(os.path.abspath(__file__))
    icons = []
    for slug, override in ICON_SPECS:
        url = "https://cdn.simpleicons.org/%s" % slug
        req = urllib.request.Request(url, headers={"User-Agent": "emixor-status-board"})
        with urllib.request.urlopen(req, timeout=20) as r:
            svg = r.read().decode("utf-8")
        d = re.search(r'<path d="([^"]+)"', svg).group(1)
        brand = re.search(r'fill="([^"]+)"', svg).group(1)
        icons.append({"slug": slug, "d": d, "color": override or brand, "brand": brand})
    with open(os.path.join(here, "icons.json"), "w", encoding="utf-8") as f:
        json.dump(icons, f, indent=0)
    return icons


def render(m):
    here = os.path.dirname(os.path.abspath(__file__))
    icon_file = os.path.join(here, "icons.json")
    have_icons = bool(m.get("show_icons", True)) and os.path.exists(icon_file)
    H = 262 if have_icons else 206   # without the stack row the panel is shorter

    # Labels are tuples of lines so long ones wrap instead of colliding with the next figure.
    tiles = [
        [m.get("checks_total"), ("automated checks", "in public repos")],
        [days_on_github(m), ("days on", "GitHub")],
        [days_since(m.get("last_commit")), ("days since", "my last commit")],
        [days_until(m.get("fall_target")), ("days until", "Fall 2027")],
        [m.get("pr_total"), ("pull requests", "sent upstream")],
        [(m.get("ctf") or {}).get("rating"), ("CTFtime", "rating")],
    ]
    tile_w = (W - 2 * PAD) / len(tiles)
    top = 30
    out = []
    out.append('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" width="%d" role="img" '
               'aria-label="@@ARIA@@">' % (W, H, W))
    out.append('<title>Status board, refreshed every six hours from the GitHub and CTFtime APIs</title>')
    out.append('<rect x="0" y="0" width="%d" height="%d" rx="14" fill="%s"/>' % (W, H, PANEL))
    out.append('<g font-family="%s">' % FONT)
    for i, (value, label) in enumerate(tiles):
        cx = PAD + tile_w * i
        shown = "n/a" if value is None else (format(value, ",") if isinstance(value, int)
                                             else ("%.2f" % value if isinstance(value, float) else str(value)))
        out.append('<text x="%.1f" y="%d" font-size="34" font-weight="700" fill="%s" '
                   'style="font-variant-numeric:tabular-nums">%s</text>' % (cx, top + 38, TEXT, esc(shown)))
        for n, line in enumerate(label):
            out.append('<text x="%.1f" y="%d" font-size="12.5" fill="%s">%s</text>' % (cx, top + 60 + 16 * n, MUTED, esc(line)))
        if i:
            out.append('<line x1="%.1f" y1="%d" x2="%.1f" y2="%d" stroke="%s"/>' % (
                cx - 12, top + 8, cx - 12, top + 76, PANEL_EDGE))

    rows = percent_rows(m)
    bar_y = 122
    if rows:
        x = PAD
        for name, share, color in rows:
            seg = (W - 2 * PAD) * share / 100.0
            out.append('<rect x="%.2f" y="%d" width="%.2f" height="10" fill="%s"/>' % (x, bar_y, seg, color))
            x += seg
        counts = {}
        for k, v, _ in (m.get("languages") or []):
            counts["Other" if k not in [r[0] for r in rows] else k] = counts.get(
                "Other" if k not in [r[0] for r in rows] else k, 0) + v
        x = PAD
        for name, share, color in rows:
            if share <= 0:
                continue
            text = "%s %d" % (name, counts.get(name, 0))
            out.append('<circle cx="%.1f" cy="%d" r="4" fill="%s"/>' % (x + 4, bar_y + 24, color))
            out.append('<text x="%.1f" y="%d" font-size="13" fill="%s">%s</text>' % (x + 13, bar_y + 28, MUTED, esc(text)))
            x += 13 + 7.2 * len(text) + 30

    # Stack row: icon paths from icons.json (Simple Icons, CC0) drawn on the panel.
    if have_icons:
        icons = json.load(open(icon_file, encoding="utf-8"))
        out.append('<line x1="%d" y1="170" x2="%d" y2="170" stroke="%s"/>' % (PAD, W - PAD, PANEL_EDGE))
        out.append('<text x="%d" y="196" font-size="12" fill="%s">stack</text>' % (PAD, DIM))
        x = PAD + 62
        for ic in icons:
            out.append('<g transform="translate(%d,176) scale(1.08)"><path d="%s" fill="%s"/></g>'
                       % (x, ic["d"], ic["color"]))
            x += 50

    # Live marker: a small dot that breathes, next to the refresh note.
    note_y = H - 20
    out.append('<circle cx="%d" cy="%d" r="4" fill="%s"><animate attributeName="opacity" values="1;0.25;1" '
               'dur="2.4s" repeatCount="indefinite"/></circle>' % (PAD + 4, note_y - 4, TURQUOISE))
    out.append('<text x="%d" y="%d" font-size="12" fill="%s">live, refreshed every six hours, '
               'updated %s</text>' % (PAD + 16, note_y, DIM, esc(m.get("generated", ""))))
    if m.get("note"):
        out.append('<text x="%d" y="%d" font-size="12" fill="%s" text-anchor="end">%s</text>' % (
            W - PAD, note_y, DIM, esc(m["note"])))
    out.append('</g>')
    out.append('<rect x="0.5" y="0.5" width="%d" height="%d" rx="14" fill="none" stroke="%s"/>' % (W - 1, H - 1, PANEL_EDGE))
    out.append('</svg>')
    figures = ", ".join("%s %s" % (v, " ".join(lab)) for v, lab in tiles if v is not None)
    counts = {}
    for k, v, _ in (m.get("languages") or []):
        shown = [r[0] for r in percent_rows(m)]
        counts[k if k in shown else "Other"] = counts.get(k if k in shown else "Other", 0) + v
    langs = ", ".join("%s %d" % (n, counts.get(n, 0)) for n, _, _ in percent_rows(m) if counts.get(n))
    return "\n".join(out).replace("@@ARIA@@", esc("Live status: %s. Primary language of each public repository: %s." % (figures, langs)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input")
    ap.add_argument("--fetch", action="store_true")
    ap.add_argument("--fetch-icons", action="store_true", help="download the tool logos before drawing")
    ap.add_argument("--cache")
    ap.add_argument("--out", required=True)
    ap.add_argument("--metrics-out")
    a = ap.parse_args()
    cache = {}
    if a.cache and os.path.exists(a.cache):
        cache = json.load(open(a.cache, encoding="utf-8"))
    if a.fetch_icons:
        try:
            fetch_icons()
        except OSError as e:
            print("skip icons: %s" % e, file=sys.stderr)
    if a.fetch:
        m = fetch_metrics(cache)
    elif a.input:
        m = json.load(open(a.input, encoding="utf-8"))
    else:
        sys.exit("give --fetch or --input")
    with open(a.out, "w", encoding="utf-8") as f:
        f.write(render(m))
    target = a.metrics_out or a.cache
    if target:
        with open(target, "w", encoding="utf-8") as f:
            json.dump(m, f, indent=1, sort_keys=True)
    print("wrote %s (%d bytes)" % (a.out, os.path.getsize(a.out)))


if __name__ == "__main__":
    main()
