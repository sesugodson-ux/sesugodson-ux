#!/usr/bin/env python3
"""
Render the GitHub profile README as a stack of animated SVG cards.

    python scripts/render_cards.py            # animated cards  -> cards/  (+ README.md)
    STATIC=1 python scripts/render_cards.py   # final frame     -> preview/ (never committed)

Every card is a self-contained SVG meant to be shown through an <img> tag, so it
only uses what works there: one inline <style> block (CSS keyframes), SMIL
<animate> elements, and fonts subset to the characters actually used and embedded
as base64 WOFF data URIs. No scripts, no external requests.

Reduced motion: every CSS animation is switched off, and the purely decorative
SMIL pieces live in `.smil` groups that are hidden, so the card is already in its
final state. STATIC=1 renders that same final frame without any animation at all.

Data comes from data/stats.json, refreshed daily by scripts/fetch_stats.py.
"""
from __future__ import annotations

import base64
import datetime as dt
import html
import io
import json
import math
import os
import random
import re
import sys
import tarfile
import urllib.request
from pathlib import Path

try:
    from fontTools import subset
    from fontTools.ttLib import TTFont
except ImportError:  # pragma: no cover
    sys.exit("fonttools is required:  pip install fonttools")

# ─────────────────────────────── CONFIG: edit me ────────────────────────────────
USERNAME = "sesugodson-ux"
NAME = "Godson S"
TAGLINE = "Final-year BCA student and founder of Gocia Tech Solutions, building web apps with React and Supabase."
STACK = ["React", "Supabase", "Tailwind", "Vite", "Vercel"]

# Three tiles shown in a row. `href` is used by the README, not by the SVG.
TILES = [
    dict(key="projects", icon="folder", title="Projects", sub="Browse my repositories",
         href=f"https://github.com/{USERNAME}?tab=repositories"),
    dict(key="work", icon="mail", title="Work with me", sub="Gocia Tech Solutions",
         href="mailto:gociatechsolutions@gmail.com"),
    dict(key="follow", icon="user", title="Follow along", sub="New projects as they ship",
         href=f"https://github.com/{USERNAME}?tab=followers"),
]

FEATURED: list[str] = []   # repo names to feature; empty = your pinned repos
MAX_REPOS = 4

THEME = dict(
    page="#0d1117",
    card="#101318",
    border="#252b34",
    text="#f4f4f5",
    muted="#a1a1aa",
    dim="#71717a",
    accent=os.environ.get("ACCENT", "#34d399"),  # emerald; try #3b82f6 for blue
)

# Start offsets (seconds) so the page plays top to bottom.
T_HERO, T_TILES, T_STATS, T_REPOS, T_STEP = 0.0, 0.9, 1.6, 2.4, 0.3
# ────────────────────────────────────────────────────────────────────────────────

STATIC = os.environ.get("STATIC") == "1"
ANIMATE = not STATIC
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / ("preview" if STATIC else "cards")
DATA = ROOT / "data" / "stats.json"
FONT_DIR = ROOT / "assets" / "fonts"

FONT_FILES = {
    ("inter", 400): "inter-latin-400-normal.woff",
    ("inter", 600): "inter-latin-600-normal.woff",
    ("inter", 700): "inter-latin-700-normal.woff",
    ("mono", 400): "jetbrains-mono-latin-400-normal.woff",
    ("mono", 600): "jetbrains-mono-latin-600-normal.woff",
}
FAMILY = {"inter": "Inter", "mono": "JetBrains Mono"}
STACKS = {
    "inter": "'Inter',-apple-system,'Segoe UI',Helvetica,Arial,sans-serif",
    "mono": "'JetBrains Mono',ui-monospace,SFMono-Regular,Menlo,Consolas,monospace",
}
FONT_PACKAGES = ["@fontsource/inter", "@fontsource/jetbrains-mono"]


# ───────────────────────────── colour helpers ─────────────────────────────
def _rgb(h: str):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def mix(a: str, b: str, t: float) -> str:
    ra, rb = _rgb(a), _rgb(b)
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * t) for x, y in zip(ra, rb))


ACCENT = THEME["accent"]
ACCENT_DEEP = mix(ACCENT, "#000000", 0.38)
LEVELS = ["#1a1f27"] + [mix("#1a1f27", ACCENT, t) for t in (0.32, 0.56, 0.8, 1.0)]


# ─────────────────────────────── fonts ───────────────────────────────
def fetch_fonts() -> None:
    """Download the Inter / JetBrains Mono latin WOFF files from the @fontsource packages."""
    FONT_DIR.mkdir(parents=True, exist_ok=True)
    wanted = set(FONT_FILES.values())
    for pkg in FONT_PACKAGES:
        meta = json.load(urllib.request.urlopen(f"https://registry.npmjs.org/{pkg}/latest", timeout=60))
        blob = urllib.request.urlopen(meta["dist"]["tarball"], timeout=120).read()
        with tarfile.open(fileobj=io.BytesIO(blob)) as tar:
            for m in tar.getmembers():
                base = os.path.basename(m.name)
                if base in wanted and "/files/" in m.name:
                    (FONT_DIR / base).write_bytes(tar.extractfile(m).read())
                    print("  font", base)


_fonts: dict = {}


def _font(fk: str, w: int):
    key = (fk, w)
    if key not in _fonts:
        path = FONT_DIR / FONT_FILES[key]
        if not path.exists():
            print("Fonts missing, fetching from npm ...")
            fetch_fonts()
        tt = TTFont(str(path))
        _fonts[key] = (tt, tt.getBestCmap(), tt["hmtx"], tt["head"].unitsPerEm)
    return _fonts[key]


def tw(txt: str, fk: str, w: int, size: float, tracking: float = 0.0) -> float:
    """Width of `txt` in px (advance widths; close enough for layout and wrapping)."""
    _, cmap, hmtx, upm = _font(fk, w)
    total = sum(hmtx[cmap[ord(c)]][0] if ord(c) in cmap else upm * 0.6 for c in txt)
    return total * size / upm + tracking * len(txt)


def clean(txt: str, fk: str = "inter", w: int = 400) -> str:
    """Drop characters the embedded font cannot draw (emoji etc.) and tidy quotes."""
    _, cmap, _, _ = _font(fk, w)
    txt = txt.replace("'", "\u2019")
    return re.sub(r"\s+", " ", "".join(c for c in txt if ord(c) in cmap or c.isspace())).strip()


def subset_font(fk: str, w: int, chars: str) -> str:
    opts = subset.Options()
    opts.layout_features = ["kern", "liga", "calt", "tnum", "zero"]
    opts.hinting = False
    opts.desubroutinize = True
    opts.notdef_outline = False
    opts.glyph_names = False
    opts.name_IDs = [1, 2]
    font = TTFont(str(FONT_DIR / FONT_FILES[(fk, w)]))
    sub = subset.Subsetter(opts)
    sub.populate(text=chars + " ")
    sub.subset(font)
    font.flavor = "woff"
    buf = io.BytesIO()
    font.save(buf)
    return base64.b64encode(buf.getvalue()).decode()


# ───────────────────────────── SVG scaffolding ─────────────────────────────
def esc(s: str) -> str:
    return html.escape(s, quote=True)


def A(cls: str, delay: float):
    """An animation spec; None in STATIC mode so no animation is emitted at all."""
    return (cls, round(delay, 2)) if ANIMATE else None


def smil(inner: str) -> str:
    """Decorative SMIL, grouped so reduced-motion CSS can hide it. Omitted in STATIC."""
    return f'<g class="smil">{inner}</g>' if ANIMATE else ""


def cattrs(base: str = "", anim=None) -> str:
    classes = " ".join(c for c in (base, anim[0] if anim else "") if c)
    out = f' class="{classes}"' if classes else ""
    if anim:
        out += f' style="--d:{anim[1]}s"'
    return out


ICONS = {  # 24x24 stroke icons (Lucide, ISC licence)
    "folder": '<path d="M4 20h16a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.93a2 2 0 0 1-1.66-.9l-.82-1.2A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13c0 1.1.9 2 2 2Z"/>',
    "mail": '<rect width="20" height="16" x="2" y="4" rx="2"/><path d="m22 7-8.97 5.7a1.94 1.94 0 0 1-2.06 0L2 7"/>',
    "user": '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M19 8v6M22 11h-6"/>',
    "star": '<polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/>',
    "fork": '<circle cx="12" cy="18" r="3"/><circle cx="6" cy="6" r="3"/><circle cx="18" cy="6" r="3"/><path d="M18 9v2c0 .6-.4 1-1 1H7c-.6 0-1-.4-1-1V9M12 12v3"/>',
    "arrow": '<path d="M7 7h10v10M7 17 17 7"/>',
    "book": '<path d="M4 19.5v-15A2.5 2.5 0 0 1 6.5 2H20v20H6.5a2.5 2.5 0 0 1 0-5H20"/>',
    "flame": '<path d="M8.5 14.5A2.5 2.5 0 0 0 11 12c0-1.38-.5-2-1-3-1.07-2.14-.22-4.05 2-6 .5 2.5 2 4.9 4 6.5 2 1.6 3 3.5 3 5.5a7 7 0 1 1-14 0c0-1.15.43-2.29 1-3a2.5 2.5 0 0 0 2.5 2.5z"/>',
    "calendar": '<path d="M8 2v4M16 2v4"/><rect width="18" height="18" x="3" y="4" rx="2"/><path d="M3 10h18"/>',
    "zap": '<polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/>',
}


def icon(name: str, x: float, y: float, size: float, color: str, sw: float = 2, extra: str = "") -> str:
    k = size / 24
    return (f'<g transform="translate({x:g} {y:g}) scale({k:.4f})" fill="none" stroke="{color}" '
            f'stroke-width="{sw}" stroke-linecap="round" stroke-linejoin="round"{extra}>{ICONS[name]}</g>')


class Doc:
    def __init__(self, name: str, w: int, h: int, title: str, desc: str = ""):
        self.name, self.w, self.h, self.title, self.desc = name, w, h, title, desc
        self.defs: list[str] = []
        self.body: list[str] = []
        self.used: dict = {}

    def add(self, s: str) -> None:
        self.body.append(s)

    def text(self, x, y, s, fk="inter", w=400, size=16, fill=None, anchor="start",
             tracking=0.0, anim=None, opacity=None) -> str:
        s = clean(s, fk, w)
        self.used.setdefault((fk, w), set()).update(s)
        a = f' text-anchor="{anchor}"' if anchor != "start" else ""
        t = f' letter-spacing="{tracking:g}"' if tracking else ""
        o = f' opacity="{opacity}"' if opacity is not None else ""
        return (f'<text x="{x:g}" y="{y:g}"{cattrs("i" if fk == "inter" else "m", anim)} '
                f'font-weight="{w}" font-size="{size:g}" fill="{fill or THEME["text"]}"{a}{t}{o}>{esc(s)}</text>')

    def card_bg(self, glow: bool = False) -> None:
        r = 16
        self.defs.append(f'<clipPath id="clip"><rect width="{self.w}" height="{self.h}" rx="{r}"/></clipPath>')
        self.add(f'<rect width="{self.w}" height="{self.h}" rx="{r}" fill="{THEME["card"]}"/>')
        if glow:
            self.defs.append(
                f'<radialGradient id="glow" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" '
                f'gradientTransform="translate(120 20) rotate(25) scale(560 340)">'
                f'<stop stop-color="{ACCENT}" stop-opacity=".20"/><stop offset="1" stop-color="{ACCENT}" stop-opacity="0"/></radialGradient>'
                f'<pattern id="dots" width="22" height="22" patternUnits="userSpaceOnUse"><circle cx="2" cy="2" r="1" fill="#fff" fill-opacity=".10"/></pattern>'
                f'<linearGradient id="fadeR" x1="0" x2="1"><stop stop-color="#fff"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></linearGradient>'
                f'<mask id="dotmask"><rect width="{self.w}" height="{self.h}" fill="url(#fadeR)"/></mask>')
            self.add(f'<rect width="{self.w}" height="{self.h}" rx="{r}" fill="url(#glow)"/>')
            self.add(f'<rect width="{self.w}" height="{self.h}" rx="{r}" fill="url(#dots)" mask="url(#dotmask)"/>')

    def card_border(self) -> None:
        self.add(f'<rect x=".5" y=".5" width="{self.w - 1}" height="{self.h - 1}" rx="15.5" fill="none" stroke="{THEME["border"]}"/>')

    def glint(self, begin: float, dur: float = 1.6, repeat: bool = False) -> None:
        """A light streak running along the top edge (SMIL, decorative)."""
        if not ANIMATE:
            return
        self.defs.append(
            f'<linearGradient id="glint"><stop stop-color="{ACCENT}" stop-opacity="0"/>'
            f'<stop offset=".5" stop-color="{ACCENT}"/><stop offset="1" stop-color="{ACCENT}" stop-opacity="0"/></linearGradient>')
        rep = ' repeatCount="indefinite"' if repeat else ' fill="freeze"'
        self.add(smil(
            f'<g clip-path="url(#clip)"><rect x="-240" y="0" width="240" height="2" fill="url(#glint)">'
            f'<animateTransform attributeName="transform" type="translate" from="0 0" to="{self.w + 240} 0" '
            f'dur="{dur}s" begin="{begin:g}s"{rep}/></rect></g>'))

    def render(self) -> str:
        faces = []
        for (fk, w), chars in sorted(self.used.items()):
            data = subset_font(fk, w, "".join(sorted(chars)))
            faces.append(f"@font-face{{font-family:'{FAMILY[fk]}';font-weight:{w};font-style:normal;"
                         f"src:url(data:font/woff;base64,{data}) format('woff')}}")
        css = "".join(faces)
        css += f".i{{font-family:{STACKS['inter']}}}.m{{font-family:{STACKS['mono']}}}"
        if ANIMATE:
            css += (
                ".rise,.fade,.grow,.pop,.draw{animation-duration:.8s;animation-timing-function:cubic-bezier(.2,.7,.2,1);"
                "animation-delay:var(--d,0s);animation-fill-mode:both;transform-box:fill-box}"
                ".rise{animation-name:rise}.fade{animation-name:fade}.grow{animation-name:grow;transform-origin:50% 100%}"
                ".pop{animation-name:pop;transform-origin:50% 50%}.draw{animation-name:draw;stroke-dasharray:1}"
                "@keyframes rise{from{opacity:0;transform:translateY(12px)}}"
                "@keyframes fade{from{opacity:0}}"
                "@keyframes grow{from{transform:scaleY(0)}}"
                "@keyframes pop{from{opacity:0;transform:scale(.55)}}"
                "@keyframes draw{from{stroke-dashoffset:1}}"
                "@media (prefers-reduced-motion:reduce){*{animation:none!important}.smil{display:none}}")
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" '
                f'viewBox="0 0 {self.w} {self.h}" role="img" aria-label="{esc(self.title)}">'
                f'<title>{esc(self.title)}</title>'
                + (f'<desc>{esc(self.desc)}</desc>' if self.desc else "")
                + f'<style>{css}</style><defs>{"".join(self.defs)}</defs>'
                + "".join(self.body) + "</svg>")


# ───────────────────────────────── data ─────────────────────────────────
def load_data() -> dict:
    if DATA.exists():
        d = json.loads(DATA.read_text())
        d["demo"] = False
        return d
    print(f"! {DATA.relative_to(ROOT)} not found: rendering SAMPLE data. "
          f"Run scripts/fetch_stats.py (needs GITHUB_TOKEN) or let the Action create it.")
    rnd = random.Random(7)
    end = dt.date.today()
    days = []
    for i in range(364, -1, -1):
        d = end - dt.timedelta(days=i)
        base = 0 if d.weekday() >= 5 and rnd.random() < .6 else rnd.choice([0, 1, 2, 3, 5, 8])
        if rnd.random() < .06:
            base += rnd.randint(8, 18)
        if i < 9:
            base = max(base, 1)
        days.append({"date": d.isoformat(), "count": base})
    repos = [
        dict(name="classroom-manager", description="Classroom management system built with React and Supabase: attendance, marks and timetables.",
             url=f"https://github.com/{USERNAME}/classroom-manager", stars=12, forks=3, language="JavaScript", color="#f1e05a", pushed=end.isoformat()),
        dict(name="lyrics-hub", description="Worship lyrics site in Tamil, Tanglish and English with an admin CMS.",
             url=f"https://github.com/{USERNAME}/lyrics-hub", stars=7, forks=1, language="TypeScript", color="#3178c6", pushed=end.isoformat()),
        dict(name="booking-landing", description="Landing page with one-tap WhatsApp booking.",
             url=f"https://github.com/{USERNAME}/booking-landing", stars=4, forks=0, language="JavaScript", color="#f1e05a", pushed=end.isoformat()),
        dict(name="letterhead-pdf", description="Billing and letterhead PDF generator in a single HTML file.",
             url=f"https://github.com/{USERNAME}/letterhead-pdf", stars=2, forks=0, language="HTML", color="#e34c26", pushed=end.isoformat()),
    ]
    return {"login": USERNAME, "days": days, "repos": repos, "demo": True}


def pick_repos(data: dict) -> list[dict]:
    repos = data.get("repos", [])
    if FEATURED:
        by = {r["name"].lower(): r for r in repos}
        chosen = [by[n.lower()] for n in FEATURED if n.lower() in by]
        missing = [n for n in FEATURED if n.lower() not in by]
        if missing:
            print("! FEATURED repos not in stats.json (add them to fetch_stats.py EXTRA_REPOS):", ", ".join(missing))
        return chosen[:MAX_REPOS]
    pinned = [r for r in repos if r.get("pinned")]
    return (pinned or repos)[:MAX_REPOS]


def summarise(days: list[dict]) -> dict:
    days = sorted(days, key=lambda d: d["date"])
    cur = 0
    seq = days[:]
    if seq and seq[-1]["count"] == 0:       # today may not have a commit yet
        seq = seq[:-1]
    for d in reversed(seq):
        if d["count"] > 0:
            cur += 1
        else:
            break
    longest = run = 0
    for d in days:
        run = run + 1 if d["count"] > 0 else 0
        longest = max(longest, run)
    busiest = max(days, key=lambda d: d["count"])
    months: dict = {}
    for d in days:
        y, m = int(d["date"][:4]), int(d["date"][5:7])
        months[(y, m)] = months.get((y, m), 0) + d["count"]
    keys = sorted(months)[-12:]
    return dict(
        days=days, current=cur, longest=longest,
        active=sum(1 for d in days if d["count"] > 0), span=len(days),
        busiest=busiest, total=sum(d["count"] for d in days),
        months=[(dt.date(y, m, 1), months[(y, m)]) for y, m in keys],
    )


def fmt_date(iso: str, year: bool = True) -> str:
    d = dt.date.fromisoformat(iso[:10])
    return f"{d.strftime('%b')} {d.day}" + (f", {d.year}" if year else "")


# ───────────────────────────────── cards ─────────────────────────────────
def card_hero() -> Doc:
    W, H = 900, 280
    d = Doc("hero", W, H, f"{NAME}: {TAGLINE}")
    d.card_bg(glow=True)
    # faint </> motif on the right instead of a portrait
    d.add(d.text(868, 238, "</>", "mono", 600, 230, ACCENT, "end", opacity=.07, anim=A("fade", T_HERO + .2)))
    # label row
    ly = 62
    d.add(f'<circle cx="58" cy="{ly - 5}" r="4.5" fill="{ACCENT}"/>')
    d.add(smil(f'<circle cx="58" cy="{ly - 5}" r="4.5" fill="none" stroke="{ACCENT}">'
               f'<animate attributeName="r" values="4.5;12;4.5" dur="2.6s" repeatCount="indefinite"/>'
               f'<animate attributeName="opacity" values=".7;0;.7" dur="2.6s" repeatCount="indefinite"/></circle>'))
    d.add(d.text(76, ly, f"~/{USERNAME}", "mono", 400, 15, T_MUTED(), tracking=.3, anim=A("rise", T_HERO + .1)))
    # name, one letter at a time
    size, track = 78, -2.0
    x = 56.0
    for i, ch in enumerate(NAME):
        adv = tw(ch, "inter", 700, size, track)
        if ch != " ":
            fill = ACCENT if i == len(NAME) - 1 else THEME["text"]
            d.add(d.text(x, 150, ch, "inter", 700, size, fill, anim=A("rise", T_HERO + .25 + i * .06)))
        x += adv
    d.add(smil(f'<rect x="{x + 6:g}" y="96" width="10" height="64" rx="2" fill="{ACCENT}">'
               f'<animate attributeName="opacity" values="1;1;0;0;1" keyTimes="0;.5;.5;.95;1" dur="1.1s" repeatCount="indefinite"/></rect>'))
    # tagline (single line, must fit)
    tsize = 19
    tag = clean(TAGLINE)
    while tw(tag, "inter", 400, tsize) > 780 and tsize > 14:
        tsize -= .5
    d.add(d.text(58, 192, tag, "inter", 400, tsize, THEME["muted"], anim=A("rise", T_HERO + .85)))
    # stack chips
    cx = 58.0
    for i, s in enumerate(STACK):
        w = tw(s, "mono", 400, 13) + 26
        g = (f'<rect x="{cx:g}" y="218" width="{w:.1f}" height="30" rx="15" fill="{ACCENT}" fill-opacity=".08" stroke="{ACCENT}" stroke-opacity=".35"/>'
             + d.text(cx + w / 2, 238, s, "mono", 400, 13, ACCENT, "middle"))
        d.add(f'<g{cattrs("", A("pop", T_HERO + 1.0 + i * .08))}>{g}</g>')
        cx += w + 10
    d.glint(T_HERO + .2, 3.2, repeat=False)
    d.card_border()
    return d


def T_MUTED() -> str:
    return THEME["muted"]


def card_tile(i: int, t: dict) -> Doc:
    W, H = 300, 110
    b = T_TILES + i * .14
    d = Doc(f"tile-{t['key']}", W, H, f"{t['title']}: {t['sub']}")
    d.card_bg()
    d.add(f'<g{cattrs("", A("pop", b + .15))}><rect x="22" y="33" width="44" height="44" rx="12" fill="{ACCENT}" fill-opacity=".10" stroke="{ACCENT}" stroke-opacity=".35"/>'
          + icon(t["icon"], 33, 44, 22, ACCENT) + "</g>")
    d.add(smil(f'<rect x="22" y="33" width="44" height="44" rx="12" fill="none" stroke="{ACCENT}">'
               f'<animate attributeName="opacity" values="0;.55;0" dur="3s" begin="{b + 1:.2f}s" repeatCount="indefinite"/></rect>'))
    d.add(d.text(82, 51, t["title"], "inter", 600, 17, anim=A("rise", b + .2)))
    d.add(d.text(82, 73, t["sub"], "inter", 400, 12.5, THEME["muted"], anim=A("rise", b + .3)))
    d.add(f'<g{cattrs("", A("fade", b + .45))}>{icon("arrow", 268, 20, 16, THEME["dim"])}</g>')
    d.glint(b + .1, 1.4)
    d.card_border()
    return d


def card_activity(s: dict) -> Doc:
    W, H = 900, 360
    b = T_STATS
    d = Doc("activity", W, H, "Contributions per month, current streak, active days and busiest day")
    d.card_bg()
    d.add(d.text(36, 46, "Activity", "inter", 600, 18, anim=A("rise", b)))
    first, last = s["months"][0][0], s["months"][-1][0]
    d.add(d.text(864, 46, f"{first.strftime('%b %Y')} to {last.strftime('%b %Y')} · {sum(v for _, v in s['months']):,} contributions",
                 "mono", 400, 12, THEME["dim"], "end", anim=A("fade", b + .1)))
    # stat blocks
    busiest = s["busiest"]
    stats = [
        ("flame", "CURRENT STREAK", f"{s['current']}", "days" if s["current"] != 1 else "day", f"longest {s['longest']} days"),
        ("calendar", "ACTIVE DAYS", f"{s['active']}", f"of {s['span']}", f"{round(100 * s['active'] / max(s['span'], 1))}% of days with a contribution"),
        ("zap", "BUSIEST DAY", f"{busiest['count']}", "contributions", fmt_date(busiest["date"])),
    ]
    colw = (W - 72) / 3
    for i, (ic, lab, val, unit, sub) in enumerate(stats):
        x = 36 + i * colw + (24 if i else 0)
        t0 = b + .2 + i * .14
        g = (icon(ic, x, 74, 18, ACCENT)
             + d.text(x + 28, 88, lab, "mono", 400, 11.5, THEME["dim"], tracking=1)
             + d.text(x, 130, val, "inter", 700, 40, THEME["text"])
             + d.text(x + tw(val, "inter", 700, 40) + 8, 130, unit, "inter", 400, 15, THEME["muted"])
             + d.text(x, 154, sub, "inter", 400, 13, THEME["muted"]))
        d.add(f'<g{cattrs("", A("rise", t0))}>{g}</g>')
        if i:
            d.add(f'<line x1="{36 + i * colw:g}" y1="72" x2="{36 + i * colw:g}" y2="158" stroke="{THEME["border"]}"/>')
    d.add(f'<line x1="36" y1="178" x2="864" y2="178" stroke="{THEME["border"]}"/>')
    # bar chart
    vals = [v for _, v in s["months"]]
    vmax = max(max(vals), 1)
    mag = 10 ** math.floor(math.log10(vmax))
    nice = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= vmax)
    x0, x1, top, base_y = 70, 864, 206, 316
    ch = base_y - top
    d.defs.append(f'<linearGradient id="bar" x1="0" y1="0" x2="0" y2="1"><stop stop-color="{ACCENT}"/><stop offset="1" stop-color="{ACCENT_DEEP}"/></linearGradient>')
    for frac in (0, .5, 1):
        y = base_y - ch * frac
        d.add(f'<line x1="{x0}" y1="{y:g}" x2="{x1}" y2="{y:g}" stroke="{THEME["border"]}" stroke-dasharray="{"0" if frac == 0 else "3 5"}"/>')
        d.add(d.text(x0 - 10, y + 4, f"{round(nice * frac):,}", "mono", 400, 11, THEME["dim"], "end"))
    slot = (x1 - x0) / len(vals)
    peak = vals.index(max(vals))
    for i, ((m, v), _) in enumerate(zip(s["months"], vals)):
        cx = x0 + slot * (i + .5)
        bh = max(ch * v / nice, 3)
        bw = 34
        delay = b + .55 + i * .06
        hot = i == peak and v > 0
        fill = "url(#bar)" if hot else ACCENT
        op = "" if hot else ' fill-opacity=".42"'
        d.add(f'<rect{cattrs("", A("grow", delay))} x="{cx - bw / 2:g}" y="{base_y - bh:g}" width="{bw}" height="{bh:g}" rx="6" fill="{fill}"{op}/>')
        d.add(d.text(cx, base_y - bh - 9, f"{v:,}", "mono", 600 if hot else 400, 11.5, ACCENT if hot else THEME["muted"], "middle", anim=A("fade", delay + .5)))
        d.add(d.text(cx, base_y + 22, m.strftime("%b"), "mono", 400, 11.5, THEME["muted"] if hot else THEME["dim"], "middle", anim=A("fade", delay)))
    d.glint(b + .1, 1.8)
    d.card_border()
    return d


def wrap(txt: str, fk: str, w: int, size: float, maxw: float, lines: int) -> list[str]:
    words, out, cur = txt.split(), [], ""
    for i, word in enumerate(words):
        trial = (cur + " " + word).strip()
        if tw(trial, fk, w, size) <= maxw:
            cur = trial
            continue
        out.append(cur)
        cur = word
        if len(out) == lines - 1:
            cur = " ".join(words[i:])
            break
    out.append(cur)
    out = [l for l in out if l][:lines]
    if out and tw(out[-1], fk, w, size) > maxw or (len(out) == lines and " ".join(out) != txt):
        last = out[-1]
        while last and tw(last + "\u2026", fk, w, size) > maxw:
            last = last[:-1]
        out[-1] = last.rstrip() + "\u2026"
    return out


def card_repo(r: dict, i: int, b: float) -> Doc:
    W, H = 900, 150
    d = Doc(f"repo-{re.sub(r'[^A-Za-z0-9._-]', '-', r['name'])}", W, H, f"{r['name']}: {r.get('description') or 'repository'}")
    d.card_bg()
    d.add(f'<rect{cattrs("", A("grow", b))} x="0" y="28" width="4" height="94" rx="2" fill="{ACCENT}"/>')
    d.add(f'<g{cattrs("", A("rise", b + .1))}>{icon("book", 36, 28, 20, ACCENT)}'
          + d.text(64, 45, r["name"], "mono", 600, 19, ACCENT) + "</g>")
    badge = "Public"
    bw = tw(badge, "mono", 400, 11) + 18
    nx = 64 + tw(clean(r["name"], "mono", 600), "mono", 600, 19) + 14
    d.add(f'<g{cattrs("", A("fade", b + .25))}><rect x="{nx:g}" y="30" width="{bw:.1f}" height="21" rx="10.5" fill="none" stroke="{THEME["border"]}"/>'
          + d.text(nx + bw / 2, 44.5, badge, "mono", 400, 11, THEME["dim"], "middle") + "</g>")
    d.add(f'<g{cattrs("", A("fade", b + .4))}>{icon("arrow", 842, 28, 20, THEME["dim"])}</g>')
    desc = clean(r.get("description") or "No description yet.")
    lines = wrap(desc, "inter", 400, 15, 790, 2)
    d.add(f'<g{cattrs("", A("rise", b + .2))}>'
          + "".join(d.text(36, 76 + k * 22, ln, "inter", 400, 15, THEME["muted"]) for k, ln in enumerate(lines)) + "</g>")
    # meta row
    my, x = 123, 36.0
    parts = []
    if r.get("language"):
        parts.append(f'<circle cx="{x + 5:g}" cy="{my - 4}" r="5" fill="{r.get("color") or ACCENT}"/>')
        parts.append(d.text(x + 16, my, r["language"], "inter", 400, 13, THEME["muted"]))
        x += 16 + tw(clean(r["language"]), "inter", 400, 13) + 24
    for key, label in (("stars", "star"), ("forks", "fork")):
        n = f'{int(r.get(key, 0)):,}'
        parts.append(icon(label, x, my - 13, 15, THEME["dim"], 2))
        parts.append(d.text(x + 21, my, n, "inter", 400, 13, THEME["muted"]))
        x += 21 + tw(n, "inter", 400, 13) + 24
    if r.get("pushed"):
        parts.append(d.text(864, my, f"Updated {fmt_date(r['pushed'])}", "inter", 400, 12.5, THEME["dim"], "end"))
    d.add(f'<g{cattrs("", A("fade", b + .5))}>{"".join(parts)}</g>')
    d.glint(b + .3, 1.5)
    d.card_border()
    return d


def card_graph(s: dict, b: float) -> Doc:
    W, H = 900, 240
    d = Doc("contributions", W, H, "Contribution graph for the last year")
    d.card_bg()
    d.add(d.text(36, 46, "Contribution graph", "inter", 600, 18, anim=A("rise", b)))
    d.add(d.text(864, 46, f"{s['total']:,} contributions in the last year", "mono", 400, 12, THEME["dim"], "end", anim=A("fade", b + .1)))
    days = s["days"]
    first = dt.date.fromisoformat(days[0]["date"])
    lead = (first.weekday() + 1) % 7            # Sunday-first rows, like GitHub
    nonzero = sorted(x["count"] for x in days if x["count"] > 0)
    q = [nonzero[int(len(nonzero) * p)] for p in (.25, .5, .75)] if nonzero else [1, 2, 3]
    cell, gap = 13, 3
    ncols = (lead + len(days) + 6) // 7
    gx, gy = (W - (ncols * (cell + gap) - gap)) / 2, 84
    cols: dict = {}
    month_marks: dict = {}
    for n, x in enumerate(days):
        col, row = divmod(n + lead, 7)
        dd = dt.date.fromisoformat(x["date"])
        c = x["count"]
        lvl = 0 if c == 0 else 1 + (c > q[0]) + (c > q[1]) + (c > q[2])
        cols.setdefault(col, []).append(
            f'<rect x="{gx + col * (cell + gap):.1f}" y="{gy + row * (cell + gap)}" width="{cell}" height="{cell}" rx="3" fill="{LEVELS[lvl]}"/>')
        if dd.day <= 7 and row == 0 or (n == 0):
            month_marks.setdefault((dd.year, dd.month), col)
    for col in sorted(cols):
        d.add(f'<g{cattrs("", A("fade", b + .25 + col * .028))}>{"".join(cols[col])}</g>')
    last_col = max(cols)
    mlast = -99
    for (y, m), col in sorted(month_marks.items(), key=lambda kv: kv[1]):
        if col - mlast < 3:
            continue
        mlast = col
        d.add(d.text(gx + col * (cell + gap), 70, dt.date(y, m, 1).strftime("%b"), "mono", 400, 11, THEME["dim"], anim=A("fade", b + .2)))
    # today marker (decorative SMIL)
    lr = (len(days) - 1 + lead) % 7
    d.add(smil(f'<rect x="{gx + last_col * (cell + gap) - 2:.1f}" y="{gy + lr * (cell + gap) - 2}" width="{cell + 4}" height="{cell + 4}" rx="5" '
               f'fill="none" stroke="{ACCENT}" stroke-width="1.5"><animate attributeName="opacity" values="1;.15;1" dur="2.2s" repeatCount="indefinite"/></rect>'))
    # legend
    lx = 864 - (5 * (cell + 4)) - 36
    d.add(d.text(lx - 8, 222, "Less", "mono", 400, 11, THEME["dim"], "end", anim=A("fade", b + 1.6)))
    for k in range(5):
        d.add(f'<rect{cattrs("", A("pop", b + 1.6 + k * .06))} x="{lx + k * (cell + 4):g}" y="212" width="{cell}" height="{cell}" rx="3" fill="{LEVELS[k]}"/>')
    d.add(d.text(lx + 5 * (cell + 4) + 4, 222, "More", "mono", 400, 11, THEME["dim"], anim=A("fade", b + 1.6)))
    d.glint(b + .1, 1.8)
    d.card_border()
    return d


# ───────────────────────────── README + preview ─────────────────────────────
def write_readme(repos: list[dict]) -> None:
    rows = [
        f'<p align="center"><img src="cards/hero.svg" width="100%" alt="{esc(NAME)}: {esc(TAGLINE)}"></p>',
        '<p align="center">\n' + "\n".join(
            f'<a href="{esc(t["href"])}"><img src="cards/tile-{t["key"]}.svg" width="32.5%" alt="{esc(t["title"])}: {esc(t["sub"])}"></a>'
            for t in TILES) + "\n</p>",
        '<p align="center"><img src="cards/activity.svg" width="100%" alt="Contributions per month, current streak, active days and busiest day"></p>',
    ]
    for r in repos:
        n = re.sub(r"[^A-Za-z0-9._-]", "-", r["name"])
        rows.append(f'<p align="center"><a href="{esc(r["url"])}"><img src="cards/repo-{n}.svg" width="100%" alt="Repository {esc(r["name"])}"></a></p>')
    rows.append('<p align="center"><img src="cards/contributions.svg" width="100%" alt="Contribution graph for the last year"></p>')
    (ROOT / "README.md").write_text(
        "<!-- Generated by scripts/render_cards.py, do not edit by hand. Edit the CONFIG block in that script. -->\n"
        + "\n\n".join(rows) + "\n")


def write_preview(files: list[str], demo: bool) -> None:
    """A page that stacks the final frames the way the README does, for screenshots."""
    blocks, tiles = [], []
    for f in files:
        if f.startswith("tile-"):
            tiles.append(f'<img src="{f}" style="width:32.5%">')
            if len(tiles) == len(TILES):
                blocks.append('<div style="display:flex;justify-content:space-between;margin:0 0 16px">' + "".join(tiles) + "</div>")
        else:
            blocks.append(f'<img src="{f}" style="width:100%;display:block;margin:0 0 16px">')
    banner = '<p style="color:#f59e0b;font:13px monospace">SAMPLE DATA: data/stats.json not found yet.</p>' if demo else ""
    (OUT / "preview.html").write_text(
        '<!doctype html><meta charset="utf-8"><title>Profile preview (final frame)</title>'
        '<style>body{margin:0;padding:32px;background:#0d1117;display:flex;justify-content:center}'
        '@media(prefers-color-scheme:light){body{background:#fff}}main{width:830px;max-width:100%}</style>'
        f'<main>{banner}{"".join(blocks)}</main>')


def main() -> None:
    data = load_data()
    s = summarise(data["days"])
    repos = pick_repos(data)
    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.glob("*.svg"):
        old.unlink()
    docs: list[Doc] = [card_hero()]
    docs += [card_tile(i, t) for i, t in enumerate(TILES)]
    docs.append(card_activity(s))
    for i, r in enumerate(repos):
        docs.append(card_repo(r, i, T_REPOS + i * T_STEP))
    docs.append(card_graph(s, T_REPOS + len(repos) * T_STEP + .3))
    names = []
    for doc in docs:
        svg = doc.render()
        (OUT / f"{doc.name}.svg").write_text(svg, encoding="utf-8")
        names.append(f"{doc.name}.svg")
        print(f"  {OUT.name}/{doc.name}.svg  {len(svg) / 1024:.1f} KB")
    if STATIC:
        write_preview(names, data["demo"])
        print(f"STATIC=1: final frames in {OUT.name}/ (open preview.html to screenshot). Nothing here is meant to be committed.")
    else:
        write_readme(repos)
        print("README.md written")


if __name__ == "__main__":
    main()
