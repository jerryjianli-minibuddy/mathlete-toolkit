#!/usr/bin/env python3
"""Builds the Key Move Math website into _site/.

  python3 build.py            use data/live.json for which lessons are public
  python3 build.py --check    ask YouTube which lessons are public now, update data/live.json

A lesson shows its video only once YouTube says it is public, so lessons
scheduled for later appear by themselves on their release day (the GitHub
workflow rebuilds every hour). To add a lesson, add a row to data/lessons.json
and a cover to assets/covers/<slug>.webp, <slug>-lg.webp and <slug>.jpg.
"""
import hashlib, html, json, os, re, shutil, sys, urllib.request, urllib.error
import csv
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "_site")
SITE = "https://keymovemath.com"
YT = "https://www.youtube.com/@keymovemath"
YT_SUB = YT + "?sub_confirmation=1"
# Header socials beside YouTube (Nov 11, Jian: "also add our instagram and tiktok logo next to youtube")
IG = "https://www.instagram.com/keymovemath/"
TT = "https://www.tiktok.com/@keymovemath"
IG_ICON = ('<svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2">'
           '<rect x="3" y="3" width="18" height="18" rx="5"/><circle cx="12" cy="12" r="4.2"/>'
           '<circle cx="17.4" cy="6.6" r="1.2" fill="currentColor" stroke="none"/></svg>')
TT_ICON = ('<svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" fill="currentColor">'
           '<path d="M14.2 2.5h3.1c.3 2.3 1.8 4 4.2 4.2v3.2c-1.6 0-3-.5-4.2-1.3v6.6a6.3 6.3 0 1 1-6.3-6.3c.3 0 .6 0 '
           '.9.1v3.3a3 3 0 1 0 2.3 2.9z"/></svg>')
NAME = "Key Move Math"
UPLOADED = "2026-11-09"

CONTESTS = {
    "kangaroo": dict(name="Math Kangaroo", slug="math-kangaroo-prep", short="Kangaroo",
                     blurb="Picture puzzles, logic and counting, with no calculator."),
    "noetic": dict(name="Noetic Math Contest", slug="noetic-math-contest-prep", short="Noetic",
                   blurb="Word problems that reward a clean method over long arithmetic."),
    "mathcounts": dict(name="MATHCOUNTS", slug="mathcounts-prep", short="MATHCOUNTS", org="the MATHCOUNTS Foundation",
                       blurb="Fast, exact answers: counting, rates, number theory and geometry."),
    # AMC split three ways (Nov 11, Jian: "People taking AMC 10 shouldn't be learning AMC 12 material").
    # Nov 13: AMC 8 lessons are out and its practice tests are on Payhip, so it is no longer "soon".
    "amc8": dict(name="AMC 8", slug="amc-8-prep", short="AMC 8", org="the MAA",
                 blurb="Middle school, 25 questions in 40 minutes."),
    "amc10": dict(name="AMC 10", slug="amc-10-prep", short="AMC 10", org="the MAA",
                  blurb="High school algebra, geometry, counting and number theory, no precalculus. More lessons are on the way."),
    "amc12": dict(name="AMC 12", slug="amc-12-prep", short="AMC 12", org="the MAA", soon=True,
                  blurb="Everything on AMC 10, plus trig, logarithms and complex numbers. Lessons are on the way."),
    "olympiad": dict(name="Math Olympiad", slug="math-olympiad-prep", short="Olympiad", soon=True,
                     blurb="Short answer, deep thinking. Lessons are on the way."),
}
GRADES = [(str(n), n == 5) for n in range(1, 13)]  # one row and one colour per grade (Jian, Nov 10: "Don't group grades")
# Nov 12, Jian: Noetic only up to Grade 5; Kangaroo up to the Grades 5-6 level ("kangaroo is supposed to be 5 to 6").
MAX_GRADE = {"kangaroo": 6, "noetic": 5}


def offered(k, g):
    return int(g) <= MAX_GRADE.get(k, 12)

# Skill list layout (Nov 11, Jian: "something like ixl.com ... just the look and organization").
# Lessons are grouped into lettered topics and numbered A.1, A.2 ... Groups join lesson "family" values.
TOPICS = [
    ("Number sense", ["Number sense"]),
    ("Number theory and cycles", ["Number theory", "Cycles and mod"]),
    ("Patterns", ["Patterns"]),
    ("Bar models and word problems", ["Bar models", "Algebra", "Division word problems"]),
    ("Algebra readiness", ["Algebra readiness"]),
    ("Rates and averages", ["Rates", "Statistics"]),
    ("Counting and probability", ["Counting", "Probability"]),
    ("Geometry", ["Geometry: area", "Geometry: counting", "Geometry: circles", "Geometry: spatial", "Geometry"]),
    ("Trigonometry and complex numbers", ["Trigonometry", "Complex numbers"]),
    ("Logic and reading the problem", ["Logic", "Problem reading", "Visual puzzles"]),
]
GRADE_COLORS = ["teal", "pink", "navy", "yellow", "red", "teal", "pink"]

e = html.escape


# Cache stamp for site.css and site.js, so phones load the new file the moment a change goes live (Nov 10).
def _asset_v():
    h = hashlib.sha1()
    for f in ("assets/css/site.css", "assets/js/site.js", "assets/js/spin3d.js"):
        with open(os.path.join(ROOT, f), "rb") as fh:
            h.update(fh.read())
    return h.hexdigest()[:8]


ASSET_V = _asset_v()


# Lesson fields the search box on lessons/ looks through (Nov 10).
SEARCH_FIELDS = ("tool", "hook", "problem", "topic", "family", "also_called", "search", "move", "trap")


def norm(s):
    """Lower case, punctuation to spaces. assets/js/site.js normalizes a typed search the same way."""
    return re.sub(r"[^a-z0-9#]+", " ", str(s).lower()).strip()


def mmss(s):
    return f"{s // 60}:{s % 60:02d}"


def iso_dur(s):
    return f"PT{s // 60}M{s % 60}S"


# ---------- data ----------

def is_public(vid, known):
    """True when YouTube will play this video for anyone (public or unlisted)."""
    url = "https://www.youtube.com/oembed?format=json&url=https://www.youtube.com/watch?v=" + vid
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "keymovemath-site"}), timeout=20) as r:
            return r.status == 200
    except urllib.error.HTTPError as err:
        return known and err.code not in (401, 403, 404)  # YouTube hiccup: keep what we knew
    except Exception:
        return known


def release_times():
    """Nov 14: lessons are uploaded unlisted and go public 8 a day, and YouTube's oEmbed answers for unlisted
    videos too. So a lesson with a row in data/release_calendar.csv (copied from the video thread's
    release-calendar.csv) counts as out only once its Pacific release time has passed as well. -> {id: (lesson_utc, short_utc)}"""
    path = os.path.join(ROOT, "data/release_calendar.csv")
    out = {}
    if not os.path.exists(path):
        return out
    pt = ZoneInfo("America/Los_Angeles")
    for row in csv.DictReader(open(path, newline="")):
        try:
            day = row["release_day"].strip()
            t = [datetime.strptime(f"{day} {row[k].strip()}", "%Y-%m-%d %I:%M %p").replace(tzinfo=pt)
                 for k in ("lesson_time_PT", "short_time_PT")]
        except (KeyError, ValueError):
            continue
        out[row["lesson"].strip()] = (t[0], t[1])
    return out


def load():
    lessons = json.load(open(os.path.join(ROOT, "data/lessons.json")))
    live_path = os.path.join(ROOT, "data/live.json")
    saved = json.load(open(live_path)) if os.path.exists(live_path) else {}
    live = set(saved.get("live", []))
    shorts = set(saved.get("shorts", []))
    if "--check" in sys.argv:
        found = set()
        for l in lessons:
            url = ("https://www.youtube.com/oembed?format=json&url=https://www.youtube.com/watch?v="
                   + l["video_id"])
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "keymovemath-site"}), timeout=20) as r:
                    if r.status == 200:
                        found.add(l["video_id"])
            except urllib.error.HTTPError as err:
                if err.code not in (401, 403, 404) and l["video_id"] in live:
                    found.add(l["video_id"])  # YouTube hiccup: keep what we knew
            except Exception:
                if l["video_id"] in live:
                    found.add(l["video_id"])
        live = found
        ids = [l["video_id"] for l in lessons if l["video_id"] in live]
        # Shorts go public an hour after their lesson; a lesson page links its Short only once it plays (Nov 10).
        shorts = {l["short_id"] for l in lessons if l.get("short_id") and is_public(l["short_id"], l["short_id"] in shorts)}
        sids = [l["short_id"] for l in lessons if l.get("short_id") in shorts]
        # Nov 12: an upcoming tool's t/N opens its video only once YouTube plays it for anyone; until then "coming soon".
        up_prev = set(saved.get("upcoming", []))
        upcoming = [t["video_id"] for t in load_upcoming()
                    if t.get("video_id") and is_public(t["video_id"], t["video_id"] in up_prev)]
        json.dump({"live": ids, "shorts": sids, "upcoming": upcoming}, open(live_path, "w"), indent=1)
        print(f"live: {len(ids)} of {len(lessons)}, shorts: {len(sids)}")
    cal = release_times()
    now = datetime.now(timezone.utc)
    for l in lessons:
        rel = cal.get(l["id"])
        l["live"] = l["video_id"] in live and (rel is None or now >= rel[0])
        l["short_live"] = l["live"] and l.get("short_id") in shorts and (rel is None or now >= rel[1])
        l["contests"] = [c for c in l["contests"] if c in CONTESTS]
    return lessons


# Nov 11: Jian raised every 10-test pack to $24.99; singles stay $3.99 (10 singles = $39.90).
PACK_PRICE, SINGLE_PRICE, PACK_SAVE = "$24.99", "$3.99", "$14.91"


def load_shop():
    """Payhip checkout (Nov 10). Buy buttons show only once the store can take payments: on --check the
    pack page is read, and Payhip's notice that no PayPal or Stripe account is connected keeps them as Coming soon."""
    p = os.path.join(ROOT, "data/shop.json")
    shop = json.load(open(p))
    if "--check" in sys.argv:
        try:
            req = urllib.request.Request(shop["pack"], headers={"User-Agent": "Mozilla/5.0 keymovemath-site"})
            with urllib.request.urlopen(req, timeout=20) as r:
                page = r.read().decode("utf-8", "replace")
            # Only Payhip's own notice turns buttons off; a bot-check page (no price on it) changes nothing.
            # Jian switched checkout on Nov 11 ("Make the payment work on the website. Payhip has been set up").
            if "unable to receive payments" in page:
                ok = False
            elif r.status == 200 and PACK_PRICE in page:
                ok = True
            else:
                ok = shop["live"]
            if ok != shop["live"]:
                shop["live"] = ok
                json.dump(shop, open(p, "w"), indent=1)
            print("checkout live:", ok)
        except Exception as err:
            print("checkout check skipped:", err)
    return shop


# ---------- pieces ----------

def mark(size=34, cls="mark"):
    """Key Move Math mark: teal padlock with its shackle sprung open, yellow key in the keyhole, pink sparks."""
    N = "#0E1A32"
    return (f'<svg class="{cls}" width="{size}" height="{size}" viewBox="-1.08 -1.37 2.5 2.5" aria-hidden="true">'
            f'<g stroke="{N}" stroke-width="0.06" stroke-linejoin="round" stroke-linecap="round">'
            # shackle: half ring, left leg down into the body, right leg lifted out
            f'<path d="M-0.78 0.1V-0.68A0.56 0.56 0 0 1 0.34 -0.68V-0.48H0.11V-0.68A0.33 0.33 0 0 0 -0.55 -0.68V0.1Z" fill="#DCE6F5"/>'
            f'<rect x="-1.03" y="-0.16" width="1.62" height="1.16" rx="0.2" fill="#2BA59A"/>'
            f'</g>'
            # keyhole
            f'<circle cx="-0.22" cy="0.34" r="0.15" fill="{N}"/>'
            f'<path d="M-0.29 0.36H-0.15L-0.11 0.7H-0.33Z" fill="{N}"/>'
            # key: shaft into the keyhole from the right, two teeth, round bow with a hole
            f'<path d="M-0.22 0.24H0.6642A0.36 0.36 0 1 1 0.6642 0.44H0.465V0.5848H0.335V0.44H0.225V0.68H0.095V0.44H-0.22Z'
            f'M1.15 0.34A0.14 0.14 0 1 0 0.87 0.34A0.14 0.14 0 1 0 1.15 0.34Z" fill="#FFD23F" fill-rule="evenodd"'
            f' stroke="{N}" stroke-width="0.06" stroke-linejoin="round"/>'
            f'<path d="M1.2294 0.2201A0.25 0.25 0 0 0 1.0027 0.0901" fill="none" stroke="#fff" stroke-width="0.05" stroke-linecap="round"/>'
            # unlock sparks
            f'<path d="M0.621 -0.358L0.898 -0.4M0.539 -0.528L0.744 -0.719M0.375 -0.622L0.436 -0.895"'
            f' stroke="#E0457B" stroke-width="0.07" stroke-linecap="round"/></svg>')


YT_ICON = ('<svg width="20" height="14" viewBox="0 0 20 14" aria-hidden="true"><rect width="20" height="14" rx="4" fill="#FF0033"/>'
           '<path d="M8 4l5 3-5 3z" fill="#fff"/></svg>')
PLAY = ('<svg class="play" viewBox="0 0 68 48" aria-hidden="true"><path d="M66.5 7.7a8.5 8.5 0 0 0-6-6C55.2.3 34 .3 34 .3s-21.2 0-26.5 1.4a8.5 8.5 0 0 0-6 6C.1 13 .1 24 .1 24s0 11 1.4 16.3a8.5 8.5 0 0 0 6 6C12.8 47.7 34 47.7 34 47.7s21.2 0 26.5-1.4a8.5 8.5 0 0 0 6-6C67.9 35 67.9 24 67.9 24s0-11-1.4-16.3z" fill="#FF0033"/>'
        '<path d="M27 34l18-10-18-10z" fill="#fff"/></svg>')


GA_ID = "GTM-W4DVPFPF"  # Google tag for the Key Move Math GA4 property (Nov 20); empty = no tag


def ga_tag():
    if not GA_ID:
        return ""
    return (f'<script async src="https://www.googletagmanager.com/gtm.js?id={GA_ID}"></script>\n'
            "<script>window.dataLayer=window.dataLayer||[];function gtag(){dataLayer.push(arguments);}"
            "gtag('js',new Date());</script>")


def head(title, desc, path, root, image=None, noindex=False, extra=""):
    url = SITE + "/" + path
    img = SITE + "/" + (image or "assets/img/og-default.jpg")
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
{ga_tag()}
<title>{e(title)}</title>
<meta name="description" content="{e(desc)}">
<link rel="canonical" href="{e(url)}">
{'<meta name="robots" content="noindex">' if noindex else ''}
<meta property="og:type" content="website">
<meta property="og:site_name" content="{NAME}">
<meta property="og:title" content="{e(title)}">
<meta property="og:description" content="{e(desc)}">
<meta property="og:url" content="{e(url)}">
<meta property="og:image" content="{e(img)}">
<meta property="og:image:width" content="{1280 if image else 1200}">
<meta property="og:image:height" content="{720 if image else 630}">
<meta name="twitter:card" content="summary_large_image">
<meta name="theme-color" content="#0E1A32">
<link rel="icon" href="{root}assets/img/favicon.svg" type="image/svg+xml">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;600;800;900&display=swap" rel="stylesheet">
<link rel="stylesheet" href="{root}assets/css/site.css?v={ASSET_V}">
{extra}
</head>
<body>
<a class="skip" href="#main">Skip to content</a>
"""


def nav(root, active=""):
    """Header plus the browse bar (Jian, Nov 10: navigation at the top). Grades, Contests, Tests and Lessons open
    dropdown menus (Nov 11, IXL-style organization; assets/js/site.js). Without JS each trigger is a plain link."""
    def cur(keys):
        return ' aria-current="page"' if active in keys else ""

    def dd(key, label, href, keys, inner, cls=""):
        return (f'<div class="dd" data-dd><a class="cat dd-btn" href="{root}{href}" aria-haspopup="true" aria-expanded="false" '
                f'aria-controls="dd-{key}"{cur(keys)}>{label}<span class="caret" aria-hidden="true"></span></a>'
                f'<div class="dd-menu {cls}" id="dd-{key}">{inner}</div></div>')

    grades = "".join(
        f'<a class="dd-i" href="{root}grade-{g}/"><span class="gl-badge gc-{g}">{g}</span>Grade {g}</a>' if live
        else f'<span class="dd-i dd-off"><span class="gl-badge gc-{g}">{g}</span>Grade {g}<small>soon</small></span>'
        for g, live in GRADES)
    contests = "".join(
        f'<a class="dd-i" href="{root}{C["slug"]}/">{e(C["name"])}{"<small>soon</small>" if C.get("soon") else ""}</a>'
        for C in CONTESTS.values())
    contests += f'<a class="dd-i dd-more" href="{root}contests/">Parents&rsquo; guide to contests</a>'
    tests = ""
    for t in TEST_SETS:
        tests += f'<p class="dd-h">{t["label"]}, {grades_label(t["grades"])}</p>'
        tests += (f'<a class="dd-i" href="{free_href(root, t["contest"], t["grades"][len(t["grades"]) // 2])}">Diagnostic test</a>'
                  if t["diag"] else '<span class="dd-i dd-off">Diagnostic test<small>soon</small></span>')
        tests += (f'<a class="dd-i" href="{root}mock-tests/{t.get("anchor", "")}">Practice tests</a>' if t["practice"]
                  else '<span class="dd-i dd-off">Practice tests<small>soon</small></span>')
    tests += f'<a class="dd-i dd-more" href="{root}teachers/">For teachers and clubs</a>'
    tests += f'<a class="dd-i dd-more" href="{root}math-gifts/">Math gifts</a>'
    topics = "".join(
        f'<a class="dd-i" href="{root}grade-5/#topic-{chr(97 + i)}"><span class="dd-letter">{chr(65 + i)}</span>{e(name)}</a>'
        for i, (name, _) in enumerate(TOPICS))
    lessons = (f'<a class="dd-i" href="{root}lessons/">All video lessons</a>'
               f'<a class="dd-i" href="{root}key-moves/">Cheat sheet (print it)</a>'
               f'<a class="dd-i" href="{root}study-plan/">4-week contest plan</a>'
               f'<a class="dd-i" href="{root}amc-8-in-10-weeks/">AMC 8 in 10 weeks</a>'
               f'<a class="dd-i" href="{root}amc-8-winter-break-sprint/">AMC 8 winter break sprint</a>'
               f'<a class="dd-i" href="{root}math-kangaroo-in-12-weeks/">Math Kangaroo in 12 weeks</a>'
               f'<a class="dd-i" href="{root}mathcounts-in-10-weeks/">MATHCOUNTS in 10 weeks</a>'
               f'<p class="dd-h">Grade 5 topics</p>{topics}')
    return f"""{sale_bar(root)}<header class="top">
 <div class="wrap top-in">
  <a class="brand" href="{root}" aria-label="{NAME} home">{mark(34)}<span><b>KEY MOVE</b> <i>MATH</i></span></a>
  <div class="socials">
   <a class="btn btn-yt btn-sub" href="{YT_SUB}" rel="noopener">{YT_ICON}<span>Subscribe</span></a>
  </div>
 </div>
 <nav class="catbar" aria-label="Browse">
  <div class="wrap cat-in">
   <a class="cat cat-free" href="{root}free/"{cur(("free",))}>Free test</a>
   {dd("grades", "Grades", "#grades-h", ("grade-5",), grades, "dd-grades")}
   {dd("contests", "Contests", "#contests-h", tuple(C["slug"] for C in CONTESTS.values()) + ("contests",), contests)}
   {dd("tests", "Tests", "mock-tests/", ("tests",), tests)}
   {dd("lessons", "Lessons", "lessons/", ("lessons",), lessons)}
   <a class="cat" href="{root}teachers/"{cur(("teachers",))}>Teachers</a>
   <a class="cat" href="{root}about/"{cur(("about",))}>About</a>
  </div>
 </nav>
</header>
<main id="main">
"""


def foot(root, cta=True):
    """cta: the phone-only bar pinned to the bottom of the screen with the free test button (Nov 11).
    Left off on /free, where the page itself is the sign-up."""
    yr = date.today().year
    bar = ""  # Nov 12, Jian: "free diagnostic" was on the site too many times. The pinned phone bar is gone.
    contest_links = "".join(
        f'<li><a href="{root}{c["slug"]}/">{e(c["name"])}{" (soon)" if c.get("soon") else ""}</a></li>' for c in CONTESTS.values())
    return f"""</main>
<footer class="foot">
 <div class="wrap foot-grid">
  <div>
   <a class="brand brand-foot" href="{root}">{mark(30)}<span><b>KEY MOVE</b> <i>MATH</i></span></a>
   <p>Competition math, one key at a time.</p>
   <p class="foot-mail">Stuck on a problem? <a href="mailto:{CONTACT}">{CONTACT}</a></p>
   <p class="foot-mail">Tutor or coach? <a href="{AFFILIATE_SIGNUP}" rel="noopener">Earn with us: 25% of every test you share</a></p>
   <a class="btn btn-yt" href="{YT_SUB}" rel="noopener">{YT_ICON}<span>Subscribe on YouTube</span></a>
  </div>
  <div>
   <h3>Learn</h3>
   <ul><li><a href="{root}lessons/">All lessons</a></li><li><a href="{root}grade-5/">Grade 5</a></li>
   <li><a href="{root}practice/">Practice by topic</a></li><li><a href="{root}key-moves/">Key moves cheat sheet</a></li><li><a href="{root}study-plan/">4-week contest plan</a></li><li><a href="{root}amc-8-in-10-weeks/">AMC 8 in 10 weeks</a></li><li><a href="{root}amc-8-winter-break-sprint/">AMC 8 winter break sprint</a></li><li><a href="{root}math-kangaroo-in-12-weeks/">Math Kangaroo in 12 weeks</a></li><li><a href="{root}mathcounts-in-10-weeks/">MATHCOUNTS in 10 weeks</a></li><li><a href="{root}amc-8-scores/">Good AMC 8 scores</a></li><li><a href="{root}amc-8-cheat-sheet/">AMC 8 cheat sheet</a></li>
   <li><a href="{root}mock-tests/">Mock tests</a></li><li><a href="{root}free/">Diagnostic test</a></li><li><a href="{root}how-to-register/">How to register</a></li><li><a href="{root}teachers/">For teachers and clubs</a></li><li><a href="{root}math-gifts/">Math gifts</a></li><li><a href="{root}math-corner/">Math Corner</a></li></ul>
  </div>
  <div>
   <h3>By contest</h3>
   <ul>{contest_links}</ul>
  </div>
 </div>
 <div class="wrap fine">
  <p>{NAME} is an independent practice channel. It is not affiliated with or endorsed by Math Kangaroo, Noetic Learning, MATHCOUNTS, the MAA (AMC) or any math olympiad. Contest names are used only to describe what each lesson helps with. Every problem in our lessons and tests is our own. Past contest problems are labeled as such.</p>
  <p>All sales are final. No refunds on digital downloads.</p>
  <p>&copy; {yr} {NAME}</p>
 </div>
</footer>
{bar}<script src="{root}assets/js/site.js?v={ASSET_V}" defer></script>
</body>
</html>
"""



def grade_title(g):
    return f"Grades {g.replace('-', ' to ')}" if "-" in g else f"Grade {g}"


def grades_label(gs):
    """[5] -> Grade 5, [5, 6] -> Grades 5 and 6, [6, 7, 8] -> Grades 6 to 8."""
    gs = list(gs)
    if len(gs) == 1:
        return f"Grade {gs[0]}"
    return f"Grades {gs[0]} and {gs[1]}" if len(gs) == 2 else f"Grades {gs[0]} to {gs[-1]}"


def topic_groups(lessons):
    """[(letter, name, [lessons by tool number])]; a family not in TOPICS gets its own group at the end."""
    known = {f for _, fams in TOPICS for f in fams}
    groups = [(name, fams) for name, fams in TOPICS]
    groups += [(f, [f]) for f in sorted({l["family"] for l in lessons} - known)]
    out = []
    for name, fams in groups:
        items = sorted((l for l in lessons if l["family"] in fams), key=lambda l: l["tool_num"])
        if items:
            out.append((chr(ord("A") + len(out)), name, items))
    return out


def skill_list(lessons, root):
    """Lettered topic blocks with numbered skills, in newspaper columns on wide screens."""
    blocks = []
    for i, (letter, name, items) in enumerate(topic_groups(lessons)):
        lis = "".join(
            f'<li class="{"" if l["live"] else "sk-soon"}"><a href="{root}lessons/{l["slug"]}/">'
            f'<span class="sk-code">{letter}.{n}</span><span class="sk-name">{e(l["tool"])}</span>'
            f'{"<span class=sk-play aria-label=Video></span>" if l["live"] else "<span class=sk-tag>soon</span>"}</a></li>'
            for n, l in enumerate(items, 1))
        blocks.append(f'<section class="sk-group sk-{GRADE_COLORS[i % len(GRADE_COLORS)]}" id="topic-{letter.lower()}">'
                      f'<h2><span class="sk-letter">{letter}</span>{e(name)}</h2><ol class="sk-list">{lis}</ol></section>')
    return f'<div class="skills">{"".join(blocks)}</div>'


def grade_picks(sub, g, n=6):
    """Six key moves that mark this grade out: the ones its tests use well above the other grades, then the most used."""
    bg = GRADE_TOOLS.get("by_grade", {})
    others = [set(v) for k, v in bg.items() if k != str(g) and dict(GRADES).get(k)]
    common = {t for t in set().union(*others) if all(t in o for o in others)} if others else set()
    first = [l for l in sub if int(l["tool_num"]) not in common]
    return (first + [l for l in sub if l not in first])[:n]


def grade_list(lessons, root):
    """One row per grade: a coloured badge, the grade, a few of its skills and a link to all of them."""
    rows = []
    for i, (g, live) in enumerate(GRADES):
        badge = f'<span class="gl-badge gc-{g}">{e(g)}</span>'
        sub = grade_lessons(lessons, g) if live else []
        if sub:
            picks = grade_picks(sub, g)
            inc = '<span class="gl-sep">|</span>'.join(f'<a href="{root}lessons/{l["slug"]}/">{e(l["tool"])}</a>' for l in picks)
            rows.append(f'<li class="gl-row">{badge}<div class="gl-body"><h3><a href="{root}grade-{g}/">{grade_title(g)}</a></h3>'
                        f'<p class="gl-inc"><span class="gl-lab">Includes:</span> {inc}</p>'
                        f'<a class="gl-all" href="{root}grade-{g}/">See all {len(sub)} key moves &rarr;</a></div></li>')
        else:
            rows.append(f'<li class="gl-row gl-off">{badge}<div class="gl-body"><h3>{grade_title(g)}</h3>'
                        f'<p class="gl-inc">Coming soon</p></div></li>')
    return f'<ol class="gradelist">{"".join(rows)}</ol>'

def chips(l, root):
    out = []
    for c in l["contests"]:
        C = CONTESTS[c]
        out.append(f'<a class="chip chip-{c}" href="{root}{C["slug"]}/">{e(C["short"])}</a>')
    return "".join(out)


def card(l, root, h="h3", search=False):
    href = f'{root}lessons/{l["slug"]}/'
    data = " ".join(l["contests"])
    hay = ""
    if search:
        words = " ".join(str(l.get(k) or "") for k in SEARCH_FIELDS)
        hay = f' data-search="{e(norm(words))} tool #{l["tool_num"]}"'

    if l["live"]:
        badge = ''
        cls = "card"
    else:
        badge = '<span class="soon">Coming soon</span>'
        cls = "card is-soon"
    return f"""<article class="{cls}" data-contests="{data}" data-grades="{' '.join(str(g) for g in title_grades(l))}" data-family="{e(l['family'])}"{hay}>
 <a class="thumb" href="{href}" tabindex="-1" aria-hidden="true"><img src="{root}assets/covers/{l['slug']}.webp" alt="" width="640" height="360" loading="lazy">{badge}</a>
 <div class="card-body">
  <p class="tool-num">Tool #{l['tool_num']} &middot; {e(l['family'])}</p>
  <{h}><a href="{href}">{e(l['tool'])}</a></{h}>
  <p class="hook">{e(l['hook'])}</p>
 </div>
</article>"""


def grid(lessons, root, h="h3", search=False, gid=""):
    gid = f' id="{gid}"' if gid else ""
    return f'<div class="grid"{gid}>' + "\n".join(card(l, root, h, search) for l in lessons) + "</div>"


def search_form(root, cls="", label="Find a lesson"):
    """Small search box that sends to lessons/?q=... (works without JS: it is a plain GET form)."""
    return f"""<form class="qform {cls}" role="search" action="{root}lessons/" method="get">
   <label for="q-{cls or 'x'}">{label}</label>
   <div class="qrow"><input type="search" id="q-{cls or 'x'}" name="q" placeholder="Try: digits, area, speed" autocomplete="off" enterkeyhint="search">
   <button class="btn btn-primary" type="submit">Search</button></div>
  </form>"""


def test_cta(root, compact=False, contest=None, grade=None):
    """Free-test band at the foot of list pages. compact is kept for old calls; the band has no picture now."""
    # Nov 12, Jian: too many "free diagnostic" mentions. One quiet line instead of a band.
    return (f'<div class="wrap"><p class="quiet-cta">Not sure where to start? '
            f'<a href="{free_href(root, contest, grade)}">Try the diagnostic test</a>.</p></div>')


# ---------- sample pages and parent FAQ (Nov 11) ----------

# Real pages from the PDFs (mock-tests/preview/), small for phones and full size on tap.
SAMPLES = {
    "diagnostic": ("diagnostic-page1-sm.webp", "diagnostic-page1.webp", "Noetic-style diagnostic, page 1",
                   "A QR code beside every problem opens its lesson."),
    "practice": ("sample-test-page1.webp", "sample-test-page1-lg.webp", "Noetic-style practice test, page 1",
                 "Every test in the pack has the same format."),
    "key": ("sample-answer-key.webp", "sample-answer-key-lg.webp", "Answer key",
            "The working and the tool for every answer (Noetic-style Practice Test 3)."),
}


def samples(root, keys=("diagnostic", "practice", "key")):
    figs = []
    for k in keys:
        sm, lg, title, text = SAMPLES[k]
        figs.append(f'<figure class="sample"><a href="{root}assets/img/{lg}" aria-label="{e(title)}, full size">'
                    f'<img src="{root}assets/img/{sm}" srcset="{root}assets/img/{sm} 560w, {root}assets/img/{lg} 1105w" '
                    f'sizes="(min-width: 960px) 340px, 78vw" width="560" height="725" loading="lazy" alt="{e(title)} of a Key Move Math test"></a>'
                    f'<figcaption><b>{e(title)}</b> {e(text)}</figcaption></figure>')
    return f'<div class="samples">{"".join(figs)}</div>'


SHOP = {"live": False}  # set in main() from data/shop.json

# Every test says which contest it is for (Nov 11, Jian: "tests for noetic are marked for noetic, kangaroo for
# kangaroo"), with the not-affiliated line next to it. Links and Drive/Payhip ids stay the same.
TEST_NOTE = ('"Noetic-style" tests are written in the style of the Noetic Learning Math Contest, and "Kangaroo-style" '
             'tests in the style of Math Kangaroo. Key Move Math is not affiliated with or endorsed by Noetic Learning '
             'or Math Kangaroo. Every problem is our own.')


def faqs():
    live = SHOP.get("live")
    return {
        "free": ("Is the test really free?",
                 "Yes. Download the PDF right away. No sign-up and no payment."),
        "who": ("Which grades?",
                "Pick your contest and grade on the test page. New grades are added as they are ready."),
        "misses": ("What do we do with the misses?",
                   "Scan the QR beside the problem to open its lesson. Try the problem again the next day."),
        "original": ("Are the problems copied from real contests?",
                     "No. Every problem is our own. We match real contest difficulty but never copy."),
        "share": ("Can I share the test?",
                  "Yes, with your family or your class."),
        "lessons": ("Do the video lessons cost anything?",
                    "No. Every lesson is free on YouTube, one named tool in about four minutes."),
        "pack": ("What is in the practice pack?",
                 "Ten tests in the diagnostic's format, each with a worked answer key. One PDF for one family or classroom."),
        "when": (("How do I buy the practice tests?",
                  "$3.99 for one test or $24.99 for a pack of 10. The PDF downloads right after checkout.")
                 if live else
                 ("When can I buy the practice tests?",
                  "Checkout opens soon: $3.99 for one test or $24.99 for a pack of 10. Start with the diagnostic meanwhile.")),
        "independent": ("Is Key Move Math run by a contest organizer?",
                        "No. It is an independent practice channel, not affiliated with or endorsed by any contest organizer."),
    }


def faq(keys, h="h2", title="Questions parents ask"):
    """FAQ as <details> (no JS needed). Returns (html, FAQPage JSON-LD script)."""
    F = faqs()
    items = "".join(f'<details class="qa"><summary>{e(F[k][0])}</summary><p>{e(F[k][1])}</p></details>' for k in keys)
    ld = {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
        {"@type": "Question", "name": F[k][0], "acceptedAnswer": {"@type": "Answer", "text": F[k][1]}} for k in keys]}
    return (f'<div class="faq"><{h}>{title}</{h}>{items}</div>',
            f'<script type="application/ld+json">{json.dumps(ld)}</script>')


def write(path, text):
    full = os.path.join(OUT, path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w") as f:
        f.write(text)


# ---------- pages ----------

# Contest countdown on the home page (Nov 12, Jian: "Live competition count down on home page is a great feature!").
# Dates read on 2026-11-12 from each contest's own site. A window means the school, center or chapter picks the day.
# (start, end, label); end = start for a single day.
COUNTDOWN = [
    dict(key="amc8", name="AMC 8", grade="8", note="Window: your school picks the day",
         src="maa.org/AMC", events=[("2027-01-21", "2027-01-27", "Jan 21 to 27, 2027")]),
    dict(key="mathcounts", name="MATHCOUNTS Chapter", grade="7", note="Window: your chapter sets the day",
         src="mathcounts.org critical dates", events=[("2027-02-01", "2027-02-28", "Feb 1 to 28, 2027")]),
    dict(key="kangaroo", name="Math Kangaroo", grade="5", note="One set date",
         src="mathkangaroo.org 2027 flyer", events=[("2027-03-18", "2027-03-18", "Thu, Mar 18, 2027")]),
    dict(key="noetic", name="Noetic", grade="5", note="Window: your school or center picks the day",
         src="noetic-learning.com/mathcontest", events=[("2026-11-12", "2026-11-25", "Fall: Nov 12 to 25, 2026"),
                                                        ("2027-04-01", "2027-04-15", "Spring: Apr 1 to 15, 2027")]),
    dict(key="olympiad", name="MOEMS", grade="5", note="Window: your school picks the day",
         src="moems.org about the program", events=[
             ("2026-11-09", "2026-11-30", "Contest 1: Nov 9 to 30, 2026"), ("2026-12-07", "2026-12-28", "Contest 2: Dec 7 to 28, 2026"),
             ("2027-01-04", "2027-01-25", "Contest 3: Jan 4 to 25, 2027"), ("2027-02-01", "2027-02-22", "Contest 4: Feb 1 to 22, 2027"),
             ("2027-03-01", "2027-03-29", "Contest 5: Mar 1 to 29, 2027")]),
]


_MC_PATH = os.path.join(ROOT, "data/math_corner.json")
MC = sorted(json.load(open(_MC_PATH))["posts"] if os.path.exists(_MC_PATH) else [],
            key=lambda n: (n["date"], n["kind"] == "news"), reverse=True)
# Dec 4 2026, Jian "Rename facts only": fact posts carry the YouTube math-facts playlist name; news keeps its tags.
FACTS_NAME = "Wait, That's True?"


def mc_tag(n):
    return FACTS_NAME if n.get("kind") == "fact" else n["tag"]


LIVE_SLUGS = {}  # set in main(): live lesson slug -> tool name, for Math Corner "related lesson" links


def mc_date(d):
    import datetime
    x = datetime.date.fromisoformat(d)
    return f'{x.strftime("%b")} {x.day}, {x.year}'


def mc_pic(n, card=False):
    """(path, width, height, alt) of a post's picture (Nov 12, Jian 'Do that': a picture on every post). Photos are
    free-license ones with a credit line; the rest is our own art. A missing file falls back to math-corner.svg."""
    img = n.get("img") or ""
    w, h = n.get("img_w", 640), n.get("img_h", 360)
    if not img or not os.path.exists(os.path.join(ROOT, "assets/img/mc", img)):
        return "assets/img/mc/math-corner.svg", 640, 360, "Math Corner"
    if card and img.endswith(".webp"):
        cimg = img[:-5] + "-card.webp"
        if os.path.exists(os.path.join(ROOT, "assets/img/mc", cimg)):
            return "assets/img/mc/" + cimg, 480, 270, n.get("img_alt", "")
    return "assets/img/mc/" + img, w, h, n.get("img_alt", "")


def mc_card(n, root, cls="nw-card"):
    """One Math Corner card. The headline opens our post page; a news card also links straight to the original article
    (Nov 12, Jian: news should take people to the original article)."""
    href = f'{root}math-corner/{n["slug"]}/'
    foot_ = f'<p class="nw-links"><a href="{href}" aria-hidden="true" tabindex="-1">See why it works &rarr;</a></p>'
    src, w, h, alt = mc_pic(n, card=True)
    tag = f'<span class="nw-tag nw-{e("fact" if n.get("kind") == "fact" else n["tag"].lower())}">{e(mc_tag(n))}</span>'
    src_name = f'<span class="nw-src">{e(n["source"])}</span>' if n["kind"] == "news" else ""
    if n["kind"] == "news":
        foot_ = (f'<p class="nw-links"><a class="nw-out" href="{e(n["url"])}" rel="noopener" target="_blank">'
                 f'Read the article<span class="sr-only"> (opens {e(n["source"])})</span> &#8599;</a></p>')
    return (f'<li class="{cls}"><a class="nw-pic{' nw-art' if src.endswith('.svg') else ''}" href="{href}" tabindex="-1" aria-hidden="true">'
            f'<img src="{root}{src}" alt="{e(alt)}" width="{w}" height="{h}" loading="lazy" decoding="async"></a>{tag}'
            f'<div class="nw-body"><p class="nw-meta"><time datetime="{n["date"]}">{mc_date(n["date"])}</time>{src_name}</p>'
            f'<h3><a href="{href}">{e(n["title"])}</a></h3><p class="nw-sum">{e(n["summary"])}</p>{foot_}</div></li>')


def mc_strip(root):
    """Math Corner strip under the countdown on the home page (Nov 12, Jian: news near the top so the site feels
    updated; then "mix in some interesting math facts... call it math corner"). Newest 2 news posts from the last ~2
    months plus the newest 2 fact posts; data/math_corner.json holds them all."""
    import datetime
    cut = (datetime.date.today() - datetime.timedelta(days=62)).isoformat()
    news = [n for n in MC if n["kind"] == "news" and n["date"] >= cut][:2]
    facts = [n for n in MC if n["kind"] == "fact"][:4 - len(news)]
    pick = sorted(news + facts, key=lambda n: n["kind"] != "news")
    if len(pick) < 3:
        pick = MC[:3]
    if not pick:
        return ""
    cards = "".join(mc_card(n, root) for n in pick)
    return f"""<section class="nw" aria-labelledby="nw-h">
 <div class="wrap">
  <div class="nw-top"><h2 id="nw-h">Math Corner</h2><span class="nw-swipe" aria-hidden="true">Swipe for more &rarr;</span><a href="{root}math-corner/">See all<span class="sr-only"> math news and facts</span> &rarr;</a></div>
  <div class="nw-scroll"><ul class="nw-list">{cards}</ul></div>
 </div>
</section>
"""


def page_math_corner():
    """/math-corner/: blog index of every post, and one page per post (Nov 12). /news/ redirects here."""
    import datetime
    root = "../"
    body = head(f"Math Corner: Math News and Cool Math Facts for Kids | {NAME}",
                "Math news and cool math facts for kids and parents: prize winners, new discoveries, olympiad results, number tricks and short proofs to show your friends.",
                "math-corner/", root)
    body += nav(root, "math-corner")
    facts = "".join(mc_card(n, root) for n in MC if n["kind"] == "fact")
    groups, order = {}, []
    for n in MC:
        if n["kind"] != "news":
            continue
        k = n["date"][:7]
        if k not in groups:
            groups[k] = []
            order.append(k)
        groups[k].append(n)
    news = ""
    for k in order:
        label = datetime.date.fromisoformat(k + "-01").strftime("%B %Y")
        news += f'<h3 class="nw-month">{label}</h3><ul class="nw-all">{"".join(mc_card(n, root) for n in groups[k])}</ul>'
    body += f"""<section class="page-head"><div class="wrap">
  <h1>Math Corner</h1>
  <p class="lead">Math news and facts you can show off to your friends, in plain words for kids and parents.</p>
  <p class="cg-jump"><a href="#facts-h">{FACTS_NAME}</a><a href="#news-h">Math news</a></p>
</div></section>
<section class="sec sec-tight"><div class="wrap nw-page">
 <h2 id="facts-h">{FACTS_NAME}</h2>
 <ul class="nw-all">{facts}</ul>
 <h2 id="news-h" class="nw-h2">Math news</h2>
 {news}
 <p class="glance-note">News summaries are our own, and each links to the article we read. Not affiliated with any of the sources.</p>
</div></section>
"""
    body += foot(root)
    write("math-corner/index.html", body)
    for n in MC:
        page_mc_post(n)
    write("news/index.html", '<!doctype html><meta charset="utf-8"><meta name="robots" content="noindex">'
          f'<link rel="canonical" href="{SITE}/math-corner/"><meta http-equiv="refresh" content="0; url=/math-corner/">'
          '<a href="/math-corner/">Math Corner</a>')


def page_mc_post(n):
    root = "../../"
    path = f'math-corner/{n["slug"]}/'
    ld = {"@context": "https://schema.org", "@type": "BlogPosting", "headline": n["title"], "description": n["desc"],
          "datePublished": n["date"], "mainEntityOfPage": SITE + "/" + path,
          "author": {"@type": "Organization", "name": NAME, "url": SITE + "/"},
          "publisher": {"@type": "Organization", "name": NAME, "logo": {"@type": "ImageObject", "url": SITE + "/assets/img/logo-512.png"}}}
    if n["kind"] == "news":
        ld["isBasedOn"] = n["url"]
    psrc, pw, ph, palt = mc_pic(n)
    ld["image"] = SITE + "/" + psrc
    credit = ""
    if n.get("img_credit"):
        lic = (f'<a href="{e(n["img_license_url"])}" rel="noopener license" target="_blank">{e(n["img_license"])}</a>'
               if n.get("img_license_url") else e(n.get("img_license", "")))
        credit = (f'<figcaption>Image: {e(n["img_credit"])}, {lic}, via '
                  f'<a href="{e(n["img_page"])}" rel="noopener" target="_blank">Wikimedia Commons</a></figcaption>')
    fig = (f'<figure class="mc-fig{" mc-photo" if credit else ""}"><img src="{root}{psrc}" alt="{e(palt)}" width="{pw}" height="{ph}" '
           f'fetchpriority="high" decoding="async">{credit}</figure>')
    body = head(f'{n["title"]} | Math Corner | {NAME}', n["desc"], path, root,
                extra=f'<script type="application/ld+json">{json.dumps(ld)}</script>')
    body += nav(root, "math-corner")
    paras = "".join(f"<p>{e(x)}</p>" for x in n["body"])
    formula = f'<p class="mc-formula">{e(n["formula"])}</p>' if n.get("formula") else ""
    if n["kind"] == "news":
        src = (f'<p class="mc-src">Source: <a href="{e(n["url"])}" rel="noopener" target="_blank">Read the original article at '
               f'{e(n["source"])} &#8599;</a></p>')
    else:
        src = ""
    rel = ""
    if n.get("lesson") in LIVE_SLUGS:
        rel = (f'<p class="mc-rel">Related key move: <a href="{root}lessons/{n["lesson"]}/">'
               f'{e(LIVE_SLUGS[n["lesson"]])} video lesson</a></p>')
    more = "".join(f'<li><a href="{root}math-corner/{m["slug"]}/">{e(m["title"])}</a></li>'
                   for m in [m for m in MC if m["slug"] != n["slug"]][:4])
    body += f"""<article class="sec sec-tight"><div class="wrap mc-post">
 <p class="mc-crumb"><a href="{root}math-corner/">Math Corner</a></p>
 <p class="nw-meta"><span class="nw-tag nw-{e("fact" if n.get("kind") == "fact" else n["tag"].lower())}">{e(mc_tag(n))}</span><time datetime="{n["date"]}">{mc_date(n["date"])}</time></p>
 <h1>{e(n["title"])}</h1>
 <p class="lead">{e(n["summary"])}</p>
 {fig}{formula}{paras}{src}{rel}
 <div class="mc-more"><h2>More from Math Corner</h2><ul>{more}</ul></div>
</div></article>
"""
    body += foot(root)
    write(path + "index.html", body)


# Black Friday sale (Nov 12, Jian approved: 25% off every Payhip test, Nov 27 to Dec 1, 2026 PT). The banner is in the
# page but hidden; a small script shows it only inside the window, so it appears and disappears on its own.
# "code" is the Payhip coupon; with no code the banner is not built at all.
SALE = dict(code="BLACKFRIDAY25", start="2026-11-27T00:00:00-08:00", end="2026-12-01T23:59:59-08:00",
            when="Nov 27 to Dec 1", off="25% off")


def sale_banner(root, cls=""):
    if not SALE["code"]:
        return ""
    return (f'<div class="sale{cls}" data-sale-start="{SALE["start"]}" data-sale-end="{SALE["end"]}" hidden>'
            f'<p><b>Black Friday:</b> {SALE["off"]} every practice test, {SALE["when"]}. '
            f'Use code <code>{e(SALE["code"])}</code> at checkout.</p>'
            f'<a href="{root}mock-tests/">Shop tests &rarr;</a></div>'
            '<script>(function(){var b=document.currentScript.previousElementSibling,n=Date.now();'
            'if((n>=Date.parse(b.dataset.saleStart)&&n<=Date.parse(b.dataset.saleEnd))||/[?&]salepreview/.test(location.search))b.hidden=false;})();</script>')



def sale_bar(root):
    """Slim Black Friday bar on top of every page (Nov 20, Jian approved: from now through Dec 1 PT, links to the gift
    page). Before the sale it names the dates; during it says "through Dec 1". The script hides it after the end, and
    the hourly build drops it once the sale is over."""
    if not SALE["code"] or datetime.now(timezone.utc) > datetime.fromisoformat(SALE["end"]):
        return ""
    code = f'<code>{e(SALE["code"])}</code>'
    return (f'<a class="sbar" href="{root}math-gifts/" data-sale-start="{SALE["start"]}" data-sale-end="{SALE["end"]}">'
            f'<span><b>Black Friday:</b> {SALE["off"]} tests with {code}'
            f'<span class="sbar-pre">, {SALE["when"].replace(" ", "&nbsp;")}.</span><span class="sbar-on" hidden>, through Dec&nbsp;1.</span></span>'
            f'<span class="sbar-go">Gift ideas &rarr;</span></a>'
            '<script>(function(){var b=document.currentScript.previousElementSibling,n=Date.now();'
            'if(n>Date.parse(b.dataset.saleEnd)){b.remove();return}'
            'if(n>=Date.parse(b.dataset.saleStart)){b.querySelector(".sbar-pre").hidden=true;b.querySelector(".sbar-on").hidden=false;}})();</script>')


def countdown(root):
    """Contest countdown strip at the very top of the home page (Nov 12, Jian: "put it on the top... more visual and
    striking"). The soonest contest gets big ticking day/hour/min/sec tiles; the rest are small cards. Only the soonest
    one links to its diagnostic (Nov 12, Jian: too many "free" mentions). assets/js/site.js re-sorts and ticks live; the build only fills the order and dates."""
    import datetime
    today = datetime.date.today().isoformat()
    items = []
    for c in COUNTDOWN:
        nxt = next((ev for ev in c["events"] if ev[1] >= today), None)
        if not nxt:
            continue
        items.append(("0" if nxt[0] <= today else nxt[0], c, nxt))
    if not items:
        return ""
    items.sort(key=lambda r: r[0])

    def data(c):
        return (f'data-events=\'{e(json.dumps(c["events"]))}\' data-name="{e(c["name"])}" data-note="{e(c["note"])}" '
                f'data-href="{free_href(root, c["key"], c["grade"])}"')
    _, c0, ev0 = items[0]
    open0 = ev0[0] <= today
    tiles = "".join(f'<div class="cdx-u"><b data-u="{u}">--</b><small>{lab}</small></div>'
                    for u, lab in (("d", "days"), ("h", "hours"), ("m", "min"), ("s", "sec")))
    feat = f"""<div class="cdx-feat{' cdx-open' if open0 else ''}" data-cd-feat {data(c0)}>
   <div class="cdx-info">
    <p class="cdx-badge" data-f="badge">{"Open now" if open0 else "Next up"}</p>
    <h3 class="cdx-name" data-f="name">{e(c0["name"])}</h3>
    <p class="cdx-when"><span data-f="when">{e(ev0[2])}</span><small data-f="note">{e(c0["note"])}</small></p>
   </div>
   <div class="cdx-clock" role="timer" aria-live="off">
    <p class="cdx-cap" data-f="cap">{"window closes in" if open0 else "starts in"}</p>
    <div class="cdx-units">{tiles}</div>
   </div>
   <a class="cdx-btn" data-f="href" href="{free_href(root, c0["key"], c0["grade"])}">Take the diagnostic &rarr;</a>
  </div>"""
    cards = "".join(
        f'<li class="cdx-card{" cdx-open" if ev[0] <= today else ""}" {data(c)}><b class="cdx-cn" data-f="name">{e(c["name"])}</b>'
        f'<span class="cdx-cw" data-f="when">{e(ev[2])}</span>'
        f'<span class="cdx-cl" data-f="left">{"Open now" if ev[0] <= today else "Coming up"}</span></li>'
        for _, c, ev in items[1:])
    return f"""<section class="cdx" aria-labelledby="cdx-h" data-countdown>
 <div class="wrap">
  {sale_banner(root)}
  <div class="cdx-top"><h2 id="cdx-h">Contest countdown</h2><span class="cdx-live">Live</span></div>
  {feat}
  <ol class="cdx-list">{cards}</ol>
  <p class="cdx-src">Dates from each contest's official site. Not affiliated with any contest.</p>
 </div>
</section>
"""



# Nov 19: Jian approved a two-tap "Find your kid's test" picker at the top of the home page. A parent taps a grade, then
# a contest or "Not sure"; the panel shows the one diagnostic to start with, its lessons and the matching pack.
FINDER_PICK = {1: "kangaroo-1-2", 2: "kangaroo-1-2", 3: "kangaroo-3-4", 4: "noetic-4", 5: "noetic-5",
               6: "amc8-6-8", 7: "amc8-6-8", 8: "amc8-6-8", 9: "amc10-9-10", 10: "amc10-9-10", 11: "amc12-11-12", 12: "amc12-11-12"}
FINDER_WHY = {"kangaroo": "A friendly first contest: picture puzzles, logic and counting.",
              "noetic": "Word problems that reward a clean method. A good next step after Kangaroo.",
              "amc8": "The main middle school contest, and the first step toward AMC 10.",
              "amc10": "The main high school contest.",
              "amc12": "The top high school contest: AMC 10 topics plus trig, logs and complex numbers."}


def finder(lessons, root):
    data = {}
    for g in range(1, 13):
        opts = []
        for t in TEST_SETS:
            if not test_live(t) or not offered(t["contest"], g):
                continue
            if g not in t["grades"] and not (g >= 11 and t["key"] == "amc10-9-10"):
                continue
            k = t["contest"]
            s = store_of(t)
            o = {"key": t["key"], "name": t["label"], "grades": grades_label(t["grades"]),
                 "diag": diag_url(t) if t["diag"] else "",
                 "lessons": f"{root}grade-{g}/{k}/" if combo_live(lessons, str(g), k) and combo_lessons(lessons, str(g), k) else "",
                 "pack": s.get("pack", "") if t["practice"] and SHOP.get("live") else "",
                 "reg": reg_href(root, k)}
            opts.append(o)
        names = [o["name"] for o in opts]
        for o in opts:
            o["label"] = f'{o["name"]}, {o["grades"]}' if names.count(o["name"]) > 1 else o["name"]
        pick = FINDER_PICK[g]
        pk = next((t for t in TEST_SETS if t["key"] == pick), None)
        why = FINDER_WHY.get(pk["contest"], "") if pk else ""
        data[g] = {"opts": opts, "pick": pick, "why": why}
    grades = "".join(f'<button type="button" class="kf-g" data-g="{g}" aria-pressed="false">{g}</button>' for g in range(1, 13))
    return f"""<section class="kf" aria-labelledby="kf-h" data-price="{e(PACK_PRICE)}">
 <div class="wrap kf-in">
  <h2 id="kf-h">Find your kid's test</h2>
  <div class="kf-step"><p class="kf-q">Grade</p><div class="kf-row kf-grades">{grades}</div></div>
  <div class="kf-step" id="kf-c" hidden><p class="kf-q">Contest</p><div class="kf-row" id="kf-opts"></div></div>
  <div class="kf-res" id="kf-res" hidden aria-live="polite"></div>
  <noscript><p><a href="{root}free/">See every test by contest and grade &rarr;</a></p></noscript>
 </div>
 <script type="application/json" id="kf-data">{json.dumps(data).replace("</", "<\\/")}</script>
</section>
"""


def home_packs(root):
    """Nov 27: every 10-test pack on the home page, right under the hero, each with its buy button and its free diagnostic."""
    rows = []
    for t in sorted(TEST_SETS, key=lambda t: (t["grades"][0], t["grades"][-1])):
        st = store_of(t)
        if not (t["practice"] and SHOP.get("live") and st.get("pack")):
            continue
        k = t["contest"]
        diag = (f'<a class="pk-diag" href="{free_href(root, k, t["grades"][0])}">Diagnostic first</a>' if t["diag"] else "")
        rows.append(f'<li class="hp"><div class="hp-t"><b>{e(t["label"])}</b><span>{grades_label(t["grades"])}</span></div>'
                    f'<div class="hp-a"><a class="btn btn-primary btn-sm" href="{e(st["pack"])}" rel="noopener">Buy 10 tests</a>{diag}</div></li>')
    if not rows:
        return ""
    sale = (f'<p class="hp-sale"><b>Black Friday:</b> {SALE["off"]} with code <code>{e(SALE["code"])}</code>, through Dec 1.</p>'
            if sale_now() else "")
    return f"""<section class="sec hpacks" aria-labelledby="packs-h">
 <div class="wrap">
  <div class="sec-head"><h2 id="packs-h">Practice packs: 10 tests, {PACK_PRICE}</h2><a class="more" href="{root}mock-tests/">See inside &rarr;</a></div>
  <p class="hp-lead">Every problem has a QR code to its video lesson, so your child can study on their own. Worked answer key for every test.</p>
  {sale}
  <ul class="hp-list">{"".join(rows)}</ul>
  <p class="test-note">Our own original problems, modeled on each contest. Not affiliated with any contest.</p>
 </div>
</section>"""


def page_home(lessons):
    root = ""
    live = [l for l in lessons if l["live"]]
    feat = live[-1] if live else lessons[0]
    n_live = len(live)
    first = sorted(lessons, key=lambda l: (not l["live"], l["tool_num"]))[:6]
    cards = []
    for k, C in CONTESTS.items():
        n = sum(1 for l in lessons if k in l["contests"] and l["live"])
        total = sum(1 for l in lessons if k in l["contests"])
        if C.get("soon"):
            meta = "Coming soon"
        else:
            meta = f"{total} lessons" if n == total else f"{n} live, {total - n} on the way"
        cards.append(f'<a class="contest c-{k}{" is-soon" if C.get("soon") else ""}" href="{C["slug"]}/"><h3>{e(C["name"])}</h3><span>{meta}</span></a>')
    ld = {"@context": "https://schema.org", "@type": "Organization", "name": NAME, "url": SITE + "/",
          "logo": SITE + "/assets/img/logo-512.png", "sameAs": [YT]}
    site_ld = {"@context": "https://schema.org", "@type": "WebSite", "name": NAME, "url": SITE + "/",
               "potentialAction": {"@type": "SearchAction", "target": SITE + "/lessons/?q={search_term_string}",
                                   "query-input": "required name=search_term_string"}}
    faq_html, faq_ld = faq(("who", "misses", "original", "when", "independent"))
    body = head(f"{NAME}: Free Diagnostic Test and Contest Math Video Lessons",
                "Free contest math diagnostic test. Pick your grade: answer key included, and a QR code beside every problem opens a full video lesson on its key move.",
                "", root, extra=f'<script type="application/ld+json">{json.dumps(ld)}</script><script type="application/ld+json">{json.dumps(site_ld)}</script>' + faq_ld)
    body += nav(root)
    body += finder(lessons, root)
    body += countdown(root)
    body += mc_strip(root)
    body += f"""<section class="hero">
 <div class="wrap hero-in">
  <div class="hero-copy">
   <p class="eyebrow eyebrow-y">Contest math</p>
   <h1>Free diagnostic test. <span>A video for every miss.</span></h1>
   <p class="lead">Find the key moves your child still needs.</p>
   <div class="hero-cta">
    <a class="btn btn-primary btn-lg btn-wide" href="{root}free/">Get the test</a>
    <a class="hero-alt" href="lessons/{feat['slug']}/">or watch a lesson first &rarr;</a>
   </div>
   <ul class="hero-trust"><li>PDF</li><li>Answer key</li><li>No sign-up</li></ul>
  </div>
  <div class="hero-media">
   {embed(feat, root, eager=True)}
   <p class="now">{'New' if feat['live'] else 'First up'}: <a href="lessons/{feat['slug']}/">Tool #{feat['tool_num']}, {e(feat['tool'])}</a></p>
  </div>
 </div>
</section>
{home_packs(root)}
{qr_feature(root)}
{study_feature(root)}
<section class="trust" aria-label="About our tests">
 <ul class="wrap trust-in">
  <li class="t-orig">Original problems</li>
  <li class="t-check">Worked answer keys</li>
  <li class="t-qr">QR code by every question</li>
  <li class="t-yt">Lessons on YouTube</li>
 </ul>
</section>

<section class="sec sec-grades" aria-labelledby="grades-h">
 <div class="wrap">
  <div class="sec-head"><h2 id="grades-h">Pick a grade</h2><a class="more" href="lessons/">All lessons &rarr;</a></div>
  {grade_list(lessons, root)}
  {search_form(root, "home-q", "Find a key move")}
 </div>
</section>

<section class="how" aria-labelledby="how-h">
 <div class="wrap">
  <h2 id="how-h" class="center">How it works</h2>
  <ol class="steps">
   <li><span class="n n1">1</span><h3>Take the diagnostic</h3><p>Pick your contest and grade. Check with the answer key.</p></li>
   <li><span class="n n2">2</span><h3>Watch the key move</h3><p>Scan the QR beside each miss.</p><a class="go" href="lessons/">See all {len(lessons)} lessons &rarr;</a></li>
   <li><span class="n n3">3</span><h3>Practice with the pack</h3><p>Ten tests for your contest and grade, each with a worked answer key.</p><a class="go" href="mock-tests/">See the practice tests &rarr;</a></li>
  </ol>
  <div class="freebies">
   <a class="freebie" href="practice/"><b>Practice problems by topic</b><span>AMC 8, MATHCOUNTS, Kangaroo and Noetic, with answers</span></a>
   <a class="freebie" href="key-moves/"><b>Key moves cheat sheet</b><span>Every rule and trap on one printable page</span></a>
   <a class="freebie" href="study-plan/"><b>4-week contest plan</b><span>15 to 20 minutes a day, with a miss log</span></a>
   <a class="freebie" href="math-kangaroo-in-12-weeks/"><b>Math Kangaroo in 12 weeks</b><span>One key move a week, grades 1 to 6</span></a>
   <a class="freebie" href="mathcounts-in-10-weeks/"><b>MATHCOUNTS in 10 weeks</b><span>One key move a week, grades 6 to 8</span></a>
   <a class="freebie" href="teachers/"><b>For teachers and clubs</b><span>Everything is free for teachers</span></a>
  </div>
 </div>
</section>

<section class="sec sec-alt" aria-labelledby="inside-h">
 <div class="wrap">
  <h2 id="inside-h">See inside</h2>
  {samples(root)}
 </div>
</section>


<section class="sec sec-alt">
 <div class="wrap">
  <div class="sec-head"><h2 id="contests-h">Pick your contest</h2><a class="go" href="contests/">Parents' guide to contests &rarr;</a></div>
  <div class="contests contests-short">{''.join(cards)}</div>
 </div>
</section>
<section class="sec" aria-label="Questions parents ask">
 <div class="wrap">{faq_html}</div>
</section>
"""
    body += foot(root)
    write("index.html", body)



def qr_feature(root, cta=True):
    """Nov 13, Jian: "Our selling point is that we have a QR code next to each question. I want to make that abundantly
    clear for parents." A real problem and its QR from a test page, beside the lesson it opens."""
    return f"""<section class="qrf" aria-labelledby="qrf-h">
 <div class="wrap qrf-in">
  <div class="qrf-copy">
   <p class="eyebrow">Only on our tests</p>
   <h2 id="qrf-h">A QR code next to every question</h2>
   <p class="lead">Stuck or got it wrong? Scan the code with a phone. A full video lesson teaches the key move behind that problem.</p>
   <ol class="qrf-steps"><li>Scan the code</li><li>Watch the key move</li><li>Try the problem again</li></ol>
   {f'<a class="btn btn-primary" href="{root}mock-tests/">See the tests</a>' if cta else ""}
  </div>
  <div class="qrf-demo" aria-hidden="true">
   <div class="qrf-q"><span class="qrf-n">1</span><p>A string of beads repeats this pattern: red, blue, blue, green, yellow, red, blue, blue, green, yellow, and so on. What color is the 87th bead?</p><img src="{root}assets/img/qr-scan.webp" alt="" width="130" height="150" loading="lazy"></div>
   <span class="qrf-arrow"></span>
   <div class="qrf-phone"><img src="{root}assets/covers/find-the-cycle.webp" alt="" width="640" height="360" loading="lazy"><span class="qrf-play"></span><b>Find the Cycle</b><small>Key move lesson</small></div>
  </div>
 </div>
</section>
"""


def study_feature(root, cta=True):
    """Nov 13, Jian: "because our videos focus on strategy, going from entry level to medium to hard, kids can study on
    their own." Checked: all 90 lesson scripts solve a starter problem in named steps, then a harder twist (tw1), then the
    toughest twist (tw2) that the child pauses and tries alone before the answer."""
    return f"""<section class="stf" aria-labelledby="stf-h">
 <div class="wrap stf-in">
  <div class="stf-copy">
   <p class="eyebrow">Learn on their own</p>
   <h2 id="stf-h">Built so kids can study on their own</h2>
   <p class="lead">Each video teaches a strategy, not just one answer, and climbs from easy to hard.</p>
   <p class="stf-eg">Newer lessons name every step, so kids can reuse them. <b>Whole Minus Part:</b> 1. Find the whole &middot; 2. Find the part you know &middot; 3. Take the part away</p>
   {f'<a class="btn btn-primary" href="{root}lessons/">Browse the lessons</a>' if cta else ""}
  </div>
  <ol class="stf-steps">
   <li class="stf-1"><b>Starter</b><span>We solve it together, step by step</span></li>
   <li class="stf-2"><b>Harder</b><span>Same steps, a tougher problem</span></li>
   <li class="stf-3"><b>Toughest</b><span>Your child tries it alone, then checks</span></li>
  </ol>
 </div>
</section>
"""


def embed(l, root, eager=False):
    if not l["live"]:
        return (f'<div class="player is-soon"><img src="{root}assets/covers/{l["slug"]}-lg.webp" alt="{e(l["tool"])} lesson cover" width="1280" height="720"'
                f'{"" if eager else " loading=lazy"}><span class="soon big">Coming soon</span></div>')
    return (f'<button class="player" data-id="{l["video_id"]}" aria-label="Play: {e(l["tool"])}">'
            f'<img src="{root}assets/covers/{l["slug"]}-lg.webp" alt="{e(l["tool"])} lesson cover" width="1280" height="720"'
            f'{"" if eager else " loading=lazy"}>{PLAY}</button>')


def filter_box(lessons, contests=True, placeholder="Try: digits, area, speed"):
    """Search box, contest buttons, topic menu and live-only switch over a .grid of cards (assets/js/site.js).
    Without JS every lesson shows and the search box is a plain GET form."""
    fams = sorted({l["family"] for l in lessons})
    fam_opts = "".join(f'<option value="{e(f)}">{e(f)}</option>' for f in fams)
    contest_row = ""
    if contests:
        contest_btns = "".join(
            f'<button class="f" data-contest="{k}" aria-pressed="false">{e(C["short"])}</button>'
            for k, C in CONTESTS.items() if not C.get("soon"))
        gs = sorted({g for l in lessons for g in title_grades(l)})  # Nov 13: a real grade filter once lessons span grades
        grade_btns = "".join(f'<button class="f" data-grade="{g}" aria-pressed="false" aria-label="Grade {g}">{g}</button>' for g in gs)
        contest_row = (f'<div class="f-row"><span class="f-label">Grade</span><button class="f" data-grade="" aria-pressed="true">All</button>{grade_btns}</div>\n'
                       f'   <div class="f-row"><span class="f-label">Contest</span><button class="f" data-contest="" aria-pressed="true">All</button>{contest_btns}</div>\n')
    return f"""  <div class="filters" role="group" aria-label="Find and filter lessons">
   <form class="f-row f-search" role="search" action="./" method="get">
    <label class="f-label" for="q">Search</label>
    <input type="search" id="q" name="q" placeholder="{placeholder}" autocomplete="off" enterkeyhint="search" aria-controls="lesson-grid">
    <button class="f f-go" type="submit">Search</button>
   </form>
   {contest_row}   <div class="f-row"><label class="f-label" for="fam">Topic</label><select id="fam"><option value="">All topics</option>{fam_opts}</select>
   <label class="f-check"><input type="checkbox" id="liveonly"> Live only</label></div>
  </div>
  <p class="count" id="count" aria-live="polite">{len(lessons)} lessons</p>
  <div class="empty f-empty" hidden>
   <h2>No lessons match.</h2>
   <p>Try fewer words, or a different {"contest or " if contests else ""}topic.</p>
   <button class="btn btn-primary" type="button" data-clear>Clear filters</button>
  </div>
"""


def page_lessons(lessons):
    root = "../"
    n_live = sum(l["live"] for l in lessons)
    body = head(f"All Lessons | {NAME}",
                "Every Key Move Math lesson in one place. Filter by contest (Math Kangaroo, Noetic, MATHCOUNTS) or topic. Free competition math videos.",
                "lessons/", root)
    body += nav(root, "lessons")
    body += f"""<section class="page-head">
 <div class="wrap">
  <h1>All lessons</h1>
  <p class="lead">One tool per video. {f"{n_live} live now, with new lessons every day for Grades 1 to 8." if n_live < len(lessons) else f"All {len(lessons)} tools are live, with more on the way."}</p>
 </div>
</section>
<section class="sec sec-tight">
 <div class="wrap">
{filter_box(lessons)}  {grid(lessons, root, "h2", search=True, gid="lesson-grid")}
 </div>
</section>
"""
    body += test_cta(root, compact=True) + foot(root)
    write("lessons/index.html", body)


# Dec 4 2026 (search plan, item 2): every lesson links the contest pages parents search for, so they gain links.
CONTEST_MORE = {
    "amc8": [("amc-8-scores/", "Good AMC 8 scores"), ("amc-8-cheat-sheet/", "AMC 8 cheat sheet")],
    "kangaroo": [("math-kangaroo-in-12-weeks/", "Math Kangaroo in 12 weeks")],
    "mathcounts": [("mathcounts-in-10-weeks/", "MATHCOUNTS in 10 weeks")],
}


def contest_more(l, root):
    links = []
    for k in l["contests"]:
        h = reg_href(root, k)
        if h:
            links.append(f'<a href="{h}">How to register for {e(CONTESTS[k]["name"])}</a>')
        links += [f'<a href="{root}{u}">{e(t)}</a>' for u, t in CONTEST_MORE.get(k, [])]
    if not links:
        return ""
    return f'<p class="lesson-more"><b>Contest day coming?</b> {" &middot; ".join(links)} &middot; <a href="{root}contests/">All contest dates</a></p>'


# ---------- spin-it 3D models (Dec 10, Jian: "Approve all 3", idea 2: small 3D models next to geometry lessons that
# kids can rotate themselves). Drawn by assets/js/spin3d.js on a canvas, no library; the script loads only on these pages.
# Each button: (label, attrs, note). attrs: mode= changes the model, view="yaw,pitch" turns to a view, auto=1 spins again.
SPIN = {
    "sort-the-cubes": dict(
        cfg={"type": "painted", "n": 5, "mode": "all"},
        alt="A 5 by 5 by 5 cube of little cubes, colored by how many faces got paint",
        buttons=[
            ("All 125", 'data-mode="all"', "125 little cubes. The colors show how many faces got paint. Tap a button to pull out one kind."),
            ("3 faces", 'data-mode="3"', "Corners: 8 cubes have 3 painted faces. A cube always has 8 corners, whatever its size."),
            ("2 faces", 'data-mode="2"', "Edges: each of the 12 edges has 5 − 2 = 3 middle cubes, so 12 × 3 = 36 cubes have 2 painted faces."),
            ("1 face", 'data-mode="1"', "Faces: each of the 6 faces has a 3 × 3 middle, so 6 × 9 = 54 cubes have 1 painted face."),
            ("No paint", 'data-mode="0"', "Inside: a 3 × 3 × 3 block, so 27 cubes have no paint. Check: 8 + 36 + 54 + 27 = 125."),
        ]),
    "count-the-faces": dict(
        cfg={"type": "stairs", "h": [4, 3, 2, 1], "yaw": -0.5, "pitch": 0.4},
        alt="Ten cubes glued into a staircase 4 steps tall",
        buttons=[
            ("Spin", 'data-auto="1"', "Ten cubes in a staircase 4 steps tall. Turn it and count the squares you see from each side."),
            ("Front", 'data-view="0,0"', "Front: 10 squares. The back shows the same 10."),
            ("Top", 'data-view="0,1.5708"', "Top: 4 squares, one on each step. The bottom shows 4 too."),
            ("Side", 'data-view="-1.5708,0"', "Side: 4 squares, and the other side shows 4 too. Total: 2 × (10 + 4 + 4) = 36 square cm."),
        ]),
    "top-view-first": dict(
        cfg={"type": "stack", "h": [[3, 2, 1], [2, 2, 1], [1, 1, 1]], "yaw": -0.6, "pitch": 0.5},
        alt="An example stack of cubes on a 3 by 3 base, with the height written on top of each column",
        buttons=[
            ("Spin", 'data-auto="1"', "An example stack on a 3 by 3 base. From the side, some cubes hide behind others."),
            ("Top view", 'data-view="0,1.5708"', "From the top, read the height in each square: 3 + 2 + 1 + 2 + 2 + 1 + 1 + 1 + 1 = 14 cubes."),
        ]),
    "square-the-sides": dict(
        cfg={"type": "sphere", "a": 4, "mode": "faces", "yaw": -0.5, "pitch": 0.35},
        alt="A cube with edge 4 and a sphere inside it, touching its faces, its edges or its corners",
        buttons=[
            ("Touches faces", 'data-mode="faces"', "Cube edge 4. The sphere inside touches the middle of all 6 faces, so its radius is half the edge: 2."),
            ("Touches edges", 'data-mode="edges"', "This sphere touches all 12 edges at their middles. Radius = half a face diagonal = √(4² + 4²) ÷ 2 = 2√2, about 2.83."),
            ("Through corners", 'data-mode="corners"', "This sphere passes through all 8 corners. Radius = half the space diagonal = √(4² + 4² + 4²) ÷ 2 = 2√3, about 3.46."),
        ]),
}


SPIN_ON_LESSONS = True


def spin_block(slug, root, force=False):
    m = SPIN.get(slug)
    if not force and not SPIN_ON_LESSONS:
        return ""
    if not m:
        return ""
    btns = "".join(
        f'<button type="button" class="spin-b" {a} data-note="{e(n)}" aria-pressed="{"true" if i == 0 else "false"}">{e(t)}</button>'
        for i, (t, a, n) in enumerate(m["buttons"]))
    return (f'<figure class="spin" data-spin="{e(json.dumps(m["cfg"]))}">'
            f'<figcaption class="spin-h"><strong>Spin it yourself</strong> <span>Drag the model to turn it.</span></figcaption>'
            f'<canvas tabindex="0" role="img" aria-label="{e(m["alt"])}. Drag or use the arrow keys to turn it."></canvas>'
            f'<div class="spin-bar" role="group" aria-label="Change the model">{btns}</div>'
            f'<p class="spin-note" aria-live="polite">{e(m["buttons"][0][2])}</p></figure>'
            f'<script src="{root}assets/js/spin3d.js?v={ASSET_V}" defer></script>')


def page_lesson(l, lessons):
    root = "../../"
    i = lessons.index(l)
    prev = lessons[i - 1] if i > 0 else None
    nxt = lessons[i + 1] if i + 1 < len(lessons) else None
    contests_txt = ", ".join(CONTESTS[c]["name"] for c in l["contests"])
    gl = grades_label(title_grades(l))  # Nov 13: lessons now span Grades 1 to 8
    desc = (f"{l['hook']}. Learn the {l['tool']} tool for {l['search'].lower() or 'contest math'}: the trap, the rule, "
            f"and problems from easy to hard. Free {gl} competition math lesson.")
    ld = ""
    if l["live"]:
        ld = json.dumps({"@context": "https://schema.org", "@type": "VideoObject", "name": l["youtube_title"],
                         "description": desc, "thumbnailUrl": [f"{SITE}/assets/covers/{l['slug']}.jpg"],
                         "uploadDate": UPLOADED,
                         "embedUrl": f"https://www.youtube.com/embed/{l['video_id']}",
                         "contentUrl": f"https://www.youtube.com/watch?v={l['video_id']}",
                         "educationalLevel": gl, "learningResourceType": "Video lesson"})
        ld = f'<script type="application/ld+json">{ld}</script>'
    crumb_name = f"Tool #{l['tool_num']}: {l['tool']}"
    crumbs_ld = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": 1, "name": "Home", "item": SITE + "/"},
        {"@type": "ListItem", "position": 2, "name": "Lessons", "item": SITE + "/lessons/"},
        {"@type": "ListItem", "position": 3, "name": crumb_name, "item": f"{SITE}/lessons/{l['slug']}/"}]}
    ld += f'<script type="application/ld+json">{json.dumps(crumbs_ld)}</script>'
    body = head(f"{l['tool']}: {l['hook']} | {gl} | {NAME}", desc, f"lessons/{l['slug']}/", root,
                image=f"assets/covers/{l['slug']}.jpg", noindex=not l["live"], extra=ld)
    body += nav(root, "lessons")
    status = (f'<a class="btn btn-yt" href="https://www.youtube.com/watch?v={l["video_id"]}" rel="noopener">{YT_ICON}<span>Watch on YouTube</span></a>'
              if l["live"] else '<p class="soon-note">This lesson goes live soon. New lessons come out every day.</p>')
    if l.get("short_live"):
        status += (f'<a class="btn btn-ghost-d" href="https://www.youtube.com/shorts/{l["short_id"]}" rel="noopener">'
                   f'1-minute Short</a>')
    if nxt:
        next_up = (f'<p class="next-up">Got this one? Next key: <a href="../{nxt["slug"]}/">Tool #{nxt["tool_num"]}, '
                   f'{e(nxt["tool"])} &rarr;</a></p>')
    else:
        next_up = f'<p class="next-up">That was the last tool in this set. <a href="{root}lessons/">Pick another lesson &rarr;</a></p>'
    also = f'<p class="also">Also called: {e(l["also_called"])}</p>' if l["also_called"] else ""
    pn = '<nav class="pn" aria-label="More lessons">'
    if prev:
        pn += f'<a class="pn-prev" href="../{prev["slug"]}/"><small>&larr; Tool #{prev["tool_num"]}</small>{e(prev["tool"])}</a>'
    else:
        pn += "<span></span>"
    if nxt:
        pn += f'<a class="pn-next" href="../{nxt["slug"]}/"><small>Tool #{nxt["tool_num"]} &rarr;</small>{e(nxt["tool"])}</a>'
    pn += "</nav>"
    body += f"""<article class="lesson">
 <div class="wrap">
  <nav class="crumbs" aria-label="Breadcrumb"><ol>
   <li><a href="{root}">Home</a></li>
   <li><a href="{root}lessons/">Lessons</a></li>
   <li><span aria-current="page">{e(crumb_name)}</span></li>
  </ol></nav>
  <div class="lesson-grid">
   <div class="lesson-main">
    {embed(l, root, eager=True)}
    <div class="lesson-actions">{status}</div>
    {spin_block(l["slug"], root)}
    {next_up}
   </div>
   <aside class="lesson-side">
    <p class="tool-num">Tool #{l['tool_num']} &middot; {gl} &middot; {e(l['family'])}</p>
    <h1>{e(l['tool'])}</h1>
    <p class="lesson-hook">{e(l['hook'])}</p>
    <div class="chips">{chips(l, root)}</div>
    <dl class="facts">
     <div class="fact f-prob"><dt>The problem</dt><dd>{e(l['problem'])}</dd></div>
     <div class="fact f-trap"><dt>The trap</dt><dd>{e(l['trap'])}</dd></div>
     <div class="fact f-tool"><dt>The tool</dt><dd>{e(l['rule'])}</dd></div>
    </dl>
    {also}
    {contest_more(l, root)}
   </aside>
  </div>
  <aside class="test-box">
   <div>
    <p class="eyebrow">Diagnostic test</p>
    <h2>Which keys does your child still need?</h2>
    <p>Every miss links to its lesson.</p>
   </div>
   <a class="btn btn-primary btn-lg" href="{root}free/">Get the test</a>
  </aside>
  {pn}
 </div>
</article>
"""
    body += foot(root)
    write(f"lessons/{l['slug']}/index.html", body)


# ---------- grade x contest pickers (Nov 11, Jian: "after we click on a grade, we should be able to choose which
# contests. same with contest: if we click contest first, then we will choose the grade") ----------
# Which tests exist for each contest and grade. live=False shows as coming soon.
# diag = a free diagnostic is downloadable now (its PDF is in DIAG_FILES); practice = paid practice tests are on sale.
# Nov 11, Jian: "the diagnostic test is not specific to the contest... we need to change that" -- each contest
# and grade gets its own diagnostic, and a pick without one says Coming soon (never the Noetic test as a stand-in).
TEST_SETS = [
    dict(key="noetic-5", contest="noetic", grades=[5], label="Noetic-style", diag=True, practice=True, store=None, anchor=""),
    # Nov 13: Jian, "List Grade 4 tests" -- Noetic-style Grade 4 pack and Tests 1-10 live on Payhip. Diagnostic hosted on the site.
    dict(key="noetic-4", contest="noetic", grades=[4], label="Noetic-style", diag=True, practice=True, store="noetic4", anchor="#noetic4"),
    # Nov 22: Noetic-style Grade 2 and Grade 3 diagnostics (answer check passed), hosted on the site. Jian: "List both" --
    # the two packs are on Payhip (packs only, no single tests).
    dict(key="noetic-3", contest="noetic", grades=[3], label="Noetic-style", diag=True, practice=True, store="noetic3", anchor="#noetic3"),
    dict(key="noetic-2", contest="noetic", grades=[2], label="Noetic-style", diag=True, practice=True, store="noetic2", anchor="#noetic2"),
    dict(key="kangaroo-5-6", contest="kangaroo", grades=[5, 6], label="Kangaroo-style", diag=True, practice=True, store="kangaroo56", anchor="#kangaroo56"),
    # Nov 11: Jian shared these three (anyone with the link, viewer).
    dict(key="moems-4-6", contest="olympiad", grades=[4, 5, 6], label="MOEMS-style", diag=True, practice=True, store="moems", anchor="#moems"),
    # Nov 14: Jian's "Go" -- MOEMS-style Grades 6-8 diagnostic (10 problems, 2 contests, 60 min) hosted on the site.
    # Practice turns on in main() once shop.json has "moems68" (the Payhip links, verified live).
    dict(key="moems-6-8", contest="olympiad", grades=[6, 7, 8], label="MOEMS-style", diag=True,
         practice=False, store="moems68", anchor="#moems68"),
    # Nov 13: Jian, "List them" -- AMC 8-style Countdown Pack and Tests 1-10 live on Payhip.
    dict(key="amc8-6-8", contest="amc8", grades=[6, 7, 8], label="AMC 8-style", diag=True, practice=True, store="amc8", anchor="#amc8"),
    # Nov 13: MATHCOUNTS-style Practice Pack and Tests 1-10 live on Payhip (Jian said yes to the listing).
    dict(key="mathcounts-6-8", contest="mathcounts", grades=[6, 7, 8], label="MATHCOUNTS-style", diag=True, practice=True, store="mathcounts", anchor="#mathcounts"),
    # Nov 13: Kangaroo-style Grades 3-4 Practice Pack and Tests 1-10 live on Payhip (Jian said yes). Diagnostic waits on Jian.
    dict(key="kangaroo-3-4", contest="kangaroo", grades=[3, 4], label="Kangaroo-style", diag=False, practice=True, store="kangaroo34", anchor="#kangaroo34"),
    dict(key="kangaroo-1-2", contest="kangaroo", grades=[1, 2], label="Kangaroo-style", diag=True, practice=True, store="kangaroo12", anchor="#kangaroo12"),
    # Nov 14: AMC 10-style diagnostic built (25 problems, 75 min), hosted on the site. Practice tests wait on Jian's yes.
    dict(key="amc10-9-10", contest="amc10", grades=[9, 10], label="AMC 10-style", diag=True,
         practice=False, store="amc10", anchor="#amc10"),  # practice turns on in main() once shop.json has "amc10"
    # Nov 22: AMC 12-style diagnostic built (25 problems, 75 min, answer check passed), hosted on the site. Jian: "List them"
    # -- pack and Tests 1-10 on Payhip; practice turns on in main() from shop.json "amc12".
    dict(key="amc12-11-12", contest="amc12", grades=[11, 12], label="AMC 12-style", diag=True,
         practice=False, store="amc12", anchor="#amc12"),
]
# Drive id of each diagnostic PDF (must be shared as anyone with the link).
DIAG_FILES = {"noetic-5": "1PReaxlTwr3zcN-xdEyVcYWJtY8c8Tc2p", "kangaroo-5-6": "1ggmbBeozrqJopzf2vQNeLZS5msb5WJ4W",
              "moems-4-6": "1KDVtXFGi7G55y8vQWjZlL2nxNMfDa5L7", "amc8-6-8": "1JnvSg9DMUwY6cukqIYqlf8cWYDRfJy_i",
              "mathcounts-6-8": "1BlwY33l8g6RpS8qLU9rNscYm1cphoDwl"}


def test_live(t):
    return t["diag"] or t["practice"]


# Diagnostics served from this site instead of Drive (path from the site root).
DIAG_LOCAL = {"noetic-4": "/assets/pdf/noetic-style-grade-4-diagnostic.pdf",
              "noetic-3": "/assets/pdf/noetic-style-grade-3-diagnostic.pdf",
              "noetic-2": "/assets/pdf/noetic-style-grade-2-diagnostic.pdf",
              "amc10-9-10": "/assets/pdf/amc10-style-diagnostic.pdf",
              "amc12-11-12": "/assets/pdf/amc12-style-diagnostic.pdf",
              "kangaroo-1-2": "/assets/pdf/kangaroo-style-grades-1-2-diagnostic.pdf",
              "moems-6-8": "/assets/pdf/moems-style-grades-6-8-diagnostic.pdf"}


def diag_url(t):
    """Direct download of a free diagnostic (Nov 11, Jian: "People can just download. I don't need form. No need for password")."""
    if t["key"] in DIAG_LOCAL:
        return DIAG_LOCAL[t["key"]]
    return f"https://drive.google.com/uc?export=download&id={DIAG_FILES[t['key']]}"


def free_href(root, k=None, g=None):
    q = "&".join(x for x in (f"contest={k}" if k else "", f"grade={g}" if g else "") if x)
    return f"{root}free/" + (f"?{q}" if q else "")


# Which key moves each grade (and each grade and contest) really needs (Nov 12, Jian: "Why they have all have 40 key
# moves?"). Built from the tools tagged on the real past tests in the Past Test Database; see "source" in the file.
_GT_PATH = os.path.join(ROOT, "data/grade_tools.json")
GRADE_TOOLS = json.load(open(_GT_PATH)) if os.path.exists(_GT_PATH) else {}


def grade_lessons(lessons, g, k=None):
    """The lessons for a grade (or a grade and contest), most-used first, only those with a video out."""
    nums = (GRADE_TOOLS.get("by_combo", {}).get(f"{g}|{k}") if k else GRADE_TOOLS.get("by_grade", {}).get(str(g)))
    if nums is None and GRADE_TOOLS:
        nums = []  # no real tests logged for this grade and contest: only lessons titled for this grade (below)
    if nums is None:
        return [l for l in lessons if str(l["grade"]) == str(g) and (k is None or k in l["contests"]) and l["live"]]
    by = {int(l["tool_num"]): l for l in lessons}
    out = [by[n] for n in nums if n in by and by[n]["live"]]
    # Nov 13: lessons the test database hasn't tagged yet (Tools #41 on) join the grades in their own title.
    tagged = {int(t) for v in GRADE_TOOLS.get("by_grade", {}).values() for t in v}
    out += [l for l in lessons if int(l["tool_num"]) not in tagged and l["live"] and int(g) in title_grades(l)
            and (k is None or k in l["contests"])]
    # Nov 13: Tools #78-81 are Grades 1-2 versions of grade-5 tools with the same name; on a page for their own
    # grade, show only the version made for that grade.
    own = {l["tool"] for l in out if int(g) in title_grades(l)}
    return [l for l in out if l["tool"] not in own or int(g) in title_grades(l)]


def title_grades(l):
    """Grades named at the end of a lesson's YouTube title: 'Grade 5-6', '4th Grade', '1st & 2nd Grade', 'Middle School'."""
    tail = l.get("youtube_title", "").split("|")[-1]
    if "Middle School" in tail:
        return range(6, 9)
    if "High School" in tail:  # Nov 13: AMC 10 lessons (Tools #82-85) are Grades 9-10; AMC 12 lessons (#90-93, grade 11) are 11-12
        return range(11, 13) if int(l["grade"]) >= 11 else range(9, 11)
    nums = [int(x) for x in re.findall(r"\d+", tail)]
    return range(min(nums), max(nums) + 1) if nums else [int(l["grade"])]


def combo_lessons(lessons, g, k):
    return grade_lessons(lessons, g, k) if offered(k, g) else []


def combo_tests(g, k):
    return [t for t in TEST_SETS if t["contest"] == k and int(g) in t["grades"]]


def combo_live(lessons, g, k):
    """A grade and contest pair gets its own page once it has a lesson or a live test."""
    return offered(k, g) and bool(dict(GRADES).get(str(g))) and bool(combo_lessons(lessons, g, k)) or any(test_live(t) for t in combo_tests(g, k))


def contest_picker(lessons, g, root, current=None):
    on = lambda x: ' pk-on" aria-current="page' if x == current else ""
    items = [f'<a class="pk{on(None)}" href="{root}grade-{g}/">All contests</a>'] if dict(GRADES).get(str(g)) else []
    for k, C in CONTESTS.items():
        if not offered(k, g):
            continue
        if combo_live(lessons, g, k):
            items.append(f'<a class="pk{on(k)}" href="{root}grade-{g}/{k}/">{e(C["name"])}</a>')
        else:
            items.append(f'<span class="pk pk-off">{e(C["name"])}<small>soon</small></span>')
    return (f'<div class="picker"><p class="pk-h">Pick a contest</p>'
            f'<div class="pk-row">{"".join(items)}</div></div>')


def grade_picker(lessons, k, root, current=None):
    items = []
    for g, _ in GRADES:
        if not offered(k, g):
            continue
        badge = f'<span class="gl-badge gc-{g}">{g}</span>'
        if combo_live(lessons, g, k):
            cur = ' pk-on" aria-current="page' if str(g) == str(current) else ""
            items.append(f'<a class="pk pk-g{cur}" href="{root}grade-{g}/{k}/">{badge}Grade {g}</a>')
        else:
            items.append(f'<span class="pk pk-g pk-off">{badge}Grade {g}<small>soon</small></span>')
    return (f'<div class="picker"><p class="pk-h">Pick a grade</p>'
            f'<div class="pk-row pk-grades">{"".join(items)}</div></div>')


def test_blocks(root, tests, g=None):
    """One box per test set: its free diagnostic and practice tests, or Coming soon. g preselects the grade on /free."""
    blocks = []
    for t in tests:
        who = grades_label(t["grades"])
        if test_live(t):
            btns = (f'<a class="btn btn-primary" href="{diag_url(t)}" rel="noopener">Download free test</a>'
                    if t["diag"] else "")
            btns += (f'<a class="btn btn-ghost-d" href="{root}mock-tests/{t.get("anchor", "")}">Practice tests</a>' if t["practice"] and SHOP.get("live")
                     else '<span class="btn btn-ghost-d btn-off">Practice tests soon</span>')
            blocks.append(f'<div class="combo-tests"><div><p class="eyebrow">Tests</p><h2>{t["label"]} tests, {who}</h2>'
                          f'<p>Printable, with a worked answer key.</p></div>'
                          f'<div class="combo-btns">{btns}</div></div>')
        else:
            blocks.append(f'<div class="combo-tests combo-soon"><div><p class="eyebrow">Tests</p>'
                          f'<h2>{t["label"]} tests, {who}</h2><p>Coming soon.</p></div></div>')
    return blocks


def page_combo(lessons, g, k):
    """grade-N/<contest>/: the lessons and tests for one grade and one contest, with both pickers on top."""
    root = "../../"
    C = CONTESTS[k]
    sub = combo_lessons(lessons, g, k)
    tests = combo_tests(g, k)
    slug = f"grade-{g}/{k}"
    blocks = test_blocks(root, tests, g)
    if sub:
        n_live = sum(l["live"] for l in sub)
        inner = (f'<div class="sk-top"><p class="sk-count"><b>{len(sub)}</b> key moves in {len(topic_groups(sub))} topics'
                 f'{f", {n_live} with a video now" if 0 < n_live < len(sub) else ""}.</p></div>'
                 f'<nav class="sk-jump" aria-label="Topics">' + "".join(
                     f'<a href="#topic-{L.lower()}"><b>{L}</b> {e(n)}</a>' for L, n, _ in topic_groups(sub)) + '</nav>'
                 + skill_list(sub, root))
    else:
        inner = ('<div class="empty"><h2>Lessons are on the way</h2>'
                 f'<p>We are building this set now.</p><a class="btn btn-primary" href="{root}lessons/">See all lessons</a></div>')
    body = head(f"Grade {g} {C['name']} Prep: Lessons and Tests | {NAME}",
                f"Grade {g} {C['name']} prep: free video lessons on the key moves that come up most, plus practice tests.",
                f"{slug}/", root)
    body += nav(root, f"grade-{g}")
    body += f"""<section class="page-head">
 <div class="wrap ph-badge">
  <span class="gl-badge gc-{g} gl-big">{g}</span><div>
  <h1>Grade {g} <span class="ph-sep">&middot;</span> {e(C['name'])}</h1>
  <p class="lead">Lessons and tests for {e(C['name'])}, Grade {g}. Independent practice, not affiliated with {e(C['name'])}.</p>
  </div>
 </div>
 {f'<div class="wrap">{playlist_links(g, k)}</div>' if playlist_links(g, k) else ""}
 <div class="wrap pickers">{contest_picker(lessons, g, root, k)}{grade_picker(lessons, k, root, g)}</div>
</section>
<section class="sec sec-tight"><div class="wrap">{"".join(blocks)}{glance(k)}{inner}</div></section>
"""
    body += foot(root)
    write(f"{slug}/index.html", body)


# Contest format at a glance (Nov 11 overnight, toward "insanely useful for parents"). Source: the Contests tab of the
# Past Test Database, which Jian's tests were logged against. Dates are left out on purpose: they move every year.
CONTEST_FACTS = {
    "kangaroo": dict(who="Grades K to 12. Our tests cover grades 1 to 6, in pairs (1-2, 3-4, 5-6)",
                     rows=[("Questions", "24 for grades 1 to 4, 30 for grades 5 and 6. Multiple choice, 5 options."),
                           ("Time", "75 minutes"),
                           ("Scoring", "3, 4 and 5-point sections. The later problems are harder and worth more.")],
                     q=30, mins=75, pace_label="Pace, grades 5 and 6"),
    "noetic": dict(who="Grades 2 to 5, one test for each grade",
                   rows=[("Questions", "20 short-answer problems"),
                         ("Time", "50 minutes online, no calculator"),
                         ("When", "Fall and Spring"),
                         ("Difficulty", "Problems 1 to 6 easy, 7 to 14 medium, 15 to 20 hard")],
                   q=20, mins=50),
    "mathcounts": dict(who="Grades 6 to 8",
                       rows=[("Sprint round", "30 problems in 40 minutes, no calculator"),
                             ("Target round", "8 problems, given in pairs"),
                             ("Team round", "10 problems"),
                             ("Countdown", "A fast head-to-head round")],
                       q=30, mins=40, pace_label="Sprint round pace"),
    "amc8": dict(who="Grade 8 and below",
                 rows=[("Questions", "25 multiple choice, 5 options"),
                       ("Time", "40 minutes, no calculator"),
                       ("Scoring", "One point for each correct answer"),
                       ("When", "Once a year, in January"),
                       ("Difficulty", "It climbs: the last few problems are the hardest")],
                 q=25, mins=40),
    "amc10": dict(who="Grade 10 and below",
                  rows=[("Questions", "25 multiple choice"),
                        ("Time", "75 minutes"),
                        ("Scoring", "A blank earns partial credit, so guessing can cost points")],
                  q=25, mins=75),
    "amc12": dict(who="Grade 12 and below",
                  rows=[("Questions", "25 multiple choice"),
                        ("Time", "75 minutes"),
                        ("Scoring", "A blank earns partial credit, so guessing can cost points")],
                  q=25, mins=75),
    "olympiad": dict(who="MOEMS: Division E for grades 4 to 6, Division M for grades 6 to 8",
                     rows=[("Contests", "5 a year, from November to March"),
                           ("Questions", "5 short-answer problems in each contest"),
                           ("Time", "30 minutes for each contest, no calculator")]),
}


def pace(q, mins):
    s = round(mins * 60 / q)
    m, r = divmod(s, 60)
    return (f"{m} min {r} s" if m and r else f"{m} min" if m else f"{r} s") + " a problem"


def glance(k):
    """The 'at a glance' card for a contest: who takes it, the format, and the pace to practice at."""
    F = CONTEST_FACTS.get(k)
    if not F:
        return ""
    rows = [("Who", F["who"])] + F["rows"]
    if F.get("q"):
        rows.append((F.get("pace_label", "Pace"), f'About {pace(F["q"], F["mins"])}. Practice with a timer at this speed.'))
    dl = "".join(f'<div><dt>{e(a)}</dt><dd>{e(b)}</dd></div>' for a, b in rows)
    return (f'<section class="glance" aria-labelledby="glance-{k}"><h2 id="glance-{k}">{e(CONTESTS[k]["name"])} at a glance</h2>'
            f'<dl>{dl}</dl><p class="glance-note">Formats can change. Check the contest\'s own site before test day.</p></section>')


def page_group(slug, title, h1, lead, lessons, desc, soon=False, active=None, badge=None, picker="", tests=True, extra="", pl="", ld=""):
    root = "../"
    n_live = sum(l["live"] for l in lessons)
    top = (f'<div class="sk-top"><p class="sk-count"><b>{len(lessons)}</b> key moves in {len(topic_groups(lessons))} topics'
           f'{f", {n_live} with a video now" if 0 < n_live < len(lessons) else ""}.</p>'
           f'<div class="sk-links">'
           + (f'<a class="btn btn-ghost-d" href="{root}mock-tests/{next((t.get("anchor", "") for t in TEST_SETS if t["practice"] and t["contest"] == tests), "")}">Practice tests</a>'
              if tests is True or any(t["practice"] and t["contest"] == tests for t in TEST_SETS) else "")
           + f'<a class="btn btn-ghost-d" href="{root}lessons/">Watch as videos</a></div></div>'
           f'<nav class="sk-jump" aria-label="Topics">' + "".join(
               f'<a href="#topic-{L.lower()}"><b>{L}</b> {e(n)}</a>' for L, n, _ in topic_groups(lessons)) + '</nav>')
    body = head(title, desc, f"{slug}/", root, extra=ld)
    body += nav(root, active or slug)
    if lessons:
        inner = top + skill_list(lessons, root)
    else:
        inner = f"""<div class="empty">
  <h2>Lessons are on the way</h2>
  <p>We are building this set now. Meanwhile, the key moves that are out already help on most contests.</p>
  <a class="btn btn-primary" href="{root}lessons/">See all lessons</a>
 </div>"""
    body += f"""<section class="page-head">
 <div class="wrap{" ph-badge" if badge else ""}">
  {f'<span class="gl-badge gc-{e(badge)} gl-big">{e(badge)}</span>' if badge else ""}<div>
  <h1>{h1}</h1>
  <p class="lead">{lead}</p>
  </div>
 </div>
 {f'<div class="wrap">{pl}</div>' if pl else ""}
 {f'<div class="wrap pickers">{picker}</div>' if picker else ""}
</section>
<section class="sec sec-tight"><div class="wrap">{extra}{glance(tests) if isinstance(tests, str) else ""}{inner}</div></section>
"""
    has_box = isinstance(tests, str) and any(t["diag"] and t["contest"] == tests for t in TEST_SETS)
    body += ("" if has_box else test_cta(root, contest=tests if isinstance(tests, str) else None)) + foot(root)
    write(f"{slug}/index.html", body)


_PL_PATH = os.path.join(ROOT, "data/playlists.json")
PLAYLISTS = [p for p in (json.load(open(_PL_PATH))["playlists"] if os.path.exists(_PL_PATH) else []) if p.get("public")]


def playlist_links(grade=None, contest=None):
    """'Watch the playlist' buttons for a grade, a contest, or both (Nov 12). Only public playlists show.
    Grade + contest: that contest's playlist for the grade, else the grade's all-contests one."""
    g = int(grade) if grade else None
    if g and contest:
        pls = [p for p in PLAYLISTS if p["contest"] == contest and g in p["grades"]] or \
              [p for p in PLAYLISTS if p["contest"] is None and g in p["grades"]]
    elif g:
        pls = [p for p in PLAYLISTS if g in p["grades"]]
    else:
        pls = [p for p in PLAYLISTS if p["contest"] == contest]
    if not pls:
        return ""
    # Nov 12, Jian: "all contests close to each other together, like noetic grade 4, noetic grade 5".
    # Grouped by contest (site order), lowest grade first; the all-contests playlist goes last.
    order = list(CONTESTS)
    pls = sorted(pls, key=lambda p: (p["contest"] is None, order.index(p["contest"]) if p["contest"] in order else 99,
                                     min(p["grades"])))
    return '<div class="pl-row">' + "".join(
        f'<a class="pl-btn" href="https://www.youtube.com/playlist?list={e(p["id"])}" rel="noopener">'
        f'<span class="pl-ic" aria-hidden="true"><svg viewBox="0 0 24 24" width="18" height="18"><path d="M8 5v14l11-7z" fill="#fff"/></svg></span>'
        f'<span class="pl-tx"><b>Watch the playlist</b><small>{e(p["title"])}. Save it on YouTube.</small></span></a>'
        for p in pls) + '</div>'


YES = '<span class="yes" role="img" aria-label="Yes"></span>'


def pack_preview(key):
    """A real page from a pack, QR code ringed, with "Stuck? Scan the code for the video solution." (Nov 23, Jian: "Approve")."""
    rel = f"/assets/img/packs/{key}-preview.webp"
    if not os.path.exists(os.path.join(ROOT, rel.lstrip("/"))):
        return ""
    return (f'<img class="pack-peek" src="{rel}" width="640" height="592" loading="lazy" '
            f'alt="A real page from this pack: each question has a QR code beside it. Stuck? Scan the code for the video solution.">')


def moems_section(root, shop):
    """MOEMS-style Grades 4 to 6 practice tests (Payhip, Nov 11): pack and singles, same layout as the Noetic block."""
    m, live = shop.get("moems"), shop["live"]
    if not m:
        return ""
    # Nov 12: all 10 seasons and the pack are live on Payhip again.
    pack = ""
    if m.get("pack"):
        pack_btn = (f'<a class="btn btn-primary btn-lg" href="{e(m["pack"])}">Buy all 10 for {PACK_PRICE}</a>' if live
                    else '<span class="btn btn-disabled btn-lg" aria-disabled="true">Coming soon</span>')
        pack = f"""<div class="plan plan-pack">
    <p class="ribbon">Best value</p>
    <p class="eyebrow">All 10 tests</p>
    <h2>MOEMS-style Practice Pack</h2>
    <p class="price"><b>{PACK_PRICE}</b> <s>$39.90</s> <span class="save">Save {PACK_SAVE}</span></p>
    <ul class="facts-row"><li>Grades 4 to 6</li><li>10 tests</li></ul>
    {pack_preview("moems")}
    {pack_btn}
    {FINAL_SALE}
   </div>"""
    singles = "\n".join(
        f'    <li><span><b>MOEMS-style Practice Test {n}</b><small>Full season: 25 problems, answer key</small></span><em>{SINGLE_PRICE}</em>'
        + (f'<a class="btn btn-buy" href="{e(u)}">Buy</a>' if live else '<span class="soon-tag">Coming soon</span>') + '</li>'
        for n, u in enumerate(m["tests"], 1))
    return f"""<section class="sec sec-alt" id="moems">
 <div class="wrap">
  <p class="eyebrow">MOEMS-style &middot; Grades 4 to 6</p>
  <h2>MOEMS-style practice tests</h2>
  <p class="lead">Each test is a full season: 5 contests of 5 problems, 30 minutes per contest, written answers, no calculator. Worked answer key.</p>
  {QR_LINE}
  <div class="plans{"" if pack else " plans-2"}">
   <div class="plan plan-free">
    <p class="eyebrow">Start here</p>
    <h2>MOEMS-style diagnostic</h2>
    <p class="price"><b>Free</b></p>
    <ul class="facts-row"><li>PDF</li><li>Answer key</li><li>Share with your class</li></ul>
    <a class="btn btn-primary btn-lg" href="{free_href(root, "olympiad", 5)}">Get the diagnostic</a>
   </div>
   <div class="plan">
    <p class="eyebrow eyebrow-n">One test</p>
    <h2>MOEMS-style test</h2>
    <p class="price"><b>{SINGLE_PRICE}</b> each</p>
    <ul class="facts-row"><li>Grades 4 to 6</li><li>PDF</li><li>25 problems</li></ul>
    <a class="btn btn-ghost-d btn-lg" href="#moems-singles">Choose a test</a>
   </div>
   {pack}
  </div>
  <details class="qa singles-box" id="moems-singles"{" open" if live else ""}>
   <summary>MOEMS-style tests, {SINGLE_PRICE} each</summary>
   <ul class="singles">
{singles}
   </ul>
   {FINAL_SALE}
  </details>
  <p class="test-note">"MOEMS-style" tests are written in the style of the Math Olympiads for Elementary and Middle Schools. Key Move Math is not affiliated with or endorsed by MOEMS. Every problem is our own.</p>
 </div>
</section>"""


# Nov 13, Jian: "Make sure the refund policy is clear. There's no refund." Shown under every Buy button and in the footer.
FINAL_SALE = '<p class="final-sale">All sales are final. No refunds on digital downloads.</p>'
# Nov 13, Jian approved affiliates. Signup link copied from his Payhip Marketing > Affiliates page.
AFFILIATE_SIGNUP = "https://payhip.com/auth/register/af6af2be89010ee"
QR_LINE = '<p class="qr-line"><span class="qr-ico" aria-hidden="true"></span>A QR code next to every question opens a full video lesson on its key move.</p>'


def contest_tests_section(root, shop, key, label, grades, contest, diag_grade, lead, single_small, single_facts, pack_name, pack_facts, note, alt=False, diag=True, single_name=None, soon=False):
    """A contest's practice tests on /mock-tests (pack and singles), the MOEMS layout: AMC 8-style and MATHCOUNTS-style (Nov 13).
    soon=True (Nov 22, AMC 12-style): no store links yet, so the pack box shows Coming soon beside the free diagnostic."""
    m, live = shop.get(key), shop["live"]
    if not m and soon:
        m, live = {"pack": "", "tests": []}, False
    if not m:
        return ""
    pack_btn = (f'<a class="btn btn-primary btn-lg" href="{e(m["pack"])}">Buy all 10 for {PACK_PRICE}</a>' if live
                else '<span class="btn btn-disabled btn-lg" aria-disabled="true">Coming soon</span>')
    singles = "\n".join(
        f'    <li><span><b>{single_name or label} Practice Test {n}</b><small>{single_small}</small></span><em>{SINGLE_PRICE}</em>'
        + (f'<a class="btn btn-buy" href="{e(u)}">Buy</a>' if live else '<span class="soon-tag">Coming soon</span>') + '</li>'
        for n, u in enumerate(m["tests"], 1))
    li = lambda xs: "".join(f"<li>{x}</li>" for x in xs)
    return f"""<section class="sec{" sec-alt" if alt else ""}" id="{key}">
 <div class="wrap">
  <p class="eyebrow">{label} &middot; {grades}</p>
  <h2>{label} practice tests</h2>
  <p class="lead">{lead}</p>
  {QR_LINE}
  <div class="plans{"" if diag and m["tests"] else " plans-2"}">{f"""
   <div class="plan plan-free">
    <p class="eyebrow">Start here</p>
    <h2>{label} diagnostic</h2>
    <p class="price"><b>Free</b></p>
    <ul class="facts-row"><li>PDF</li><li>Answer key</li><li>Share with your class</li></ul>
    <a class="btn btn-primary btn-lg" href="{free_href(root, contest, diag_grade)}">Get the diagnostic</a>
   </div>""" if diag else ""}
{f"""   <div class="plan">
    <p class="eyebrow eyebrow-n">One test</p>
    <h2>{label} test</h2>
    <p class="price"><b>{SINGLE_PRICE}</b> each</p>
    <ul class="facts-row">{li(single_facts)}</ul>
    <a class="btn btn-ghost-d btn-lg" href="#{key}-singles">Choose a test</a>
   </div>""" if m["tests"] else ""}
   <div class="plan plan-pack">
    <p class="ribbon">Best value</p>
    <p class="eyebrow">All 10 tests</p>
    <h2>{pack_name}</h2>
    <p class="price"><b>{PACK_PRICE}</b>{f' <s>$39.90</s> <span class="save">Save {PACK_SAVE}</span>' if m["tests"] else ""}</p>
    <ul class="facts-row">{li(pack_facts)}</ul>
    {pack_preview(key)}
    {pack_btn}
    {FINAL_SALE if m["pack"] else ""}
   </div>
  </div>
{f"""  <details class="qa singles-box" id="{key}-singles"{" open" if live else ""}>
   <summary>{label} tests, {SINGLE_PRICE} each</summary>
   <ul class="singles">
{singles}
   </ul>
   {FINAL_SALE}
  </details>""" if m["tests"] else ""}
  <p class="test-note">{note}</p>
 </div>
</section>"""


def moems68_section(root, shop):
    """MOEMS-style Grades 6-8 (Payhip, Nov 14, Jian's "Go"): full seasons in the Division M style, with its free diagnostic."""
    return contest_tests_section(
        root, shop, "moems68", "MOEMS-style", "Grades 6 to 8", "olympiad", 7,
        "Each test is a full season: 5 contests of 5 problems, 30 minutes per contest, written answers, no calculator. Worked answer key. A step up from Grades 4 to 6: number theory, counting, ratios, algebra word problems and geometry.",
        "Full season: 25 problems, answer key", ["Grades 6 to 8", "PDF", "25 problems"],
        "MOEMS-style Grades 6-8 Practice Pack", ["Grades 6 to 8", "10 tests"],
        '"MOEMS-style" tests are written in the style of the Math Olympiads for Elementary and Middle Schools. Key Move Math is not affiliated with or endorsed by MOEMS. Every problem is our own.',
        single_name="MOEMS-style Grades 6-8")


def amc8_section(root, shop):
    return contest_tests_section(
        root, shop, "amc8", "AMC 8-style", "Grades 6 to 8", "amc8", 7,
        "25 multiple-choice problems in 40 minutes, no calculator, with an answer key.",
        "25 problems, 40 minutes, answer key", ["Grades 6 to 8", "PDF", "40 min"],
        "AMC 8-style Countdown Pack", ["Grades 6 to 8", "10 tests", "Week-by-week plan"],
        '"AMC 8-style" tests are written in the style of the AMC 8. Key Move Math is not affiliated with or endorsed by the MAA. Every problem is our own.',
        alt=True)


def amc10_section(root, shop):
    """AMC 10-style Grades 9 and 10 (Payhip, Nov 14, Jian: "List AMC 10 tests"), with its free diagnostic.
    Real AMC 10A walkthroughs (Nov 27) show above it once each video is public."""
    return past_box("amc10a", "AMC 10A") + past_box("amc10b", "AMC 10B") + contest_tests_section(
        root, shop, "amc10", "AMC 10-style", "Grades 9 and 10", "amc10", 10,
        "25 multiple-choice problems in 75 minutes, no calculator, with an answer key.",
        "25 problems, 75 minutes, answer key", ["Grades 9 and 10", "PDF", "75 min"],
        "AMC 10-style Practice Pack", ["Grades 9 and 10", "10 tests"],
        '"AMC 10-style" tests are written in the style of the AMC 10. Key Move Math is not affiliated with or endorsed by the MAA. Every problem is our own.',
        alt=True)


def amc12_section(root, shop):
    """AMC 12-style Grades 11 and 12 (Nov 22): free diagnostic, pack and Tests 1-10 on Payhip (Jian: "List them")."""
    return contest_tests_section(
        root, shop, "amc12", "AMC 12-style", "Grades 11 and 12", "amc12", 11,
        "25 multiple-choice problems in 75 minutes, no calculator, with an answer key. AMC 10 topics plus trig, logarithms and complex numbers.",
        "25 problems, 75 minutes, answer key", ["Grades 11 and 12", "PDF", "75 min"],
        "AMC 12-style Practice Pack", ["Grades 11 and 12", "10 tests"],
        '"AMC 12-style" tests are written in the style of the AMC 12. Key Move Math is not affiliated with or endorsed by the MAA. Every problem is our own.',
        soon=True)


def mathcounts_section(root, shop):
    """MATHCOUNTS-style Grades 6 to 8 (Payhip, Nov 13): Sprint + Target rounds."""
    return contest_tests_section(
        root, shop, "mathcounts", "MATHCOUNTS-style", "Grades 6 to 8", "mathcounts", 7,
        "Each test has a Sprint round (30 problems, 40 minutes, no calculator) and a Target round (8 problems in pairs, calculator allowed), with an answer key.",
        "Sprint + Target rounds, answer key", ["Grades 6 to 8", "PDF", "Sprint + Target"],
        "MATHCOUNTS-style Practice Pack", ["Grades 6 to 8", "10 tests"],
        '"MATHCOUNTS-style" tests are written in the style of MATHCOUNTS competitions. Key Move Math is not affiliated with or endorsed by the MATHCOUNTS Foundation. Every problem is our own.')


def kangaroo56_section(root, shop):
    """Kangaroo-style Grades 5-6 (Payhip, Nov 14; Jian cut the pack to 10 tests), with its free diagnostic."""
    return contest_tests_section(
        root, shop, "kangaroo56", "Kangaroo-style", "Grades 5 and 6", "kangaroo", 5,
        "24 multiple-choice problems in three parts (3, 4 and 5 points), easy to hard, 75 minutes, no calculator, with an answer key. Lots of spatial puzzles: nets, cube stacks, folds, views and mirrors.",
        "24 problems, 75 minutes, answer key", ["Grades 5 and 6", "PDF", "75 min"],
        "Kangaroo-style Grades 5-6 Practice Pack", ["Grades 5 and 6", "10 tests"],
        '"Kangaroo-style" tests are written in the style of Math Kangaroo. Key Move Math is not affiliated with or endorsed by Math Kangaroo. Every problem is our own.',
        alt=True, single_name="Kangaroo-style Grades 5-6")


def kangaroo34_section(root, shop):
    """Kangaroo-style Grades 3-4 (Payhip, Nov 13). No diagnostic card until Jian shares the 3-4 diagnostic."""
    return contest_tests_section(
        root, shop, "kangaroo34", "Kangaroo-style", "Grades 3 and 4", "kangaroo", 3,
        "24 multiple-choice problems in three parts (3, 4 and 5 points), easy to hard, 75 minutes, no calculator, with an answer key. Plenty of picture puzzles: mirrors, cube nets, folding, views from above.",
        "24 problems, 75 minutes, answer key", ["Grades 3 and 4", "PDF", "75 min"],
        "Kangaroo-style Grades 3-4 Practice Pack", ["Grades 3 and 4", "10 tests"],
        '"Kangaroo-style" tests are written in the style of Math Kangaroo. Key Move Math is not affiliated with or endorsed by Math Kangaroo. Every problem is our own.',
        diag=False, single_name="Kangaroo-style Grades 3-4")

def noetic4_section(root, shop):
    """Noetic-style Grade 4 (Payhip, Nov 13), with its free diagnostic."""
    return contest_tests_section(
        root, shop, "noetic4", "Noetic-style", "Grade 4", "noetic", 4,
        "20 problems, easy to hard, 50 minutes, no calculator, with a worked answer key.",
        "20 problems, 50 minutes, answer key", ["Grade 4", "PDF", "50 min"],
        "Noetic-style Grade 4 Practice Pack", ["Grade 4", "10 tests", "60 pages"],
        TEST_NOTE, single_name="Noetic-style Grade 4")


def noetic23_section(root, shop, g):
    """Noetic-style Grade 2 / Grade 3 (Payhip, Nov 22, Jian: "List both"): pack only, with its free diagnostic."""
    return contest_tests_section(
        root, shop, f"noetic{g}", "Noetic-style", f"Grade {g}", "noetic", g,
        "20 problems, easy to hard, 50 minutes, no calculator, with a worked answer key.",
        "", [], f"Noetic-style Grade {g} Practice Pack", [f"Grade {g}", "10 tests", "PDF"],
        TEST_NOTE, single_name=f"Noetic-style Grade {g}")


def kangaroo12_section(root, shop):
    """Kangaroo-style Grades 1-2 (Payhip, Nov 13), with its free diagnostic (Nov 14)."""
    return contest_tests_section(
        root, shop, "kangaroo12", "Kangaroo-style", "Grades 1 and 2", "kangaroo", 1,
        "24 multiple-choice problems in three parts (3, 4 and 5 points), easy to hard, 75 minutes, no calculator, with an answer key. Lots of pictures: shapes, patterns, counting and simple puzzles.",
        "24 problems, 75 minutes, answer key", ["Grades 1 and 2", "PDF", "75 min"],
        "Kangaroo-style Grades 1-2 Practice Pack", ["Grades 1 and 2", "10 tests"],
        '"Kangaroo-style" tests are written in the style of Math Kangaroo. Key Move Math is not affiliated with or endorsed by Math Kangaroo. Every problem is our own.',
        alt=True, single_name="Kangaroo-style Grades 1-2")


def page_tests(lessons, shop):
    """Mock tests as a pricing page (Nov 11): free vs single vs pack, what every test holds, sample pages, FAQ.
    Buy buttons link to Payhip only when shop["live"]; until then they say Coming soon and the free test is the action."""
    root = "../"
    live = shop["live"]
    faq_html, _ = faq(("pack", "when", "misses", "original", "independent"))
    if live:
        pack_btn = f'<a class="btn btn-primary btn-lg" href="{e(shop["pack"])}">Buy all 10 for {PACK_PRICE}</a>'
        single_btn = '<a class="btn btn-ghost-d btn-lg" href="#singles">Choose a test</a>'
    else:
        pack_btn = '<span class="btn btn-disabled btn-lg" aria-disabled="true">Coming soon</span>'
        single_btn = '<span class="btn btn-disabled btn-lg" aria-disabled="true">Coming soon</span>'
    soon_note = "" if live else f'<p class="small">Checkout opens soon. <a href="{root}free/">Start with the free test</a>.</p>'
    singles = "\n".join(
        f'    <li><span><b>Noetic-style Grade 5 Practice Test {n}</b><small>20 problems, 50 minutes, answer key</small></span><em>$3.99</em>'
        + (f'<a class="btn btn-buy" href="{e(u)}">Buy</a>' if live else '<span class="soon-tag">Coming soon</span>') + '</li>'
        for n, u in enumerate(shop["tests"], 1))
    body = head(f"Practice Tests: Kangaroo, Noetic, MOEMS, AMC 8, AMC 10, MATHCOUNTS-style | {NAME}",
                "Kangaroo-style Grades 1-4, Noetic-style Grades 4 and 5, MOEMS-style Grades 4 to 6, AMC 8-style and MATHCOUNTS-style Grades 6 to 8, and AMC 10-style Grades 9 and 10 practice tests from $3.99, each with an answer key and a QR code by every question.",
                "mock-tests/", root)
    body += nav(root, "tests")
    body += f"""<section class="page-head">
 <div class="wrap">
  <p class="eyebrow">Practice tests</p>
  <h1>Practice tests</h1>
  <p class="lead">Real contest length, with a worked answer key.</p>
  <p class="pt-jump"><a href="#noetic">Noetic-style, Grade 5</a><a href="#moems">MOEMS-style, Grades 4 to 6</a>{'<a href="#moems68">MOEMS-style, Grades 6 to 8</a>' if SHOP.get("moems68") else ""}<a href="#amc8">AMC 8-style, Grades 6 to 8</a><a href="#mathcounts">MATHCOUNTS-style, Grades 6 to 8</a><a href="#kangaroo56">Kangaroo-style, Grades 5 and 6</a><a href="#kangaroo34">Kangaroo-style, Grades 3 and 4</a><a href="#kangaroo12">Kangaroo-style, Grades 1 and 2</a><a href="#noetic4">Noetic-style, Grade 4</a><a href="#noetic3">Noetic-style, Grade 3</a><a href="#noetic2">Noetic-style, Grade 2</a>{'<a href="#amc10">AMC 10-style, Grades 9 and 10</a>' if SHOP.get("amc10") else ""}<a href="#amc12">AMC 12-style, Grades 11 and 12</a></p>
  {sale_banner(root, " sale-page")}
 </div>
</section>
{qr_feature(root, cta=False)}
{study_feature(root, cta=False)}
<section class="sec sec-tight" id="noetic">
 <div class="wrap">
  <p class="eyebrow">Noetic-style &middot; Grade 5</p>
  <h2>Noetic-style Grade 5 practice tests</h2>
  {QR_LINE}
  <div class="plans">
   <div class="plan plan-free">
    <p class="eyebrow">Start here</p>
    <h2>Noetic-style diagnostic</h2>
    <p class="price"><b>Free</b></p>
    <ul class="facts-row"><li>PDF</li><li>Answer key</li><li>Share with your class</li></ul>
    <a class="btn btn-primary btn-lg" href="{root}free/">Get the diagnostic</a>
   </div>
   <div class="plan">
    <p class="eyebrow eyebrow-n">One test</p>
    <h2>Noetic-style Grade 5 test</h2>
    <p class="price"><b>$3.99</b> each</p>
    <ul class="facts-row"><li>Noetic-style</li><li>Grade 5</li><li>PDF</li><li>50 min</li></ul>
    {single_btn}
   </div>
   <div class="plan plan-pack">
    <p class="ribbon">Best value</p>
    <p class="eyebrow">All 10 tests</p>
    <h2>Noetic-style Grade 5 Practice Pack</h2>
    <p class="price"><b>{PACK_PRICE}</b> <s>$39.90</s> <span class="save">Save {PACK_SAVE}</span></p>
    <ul class="facts-row"><li>Noetic-style</li><li>Grade 5</li><li>10 tests</li><li>60 pages</li></ul>
    {pack_preview("noetic")}
    {pack_btn}
    {FINAL_SALE}
   </div>
  </div>
  {soon_note}
  <p class="test-note">{TEST_NOTE}</p>
 </div>
</section>
{moems_section(root, shop)}
{moems68_section(root, shop)}
{amc8_section(root, shop)}
{mathcounts_section(root, shop)}
{kangaroo56_section(root, shop)}
{kangaroo34_section(root, shop)}
{kangaroo12_section(root, shop)}
{noetic4_section(root, shop)}
{noetic23_section(root, shop, 3)}
{noetic23_section(root, shop, 2)}
{amc10_section(root, shop)}
{amc12_section(root, shop)}
<section class="sec">
 <div class="wrap">
  <h2>Compare</h2>
  <div class="cmp-wrap">
   <table class="cmp">
    <thead><tr><th scope="col"><span class="vh">Feature</span></th><th scope="col">Diagnostic</th><th scope="col">One test</th><th scope="col" class="cmp-best">Pack</th></tr></thead>
    <tbody>
     <tr><th scope="row">Problems</th><td>20</td><td>20</td><td class="cmp-best">200</td></tr>
     <tr><th scope="row">Easy to hard, 50 min</th><td>{YES}</td><td>{YES}</td><td class="cmp-best">{YES}</td></tr>
     <tr><th scope="row">Worked answer key</th><td>{YES}</td><td>{YES}</td><td class="cmp-best">{YES}</td></tr>
     <tr><th scope="row">Lesson QR on every problem</th><td>{YES}</td><td>{YES}</td><td class="cmp-best">{YES}</td></tr>
     <tr><th scope="row">Contest style</th><td>Noetic</td><td>Noetic</td><td class="cmp-best">Noetic</td></tr>
     <tr><th scope="row">Grade</th><td>5</td><td>5</td><td class="cmp-best">5</td></tr>
     <tr><th scope="row">Price</th><td>Free</td><td>$3.99</td><td class="cmp-best">{PACK_PRICE}</td></tr>
    </tbody>
   </table>
  </div>
  {samples(root, ("practice", "key", "diagnostic"))}
 </div>
</section>
<section class="sec">
 <div class="wrap">
  <details class="qa singles-box" id="singles"{" open" if live else ""}>
   <summary>All 10 Noetic-style single tests, $3.99 each</summary>
   <ul class="singles">
{singles}
   </ul>
   {FINAL_SALE}
  </details>
  {faq_html}
 </div>
</section>
"""
    body += foot(root)
    write("mock-tests/index.html", body)


# Free diagnostic tests (Nov 11). Jian, later that day: "People can just download. I don't need form. No need for
# password. Free diagnostic sits next to paid additional practice tests". Each pick on /free shows its PDF download
# beside that contest's paid practice tests, or a short Coming soon line where none are on sale yet.


def store_of(t):
    """Payhip links for a test set: data/shop.json top level is Noetic G5, other sets sit under their own key."""
    return SHOP.get(t["store"], {}) if t.get("store") else SHOP


def sale_now():
    """True while the Black Friday code works (the build runs every hour, so the line comes and goes on its own)."""
    if not SALE["code"]:
        return False
    n = datetime.now(timezone.utc)
    return datetime.fromisoformat(SALE["start"]) <= n <= datetime.fromisoformat(SALE["end"])


def sale_line():
    return (f'<p class="fres-sale"><b>Black Friday:</b> {SALE["off"]} with code <code>{e(SALE["code"])}</code> at checkout, through Dec 1.</p>'
            if sale_now() else "")


def pack_pitch(t, root, big=False):
    """Nov 27 (Jian: "My livelihood depends on this"): what the pack gives a parent, the price per test and the buy button."""
    st = store_of(t)
    why = ('<ul class="fres-why"><li>10 full practice tests, easy to hard</li>'
           '<li>A QR code beside every problem opens its video lesson, so your child can study on their own</li>'
           '<li>A worked answer key for every test</li></ul>')
    btns = ""
    if st.get("pack"):
        btns += f'<a class="btn btn-primary{" btn-lg" if big else ""}" href="{e(st["pack"])}" rel="noopener">Get all 10 tests, {PACK_PRICE}</a>'
    if st.get("tests"):
        btns += f'<a class="btn btn-ghost-d" href="{root}mock-tests/{t.get("anchor", "")}">Or one test, {SINGLE_PRICE}</a>'
    price = (f'<p class="fres-price"><b>{PACK_PRICE}</b> for all 10, about $2.50 a test. Print at home, use all year.</p>'
             if st.get("pack") else "")
    return why + price + sale_line() + f'<div class="fres-btns">{btns}</div>' + FINAL_SALE


def free_result(root, t):
    """One result panel on /free: the free download next to the paid practice tests for that test set."""
    if t["practice"] and SHOP.get("live"):
        paid = pack_pitch(t, root, big=True)
    else:
        paid = '<p>Practice tests coming soon.</p>'
    head_paid = f'<p class="eyebrow">Next step</p><h2>10 more {t["label"]} tests, {grades_label(t["grades"])}</h2>'
    if not t["diag"]:
        return f"""<div class="fres fres-1" data-key="{t['key']}">
   <div class="fres-card fres-paid">{head_paid}{paid}</div>
  </div>"""
    return f"""<div class="fres" data-key="{t['key']}">
   <div class="fres-card fres-free"><h2>{t['label']} diagnostic, {grades_label(t['grades'])}</h2>
    <p>Printable PDF with the answer key.</p>
    <div class="fres-btns"><a class="btn btn-primary btn-lg" href="{diag_url(t)}" rel="noopener" data-diag-dl>Download PDF</a></div>
    <p class="fres-after" hidden><b>Downloaded.</b> After the test, scan the QR beside each miss to watch its lesson. Then keep the momentum with the 10-test pack.</p></div>
   <div class="fres-card fres-paid">{head_paid}{paid}</div>
  </div>"""


def page_free():
    """keymovemath.com/free: one free-test page for every contest and grade. Pick a contest and a grade; a pick with
    a ready diagnostic downloads that test after the form, every other pick says Coming soon (assets/js/site.js).
    ?contest=noetic&grade=5 preselects, so grade and contest pages link straight to their own test."""
    root = "../"
    faq_html, _ = faq(("misses", "share", "original"), title="Questions")
    ready = {}  # contest -> {grade: [test key, label, who]}
    for t in TEST_SETS:
        who = grades_label(t["grades"])
        for g in t["grades"]:
            cur = ready.get(t["contest"], {}).get(str(g))
            if t["diag"] and cur and len(cur) == 4:
                # Nov 14: two diagnostics fit one grade (MOEMS-style 4-6 and 6-8 at Grade 6): show both.
                cur[1] += f' and {who}'
                cur[3].append(t["key"])
            elif t["diag"]:
                ready.setdefault(t["contest"], {})[str(g)] = [t["key"], f'{t["label"]} test, {who}', "", [t["key"]]]
            elif t["practice"] and SHOP.get("live") and str(g) not in ready.get(t["contest"], {}):
                # Nov 13: Kangaroo-style 3-4 has practice tests but no diagnostic yet; the pick shows the tests.
                ready.setdefault(t["contest"], {})[str(g)] = [t["key"], f'{t["label"]} practice tests, {who}', "practice"]
    cbtn = "".join(f'<button type="button" class="pk" data-contest="{k}" data-max="{MAX_GRADE.get(k, 12)}">{e(C["name"])}</button>'
                   for k, C in CONTESTS.items())
    tiles = "".join(f'<button type="button" class="gp" data-grade="{g}"><b>Grade {g}</b><span>Coming soon</span></button>'
                    for g in range(1, 13))
    picker = f"""<div class="fpick" data-fpick data-ready='{e(json.dumps(ready))}'>
   <p class="pk-h pk-h-d">Contest</p>
   <div class="pk-row pk-row-d">{cbtn}</div>
   <p class="pk-h pk-h-d">Grade</p>
   <div class="gpick" role="group" aria-label="Pick a grade">{tiles}</div>
   <p class="fpick-msg" aria-live="polite">Pick a contest and a grade.</p>
  </div>"""
    body = head(f"Free Diagnostic Test | {NAME}",
                "Free contest math diagnostic test. Pick your contest and grade and download the PDF, answer key included. No sign-up.",
                "free/", root)
    body += nav(root, "free")
    body += f"""<section class="hero hero-free">
 <div class="wrap">
  <h1>Free diagnostic test</h1>
  <p class="lead">Pick your contest and grade, then download. No sign-up.</p>
  {picker}
  <div class="fres-list">{"".join(free_result(root, t) for t in TEST_SETS if t["diag"] or (t["practice"] and SHOP.get("live")))}</div>
  <script>document.addEventListener("click",function(ev){{var a=ev.target.closest("[data-diag-dl]");if(!a)return;var c=a.closest(".fres");c.querySelector(".fres-after").hidden=false;c.querySelector(".fres-paid").classList.add("fres-hot");}});</script>
  <p class="teacher-note"><b>Teachers:</b> everything is free for your class. Email <a href="mailto:{CONTACT}?subject=Free%20materials%20for%20my%20class">{CONTACT}</a> from your school email and we'll send you a code that makes every pack free. <a href="{root}teachers/">More for teachers</a>.</p>
  <p class="test-note test-note-d">Every problem is our own. Not affiliated with any contest.</p>
 </div>
</section>
<section class="sec">
 <div class="wrap">
  <ul class="ticks ticks-3">
   <li>Contest-style problems, easy to hard</li>
   <li>Answer key on the last page</li>
   <li>For home or the classroom</li>
  </ul>
  {samples(root, ("diagnostic", "key"))}
 </div>
</section>
<section class="sec sec-alt">
 <div class="wrap">{faq_html}</div>
</section>
"""
    body += foot(root, cta=False)
    write("free/index.html", body)


CONTACT = "keymovemath@gmail.com"  # Nov 11, Jian: "They can email me at keymovemath@gmail.com if they get stuck"


def icon(kind):
    """Small line icons for the About page (our own drawings)."""
    d = {
        "find": '<circle cx="10.5" cy="10.5" r="6.5"/><path d="M15.5 15.5 21 21"/>',
        "key": '<circle cx="7.5" cy="12" r="4.5"/><path d="M12 12h10M18 12v4M21 12v3"/>',
        "unlock": '<rect x="4" y="11" width="16" height="10" rx="2.5"/><path d="M8 11V7.5a4 4 0 0 1 7.6-1.7"/><circle cx="12" cy="16" r="1.4"/>',
        "own": '<path d="M5 4h10l4 4v12H5z"/><path d="M15 4v4h4M8.5 13h7M8.5 16.5h5"/>',
        "check": '<rect x="3.5" y="3.5" width="17" height="17" rx="4"/><path d="m8 12.5 3 3 5.5-6.5"/>',
        "curve": '<path d="M3 20h18"/><path d="M4 17c5 0 7-1.5 9-5s3.5-6 7-7"/>',
        "qr": '<rect x="3.5" y="3.5" width="7" height="7" rx="1"/><rect x="13.5" y="3.5" width="7" height="7" rx="1"/><rect x="3.5" y="13.5" width="7" height="7" rx="1"/><path d="M14 14h3v3h-3zM18 18h2.5v2.5H18z"/>',
        "mail": '<rect x="3" y="5" width="18" height="14" rx="2.5"/><path d="m4 7 8 6 8-6"/>',
    }[kind]
    return (f'<svg class="ic" viewBox="0 0 24 24" width="28" height="28" fill="none" stroke="currentColor" '
            f'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{d}</svg>')


def contact_card(root):
    return f"""<div class="contact-card">
  <span class="cc-ic">{icon("mail")}</span>
  <div><h2>Stuck on a problem? Ask us.</h2>
  <p>Email a question from a lesson or a test, or anything else you need help with. We read every message.</p></div>
  <a class="btn btn-primary btn-lg" href="mailto:{CONTACT}">{CONTACT}</a>
</div>"""


def page_about(lessons):
    root = "../"
    body = head(f"About | {NAME}",
                "Key Move Math teaches competition math as a set of named tools, with free video lessons and mock tests for grades 1 to 12.",
                "about/", root)
    body += nav(root, "about")
    live = [l for l in lessons if l["live"]]
    stats = [(str(len(lessons)), "key moves so far"), (str(len(live)), "video lessons out now"),
             ("10", "Noetic-style practice tests"), ("1 to 12", "grades on the way")]
    stat_html = "".join(f'<li><b>{e(n)}</b><span>{e(t)}</span></li>' for n, t in stats)
    steps = [("find", "Spot the clue", "Every contest problem has clue words. We teach kids to see them first."),
             ("key", "Pick the key move", "Each move has a short name, like Glue It or Find the Cycle, so it sticks."),
             ("unlock", "Unlock the answer", "Use the move, skip the trap, and get it right without long arithmetic.")]
    step_html = "".join(f'<li class="ab-step ab-step-{i}"><span class="ab-ic">{icon(k)}</span><small>Step {i}</small>'
                        f'<h3>{e(t)}</h3><p>{e(x)}</p></li>' for i, (k, t, x) in enumerate(steps, 1))
    lesson_parts = ["A contest-style problem in the first five seconds", "Why it looks hard, and what most kids try first",
                    "The key move, named on every slide", "Problems from easy to hardest, slower on the tough ones",
                    "A last problem to try alone"]
    parts_html = "".join(f'<li><span>{i}</span>{e(t)}</li>' for i, t in enumerate(lesson_parts, 1))
    show = live[0] if live else lessons[0]
    covers = "".join(
        f'<a class="ab-cover" href="{root}lessons/{l["slug"]}/"><img src="{root}assets/covers/{l["slug"]}.webp" '
        f'alt="{e(l["tool"])} lesson cover" loading="lazy" width="640" height="360"><span>{e(l["tool"])}</span></a>'
        for l in live[:6])
    made = [("own", "Every problem is our own", "None is copied from a past contest."),
            ("check", "A worked answer key", "Every test ends with the working for each answer."),
            ("curve", "Matched to real tests", "Same difficulty curve as the real contest: easy first, hardest last."),
            ("qr", "A lesson for every miss", "The answer key names the tool, and a QR code opens its lesson.")]
    made_html = "".join(f'<li><span class="ab-ic">{icon(k)}</span><h3>{e(t)}</h3><p>{e(x)}</p></li>' for k, t, x in made)
    body += f"""<section class="hero ab-hero">
 <div class="wrap ab-hero-in">
  <div class="ab-mark">{mark(150, "mark ab-logo")}</div>
  <div>
   <p class="eyebrow">About us</p>
   <h1>Every contest problem <span>has a key move.</span></h1>
   <p class="lead">Contest math is not about being a genius. It is about knowing the right tool and spotting the trap. We teach one tool at a time.</p>
  </div>
 </div>
 <div class="wrap"><ul class="ab-stats">{stat_html}</ul></div>
</section>
<section class="sec">
 <div class="wrap">
  <h2 class="center">How the key move works</h2>
  <ol class="ab-steps">{step_html}</ol>
 </div>
</section>
<section class="sec sec-alt">
 <div class="wrap ab-lesson">
  <div>
   <h2>What one lesson looks like</h2>
   <ol class="ab-tl">{parts_html}</ol>
   <p><a class="btn btn-ghost-d" href="{root}lessons/">See all lessons</a></p>
  </div>
  <a class="ab-show" href="{root}lessons/{show['slug']}/"><img src="{root}assets/covers/{show['slug']}-lg.webp" alt="{e(show['tool'])} lesson cover" width="1280" height="720" loading="lazy"><span>Watch: {e(show['tool'])}</span></a>
 </div>
</section>
<section class="sec">
 <div class="wrap">
  <h2 class="center">A few of our key moves</h2>
  <div class="ab-covers">{covers}</div>
 </div>
</section>
<section class="sec sec-alt">
 <div class="wrap ab-made">
  <div>
   <h2>How we make every test</h2>
   <ul class="ab-cards">{made_html}</ul>
   <p><a class="btn btn-primary" href="{root}free/">See for yourself: try the diagnostic</a></p>
  </div>
  <img class="ab-sheet" src="{root}assets/img/sample-test-page1.webp" alt="Page 1 of a Key Move Math practice test" width="560" height="725" loading="lazy">
 </div>
</section>
<section class="sec">
 <div class="wrap">
  {contact_card(root)}
  <p class="note ab-note">{NAME} is an independent practice channel. It is not affiliated with or endorsed by Math Kangaroo, Noetic Learning, MATHCOUNTS, the MAA (AMC) or any math olympiad.</p>
  <p class="center"><a class="btn btn-yt" href="{YT_SUB}" rel="noopener">{YT_ICON}<span>Subscribe on YouTube</span></a></p>
 </div>
</section>
"""
    body += foot(root)
    write("about/index.html", body)



# Nov 25: past-contest walkthroughs (video thread, one a week). Real MAA problems: say so on every item.
PAST_ALL = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "past_problems.json")))
# a walkthrough shows only once its video goes public (hourly rebuild picks it up)
PAST = [x for x in PAST_ALL if "public" not in x or datetime.now(timezone.utc) >= datetime.fromisoformat(x["public"])]
def past_box(contest="amc8", label="AMC 8"):
    items = sorted([x for x in PAST if x["contest"] == contest], key=lambda x: x["added"], reverse=True)
    if not items:
        return ""
    lis = "".join(f'<li><a href="https://www.youtube.com/watch?v={e(x["video_id"])}"><b>{x["year"]} {label} Problem {x["num"]}</b>'
                  f'<span>{e(x["topic"])}. MAA problem, not affiliated</span></a></li>' for x in items)
    return f"""<div class="tc-box">
  <h2>Real {label} problems, explained</h2>
  <ul class="sc-next">{lis}</ul>
 </div>
 """

def page_cheatsheet(lessons):
    """/key-moves/: every key move on one printable page: the tool, its rule and the trap to avoid.
    Built for the fridge or the pencil case (Nov 11 overnight)."""
    root = "../"
    blocks = []
    for i, (letter, name, items) in enumerate(topic_groups(lessons)):
        rows = "".join(
            f'<li><a href="{root}lessons/{l["slug"]}/"><b>{e(l["tool"])}</b></a>'
            f'<span class="cs-rule">{e(l["rule"])}</span><span class="cs-trap">Trap: {e(l["trap"])}</span></li>'
            for l in items)
        blocks.append(f'<section class="cs-group sk-{GRADE_COLORS[i % len(GRADE_COLORS)]}"><h2><span class="sk-letter">{letter}</span>{e(name)}</h2><ol>{rows}</ol></section>')
    body = head(f"Key Moves Cheat Sheet: Every Competition Math Tool on One Page | {NAME}",
                "Every competition math key move on one printable page: the tool, the rule and the trap to avoid. Free.",
                "key-moves/", root)
    body += nav(root, "lessons")
    body += f"""<section class="page-head">
 <div class="wrap">
  <h1>Key moves cheat sheet</h1>
  <p class="lead">Every tool on one page: the rule, and the trap to avoid. Print it and keep it by the practice tests.</p>
  <p class="cs-actions"><button type="button" class="btn btn-primary" data-print>Print it</button>
  <a class="btn btn-ghost-d" href="{root}lessons/">Watch the lessons</a></p>
 </div>
</section>
<section class="sec sec-tight"><div class="wrap cs">
 <p class="cs-print-head">{NAME} &middot; Key moves cheat sheet &middot; keymovemath.com/key-moves</p>
 {"".join(blocks)}
</div></section>
"""
    body += foot(root)
    write("key-moves/index.html", body)


def page_plan():
    """/study-plan/: a 4-week plan a parent can run in 15 to 20 minutes a day, plus a printable miss log
    (Nov 11 overnight, toward "insanely useful for parents and kids")."""
    root = "../"
    weeks = [
        ("Week 1", "Find the gaps",
         f'Take the <a href="{root}free/">diagnostic test</a> with a timer. Mark every miss, then watch the lesson for one miss a day.'),
        ("Week 2", "One key move a day",
         f'Watch one <a href="{root}lessons/">lesson</a>. Try each problem on pause. Then your child says the rule back in one sentence.'),
        ("Week 3", "Mix and time",
         f'Do one timed <a href="{root}mock-tests/">practice test</a>. The next day, redo every miss without looking at the key.'),
        ("Week 4", "Test-day pace",
         f'One more timed test at the contest\'s pace. Read the traps on the <a href="{root}key-moves/">cheat sheet</a>. Rest the day before.'),
    ]
    tips = ["Before any working, ask: what is the question asking?",
            "Praise the method, not just the answer.",
            "Stuck for 3 minutes? Skip it, and come back at the end.",
            "Every miss goes in the miss log. Redo it a week later."]
    wk = "".join(f'<li><span class="pl-wk">{a}</span><h3>{b}</h3><p>{c}</p></li>' for a, b, c in weeks)
    tp = "".join(f"<li>{e(t)}</li>" for t in tips)
    rows = "".join("<tr><td></td><td></td><td></td><td></td><td></td></tr>" for _ in range(10))
    body = head(f"4-Week Math Contest Study Plan for Parents | {NAME}",
                "A free 4-week plan to get ready for a math contest in 15 to 20 minutes a day, with a printable miss log.",
                "study-plan/", root)
    body += nav(root, "plan")
    body += f"""<section class="page-head">
 <div class="wrap">
  <h1>4-week contest plan</h1>
  <p class="lead">15 to 20 minutes a day. It works for any contest.</p>
  <p class="cs-actions"><button type="button" class="btn btn-primary" data-print>Print the plan and miss log</button></p>
 </div>
</section>
<section class="sec sec-tight"><div class="wrap">
 <p class="cs-print-head">{NAME} &middot; 4-week contest plan &middot; keymovemath.com/study-plan</p>
 <ol class="wk-plan">{wk}</ol>
 <div class="pl-two">
  <section class="pl-tips"><h2>Four habits that help</h2><ul>{tp}</ul></section>
  <section class="pl-log"><h2>Miss log</h2>
   <table><thead><tr><th>Date</th><th>Problem</th><th>Trap</th><th>Key move</th><th>Redo</th></tr></thead><tbody>{rows}</tbody></table>
  </section>
 </div>
</div></section>
"""
    body += foot(root)
    write("study-plan/index.html", body)


# /amc-8-in-10-weeks/ (Nov 14, Jian approved the growth idea "AMC 8 in 10 weeks"): one key move a week, each with its
# lesson, three practice problems (easy, medium, hard, answers hidden) and the AMC 8-style practice test that uses it.
# Kept lighter than the Countdown Pack's own plan. No dates (Nov 12 rule), so it counts in weeks, not on a calendar.
# Every answer below was checked by hand and in Python on Nov 14.
AMC8_WEEKS = [
    ("L3-12", "Work out what one unit costs, makes or takes. Then scale up.", [("4 notebooks cost $10. How much do 7 notebooks cost?", "$17.50"),
               ("6 workers paint 3 fences in 4 hours. At the same rate, how many hours do 4 workers take to paint 4 fences?", "8 hours"),
               ("3 hens lay 3 eggs in 3 days. At the same rate, how many eggs do 12 hens lay in 12 days?", "48 eggs")]),
    ("L3-33", "Turn every average into a total: average &times; how many.", [("The average of 4 test scores is 85. What score on a 5th test makes the average 87?", "95"),
               ("The average age of 6 kids is 11. When their coach joins, the average age is 15. How old is the coach?", "39"),
               ("The average of 10 numbers is 20. Two of them, with an average of 29, are taken away. What is the average of the other 8?", "17.75")]),
    ("L3-37", "Break the number into primes. Divisors, squares and cubes all read off the powers.", [("360 = 2<sup>a</sup> &times; 3<sup>b</sup> &times; 5<sup>c</sup>. What is a + b + c?", "6"),
               ("How many positive whole numbers divide 72 evenly?", "12"),
               ("What is the smallest positive whole number n that makes 60n a perfect cube?", "450")]),
    ("L3-20", "Find when the pattern repeats, then use the remainder.", [("Today is Monday. What day of the week is it 100 days from today?", "Wednesday"),
               ("What is the units digit of 7<sup>50</sup>?", "9"),
               ("The pattern 1, 3, 5, 2, 4 repeats forever. What is the sum of the first 103 numbers?", "309")]),
    ("L3-21", "Find the whole, find the part you know, take it away.", [("A 10 by 8 rectangle has a 3 by 2 rectangle cut out of it. What area is left?", "74"),
               ("A 12 by 9 garden has a path 1 unit wide all the way around its inside edge. What is the area of the path?", "38"),
               ("From each corner of a square with side 8, a quarter circle of radius 4 is cut away. What area is left?", "64 &minus; 16&pi;")]),
    ("L3-03", "Count every pair from both ends, then halve so each pair counts once.", [("6 friends each shake hands once with every other friend. How many handshakes are there?", "15"),
               ("In a league of 8 teams, every team plays every other team twice. How many games are played?", "56"),
               ("How many diagonals does a 10-sided polygon have?", "35")]),
    ("L3-64", "Line everything up as if all were different, then divide out the repeats.", [("How many different ways can the letters of BOOK be arranged?", "12"),
               ("How many different ways can the letters of BANANA be arranged?", "60"),
               ("7 people sit around a round table. Seatings that are rotations of each other count as the same. How many seatings are there?", "720")]),
    ("L3-65", "Probability = good outcomes &divide; total, when every outcome is equally likely.", [("A bag holds 3 red and 5 blue marbles. One is drawn at random. What is the probability it is blue?", "5/8"),
               ("Two fair dice are rolled. What is the probability that the sum is 7?", "1/6"),
               ("Two different numbers are picked at random from 1 to 6. What is the probability that their sum is even?", "2/5")]),
    ("L3-66", "Use 180&deg; in a triangle and on a line, one angle at a time.", [("Two angles of a triangle are 48&deg; and 75&deg;. What is the third angle?", "57&deg;"),
               ("What is each inside angle of a regular hexagon?", "120&deg;"),
               ("In triangle ABC, AB = AC and angle A is 40&deg;. D is on AC, and BD cuts angle B in half. What is angle BDC?", "75&deg;")]),
    ("L3-63", "In a right triangle, the two short sides squared add up to the long side squared.", [("A right triangle has legs 6 and 8. How long is the longest side?", "10"),
               ("A rectangle is 5 by 12. How long is its diagonal?", "13"),
               ("A 25-foot ladder leans on a wall with its foot 7 feet out. The top slides down 4 feet. How far out does the foot move?", "8 feet")]),
]


# Study-plan Q&A (Dec 12, Jian's "Start the Q&A sections"): how-to-prepare questions parents search, on the three
# study-plan pages. Facts checked Dec 12, 2026 on maa.org (AMC 8 page and the AMC 8 Teachers Manual: 25 questions,
# 40 minutes, grade 8 and below, topics, no calculators), the MATHCOUNTS Guide for New Coaches and Official Rules
# Highlights (rounds, times, calculators, score = Sprint + 2 x Target, max 46, 4 levels, top 4 per state) and
# mathkangaroo.org (scoring page and test FAQ: 24 or 30 questions, 75 minutes, 3/4/5 points, no penalty, grades 1-12).
QA_CHECKED = "December 12, 2026"


def amc8_plan_qa(root):
    return [
        ("How do I prepare for the AMC 8?",
         "Learn one key move at a time, try a few problems on it, then take a timed practice test and redo every miss the next day. "
         "The plan above does that over 10 weeks. Start with a diagnostic to see which key moves need the most time.",
         (free_href(root, "amc8", 7), "AMC 8-style diagnostic")),
        ("How long should my child study for the AMC 8?",
         "About 20 minutes a day for 10 weeks covers the 10 key moves in this plan. With only two weeks left, a shorter sprint covers the same ground.",
         (f"{root}amc-8-winter-break-sprint/", "14-day sprint")),
        ("How many questions are on the AMC 8?",
         "25 questions in 40 minutes, so a little over a minute and a half for each one. It is open to students in grade 8 and below.",
         None),
        ("Can you use a calculator on the AMC 8?",
         "No. The MAA does not allow calculators, phones or smartwatches. Students may bring pencils, erasers, a ruler and blank scratch paper.",
         None),
        ("What topics are on the AMC 8?",
         "The MAA lists counting and probability, estimation, proportional reasoning, geometry including the Pythagorean theorem, "
         "spatial visualization, and reading graphs and tables. Later questions can use beginning algebra and coordinate geometry.",
         (f"{root}amc-8-cheat-sheet/", "AMC 8 cheat sheet")),
        ("Is the AMC 8 hard?",
         "The questions get harder as the test goes on. The first ones use school math and the last ones are hard even for strong students, "
         "so a realistic score goal helps.",
         (f"{root}amc-8-scores/", "Good AMC 8 scores")),
        ("Can my child prepare for the AMC 8 on their own?",
         "Yes. Each week has a full video lesson, and every question on our practice tests has a QR code beside it that opens the lesson for that problem, "
         "so a child can check a miss and learn the key move without waiting for help.",
         (f"{root}lessons/", "Browse the lessons")),
    ], f"Contest facts from maa.org, checked {QA_CHECKED}. Rules can change, so confirm there. {NAME} is not affiliated with the MAA."


def mathcounts_plan_qa(root):
    return [
        ("How do I prepare for MATHCOUNTS?",
         "Learn one key move a week and take a Sprint and Target practice test on it, then redo every miss. "
         "MATHCOUNTS itself says practice competitions are the best way to prepare.",
         (free_href(root, "mathcounts", 7), "MATHCOUNTS-style diagnostic")),
        ("What are the MATHCOUNTS rounds?",
         "Sprint: 30 problems in 40 minutes. Target: 8 problems given in pairs, 6 minutes a pair. Team: 10 problems in 20 minutes. "
         "Some competitions also hold a fast head-to-head Countdown Round.",
         None),
        ("Can you use a calculator in MATHCOUNTS?",
         "Only in the Target and Team rounds. Calculators are not allowed in the Sprint and Countdown rounds.",
         None),
        ("How is MATHCOUNTS scored?",
         "A student's score is the number of Sprint problems right plus twice the number of Target problems right, so the top score is 46.",
         None),
        ("Who can take MATHCOUNTS?",
         "Students in grades 6, 7 and 8. They enter through a school team, and a student whose school doesn't take part can enter on their own.",
         (f"{root}how-to-register/mathcounts/", "How to register")),
        ("How do you get to MATHCOUNTS nationals?",
         "There are 4 levels: school, chapter, state and national. The top 4 students at each state competition go to nationals, all expenses paid.",
         None),
        ("Can my child prepare for MATHCOUNTS on their own?",
         "Yes. Each week has a full video lesson, and every question on our practice tests has a QR code beside it that opens the lesson for that problem, "
         "so a child can check a miss and learn the key move without waiting for help.",
         (f"{root}lessons/", "Browse the lessons")),
    ], f"Contest facts from mathcounts.org, checked {QA_CHECKED}. Rules can change, so confirm there. {NAME} is not affiliated with the MATHCOUNTS Foundation."


def kangaroo_plan_qa(root):
    return [
        ("How do I prepare for Math Kangaroo?",
         "Pick your child's grade track above. Each week, watch one key move lesson, take a practice test on it and redo every miss the next day.",
         (f"{root}free/", "Start with a diagnostic")),
        ("What grades can take Math Kangaroo?",
         "Grades 1 to 12, and kindergartners can take the grade 1 test. Math Kangaroo USA says a child should be able to read and work on their own at their grade level.",
         (f"{root}how-to-register/math-kangaroo/", "How to register")),
        ("How many questions are on Math Kangaroo?",
         "24 questions for grades 1 to 4 and 30 for grade 5 and up, in 75 minutes.",
         None),
        ("How is Math Kangaroo scored?",
         "A third of the questions are worth 3 points, a third 4 and a third 5. No points are taken away for a wrong answer, "
         "so it pays to answer every question. The top score is 96 for grades 1 to 4 and 120 for grade 5 and up.",
         None),
        ("How long should my child prepare for Math Kangaroo?",
         "About 15 to 20 minutes a day for 12 weeks covers the 12 key moves in each grade track here.",
         None),
        ("Can my child prepare for Math Kangaroo on their own?",
         "Yes. Each week has a full video lesson with a QR code to it, and every question on our practice tests has a QR code beside it that opens the lesson for that problem, "
         "so a child can check a miss and learn the key move without waiting for help.",
         (f"{root}lessons/", "Browse the lessons")),
    ], f"Contest facts from mathkangaroo.org, checked {QA_CHECKED}. Rules can change, so confirm there. {NAME} is not affiliated with Math Kangaroo USA."


def page_amc8_plan(lessons):
    root = "../"
    by_id = {l["id"]: l for l in lessons}
    m = SHOP.get("amc8") if SHOP.get("live") else None
    cards = []
    for n, (lid, rule, probs) in enumerate(AMC8_WEEKS, 1):
        l = by_id[lid]
        lesson = (f'<a href="{root}lessons/{l["slug"]}/">Watch the lesson</a>' if l["live"]
                  else f'<a href="{root}lessons/{l["slug"]}/">Lesson</a> <small>(video soon)</small>')
        ps = "".join(f'<li><span class="a8-lv">{lv}</span> {q}<details><summary>Answer</summary><p>{a}</p></details></li>'
                     for lv, (q, a) in zip(("Easy", "Medium", "Hard"), probs))
        test = (f'<a href="{e(m["tests"][n - 1])}" rel="noopener">AMC 8-style Practice Test {n}</a> <small>{SINGLE_PRICE}</small>' if m
                else f'AMC 8-style Practice Test {n} <small>(soon)</small>')
        cards.append(f"""<li class="a8-wk" id="week-{n}">
   <p class="pl-wk">Week {n}</p>
   <h2>{e(l["tool"])}</h2>
   <p class="a8-rule">{rule}</p>
   <ol class="a8-steps">
    <li><b>Learn:</b> {lesson}</li>
    <li><b>Practice:</b> try these three, then check.<ol class="a8-ps">{ps}</ol></li>
    <li><b>Test:</b> {test}. Redo every miss the next day.</li>
   </ol>
  </li>""")
    pack = (f'<a class="btn btn-primary btn-lg" href="{e(m["pack"])}" rel="noopener">All 10 tests, {PACK_PRICE}</a>' if m else "")
    qh, ql = quick_answers(*amc8_plan_qa(root), title="AMC 8 questions parents ask")
    body = head(f"AMC 8 in 10 Weeks: One Key Move a Week | {NAME}",
                "A 10-week AMC 8 study plan: one key move a week, with a full video lesson, three practice problems and a matching practice test.",
                "amc-8-in-10-weeks/", root, extra=ql)
    body += nav(root, "plan")
    body += f"""<section class="page-head">
 <div class="wrap">
  <p class="eyebrow">AMC 8 &middot; Grades 6 to 8</p>
  <h1>AMC 8 in 10 weeks</h1>
  <p class="lead">One key move a week, about 20 minutes a day. Start 10 weeks before test day.</p>
  <p class="a8-start"><b>Short on time?</b> Try the <a href="{root}amc-8-winter-break-sprint/">14-day winter break sprint</a>.</p>
  <p class="a8-start"><b>Before Week 1:</b> take the <a href="{free_href(root, "amc8", 7)}">AMC 8-style diagnostic</a> to see where to spend extra time.</p>
  <p class="a8-start"><b>Setting a goal?</b> See <a href="{root}amc-8-scores/">what's a good AMC 8 score</a>.</p>
  <p class="a8-start"><b>Want it on one page?</b> Print the <a href="{root}amc-8-cheat-sheet/">AMC 8 key tools cheat sheet</a>.</p>
 </div>
</section>
<section class="sec sec-tight"><div class="wrap">
 <ol class="a8-plan">
  {"".join(cards)}
 </ol>
 {qh}
 <div class="a8-end">
  <h2>Want all 10 tests in one go?</h2>
  <p>The AMC 8-style Countdown Pack has every test in this plan, each with a worked answer key and a QR code next to every question.</p>
  {pack}
  {FINAL_SALE if m else ""}
 </div>
 {past_box()}<p class="test-note">"AMC 8-style" tests are written in the style of the AMC 8. Key Move Math is not affiliated with or endorsed by the MAA. Every problem is our own.</p>
</div></section>
"""
    body += foot(root)
    write("amc-8-in-10-weeks/index.html", body)
    # Nov 14: short contest-free alias for lesson descriptions (lessons name no contest). Keeps #week-N.
    write("10-weeks/index.html", '<!doctype html><meta charset="utf-8"><meta name="robots" content="noindex">'
          '<link rel="canonical" href="https://keymovemath.com/amc-8-in-10-weeks/">'
          '<script>location.replace("/amc-8-in-10-weeks/" + location.hash)</script>'
          '<meta http-equiv="refresh" content="0; url=/amc-8-in-10-weeks/"><a href="/amc-8-in-10-weeks/">10-week plan</a>')


# /amc-8-winter-break-sprint/ (Nov 29, Jian's "Approve" on the growth idea "14-day winter break AMC 8 sprint"): the
# 10-week plan squeezed into two weeks of winter break. Days 2-11 reuse AMC8_WEEKS; Day 12 is new (answers checked in
# Python on Nov 29: lcm(12,18)=36 so 8:36, lcm(6,8,10)=120, lcm(2..6)+1=61). No dates.
SPRINT_DAY12 = ("L3-58", "When two things repeat on their own schedules, they line up again at the least common multiple.", [
    ("One bus leaves every 12 minutes and another leaves every 18 minutes. Both leave at 8:00. When do they next leave together?", "8:36"),
    ("Three bells ring every 6, 8 and 10 minutes. They all ring together at noon. How many minutes until they all ring together again?", "120 minutes"),
    ("What is the smallest whole number greater than 1 that leaves a remainder of 1 when divided by 2, 3, 4, 5 and 6?", "61")])


def page_amc8_sprint(lessons):
    root = "../"
    by_id = {l["id"]: l for l in lessons}
    m = SHOP.get("amc8") if SHOP.get("live") else None

    def card(day, inner, title, rule=""):
        r = f'<p class="a8-rule">{rule}</p>' if rule else ""
        return f"""<li class="a8-wk" id="day-{day}">
   <p class="pl-wk">Day {day}</p>
   <h2>{title}</h2>
   {r}{inner}
  </li>"""

    cards = [card(1, f"""<ol class="a8-steps">
    <li><b>Test:</b> take the <a href="{free_href(root, "amc8", 7)}">AMC 8-style diagnostic</a> in one sitting, timed.</li>
    <li><b>Mark:</b> circle every problem missed. Those tools get extra attention on their day.</li>
   </ol>""", "Find the weak spots")]
    for day, (lid, rule, probs) in enumerate(AMC8_WEEKS + [SPRINT_DAY12], 2):
        l = by_id[lid]
        lesson = (f'<a href="{root}lessons/{l["slug"]}/">Watch the lesson</a>' if l["live"]
                  else f'<a href="{root}lessons/{l["slug"]}/">Lesson</a> <small>(video soon)</small>')
        ps = "".join(f'<li><span class="a8-lv">{lv}</span> {q}<details><summary>Answer</summary><p>{a}</p></details></li>'
                     for lv, (q, a) in zip(("Easy", "Medium", "Hard"), probs))
        cards.append(card(day, f"""<ol class="a8-steps">
    <li><b>Learn:</b> {lesson}</li>
    <li><b>Practice:</b> try these three, then open the answers.<ol class="a8-ps">{ps}</ol></li>
   </ol>""", e(l["tool"]), rule))
    cards.append(card(13, f"""<ol class="a8-steps">
    <li><b>Redo:</b> set a 30-minute timer and redo the Hard problem from Days 2 to 12, about 3 minutes each.</li>
    <li><b>Fix:</b> for any miss, rewatch that day's lesson.</li>
    <li><b>See it on real problems:</b> watch the past AMC 8 walkthroughs below.</li>
   </ol>""", "Timed mixed review"))
    cards.append(card(14, f"""<ol class="a8-steps">
    <li><b>Review:</b> print the <a href="{root}amc-8-cheat-sheet/">AMC 8 key tools cheat sheet</a> and read the 16 key moves aloud.</li>
    <li><b>Test-day plan:</b> do the easy problems first, skip and come back, and answer every problem, since wrong answers cost nothing.</li>
   </ol>""", "Review and test-day plan"))
    more = (f'<p>Want more timed practice? The <a href="{e(m["pack"])}" rel="noopener">AMC 8-style practice tests</a> come with a QR code next to every question that opens its video solution.</p>'
            if m else "")
    body = head(f"AMC 8 Winter Break Sprint: 14 Days, One Key Tool a Day | {NAME}",
                "A 14-day AMC 8 plan for winter break. One short lesson and three practice problems a day, about 30 minutes, that kids can do on their own.",
                "amc-8-winter-break-sprint/", root)
    body += nav(root, "plan")
    body += f"""<section class="page-head">
 <div class="wrap">
  <p class="eyebrow">AMC 8 &middot; Grades 6 to 8</p>
  <h1>AMC 8 Winter Break Sprint: 14 Days, One Key Tool a Day</h1>
  <p class="lead">Two weeks of winter break, about 30 minutes a day. Each day is one short video lesson, one rule to remember, and three practice problems (easy, medium, hard). Your child can work through it alone: watch, try, then open the answers.</p>
  <ol class="a8-how">
   <li><b>Day 1:</b> take the diagnostic to find the weak spots.</li>
   <li><b>Days 2 to 12:</b> one key tool a day. Watch the lesson, then try the three problems.</li>
   <li><b>Days 13 and 14:</b> timed review, then a one-page review and a test-day plan.</li>
  </ol>
  <p class="a8-start"><b>More time before the test?</b> Use <a href="{root}amc-8-in-10-weeks/">AMC 8 in 10 weeks</a>.</p>
 </div>
</section>
<section class="sec sec-tight"><div class="wrap">
 <ol class="a8-plan">
  {"".join(cards)}
 </ol>
 {f'<div class="a8-end">{more}</div>' if more else ""}
 {past_box()}<p class="test-note">Key Move Math is not affiliated with or endorsed by the MAA.</p>
</div></section>
"""
    body += foot(root)
    write("amc-8-winter-break-sprint/index.html", body)


# /math-kangaroo-in-12-weeks/ (Nov 24, Jian approved the growth idea "Math Kangaroo in 12 weeks"): one key move a week
# in three tracks (Grades 1-2, 3-4, 5-6), each week with its lesson, a QR code to it (assets/img/qr/t-<n>.svg, made with
# segno because the deploy build has no segno) and, in weeks 1-10, the matching Kangaroo-style practice test. Tracks 1-2
# and 3-4 run in lesson release order so early weeks have videos first; 5-6 follows the tools seen most on real papers
# (data/grade_tools.json). No dates on the plan (Nov 12 rule): it counts in weeks.
KANGAROO_TRACKS = [
    ("1-2", "Grades 1 and 2", "kangaroo12", "kangaroo-1-2", 1, [66, 65, 67, 68, 74, 75, 76, 78, 80, 81, 127, 128]),
    ("3-4", "Grades 3 and 4", "kangaroo34", "kangaroo-3-4", 3, [49, 50, 51, 69, 70, 71, 72, 77, 122, 123, 124, 125]),
    ("5-6", "Grades 5 and 6", "kangaroo56", "kangaroo-5-6", 5, [31, 1, 4, 36, 10, 5, 39, 37, 34, 32, 16, 19]),
]


def page_kangaroo_plan(lessons):
    root = "../"
    by_num = {l["tool_num"]: l for l in lessons}
    has_diag = {t["key"] for t in TEST_SETS if t.get("diag")}
    tracks, jump = [], []
    for slug, label, store, tkey, g, nums in KANGAROO_TRACKS:
        m = SHOP.get(store) if SHOP.get("live") else None
        cards = []
        for w, n in enumerate(nums, 1):
            l = by_num[n]
            lesson = (f'<a href="{root}lessons/{l["slug"]}/">Watch the lesson</a>' if l["live"]
                      else f'<a href="{root}lessons/{l["slug"]}/">Lesson</a> <small>(video soon)</small>')
            if w <= 10:
                test = (f'<a href="{e(m["tests"][w - 1])}" rel="noopener">Kangaroo-style Practice Test {w}</a> <small>{SINGLE_PRICE}</small>' if m
                        else f"Kangaroo-style Practice Test {w} <small>(soon)</small>")
                test = f"<li><b>Test:</b> {test}. Redo every miss the next day.</li>"
            elif w == 11:
                test = "<li><b>Review:</b> redo the three practice tests with the most misses, with a timer.</li>"
            else:
                test = "<li><b>Review:</b> go back over every miss you logged. Keep the last day before the contest light.</li>"
            cards.append(f"""<li class="a8-wk kg-wk" id="g{slug}-week-{w}">
    <img class="kg-qr" src="{root}assets/img/qr/t-{n}.svg" width="99" height="99" alt="QR code for the {e(l['tool'])} lesson" loading="lazy">
    <p class="pl-wk">Week {w}</p>
    <h3>{e(l["tool"])}</h3>
    <p class="a8-rule">{e(l["rule"])}</p>
    <ol class="a8-steps"><li><b>Learn:</b> {lesson}</li>{test}</ol>
   </li>""")
        start = (f'<p class="a8-start"><b>Before Week 1:</b> take the <a href="{free_href(root, "kangaroo", g)}">Kangaroo-style {label} diagnostic</a> to see where to spend extra time.</p>'
                 if tkey in has_diag else
                 '<p class="a8-start"><b>Before Week 1:</b> do Practice Test 1 with a timer and keep the score to compare later.</p>')
        pack = (f'<p class="kg-pack"><a class="btn btn-primary" href="{e(m["pack"])}" rel="noopener">All 10 {label} tests, {PACK_PRICE}</a></p>' if m else "")
        jump.append(f'<a href="#grades-{slug}">{label}</a>')
        tracks.append(f"""<section class="kg-track" id="grades-{slug}" aria-labelledby="grades-{slug}-h">
  <h2 id="grades-{slug}-h">{label}</h2>
  {start}
  <ol class="a8-plan">{"".join(cards)}</ol>
  {pack}
 </section>""")
    qh, ql = quick_answers(*kangaroo_plan_qa(root), title="Math Kangaroo questions parents ask")
    body = head(f"Math Kangaroo in 12 Weeks: A Study Plan for Grades 1 to 6 | {NAME}",
                "A 12-week Math Kangaroo study plan for grades 1-2, 3-4 and 5-6: one key move a week, with a full video lesson and a matching practice test.",
                "math-kangaroo-in-12-weeks/", root, extra=ql)
    body += nav(root, "plan")
    body += f"""<section class="page-head">
 <div class="wrap">
  <p class="eyebrow">Math Kangaroo &middot; Grades 1 to 6</p>
  <h1>Math Kangaroo in 12 weeks</h1>
  <p class="lead">One key move a week, about 15 to 20 minutes a day. Kids can follow it on their own: watch the lesson, try the test, check with the answer key, then scan the QR beside each miss.</p>
  <p class="kg-jump">{" ".join(jump)}</p>
  <p class="a8-start"><b>Not signed up yet?</b> See <a href="{root}how-to-register/math-kangaroo/">how to register for Math Kangaroo</a>.</p>
 </div>
</section>
<section class="sec sec-tight"><div class="wrap">
 {"".join(tracks)}
 {qh}
 {FINAL_SALE}
 <p class="test-note">"Kangaroo-style" tests are written in the style of Math Kangaroo. Key Move Math is not affiliated with or endorsed by Math Kangaroo USA. Every problem is our own.</p>
</div></section>
"""
    body += foot(root)
    write("math-kangaroo-in-12-weeks/index.html", body)


# /mathcounts-in-10-weeks/ (Nov 25, Jian approved the growth idea "MATHCOUNTS in 10 weeks"): one key move a week for
# grades 6-8. The 10 tools are the ones our MATHCOUNTS-style tests use most (bank/group-MCP.json, 380 problems), easy to
# hard, one per topic family; each week pairs its lesson (QR to t/N) with that week's practice test.
MATHCOUNTS_WEEKS = [10, 6, 1, 32, 39, 58, 59, 60, 57, 62]


def page_mathcounts_plan(lessons):
    root = "../"
    by_num = {l["tool_num"]: l for l in lessons}
    m = SHOP.get("mathcounts") if SHOP.get("live") else None
    cards = []
    for w, n in enumerate(MATHCOUNTS_WEEKS, 1):
        l = by_num[n]
        lesson = (f'<a href="{root}lessons/{l["slug"]}/">Watch the lesson</a>' if l["live"]
                  else f'<a href="{root}lessons/{l["slug"]}/">Lesson</a> <small>(video soon)</small>')
        test = (f'<a href="{e(m["tests"][w - 1])}" rel="noopener">MATHCOUNTS-style Practice Test {w}</a> <small>{SINGLE_PRICE}</small>' if m
                else f"MATHCOUNTS-style Practice Test {w} <small>(soon)</small>")
        last = (" In the last days, redo the misses from all 10 tests and keep the day before the contest light." if w == 10 else "")
        cards.append(f"""<li class="a8-wk kg-wk" id="week-{w}">
    <img class="kg-qr" src="{root}assets/img/qr/t-{n}.svg" width="99" height="99" alt="QR code for the {e(l['tool'])} lesson" loading="lazy">
    <p class="pl-wk">Week {w}</p>
    <h3>{e(l["tool"])}</h3>
    <p class="a8-rule">{e(l["rule"])}</p>
    <ol class="a8-steps"><li><b>Learn:</b> {lesson}</li><li><b>Test:</b> {test}. Sprint round first, then the Target pairs. Redo every miss the next day.{last}</li></ol>
   </li>""")
    pack = (f'<p class="kg-pack"><a class="btn btn-primary btn-lg" href="{e(m["pack"])}" rel="noopener">All 10 tests, {PACK_PRICE}</a></p>' if m else "")
    qh, ql = quick_answers(*mathcounts_plan_qa(root), title="MATHCOUNTS questions parents ask")
    body = head(f"MATHCOUNTS in 10 Weeks: A Study Plan for Grades 6 to 8 | {NAME}",
                "A 10-week MATHCOUNTS study plan for grades 6 to 8: one key move a week, with a full video lesson and a matching Sprint and Target practice test.",
                "mathcounts-in-10-weeks/", root, extra=ql)
    body += nav(root, "plan")
    body += f"""<section class="page-head">
 <div class="wrap">
  <p class="eyebrow">MATHCOUNTS &middot; Grades 6 to 8</p>
  <h1>MATHCOUNTS in 10 weeks</h1>
  <p class="lead">One key move a week, about 20 minutes a day. Kids can follow it on their own: watch the lesson, take the test, check with the answer key, then scan the QR beside each miss.</p>
  <p class="a8-start"><b>Before Week 1:</b> take the <a href="{free_href(root, "mathcounts", 7)}">MATHCOUNTS-style diagnostic</a> to see where to spend extra time.</p>
  <p class="a8-start"><b>Not signed up yet?</b> See <a href="{root}how-to-register/mathcounts/">how to register for MATHCOUNTS</a>.</p>
 </div>
</section>
<section class="sec sec-tight"><div class="wrap">
 <ol class="a8-plan">{"".join(cards)}</ol>
 {pack}
 {qh}
 {FINAL_SALE}
 <p class="test-note">"MATHCOUNTS-style" tests are written in the style of MATHCOUNTS. Key Move Math is not affiliated with or endorsed by the MATHCOUNTS Foundation. Every problem is our own.</p>
</div></section>
"""
    body += foot(root)
    write("mathcounts-in-10-weeks/index.html", body)



# ---------- /practice/ problem-by-topic pages (Nov 25, Jian: "Do all five" traffic ideas, idea 1) ----------
# One page per contest x topic group, titled the way parents search ("AMC 8 counting and probability problems").
# Problems are each lesson's own example problem (our own, already in the video), written out from the script in
# data/topic_problems.json, with the key move and answer behind a tap and a QR to the lesson. Picture problems
# send kids to the lesson for the picture instead of showing an answer they can't check.
_TP_PATH = os.path.join(ROOT, "data/topic_problems.json")
TOPIC_PROBLEMS = json.load(open(_TP_PATH)) if os.path.exists(_TP_PATH) else {}
PRACTICE_CONTESTS = {  # contest -> (search name, style label, tests anchor on /mock-tests/, tests line, plan page)
    "amc8": ("AMC 8", "AMC 8", "amc8", "AMC 8-style practice tests", "amc-8-in-10-weeks/"),
    "mathcounts": ("MATHCOUNTS", "MATHCOUNTS", "mathcounts", "MATHCOUNTS-style practice tests", "mathcounts-in-10-weeks/"),
    "kangaroo": ("Math Kangaroo", "Math Kangaroo", "kangaroo12", "Kangaroo-style practice tests, grades 1 to 6", "math-kangaroo-in-12-weeks/"),
    "noetic": ("Noetic Math Contest", "Noetic", "noetic", "Noetic-style practice tests, grades 2 to 5", None),
}
PRACTICE_MIN = 3
PRACTICE_LABEL = {"Number sense": "number sense", "Number theory and cycles": "number theory", "Patterns": "pattern",
                  "Bar models and word problems": "word", "Algebra readiness": "algebra", "Rates and averages": "rate and average",
                  "Counting and probability": "counting and probability", "Geometry": "geometry",
                  "Trigonometry and complex numbers": "trigonometry", "Logic and reading the problem": "logic"}


def slugify(t):
    return re.sub(r"[^a-z0-9]+", "-", t.lower()).strip("-")


def practice_fits(l, k):
    """Nov 27: AMC 8 and MATHCOUNTS test the same middle-school math, so a MATHCOUNTS lesson for grade 6 and up also
    counts as AMC 8 practice, and so do grade 5 to 8 contest lessons. That gives parents searching "AMC 8 number theory problems" and the like a page."""
    if k in l["contests"]:
        return True
    # AMC 8 is open to grade 8 and younger, and its first problems sit at grade 5 contest level (Nov 27).
    return (k == "amc8" and bool({"mathcounts", "olympiad", "kangaroo", "noetic"} & set(l["contests"]))
            and 5 <= max(title_grades(l) or [int(l["grade"])]) <= 8)


def practice_pages(lessons):
    """[(contest, group name, slug, lessons)] for every contest x topic group with enough problems."""
    out = []
    for k in PRACTICE_CONTESTS:
        for name, fams in TOPICS:
            ls = sorted([l for l in lessons if l["live"] and practice_fits(l, k) and l["family"] in fams
                         and l["id"] in TOPIC_PROBLEMS], key=lambda l: l["tool_num"])
            if len(ls) >= PRACTICE_MIN:
                lab = PRACTICE_LABEL.get(name, name.lower())
                out.append((k, lab, f"{slugify(PRACTICE_CONTESTS[k][0])}-{slugify(lab)}-problems", ls))
    return out


def tp_more(tp):
    """Dec 16 (Jian: "make more contents"): a second original problem on the same key move, answer behind a tap."""
    return "".join(f'<div class="tp-more"><p class="pl-wk">Try another</p><p class="tp-q">{e(m["q"])}</p>'
                   f'<details class="tp-d"><summary>Answer</summary><p>{e(m["a"])}</p></details></div>'
                   for m in tp.get("more", []))


def tp_count(ls):
    return sum(1 + len(TOPIC_PROBLEMS[l["id"]].get("more", [])) for l in ls)


def page_practice_topic(k, name, slug, ls, pages):
    root = "../../"
    cname, style, anchor, tests_line, plan = PRACTICE_CONTESTS[k]
    C = CONTESTS[k]
    gs = sorted({int(g) for l in ls for g in title_grades(l) if offered(k, g)}) or [int(l["grade"]) for l in ls]
    # Nov 27: match the page to the pack a parent can buy, so the grade line, diagnostic and buy button agree.
    sets = [t for t in TEST_SETS if t["contest"] == k and test_live(t)]
    pack = max(sets, key=lambda t: (len(set(t["grades"]) & set(gs)), t["practice"]), default=None)
    if pack and not set(pack["grades"]) & set(gs):
        gs = list(pack["grades"])
    if k == "amc8" and pack:  # AMC 8 pages hold grade 5 to 8 lessons; the pack and diagnostic are grades 6 to 8
        gs = list(pack["grades"])
    glabel = f"Grade {gs[0]}" if gs[0] == gs[-1] else f"Grades {gs[0]} to {gs[-1]}"
    diag_g = sorted(gs)[len(gs) // 2]
    if pack and pack["diag"] and diag_g not in pack["grades"]:
        diag_g = pack["grades"][0]
    pack_box = ""
    if pack and pack["practice"] and SHOP.get("live") and store_of(pack).get("pack"):
        pack_box = (f'<div class="fres-card fres-paid tp-pack"><p class="eyebrow">Want more like these?</p>'
                    f'<h2>10 full {e(pack["label"])} tests, {grades_label(pack["grades"])}</h2>{pack_pitch(pack, root)}</div>')
    items = []
    for i, l in enumerate(ls, 1):
        tp = TOPIC_PROBLEMS[l["id"]]
        ans = (f'<p class="tp-pic">This one comes with a picture. <a href="{root}lessons/{l["slug"]}/">See it in the lesson</a>.</p>'
               if tp.get("pic") else f'<details class="tp-d"><summary>Answer</summary><p>{e(tp["a"])}</p></details>')
        items.append(f"""<li class="a8-wk kg-wk tp-item" id="p{i}">
    <img class="kg-qr" src="{root}assets/img/qr/t-{l['tool_num']}.svg" width="99" height="99" alt="QR code for the {e(l['tool'])} lesson" loading="lazy">
    <p class="pl-wk">Problem {i}</p>
    <h3>{e(l['tool'])}</h3>
    <p class="tp-q">{e(tp['q'])}</p>
    <details class="tp-d"><summary>Key move</summary><p>{e(l['rule'])}</p><p class="tp-trap"><b>The trap:</b> {e(l['trap'])}</p></details>
    {ans}
    {tp_more(tp)}
    <p class="tp-go"><a href="{root}lessons/{l['slug']}/">Watch the lesson</a></p>
   </li>""")
    others = [p for p in pages if p[0] == k and p[2] != slug]
    other_html = "".join(f'<li><a href="../{p[2]}/"><b>{e(cname)} {e(p[1])} problems</b><span>{tp_count(p[3])} problems</span></a></li>' for p in others)
    plan_li = (f'<li><a href="{root}{plan}"><b>{e(cname)} study plan</b><span>One key move a week</span></a></li>' if plan else "")
    title = f"{cname} {name.title().replace(' And ', ' and ')} Problems with Answers and Video Lessons | {NAME}"
    desc = (f"{tp_count(ls)} {cname} {name} practice problems for {glabel.lower()}, each with its key move, "
            f"the answer and a full video lesson. Kids can work through them on their own.")
    crumbs = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": 1, "name": "Home", "item": SITE + "/"},
        {"@type": "ListItem", "position": 2, "name": "Practice by topic", "item": SITE + "/practice/"},
        {"@type": "ListItem", "position": 3, "name": f"{cname} {name} problems", "item": f"{SITE}/practice/{slug}/"}]}
    body = head(title, desc, f"practice/{slug}/", root, extra=f'<script type="application/ld+json">{json.dumps(crumbs)}</script>')
    body += nav(root, "lessons")
    body += f"""<section class="page-head">
 <div class="wrap">
  <nav class="crumbs" aria-label="Breadcrumb"><ol><li><a href="{root}">Home</a></li><li><a href="{root}practice/">Practice by topic</a></li><li><span aria-current="page">{e(cname)} {e(name)}</span></li></ol></nav>
  <p class="eyebrow">{e(cname)} &middot; {glabel}</p>
  <h1>{e(cname)} {e(name)} problems</h1>
  <p class="lead">{tp_count(ls)} problems in the style of {e(cname)}. Try each one, then tap for the key move and the answer. Stuck? Scan the QR code or watch the lesson.</p>
 </div>
</section>
<section class="sec sec-tight"><div class="wrap">
 <ol class="a8-plan">{"".join(items)}</ol>
 {pack_box}
 <div class="tc-box">
  <h2>Keep going</h2>
  <ul class="sc-next">
   <li><a href="{free_href(root, k, diag_g)}"><b>{e(style)}-style diagnostic</b><span>See which topics need the most practice</span></a></li>
   {plan_li}
   <li><a href="{root}mock-tests/#{anchor}"><b>{e(tests_line)}</b><span>Worked answer keys, a QR code next to every question</span></a></li>
   {other_html}
  </ul>
 </div>
 <p class="test-note">Every problem on this page is our own, written in the style of {e(cname)}. {NAME} is not affiliated with or endorsed by {e(C.get('org', C['name']))}.</p>
</div></section>
"""
    body += foot(root)
    write(f"practice/{slug}/index.html", body)


def page_practice(pages):
    root = "../"
    blocks = []
    for k, (cname, *_rest) in PRACTICE_CONTESTS.items():
        ps = [p for p in pages if p[0] == k]
        if not ps:
            continue
        lis = "".join(f'<li><a href="{p[2]}/"><b>{e(cname)} {e(p[1])} problems</b><span>{tp_count(p[3])} problems</span></a></li>' for p in ps)
        blocks.append(f'<div class="tc-box"><h2>{e(cname)}</h2><ul class="sc-next">{lis}</ul></div>')
    body = head(f"Competition Math Practice Problems by Topic | {NAME}",
                "AMC 8, MATHCOUNTS, Math Kangaroo and Noetic practice problems sorted by topic, each with the key move, the answer and a full video lesson.",
                "practice/", root)
    body += nav(root, "lessons")
    body += f"""<section class="page-head">
 <div class="wrap">
  <p class="eyebrow">Practice by topic</p>
  <h1>Practice problems by topic</h1>
  <p class="lead">Pick a contest and a topic. Every problem has its key move, the answer and a full video lesson, so kids can work on their own.</p>
 </div>
</section>
<section class="sec sec-tight"><div class="wrap">
 {"".join(blocks)}
 <p class="test-note">Every problem is our own, written in the style of each contest. {NAME} is not affiliated with or endorsed by the MAA, the MATHCOUNTS Foundation, Math Kangaroo or Noetic Learning.</p>
</div></section>
"""
    body += foot(root)
    write("practice/index.html", body)


# /amc-8-scores/ (Nov 21, Jian approved the growth idea "AMC 8 score guide"). Award lines are MAA results as compiled by
# Ivy League Education Center (cites MAA's reports page) and Think Academy; the two agree on every shared year. MAA's own
# stats page (amc-reg.maa.org/reports) was down when checked Nov 21, 2026. Add each new year after results come out.
AMC8_SCORES = [  # year, Distinction (top 1%), Honor Roll (top 5%), national average, all out of 25
    (2022, 22, 19, 9.69), (2023, 21, 17, 10.26), (2024, 22, 18, 10.75), (2025, 23, 19, 11.74), (2026, 24, 21, 12.42),
]


def amc8_chart():
    W, H, L, B, T = 560, 300, 34, 40, 14
    ph = H - B - T
    y = lambda v: T + ph - v / 25 * ph
    gw = (W - L - 8) / len(AMC8_SCORES)
    bw = gw / 4.6
    out = [f'<svg class="sc-chart" viewBox="0 0 {W} {H}" role="img" aria-labelledby="sc-ct sc-cd">'
           '<title id="sc-ct">AMC 8 award lines by year</title>'
           '<desc id="sc-cd">' + "; ".join(f"{yr}: Distinction {d}, Honor Roll {h}, average {a}" for yr, d, h, a in AMC8_SCORES) + '</desc>']
    for v in (0, 5, 10, 15, 20, 25):
        out.append(f'<line x1="{L}" x2="{W - 4}" y1="{y(v):.1f}" y2="{y(v):.1f}" class="sc-grid"/>'
                   f'<text x="{L - 6}" y="{y(v) + 4:.1f}" text-anchor="end" class="sc-ax">{v}</text>')
    for i, (yr, d, h, a) in enumerate(AMC8_SCORES):
        x0 = L + i * gw + (gw - 3 * bw - 8) / 2
        for j, (v, cls, lab) in enumerate(((d, "sc-d", d), (h, "sc-h", h), (a, "sc-a", f"{a:.1f}"))):
            x = x0 + j * (bw + 4)
            out.append(f'<rect x="{x:.1f}" y="{y(v):.1f}" width="{bw:.1f}" height="{y(0) - y(v):.1f}" rx="3" class="{cls}"/>'
                       f'<text x="{x + bw / 2:.1f}" y="{y(v) - 5:.1f}" text-anchor="middle" class="sc-v">{lab}</text>')
        out.append(f'<text x="{L + i * gw + gw / 2:.1f}" y="{H - B + 20}" text-anchor="middle" class="sc-yr">{yr}</text>')
    out.append('</svg>')
    key = ('<ul class="sc-key"><li><i class="sc-d"></i>Distinction (top 1%)</li><li><i class="sc-h"></i>Honor Roll (top 5%)</li>'
           '<li><i class="sc-a"></i>Average</li></ul>')
    return "".join(out) + key


def page_amc8_scores():
    root = "../"
    m = SHOP.get("amc8") if SHOP.get("live") else None
    rows = "".join(f"<tr><th scope=\"row\">{yr}</th><td>{d}</td><td>{h}</td><td>{a:.1f}</td></tr>" for yr, d, h, a in reversed(AMC8_SCORES))
    lo_h, hi_h = min(r[2] for r in AMC8_SCORES), max(r[2] for r in AMC8_SCORES)
    lo_d, hi_d = min(r[1] for r in AMC8_SCORES), max(r[1] for r in AMC8_SCORES)
    lo_a, hi_a = min(r[3] for r in AMC8_SCORES), max(r[3] for r in AMC8_SCORES)
    goals = [("A strong first try", f"Beat the national average. It has been about {round(lo_a)} to {round(hi_a)} out of 25."),
             ("Grade 6 or below", "15 or more earns the Achievement Roll, a real award for younger students."),
             ("Top 5%", f"The Honor Roll has needed {lo_h} to {hi_h}."),
             ("Top 1%", f"Distinction has needed {lo_d} to {hi_d}. The line has gone up the last few years.")]
    gl = "".join(f"<li><b>{a}:</b> {b}</li>" for a, b in goals)
    pack = (f'<li><a href="{e(m["pack"])}" rel="noopener"><b>AMC 8-style Countdown Pack</b><span>10 practice tests with worked keys, {PACK_PRICE}</span></a></li>' if m else "")
    yr, d, h, a = AMC8_SCORES[-1]
    qh, ql = quick_answers([
        ("What is a good AMC 8 score?", f"Above the national average is a solid first try: it was {a:.1f} out of 25 in {yr}. "
                                        f"The Honor Roll (top 5%) needed {h} and Distinction (top 1%) needed {d}."),
        ("What are the AMC 8 awards?", "Distinction for the top 1%, Honor Roll for the top 5%, and the Achievement Roll "
                                       "for students in grade 6 or below who score 15 or more."),
        ("What score is AMC 8 Distinction?", "; ".join(f"{y}: {dd}" for y, dd, hh, aa in reversed(AMC8_SCORES)) + " (out of 25)."),
        ("What score is AMC 8 Honor Roll?", "; ".join(f"{y}: {hh}" for y, dd, hh, aa in reversed(AMC8_SCORES)) + " (out of 25)."),
        ("When is the next AMC 8?", "January 21 to 27, 2027. The school or host site picks the day."),
    ], f"Award lines are MAA results as compiled by Ivy League Education Center and Think Academy. Test window from maa.org, checked {REG_CHECKED}. {NAME} is not affiliated with the MAA.")
    body = head(f"AMC 8 Awards and Cutoffs by Year: What's a Good AMC 8 Score? | {NAME}",
                f"AMC 8 award cutoffs by year: in {yr} the Honor Roll needed {h} and Distinction {d} out of 25, and the average was {a:.1f}. Score goals by grade.",
                "amc-8-scores/", root, extra=ql)
    body += nav(root, "plan")
    body += f"""<section class="page-head">
 <div class="wrap">
  <p class="eyebrow">AMC 8 &middot; Grades 8 and below</p>
  <h1>What's a good AMC 8 score?</h1>
  <p class="lead">25 questions, one point each. Here is where the award lines fell in recent years.</p>
 </div>
</section>
<section class="sec sec-tight"><div class="wrap sc">
 {qh}
 <div class="tc-box">
  <h2>Award lines by year</h2>
  {amc8_chart()}
  <table class="sc-table"><thead><tr><th scope="col">Year</th><th scope="col">Distinction</th><th scope="col">Honor Roll</th><th scope="col">Average</th></tr></thead><tbody>{rows}</tbody></table>
 </div>
 <div class="tc-box">
  <h2>Score goals</h2>
  <ul class="sc-goals">{gl}</ul>
 </div>
 <div class="tc-box">
  <h2>Raise the score</h2>
  <ul class="sc-next">
   <li><a href="{free_href(root, "amc8", 7)}"><b>AMC 8-style diagnostic</b><span>See which topics cost points</span></a></li>
   <li><a href="{root}amc-8-in-10-weeks/"><b>AMC 8 in 10 weeks</b><span>One key move a week</span></a></li>
   <li><a href="{root}amc-8-cheat-sheet/"><b>AMC 8 key tools cheat sheet</b><span>16 key moves on one printable page</span></a></li>
   {pack}
  </ul>
 </div>
 {past_box()}<p class="glance-note">Award lines are MAA results as compiled by Ivy League Education Center and Think Academy. {NAME} is not affiliated with or endorsed by the MAA.</p>
</div></section>
"""
    body += foot(root)
    write("amc-8-scores/index.html", body)


# /amc-8-cheat-sheet/ (Nov 24, Jian approved the growth idea "AMC 8 key tools cheat sheet"): one printable page, 16 key
# tools, each with one tiny original example and a QR code to its lesson (t/<n>/). The PDF is built by
# mock-tests/cheatsheets/amc8_key_tools.py into assets/pdf/. Direct download, no form.
def page_amc8_cheat():
    root = "../"
    m = SHOP.get("amc8") if SHOP.get("live") else None
    pdf = f"{root}assets/pdf/amc-8-key-tools-cheat-sheet.pdf"
    pack = (f'<li><a href="{e(m["pack"])}" rel="noopener"><b>AMC 8-style Countdown Pack</b><span>10 practice tests with worked keys, {PACK_PRICE}</span></a></li>' if m else "")
    body = head(f"AMC 8 Key Tools Cheat Sheet (Printable PDF) | {NAME}",
                "A one-page printable AMC 8 cheat sheet: 16 key problem-solving tools, each with a tiny example and a QR code to its video lesson.",
                "amc-8-cheat-sheet/", root)
    body += nav(root, "plan")
    body += f"""<section class="page-head">
 <div class="wrap">
  <p class="eyebrow">AMC 8 &middot; Printable PDF</p>
  <h1>AMC 8 key tools cheat sheet</h1>
  <p class="lead">16 key moves on one page, each with a tiny example. Stuck on one? Scan its QR code for a full video lesson.</p>
  <p><a class="btn btn-primary btn-lg" href="{pdf}" download>Download the PDF</a></p>
 </div>
</section>
<section class="sec sec-tight"><div class="wrap sc">
 <div class="tc-box">
  <h2>What's on it</h2>
  <img class="pack-peek" src="{root}assets/img/amc-8-key-tools-preview.webp" width="935" height="1210" loading="lazy" alt="The AMC 8 key tools cheat sheet: 16 tools in four groups, each with an example and a QR code to its lesson.">
  <p>Arithmetic and algebra, number theory, counting and probability, and geometry. One US Letter page, made to print.</p>
 </div>
 <div class="tc-box">
  <h2>Next steps</h2>
  <ul class="sc-next">
   <li><a href="{free_href(root, "amc8", 7)}"><b>AMC 8-style diagnostic</b><span>See which moves need the most practice</span></a></li>
   <li><a href="{root}amc-8-in-10-weeks/"><b>AMC 8 in 10 weeks</b><span>One key move a week</span></a></li>
   {pack}
  </ul>
 </div>
 {past_box()}<p class="glance-note">Every example is our own. The past problems linked above are real MAA problems. {NAME} is not affiliated with or endorsed by the Mathematical Association of America (MAA).</p>
</div></section>
"""
    body += foot(root)
    write("amc-8-cheat-sheet/index.html", body)


# /contests/ parents' guide (Nov 12, Jian: "more informative, like what the contests are for, difficulty, path to
# college, why we take those"). Facts checked Nov 12, 2026 on each contest's own site: maa.org (AMC page and
# maa-invitational-competitions; Dec 3 2026: 2027 AIME at Pearson centers Feb 5-6, cutoffs 100 / 85, read on maa.org), mathcounts.org (competition series, critical dates), mathkangaroo.org (logistics,
# FAQ, about), noetic-learning.com/mathcontest (home, FAQ, procedures), moems.org (home, about, contests).
# Difficulty is our own 1 to 5 view and the page says so.
GUIDE = [
    dict(k="kangaroo", name="Math Kangaroo", grades="Grades K to 12", ours="Our lessons: grades 1 to 6", diff=2,
         dl="Easy start, hard finish",
         what="An international contest of picture puzzles, logic and counting. A friendly first contest.",
         rows=[("Run by", "Math Kangaroo USA, a nonprofit. An international committee writes the questions."),
               ("Test day", "24 questions (grades 1 to 4) or 30 (grade 5 and up) in 75 minutes. Multiple choice, no calculator, no penalty for a wrong answer."),
               ("When", "Once a year, the third Thursday in March. Next: March 18, 2027."),
               ("How to enter", "Sign up yourself and test at a registered center."),
               ("Why take it", "Low pressure and open to any child who reads on their own. Every child gets a certificate."),
               ("Where it leads", "It stands alone. The top 20 in the country and top 3 in each state are recognized.")]),
    dict(k="noetic", name="Noetic Math Contest", grades="Grades 2 to 8", ours="Our lessons: grades 2 to 5", diff=2,
         dl="Gentle to medium",
         what="A school contest, twice a year, with word problems that reward a clean method.",
         rows=[("Run by", "Noetic Learning."),
               ("Test day", "20 problems with number answers, no calculator. The online version gives 50 minutes."),
               ("When", "Fall (Nov 12 to 25, 2026) and spring (Apr 1 to 15, 2027)."),
               ("How to enter", "Through a school team, or the At-Home edition, which gives an unofficial score."),
               ("Why take it", "Two tries a year, so you can see growth. The top half nationally get a ribbon, the top 10% a medal."),
               ("Where it leads", "It stands alone. A good step toward MOEMS and MATHCOUNTS.")]),
    dict(k="olympiad", name="MOEMS (Math Olympiad)", grades="Grades 4 to 8", ours="Our tests: grades 4 to 8", diff=3,
         dl="Few problems, deep thinking",
         what="Five short contests, one a month, that teach out-of-the-box problem solving.",
         rows=[("Run by", "MOEMS, a nonprofit running since 1979."),
               ("Test day", "5 problems in 30 minutes. Division E is grades 4 to 6, Division M grades 6 to 8."),
               ("When", "One contest a month, November to March."),
               ("How to enter", "Through a school or homeschool team of up to 35 students."),
               ("Why take it", "A whole season builds steady habits. Patches for the top half, pins for the top 10%."),
               ("Where it leads", "It stands alone. Strong practice for MATHCOUNTS and the AMC 8.")]),
    dict(k="mathcounts", name="MATHCOUNTS", grades="Grades 6 to 8", ours="Our lessons and tests: grades 6 to 8", diff=4,
         dl="Speed and accuracy, harder at each level",
         what="The big middle school contest, with individual rounds, a team round and a fast head-to-head finale.",
         rows=[("Run by", "The MATHCOUNTS Foundation."),
               ("Test day", "Four rounds over about 3 hours. The Sprint round is 30 problems in 40 minutes with no calculator."),
               ("When", "Chapter contests in February 2027, state in March, national May 9 to 10, 2027."),
               ("How to enter", "Through a school team. If the school doesn't take part, a student can enter on their own."),
               ("Why take it", "Team spirit and a clear ladder to climb."),
               ("Where it leads", "School, then chapter, state and national. The top 4 in each state go to nationals, all expenses paid.")]),
    dict(k="amc8", name="AMC 8", grades="Grade 8 and below", ours="Our lessons and tests: grades 6 to 8", diff=3,
         dl="It climbs: the last problems are hard",
         what="The first contest on the AMC ladder, with problems beyond the school curriculum.",
         rows=[("Run by", "The Mathematical Association of America (MAA)."),
               ("Test day", "25 questions in 40 minutes. Students must be under 15.5 on test day."),
               ("When", "Once a year. Next: January 21 to 27, 2027."),
               ("How to enter", "Through a school or a host site such as a college, math circle or learning center. Parents can't register with the MAA directly."),
               ("Why take it", "A great first look at real contest math, and a goal for the middle school years."),
               ("Where it leads", "To the AMC 10 in high school. The AMC 8 itself doesn't lead to the AIME.")]),
    dict(k="amc10", name="AMC 10", grades="Grade 10 and below", ours="Our lessons: grades 9 and 10", diff=4,
         dl="Hard",
         what="High school algebra, geometry, counting and number theory, with no precalculus.",
         rows=[("Run by", "The MAA."),
               ("Test day", "25 multiple choice questions in 75 minutes. Students must be under 17.5 on test day."),
               ("When", "Every November, on an A date and a B date. A student can take both."),
               ("How to enter", "Through a school or host site, like the AMC 8."),
               ("Why take it", "The MAA calls it the first step toward the US team for the International Math Olympiad."),
               ("Where it leads", "A score of 100 or more (out of 150) qualifies for the AIME.")]),
    dict(k="amc12", name="AMC 12", grades="Grade 12 and below", ours="Lessons coming soon", diff=5,
         dl="The hardest here",
         what="Everything on the AMC 10, plus trig, logarithms and complex numbers.",
         rows=[("Run by", "The MAA."),
               ("Test day", "25 multiple choice questions in 75 minutes. Students must be under 19.5 on test day."),
               ("When", "Every November, on the same dates as the AMC 10."),
               ("How to enter", "Through a school or host site."),
               ("Why take it", "The main road to the AIME and the USAMO for juniors and seniors."),
               ("Where it leads", "A score of 85 or more (out of 150) qualifies for the AIME.")]),
]
GUIDE_GRADES = [
    ("Grades 1 to 3", ["kangaroo", "noetic"], "Noetic starts in grade 2."),
    ("Grades 4 and 5", ["kangaroo", "noetic", "olympiad"], ""),
    ("Grade 6", ["kangaroo", "noetic", "olympiad", "mathcounts", "amc8"], ""),
    ("Grades 7 and 8", ["mathcounts", "amc8", "olympiad", "kangaroo", "noetic"], ""),
    ("High school", ["amc10", "amc12", "kangaroo"], ""),
]


# "How to register" pages (Nov 19, Jian's "Approve" on five pages: AMC 8, Math Kangaroo, MATHCOUNTS, Noetic, MOEMS).
# Every fact below was read on the contest's own site on Nov 19, 2026: maa.org/student-programs/amc and maa.org/amcreg;
# mathkangaroo.org/mks/registration (Fee tab), its 2027 centers page and logistics page; mathcounts.org competition
# rules FAQ (cost), critical dates and official rules; noetic-learning.com/mathcontest home and At-Home page;
# moems.org home, about-the-program, register-today and resources. Re-read them before changing a date or fee.
REG_CHECKED = "November 19, 2026"
REGISTER = [
    dict(slug="amc-8", k="amc8", name="AMC 8", org="the MAA", site="maa.org",
         url="https://maa.org/student-programs/amc/",
         lead="Families don't sign up with the MAA. A school or a host site registers, then gives your child the MAA's student form.",
         who=[("Grades", "Grade 8 and below."),
              ("Age", "Under 15.5 on test day."),
              ("How often", "Once a year.")],
         steps=["Ask your child's school whether it is giving the AMC 8.",
                "If it isn't, ask a nearby college, math circle or learning center. The MAA's AMC page links a public list of this year's host sites.",
                "The host site sends you the MAA's student registration form."],
         dates=[("Test window", "January 21 to 27, 2027. The host site picks the day."),
                ("Host sites register by", "January 5, 2027 (new sites). Returning sites have until January 14."),
                ("Ask a site", "Well before January 5, so it has time to order.")],
         fees=[("The MAA charges the site", "$75 to register by January 5, 2027, plus $25 for every 10 students."),
               ("What you pay", "Set by each host site.")],
         test="25 questions in 40 minutes."),
    dict(slug="math-kangaroo", k="kangaroo", name="Math Kangaroo", org="Math Kangaroo USA", site="mathkangaroo.org",
         url="https://mathkangaroo.org/mks/registration/",
         lead="Parents register online and pick a test center in their state.",
         who=[("Grades", "Grades K to 12, for any child who can read and answer on their own."),
              ("Level", "Your child's school grade. Testing at a lower level isn't allowed.")],
         steps=["If your child's school is a center, ask it for its Center Invitation Code.",
                "If not, find a public center in your state with the centers search on the Math Kangaroo site.",
                "Register and pay on Math Kangaroo's registration site."],
         dates=[("Registration", "Open now."),
                ("Regular fee until", "December 31, 2026."),
                ("Late registration", "January 1 to February 1, 2027."),
                ("Test day", "Thursday, March 18, 2027."),
                ("Results", "By May 1, in your registration account.")],
         fees=[("By December 31", "$20 per student."),
               ("January 1 to February 1", "$35 per student."),
               ("Refunds", "None after you register.")],
         test="24 questions (grades 1 to 4) or 30 (grade 5 and up) in 75 minutes.",
         note="This season's remote and self-proctored virtual options are already closed."),
    dict(slug="mathcounts", k="mathcounts", name="MATHCOUNTS", org="the MATHCOUNTS Foundation", site="mathcounts.org",
         url="https://www.mathcounts.org/programs/competition-rules-faq",
         lead="Most students enter through their school. If the school won't take part, a parent can register the student alone.",
         who=[("Grades", "US students in grades 6 to 8, enrolled full time."),
              ("Limit", "Three years of competition per student.")],
         steps=["Ask the school's math teacher whether it is registered. A school sends one team of 4 and up to 10 individuals.",
                "No coach? A parent can register the school, with the school's permission.",
                "Homeschool: register as a home school and send the Home School Participation Form by December 31, 2026.",
                "If the school won't register, check with it first, then register online as a non-school competitor (NSC)."],
         dates=[("Register by", "December 15, 2026. Late fees after that."),
                ("Chapter contests", "February 2027. The chapter search on mathcounts.org shows yours."),
                ("State contests", "March 2027."),
                ("National", "May 9 to 10, 2027.")],
         fees=[("School, by December 15", "$48 per student ($53 after)."),
               ("Non-school competitor", "$75 by December 15 ($85 after). No refunds."),
               ("Going further", "No extra fee to move on to chapter, state or national.")],
         test="A 30-problem Sprint round in 40 minutes, a Target round and a team round."),
    dict(slug="noetic", k="noetic", name="Noetic Math Contest", org="Noetic Learning", site="noetic-learning.com",
         url="https://www.noetic-learning.com/mathcontest/",
         lead="Schools enter teams. If your school doesn't, the At-Home edition lets a parent enter one child.",
         who=[("Grades", "Grades 2 to 8."),
              ("Teams", "Up to 30 students, registered by a teacher or school administrator.")],
         steps=["Ask your child's teacher to register a school team.",
                "If the school won't, register for the At-Home edition. You act as team leader and supervise the online test.",
                "At-Home scores are unofficial: your child gets a score, a national percentile and printable certificates, but no medals."],
         dates=[("School contests", "Fall: November 12 to 25, 2026. Spring: April 1 to 15, 2027."),
                ("At-Home, spring", "Test April 16 to 23, 2027. Register by March 11, or by March 25 with a late fee."),
                ("At-Home, fall", "Registration has closed.")],
         fees=[("School team", "$129 per contest."),
               ("At-Home", "$29 per student, plus $25 if late.")],
         test="20 problems in 50 minutes, no calculator."),
    dict(slug="moems", k="olympiad", name="MOEMS", org="MOEMS", site="moems.org",
         url="https://www.moems.org/pages/register-today",
         lead="MOEMS enrolls teams, not single students. A school, homeschool group or learning center signs up the team.",
         who=[("Division E", "Grades 4 to 6."),
              ("Division M", "Grades 6 to 8."),
              ("Teams", "Up to 35 students. Individuals only with restrictions, so ask MOEMS first.")],
         steps=["Ask your child's school whether it has a MOEMS team.",
                "If not, a homeschool group or learning center can enroll a team on the MOEMS site.",
                "A team can still join after the season starts, at the last-chance fee."],
         dates=[("Contest 1", "November 9 to 30, 2026."),
                ("Contest 2", "December 7 to 28, 2026."),
                ("Contests 3 to 5", "January, February and March 2027."),
                ("Scores due", "March 31, 2027.")],
         fees=[("Per team, now", "$300 in the US, Canada and Mexico ($340 elsewhere)."),
               ("Per student", "Not stated. The fee covers the whole team.")],
         test="5 problems in 30 minutes, five times a season."),
]


# Quick answers (Dec 4 2026, Jian's "Start all four" on the search and AI-answer plan). A short, visible Q&A near the
# top of contest, grade and registration pages, plus FAQPage markup, so search engines and AI assistants can quote a
# dated, sourced answer. Every answer is built from GUIDE, REGISTER and AMC8_SCORES, so the facts stay in one place.
def quick_answers(items, note, title="Quick answers"):
    """items: [(question, answer)]. Returns (html, FAQPage JSON-LD script)."""
    if not items:
        return "", ""
    # An item may carry a third part, (href, label): a link shown after the visible answer only (Dec 12 study-plan Q&A).
    items = [tuple(x) + (None,) * (3 - len(x)) for x in items]
    dl = "".join(f"<div><dt>{e(q)}</dt><dd>{e(a)}" + (f' <a href="{lk[0]}">{e(lk[1])} &rarr;</a>' if lk else "") + "</dd></div>"
                 for q, a, lk in items)
    ld = {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
        {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a, _ in items]}
    return (f'<section class="qa-quick" aria-label="{e(title)}"><h2>{e(title)}</h2><dl>{dl}</dl>'
            f'<p class="glance-note">{e(note)}</p></section>',
            f'<script type="application/ld+json">{json.dumps(ld)}</script>')


def _row(rows, label):
    return next((b for a, b in rows if a == label), "")


def contest_qa(k):
    """The quick answers for one contest: when, who, how to enter, cost, the test, and (AMC 8) good scores."""
    g = next((g for g in GUIDE if g["k"] == k), None)
    r = next((r for r in REGISTER if r["k"] == k), None)
    if not g:
        return [], ""
    name = g["name"]
    the = "the " if k in ("noetic", "amc8", "amc10", "amc12") else ""
    out = [(f"When is the next {name}?", _row(g["rows"], "When")),
           (f"Who can take {the}{name}?", f'{g["grades"]}.' + (f' {r["who"][1][0]}: {r["who"][1][1]}' if r and len(r["who"]) > 1 and r["who"][1][0] in ("Age",) else ""))]
    if r:
        out.append((f"How do I register my child for {the}{name}?", f'{r["lead"]} {r["steps"][0]}'))
        out.append((f"How much does {the}{name} cost?", " ".join(f"{a}: {b}" for a, b in r["fees"][:2])))
    else:
        out.append((f"How do I register for {name}?", _row(g["rows"], "How to enter")))
    out.append((f"What is on the {name} test?", _row(g["rows"], "Test day")))
    if k == "amc8":
        yr, d, h, a = AMC8_SCORES[-1]
        out.append(("What is a good AMC 8 score?",
                    f"In {yr}, the Honor Roll (top 5%) needed {h} out of 25 and Distinction (top 1%) needed {d}. "
                    f"The national average was {a:.1f}. Students in grade 6 or below who score 15 or more earn the Achievement Roll."))
    out.append((f"Where does {the}{name} lead?", _row(g["rows"], "Where it leads")))
    site = r["site"] if r else "maa.org"
    when = REG_CHECKED if r else "November 2026"
    org = r["org"] if r else CONTESTS[k].get("org", "the contest organizer")
    note = f"From {site}, checked {when}. Dates and fees can change, so confirm there. {NAME} is not affiliated with {org}."
    return [(q, a) for q, a in out if a], note


def grade_contests(g):
    g = int(g)
    if g <= 3:
        ks = ["kangaroo"] + (["noetic"] if g >= 2 else [])
    elif g <= 5:
        ks = ["kangaroo", "noetic", "olympiad"]
    elif g == 6:
        ks = ["kangaroo", "noetic", "olympiad", "mathcounts", "amc8"]
    elif g <= 8:
        ks = ["mathcounts", "amc8", "olympiad", "kangaroo", "noetic"]
    else:
        ks = (["amc10"] if g <= 10 else []) + ["amc12", "kangaroo"]
    return ks


def grade_qa(g):
    by = {x["k"]: x for x in GUIDE}
    ks = [k for k in grade_contests(g) if k in by]
    names = [by[k]["name"] for k in ks]
    lst = ", ".join(names[:-1]) + (" and " if len(names) > 1 else "") + names[-1]
    when = ". ".join(f'{by[k]["name"]}: {_row(by[k]["rows"], "When").rstrip(".")}' for k in ks) + "."
    items = [(f"Which math contests can a grade {g} student take?", f"{lst}."),
             (f"When are the grade {g} math contests?", when),
             ("How can my child practice for a math contest at home?",
              "Start with the diagnostic test for your child's contest and grade. A QR code beside every question opens "
              "the video lesson for it, so your child can check a miss and learn the key move on their own.")]
    note = f"Contest dates from each contest's own site, checked {REG_CHECKED}. {NAME} is not affiliated with any contest."
    return items, note


def reg_href(root, k):
    r = next((r for r in REGISTER if r["k"] == k), None)
    return f"{root}how-to-register/{r['slug']}/" if r else ""


def reg_link(root, k):
    """The callout on a contest page and the guide card."""
    h = reg_href(root, k)
    return (f'<p class="reg-link"><a href="{h}"><b>How to register</b><span>Who can enter, dates and fees</span></a></p>'
            if h else "")


def reg_ready(root, k):
    rows = []
    for t in TEST_SETS:
        if t["contest"] != k or not test_live(t):
            continue
        g = t["grades"][len(t["grades"]) // 2]
        links = []
        if t["diag"]:
            links.append(f'<a href="{free_href(root, k, g)}">Diagnostic test</a>')
        if t["practice"] and SHOP.get("live"):
            s = SHOP.get(t["store"]) if t["store"] else {"pack": SHOP.get("pack")}
            if s and s.get("pack"):
                links.append(f'<a href="{e(s["pack"])}" rel="noopener">Practice pack, {PACK_PRICE}</a>')
        if links:
            rows.append(f'<li><b>{e(t["label"])}, {grades_label(t["grades"])}</b><span>{" &middot; ".join(links)}</span></li>')
    return "".join(rows)


def page_register():
    for r in REGISTER:
        root = "../../"
        dl = lambda xs: "".join(f"<div><dt>{e(a)}</dt><dd>{e(b)}</dd></div>" for a, b in xs)
        steps = "".join(f"<li>{e(s)}</li>" for s in r["steps"])
        note = f'<p class="rg-note">{e(r["note"])}</p>' if r.get("note") else ""
        ready = reg_ready(root, r["k"])
        plan = (f'<li><b>AMC 8 in 10 weeks</b><span><a href="{root}amc-8-in-10-weeks/">One key move a week</a></span></li>'
                if r["k"] == "amc8" else
                f'<li><b>Math Kangaroo in 12 weeks</b><span><a href="{root}math-kangaroo-in-12-weeks/">One key move a week, grades 1 to 6</a></span></li>'
                if r["k"] == "kangaroo" else
                f'<li><b>MATHCOUNTS in 10 weeks</b><span><a href="{root}mathcounts-in-10-weeks/">One key move a week, grades 6 to 8</a></span></li>'
                if r["k"] == "mathcounts" else "")
        cq = contest_qa(r["k"])
        qa_items = [(q, a) for q, a in cq[0] if not q.startswith("Where does")]
        qh, ql = quick_answers(qa_items, cq[1])
        season = "2026-27" if r["k"] in ("noetic", "olympiad") else "2027"
        body = head(f"{r['name']} Registration {season}: How to Register, Dates and Fees | {NAME}",
                    f"How to register for {r['name']} {season}: who can enter, key dates, fees ({r['fees'][0][0]}: {r['fees'][0][1].rstrip('.')}) and how to find a test site, from {r['site']}.",
                    f"how-to-register/{r['slug']}/", root, extra=ql)
        body += nav(root, "contests")
        body += f"""<section class="page-head">
 <div class="wrap">
  <p class="eyebrow"><a href="{root}how-to-register/">How to register</a></p>
  <h1>How to register for {e(r['name'])}</h1>
  <p class="lead">{e(r['lead'])}</p>
 </div>
</section>
<section class="sec sec-tight"><div class="wrap rg">
 {qh}
 <div class="rg-card"><h2>Who can enter</h2><dl class="cg-dl">{dl(r['who'])}</dl><p class="rg-test"><b>Test day:</b> {e(r['test'])}</p></div>
 <div class="rg-card"><h2>How to enter</h2><ol class="rg-steps">{steps}</ol>{note}</div>
 <div class="rg-card"><h2>Key dates</h2><dl class="cg-dl">{dl(r['dates'])}</dl></div>
 <div class="rg-card"><h2>Fees</h2><dl class="cg-dl">{dl(r['fees'])}</dl></div>
 <p class="rg-off"><a class="btn btn-primary" href="{e(r['url'])}" rel="noopener">Register on {e(r['site'])}</a></p>
 {f'<div class="rg-ready"><h2>Get ready</h2><ul class="cg-gl">{ready}{plan}</ul></div>' if ready or plan else ""}
 <p class="glance-note">Checked on {e(r['site'])} on {REG_CHECKED}. Dates and fees can change, so confirm there before you pay. Key Move Math is not affiliated with {e(r['org'])}.</p>
</div></section>
"""
        body += foot(root)
        write(f"how-to-register/{r['slug']}/index.html", body)
    root = "../"
    cards = "".join(f'<li><a href="{r["slug"]}/"><b>{e(r["name"])}</b><span>{e(r["lead"])}</span></a></li>' for r in REGISTER)
    body = head(f"How to Register for Math Contests | {NAME}",
                "How to register for AMC 8, Math Kangaroo, MATHCOUNTS, Noetic and MOEMS: who can enter, dates and fees.",
                "how-to-register/", root)
    body += nav(root, "contests")
    body += f"""<section class="page-head">
 <div class="wrap">
  <h1>How to register</h1>
  <p class="lead">Who can enter, how to find a test site, dates and fees for each contest.</p>
 </div>
</section>
<section class="sec sec-tight"><div class="wrap rg">
 <ul class="rg-hub">{cards}</ul>
 <p class="cg-teach">Not sure which contest fits? See <a href="{root}contests/">the parents' guide</a>.</p>
 <p class="glance-note">Checked on each contest's own site on {REG_CHECKED}. We are not affiliated with any contest.</p>
</div></section>
"""
    body += foot(root)
    write("how-to-register/index.html", body)


def page_compare():
    """/contests/: a parents' guide to the contests (Nov 12). One card per contest, then the AMC and MATHCOUNTS
    ladders and an honest note on college. Kept short enough to skim on a phone."""
    root = "../"
    by_k = {g["k"]: g for g in GUIDE}
    jump = "".join(f'<a href="#c-{g["k"]}">{e(g["name"])}</a>' for g in GUIDE)
    def glink(k):
        return f'<a href="#c-{k}">{e(by_k[k]["name"])}</a>'
    grade_rows = "".join(
        f'<li><b>{e(lab)}</b><span>{", ".join(glink(k) for k in ks)}'
        + (f'<small>{e(note)}</small>' if note else "") + '</span></li>'
        for lab, ks, note in GUIDE_GRADES)

    def meter(n):
        return (f'<span class="cg-meter" role="img" aria-label="Difficulty {n} of 5">'
                + "".join(f'<i class="{"on" if i < n else ""}"></i>' for i in range(5)) + "</span>")

    cards = "".join(f"""<article class="cg-card" id="c-{g['k']}">
   <header class="cg-hd"><h2>{e(g['name'])}</h2><p class="cg-gr">{e(g['grades'])}</p></header>
   <p class="cg-what">{e(g['what'])}</p>
   <p class="cg-diff"><b>Difficulty</b>{meter(g['diff'])}<span>{e(g['dl'])}</span></p>
   <dl class="cg-dl">{"".join(f"<div><dt>{e(a)}</dt><dd>{e(b)}</dd></div>" for a, b in g['rows'])}</dl>
   <p class="cg-ft"><a href="{root}{CONTESTS[g['k']]['slug']}/">{e(CONTESTS[g['k']]['short'])} prep &rarr;</a>{f'<a href="{reg_href(root, g["k"])}">How to register &rarr;</a>' if reg_href(root, g["k"]) else ""}<small>{e(g['ours'])}</small></p>
  </article>""" for g in GUIDE)
    amc = [("AMC 8", "Grade 8 and below. Practice for what comes next."),
           ("AMC 10 or AMC 12", "Every November."),
           ("AIME", "100 or more on the AMC 10, or 85 or more on the AMC 12, qualifies. February 5 and 6, 2027, on a computer at a Pearson test center. 15 questions in two 90-minute parts, answers 0 to 999. Ages 13 and up, $85 fee, with help for families who need it."),
           ("USAJMO or USAMO", "Picked mainly by AIME score; AMC scores no longer count. Six proof problems over two days, at official test sites."),
           ("Summer program and US team", "Top scorers are invited to a summer program, where selection tests pick the US team for the International Math Olympiad.")]
    mc = [("School", "Up to 14 students per school."), ("Chapter", "February."), ("State", "March."),
          ("National", "Top 4 per state. May 9 to 10, 2027, in Washington, DC.")]
    ladder = lambda xs: "".join(f'<li><b>{e(a)}</b><span>{e(b)}</span></li>' for a, b in xs)
    qh, ql = quick_answers([
        ("When are the 2026-27 math contests?", ". ".join(f'{g["name"]}: {_row(g["rows"], "When").rstrip(".")}' for g in GUIDE) + "."),
        ("Which math contest should my child start with?",
         "Math Kangaroo is a friendly first contest from grade 1. Noetic starts in grade 2 and MOEMS in grade 4. "
         "MATHCOUNTS and the AMC 8 are the main middle school contests."),
        ("What score qualifies for the AIME?", "100 or more out of 150 on the AMC 10, or 85 or more on the AMC 12. The 2027 AIME is February 5 and 6, 2027."),
    ], f"From each contest's own site, checked November 12 to December 3, 2026. {NAME} is not affiliated with any contest.")
    body = head(f"Math Contests for Kids 2026-27: Dates, Grades and How to Enter | {NAME}",
                "A parents' guide to math contests: Math Kangaroo, Noetic, MOEMS, MATHCOUNTS, AMC 8, AMC 10 and AMC 12. 2026-27 dates, which grades can enter, how hard each is and where it leads.",
                "contests/", root, extra=ql)
    body += nav(root, "contests")
    body += f"""<section class="page-head">
 <div class="wrap">
  <h1>A parents' guide to math contests</h1>
  <p class="lead">What each contest is for, how hard it is, how to enter and where it leads.</p>
  <p class="cg-jump">{jump}</p>
 </div>
</section>
<section class="sec sec-tight"><div class="wrap cg">
 {qh}
 <div class="cg-why">
  <h2>Why kids take contests</h2>
  <ul class="ticks">
   <li>The problems are more interesting than homework, at the right stretch.</li>
   <li>A date on the calendar makes practice stick.</li>
   <li>Certificates, ribbons and team days build confidence.</li>
  </ul>
 </div>
 <div class="cg-grades">
  <h2>Which contests fit which grade</h2>
  <ul class="cg-gl">{grade_rows}</ul>
 </div>
 <div class="cg-cards">{cards}</div>
 <div class="cg-paths">
  <div class="cg-path"><h2>The AMC ladder</h2><ol class="cg-ladder">{ladder(amc)}</ol></div>
  <div class="cg-path"><h2>The MATHCOUNTS ladder</h2><ol class="cg-ladder">{ladder(mc)}</ol></div>
 </div>
 <div class="cg-college">
  <h2>Do contests help with college?</h2>
  <p>No contest guarantees admission, and most strong applicants never take the AIME. A result is an achievement a student can list on applications, and reaching the AIME or beyond is rare by design.</p>
  <p>The lasting gain is the skill: reading a problem carefully, trying a plan and checking it. That carries into school math and later STEM classes.</p>
 </div>
 <p class="cg-teach">Teach a class or coach a team? See <a href="{root}teachers/">For teachers and clubs</a>.</p>
 <p class="glance-note">Facts are from each contest's own site, checked November 12, 2026. Rules and dates can change, so check there before you register. Difficulty is our own view. We are not affiliated with any contest.</p>
</div></section>
"""
    body += test_cta(root, compact=True) + foot(root)
    write("contests/index.html", body)


def page_teachers():
    """/teachers/: for teachers and club coaches (Nov 12, Jian approved the growth idea, then "Sell it" for the
    Club & Coach License). Diagnostics download straight away, a one-period plan, then the $99 license. Its Buy button
    shows only once shop.json has "club" (the Payhip link), which waits on Jian's yes to list it."""
    root = "../"
    # Nov 14, Jian: the diagnostic list "look[s] very disorganized". Grouped by contest (contest outranks grade),
    # groups youngest first, grades ascending inside, a grade filter on top, and a small PDF button per row.
    groups = {}
    for t in sorted((t for t in TEST_SETS if t["diag"]), key=lambda t: (min(t["grades"]), max(t["grades"]))):
        groups.setdefault(t["label"], []).append(t)
    dl_icon = ('<svg viewBox="0 0 24 24" width="16" height="16" aria-hidden="true"><path d="M12 4v11m0 0-4.5-4.5M12 15l4.5-4.5M5 19h14" '
               'fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/></svg>')
    rows = "".join(
        f'<div class="tc-grp" data-g="{" ".join(str(g) for t in ts for g in t["grades"])}"><h3>{e(label)}</h3><ul class="tc-list">'
        + "".join(f'<li data-g="{" ".join(map(str, t["grades"]))}"><span>{grades_label(t["grades"])}</span>'
                  f'<a class="tc-dl" href="{diag_url(t)}" rel="noopener" aria-label="{e(label)} diagnostic, {grades_label(t["grades"])}, PDF">'
                  f'{dl_icon}PDF</a></li>' for t in ts)
        + '</ul></div>' for label, ts in groups.items())
    all_g = sorted({g for ts in groups.values() for t in ts for g in t["grades"]})
    chips = ('<div class="tc-chips" role="group" aria-label="Filter by grade"><button type="button" class="tc-chip" aria-pressed="true" data-g="">All</button>'
             + "".join(f'<button type="button" class="tc-chip" aria-pressed="false" data-g="{g}">{g}</button>' for g in all_g) + '</div>')
    steps = [("Print one per student.", "Keep the answer key, the last page, for yourself."),
             ("Time it like the contest.", "One class period is enough."),
             ("Grade with the key.", "Each answer names the key move that solves it."),
             ("Send misses home.", "A QR code beside every problem opens a full video lesson on that move."),
             ("Warm up on the top miss.", "Next meeting, start with the key move most students missed.")]
    plan = "".join(f'<li><b>{e(a)}</b> {e(b)}</li>' for a, b in steps)
    # Dec 2, Jian: "make it free for all the teachers. I want this to feel like a nonprofit. If teachers email me
    # from their school email, I will send them coupon for 100% off." The private code is never printed on the site.
    free_mail = f"mailto:{CONTACT}?subject=Free%20materials%20for%20my%20class"
    buy = f'<a class="btn btn-primary btn-lg" href="{free_mail}">Email us from your school address</a>'
    body = head(f"For Teachers and Math Clubs: Classroom Contest Tests | {NAME}",
                "Everything is free for teachers: printable contest math tests for your class or club, with answer keys and a video lesson for every problem. Email us from your school address.",
                "teachers/", root)
    body += nav(root, "teachers")
    body += f"""<section class="page-head">
 <div class="wrap">
  <h1>For teachers and clubs</h1>
  <p class="lead">Run contest practice in one class period. Everything prints, and every problem links to a full video lesson.</p>
 </div>
</section>
<section class="sec sec-tight"><div class="wrap tc">
 <div class="tc-box tc-free" id="free-for-teachers">
  <h2>Everything is free for teachers</h2>
  <p>We started Key Move Math to help kids learn to think, and teachers do that work every day. So every test pack and the club license are yours at no cost.</p>
  <p>Email <a href="{free_mail}">{CONTACT}</a> from your school email address, and we'll reply with a code that makes everything free.</p>
 </div>
 <div class="tc-box">
  <h2>Start with a diagnostic</h2>
  <p>Free to copy for your whole class. No sign-up. Answer key on the last page.</p>
  <div class="tc-diag" data-tc-diag><p class="tc-chips-h">Grade</p>{chips}{rows}</div>
 </div>
 <div class="tc-box">
  <h2>How to run it</h2>
  <ol class="tc-steps">{plan}</ol>
 </div>
 <div class="tc-box tc-club" id="club">
  <p class="eyebrow">Club &amp; Coach License &middot; free for teachers</p>
  <h2>Running a club or team?</h2>
  <p>A whole season of practice, licensed to copy for your group.</p>
  <ul class="ticks">
   <li>30 practice tests for grades 4 to 6: Noetic-style Grade 5 Tests 1 to 20 and MOEMS-style Seasons 1 to 10</li>
   <li>Copy for every student in one club, team, class or program at one location, with no yearly renewal</li>
   <li>Coach kit: a 10-week season plan, team score trackers and every answer key in one booklet</li>
  </ul>
  {buy}
  <p class="small">Teaching one class? Any <a href="{root}mock-tests/">10-test pack</a> is free for you too.</p>
 </div>
 <p class="glance-note">Every problem is our own. Not affiliated with any contest. Questions: <a href="mailto:{CONTACT}">{CONTACT}</a></p>
</div></section>
"""
    body += foot(root)
    write("teachers/index.html", body)


# /math-gifts/ (Nov 20, Jian approved the holiday idea "Math gifts for contest kids"): every 10-test pack as a gift,
# by contest and grade, plus a printable gift card. No dates (Nov 12 rule). Store links only; Payhip is unchanged.
GIFT_PACKS = [  # (TEST_SETS key, pack name, one line on what's inside)
    ("kangaroo-1-2", "Kangaroo-style Grades 1-2 Practice Pack", "Picture puzzles, shapes, patterns and counting."),
    ("kangaroo-3-4", "Kangaroo-style Grades 3-4 Practice Pack", "Mirrors, cube nets, folding and views from above."),
    ("kangaroo-5-6", "Kangaroo-style Grades 5-6 Practice Pack", "Nets, cube stacks, folds and mirror puzzles."),
    ("noetic-2", "Noetic-style Grade 2 Practice Pack", "20 problems each, easy to hard, 50 minutes."),
    ("noetic-3", "Noetic-style Grade 3 Practice Pack", "20 problems each, easy to hard, 50 minutes."),
    ("noetic-4", "Noetic-style Grade 4 Practice Pack", "20 problems each, easy to hard, 50 minutes."),
    ("noetic-5", "Noetic-style Grade 5 Practice Pack", "20 problems each, easy to hard, 50 minutes."),
    ("moems-4-6", "MOEMS-style Practice Pack", "Each test is a full season: 5 contests of 5 problems."),
    ("moems-6-8", "MOEMS-style Grades 6-8 Practice Pack", "Full seasons with number theory, counting and algebra."),
    ("mathcounts-6-8", "MATHCOUNTS-style Practice Pack", "Sprint and Target rounds in every test."),
    ("amc8-6-8", "AMC 8-style Countdown Pack", "25 problems in 40 minutes, with a week-by-week plan."),
    ("amc10-9-10", "AMC 10-style Practice Pack", "25 problems in 75 minutes."),
    ("amc12-11-12", "AMC 12-style Practice Pack", "25 problems in 75 minutes, with trig, logs and complex numbers."),
]
GIFT_CARD = "assets/pdf/key-move-math-gift-card.pdf"


def page_gifts():
    root = "../"
    sets = {t["key"]: t for t in TEST_SETS}
    groups = {}
    for key, name, line in GIFT_PACKS:
        t = sets[key]
        link = store_of(t).get("pack") if SHOP.get("live") else None
        if link:
            groups.setdefault(t["label"], []).append((t, name, line, link))
    rows = "".join(
        f'<div class="tc-grp" data-g="{" ".join(str(g) for x in ps for g in x[0]["grades"])}"><h3>{e(label)}</h3><ul class="tc-list gf-list">'
        + "".join(f'<li data-g="{" ".join(map(str, t["grades"]))}"><span class="gf-tx"><b>{e(name)}</b>'
                  f'<small>{grades_label(t["grades"])} &middot; 10 tests &middot; {e(line)}</small></span>'
                  f'<a class="btn btn-primary gf-buy" href="{e(link)}" rel="noopener">Buy, {PACK_PRICE}</a></li>' for t, name, line, link in ps)
        + '</ul></div>' for label, ps in groups.items())
    all_g = sorted({g for ps in groups.values() for x in ps for g in x[0]["grades"]})
    chips = ('<div class="tc-chips" role="group" aria-label="Filter by grade"><button type="button" class="tc-chip" aria-pressed="true" data-g="">All</button>'
             + "".join(f'<button type="button" class="tc-chip" aria-pressed="false" data-g="{g}">{g}</button>' for g in all_g) + '</div>')
    steps = [("Pick a pack.", "The download link comes to your email right after checkout."),
             ("Print the gift card.", "Write their name and the pack on it."),
             ("Wrap it.", "Tuck the card in with the first printed test, or forward the download email.")]
    how = "".join(f'<li><b>{e(a)}</b> {e(b)}</li>' for a, b in steps)
    body = head(f"Math Gifts for Contest Kids: Practice Test Packs | {NAME}",
                "Math gifts for kids who love contests: 10-test practice packs for Kangaroo, Noetic, MOEMS, MATHCOUNTS, AMC 8 and AMC 10-style practice, Grades 1 to 10, with a printable gift card.",
                "math-gifts/", root)
    body += nav(root, "gifts")
    body += f"""<section class="page-head">
 <div class="wrap">
  <h1>Math gifts for contest kids</h1>
  <p class="lead">A pack of 10 practice tests for the contest they love, with a gift card you print at home.</p>
  <p class="cs-actions"><a class="btn btn-primary" href="{root}{GIFT_CARD}" download>Download the gift card (PDF)</a></p>
  {sale_banner(root, " sale-page")}
 </div>
</section>
<section class="sec sec-tight"><div class="wrap tc">
 <div class="tc-box">
  <h2>Pick a pack</h2>
  <p>Each pack: 10 printable tests, worked answer keys, and a QR code by every question that opens a full video lesson on its key move.</p>
  <div class="tc-diag" data-tc-diag><p class="tc-chips-h">Grade</p>{chips}{rows}</div>
  {FINAL_SALE}
 </div>
 <div class="tc-box gf-how">
  <h2>How to give it</h2>
  <ol class="tc-steps">{how}</ol>
  <a class="gf-card" href="{root}{GIFT_CARD}" download><img src="{root}assets/img/gift-card.webp" alt="The printable gift card: A gift for, Contest math practice, Pack, From, and a QR code to the video lessons" width="600" height="385" loading="lazy"></a>
 </div>
 <p class="glance-note">Every problem is our own. Each test is written in the style of its contest. {NAME} is not affiliated with or endorsed by Math Kangaroo, Noetic Learning, MOEMS, the MATHCOUNTS Foundation or the MAA.</p>
</div></section>
"""
    body += foot(root)
    write("math-gifts/index.html", body)


def page_404():
    root = "/"
    body = head(f"Page not found | {NAME}", "This page does not exist.", "404.html", root, noindex=True)
    body += nav(root)
    body += f"""<section class="page-head"><div class="wrap"><h1>That page is missing.</h1>
<p class="lead">Even the best tool can't find it. Try the lessons instead.</p>
<p><a class="btn btn-primary btn-lg" href="{root}lessons/">See all lessons</a></p>
{search_form(root, "nf-q", "Or look for a key move")}</div></section>"""
    body += foot(root)
    write("404.html", body)


def page_qr(l):
    """Stable short link for QR codes in tests and videos: t/<tool number>/ sends the visitor to the video
    once YouTube has it public, and to the lesson page on this site until then (the hourly rebuild flips it)."""
    n = int(l["tool_num"])
    lesson_url = f"{SITE}/lessons/{l['slug']}/"
    target = f"https://youtu.be/{l['video_id']}" if l.get("video_id") and l["live"] else lesson_url
    t = e(target)
    write(f"t/{n}/index.html", f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Tool #{n}: {e(l['tool'])} | {NAME}</title>
<meta name="robots" content="noindex">
<link rel="canonical" href="{e(lesson_url)}">
<meta http-equiv="refresh" content="0; url={t}">
<script>location.replace({json.dumps(target)});</script>
</head>
<body style="font-family:system-ui,sans-serif;padding:24px">
<p>Opening Tool #{n}, {e(l['tool'])}&hellip;</p>
<p><a href="{t}">Tap here if it does not open.</a></p>
</body>
</html>
""")


def _qp_svg(fig, px=150):
    """build-time: the test PDF sizes figures in inches; on the page draw them at px per inch, shrinking to fit a phone."""
    def big(m):
        return f'{m.group(1)}="{float(m.group(2)) * px:.0f}"'
    return re.sub(r'\b(width|height)="([\d.]+)in"', big, fig)


def page_qpage(p, prev, nxt):
    lab = p.get("label", str(p["n"]))
    """Dec 19 (Jian: "yes"): keymovemath.com/q/<code>/, the page a test question's QR code opens. The question and its
    picture, a first hint, the steps one tap at a time, the answer last, then the key-move video. The PDFs print these
    codes, so a code's address never changes. noindex: the pages are for the people who hold the test."""
    root = "../../"
    path = f"q/{p['code']}/"
    where = f"{p['contest']}-Style {p['test']}"
    title = f"{where}, Problem {lab}: step-by-step solution | {NAME}"
    body = head(title, f"Hint, steps and answer for problem {lab} of the {where}.", path, root, noindex=True)
    body += nav(root)
    fig = f'<div class="qp-fig">{_qp_svg(p["fig"])}</div>' if p.get("fig") else ""
    if p.get("choices"):
        ch = '<ol class="qp-ch">' + "".join(f'<li><b>({L})</b> {e(c)}</li>' for L, c in zip("ABCDE", p["choices"])) + "</ol>"
    elif p.get("choices_html"):
        ch = f'<div class="qp-chp">{_qp_svg(p["choices_html"], 110)}</div>'
    else:
        ch = ""
    steps = [("First hint", p["hint"])] + [(f"Step {i}", s) for i, s in enumerate(p["steps"], 1)]
    ans = f'({p["a"]}) {p["value"]}' if p.get("choices") or p.get("choices_html") else f'{p["a"]}{(" " + p["unit"]) if p.get("unit") else ""}'
    if p.get("choices_html") and not p.get("value"):
        ans = f'({p["a"]})'
    det = "".join(f'<details class="qp-d"><summary>{lab}</summary><p>{e(t)}</p></details>' for lab, t in steps)
    det += f'<details class="qp-d qp-ans"><summary>Answer</summary><p>{e(ans)}</p></details>'
    lesson = (f'<p class="qp-vid"><a class="btn btn-primary" href="{root}lessons/{p["lesson"]}/">Watch the key move: {e(p["tool"])}</a></p>'
              if p["lesson"] in LIVE_SLUGS else "")
    pn = "".join([f'<a href="{root}q/{prev[0]}/">&larr; Problem {e(prev[1])}</a>' if prev else "<span></span>",
                  f'<a href="{root}q/{nxt[0]}/">Problem {e(nxt[1])} &rarr;</a>' if nxt else "<span></span>"])
    body += f"""<section class="sec sec-tight"><div class="wrap qp">
 <p class="eyebrow qp-where">{" &middot; ".join(e(x) for x in (where, p["grade"], "Problem " + str(lab)) if x)}</p>
 <div class="qp-q"><p class="qp-num">{e(lab)}</p><div><p class="qp-text">{e(p["q"])}</p>{fig}{ch}</div></div>
 <p class="qp-how">Open one step at a time. As soon as you see the way, close this page and finish it yourself.</p>
 <div class="qp-steps">{det}</div>
 {lesson}
 <nav class="qp-pn" aria-label="Other problems">{pn}</nav>
 <p class="qp-aff">Original practice problem. Not affiliated with or endorsed by the contest's organizer.</p>
</div></section>
<script>document.querySelectorAll('.qp-steps').forEach(function(w){{var d=w.querySelectorAll('details');d.forEach(function(x,i){{if(i>0)x.hidden=true;x.addEventListener('toggle',function(){{if(x.open&&d[i+1])d[i+1].hidden=false;}});}});}});</script>
"""
    body += foot(root, cta=False)
    write(path + "index.html", body)


def load_qpages():
    pth = os.path.join(ROOT, "data", "qpages.json")
    return json.load(open(pth, encoding="utf-8")) if os.path.exists(pth) else {}


def load_upcoming():
    p = os.path.join(ROOT, "data", "upcoming_tools.json")
    return json.load(open(p))["tools"] if os.path.exists(p) else []


def page_qr_upcoming(t):
    """t/N for a tool printed on a test before its lesson exists (Nov 11: Kangaroo-style Grades 5-6 diagnostic
    QRs t/41, t/42). Opens the YouTube lesson once video_id is set and YouTube plays it; until then a short "lesson coming soon" page."""
    n = int(t["tool_num"])
    live_path = os.path.join(ROOT, "data/live.json")
    playable = set(json.load(open(live_path)).get("upcoming", [])) if os.path.exists(live_path) else set()
    if t.get("video_id") in playable:
        target = f"https://youtu.be/{t['video_id']}"
        write(f"t/{n}/index.html", f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Tool #{n}: {e(t['tool'])} | {NAME}</title>
<meta name="robots" content="noindex">
<meta http-equiv="refresh" content="0; url={e(target)}">
<script>location.replace({json.dumps(target)});</script>
</head>
<body style="font-family:system-ui,sans-serif;padding:24px">
<p>Opening Tool #{n}, {e(t['tool'])}&hellip;</p>
<p><a href="{e(target)}">Tap here if it does not open.</a></p>
</body>
</html>
""")
        return
    root = "/"
    body = head(f"Tool #{n}: {e(t['tool'])} | {NAME}", f"Key move #{n}, {t['tool']}. Video lesson coming soon.",
                f"t/{n}/", root, noindex=True)
    body += nav(root)
    body += f"""<section class="page-head"><div class="wrap">
  <p class="eyebrow">{e(t['style'])} &middot; {e(t['grades'])} &middot; Tool #{n}</p>
  <h1>{e(t['tool'])}</h1>
  <p class="lead">The video lesson for this key move is coming soon. Subscribe and it will show up in your feed.</p>
  <p class="soon-ctas"><a class="btn btn-primary btn-lg" href="https://www.youtube.com/@keymovemath?sub_confirmation=1" rel="noopener">Subscribe on YouTube</a>
  <a class="btn btn-ghost-d btn-lg" href="{root}lessons/">See the lessons out now</a></p>
</div></section>"""
    body += foot(root)
    write(f"t/{n}/index.html", body)


def extras(lessons, urls):
    today = date.today().isoformat()
    sm = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    # Nov 26: Search Console flagged sitemap pages with noindex. Only list pages that exist and are indexable.
    for u in urls:
        p = os.path.join(OUT, u + "index.html" if (u == "" or u.endswith("/")) else u)
        if not os.path.exists(p) or 'name="robots" content="noindex"' in open(p, encoding="utf-8").read():
            continue
        sm.append(f"<url><loc>{SITE}/{u}</loc><lastmod>{today}</lastmod></url>")
    sm.append("</urlset>")
    write("sitemap.xml", "\n".join(sm) + "\n")
    write("robots.txt", f"User-agent: *\nAllow: /\nSitemap: {SITE}/sitemap.xml\n")
    # Google Search Console ownership file (Nov 20); keep it or the site loses verification
    write("google6d49699635b91a7f.html", "google-site-verification: google6d49699635b91a7f.html")
    write("assets/img/favicon.svg", mark(64))
    write(".nojekyll", "")


def main():
    lessons = load()
    SHOP.update(load_shop())
    for t in TEST_SETS:
        if t.get("store") in ("amc10", "moems68", "amc12"):
            t["practice"] = bool(SHOP.get(t["store"]))
    # A grade is live once it has lessons or a free/practice test (Nov 11: MOEMS 4-6, AMC 8 and MATHCOUNTS 6-8).
    GRADES[:] = [(g, any(str(l["grade"]) == g or (l["live"] and int(g) in title_grades(l)) for l in lessons) or any(int(g) in t["grades"] and test_live(t) for t in TEST_SETS))
                 for g, _ in GRADES]
    if os.path.exists(OUT):
        shutil.rmtree(OUT)
    shutil.copytree(os.path.join(ROOT, "assets"), os.path.join(OUT, "assets"))
    page_home(lessons)
    page_lessons(lessons)
    for l in lessons:
        page_lesson(l, lessons)
    urls = ["", "free/", "lessons/", "key-moves/", "study-plan/", "amc-8-in-10-weeks/", "amc-8-winter-break-sprint/", "amc-8-scores/", "amc-8-cheat-sheet/", "math-kangaroo-in-12-weeks/", "mathcounts-in-10-weeks/", "contests/", "teachers/", "math-gifts/", "math-corner/", "grade-5/", "mock-tests/", "about/"]
    qh5, ql5 = quick_answers(*grade_qa(5))
    page_group("grade-5", f"Grade 5 Math Competition Practice: Contests, Tests and Lessons | {NAME}", "Grade 5 math",
               "The key moves that come up most on Grade 5 contests, grouped by topic. Each one is a full video lesson.",
               grade_lessons(lessons, 5),
               "Which math contests a grade 5 student can take and when, plus video lessons on the key moves, from shaded area to round-trip speed.",
               badge="5", picker=contest_picker(lessons, 5, "../"), pl=playlist_links(5), extra=qh5, ld=ql5)
    for g, live in GRADES:
        if live and g != "5":
            gt = [t for t in TEST_SETS if int(g) in t["grades"] and test_live(t)]
            qh, ql = quick_answers(*grade_qa(g))
            page_group(f"grade-{g}", f"Grade {g} Math Competition Practice: Contests, Tests and Lessons | {NAME}", f"Grade {g} math",
                       f"The key moves that come up most on Grade {g} contests, grouped by topic. Pick a contest for its tests.",
                       grade_lessons(lessons, g),
                       f"Which math contests a grade {g} student can take and when, a diagnostic test for each, and video lessons on the key moves.",
                       badge=g, picker=contest_picker(lessons, g, "../"), tests=False,
                       extra=qh + "".join(test_blocks("../", gt, g)), pl=playlist_links(g), ld=ql)
            urls.append(f"grade-{g}/")
    for g, _ in GRADES:
        for k in CONTESTS:
            if combo_live(lessons, g, k):
                page_combo(lessons, g, k)
                urls.append(f"grade-{g}/{k}/")
    for k, C in CONTESTS.items():
        sub = [l for l in lessons if k in l["contests"]]
        lead = (f"Key moves that come up on {C['name']}. {C['blurb']} Independent practice, not affiliated with {C.get('org', C['name'])}."
                if sub else f"{C['blurb']} Independent practice, not affiliated with {C.get('org', 'the ' + C['name'] + ' organizers')}.")
        plan10 = ('<p class="a8-link"><a href="../amc-8-in-10-weeks/"><b>AMC 8 in 10 weeks</b>'
                  '<span>One key move a week, with practice and a matching test</span></a></p>') if k == "amc8" else ""
        cq = contest_qa(k)
        qh, ql = quick_answers(*cq) if cq[0] else ("", "")
        has_tests = any(test_live(t) for t in TEST_SETS if t["contest"] == k)
        page_group(C["slug"], f"{C['name']} Prep: {'Practice Tests and ' if has_tests else ''}Video Lessons | {NAME}", f"{C['name']} prep", lead, sub,
                   f"{C['name']} prep: {'practice tests with worked answers and ' if has_tests else ''}video lessons on the problem-solving tools that come up most, plus dates, who can enter and how to register.",
                   ld=ql,
                   picker=grade_picker(lessons, k, "../"),
                   tests=k,  # each contest page links only its own tests
                   pl=playlist_links(contest=k),
                   # Nov 13: a contest with practice tests on sale shows its test box above the lessons too.
                   extra=qh + reg_link("../", k) + ("" if sub and not any(t["practice"] for t in TEST_SETS if t["contest"] == k)
                   else plan10 + "".join(test_blocks("../", [t for t in TEST_SETS if t["contest"] == k]))))
        if sub:
            urls.append(C["slug"] + "/")
    write("amc-prep/index.html", '<!doctype html><meta charset="utf-8"><meta name="robots" content="noindex">'
          '<meta http-equiv="refresh" content="0; url=/#contests-h"><a href="/#contests-h">AMC 8, AMC 10 and AMC 12</a>')
    page_tests(lessons, SHOP)
    page_free()
    page_teachers()
    page_gifts()
    LIVE_SLUGS.update({l['slug']: l['tool'] for l in lessons if l['live']})
    page_math_corner()
    page_cheatsheet(lessons)
    page_plan()
    page_amc8_plan(lessons)
    page_amc8_sprint(lessons)
    page_amc8_scores()
    page_amc8_cheat()
    page_kangaroo_plan(lessons)
    page_mathcounts_plan(lessons)
    pp = practice_pages(lessons)
    for p in pp:
        page_practice_topic(*p, pp)
    page_practice(pp)
    urls += ["practice/"] + [f"practice/{p[2]}/" for p in pp]
    page_compare()
    page_register()
    urls += ["how-to-register/"] + [f"how-to-register/{r['slug']}/" for r in REGISTER]
    page_about(lessons)
    page_404()
    for l in lessons:
        page_qr(l)
    taken = {int(l["tool_num"]) for l in lessons}
    qp = load_qpages()
    for p in qp.values():
        pre = p["code"].rsplit("-", 1)[0]
        prev, nxt = f"{pre}-{p['n'] - 1}", f"{pre}-{p['n'] + 1}"
        page_qpage(p, (prev, qp[prev].get("label", str(p["n"] - 1))) if prev in qp else None,
                   (nxt, qp[nxt].get("label", str(p["n"] + 1))) if nxt in qp else None)
    for t in load_upcoming():
        if int(t["tool_num"]) not in taken:  # a real lesson always wins the short link
            page_qr_upcoming(t)
    urls += [f"lessons/{l['slug']}/" for l in lessons if l["live"]]
    urls += [f"math-corner/{n['slug']}/" for n in MC]
    extras(lessons, urls)
    missing = [l["slug"] for l in lessons for x in (".webp", "-lg.webp", ".jpg")
               if not os.path.exists(os.path.join(ROOT, "assets/covers", l["slug"] + x))]
    if missing:  # a missing cover shows as a broken image on the site (Nov 11: 11 were missing)
        print("WARNING missing covers:", ", ".join(sorted(set(missing))))
    print(f"built {OUT}: {sum(l['live'] for l in lessons)} of {len(lessons)} lessons live")


if __name__ == "__main__":
    main()
