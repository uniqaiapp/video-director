#!/usr/bin/env python3
"""Build the GitHub Pages site (docs/) from examples/, references/ and scripts/storyboard.py. Stdlib only.

    python3 scripts/site.py          # writes docs/
    python3 scripts/site.py --check  # exits 1 if docs/ is out of date

The model table, keyword hints and renderer come from storyboard.py, so the site, the CLI and the committed
examples/*.md cannot disagree. The in-browser builder (site/builder.js) is a port of the renderer; tests/test_site.py
runs both over every example and model and fails on any difference. Static assets live in site/ and are copied as is.
"""
import html
import json
import os
import re
import shutil
import sys
import tempfile
from urllib.parse import urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import storyboard as sb  # noqa: E402

ROOT = sb.ROOT
OUT = os.path.join(ROOT, "docs")
STATIC = os.path.join(ROOT, "site")

BASE = "https://uniqaiapp.github.io/video-director/"
REPO = "https://github.com/uniqaiapp/video-director"
HUB = "https://uniqaiapp.github.io/"
UNIQ = "https://" + "uniqai.app"
CAMPAIGN = "video-director"
SITE_UPDATED = "2026-11-26"  # fixed so the output is deterministic; bump when the site content changes
OG_IMAGE = BASE + "assets/social-preview.png"
OG_SIZE = (1707, 853)
POSTHOG_KEY = "phc_AVmhcac2jVRwi9asHEuhzJXnAbQA2hzfUxzWvzjyLPc8"  # public project key (EU), same as uniqai.app
LINKEDIN = "https://www.linkedin.com/in/vlad-yasinski-ua5er/"
AUTHOR = {"@type": "Person", "name": "Vlad Yasinski", "url": "https://www.roimobi.com/",
          "sameAs": [LINKEDIN, "https://github.com/ua5er"]}
NOTES_URL = REPO + "/blob/main/references/model-notes.md"
MODEL_PAGES = ["kling", "veo", "wan", "seedance", "runway"]
ASPECTS = ["16:9", "9:16", "1:1", "4:3", "3:4", "21:9"]
MODES = {"t2v": "text-to-video", "i2v": "image-to-video"}

TOOLS = [  # other uniqaiapp tools, shown in "More free tools"
    ("awesome-ai-video-prompts", "AI video prompt gallery", "Curated prompts for Kling, Veo, Wan, Runway and Seedance, with the settings behind each one."),
    ("ugc-ad-director", "UGC ad scripts", "Product and audience in, a hook, beats, captions and image-to-video prompts out."),
    ("no-plastic", "Natural AI portraits", "Prompt rules and a checker that keep AI portraits from looking plastic."),
    ("ai-video-pricing", "AI video prices", "Price per second and per clip for AI video models, with a source and date on every row."),
    ("deslop-ru", "Russian AI-text cleaner", "Find and rewrite the phrases that make Russian text sound machine-written."),
    ("suno-producer", "Suno song producer", "Structure, tags and style lines for Suno songs."),
]

FORMATTER = {  # what render() does for each model, written from the branches in storyboard.render
    "kling": [
        "Order: subject in its setting, then the look (style, lens, light), the start-frame line for image-to-video, each beat as a timed shot with its camera move, one sentence of motion, one sentence of audio.",
        "Beats keep their timestamps because Kling 3.0 follows them as shots. For one continuous take, drop the timestamps.",
        "The negative list goes to Kling's separate negative prompt field, not into the prompt.",
    ],
    "veo": [
        "Writes \"One continuous take over N seconds.\" and joins the beats with \"Then\", each keeping its camera move. Veo does one shot per generation.",
        "Audio gets its own sentence: ambience, sound effects, and dialogue in quotes with a speaker, which Veo turns into lip-synced speech.",
        "When there is dialogue, \"subtitles, captions\" are added to the negative list because Veo tends to burn them in.",
        "Negatives stay plain nouns for the negativePrompt field; \"no X\" inside the prompt is ignored.",
    ],
    "wan": [
        "Built to fit an 800-character prompt field: the style line is dropped, lens and light stay, the beats are merged into one description.",
        "Audio is described in the prompt. The negative field takes up to 500 characters.",
        "Wan 2.5 clips are 5 or 10 seconds, so a storyboard of another length gets a re-time warning.",
    ],
    "seedance": [
        "Writes numbered shots: \"Shot 1 (0-2s): action. Camera: move.\" Seedance 2.0 follows multi-shot descriptions.",
        "There is no separate negative field, so the list is appended to the prompt as an \"Avoid:\" sentence.",
        "Audio is described in the prompt like the other native-audio models.",
    ],
    "runway": [
        "Leads with the first beat's camera move, then subject and setting, the beats joined with \"Then\", the motion sentence and the style.",
        "Runway reads positive phrasing only: the negative list is dropped, and so is the sound block because the model has no native audio.",
        "Gen-4 is image-to-video first, so give it a start frame; Gen-4.5 also takes text only. Prompts are limited to 1000 characters.",
    ],
}
FAQ = [
    ("Which model should I pick?",
     "Dialogue or sound that matters: Veo 3 (strongest native audio, but 8 s max). A cut inside the clip or 10-15 s: Kling 3.0 or Seedance 2.0 (multi-shot). A start image and a product: Runway Gen-4 or Kling. A cheap first pass: Wan 2.5, keep the prompt short. The checks under each tab tell you what will not fit before you spend credits."),
    ("Does the builder send what I type anywhere?",
     "No. The prompt is built in your browser and the text you type is not sent or stored: the page sets no cookies and uses no local storage. Anonymous, cookieless counts of actions such as copying a prompt or switching a model tab are sent for site analytics, never the text itself, and the browser's Do Not Track setting is respected."),
    ("Are the model limits current?",
     "They were read from each vendor's public documentation on %s and are listed with sources in references/model-notes.md. Vendors change limits without notice. When a check disagrees with the vendor page, trust the page and open an issue with the URL and date." % sb.CHECKED_ON),
    ("The clip floats, slides or morphs. What do I change?",
     "One field at a time. Floating or sliding is the motion sentence (\"feet plant firmly on each step\", \"the cup rests on the saucer\"). Morphing is usually too many events, so remove a beat or turn the last one into a hold. Artefacts go in the negative list as nouns. references/motion-physics.md has the phrases."),
    ("Does this work for Sora, Hailuo, Luma or Pika?",
     "Use the Generic tab: the full structured prompt with a separate negative list, which you trim to the model's limit by hand. The CLI accepts sora as an alias for generic because OpenAI discontinued Sora in 2026 and there is no live target to format for."),
    ("Can I run it from a terminal or a coding agent?",
     "Yes. The same renderer ships as a stdlib Python script (python3 scripts/storyboard.py new, check, render), a Claude Code skill, a Cursor rule and a Codex AGENTS.md snippet. The code is MIT, the vocabulary tables in references/ are CC BY 4.0."),
]


# ---------------------------------------------------------------- helpers

def esc(s):
    return html.escape(str(s), quote=True)


def utm(path, medium="pages", content=None):
    q = "utm_source=github&utm_medium=%s&utm_campaign=%s" % (medium, CAMPAIGN)
    if content:
        q += "&utm_content=" + content
    return UNIQ + path + ("&" if "?" in path else "?") + q


def uniq_path(model):
    u = sb.MODELS[model].get("uniqai")
    return urlparse(u).path if u else None


def jdump(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


def lc_first(s):
    return s[:1].lower() + s[1:] if s else s


def cap_first(s):
    return s[:1].upper() + s[1:] if s else s


def strip_dot(s):
    return (s or "").strip().rstrip(".")


def load_examples():
    """{slug: board}, ordered like the table in examples/README.md, then alphabetical."""
    names = sorted(f[:-5] for f in os.listdir(os.path.join(ROOT, "examples")) if f.endswith(".json"))
    with open(os.path.join(ROOT, "examples", "README.md"), encoding="utf-8") as f:
        listed = re.findall(r"\[([a-z0-9-]+)\]\(\1\.md\)", f.read())
    order = [n for n in listed if n in names]
    order += [n for n in names if n not in order]
    out = {}
    for n in order:
        board = sb.load(os.path.join(ROOT, "examples", n + ".json"))
        out[n] = board
    return out


def limits_row(key):
    m = sb.MODELS[key]
    if m["prompt_max"]:
        prompt = "%d characters" % m["prompt_max"]
    elif m["prompt_soft"]:
        prompt = "no hard cap; keep under ~%d characters" % m["prompt_soft"]
    else:
        prompt = "no limit set"
    neg = {"field": "separate field" + (", %d characters" % m["negative_max"] if m["negative_max"] else ""),
           "inline": "inline (\"Avoid: ...\")", "none": "not supported"}[m["negative"]]
    audio = {"native": "yes", "none": "no", "unknown": "unknown"}[m["audio"]]
    return [m["label"], sb.durations_text(m), ", ".join(m["aspects"]), audio, prompt, neg,
            "multi-shot" if m["multishot"] else "single shot"]


# ---------------------------------------------------------------- page chrome

def head(title, desc, path, graph, prefix, noindex=False):
    url = BASE + path
    return """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{t}</title>
<meta name="description" content="{d}">
<link rel="canonical" href="{u}">
<meta name="robots" content="{rb}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="UniqAI open source">
<meta property="og:title" content="{t}">
<meta property="og:description" content="{d}">
<meta property="og:url" content="{u}">
<meta property="og:image" content="{img}">
<meta property="og:image:width" content="{iw}">
<meta property="og:image:height" content="{ih}">
<meta property="og:image:alt" content="video-director: turn a one-line idea into a shot-by-shot AI video prompt">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{t}">
<meta name="twitter:description" content="{d}">
<meta name="twitter:image" content="{img}">
<meta name="theme-color" content="#0b1113">
<link rel="icon" href="{p}assets/favicon.svg" type="image/svg+xml">
<link rel="preload" href="{p}assets/fonts/Geist-Variable.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="{p}site.css">
<link rel="alternate" type="text/plain" href="{b}llms.txt" title="llms.txt">
<script type="application/ld+json">{j}</script>
</head>
""".format(t=esc(title), d=esc(desc), u=url, b=BASE, p=prefix, img=OG_IMAGE, iw=OG_SIZE[0], ih=OG_SIZE[1],
           rb="noindex" if noindex else "index, follow, max-image-preview:large",
           j=jdump({"@context": "https://schema.org", "@graph": graph}))


def header(prefix, current):
    links = [("", "Builder"), ("examples/", "Examples"), ("models/kling/", "Kling 3.0"), ("models/veo/", "Veo 3")]
    nav = "".join('<a href="{p}{h}"{c}>{l}</a>'.format(p=prefix, h=h, l=l, c=' aria-current="page"' if h == current else "")
                  for h, l in links)
    return """<header class="top"><div class="wrap top-in">
<a class="brand" href="{hub}" aria-label="UniqAI open-source tools"><img src="{p}assets/wordmark.svg" alt="UniqAI" width="96" height="28"><span>open source</span></a>
<nav class="nav" aria-label="Sections">{nav}<a href="{repo}" rel="noopener">GitHub</a></nav>
<a class="btn btn-sm" href="{cta}" data-out="header">Make a video</a>
</div></header>
""".format(p=prefix, nav=nav, repo=REPO, hub=HUB, cta=esc(utm("/video/text-to-video", content="header")))


def browse_links(examples):
    out = [("", "Storyboard builder"), ("examples/", "All examples")]
    out += [("models/%s/" % k, sb.MODELS[k]["label"] + " prompts") for k in MODEL_PAGES]
    out += [("examples/%s/" % s, b["title"]) for s, b in examples.items()]
    return out


def footer(prefix, examples, builder=False):
    browse = "".join('<a href="{p}{h}">{l}</a>'.format(p=prefix, h=h, l=esc(l)) for h, l in browse_links(examples))
    tools = "".join(
        '<li><a href="https://github.com/uniqaiapp/{n}" rel="noopener"><strong>{t}</strong><span>{d}</span></a></li>'.format(
            n=n, t=esc(t), d=esc(d)) for n, t, d in TOOLS)
    scripts = '<script src="{p}site.js" defer></script>'.format(p=prefix)
    if builder:
        scripts += '\n<script src="{p}builder.js" defer></script>'.format(p=prefix)
    return """<nav class="browse wrap" aria-label="Browse storyboards and models"><h2>Browse the builder, models and examples</h2><p>{browse}</p></nav>
<section class="more wrap" aria-labelledby="more-h">
<h2 id="more-h">More free tools from UniqAI</h2>
<ul class="tools">{tools}
<li><a href="https://github.com/hablamusic" rel="noopener"><strong>HablaMusic</strong><span>Sister project: free AI music and DJ tools (Suno prompts, BPM and key finder).</span></a></li>
</ul></section>
<footer class="foot"><div class="wrap foot-in">
<p><strong>UniqAI</strong> makes AI video, image and chat tools at <a href="{home}" data-out="footer">uniqai.app</a>. This tool is open source: code and examples under MIT, the vocabulary in references/ under CC BY 4.0, on <a href="{repo}" rel="noopener">GitHub</a>.</p>
<p>Curated by <a href="https://www.roimobi.com/?utm_source=github&amp;utm_medium=pages&amp;utm_campaign={c}" rel="noopener">Vlad Yasinski</a> · <a href="{li}" rel="noopener">LinkedIn</a> · <a href="https://t.me/ua5er" rel="noopener">Telegram</a></p>
</div></footer>
<script>window.UQ={{key:"{ph}",repo:"{c}"}};</script>
{scripts}
</body></html>
""".format(browse=browse, tools=tools, home=esc(utm("/", content="footer")), repo=REPO, c=CAMPAIGN, li=LINKEDIN,
           ph=POSTHOG_KEY, scripts=scripts)


def breadcrumb(items):
    return {"@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": i + 1, "name": n, "item": BASE + p} for i, (n, p) in enumerate(items)]}


def org():
    return {"@type": "Organization", "@id": UNIQ + "/#org", "name": "UniqAI", "url": UNIQ + "/",
            "logo": UNIQ + "/icon-512.png", "sameAs": ["https://github.com/uniqaiapp"]}


def website():
    return {"@type": "WebSite", "@id": HUB + "#site", "name": "UniqAI open-source tools", "url": HUB}


def page(path, title, desc, h1, lead, body, examples, crumbs, current="", kind="CollectionPage", extra_graph=None,
         buttons=None, skip="#prompts", skip_label="Skip to prompts", quote="", builder=False):
    prefix = "../" * path.count("/")
    graph = [org(), website(),
             {"@type": kind, "@id": BASE + path + "#page", "url": BASE + path, "name": title, "description": desc,
              "inLanguage": "en", "isPartOf": {"@id": HUB + "#site"}, "publisher": {"@id": UNIQ + "/#org"},
              "license": "https://creativecommons.org/licenses/by/4.0/", "dateModified": SITE_UPDATED,
              "author": AUTHOR, "primaryImageOfPage": {"@type": "ImageObject", "url": OG_IMAGE}},
             breadcrumb(crumbs)]
    graph += extra_graph or []
    crumb_html = ""
    if len(crumbs) > 1:
        crumb_html = '<nav class="crumbs" aria-label="Breadcrumb">%s</nav>' % " / ".join(
            '<a href="%s%s">%s</a>' % (prefix, p, esc(n)) if i < len(crumbs) - 1 else '<span>%s</span>' % esc(n)
            for i, (n, p) in enumerate(crumbs))
    btns = "".join(buttons or [])
    out = """<body>
<a class="skip" href="{skip}">{skipl}</a>
{header}
<main>
<section class="hero"><div class="wrap hero-in">
{crumbs}
<p class="pill"><span class="dot"></span>free · open source · MIT + CC BY 4.0</p>
<h1>{h1}</h1>
{quote}<p class="lead">{lead}</p>
<p class="byline">Updated {upd} · Curated by <a href="{li}" rel="noopener">Vlad Yasinski</a> · Open source on <a href="{repo}" rel="noopener">GitHub</a></p>
<div class="hero-cta">{btns}</div>
</div></section>
{body}
</main>
""".format(skip=skip, skipl=skip_label, header=header(prefix, current), crumbs=crumb_html, h1=esc(h1),
           quote='<p class="vd-quote">%s</p>\n' % esc(quote) if quote else "", lead=esc(lead), upd=SITE_UPDATED,
           li=LINKEDIN, repo=REPO, btns=btns, body=body)
    return head(title, desc, path, graph, prefix) + out + footer(prefix, examples, builder)


def btn(href, label, ghost=False, out=None):
    return '<a class="btn%s" href="%s"%s>%s</a>' % (" btn-ghost" if ghost else "", esc(href),
                                                      ' data-out="%s"' % out if out else "", esc(label))


# ---------------------------------------------------------------- rendered prompt blocks

def count_text(m, n):
    if m["prompt_max"]:
        return "%d / %d characters" % (n, m["prompt_max"])
    if m["prompt_soft"]:
        return "%d characters (soft limit ~%d)" % (n, m["prompt_soft"])
    return "%d characters" % n


def out_blocks(board, key, pid, nid, example, ptitle):
    """The prompt, negative field, notes and checks for one model. Same markup as builder.js produces."""
    m = sb.MODELS[key]
    r = sb.render(board, key)
    errors, warns = sb.check_board(board, key)
    n = len(r["prompt"])
    over = m["prompt_max"] and n > m["prompt_max"]
    h = '<div class="vd-row"><h3>%s</h3><span class="vd-count%s">%s</span></div>' % (
        esc(ptitle), " bad" if over else "", esc(count_text(m, n)))
    h += '<pre id="%s" tabindex="0">%s</pre>' % (pid, esc(r["prompt"]))
    h += ('<p class="vd-actions"><button type="button" class="btn btn-sm btn-copy" data-copy="%s" data-kind="prompt" '
          'data-model="%s" data-example="%s" data-label="Copy prompt">Copy prompt</button></p>' % (pid, key, esc(example)))
    if m["negative"] == "field":
        nl = len(r["negative"])
        nover = m["negative_max"] and nl > m["negative_max"]
        h += '<div class="vd-row"><h3>Negative prompt field</h3><span class="vd-count%s">%d%s characters</span></div>' % (
            " bad" if nover else "", nl, " / %d" % m["negative_max"] if m["negative_max"] else "")
        h += '<pre id="%s" tabindex="0">%s</pre>' % (nid, esc(r["negative"] or "(empty)"))
        if r["negative"]:
            h += ('<p class="vd-actions"><button type="button" class="btn btn-sm btn-ghost btn-copy" data-copy="%s" '
                  'data-kind="negative" data-model="%s" data-example="%s" data-label="Copy negative">Copy negative</button></p>'
                  % (nid, key, esc(example)))
    if r["notes"]:
        h += '<h3>Notes</h3><ul class="vd-notes">%s</ul>' % "".join("<li>%s</li>" % esc(x) for x in r["notes"])
    items = ['<li class="vd-err"><b>Does not fit</b> %s</li>' % esc(e) for e in errors]
    items += ['<li class="vd-warn"><b>Check</b> %s</li>' % esc(e) for e in warns]
    h += "<h3>Checks</h3>" + ('<ul class="vd-checks">%s</ul>' % "".join(items) if items else
                              '<p class="vd-ok">No problems found for %s.</p>' % esc(m["label"]))
    return h


def uniq_cta(key, example=""):
    """CTA for a model UniqAI runs; empty for the others (honest wording only)."""
    m = sb.MODELS[key]
    p = uniq_path(key)
    if not p:
        return ""
    labels = {"kling": "Open Kling 3.0 on UniqAI", "veo": "Open Veo 3 on UniqAI", "wan": "Run it on UniqAI"}
    return '<div class="vd-cta"><p>%s</p>%s</div>' % (
        esc(m["uniqai_note"]), btn(utm(p, content=(example or "model") + "-" + key), labels.get(key, "Open UniqAI"),
                                   ghost=True, out="example-" + key))


# ---------------------------------------------------------------- builder (index)

def beat_row(i, b):
    n = i + 1
    return ('<div class="vd-beat">'
            '<div class="vd-beat-t"><input type="number" step="any" min="0" class="vd-ts" aria-label="Beat %d start, seconds" value="%s">'
            '<span aria-hidden="true">to</span><input type="number" step="any" min="0" class="vd-te" aria-label="Beat %d end, seconds" value="%s"><span aria-hidden="true">s</span></div>'
            '<textarea rows="2" class="vd-action" aria-label="Beat %d action" placeholder="What happens">%s</textarea>'
            '<textarea rows="2" class="vd-camera" aria-label="Beat %d camera" placeholder="One camera move">%s</textarea>'
            '<button type="button" class="vd-rm" aria-label="Remove beat %d">&times;</button></div>'
            % (n, esc(b["t"][0]), n, esc(b["t"][1]), n, esc(b.get("action", "")), n, esc(b.get("camera", "")), n))


def field(fid, label, value, tag="input", rows=2, hint=""):
    if tag == "textarea":
        control = '<textarea id="%s" rows="%d">%s</textarea>' % (fid, rows, esc(value))
    else:
        control = '<input id="%s" type="text" value="%s" autocomplete="off">' % (fid, esc(value))
    return '<label class="vd-f"><span>%s</span>%s</label>' % (esc(label), control)


def builder_html(examples, default):
    b = examples[default]
    s = b.get("sound") or {}
    opts = '<option value="">Custom (edit any field)</option>' + "".join(
        '<option value="%s"%s>%s</option>' % (slug, " selected" if slug == default else "", esc(bb["title"]))
        for slug, bb in examples.items())
    aspect = "".join('<option%s>%s</option>' % (" selected" if a == b["aspect"] else "", a) for a in ASPECTS)
    mode = "".join('<option value="%s"%s>%s</option>' % (k, " selected" if k == b["mode"] else "", v.replace("-", " to ").capitalize())
                   for k, v in MODES.items())
    form = """<form class="vd-form" id="vd-form" data-example="{slug}" autocomplete="off" aria-label="Storyboard">
<fieldset><legend>Start</legend>
<label class="vd-f"><span>Load an example</span><select id="vd-example">{opts}</select></label>
{idea}
<div class="vd-btns"><button type="button" class="btn btn-sm btn-ghost" id="vd-suggest">Suggest from idea</button></div>
<p class="vd-status" id="vd-status" role="status" aria-live="polite"></p>
</fieldset>
<fieldset><legend>Clip</legend>
<div class="vd-three">
<label class="vd-f"><span>Mode</span><select id="vd-mode">{mode}</select></label>
<label class="vd-f"><span>Duration, seconds</span><input id="vd-duration" type="number" min="2" max="30" step="1" value="{dur}"></label>
<label class="vd-f"><span>Aspect ratio</span><select id="vd-aspect">{aspect}</select></label>
</div>
<div id="vd-image-wrap"{imgh}>{image}</div>
</fieldset>
<fieldset><legend>Look</legend>
{style}{subject}{setting}
<div class="vd-two">{lens}{light}</div>
</fieldset>
<fieldset><legend>Beats</legend>
<p class="vd-small">Time, what happens, one camera move. About one event per beat; the grid starts at 2 seconds per beat.</p>
<div id="vd-beats">{beats}</div>
<div class="vd-btns"><button type="button" class="btn btn-sm btn-ghost" id="vd-add">Add a beat</button></div>
</fieldset>
<fieldset><legend>Motion and sound</legend>
{physics}
<div class="vd-three">{amb}{fx}{dlg}</div>
</fieldset>
<fieldset><legend>Negative list</legend>
{neg}
</fieldset>
</form>""".format(
        slug=default, opts=opts, mode=mode, aspect=aspect, dur=b["duration_s"],
        idea=field("vd-idea", "Idea in one line", b["idea"], "textarea", 2),
        imgh="" if b["mode"] == "i2v" else " hidden",
        image=field("vd-image", "Start frame (describe the image you will upload)", b.get("image_ref", ""), "textarea", 2),
        style=field("vd-style", "Style and grade", b["style"]), subject=field("vd-subject", "Subject", b["subject"], "textarea", 2),
        setting=field("vd-setting", "Setting", b["setting"], "textarea", 2), lens=field("vd-lens", "Lens", b["lens"]),
        light=field("vd-light", "Light", b["light"]),
        beats="".join(beat_row(i, bt) for i, bt in enumerate(b["beats"])),
        physics=field("vd-physics", "Motion physics, one sentence", b["physics"], "textarea", 2),
        amb=field("vd-amb", "Ambience", s.get("ambience", "")), fx=field("vd-fx", "Sound effects", s.get("fx", "")),
        dlg=field("vd-dlg", "Dialogue", s.get("dialogue", "")),
        neg=field("vd-negative-in", "Terms to avoid, comma separated (nouns, not 'no X')", ", ".join(b["negative"]), "textarea", 2))
    tabs = "".join('<button type="button" role="tab" class="vd-tab" data-model="%s" aria-selected="%s" tabindex="%d">%s</button>' % (
        k, "true" if k == "kling" else "false", 0 if k == "kling" else -1, esc(sb.MODELS[k]["label"])) for k in sb.MODEL_ORDER)
    out = """<div class="vd-out" id="vd-out">
<div class="vd-tabs" role="tablist" aria-label="Target model">{tabs}</div>
<div id="vd-panel" role="tabpanel">{panel}</div>
<noscript><p class="vd-small">JavaScript is off: this is the {title} example for Kling 3.0. The same storyboard is rendered for every model on its <a href="examples/{slug}/">example page</a>.</p></noscript>
</div>""".format(tabs=tabs, panel=out_blocks(b, "kling", "vd-prompt", "vd-negative", default, "Prompt for " + sb.MODELS["kling"]["label"]),
                 title=esc(b["title"]), slug=default)
    return '<section class="vd-builder wrap" id="builder" aria-labelledby="builder-h"><h2 id="builder-h">Storyboard builder</h2>\n<div class="vd-layout">\n%s\n%s\n</div></section>' % (form, out)


def js_data(examples):
    models = {k: {f: v for f, v in m.items() if f not in ("uniqai", "uniqai_note")} for k, m in sb.MODELS.items()}
    return {"models": models, "order": sb.MODEL_ORDER, "hints": [{"re": p, "h": h} for p, h in sb.HINTS],
            "defaultNegative": sb.DEFAULT_NEGATIVE, "examples": examples, "checkedOn": sb.CHECKED_ON}


# ---------------------------------------------------------------- sections shared by pages

def table(headers, rows, cls="vd-table"):
    th = "".join('<th scope="col">%s</th>' % esc(h) for h in headers)
    trs = "".join("<tr>%s</tr>" % "".join("<td>%s</td>" % esc(c) for c in row) for row in rows)
    return '<div class="vd-tablewrap"><table class="%s"><thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>' % (cls, th, trs)


def limits_table(keys):
    return table(["Model", "Lengths", "Aspects", "Native audio", "Prompt limit", "Negatives", "Shots"], [limits_row(k) for k in keys])


def example_list(examples, exclude=None):
    items = []
    for slug, b in examples.items():
        if slug == exclude:
            continue
        items.append('<li><a href="{p}examples/{s}/"><strong>{t}</strong>{i}<em>{d} s · {a} · {m} · {l}</em></a></li>'.format(
            p="{P}", s=slug, t=esc(b["title"]), i=esc(cap_first(strip_dot(b["idea"])) + "."), d=b["duration_s"], a=b["aspect"],
            m=MODES[b["mode"]], l=esc(sb.MODELS[b["model"]]["label"])))
    return '<ul class="vd-list">%s</ul>' % "".join(items)


def sec(title, inner, sid="", cls="vd-sec wrap"):
    return '<section class="%s"%s>\n<h2>%s</h2>\n%s\n</section>' % (cls, ' id="%s"' % sid if sid else "", esc(title), inner)


def faq_html():
    return '<section class="faq wrap" aria-labelledby="faq-h"><h2 id="faq-h">Questions</h2>%s</section>' % "".join(
        "<details><summary>%s</summary><p>%s</p></details>" % (esc(q), esc(a)) for q, a in FAQ)


def faq_graph():
    return {"@type": "FAQPage", "mainEntity": [{"@type": "Question", "name": q,
                                                 "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in FAQ]}


# ---------------------------------------------------------------- example text

def fit_desc(options, lo=140, hi=160):
    for o in options:
        if lo <= len(o) <= hi:
            return o
    raise SystemExit("no description fits %d-%d characters; lengths %s\n%s" % (lo, hi, [len(o) for o in options], options[0]))


def example_title(t):
    for cand in ("%s AI Video Storyboard Prompt for Kling, Veo, Wan | UniqAI" % t,
                 "%s Storyboard Prompt for Kling, Veo, Wan | UniqAI" % t,
                 "%s AI Video Storyboard Prompt | UniqAI" % t):
        if len(cand) <= 65:
            return cand
    return cand


def example_desc(b):
    t, idea = b["title"], cap_first(strip_dot(b["idea"]))
    d, a, mode = b["duration_s"], b["aspect"], MODES[b["mode"]]
    n = len(b["beats"])
    leads = ["%s: %s." % (t, idea), "%s." % idea]
    tails = [
        "A %d-second %s %s storyboard in %d beats, as paste-ready prompts for Kling, Veo, Wan, Seedance and Runway." % (d, a, mode, n),
        "A %d-second %s %s storyboard in %d beats, with prompts for Kling, Veo, Wan, Seedance and Runway." % (d, a, mode, n),
        "%d-second %s %s storyboard with paste-ready prompts for Kling, Veo, Wan, Seedance and Runway." % (d, a, mode),
        "%d-second %s %s storyboard, with paste-ready prompts for Kling, Veo, Wan, Seedance and Runway." % (d, a, mode),
        "%d-second %s %s storyboard, prompts for Kling, Veo, Wan, Seedance and Runway." % (d, a, mode),
        "A %d-second %s %s storyboard with prompts for Kling, Veo and Wan." % (d, a, mode),
        "%d-second %s %s storyboard with prompts for Kling, Veo and Wan." % (d, a, mode),
        "%d-second %s %s storyboard, prompts for 5 video models." % (d, a, mode),
        "%d s, %s, %s: prompts for 5 video models." % (d, a, mode),
        "%d-second %s storyboard." % (d, a),
    ]
    extras = ["", " Free, open source.", " Free.", " Copy and edit.", " Edit it in the browser.", " Free and open source.",
              " Copy, edit, run."]
    opts = []
    for lead in leads:
        for tail in tails:
            for ex in extras:
                opts.append("%s %s%s" % (lead, tail, ex))
    return fit_desc(opts)


def fit_reasons(warns, errors):
    out = []
    for w in warns + errors:
        for pat, word in (("not an available length", "clip length"), ("aspect", "aspect ratio"), ("single-shot", "the cut"),
                          ("no native audio", "the missing audio"), ("ignores negative", "negatives"),
                          ("characters", "prompt length"), ("mode ", "mode")):
            if pat in w and word not in out:
                out.append(word)
    return out


def example_intro(b):
    n = len(b["beats"])
    first, last = strip_dot(b["beats"][0].get("camera")), strip_dot(b["beats"][-1].get("camera"))
    s1 = "%s is a %d-second %s %s shot in %d beats, opening with \"%s\" and closing with \"%s\"." % (
        b["title"], b["duration_s"], b["aspect"], MODES[b["mode"]], n, lc_first(first), lc_first(last))
    clean, flagged, reasons = [], [], []
    for k in sb.MODEL_ORDER:
        e, w = sb.check_board(b, k)
        (flagged if (e or w) else clean).append(sb.MODELS[k]["label"])
        reasons += [r for r in fit_reasons(w, e) if r not in reasons]
    if not flagged:
        s2 = "All six formats take it without a warning."
    elif len(flagged) == len(sb.MODEL_ORDER):
        s2 = "Every format gets a note on %s; they are listed under each prompt." % ", ".join(reasons)
    else:
        s2 = "%s take it cleanly; %s get a note on %s." % (", ".join(clean), ", ".join(flagged), ", ".join(reasons))
    special = []
    if (b.get("sound") or {}).get("dialogue", "").strip():
        special.append("a line of dialogue, so the Veo version adds subtitles and captions to its negative field")
    if b["mode"] == "i2v" and b.get("image_ref", "").strip():
        special.append("a described start frame that every prompt carries")
    cuts = [i + 1 for i, bt in enumerate(b["beats"]) if re.search(r"\b(cut to|cut:|new angle|cuts? to|hard cut)\b", bt.get("camera", "") + " " + bt.get("action", ""), re.I)]
    if cuts:
        special.append("a deliberate cut at beat %s" % ", ".join(str(c) for c in cuts))
    s3 = "Written for %s%s." % (sb.MODELS[b["model"]]["label"], (", with " + " and ".join(special)) if special else "")
    return " ".join([s1, s2, s3])


def settings_rows(b):
    s = b.get("sound") or {}
    rows = [("Written for", sb.MODELS[b["model"]]["label"]), ("Mode", MODES[b["mode"]]),
            ("Duration", "%s seconds" % b["duration_s"]), ("Aspect ratio", b["aspect"])]
    for label, key in (("Style", "style"), ("Subject", "subject"), ("Setting", "setting"), ("Lens", "lens"), ("Light", "light")):
        if (b.get(key) or "").strip():
            rows.append((label, b[key]))
    if b["mode"] == "i2v" and b.get("image_ref", "").strip():
        rows.append(("Start frame", b["image_ref"]))
    if (b.get("physics") or "").strip():
        rows.append(("Motion", b["physics"]))
    for label, key in (("Ambience", "ambience"), ("Sound effects", "fx"), ("Dialogue", "dialogue")):
        if (s.get(key) or "").strip():
            rows.append((label, s[key]))
    rows.append(("Negative list", ", ".join(b["negative"])))
    if (b.get("notes") or "").strip():
        rows.append(("Note", b["notes"]))
    return rows


def kv_table(rows):
    return '<div class="vd-tablewrap"><table class="vd-table vd-kv"><tbody>%s</tbody></table></div>' % "".join(
        '<tr><th scope="row">%s</th><td>%s</td></tr>' % (esc(k), esc(v)) for k, v in rows)


def timeline_table(b):
    return table(["Time", "Action", "Camera"], [(sb.fmt_t(bt["t"][0], bt["t"][1]), bt.get("action", ""), bt.get("camera", "")) for bt in b["beats"]])


# ---------------------------------------------------------------- pages

def build_pages(examples):
    pages = {}
    default = next(iter(examples))
    n_ex = len(examples)

    # ---- index
    desc = fit_desc(["Free in-browser storyboard builder: write timed beats, get a paste-ready AI video prompt for Kling 3.0, Veo 3, Wan 2.5, Seedance and Runway with limit checks."])
    steps = """<ol class="vd-steps">
<li><strong>Describe the shot</strong>Write the idea, subject, setting, lens and light. \"Suggest from idea\" fills lens, camera, light, motion and sound for obvious ideas (macro, aerial, night, portrait, product, chase, underwater, city, sci-fi) and only touches empty fields.</li>
<li><strong>Time the beats</strong>One event and one camera move per beat, on a 2-second grid that re-times when you change the duration. Beats over 4 seconds or 45 words get a warning.</li>
<li><strong>Pick the model and copy</strong>Each tab applies that model's shape and limits: Kling's timed shots, Veo's single take, Wan's 800 characters, Seedance's numbered shots, Runway's camera first. Copy the prompt and the negative field.</li>
</ol>"""
    body = builder_html(examples, default)
    body += '\n<script type="application/json" id="vd-data">%s</script>' % jdump(js_data(examples))
    body += "\n" + sec("How it works", steps, "how")
    body += "\n" + sec("Model limits the checks use", limits_table(sb.MODEL_ORDER) + (
        '<p class="vd-small">Read from vendor documentation on %s; sources are in <a href="%s" rel="noopener">references/model-notes.md</a>. '
        'Vendors change limits without notice.</p>' % (sb.CHECKED_ON, NOTES_URL)), "limits")
    body += "\n" + sec("%d finished storyboards" % n_ex, example_list(examples).replace("{P}", ""), "examples")
    body += "\n" + faq_html()
    webapp = {"@type": "WebApplication", "@id": BASE + "#app", "name": "video-director storyboard builder", "url": BASE,
              "applicationCategory": "MultimediaApplication", "operatingSystem": "Any (web browser)",
              "description": "Turn an idea into a timed storyboard and render it as a prompt for Kling 3.0, Veo 3, Wan 2.5, Seedance 2.0, Runway Gen-4 or any model, with each model's limits checked.",
              "isAccessibleForFree": True, "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"},
              "license": REPO + "/blob/main/LICENSE", "author": AUTHOR, "publisher": {"@id": UNIQ + "/#org"},
              "codeRepository": REPO}
    pages[""] = page("", "AI Video Storyboard Builder for Kling, Veo, Wan | UniqAI", desc,
                     "AI video storyboard builder for Kling, Veo, Wan, Seedance and Runway",
                     "Describe a shot in timed beats and get a paste-ready prompt for Kling 3.0, Veo 3, Wan 2.5, Seedance 2.0 and Runway Gen-4, with each model's length limit, negative-prompt handling and audio rules applied. It runs in your browser and nothing you type leaves the page.",
                     body, examples, [("Storyboard builder", "")], current="",
                     extra_graph=[webapp, faq_graph()], skip="#builder", skip_label="Skip to the builder", builder=True,
                     buttons=[btn("#builder", "Open the builder"), btn("examples/", "See %d examples" % n_ex, ghost=True),
                              btn(utm("/video/text-to-video", content="hero"), "Run it on UniqAI", ghost=True, out="hero")])

    # ---- examples index
    body = sec("Twelve finished storyboards" if n_ex == 12 else "%d finished storyboards" % n_ex,
               example_list(examples).replace("{P}", ""), "prompts")
    pages["examples/"] = page(
        "examples/", "AI Video Storyboard Examples: %d Prompts for Kling, Veo | UniqAI" % n_ex,
        fit_desc(["%d finished AI video storyboards with timed beats, each rendered as a paste-ready prompt for Kling 3.0, Veo 3, Wan 2.5, Seedance and Runway. Free, open source." % n_ex]),
        "AI video storyboard examples", "Each example is a complete storyboard: idea, look, timed beats, motion, sound and a negative list. Open one to see the prompt for every model, with the checks that model would raise, or load it into the builder and change it.",
        body, examples, [("Storyboard builder", ""), ("Examples", "examples/")], current="examples/",
        buttons=[btn("../", "Open the builder"), btn(REPO + "/tree/main/examples", "Source files on GitHub", ghost=True)])
    pages["examples/"] = pages["examples/"].replace('href="examples/', 'href="')  # same-folder links on the index

    # ---- example pages
    for slug, b in examples.items():
        path = "examples/%s/" % slug
        idea = cap_first(strip_dot(b["idea"])) + "."
        blocks = ""
        for k in sb.MODEL_ORDER:
            m = sb.MODELS[k]
            blocks += '<article class="vd-model" id="model-%s"><h3>%s</h3>\n%s\n%s</article>\n' % (
                k, esc(m["label"]), out_blocks(b, k, "p-" + k, "n-" + k, slug, "Prompt"), uniq_cta(k, slug))
        body = sec("Storyboard settings", kv_table(settings_rows(b)), "settings")
        body += "\n" + sec("Timeline", timeline_table(b), "timeline")
        body += "\n" + sec("Prompt for each model", blocks, "prompts")
        body += "\n" + sec("More storyboards", example_list(examples, slug).replace("{P}", "../../").replace('href="../../examples/', 'href="../'), "more-examples")
        body += ('\n<section class="vd-sec wrap"><p class="vd-small">Source: <a href="%s/blob/main/examples/%s.json" rel="noopener">%s.json</a> and the rendered '
                 '<a href="%s/blob/main/examples/%s.md" rel="noopener">%s.md</a> on GitHub. The CLI prints the same prompts: '
                 '<code>python3 scripts/storyboard.py render examples/%s.json --model all</code>.</p></section>' % (REPO, slug, slug, REPO, slug, slug, slug))
        tgt = sb.MODELS[b["model"]]["label"]
        pages[path] = page(
            path, example_title(b["title"]), example_desc(b), "%s AI video storyboard" % b["title"], example_intro(b), body, examples,
            [("Storyboard builder", ""), ("Examples", "examples/"), (b["title"], path)], current="examples/", kind="WebPage",
            quote=idea, buttons=[btn("../../?example=%s" % slug, "Open in builder"), btn("#prompts", "Jump to the prompts", ghost=True)])

    # ---- model pages
    for k in MODEL_PAGES:
        m = sb.MODELS[k]
        path = "models/%s/" % k
        cards = ""
        for slug, b in examples.items():
            r = sb.render(b, k)
            e, w = sb.check_board(b, k)
            flag = ""
            if e or w:
                flag = '<ul class="vd-checks">%s</ul>' % "".join(
                    ['<li class="vd-err"><b>Does not fit</b> %s</li>' % esc(x) for x in e] +
                    ['<li class="vd-warn"><b>Check</b> %s</li>' % esc(x) for x in w])
            neg = ""
            if m["negative"] == "field" and r["negative"]:
                neg = ('<h3>Negative field</h3><pre id="%s-n" tabindex="0">%s</pre><p class="vd-actions"><button type="button" class="btn btn-sm btn-ghost btn-copy" '
                       'data-copy="%s-n" data-kind="negative" data-model="%s" data-example="%s" data-label="Copy negative">Copy negative</button></p>'
                       % (slug, esc(r["negative"]), slug, k, slug))
            cards += ('<article class="vd-model" id="%s"><h3><a href="../../examples/%s/">%s</a></h3><span class="vd-count">%s · %s s · %s</span>'
                      '<pre id="%s-p" tabindex="0">%s</pre><p class="vd-actions"><button type="button" class="btn btn-sm btn-copy" data-copy="%s-p" data-kind="prompt" '
                      'data-model="%s" data-example="%s" data-label="Copy prompt">Copy prompt</button></p>%s%s</article>\n'
                      % (slug, slug, esc(b["title"]), esc(count_text(m, len(r["prompt"]))), b["duration_s"], b["aspect"], slug,
                         esc(r["prompt"]), slug, k, slug, neg, flag))
        mdl = "<ul>%s</ul>" % "".join("<li>%s</li>" % esc(x) for x in FORMATTER[k])
        body = sec("How the formatter writes for %s" % m["label"], '<div class="prose">%s</div>' % mdl, "format")
        body += "\n" + sec("%s limits" % m["label"], limits_table([k]) + (
            '<p class="vd-small">Read from vendor documentation on %s; sources are in <a href="%s" rel="noopener">references/model-notes.md</a>.</p>' % (sb.CHECKED_ON, NOTES_URL)), "limits")
        cta = uniq_cta(k)
        if not cta:
            cta = ('<div class="vd-cta"><p>Paste these prompts into %s directly. To try a similar shot on models UniqAI runs (Kling 3.0, Veo 3, Wan 2.5), '
                   'the other tabs of the builder render the same storyboard in their formats.</p>%s</div>' % (
                       esc(m["label"]), btn(utm("/video/text-to-video", content="model-" + k), "Try a similar shot on UniqAI", ghost=True, out="model-" + k)))
        body += "\n" + '<section class="vd-sec wrap">%s</section>' % cta
        body += "\n" + sec("All %d storyboards as a %s prompt" % (n_ex, m["label"]), '<div class="vd-cards">\n%s</div>' % cards, "prompts")
        label = m["label"]
        short = label.split(" /")[0]
        pages[path] = page(
            path, "%s Prompt Format: %d Storyboard Examples | UniqAI" % (short, n_ex),
            fit_desc(["How storyboards become %s prompts: limits, negatives and audio rules, plus %d examples rendered in that format. Free, open source, runs in your browser." % (label, n_ex),
                      "How a storyboard becomes a %s prompt: limits, negatives and audio rules, plus %d examples in that format. Free and open source." % (label, n_ex),
                      "How a storyboard becomes a %s prompt: its limits, negative handling and audio rules, with %d examples in that exact format. Free, open source." % (label, n_ex),
                      "How storyboards become %s prompts: limits, negative handling and audio rules, plus %d examples in that format. Free, open source." % (label, n_ex)]),
            "%s prompt format for AI video storyboards" % short,
            "What the formatter changes for %s and the limits behind it, then all %d example storyboards rendered the way %s reads them, each with the checks it raises." % (label, n_ex, label),
            body, examples, [("Storyboard builder", ""), ("Models", "examples/"), (label, path)], current="models/%s/" % k if k in ("kling", "veo") else "",
            buttons=[btn("../../?model=%s" % k, "Open in builder"), btn("#prompts", "Jump to the examples", ghost=True)])
        # the "Models" crumb has no index page of its own: point it at the examples index
    return pages


def not_found():
    return """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Page not found | UniqAI video-director</title><meta name="robots" content="noindex"><link rel="icon" href="/video-director/assets/favicon.svg" type="image/svg+xml"><link rel="stylesheet" href="/video-director/site.css"></head>
<body><main class="wrap" style="padding:20vh 24px"><h1>Page not found</h1><p class="lead">The storyboard builder is here: <a href="/video-director/">AI video storyboard builder</a>.</p></main></body></html>
"""


def llms_txt(examples):
    lines = ["# video-director: AI video storyboard builder (UniqAI, open source)", "",
             "> Free in-browser builder that turns an idea into a timed storyboard and renders it as a prompt for Kling 3.0, Veo 3, Wan 2.5, Seedance 2.0, Runway Gen-4 or any model, applying each model's length limit, negative-prompt handling and audio rules. %d finished examples. Model limits were read from vendor documentation on %s. Code MIT, vocabulary CC BY 4.0. Curated by Vlad Yasinski (%s)." % (len(examples), sb.CHECKED_ON, LINKEDIN),
             "", "## Pages", "", "- [Storyboard builder](%s): the in-browser tool, with a Kling prompt prefilled" % BASE,
             "- [Examples](%sexamples/): %d finished storyboards" % (BASE, len(examples))]
    for k in MODEL_PAGES:
        lines.append("- [%s prompt format](%smodels/%s/): what the formatter does and all examples in that format" % (sb.MODELS[k]["label"], BASE, k))
    lines += ["", "## Examples", ""]
    for slug, b in examples.items():
        lines.append("- [%s](%sexamples/%s/): %s (%s s, %s, %s)" % (b["title"], BASE, slug, cap_first(strip_dot(b["idea"])) + ".", b["duration_s"], b["aspect"], MODES[b["mode"]]))
    lines += ["", "## Source", "",
              "- [Repository](%s): storyboard.py (stdlib CLI), examples as JSON and Markdown, vocabulary tables" % REPO,
              "- [Model limits and sources](%s): vendor documentation, read on %s" % (NOTES_URL, sb.CHECKED_ON),
              "", "## Run a prompt", "",
              "- [UniqAI text-to-video](%s): Kling 3.0, Veo 3 and Wan 2.5 in the browser" % utm("/video/text-to-video", medium="llms"), ""]
    return "\n".join(lines)


def sitemap(paths):
    urls = "".join("<url><loc>%s%s</loc><lastmod>%s</lastmod></url>" % (BASE, p, SITE_UPDATED) for p in paths)
    return '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">%s</urlset>\n' % urls


def render_all():
    examples = load_examples()
    pages = build_pages(examples)
    files = {p + "index.html": c for p, c in pages.items()}
    files["404.html"] = not_found()
    files["llms.txt"] = llms_txt(examples)
    files["sitemap.xml"] = sitemap(list(pages))
    files["robots.txt"] = "User-agent: *\nAllow: /\n\nSitemap: %ssitemap.xml\n" % BASE
    files[".nojekyll"] = ""
    return files


def write_tree(out):
    for rel, content in render_all().items():
        dst = os.path.join(out, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, "w", encoding="utf-8", newline="\n") as f:
            f.write(content)
    for dirpath, _, names in os.walk(STATIC):
        for n in names:
            src = os.path.join(dirpath, n)
            dst = os.path.join(out, os.path.relpath(src, STATIC))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copyfile(src, dst)
    og = os.path.join(out, "assets", "social-preview.png")
    os.makedirs(os.path.dirname(og), exist_ok=True)
    shutil.copyfile(os.path.join(ROOT, "assets", "social-preview.png"), og)


def tree(root):
    out = {}
    for dirpath, _, names in os.walk(root):
        for n in names:
            p = os.path.join(dirpath, n)
            with open(p, "rb") as f:
                out[os.path.relpath(p, root)] = f.read()
    return out


def main():
    tmp = tempfile.mkdtemp(prefix="vd-site-")
    try:
        write_tree(tmp)
        new = tree(tmp)
        if "--check" in sys.argv:
            old = tree(OUT) if os.path.isdir(OUT) else {}
            stale = sorted(k for k in set(new) | set(old) if new.get(k) != old.get(k))
            if stale:
                print("docs/ is out of date, run: python3 scripts/site.py\n  " + "\n  ".join(stale))
                return 1
            print("docs/ up to date (%d files)" % len(new))
            return 0
        if os.path.isdir(OUT):
            shutil.rmtree(OUT)
        shutil.copytree(tmp, OUT)
        print("wrote %d files to docs/" % len(new))
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
